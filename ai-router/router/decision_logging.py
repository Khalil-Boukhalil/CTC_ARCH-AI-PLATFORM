import json
import logging
from datetime import datetime, timezone

from .models import RoutingDecision


logger = logging.getLogger("ctc_arch.router")


def log_attempt_failure(
    request_id: str, model: str, attempt: int, error: str
) -> None:
    logger.warning(
        json.dumps(
            {
                "event": "routing_attempt_failed",
                "request_id": request_id,
                "model": model,
                "attempt": attempt,
                "error": error,
            }
        )
    )


def log_decision(
    *,
    request_id: str,
    decision: RoutingDecision,
    fallback_used: bool,
    final_model: str | None,
    success: bool,
    latency_ms: float,
    error: str | None = None,
    token_usage: dict | None = None,
    cost_usd: float | None = None,
    provider: str | None = None,
    provider_model: str | None = None,
) -> None:
    record = {
        "event": "routing_decision",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "request_id": request_id,
        "router_version": decision.router_version,
        "policy_version": decision.policy_version,
        "score_margin": decision.score_margin,
        "modality_guard": decision.modality_guard,
        "modality": decision.modality.value,
        "category": decision.category.value,
        "category_confidence": decision.category_confidence,
        "complexity": decision.complexity,
        "dynamic_weights": decision.dynamic_weights,
        "difficulty": decision.complexity.get("difficulty") if decision.complexity else None,
        "candidates": list(decision.candidates),
        "selected_model": decision.selected_model,
        "fallback_model": decision.fallback_model,
        "reason": decision.reason,
        "fallback_used": fallback_used,
        "final_model": final_model,
        "provider": provider,
        "provider_model": provider_model,
        "evidence_basis": decision.evidence_basis,
        "evidence_sample_size": decision.evidence_sample_size,
        "evidence_confidence": decision.evidence_confidence,
        "specialist_override": decision.specialist_override,
        "intelligent_routing": decision.intelligent_routing,
        "success": success,
        "latency_ms": round(latency_ms, 2),
        "token_usage": token_usage,
        "cost_usd": cost_usd,
    }
    if error:
        record["error"] = error
    logger.info(json.dumps(record))


def log_image_request(
    *,
    request_id: str,
    user_id: str | None,
    model: str,
    provider: str,
    success: bool,
    status_code: int,
    latency_ms: float,
    prompt_characters: int,
    operation: str = "generation",
    provider_model: str | None = None,
    cost_usd: float | None = None,
    error: str | None = None,
) -> None:
    """Emit analytics-ready metadata without storing prompts or credentials."""
    record = {
        "event": f"image_{operation}",
        "request_id": request_id,
        "user_id": user_id,
        "model": model,
        "provider": provider,
        "success": success,
        "status_code": status_code,
        "latency_ms": round(latency_ms, 2),
        "prompt_characters": prompt_characters,
        "provider_model": provider_model,
        "cost_usd": cost_usd,
    }
    if error:
        record["error"] = error
    logger.info(json.dumps(record))


def log_artifact_request(
    *, request_id: str, user_id: str | None, model: str, success: bool,
    status_code: int, latency_ms: float, token_usage: dict | None = None,
    cost_usd: float | None = None, provider: str | None = None,
    provider_model: str | None = None,
) -> None:
    """Log specialist planning metadata without prompt content or credentials."""
    logger.info(json.dumps({
        "event": "artifact_planning",
        "request_id": request_id,
        "user_id": user_id,
        "specialist_override": "configured",
        "selected_model": model,
        "final_model": model,
        "fallback_used": False,
        "provider": provider,
        "provider_model": provider_model,
        "success": success,
        "status_code": status_code,
        "latency_ms": round(latency_ms, 2),
        "token_usage": token_usage,
        "cost_usd": cost_usd,
    }))
