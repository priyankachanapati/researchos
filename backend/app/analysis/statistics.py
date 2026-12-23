"""Deterministic statistics over a validated results.json (Phase 7).

Every number the Results Analysis agent may write comes from here or from results.json; the
agent interprets, it never computes. Nothing is sampled, so the same results always give the
same statistics.

Unit of analysis
- **item**: when both conditions report `per_item` values for a metric, values are averaged
  per item over seeds and the conditions are paired item by item (the design's "per-query"
  analysis).
- **seed**: otherwise conditions are paired by seed (few units: low power, flagged).

Tests (two-sided, every treatment against the control, per metric)
- binary per-item metrics (all values 0/1): exact McNemar test on the discordant pairs;
- otherwise: paired t-test, with the Wilcoxon signed-rank test as a robustness check (n ≥ 6).
P-values are Holm-adjusted across all comparisons; "significant" means adjusted p < alpha.
"""

import math
import re
from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy import stats  # type: ignore[import-untyped]

from app.experiments.contract import design_metrics

DEFAULT_ALPHA = 0.05
CONFIDENCE_LEVEL = 0.95
_PER_ITEM_TEST = re.compile(
    r"per[-\u2010\u2011\u2012\u2013\s]?(?:quer(?:y|ies)|items?|questions?|examples?|samples?|instances?|documents?)",
    re.IGNORECASE,
)
LOW_POWER_UNITS = 5


@dataclass
class _Series:
    """Paired values of one metric for control and one treatment."""

    unit: str  # item | seed
    ids: list[str]
    control: np.ndarray
    treatment: np.ndarray


def design_alpha(design: dict[str, Any]) -> float:
    text = str(design.get("statistical_test", ""))
    m = re.search(r"(?:alpha|α)\s*(?:=|:|of)?\s*(0?\.\d+)", text, re.IGNORECASE)
    if m:
        value = float(m.group(1))
        if 0 < value < 0.5:
            return value
    return DEFAULT_ALPHA


def _r(x: float | None, digits: int = 6) -> float | None:
    if x is None or not math.isfinite(x):
        return None
    return round(float(x), digits)


def _sig(x: float | None, digits: int = 6) -> float | None:
    """Round to significant digits (p-values can be tiny)."""
    if x is None or not math.isfinite(x):
        return None
    return float(f"{x:.{digits}g}")


def _flat(values: np.ndarray) -> bool:
    """True when every value is the same up to floating-point noise."""
    if len(values) == 0:
        return True
    scale = max(1.0, float(np.max(np.abs(values))))
    return float(np.ptp(values)) <= 1e-9 * scale


def percent_sources(statistics: dict[str, Any], results: dict[str, Any]) -> set[float]:
    """Values that may be quoted as percentages: metric values, means and mean differences."""
    out = {float(v) for e in results.get("conditions", []) for v in (e.get("metrics") or {}).values()}
    out.add(float(statistics.get("confidence_level", CONFIDENCE_LEVEL)))  # "95% CI"
    out |= {d["mean"] for d in statistics["descriptives"] if d.get("mean") is not None}
    for c in statistics["comparisons"]:
        out |= {c[k] for k in ("control_mean", "treatment_mean", "mean_difference") if c.get(k) is not None}
    return out


def _ci(values: np.ndarray, level: float = 0.95) -> tuple[float | None, float | None]:
    n = len(values)
    if n < 2:
        return None, None
    if _flat(values):
        m = float(np.mean(values))
        return m, m
    sd = float(np.std(values, ddof=1))
    half = float(stats.t.ppf(0.5 + level / 2, n - 1)) * sd / math.sqrt(n)
    m = float(np.mean(values))
    return m - half, m + half


def _seed_values(results: dict[str, Any], condition: str, metric: str) -> dict[int, float]:
    out: dict[int, float] = {}
    for entry in results.get("conditions", []):
        if entry.get("name") == condition and metric in (entry.get("metrics") or {}):
            out[int(entry["seed"])] = float(entry["metrics"][metric])
    return out


def _item_values(results: dict[str, Any], condition: str, metric: str) -> dict[str, float]:
    """Per-item metric averaged over the seeds in which the item was evaluated."""
    acc: dict[str, list[float]] = {}
    for entry in results.get("conditions", []):
        if entry.get("name") != condition:
            continue
        for item_id, values in (entry.get("per_item") or {}).items():
            if metric in values:
                acc.setdefault(str(item_id), []).append(float(values[metric]))
    return {k: float(np.mean(v)) for k, v in acc.items()}


