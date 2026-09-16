from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ScoreWeights:
    quality: float
    reliability: float
    suitability: float
    cost_penalty: float
    latency_penalty: float


@dataclass(frozen=True)
class EfficiencyScoreWeights:
    quality: float = 0.40
    reliability: float = 0.20
    suitability: float = 0.20
    cost_efficiency: float = 0.10
    latency_efficiency: float = 0.10

    def validate(self) -> None:
        total = (
            self.quality + self.reliability + self.suitability
            + self.cost_efficiency + self.latency_efficiency
        )
        if abs(total - 1.0) > 1e-9:
            raise ValueError("efficiency score weights must sum to 1")


def calculate_model_score(
    *, quality: float, reliability: float, suitability: float,
    normalized_cost: float, normalized_latency: float, weights: ScoreWeights,
) -> float:
    """Combine normalized 0..10 values; cost/latency inputs are penalty scores.

    A value of 10 for normalized_cost or normalized_latency means maximally
    undesirable, matching the subtraction in the requested equation.
    """
    values = (quality, reliability, suitability, normalized_cost, normalized_latency)
    if any(value < 0 or value > 10 for value in values):
        raise ValueError("all score inputs must be normalized to 0..10")
    return round(
        weights.quality * quality
        + weights.reliability * reliability
        + weights.suitability * suitability
        - weights.cost_penalty * normalized_cost
        - weights.latency_penalty * normalized_latency,
        4,
    )


def penalty_from_efficiency_score(efficiency_score: float) -> float:
    """Convert a 10=good efficiency normalization to a 10=bad penalty."""
    if not 0 <= efficiency_score <= 10:
        raise ValueError("efficiency score must be between 0 and 10")
    return 10.0 - efficiency_score


def calculate_efficiency_model_score(
    *, quality: float, reliability: float, suitability: float,
    cost_efficiency: float, latency_efficiency: float,
    weights: EfficiencyScoreWeights = EfficiencyScoreWeights(),
) -> float:
    """Apply the experimental CTC routing formula to normalized 0..10 inputs."""
    weights.validate()
    values = (
        quality, reliability, suitability, cost_efficiency, latency_efficiency,
    )
    if any(value < 0 or value > 10 for value in values):
        raise ValueError("all score inputs must be normalized to 0..10")
    return round(
        weights.quality * quality
        + weights.reliability * reliability
        + weights.suitability * suitability
        + weights.cost_efficiency * cost_efficiency
        + weights.latency_efficiency * latency_efficiency,
        4,
    )
