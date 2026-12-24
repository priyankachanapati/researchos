"""Phase 6 units (no database, no network): static safety checks, results contract, design
rules, execution classification and the E2B runner's isolation settings (mocked SDK)."""

import sys
import types
from typing import Any, ClassVar

import pytest

from app.agents.design import ExperimentDesign
from app.experiments.contract import validate_results
from app.experiments.static_checks import analyse
from app.orchestration.experiment_stage import SandboxUnavailableError, classify
from app.sandbox.runner import E2BRunner, ExecutionRequest, ExecutionResult
from app.symbolic.engine import default_engine

from .orchestration.conftest import fake_design

ENGINE = default_engine()
GOOD = (
    "import json, os, random\nimport numpy as np\nfrom sklearn.datasets import load_iris\n"
    "random.seed(1)\nnp.random.seed(1)\nSMOKE = os.environ.get('SMOKE') == '1'\n"
    "json.dump({}, open('results.json', 'w'))\n"
)


def code_rules(files: dict[str, str], entry: str = "main.py", **ctx: Any) -> dict[str, Any]:
    report = analyse(files, entry)
    return {
        e.rule.id: e
        for e in ENGINE.evaluate("experiment_code", report, {"kb_verified": 1, "kb_total": 1, **ctx})
    }


def test_clean_code_passes_every_static_rule() -> None:
    results = code_rules({"main.py": GOOD})
    assert all(e.passed for e in results.values()), {
        k: v.explanation for k, v in results.items() if not v.passed
    }


@pytest.mark.parametrize(
    ("snippet", "rule"),
    [
        ("import socket\n", "CODE-002"),
        ("import subprocess as sp\nsp.run(['ls'])\n", "CODE-002"),
        ("from urllib import request\n", "CODE-002"),
        ("import requests\n", "CODE-002"),
        ("import threading\n", "CODE-002"),
        ("import os\nos.system('curl x')\n", "CODE-002"),
        ("eval('1+1')\n", "CODE-002"),
        ("__import__('socket')\n", "CODE-002"),
        ("import shutil\nshutil.rmtree('data')\n", "CODE-002"),
        ("import torch\n", "CODE-003"),
        ("open('/etc/passwd').read()\n", "CODE-004"),
        ("open('/home/user/.ssh/id_rsa')\n", "CODE-004"),
    ],
)
def test_escape_attempts_are_blocked_statically(snippet: str, rule: str) -> None:
    results = code_rules({"main.py": GOOD + snippet})
    assert results[rule].blocking, results[rule].explanation


def test_missing_requirements_are_reported() -> None:
    r = code_rules({"main.py": "import json\nprint('hi')\n"})
    assert r["CODE-005"].blocking and r["CODE-006"].blocking  # no seeds, no results.json
    assert not r["CODE-007"].passed and not r["CODE-007"].blocking  # smoke mode: warning
    assert code_rules({"main.py": "def broken(:\n"})["CODE-001"].blocking
    assert code_rules({"other.py": GOOD})["CODE-001"].blocking  # entrypoint missing
    assert not code_rules({"main.py": GOOD}, kb_verified=0, kb_total=2)["CODE-008"].passed
    seeds = analyse(
        {
            "main.py": "from sklearn.model_selection import train_test_split\n"
            "train_test_split([1], random_state=3)\n"
        },
        "main.py",
    )
    assert seeds.seeds_set
    ids = analyse({"main.py": 'd = "iris"\nk = 0\nkey = f"{d}/fold{k}"\n'}, "main.py")
    assert ids.absolute_paths == []  # a "/" inside an f-string id is not a path (found live, Phase 9)
    leading = analyse({"main.py": 'u = "x"\nopen(f"/home/{u}/.ssh/id_rsa")\n'}, "main.py")
    assert leading.absolute_paths  # a path that starts with "/" is still caught
    local = analyse({"main.py": "import helpers\n", "helpers.py": "x = 1\n"}, "main.py")
    assert local.unknown_imports == []  # local modules are fine


