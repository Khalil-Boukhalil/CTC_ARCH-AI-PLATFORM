from __future__ import annotations

import argparse
import base64
import csv
import json
import mimetypes
import os
import sys
import time
from dataclasses import asdict, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from benchmarks.runner.litellm_client import LiteLLMClient
from benchmarks.runner.models import (
    BenchmarkCase, ModelDefinition, discover_models_from_litellm_config,
    eligible_pairs, load_benchmark, redact_secrets, validate_benchmark,
)
from benchmarks.scoring.evaluator import evaluate, response_text


ROOT = Path(__file__).resolve().parents[1]
REPOSITORY_ROOT = ROOT.parent
DEFAULT_DATASET = ROOT / "benchmark.json"
DEFAULT_CONFIG = REPOSITORY_ROOT / "litellm" / "config.yaml"
DEFAULT_RESULTS = ROOT / "results" / "benchmark-v1.jsonl"
TERMINAL_STATUSES = {"SUCCESS", "FAILED", "SKIPPED_UNSUPPORTED", "SKIPPED_BUDGET"}
SYSTEM_PROMPT = (
    "You are completing a controlled CTC ARCH benchmark using synthetic data. "
    "Follow the requested output format exactly. Do not invent missing legal, "
    "regulatory, certification, or safety requirements. State assumptions when asked."
)
OPTIONAL_MODEL_PARAMETERS = {"temperature", "seed", "response_format"}


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the isolated CTC ARCH model benchmark")
    parser.add_argument("--models", nargs="+", help="LiteLLM aliases to include")
    parser.add_argument("--categories", nargs="+", help="Categories to include")
    parser.add_argument("--tests", nargs="+", help="Benchmark IDs to include")
    parser.add_argument("--dry-run", action="store_true", help="Plan only; make no API requests")
    parser.add_argument("--resume", action="store_true", help="Continue without repeating terminal pairs")
    parser.add_argument("--max-budget", type=float, help="Maximum estimated/observed spend in USD")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--litellm-config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--output", type=Path, default=DEFAULT_RESULTS)
    parser.add_argument("--base-url", help="Direct LiteLLM /v1 URL; otherwise use Docker exec")
    parser.add_argument("--docker-container", default="litellm")
    parser.add_argument("--timeout", type=float, default=180.0)
    parser.add_argument("--max-retries", type=int, default=2)
    parser.add_argument("--check-connectivity", action="store_true", help="Verify aliases with GET /v1/models (no completions)")
    parser.add_argument("--skip-code-tests", action="store_true", help="Do not execute generated Python in the hardened Docker sandbox")
    return parser.parse_args(argv)


def select_cases(cases: list[BenchmarkCase], args: argparse.Namespace) -> list[BenchmarkCase]:
    selected = cases
    if args.categories:
        selected = [case for case in selected if case.category in set(args.categories)]
    if args.tests:
        selected = [case for case in selected if case.id in set(args.tests)]
    return selected


def select_models(models: list[ModelDefinition], names: list[str] | None) -> list[ModelDefinition]:
    if not names:
        return models
    known = {model.alias for model in models}
    unknown = set(names) - known
    if unknown:
        raise ValueError(f"unknown model aliases: {', '.join(sorted(unknown))}")
    requested = set(names)
    return [model for model in models if model.alias in requested]


def load_completed(path: Path) -> set[tuple[str, str]]:
    completed: set[tuple[str, str]] = set()
    if not path.exists():
        return completed
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue  # A crash may leave only the final partial line.
        if record.get("status") in TERMINAL_STATUSES:
            completed.add((record.get("benchmark_id"), record.get("model_alias")))
    return completed


def load_spend_or_reservations(path: Path) -> float:
    """Restore budget consumption from prior terminal request records."""
    total = 0.0
    if not path.exists():
        return total
    seen: set[tuple[str, str]] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        key = (record.get("benchmark_id"), record.get("model_alias"))
        if key in seen or record.get("status") not in {"SUCCESS", "FAILED"}:
            continue
        seen.add(key)
        estimate = _float_or_none(record.get("estimated_max_cost_usd")) or 0.0
        reported = _float_or_none(record.get("cost_usd"))
        retries = int(record.get("retries") or 0)
        total += (reported if reported is not None else estimate) + estimate * retries
    return total


