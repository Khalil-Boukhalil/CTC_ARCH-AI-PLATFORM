import json
import logging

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
) -> None:
    record = {
        "event": "routing_decision",
        "request_id": request_id,
        "category": decision.category.value,
        "selected_model": decision.selected_model,
        "reason": decision.reason,
        "fallback_used": fallback_used,
        "final_model": final_model,
        "success": success,
        "latency_ms": round(latency_ms, 2),
    }
    if error:
        record["error"] = error
    logger.info(json.dumps(record))

