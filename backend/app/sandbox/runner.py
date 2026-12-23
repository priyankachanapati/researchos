"""Isolated execution of generated experiment code.

Generated code NEVER runs on the API or worker hosts. `E2BRunner` starts a fresh E2B
microVM per execution with outbound network disabled (`allow_internet_access=False`),
writes the code and the dataset files, runs the entrypoint with a hard timeout, reads
`results.json`, and always destroys the sandbox. No secrets or API keys are passed into
the sandbox: its only environment variables are SMOKE and SEED_LIST.

`SandboxRunner` is a protocol so tests can use a fake; the security properties above are
also checked live by tests/sandbox/test_e2b_live.py when an E2B key is configured.
"""

import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

logger = logging.getLogger("researchos.sandbox")

WORKDIR = "/home/user/exp"
TAIL = 8000


USAGE_WRAPPER = "_researchos_run.py"
USAGE_FILE = "_researchos_usage.json"
# Platform code (not generated): runs the entrypoint and records CPU time and peak memory measured
# by the kernel (getrusage) for the experiment process and its children.
WRAPPER_SOURCE = """import json, resource, runpy, sys, time
entry = sys.argv[1]
sys.argv = [entry]
t0 = time.time()
try:
    runpy.run_path(entry, run_name="__main__")
finally:
    me, kids = resource.getrusage(resource.RUSAGE_SELF), resource.getrusage(resource.RUSAGE_CHILDREN)
    with open("_researchos_usage.json", "w") as f:
        json.dump({"cpu_seconds": me.ru_utime + me.ru_stime + kids.ru_utime + kids.ru_stime,
                   "peak_mem_mb": max(me.ru_maxrss, kids.ru_maxrss) / 1024,
                   "wall_s": time.time() - t0}, f)
"""


@dataclass
class ExecutionRequest:
    files: dict[str, str]  # relative path -> source code
    data: dict[str, bytes]  # relative path under data/ -> bytes
    entrypoint: str
    timeout_s: int
    smoke: bool


@dataclass
class ExecutionResult:
    exit_code: int | None
    stdout: str
    stderr: str
    results_text: str | None
    timed_out: bool
    duration_ms: int
    sandbox_id: str | None
    provider: str
    error: str | None = None  # infrastructure error (sandbox could not start, etc.)
    extra: dict[str, Any] = field(default_factory=dict)
    cpu_seconds: float | None = None  # measured in the sandbox (getrusage)
    peak_mem_mb: float | None = None


class SandboxRunner(Protocol):
    provider: str

    async def run(self, request: ExecutionRequest) -> ExecutionResult: ...


def _tail(text: str) -> str:
    return text[-TAIL:] if text else ""


class E2BRunner:
    provider = "e2b"

    def __init__(self, *, api_key: str, template: str | None = None) -> None:
        self._api_key = api_key
        self._template = template

    async def run(self, request: ExecutionRequest) -> ExecutionResult:
        from e2b import CommandExitException, TimeoutException
        from e2b_code_interpreter import AsyncSandbox  # type: ignore[import-untyped]

        started = time.perf_counter()
        sandbox = None
        try:
            sandbox = await AsyncSandbox.create(
                template=self._template,
                timeout=request.timeout_s + 120,  # sandbox lifetime: run budget + setup margin
                allow_internet_access=False,
                api_key=self._api_key,
                metadata={"purpose": "researchos-experiment"},
            )
            for path, content in request.files.items():
                await sandbox.files.write(f"{WORKDIR}/{path}", content)
            await sandbox.files.write(f"{WORKDIR}/{USAGE_WRAPPER}", WRAPPER_SOURCE)
            for path, blob in request.data.items():
                await sandbox.files.write(f"{WORKDIR}/data/{path}", blob)
            envs = {"SMOKE": "1" if request.smoke else "0"}
            try:
                res = await sandbox.commands.run(
                    f"cd {WORKDIR} && python {USAGE_WRAPPER} {request.entrypoint}",
                    envs=envs,
                    timeout=request.timeout_s,
                )
                exit_code, stdout, stderr, timed_out = res.exit_code, res.stdout, res.stderr, False
            except CommandExitException as exc:
                exit_code, stdout, stderr, timed_out = exc.exit_code, exc.stdout, exc.stderr, False
            except TimeoutException:
                exit_code, stdout, stderr, timed_out = (
                    None,
                    "",
                    f"Timed out after {request.timeout_s} s",
                    True,
                )
            results_text = None
            if not timed_out:
                try:
                    results_text = await sandbox.files.read(f"{WORKDIR}/results.json")
                except Exception:  # missing file is reported by validation
                    results_text = None
            usage: dict[str, Any] = {}
            try:
                usage = json.loads(await sandbox.files.read(f"{WORKDIR}/{USAGE_FILE}"))
            except Exception:  # timed out or killed before the wrapper wrote it
                usage = {}
            return ExecutionResult(
                exit_code,
                _tail(stdout),
                _tail(stderr),
                results_text,
                timed_out,
                round((time.perf_counter() - started) * 1000),
                sandbox.sandbox_id,
                self.provider,
                cpu_seconds=usage.get("cpu_seconds"),
                peak_mem_mb=usage.get("peak_mem_mb"),
            )
        except Exception as exc:  # sandbox could not be created or reached
            return ExecutionResult(
                None,
                "",
                "",
                None,
                False,
                round((time.perf_counter() - started) * 1000),
                getattr(sandbox, "sandbox_id", None),
                self.provider,
                error=f"{type(exc).__name__}: {str(exc)[:300]}",
            )
        finally:
            if sandbox is not None:
                try:
                    await sandbox.kill()
                except Exception as exc:  # best effort: E2B also expires it at `timeout`
                    logger.warning("could not kill sandbox %s: %s", sandbox.sandbox_id, type(exc).__name__)


def parse_json(text: str | None) -> tuple[Any, str | None]:
    if text is None:
        return None, "results.json was not written"
    try:
        return json.loads(text), None
    except json.JSONDecodeError as exc:
        return None, f"results.json is not valid JSON ({exc.msg})"
