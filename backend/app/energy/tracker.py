"""Energy of local compute per worker job (approved architecture §14).

What is measured and what is estimated:
- duration: measured (wall clock of the job);
- energy (kWh) and CO2e (kg): **estimated** by CodeCarbon for the worker process during the job
  (embeddings, reranking, PDF parsing, dataset export, report rendering, and the process idling while
  it waits for model APIs). CodeCarbon's method is stored with every measurement: on hardware without
  power counters it estimates CPU power from CPU load × a TDP value (its default TDP is generic and
  can overstate laptops), and RAM power from memory size;
- LLM API calls: tokens and latency are measured in `llm_calls`; their energy is **not estimated**
  (decision 2026-12-23: providers do not report it and the estimators do not cover the models used).

A failure of the tracker never fails the job: the measurement is skipped and logged.
"""

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from app.db.models import EnergyMeasurement, StageExecution, WorkflowRun
from app.db.session import Database

logger = logging.getLogger("researchos.energy")


@dataclass
class EnergyConfig:
    enabled: bool = True
    country_iso: str = "IND"


def _method(tracker: Any) -> tuple[str, dict[str, Any]]:
    from importlib.metadata import version

    cc_version = version("codecarbon")
    parts: list[str] = []
    details: dict[str, Any] = {"codecarbon": cc_version}
    for hw in getattr(tracker, "_hardware", []):
        name = type(hw).__name__
        if name == "CPU":
            mode, tdp, model = (
                getattr(hw, "_mode", "?"),
                getattr(hw, "_tdp", None),
                getattr(hw, "_model", "?"),
            )
            details.update({"cpu_mode": mode, "cpu_tdp_w": tdp, "cpu_model": model})
            parts.append(f"CPU {mode}" + (f" (TDP {tdp} W assumed)" if tdp and mode != "intel_rapl" else ""))
        elif name == "RAM":
            parts.append("RAM")
        elif name == "GPU":
            parts.append("GPU (NVML)")
    return f"codecarbon {cc_version}: " + " + ".join(parts or ["unknown"]), details


class JobEnergy:
    """Async context manager around one job; writes an `energy_measurements` row."""

    def __init__(self, db: Database, config: EnergyConfig, run_id: uuid.UUID | None, job_id: int) -> None:
        self.db, self.config, self.run_id, self.job_id = db, config, run_id, job_id
        self.tracker: Any = None
        self.t0 = 0.0
        self.started_at = datetime.now(UTC)

    async def __aenter__(self) -> "JobEnergy":
        self.t0 = time.perf_counter()
        self.started_at = datetime.now(UTC)
        if not (self.config.enabled and self.run_id):
            return self
        try:
            from codecarbon import OfflineEmissionsTracker

            def start() -> Any:
                t = OfflineEmissionsTracker(
                    country_iso_code=self.config.country_iso,
                    output_methods=[],  # record in Postgres only; no CSV files
                    log_level="error",
                    tracking_mode="process",
                    measure_power_secs=5,
                )
                t.start()
                return t

            self.tracker = await asyncio.to_thread(start)
        except Exception:
            logger.warning("energy tracker could not start; skipping this job's measurement", exc_info=True)
            self.tracker = None
        return self

    async def __aexit__(self, *exc: object) -> None:
        if self.tracker is None or self.run_id is None:
            return
        duration = time.perf_counter() - self.t0
        try:
            emissions = await asyncio.to_thread(self.tracker.stop)
            data = self.tracker.final_emissions_data
            method, details = _method(self.tracker)
            details.update(
                {"cpu_power_w": data.cpu_power, "ram_power_w": data.ram_power, "grid": data.country_name}
            )
            async with self.db.system_transaction(actor_type="agent", actor_id="energy-meter") as s:
                run = await s.get(WorkflowRun, self.run_id)
                if run is None:
                    return
                stages = (
                    await s.scalars(
                        select(StageExecution.stage)
                        .where(
                            StageExecution.run_id == self.run_id, StageExecution.started_at >= self.started_at
                        )
                        .order_by(StageExecution.started_at)
                    )
                ).all()
                s.add(
                    EnergyMeasurement(
                        project_id=run.project_id,
                        owner_id=run.owner_id,
                        run_id=run.id,
                        job_id=self.job_id,
                        scope="worker_job",
                        stages=list(dict.fromkeys(str(getattr(st, "value", st)) for st in stages)),
                        duration_s=duration,
                        energy_kwh=float(data.energy_consumed) if data.energy_consumed is not None else None,
                        emissions_kg=float(emissions) if emissions is not None else None,
                        method=method,
                        country_iso=self.config.country_iso,
                        details=details,
                    )
                )
        except Exception:
            logger.warning("energy measurement failed; job result unaffected", exc_info=True)
