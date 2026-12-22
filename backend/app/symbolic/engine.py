"""Symbolic rule engine: declarative rules (TOML) + named pure check functions.

`RuleEngine.evaluate(applies_to, target, context)` returns one `Evaluation` per rule,
each with a human-readable explanation and structured details (e.g. the offending ids),
so the reasoning trace shown to the researcher is exactly what the engine computed.
"""

import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

RULES_DIR = Path(__file__).with_name("rules")


@dataclass(frozen=True)
class Rule:
    id: str
    version: int
    applies_to: str
    severity: str  # error | warning | info
    title: str
    description: str
    rationale: str
    check: str
    params: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "version": self.version,
            "applies_to": self.applies_to,
            "severity": self.severity,
            "title": self.title,
            "description": self.description,
            "rationale": self.rationale,
            "check": self.check,
            "params": dict(self.params),
        }


@dataclass(frozen=True)
class CheckResult:
    passed: bool
    explanation: str
    details: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Evaluation:
    rule: Rule
    passed: bool
    explanation: str
    details: Mapping[str, Any]

    @property
    def blocking(self) -> bool:
        return not self.passed and self.rule.severity == "error"

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule.id,
            "rule_version": self.rule.version,
            "title": self.rule.title,
            "severity": self.rule.severity,
            "passed": self.passed,
            "explanation": self.explanation,
            "details": dict(self.details),
        }


CheckFn = Callable[[Any, Mapping[str, Any], Mapping[str, Any]], CheckResult]


class RuleEngine:
    def __init__(self, rules: list[Rule], checks: Mapping[str, CheckFn]) -> None:
        missing = {r.check for r in rules} - set(checks)
        if missing:
            raise ValueError(f"rules reference unknown checks: {sorted(missing)}")
        ids = [r.id for r in rules]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate rule ids")
        self.rules = rules
        self._checks = checks

    def for_target(self, applies_to: str) -> list[Rule]:
        return [r for r in self.rules if r.applies_to == applies_to]

    def evaluate(self, applies_to: str, target: Any, context: Mapping[str, Any]) -> list[Evaluation]:
        out = []
        for rule in self.for_target(applies_to):
            result = self._checks[rule.check](target, context, rule.params)
            out.append(Evaluation(rule, result.passed, result.explanation, result.details))
        return out


def load_rules(directory: Path = RULES_DIR) -> list[Rule]:
    rules: list[Rule] = []
    for path in sorted(directory.glob("*.toml")):
        for raw in tomllib.loads(path.read_text())["rule"]:
            rules.append(
                Rule(
                    id=raw["id"],
                    version=int(raw["version"]),
                    applies_to=raw["applies_to"],
                    severity=raw["severity"],
                    title=raw["title"],
                    description=raw["description"],
                    rationale=raw["rationale"],
                    check=raw["check"],
                    params=raw.get("params", {}),
                )
            )
    return rules


def default_engine() -> RuleEngine:
    from app.symbolic.checks import CHECKS

    return RuleEngine(load_rules(), CHECKS)