def _paired(results: dict[str, Any], control: str, treatment: str, metric: str) -> _Series:
    ci, ti = _item_values(results, control, metric), _item_values(results, treatment, metric)
    common = sorted(set(ci) & set(ti))
    if len(common) >= 2:
        return _Series(
            "item",
            common,
            np.array([ci[k] for k in common]),
            np.array([ti[k] for k in common]),
        )
    cs, ts = _seed_values(results, control, metric), _seed_values(results, treatment, metric)
    seeds = sorted(set(cs) & set(ts))
    return _Series(
        "seed",
        [str(s) for s in seeds],
        np.array([cs[s] for s in seeds]),
        np.array([ts[s] for s in seeds]),
    )


def _is_binary(*arrays: np.ndarray) -> bool:
    return all(np.isin(a, (0.0, 1.0)).all() for a in arrays)


def _test(series: _Series) -> dict[str, Any]:
    c, t = series.control, series.treatment
    n = len(c)
    d = t - c
    out: dict[str, Any] = {"test": None, "statistic": None, "p_value": None, "note": None}
    if n < 2:
        out["note"] = f"only {n} paired unit(s): no test is possible"
        return out
    if _flat(d) and abs(float(np.mean(d))) <= 1e-9 * max(1.0, float(np.max(np.abs(c)))):
        out.update(test="none", p_value=1.0, note="the two conditions gave identical values on every unit")
        return out
    if series.unit == "item" and _is_binary(c, t):
        b = int(np.sum((c == 1) & (t == 0)))  # control right, treatment wrong
        k = int(np.sum((c == 0) & (t == 1)))  # treatment right, control wrong
        res = stats.binomtest(k, b + k, 0.5)
        out.update(
            test="McNemar exact test",
            statistic=None,
            p_value=float(res.pvalue),
            discordant={"control_only": b, "treatment_only": k},
        )
        return out
    if _flat(d):
        out.update(
            test="none",
            note="every unit differs by the same amount, so a t-test is undefined",
        )
        return out
    tt = stats.ttest_rel(t, c)
    out.update(test="paired t-test", statistic=float(tt.statistic), p_value=float(tt.pvalue), df=n - 1)
    if n >= 6 and np.count_nonzero(d) >= 6:
        w = stats.wilcoxon(t, c, zero_method="wilcox")
        out["wilcoxon_p"] = float(w.pvalue)
    return out


def _holm(p_values: list[float | None]) -> list[float | None]:
    indexed = [(p, i) for i, p in enumerate(p_values) if p is not None]
    m = len(indexed)
    adjusted: list[float | None] = [None] * len(p_values)
    running = 0.0
    for rank, (p, i) in enumerate(sorted(indexed)):
        running = max(running, min(1.0, (m - rank) * p))
        adjusted[i] = running
    return adjusted


