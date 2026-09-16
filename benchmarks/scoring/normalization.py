from __future__ import annotations

import math
from collections.abc import Mapping


def clamp(value: float, lower: float = 0.0, upper: float = 10.0) -> float:
    return max(lower, min(upper, value))


def normalize_lower_is_better(value: float | None, good: float, bad: float) -> float | None:
    """Map a raw lower-is-better measure to 0..10 with documented anchors."""
    if value is None:
        return None
    if bad <= good:
        raise ValueError("bad anchor must be greater than good anchor")
    return round(clamp(10.0 * (bad - value) / (bad - good)), 4)


def normalize_latency(latency_ms: float | None, good_ms: float, bad_ms: float) -> float | None:
    return normalize_lower_is_better(latency_ms, good_ms, bad_ms)


def normalize_cost(cost_usd: float | None, good_usd: float, bad_usd: float) -> float | None:
    return normalize_lower_is_better(cost_usd, good_usd, bad_usd)


def percentile(values: list[float], quantile: float) -> float:
    """Return a linearly interpolated percentile without third-party dependencies."""
    if not values:
        raise ValueError("at least one value is required")
    if not 0 <= quantile <= 1:
        raise ValueError("quantile must be between 0 and 1")
    ordered = sorted(float(value) for value in values)
    position = (len(ordered) - 1) * quantile
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def robust_relative_efficiency(
    values: Mapping[str, float | None], *, lower_quantile: float = 0.10,
    upper_quantile: float = 0.90, log_scale: bool = True,
) -> dict[str, float | None]:
    """Normalize lower-is-better candidate metrics to 0..10 robustly.

    Values are optionally log transformed, then winsorized to the candidate
    set's 10th and 90th percentiles. This preserves relative performance while
    preventing one exceptionally cheap/slow observation from defining the
    entire scale. Missing values remain missing. Equal candidates receive 5.
    """
    present = {key: float(value) for key, value in values.items() if value is not None}
    if any(value < 0 for value in present.values()):
        raise ValueError("efficiency inputs cannot be negative")
    if not present:
        return {key: None for key in values}
    if len(present) == 1:
        only = next(iter(present))
        return {key: (5.0 if key == only else None) for key in values}

    transformed = present
    if log_scale:
        positive = [value for value in present.values() if value > 0]
        epsilon = min(positive) / 10.0 if positive else 1e-12
        transformed = {
            key: math.log10(value + epsilon) for key, value in present.items()
        }
    low = percentile(list(transformed.values()), lower_quantile)
    high = percentile(list(transformed.values()), upper_quantile)
    if math.isclose(low, high):
        normalized = {key: 5.0 for key in transformed}
    else:
        normalized = {
            key: round(clamp(10.0 * (high - value) / (high - low)), 4)
            for key, value in transformed.items()
        }
    return {key: normalized.get(key) for key in values}
