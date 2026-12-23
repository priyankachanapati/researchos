"""Phase 7 on real Postgres: a successful full run is analysed automatically, fabricated numbers
are repaired, re-analysis can be started on its own, failed runs are never analysed, and
analyses stay private."""

import json

import pytest
from sqlalchemy import select

from app.db.models import AgentEvent, ResultAnalysis, RuleEvaluationRow, WorkflowRun
from app.db.session import Database
from app.orchestration.service import WorkflowError, cancel_run, start_run

from .conftest import (
    OPTS,
    FakeLLM,
    FakeRunner,
    approve_gate,
    drain,
    fake_experiments,
    finish_experiment,
    select_first_gap,
    valid_plan,
)

pytestmark = pytest.mark.db

ITEMS = 24
CONTROL = [1.0 if i % 3 else 0.0 for i in range(ITEMS)]  # 16 of 24 right
TREATMENT = [1.0 if (i % 3 or i < 15) else 0.0 for i in range(ITEMS)]  # 21 of 24 right


def per_item_results() -> str:
    rows = [
        {
            "name": name,
            "seed": 1,
            "metrics": {"accuracy": sum(vals) / ITEMS},
            "per_item": {f"q{i}": {"accuracy": v} for i, v in enumerate(vals)},
        }
        for name, vals in (("dense_only", CONTROL), ("rrf", TREATMENT))
    ]
    return json.dumps({"conditions": rows, "notes": "fake per-item run"})


class PerItemRunner(FakeRunner):
    async def run(self, request):  # type: ignore[no-untyped-def]
        res = await super().run(request)
        if res.results_text is not None:
            res.results_text = per_item_results()
        return res


FABRICATED = {
    "summary": "Fusion improved accuracy by 35%, a significant gain.",
    "findings": [
        {
            "hypothesis_id": "H1",
            "comparison_id": "rrf_vs_dense_only:accuracy",
            "expected_direction": "increase",
            "verdict": "supported",
            "interpretation": "Accuracy reached 0.97.",
        }
    ],
    "unexpected_outcomes": [],
    "limitations": ["One seed."],
    "conclusions": ["Fusion is better."],
}


async def _complete(database: Database, make_runner, llm: FakeLLM, sandbox: FakeRunner):  # type: ignore[no-untyped-def]
    from .conftest import make_user_project

    user, project_id = await make_user_project(database)
    run = await start_run(database, user, project_id, OPTS)
    cm = make_runner(llm, None, fake_experiments(runner=sandbox))
    runner = await cm.__aenter__()
    await drain(runner, run.id)
    await approve_gate(database, user, run.id, "plan")
    await drain(runner, run.id)
    await select_first_gap(database, user, run.id)
    await drain(runner, run.id)
    await finish_experiment(database, user, runner, run.id)
    return user, project_id, run.id, cm, runner


async def test_run_is_analysed_with_repair(database: Database, make_runner) -> None:  # type: ignore[no-untyped-def]
    llm = FakeLLM([valid_plan()], results_script=[FABRICATED])
    user, project_id, run_id, cm, _ = await _complete(database, make_runner, llm, PerItemRunner())
    await cm.__aexit__(None, None, None)
    async with database.user_transaction(user) as s:
        run = await s.get(WorkflowRun, run_id)
        rows = (await s.scalars(select(ResultAnalysis).where(ResultAnalysis.project_id == project_id))).all()
        events = (
            await s.scalars(select(AgentEvent).where(AgentEvent.run_id == run_id).order_by(AgentEvent.id))
        ).all()
        evals = (
            await s.scalars(select(RuleEvaluationRow).where(RuleEvaluationRow.target_id == rows[0].id))
        ).all()
    assert run is not None and run.status == "completed" and run.completed_through == "report"
    assert len(rows) == 1 and rows[0].rules_passed
    comp = rows[0].statistics["comparisons"][0]
    assert comp["unit"] == "item" and comp["n"] == ITEMS and comp["test"] == "McNemar exact test"
    assert comp["discordant"] == {"control_only": 0, "treatment_only": 5} and not comp["significant"]
    # first draft invented numbers and claimed significance; the repair removed both
    assert rows[0].content["repairs"] == [["RES-001", "RES-002", "RES-003"]]
    assert llm.calls.count("ResultsAnalysisDraft") == 2
    repair = next(e for e in events if e.type == "rules.repair" and e.stage == "results")
    assert "RES-001" in repair.message
    assert next(e for e in events if e.type == "analysis.created").message.startswith(
        "Results analysis v1: 0 of 1 comparison(s) significant"
    )
    assert {e.rule_id for e in evals} == {f"RES-00{i}" for i in range(1, 8)}

    other = await database_user(database)
    async with database.user_transaction(other) as s:
        assert (await s.scalars(select(ResultAnalysis))).all() == []  # RLS


async def database_user(database: Database):  # type: ignore[no-untyped-def]
    from .conftest import make_user_project

    user, _ = await make_user_project(database)
    return user


async def test_reanalysis_and_failed_runs(database: Database, make_runner) -> None:  # type: ignore[no-untyped-def]
    llm = FakeLLM([valid_plan()])
    user, project_id, _, cm, _ = await _complete(database, make_runner, llm, FakeRunner())
    await cm.__aexit__(None, None, None)

    again = await start_run(database, user, project_id, OPTS, "analysis")
    assert again.config["start_from"] == "analysis" and again.config["stages"] == ["results", "report"]
    llm2 = FakeLLM([valid_plan()])
    async with make_runner(llm2, None, fake_experiments()) as runner:
        await drain(runner, again.id)
    assert llm2.calls == [
        "ResultsAnalysisDraft",
        "ReportDraft",
        "AttributionJudgement",
    ]  # nothing earlier redone
    async with database.user_transaction(user) as s:
        versions = (
            await s.scalars(
                select(ResultAnalysis.version)
                .where(ResultAnalysis.project_id == project_id)
                .order_by(ResultAnalysis.version)
            )
        ).all()
        first = await s.scalar(
            select(ResultAnalysis).where(ResultAnalysis.version == 1, ResultAnalysis.project_id == project_id)
        )
    assert versions == [1, 2]
    comp = first.statistics["comparisons"][0]  # type: ignore[union-attr]
    assert comp["unit"] == "seed" and comp["n"] == 1 and comp["test"] is None  # one seed: no test possible

    # a project whose full run failed has nothing to analyse
    llm3 = FakeLLM([valid_plan()])
    user3, project3, run3, cm3, _ = await _complete(database, make_runner, llm3, FakeRunner(fail_full=True))
    await cm3.__aexit__(None, None, None)
    async with database.user_transaction(user3) as s:
        r = await s.get(WorkflowRun, run3)
        assert r is not None and r.status == "failed"
        assert (await s.scalars(select(ResultAnalysis))).all() == []
    assert "ResultsAnalysisDraft" not in llm3.calls
    with pytest.raises(WorkflowError) as exc:
        await start_run(database, user3, project3, OPTS, "analysis")
    assert exc.value.status_code == 409 and "successfully" in exc.value.message
    auto = await start_run(database, user3, project3, OPTS)
    assert auto.config["start_from"] == "coding"  # the approved design still needs a good run
    await cancel_run(database, user3, auto.id)
