from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any


DEFAULT_POLICY_PATH = Path(__file__).with_name("router_policy_v1.json")
DEFAULT_POLICY_PATH_V2 = Path(__file__).with_name("router_policy_v2.json")
ROUTER_VERSIONS = ("v1", "v2")
COMPONENT_NAMES = (
    "reasoning", "constraints", "tokens", "files", "math", "task_depth"
)
SCORE_NAMES = ("quality", "reliability", "suitability", "cost", "latency")
VISION_ELIGIBILITY_MODES = ("declared", "declared_or_evidenced")


@dataclass(frozen=True)
class Thresholds:
    easy_max: float
    medium_max: float
    hard_max: float

    def validate(self) -> None:
        if not (0 <= self.easy_max < self.medium_max < self.hard_max <= 100):
            raise ValueError("complexity thresholds must increase within 0..100")

    def difficulty(self, score: float) -> str:
        if score <= self.easy_max:
            return "easy"
        if score <= self.medium_max:
            return "medium"
        if score <= self.hard_max:
            return "hard"
        return "critical"


@dataclass(frozen=True)
class DynamicWeightParameters:
    base: dict[str, float]
    complexity: dict[str, float]

    def at(self, complexity_score: float) -> dict[str, float]:
        if not 0 <= complexity_score <= 100:
            raise ValueError("complexity score must be within 0..100")
        k = complexity_score / 100.0
        weights = {
            name: self.base[name] + self.complexity[name] * k
            for name in SCORE_NAMES
        }
        if any(value < -1e-12 for value in weights.values()):
            raise ValueError("dynamic model weights cannot be negative")
        if not math.isclose(sum(weights.values()), 1.0, abs_tol=1e-9):
            raise ValueError("dynamic model weights must sum to 1")
        return {name: max(0.0, value) for name, value in weights.items()}


@dataclass(frozen=True)
class RouterPolicy:
    version: str
    complexity_weights: dict[str, float]
    original_thresholds: Thresholds
    active_thresholds: Thresholds
    quality_gate: float
    dynamic_weights: DynamicWeightParameters
    minimum_evidence: dict[str, int]
    specialist_experiment: dict[str, Any]
    complexity_engine: str = "v1"
    aggregation_exponent: float = 1.0
    dominance_enabled: bool = False
    vision_eligibility: str = "declared"
    minimum_vision_evidence: int = 3

    @classmethod
    def load(cls, path: str | Path = DEFAULT_POLICY_PATH) -> "RouterPolicy":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        complexity = data["complexity"]
        scoring = data["model_scoring"]
        raw_dynamic = scoring["dynamic_weights"]
        eligibility = scoring.get("eligibility", {})
        policy = cls(
            version=str(data["policy_version"]),
            complexity_weights={
                str(name): float(value) for name, value in complexity["weights"].items()
            },
            original_thresholds=Thresholds(**complexity["original_thresholds"]),
            active_thresholds=Thresholds(**complexity["active_thresholds"]),
            quality_gate=float(scoring["quality_gate"]),
            dynamic_weights=DynamicWeightParameters(
                base={name: float(raw_dynamic[f"{name}_base"]) for name in SCORE_NAMES},
                complexity={
                    name: float(raw_dynamic[f"{name}_complexity"])
                    for name in SCORE_NAMES
                },
            ),
            minimum_evidence={
                name: int(value) for name, value in scoring["minimum_evidence"].items()
            },
            specialist_experiment=dict(
                data["specialist_experiments"]["artifact_specialist"]
            ),
            complexity_engine=str(complexity.get("engine", "v1")),
            aggregation_exponent=float(complexity.get("aggregation_exponent", 1.0)),
            dominance_enabled=bool(eligibility.get("pareto_dominance_enabled", False)),
            vision_eligibility=str(eligibility.get("vision_eligibility", "declared")),
            minimum_vision_evidence=int(eligibility.get("minimum_vision_evidence", 3)),
        )
        policy.validate()
        return policy

    def validate(self) -> None:
        expected = COMPONENT_NAMES if self.complexity_engine == "v1" else None
        if expected is not None and set(self.complexity_weights) != set(expected):
            raise ValueError("complexity weights must define all six components")
        if not self.complexity_weights:
            raise ValueError("complexity weights cannot be empty")
        if self.complexity_engine not in ("v1", "v2"):
            raise ValueError("complexity engine must be v1 or v2")
        if not 1.0 <= self.aggregation_exponent <= 4.0:
            raise ValueError("aggregation exponent must be within 1..4")
        if self.vision_eligibility not in VISION_ELIGIBILITY_MODES:
            raise ValueError("vision eligibility must be declared or declared_or_evidenced")
        if self.minimum_vision_evidence < 1:
            raise ValueError("minimum vision evidence must be positive")
        if any(value < 0 for value in self.complexity_weights.values()):
            raise ValueError("complexity weights cannot be negative")
        if not math.isclose(sum(self.complexity_weights.values()), 1.0, abs_tol=1e-9):
            raise ValueError("complexity weights must sum to 1")
        self.original_thresholds.validate()
        self.active_thresholds.validate()
        if not 0 <= self.quality_gate <= 10:
            raise ValueError("quality gate must be within 0..10")
        expected_bases = set(SCORE_NAMES)
        if set(self.dynamic_weights.base) != expected_bases:
            raise ValueError("dynamic model weight bases are incomplete")
        if set(self.dynamic_weights.complexity) != expected_bases:
            raise ValueError("dynamic model weight slopes are incomplete")
        self.dynamic_weights.at(0)
        self.dynamic_weights.at(100)
        for level in ("category_difficulty", "category", "difficulty", "overall"):
            if self.minimum_evidence.get(level, 0) < 1:
                raise ValueError(f"minimum evidence for {level} must be positive")