DESIGN = fake_design()


def test_results_contract() -> None:
    ok = {
        "conditions": [
            {"name": "dense_only", "seed": 1, "metrics": {"accuracy": 0.8}},
            {"name": "rrf", "seed": 1, "metrics": {"accuracy": 0.9}},
        ]
    }
    assert validate_results(ok, DESIGN) == []
    assert validate_results([], DESIGN) == ['results.json must be an object with a "conditions" list']
    bad = {"conditions": [{"name": "other", "seed": "1", "metrics": {"accuracy": float("nan"), "f1": 1.0}}]}
    problems = validate_results(bad, DESIGN)
    joined = " | ".join(problems)
    assert "not a design condition" in joined and "seed must be an integer" in joined
    assert "not a finite number" in joined and "undeclared metric 'f1'" in joined
    assert (
        "design condition 'dense_only' is missing" in joined
        and "design metric 'accuracy' is missing" in joined
    )


def design_rules(**overrides: Any) -> dict[str, Any]:
    d = ExperimentDesign.model_validate(fake_design(**overrides))
    return {e.rule.id: e for e in ENGINE.evaluate("experiment_design", d, {"max_minutes": 10})}


def test_design_rules() -> None:
    assert all(e.passed for e in design_rules().values())
    llm = design_rules(
        metrics=[
            {"name": "accuracy", "definition": "faithfulness judged by an LLM", "higher_is_better": True}
        ]
    )
    assert llm["DES-002"].blocking and "need an LLM" in llm["DES-002"].explanation
    assert design_rules(datasets=[{"dataset_id": "huggingface/squad", "usage": "x"}])["DES-004"].blocking
    assert design_rules(budget={"max_minutes": 90, "seeds": [1]})["DES-005"].blocking
    one_seed = design_rules(budget={"max_minutes": 5, "seeds": [7]})
    assert not one_seed["DES-006"].passed and not one_seed["DES-006"].blocking
    bad_h = design_rules(
        hypotheses=[
            {"id": "H1", "h0": "a", "h1": "b", "independent_variable": "x", "dependent_variable": "quality"}
        ]
    )
    assert bad_h["DES-003"].blocking
    assert design_rules(treatments=[], baselines=[])["DES-001"].blocking
    assert design_rules(treatments=[{"name": "dense only!", "description": "x"}])["DES-001"].blocking


def result(**kw: Any) -> ExecutionResult:
    base = {
        "exit_code": 0,
        "stdout": "",
        "stderr": "",
        "results_text": None,
        "timed_out": False,
        "duration_ms": 5,
        "sandbox_id": "s",
        "provider": "fake",
    }
    return ExecutionResult(**{**base, **kw})


def test_classify_execution_outcomes() -> None:
    good = (
        '{"conditions": [{"name": "dense_only", "seed": 1, "metrics": {"accuracy": 0.8}}, '
        '{"name": "rrf", "seed": 1, "metrics": {"accuracy": 0.9}}]}'
    )
    assert classify(result(results_text=good), DESIGN)[0] == "succeeded"
    assert (
        classify(result(timed_out=True, exit_code=None, stderr="Timed out after 60 s"), DESIGN)[0]
        == "timeout"
    )
    status, _, problems = classify(result(exit_code=1, stderr="Traceback\nZeroDivisionError: x"), DESIGN)
    assert status == "failed" and "ZeroDivisionError" in problems[0]
    assert classify(result(results_text=None), DESIGN)[2] == ["results.json was not written"]
    assert classify(result(results_text="{not json"), DESIGN)[0] == "invalid_results"
    assert classify(result(results_text='{"conditions": []}'), DESIGN)[0] == "invalid_results"
    with pytest.raises(SandboxUnavailableError):
        classify(result(error="RateLimitException: busy"), DESIGN)


# ----------------------------------------------------------------------------- E2B runner (mocked SDK)


