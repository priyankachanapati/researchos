"""Confidence scoring and refusal — the documented methodology (docs/RAG_ARCHITECTURE.md).

Inputs
- relevance(p) = sigmoid(cross-encoder logit) for each retrieved passage, in [0, 1]
- top      = max relevance over the retrieved passages
- support  = number of passages with relevance >= τ_support          (corroboration)
- coverage = share of the answer's non-whitespace characters inside
             text segments that carry at least one citation          (groundedness)
- verified = share of citations whose cited text is found verbatim
             in the passage it points to                              (citation validity)

Scores
- retrieval confidence  R = 0.70 · top + 0.30 · min(support, 3) / 3
- answer confidence     A = 0.60 · top + 0.15 · min(support, 3) / 3 + 0.25 · coverage · verified
  (R is reported for retrieval-only responses; A once an answer has been generated.)

Decisions
- Refuse before generation when top < τ_refuse: the KB does not contain sufficiently
  relevant evidence, so no answer is generated (and no tokens are spent).
- Labels: high ≥ τ_high, medium ≥ τ_medium, otherwise low.

τ_refuse and τ_support are calibrated on the labelled evaluation set
(app/rag/eval/kb_eval.jsonl) by `python -m app.rag.cli eval --write-calibration`, which
writes calibration.json. Until then the defaults below apply and are reported as such.
"""

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from app.rag.retrieval import Passage

CALIBRATION_FILE = Path(__file__).with_name("calibration.json")
METHOD_VERSION = "kb-confidence-v1"


@dataclass(frozen=True)
class Thresholds:
    refuse_below: float = 0.30
    support: float = 0.50
    high: float = 0.75
    medium: float = 0.50
    calibrated: bool = False
    calibration_note: str = "defaults (not yet calibrated)"


def load_thresholds(path: Path = CALIBRATION_FILE) -> Thresholds:
    if not path.exists():
        return Thresholds()
    data = json.loads(path.read_text())
    return Thresholds(
        refuse_below=float(data["refuse_below"]),
        support=float(data["support"]),
        high=float(data.get("high", 0.75)),
        medium=float(data.get("medium", 0.50)),
        calibrated=True,
        calibration_note=str(data.get("note", "calibrated")),
    )


def _label(score: float, th: Thresholds) -> str:
    return "high" if score >= th.high else "medium" if score >= th.medium else "low"


def assess(
    passages: list[Passage],
    th: Thresholds,
    *,
    coverage: float | None = None,
    verified_ratio: float | None = None,
) -> dict[str, Any]:
    top = passages[0].relevance if passages else 0.0
    support = sum(1 for p in passages if p.relevance >= th.support)
    support_term = min(support, 3) / 3
    if coverage is None:
        score = 0.70 * top + 0.30 * support_term
        kind = "retrieval"
        weights = {"top_relevance": 0.70, "support": 0.30}
    else:
        grounded = coverage * (verified_ratio if verified_ratio is not None else 0.0)
        score = 0.60 * top + 0.15 * support_term + 0.25 * grounded
        kind = "answer"
        weights = {"top_relevance": 0.60, "support": 0.15, "grounded_coverage": 0.25}
    should_refuse = top < th.refuse_below
    return {
        "method": METHOD_VERSION,
        "kind": kind,
        "score": round(score, 4),
        "label": _label(score, th),
        "components": {
            "top_relevance": round(top, 4),
            "supporting_passages": support,
            "support_term": round(support_term, 4),
            "citation_coverage": None if coverage is None else round(coverage, 4),
            "verified_citation_ratio": None if verified_ratio is None else round(verified_ratio, 4),
        },
        "weights": weights,
        "thresholds": asdict(th),
        "below_refusal_threshold": should_refuse,
    }
