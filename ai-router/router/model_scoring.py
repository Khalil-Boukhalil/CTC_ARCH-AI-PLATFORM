from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .models import Modality
from .policy import RouterPolicy


DEFAULT_EVIDENCE_PATH = Path(__file__).with_name("data") / "model_evidence_v1.json"
METRICS = ("quality", "reliability", "suitability", "cost_efficiency", "latency_efficiency")


def confidence_for_sample(sample_size: int) -> str:
    if sample_size >= 10:
        return "high"
    if sample_size >= 5:
        return "medium"
    if sample_size >= 3:
        return "low"
    if sample_size >= 1:
        return "very_low"
    return "none"


@dataclass(frozen=True)
class Evidence:
    model: str
    basis: str
    sample_size: int
    confidence: str
    metrics: dict[str, float]


@dataclass(frozen=True)
class CandidateScore:
    model: str
    score: float | None
    eligible: bool
    rejection_reason: str | None
    evidence_basis: str | None
    evidence_sample_size: int
    confidence: str
    metrics: dict[str, float]
    specialist_override: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "score": self.score,
            "eligible": self.eligible,
            "rejection_reason": self.rejection_reason,
            "evidence_basis": self.evidence_basis,
            "evidence_sample_size": self.evidence_sample_size,
            "confidence": self.confidence,
            "metrics": self.metrics,
            "specialist_override": self.specialist_override,
        }


class BenchmarkEvidenceStore:
    def __init__(self, artifact: dict[str, Any]):
        self.artifact = artifact
        self.models = tuple(artifact["models"])
        self.capabilities = {
            model: tuple(values) for model, values in artifact["capabilities"].items()
        }
        self.index: dict[str, dict[tuple[str, ...], dict[str, Any]]] = {}
        keys = {
            "overall": ("model",),
            "category": ("category", "model"),
            "difficulty": ("difficulty", "model"),
            "category_difficulty": ("category", "difficulty", "model"),
        }
        for scope, fields in keys.items():
            self.index[scope] = {
                tuple(str(row[field]) for field in fields): row
                for row in artifact["scopes"][scope]
            }
        self.validate()

    @classmethod
    def load(cls, path: str | Path = DEFAULT_EVIDENCE_PATH) -> "BenchmarkEvidenceStore":
        return cls(json.loads(Path(path).read_text(encoding="utf-8")))

    def validate(self) -> None:
        if not self.models:
            raise ValueError("benchmark evidence contains no models")
        if set(self.models) != set(self.capabilities):
            raise ValueError("benchmark model capabilities are incomplete")
        for model in self.models:
            if (model,) not in self.index["overall"]:
                raise ValueError(f"missing overall evidence for {model}")

    def eligible_models(self, modality: Modality) -> tuple[str, ...]:
        capability = "vision" if modality == Modality.IMAGE_ANALYSIS else "text"
        return tuple(
            model for model in self.models if capability in self.capabilities[model]
        )

    def evidence_for(
        self,
        *,
        model: str,
        category: str,
        difficulty: str,
        policy: RouterPolicy,
    ) -> Evidence | None:
        lookups = (
            ("category_difficulty", (category, difficulty, model)),
            ("category", (category, model)),
            ("difficulty", (difficulty, model)),
            ("overall", (model,)),
        )
        for basis, key in lookups:
            row = self.index[basis].get(key)
            if not row:
                continue
            sample_size = int(row.get("quality_scored_n") or 0)
            if sample_size < policy.minimum_evidence[basis]:
                continue
            if any(row.get(metric) is None for metric in METRICS):
                continue
            return Evidence(
                model=model,
                basis=basis,
                sample_size=sample_size,
                confidence=confidence_for_sample(sample_size),
                metrics={metric: float(row[metric]) for metric in METRICS},
            )
        return None


class DynamicModelScorer:
    def __init__(self, policy: RouterPolicy, evidence: BenchmarkEvidenceStore):
        self.policy = policy
        self.evidence = evidence

    def rank(
        self,
        *,
        category: str,
        difficulty: str,
        complexity_score: float,
        modality: Modality,
        specialist_enabled: bool = False,
    ) -> tuple[list[CandidateScore], dict[str, float]]:
        weights = self.policy.dynamic_weights.at(complexity_score)
        candidates: list[CandidateScore] = []
        experiment = self.policy.specialist_experiment
        for model in self.evidence.eligible_models(modality):
            evidence = self.evidence.evidence_for(
                model=model,
                category=category,
                difficulty=difficulty,
                policy=self.policy,
            )
            if evidence is None:
                candidates.append(CandidateScore(
                    model, None, False, "missing_benchmark_evidence", None, 0, "none", {}
                ))
                continue
            quality = evidence.metrics["quality"]
            if quality < self.policy.quality_gate:
                candidates.append(CandidateScore(
                    model, None, False,
                    f"quality_gate:{quality:.4f}<{self.policy.quality_gate:.4f}",
                    evidence.basis, evidence.sample_size, evidence.confidence,
                    evidence.metrics,
                ))
                continue
            score = (
                weights["quality"] * quality
                + weights["reliability"] * evidence.metrics["reliability"]
                + weights["suitability"] * evidence.metrics["suitability"]
                + weights["cost"] * evidence.metrics["cost_efficiency"]
                + weights["latency"] * evidence.metrics["latency_efficiency"]
            )
            override = None
            if (
                (specialist_enabled or experiment["enabled"])
                and model == experiment["model"]
                and category in experiment["categories"]
                and complexity_score >= float(experiment["minimum_complexity"])
            ):
                score += float(experiment["score_boost"])
                override = str(experiment["label"])
            candidates.append(CandidateScore(
                model=model,
                score=round(min(10.0, score), 4),
                eligible=True,
                rejection_reason=None,
                evidence_basis=evidence.basis,
                evidence_sample_size=evidence.sample_size,
                confidence=evidence.confidence,
                metrics=evidence.metrics,
                specialist_override=override,
            ))
        candidates.sort(key=lambda item: (
            not item.eligible,
            -(item.score if item.score is not None else -math.inf),
            item.model,
        ))
        return candidates, weights
