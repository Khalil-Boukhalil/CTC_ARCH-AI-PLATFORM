from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any


DEFAULT_POLICY_PATH = Path(__file__).with_name("router_policy_v1.json")
COMPONENT_NAMES = (
    "reasoning", "constraints", "tokens", "files", "math", "task_depth"
)
SCORE_NAMES = ("quality", "reliability", "suitability", "cost", "latency")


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

    @classmethod
    def load(cls, path: str | Path = DEFAULT_POLICY_PATH) -> "RouterPolicy":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        complexity = data["complexity"]
        scoring = data["model_scoring"]
        raw_dynamic = scoring["dynamic_weights"]
        policy = cls(
            version=str(data["policy_version"]),
            complexity_weights={
                name: float(complexity["weights"][name]) for name in COMPONENT_NAMES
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
        )
        policy.validate()
        return policy

    def validate(self) -> None:
        if set(self.complexity_weights) != set(COMPONENT_NAMES):
            raise ValueError("complexity weights must define all six components")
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

