"""Number matching (RES-001): every number in the analysis text must come from the data.

Allowed sources: values in results.json, the computed statistics and the approved design
(seeds, budgets, alpha, constants named in it). A number in the text matches a source value
when the value rounds to it at the precision the text uses; percentages also match a value
×100 (so 0.048 may be written as 4.8%); signs may be dropped ("fell by 0.05" for −0.05).
A threshold such as "p < 0.01" matches when some computed p-value lies below it.
Integers in the text must match exactly unless the source value is at least 1, so 0.97 can
never be written as "1".
"""

import math
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

_NUMBER = re.compile(
    r"(?P<cmp>[<>≤≥]=?\s*)?(?<![\w.])(?P<num>[-−]?\d+(?:,\d{3})*(?:\.\d+)?(?:[eE][-−+]?\d+)?)"
    r"(?P<pct>\s?(?:%|percent\b))?(?![0-9]|\.[0-9]|[A-WYZa-wyz_])"
)
_P_THRESHOLDS = (0.05, 0.01, 0.001, 0.0001)
_ADJUSTED_P = re.compile(
    r"(?:Holm|Bonferroni)?[- \u2011]?adjusted\s+p(?:[- \u2011]?values?)?\s*(?:=|of|was|is|:|≈|~)?\s*"
    r"(?P<cmp>[<≤]\s*)?(?P<num>[-−]?\d+(?:\.\d+)?(?:[eE][-−+]?\d+)?)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Mismatch:
    text: str
    field: str


def collect_values(obj: Any, out: set[float] | None = None) -> set[float]:
    """Every finite number anywhere in a JSON-like object, plus numbers written inside strings."""
    out = set() if out is None else out
    if isinstance(obj, bool):
        return out
    if isinstance(obj, int | float):
        if math.isfinite(obj):
            out.add(float(obj))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            collect_values(k, out)
            collect_values(v, out)
    elif isinstance(obj, list | tuple):
        for v in obj:
            collect_values(v, out)
    elif isinstance(obj, str):
        for m in _NUMBER.finditer(obj):
            value = _parse(m.group("num"))
            if value is not None:
                out.add(value)
    return out


def _parse(token: str) -> float | None:
    try:
        return float(token.replace("−", "-").replace(",", ""))
    except ValueError:
        return None


def _decimals(token: str) -> int:
    mantissa = re.split(r"[eE]", token)[0]
    return len(mantissa.split(".")[1]) if "." in mantissa else 0


def _matches(token: str, value: float, allowed: Iterable[float]) -> bool:
    if "e" in token.lower():  # scientific notation: compare to 2 significant figures
        mantissa, exponent = re.split(r"[eE]", token.replace("−", "-"))
        digits = len(mantissa.split(".")[1]) if "." in mantissa else 0
        tol = 0.5 * 10 ** (int(exponent) - digits) * (1 + 1e-9)  # rounding at the written precision
        return any(v != 0 and abs(abs(v) - abs(value)) <= tol for v in allowed)
    d = _decimals(token)
    tol = 0.5 * 10 ** (-d) + 1e-12
    target = abs(value)
    for v in allowed:
        a = abs(v)
        if d == 0 and a < 1:
            if a == target:
                return True
            continue
        if abs(a - target) <= tol:
            return True
    return False


def unmatched_numbers(
    texts: dict[str, str],
    allowed: set[float],
    p_values: Iterable[float],
    percent_sources: set[float] | None = None,
    adjusted_p_values: Iterable[float] | None = None,
) -> list[Mismatch]:
    """Numbers in `texts` (field name → text) that match no allowed value.

    `percent_sources` are the values that may be written ×100 as a percentage (metric values,
    means and differences); confidence bounds or test statistics may not be turned into
    percentages. Defaults to every allowed value.
    """
    pct_allowed = {v * 100 for v in (allowed if percent_sources is None else percent_sources)}
    ps = [p for p in p_values if p is not None]
    bad: list[Mismatch] = []
    adjusted = [p for p in (adjusted_p_values or []) if p is not None]
    if adjusted_p_values is not None:
        # a value labelled "adjusted p" must be an adjusted p-value, not the raw one
        for field, text in texts.items():
            for m in _ADJUSTED_P.finditer(text or ""):
                value = _parse(m.group("num"))
                if value is None:
                    continue
                if m.group("cmp"):
                    ok = any(p < value for p in adjusted)
                else:
                    ok = _matches(m.group("num"), value, set(adjusted))
                if not ok:
                    bad.append(Mismatch(f"adjusted p {m.group('num')}", field))
    for field, text in texts.items():
        for m in _NUMBER.finditer(text or ""):
            token = m.group("num")
            value = _parse(token)
            if value is None:
                continue
            cmp = (m.group("cmp") or "").strip()
            if cmp in ("<", "≤", "<=") and any(abs(value - t) < 1e-12 for t in _P_THRESHOLDS):
                if not any(p < value for p in ps):  # "p < 0.01" needs a p-value below 0.01
                    bad.append(Mismatch(m.group(0).strip(), field))
                continue
            pool = pct_allowed | allowed if m.group("pct") else allowed
            if not _matches(token, value, pool):
                bad.append(Mismatch(m.group(0).strip(), field))
    return bad
