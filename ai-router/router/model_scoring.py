from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .models import Modality
from .policy import RouterPolicy


DEFAULT_EVIDENCE_PATH = Path(__file__).with_name("data") / "model_evidence_v1.json"
METRICS = ("quality", "reliability", "suitability", "cost_efficiency", "latency_efficiency")
WEIGHT_FOR_METRIC = {
    "quality": "quality",
    "reliability": "reliability",
    "suitability": "suitability",
    "cost_efficiency": "cost",
    "latency_efficiency": "latency",
}
DOMINANCE_TOLERANCE = 0.05  # normalized 0-10 units; below this two metrics are "equal"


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
    score_breakdown: dict[str, float] = field(default_factory=dict)
    dominated_by: str | None = None
    eligibility_source: str = "declared"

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
            "score_breakdown": self.score_breakdown,
            "dominated_by": self.dominated_by,
            "eligibility_source": self.eligibility_source,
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

    def vision_evidenced(self, model: str, minimum_observations: int) -> bool:
        """True when the benchmark actually exercised the model on vision inputs.

        The declared capability list is a conservative offline fallback; the
        benchmark runner attaches real images and records success per case, so a
        model with enough successful, quality-scored vision observations has
        demonstrated the capability empirically.
        """
        row = self.index["category"].get(("vision", model))
        if not row:
            return False
        scored = int(row.get("quality_scored_n") or 0)
        attempted = int(row.get("attempted") or 0)
        successful = int(row.get("successful") or 0)
        return scored >= minimum_observations and attempted > 0 and successful == attempted

    def eligible_models(
        self, modality: Modality, policy: RouterPolicy | None = None
    ) -> tuple[tuple[str, str], ...]:
        """Return (model, eligibility_source) pairs for the modality."""
        if modality != Modality.IMAGE_ANALYSIS:
            return tuple(
                (model, "declared") for model in self.models if "text" in self.capabilities[model]
            )
        eligible: list[tuple[str, str]] = []
        evidenced_mode = policy is not None and policy.vision_eligibility == "declared_or_evidenced"
        for model in self.models:
            if "vision" in self.capabilities[model]:
                eligible.append((model, "declared"))
            elif evidenced_mode and self.vision_evidenced(model, policy.minimum_vision_evidence):
                eligible.append((model, "evidenced"))
        return tuple(eligible)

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


def dominates(better: dict[str, float], other: dict[str, float]) -> bool:
    """Strict Pareto dominance on the five normalized metrics (with tolerance)."""
    no_worse = all(better[m] >= other[m] - DOMINANCE_TOLERANCE for m in METRICS)
    strictly_better = any(better[m] > other[m] + DOMINANCE_TOLERANCE for m in METRICS)
    return no_worse and strictly_better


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
        for model, source in self.evidence.eligible_models(modality, self.policy):
            evidence = self.evidence.evidence_for(
                model=model,
                category=category,
                difficulty=difficulty,
                policy=self.policy,
            )
            if evidence is None:
                candidates.append(CandidateScore(
                    model, None, False, "missing_benchmark_evidence", None, 0, "none", {},
                    eligibility_source=source,
                ))
                continue
            quality = evidence.metrics["quality"]
            if quality < self.policy.quality_gate:
                candidates.append(CandidateScore(
                    model, None, False,
                    f"quality_gate:{quality:.4f}<{self.policy.quality_gate:.4f}",
                    evidence.basis, evidence.sample_size, evidence.confidence,
                    evidence.metrics, eligibility_source=source,
                ))
                continue
            breakdown = {
                metric: round(weights[WEIGHT_FOR_METRIC[metric]] * evidence.metrics[metric], 4)
                for metric in METRICS
            }
            score = sum(breakdown.values())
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
                score_breakdown=breakdown,
                eligibility_source=source,
            ))
        if self.policy.dominance_enabled:
            candidates = self._apply_dominance(candidates)
        candidates.sort(key=lambda item: (
            not item.eligible,
            item.dominated_by is not None,
            -(item.score if item.score is not None else -math.inf),
            item.model,
        ))
        return candidates, weights

    @staticmethod
    def _apply_dominance(candidates: list[CandidateScore]) -> list[CandidateScore]:
        """Demote Pareto-dominated candidates below every non-dominated one.

        A dominated model is never *better* on any evidence metric than the model
        that dominates it, so it cannot be the primary choice; it stays eligible
        as a fallback and its status is visible in routing metadata.
        """
        eligible = [item for item in candidates if item.eligible]
        result: list[CandidateScore] = []
        for item in candidates:
            if not item.eligible:
                result.append(item)
                continue
            dominator = next(
                (
                    other.model for other in sorted(eligible, key=lambda c: -(c.score or 0))
                    if other.model != item.model and dominates(other.metrics, item.metrics)
                ),
                None,
            )
            if dominator is None:
                result.append(item)
            else:
                result.append(CandidateScore(
                    model=item.model, score=item.score, eligible=True,
                    rejection_reason=None, evidence_basis=item.evidence_basis,
                    evidence_sample_size=item.evidence_sample_size, confidence=item.confidence,
                    metrics=item.metrics, specialist_override=item.specialist_override,
                    score_breakdown=item.score_breakdown, dominated_by=dominator,
                    eligibility_source=item.eligibility_source,
                ))
        return result