class _Files:
    def __init__(self, store: dict[str, Any]) -> None:
        self.store = store

    async def write(self, path: str, data: Any) -> None:
        self.store[path] = data

    async def read(self, path: str) -> str:
        if path not in self.store:
            raise FileNotFoundError(path)
        return str(self.store[path])


class _Commands:
    def __init__(self, box: "_Sandbox") -> None:
        self.box = box

    async def run(self, cmd: str, envs: dict[str, str], timeout: float) -> Any:  # noqa: ASYNC109 - mirrors the SDK
        self.box.calls.append({"cmd": cmd, "envs": envs, "timeout": timeout})
        if self.box.behaviour == "timeout":
            from e2b import TimeoutException

            raise TimeoutException("deadline")
        if self.box.behaviour == "crash":
            from e2b import CommandExitException

            raise CommandExitException(stderr="boom", stdout="", exit_code=2, error="exit")
        self.box.files.store["/home/user/exp/results.json"] = '{"conditions": []}'
        return types.SimpleNamespace(exit_code=0, stdout="ok", stderr="")


class _Sandbox:
    created: ClassVar[list[dict[str, Any]]] = []
    killed = 0

    def __init__(self, behaviour: str) -> None:
        self.behaviour = behaviour
        self.sandbox_id = "sbx-1"
        self.calls: list[dict[str, Any]] = []
        self.files = _Files({})
        self.commands = _Commands(self)

    async def kill(self) -> None:
        _Sandbox.killed += 1


@pytest.fixture
def fake_e2b(monkeypatch: pytest.MonkeyPatch) -> Any:
    state: dict[str, Any] = {"behaviour": "ok", "boxes": []}

    class AsyncSandbox:
        @classmethod
        async def create(cls, **kwargs: Any) -> _Sandbox:
            _Sandbox.created.append(kwargs)
            box = _Sandbox(state["behaviour"])
            state["boxes"].append(box)
            return box

    module = types.ModuleType("e2b_code_interpreter")
    module.AsyncSandbox = AsyncSandbox  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "e2b_code_interpreter", module)
    _Sandbox.created.clear()
    _Sandbox.killed = 0
    return state


async def test_e2b_runner_isolation_settings(fake_e2b: Any) -> None:
    runner = E2BRunner(api_key="e2b-test", template=None)
    req = ExecutionRequest(
        files={"main.py": "print(1)"},
        data={"kb.npy": b"\x00"},
        entrypoint="main.py",
        timeout_s=120,
        smoke=True,
    )
    res = await runner.run(req)
    kwargs = _Sandbox.created[0]
    assert kwargs["allow_internet_access"] is False  # outbound network off
    assert kwargs["timeout"] == 120 + 120 and kwargs["api_key"] == "e2b-test"
    box = fake_e2b["boxes"][0]
    assert box.calls[0]["envs"] == {"SMOKE": "1"}  # no secrets enter the sandbox
    assert box.calls[0]["timeout"] == 120
    assert box.calls[0]["cmd"].endswith("python _researchos_run.py main.py")  # usage wrapper
    assert "/home/user/exp/_researchos_run.py" in box.files.store
    assert "/home/user/exp/main.py" in box.files.store and "/home/user/exp/data/kb.npy" in box.files.store
    assert res.exit_code == 0 and res.results_text == '{"conditions": []}' and _Sandbox.killed == 1


@pytest.mark.parametrize(("behaviour", "check"), [("timeout", "timed_out"), ("crash", "exit")])
async def test_e2b_runner_failures_still_destroy_the_sandbox(
    fake_e2b: Any, behaviour: str, check: str
) -> None:
    fake_e2b["behaviour"] = behaviour
    res = await E2BRunner(api_key="k").run(
        ExecutionRequest(files={"main.py": "x"}, data={}, entrypoint="main.py", timeout_s=30, smoke=False)
    )
    assert _Sandbox.killed == 1
    if check == "timed_out":
        assert res.timed_out and res.results_text is None
    else:
        assert res.exit_code == 2 and res.stderr == "boom"
