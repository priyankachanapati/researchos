"""The results contract between generated experiment code and the platform.

Every experiment writes `results.json` in its working directory:

    {"conditions": [{"name": "<condition>", "seed": <int>, "metrics": {"<metric>": <number>, ...}}, ...],
     "notes": "<optional free text>"}

`validate_results` checks the file against the approved design: every design condition and
metric must appear, values must be finite numbers, and nothing undeclared may be reported.
Phase 7's number-matching rule relies on these values being the single source of truth.
"""

import math
from typing import Any

CONTRACT_TEXT = """Write results.json in the working directory with exactly this shape:
{"conditions": [{"name": "<condition name from the design>", "seed": <int>,
                 "metrics": {"<metric name from the design>": <finite number>, ...}}, ...],
 "notes": "<optional>"}
One entry per (condition, seed). Use exactly the condition and metric names of the design."""


def design_conditions(design: dict[str, Any]) -> list[str]:
    names = [design.get("control", {}).get("name", "")] + [
        t.get("name", "") for t in design.get("treatments", [])
    ]
    return [n for n in names if n]


def design_metrics(design: dict[str, Any]) -> list[str]:
    return [m.get("name", "") for m in design.get("metrics", []) if m.get("name")]


def validate_results(results: Any, design: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    if not isinstance(results, dict) or not isinstance(results.get("conditions"), list):
        return ['results.json must be an object with a "conditions" list']
    conditions = design_conditions(design)
    metrics = design_metrics(design)
    seen_conditions: set[str] = set()
    seen_metrics: set[str] = set()
    for i, entry in enumerate(results["conditions"], start=1):
        if not isinstance(entry, dict):
            problems.append(f"conditions[{i}] is not an object")
            continue
        name, seed, values = entry.get("name"), entry.get("seed"), entry.get("metrics")
        if name not in conditions:
            problems.append(
                f"conditions[{i}].name {name!r} is not a design condition ({', '.join(conditions)})"
            )
        else:
            seen_conditions.add(name)
        if not isinstance(seed, int) or isinstance(seed, bool):
            problems.append(f"conditions[{i}].seed must be an integer")
        if not isinstance(values, dict) or not values:
            problems.append(f"conditions[{i}].metrics must be a non-empty object")
            continue
        for metric, value in values.items():
            if metric not in metrics:
                problems.append(f"conditions[{i}] reports undeclared metric {metric!r}")
            elif not isinstance(value, int | float) or isinstance(value, bool) or not math.isfinite(value):
                problems.append(f"conditions[{i}].metrics.{metric} is not a finite number")
            else:
                seen_metrics.add(metric)
    if not results["conditions"]:
        problems.append("results.json has no conditions")
    for c in conditions:
        if c not in seen_conditions:
            problems.append(f"design condition {c!r} is missing from results.json")
    for m in metrics:
        if m not in seen_metrics:
            problems.append(f"design metric {m!r} is missing from results.json")
    return problems[:20]