def append_record(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    safe = redact_secrets(record)
    with path.open("a", encoding="utf-8", newline="") as handle:
        handle.write(json.dumps(safe, ensure_ascii=False, separators=(",", ":")) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def write_csv(jsonl_path: Path) -> Path:
    csv_path = jsonl_path.with_suffix(".csv")
    fields = [
        "benchmark_id", "category", "difficulty", "model_alias", "provider_model",
        "status", "start_timestamp", "latency_ms", "input_tokens", "output_tokens",
        "total_tokens", "cost_usd", "http_status", "retries", "deterministic_score",
        "manual_review_required", "benchmark_version", "error",
    ]
    rows = []
    if jsonl_path.exists():
        for line in jsonl_path.read_text(encoding="utf-8").splitlines():
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            evaluation = item.get("evaluation") or {}
            item["deterministic_score"] = evaluation.get("deterministic_score")
            item["manual_review_required"] = evaluation.get("manual_review_required")
            rows.append({field: item.get(field) for field in fields})
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    return csv_path


def build_messages(case: BenchmarkCase) -> list[dict[str, Any]]:
    text_parts = [case.prompt]
    image_parts: list[dict[str, Any]] = []
    for relative in case.input_files:
        path = (ROOT / relative).resolve()
        if case.modality == "vision":
            mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            encoded = base64.b64encode(path.read_bytes()).decode("ascii")
            image_parts.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{encoded}"}})
        else:
            text_parts.append(f"\n--- INPUT FILE: {relative} ---\n{path.read_text(encoding='utf-8')}")
    if image_parts:
        content: Any = [{"type": "text", "text": "\n".join(text_parts)}, *image_parts]
    else:
        content = "\n".join(text_parts)
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": content}]


def build_completion_payload(
    case: BenchmarkCase, model: ModelDefinition, benchmark: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Build a comparable request and apply explicit per-model compatibility rules.

    Returns the payload, requested settings, and auditable adjustments. Only
    optional generation parameters may be omitted; model, messages, and output
    limits cannot be removed by benchmark configuration.
    """
    payload: dict[str, Any] = {
        "model": model.alias,
        "messages": build_messages(case),
        "temperature": benchmark["settings"]["temperature"],
        "max_tokens": case.max_output_tokens,
        "stream": False,
    }
    requested_settings = {
        key: payload[key]
        for key in ("temperature", "max_tokens", "seed", "response_format")
        if key in payload
    }
    adjustments: dict[str, Any] = {}
    compatibility = benchmark.get("model_parameter_compatibility", {}).get(model.alias, {})
    omitted = compatibility.get("omit", {})
    if not isinstance(omitted, dict):
        raise ValueError(f"compatibility omit rule for {model.alias} must be an object")
    for parameter, reason in omitted.items():
        if parameter not in OPTIONAL_MODEL_PARAMETERS:
            raise ValueError(
                f"compatibility rule for {model.alias} cannot omit required parameter {parameter}"
            )
        if parameter in payload:
            adjustments[parameter] = {
                "action": "omitted",
                "requested_value": payload.pop(parameter),
                "reason": str(reason),
            }
    return payload, requested_settings, adjustments


def estimated_request_cost(case: BenchmarkCase, model: ModelDefinition) -> float | None:
    if model.input_cost_per_token is None or model.output_cost_per_token is None:
        return None
    input_chars = len(SYSTEM_PROMPT) + len(case.prompt)
    for relative in case.input_files:
        path = ROOT / relative
        input_chars += path.stat().st_size
    approximate_input_tokens = max(1, input_chars // 4)
    return (
        approximate_input_tokens * model.input_cost_per_token
        + case.max_output_tokens * model.output_cost_per_token
    )


def merge_live_metadata(
    configured: list[ModelDefinition], info: list[dict[str, Any]]
) -> list[ModelDefinition]:
    by_alias: dict[str, dict[str, Any]] = {}
    for entry in info:
        alias = entry.get("model_name") or entry.get("model_group") or entry.get("id")
        if alias:
            by_alias[str(alias)] = entry
    merged = []
    for model in configured:
        entry = by_alias.get(model.alias, {})
        params = entry.get("model_info", entry)
        capabilities = set(model.capabilities)
        if params.get("supports_vision") is True:
            capabilities.add("vision")
        elif params.get("supports_vision") is False:
            capabilities.discard("vision")
        merged.append(replace(
            model,
            capabilities=frozenset(capabilities),
            input_cost_per_token=_float_or_none(params.get("input_cost_per_token")),
            output_cost_per_token=_float_or_none(params.get("output_cost_per_token")),
        ))
    return merged


def _float_or_none(value: Any) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def budget_allows(spent_or_reserved: float, estimate: float | None, maximum: float | None) -> bool:
    if maximum is None:
        return True
    if estimate is None:
        return False
    return spent_or_reserved + estimate <= maximum


def run(args: argparse.Namespace) -> int:
    raw, all_cases = load_benchmark(args.dataset)
    errors = validate_benchmark(raw, args.dataset.parent)
    if errors:
        print("Dataset validation failed:", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        return 2
    configured_models = discover_models_from_litellm_config(
        args.litellm_config, raw.get("model_capabilities", {})
    )
    compatibility_aliases = set(raw.get("model_parameter_compatibility", {}))
    configured_aliases = {model.alias for model in configured_models}
    unknown_compatibility_aliases = compatibility_aliases - configured_aliases
    if unknown_compatibility_aliases:
        raise ValueError(
            "parameter compatibility rules reference unknown aliases: "
            + ", ".join(sorted(unknown_compatibility_aliases))
        )
    cases = select_cases(all_cases, args)
    models = select_models(configured_models, args.models)
    if not cases or not models:
        raise ValueError("selection produced no benchmark combinations")

    client: LiteLLMClient | None = None
    live_aliases: set[str] | None = None
    if args.check_connectivity or not args.dry_run:
        client = LiteLLMClient.from_environment(
            base_url=args.base_url, docker_container=args.docker_container,
            timeout_seconds=args.timeout, max_retries=args.max_retries,
        )
        discovered = client.discover_models()
        live_aliases = {str(item.get("id")) for item in discovered if item.get("id")}
        missing = {model.alias for model in models} - live_aliases
        if missing:
            raise RuntimeError(f"configured aliases missing from live LiteLLM: {', '.join(sorted(missing))}")
        models = merge_live_metadata(models, client.model_info())

    pairs = eligible_pairs(cases, models)
    counts = {model.alias: sum(1 for case, item, status in pairs if item.alias == model.alias and status == "PENDING") for model in models}
    estimated = {
        model.alias: _sum_known(estimated_request_cost(case, model) for case, item, status in pairs if item.alias == model.alias and status == "PENDING")
        for model in models
    }
    estimated_total = _sum_known(estimated.values())
    print(json.dumps({
        "benchmark_version": raw["benchmark_version"],
        "validated_cases": len(all_cases),
        "selected_cases": len(cases),
        "models": [model.alias for model in models],
        "planned_paid_calls_per_model": counts,
        "planned_paid_calls_total": sum(counts.values()),
        "estimated_max_cost_usd_per_model": estimated,
        "estimated_max_cost_usd_total": estimated_total,
        "estimated_retry_ceiling_usd_total": (
            round(estimated_total * (args.max_retries + 1), 6)
            if estimated_total is not None else None
        ),
        "model_parameter_compatibility": {
            model.alias: raw.get("model_parameter_compatibility", {}).get(model.alias, {})
            for model in models
            if raw.get("model_parameter_compatibility", {}).get(model.alias)
        },
        "connectivity_verified": live_aliases is not None,
        "dry_run": args.dry_run,
    }, indent=2))
    if args.dry_run:
        return 0
    assert client is not None
    if args.output.exists() and not args.resume:
        raise FileExistsError(f"result file exists; use --resume or choose --output: {args.output}")
    completed = load_completed(args.output) if args.resume else set()
    spent_or_reserved = load_spend_or_reservations(args.output) if args.resume else 0.0
    for case, model, eligibility in pairs:
        key = (case.id, model.alias)
        if key in completed:
            continue
        started = datetime.now(timezone.utc).isoformat()
        common = {
            "benchmark_id": case.id, "category": case.category,
            "difficulty": case.difficulty, "model_alias": model.alias,
            "provider_model": model.provider_model, "start_timestamp": started,
            "benchmark_version": raw["benchmark_version"],
        }
        if eligibility == "SKIPPED_UNSUPPORTED":
            append_record(args.output, {**common, "status": eligibility, "modality": case.modality,
                "error": None, "retries": 0, "raw_response": None, "evaluation": None})
            continue
        estimate = estimated_request_cost(case, model)
        retry_reservation = estimate * (args.max_retries + 1) if estimate is not None else None
        if args.max_budget is not None:
            if estimate is None:
                print(f"Budget safety stop before {case.id}/{model.alias}: pricing unavailable", file=sys.stderr)
                break
            if not budget_allows(spent_or_reserved, retry_reservation, args.max_budget):
                print(f"Budget cutoff before {case.id}/{model.alias}", file=sys.stderr)
                break
        payload, requested_settings, parameter_adjustments = build_completion_payload(
            case, model, raw
        )
        result = client.complete(payload)
        if estimate is not None:
            spent_or_reserved += (
                (result.cost_usd if result.cost_usd is not None else estimate)
                + estimate * result.retries
            )
        evaluation = evaluate(
            case, result.response, execute_code_tests=not args.skip_code_tests
        ) if 200 <= result.status_code < 300 else None
        record = {
            **common,
            "status": "SUCCESS" if 200 <= result.status_code < 300 else "FAILED",
            "latency_ms": result.latency_ms,
            "input_tokens": result.input_tokens,
            "output_tokens": result.output_tokens,
            "total_tokens": result.total_tokens,
            "cost_usd": result.cost_usd,
            "estimated_max_cost_usd": estimate,
            "http_status": result.status_code,
            "error": result.error,
            "retries": result.retries,
            "settings": result.settings,
            "requested_settings": requested_settings,
            "parameter_adjustments": parameter_adjustments,
            "raw_response": result.response,
            "response_text": response_text(result.response),
            "evaluation": evaluation.to_dict() if evaluation else None,
        }
        append_record(args.output, record)
    write_csv(args.output)
    return 0


def _sum_known(values: Any) -> float | None:
    materialized = list(values)
    if any(value is None for value in materialized):
        return None
    return round(sum(materialized), 6)


def main(argv: list[str] | None = None) -> int:
    try:
        return run(parse_args(argv))
    except (ValueError, RuntimeError, FileExistsError, ConnectionError) as error:
        print(f"ERROR: {redact_secrets(str(error))}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