def compute_statistics(design: dict[str, Any], results: dict[str, Any]) -> dict[str, Any]:
    control = (design.get("control") or {}).get("name", "")
    treatments = [t.get("name", "") for t in design.get("treatments", []) if t.get("name")]
    conditions = [control, *treatments]
    metrics = design_metrics(design)
    better = {m.get("name"): bool(m.get("higher_is_better", True)) for m in design.get("metrics", [])}
    alpha = design_alpha(design)
    warnings: list[str] = []

    descriptives: list[dict[str, Any]] = []
    for cond in conditions:
        for metric in metrics:
            seeds = _seed_values(results, cond, metric)
            items = _item_values(results, cond, metric)
            unit_values = np.array(list(items.values()) if len(items) >= 2 else list(seeds.values()))
            lo, hi = _ci(unit_values)
            seed_arr = np.array(list(seeds.values()))
            descriptives.append(
                {
                    "condition": cond,
                    "metric": metric,
                    "unit": "item" if len(items) >= 2 else "seed",
                    "n": len(unit_values),
                    "mean": _r(float(np.mean(unit_values))) if len(unit_values) else None,
                    "sd": _r(float(np.std(unit_values, ddof=1))) if len(unit_values) > 1 else None,
                    "ci95_low": _r(lo),
                    "ci95_high": _r(hi),
                    "seed_values": {str(k): _r(v) for k, v in sorted(seeds.items())},
                    "seed_mean": _r(float(np.mean(seed_arr))) if len(seed_arr) else None,
                }
            )
            if len(seed_arr) > 1 and _flat(seed_arr) and not items:
                warnings.append(
                    f"{cond} / {metric}: every seed gave the same value, so seeds are not independent "
                    "replicates."
                )

    comparisons: list[dict[str, Any]] = []
    for treat in treatments:
        for metric in metrics:
            series = _paired(results, control, treat, metric)
            d = series.treatment - series.control
            n = len(d)
            mean_c = float(np.mean(series.control)) if n else math.nan
            mean_t = float(np.mean(series.treatment)) if n else math.nan
            diff = mean_t - mean_c
            lo, hi = _ci(d)
            sd_d = float(np.std(d, ddof=1)) if n > 1 and not _flat(d) else math.nan
            test = _test(series)
            comparisons.append(
                {
                    "id": f"{treat}_vs_{control}:{metric}",
                    "metric": metric,
                    "control": control,
                    "treatment": treat,
                    "higher_is_better": better.get(metric, True),
                    "unit": series.unit,
                    "n": n,
                    "control_mean": _r(mean_c),
                    "treatment_mean": _r(mean_t),
                    "mean_difference": _r(diff),
                    "difference_ci95_low": _r(lo),
                    "difference_ci95_high": _r(hi),
                    "relative_difference_pct": _r(100 * diff / abs(mean_c), 4) if mean_c else None,
                    "ratio": _r(mean_t / mean_c, 4) if mean_c else None,
                    "effect_size_dz": _r(diff / sd_d, 4) if sd_d and math.isfinite(sd_d) else None,
                    **{
                        k: (_sig(v) if k in ("p_value", "wilcoxon_p") else _r(v))
                        if isinstance(v, float)
                        else v
                        for k, v in test.items()
                    },
                }
            )
            if series.unit == "seed" and n < LOW_POWER_UNITS:
                warnings.append(
                    f"{treat} vs {control} on {metric}: only {n} seed-level pair(s); the test has "
                    "little power. Report per-item values to test over items."
                )

    seed_level = sorted({c["metric"] for c in comparisons if c["unit"] == "seed"})
    if seed_level and _PER_ITEM_TEST.search(str(design.get("statistical_test", ""))):
        warnings.append(
            "The design names a per-item test, but results.json has no per-item values for "
            + ", ".join(seed_level)
            + ", so those comparisons were tested over seeds instead of over items."
        )

    adjusted = _holm([c.get("p_value") if c.get("test") not in (None, "none") else None for c in comparisons])
    for comp, p_adj in zip(comparisons, adjusted, strict=True):
        comp["p_adjusted"] = _sig(p_adj) if p_adj is not None else None
        diff = comp["mean_difference"] or 0.0
        comp["direction"] = "higher" if diff > 0 else "lower" if diff < 0 else "no_difference"
        comp["significant"] = bool(p_adj is not None and p_adj < alpha)
        comp["treatment_better"] = (
            None
            if comp["direction"] == "no_difference"
            else (comp["direction"] == "higher") == comp["higher_is_better"]
        )

    return {
        "alpha": alpha,
        "confidence_level": CONFIDENCE_LEVEL,
        "correction": "Holm",
        "control": control,
        "treatments": treatments,
        "metrics": metrics,
        "design_test": design.get("statistical_test", ""),
        "descriptives": descriptives,
        "comparisons": comparisons,
        "warnings": warnings,
    }


def hypothesis_comparisons(design: dict[str, Any], statistics: dict[str, Any]) -> dict[str, list[str]]:
    """Which comparisons test each hypothesis: hypothesis → dependent variable → metric."""
    dv_metric = {
        dv.get("name"): dv.get("metric") for dv in design.get("dependent_variables", []) if dv.get("name")
    }
    out: dict[str, list[str]] = {}
    for h in design.get("hypotheses", []):
        metric = dv_metric.get(h.get("dependent_variable"), h.get("dependent_variable"))
        out[str(h.get("id"))] = [c["id"] for c in statistics["comparisons"] if c["metric"] == metric]
    return out
