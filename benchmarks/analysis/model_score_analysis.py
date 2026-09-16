from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from collections import defaultdict
from pathlib import Path
from statistics import fmean
from typing import Any, Iterable

from benchmarks.scoring.model_score import calculate_efficiency_model_score
from benchmarks.scoring.normalization import robust_relative_efficiency


ROOT = Path(__file__).resolve().parents[1]
RESULTS_ROOT = ROOT / "results"
DEFAULT_OUTPUT = Path(__file__).resolve().parent / "outputs"
DATASET_PATH = ROOT / "benchmark.json"
CANONICAL_INPUTS = (
    "full-benchmark-v101.jsonl",
    "benchmark-new-models-v101.jsonl",
    "benchmark-openai-sol-v101-rerun.jsonl",
)
NONCANONICAL_SMOKE_INPUTS = (
    "smoke-all-models-qs01.jsonl",
    "smoke-openai-qs01-v101.jsonl",
    "smoke-qwen-flash-qs01.jsonl",
)
DIFFICULTIES = ("easy", "medium", "hard", "critical")
QUALITY_GATE = 8.0


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid JSON in {path}:{number}: {exc}") from exc
        row["_source_file"] = path.name
        rows.append(row)
    return rows


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _is_original_sol_temperature_failure(row: dict[str, Any]) -> bool:
    return (
        row.get("_source_file") == "benchmark-new-models-v101.jsonl"
        and row.get("model_alias") == "ctc-openai-sol"
        and row.get("status") == "FAILED"
        and row.get("http_status") == 400
        and "temperature" in str(row.get("error", "")).casefold()
        and (row.get("settings") or {}).get("temperature") == 0
    )


def load_canonical_results(
    results_root: Path = RESULTS_ROOT,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    dataset = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    case_ids = {case["id"] for case in dataset["cases"]}
    rows: list[dict[str, Any]] = []
    source_manifest = []
    for name in CANONICAL_INPUTS:
        path = results_root / name
        if not path.is_file():
            raise FileNotFoundError(f"required benchmark result is missing: {path}")
        loaded = _read_jsonl(path)
        rows.extend(loaded)
        source_manifest.append({"file": name, "rows": len(loaded), "sha256": _sha256(path)})

    exclusions: list[dict[str, Any]] = []
    canonical: list[dict[str, Any]] = []
    for row in rows:
        if _is_original_sol_temperature_failure(row):
            exclusions.append({
                **row,
                "exclusion_reason": "SUPERSEDED_INFRASTRUCTURE_FAILURE_UNSUPPORTED_TEMPERATURE",
                "replacement_file": "benchmark-openai-sol-v101-rerun.jsonl",
            })
        else:
            canonical.append(row)

    if len(exclusions) != 50:
        raise ValueError(f"expected 50 original Sol compatibility failures, found {len(exclusions)}")
    unknown_ids = {row.get("benchmark_id") for row in canonical} - case_ids
    if unknown_ids:
        raise ValueError(f"canonical results contain unknown benchmark IDs: {sorted(unknown_ids)}")
    keys = [(row.get("benchmark_id"), row.get("model_alias")) for row in canonical]
    duplicates = sorted(key for key, count in _counts(keys).items() if count != 1)
    if duplicates:
        raise ValueError(f"canonical result grain is not unique: {duplicates[:5]}")
    models = sorted({str(row["model_alias"]) for row in canonical})
    expected = len(case_ids) * len(models)
    if len(canonical) != expected:
        raise ValueError(f"expected {expected} canonical model/case rows, found {len(canonical)}")
    per_model = _counts(str(row["model_alias"]) for row in canonical)
    if any(count != len(case_ids) for count in per_model.values()):
        raise ValueError(f"incomplete model coverage: {per_model}")

    metadata = {
        "benchmark_version": dataset["benchmark_version"],
        "models": models,
        "categories": list(dataset["categories"]),
        "case_count": len(case_ids),
        "canonical_rows": len(canonical),
        "infrastructure_failure_rows": len(exclusions),
        "sources": source_manifest,
        "noncanonical_smoke_files": list(NONCANONICAL_SMOKE_INPUTS),
        "dataset": dataset,
    }
    return canonical, exclusions, metadata


def _counts(values: Iterable[Any]) -> dict[Any, int]:
    result: dict[Any, int] = defaultdict(int)
    for value in values:
        result[value] += 1
    return dict(result)


def quality_observation(row: dict[str, Any]) -> tuple[str | None, float | None]:
    """Return the authorized score for one successful response.

    Manual-rubric cases accept only an explicit human score. Deterministic or
    LLM-judge fields on such a record are never substituted silently.
    """
    if row.get("status") != "SUCCESS":
        return None, None
    evaluation = row.get("evaluation") or {}
    if evaluation.get("manual_review_required"):
        score = evaluation.get("human_score")
        return ("human", float(score)) if score is not None else ("manual_pending", None)
    score = evaluation.get("deterministic_score")
    return ("deterministic", float(score)) if score is not None else (None, None)


def aggregate_metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    successes = [row for row in rows if row.get("status") == "SUCCESS"]
    quality_values: list[float] = []
    automatic = human = pending_manual = 0
    for row in successes:
        method, score = quality_observation(row)
        if method == "deterministic":
            automatic += 1
            quality_values.append(float(score))
        elif method == "human":
            human += 1
            quality_values.append(float(score))
        elif method == "manual_pending":
            pending_manual += 1
    costs = [float(row["cost_usd"]) for row in successes if row.get("cost_usd") is not None]
    latencies = [float(row["latency_ms"]) for row in successes if row.get("latency_ms") is not None]
    attempted = len(rows)
    return {
        "attempted": attempted,
        "successful": len(successes),
        "failed": attempted - len(successes),
        "quality": round(fmean(quality_values), 4) if quality_values else None,
        "quality_scored_n": len(quality_values),
        "automatic_scored_n": automatic,
        "human_scored_n": human,
        "manual_review_pending_n": pending_manual,
        "quality_coverage": round(len(quality_values) / len(successes), 4) if successes else 0.0,
        "reliability": round(10.0 * len(successes) / attempted, 4) if attempted else None,
        "average_latency_ms": round(fmean(latencies), 4) if latencies else None,
        "total_cost_usd": round(sum(costs), 8) if costs else (0.0 if successes else None),
        "average_cost_usd": round(fmean(costs), 8) if costs else (0.0 if successes else None),
        "input_tokens": sum(int(row.get("input_tokens") or 0) for row in successes),
        "output_tokens": sum(int(row.get("output_tokens") or 0) for row in successes),
        "total_tokens": sum(int(row.get("total_tokens") or 0) for row in successes),
    }


def evidence_confidence(scored_n: int) -> str:
    if scored_n <= 0:
        return "none"
    if scored_n == 1:
        return "very_low"
    if scored_n <= 4:
        return "low"
    if scored_n <= 14:
        return "medium"
    return "high"


def passes_quality_gate(quality: float | None, threshold: float = QUALITY_GATE) -> bool:
    return quality is not None and quality >= threshold


def score_model_group(
    grouped_rows: dict[str, list[dict[str, Any]]], models: list[str],
) -> list[dict[str, Any]]:
    metrics = {model: aggregate_metrics(grouped_rows.get(model, [])) for model in models}
    costs = robust_relative_efficiency({model: item["average_cost_usd"] for model, item in metrics.items()})
    latencies = robust_relative_efficiency({model: item["average_latency_ms"] for model, item in metrics.items()})
    output = []
    for model in models:
        item = {"model_alias": model, **metrics[model]}
        item["suitability"] = item["quality"]
        item["cost_efficiency"] = costs[model]
        item["latency_efficiency"] = latencies[model]
        components = (
            item["quality"], item["reliability"], item["suitability"],
            item["cost_efficiency"], item["latency_efficiency"],
        )
        item["model_score"] = (
            calculate_efficiency_model_score(
                quality=item["quality"], reliability=item["reliability"],
                suitability=item["suitability"], cost_efficiency=item["cost_efficiency"],
                latency_efficiency=item["latency_efficiency"],
            )
            if all(value is not None for value in components) else None
        )
        item["quality_gate_pass"] = passes_quality_gate(item["quality"])
        item["confidence"] = evidence_confidence(item["quality_scored_n"])
        output.append(item)
    return output


def select_primary_fallback(
    candidates: list[dict[str, Any]], threshold: float = QUALITY_GATE,
    *, quality_field: str = "quality", score_field: str = "model_score",
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    eligible = [
        item for item in candidates
        if passes_quality_gate(item.get(quality_field), threshold)
        and item.get(score_field) is not None
    ]
    eligible.sort(key=lambda item: (-float(item[score_field]), str(item["model_alias"])))
    return (
        eligible[0] if eligible else None,
        eligible[1] if len(eligible) > 1 else None,
    )


def choose_cell_basis(
    *, direct_scored_n: int, benchmark_case_n: int, manual_pending_n: int,
) -> tuple[str, str]:
    if direct_scored_n == 0 and manual_pending_n > 0:
        return "pending_human_review", "none"
    if direct_scored_n >= 2:
        return "category_difficulty", evidence_confidence(direct_scored_n)
    if direct_scored_n == 1:
        return "category_fallback", "very_low"
    if benchmark_case_n == 0:
        return "category_fallback_unobserved", "very_low"
    return "insufficient_evidence", "none"


def _group_by_model(rows: Iterable[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[str(row["model_alias"])].append(row)
    return dict(grouped)


def _indexed(rows: list[dict[str, Any]], *keys: str) -> dict[tuple[Any, ...], dict[str, Any]]:
    return {tuple(row[key] for key in keys): row for row in rows}


def _with_scope(rows: list[dict[str, Any]], **scope: Any) -> list[dict[str, Any]]:
    return [{**scope, **row} for row in rows]


def _write_csv(path: Path, rows: list[dict[str, Any]], fields: list[str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if fields is None:
        fields = list(rows[0]) if rows else []
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _fmt(value: Any, digits: int = 3) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def _dominance(overall: list[dict[str, Any]]) -> dict[str, list[str]]:
    dominated: dict[str, list[str]] = defaultdict(list)
    required = ("quality", "reliability", "suitability", "average_cost_usd", "average_latency_ms")
    complete = [row for row in overall if all(row.get(key) is not None for key in required)]
    for candidate in complete:
        for other in complete:
            if candidate is other:
                continue
            no_worse = (
                other["quality"] >= candidate["quality"]
                and other["reliability"] >= candidate["reliability"]
                and other["suitability"] >= candidate["suitability"]
                and other["average_cost_usd"] <= candidate["average_cost_usd"]
                and other["average_latency_ms"] <= candidate["average_latency_ms"]
            )
            strict = (
                other["quality"] > candidate["quality"]
                or other["reliability"] > candidate["reliability"]
                or other["suitability"] > candidate["suitability"]
                or other["average_cost_usd"] < candidate["average_cost_usd"]
                or other["average_latency_ms"] < candidate["average_latency_ms"]
            )
            if no_worse and strict:
                dominated[candidate["model_alias"]].append(other["model_alias"])
    return dict(dominated)


def analyze(
    results_root: Path = RESULTS_ROOT, output_dir: Path = DEFAULT_OUTPUT,
) -> dict[str, Any]:
    canonical, exclusions, metadata = load_canonical_results(results_root)
    models = metadata["models"]
    dataset = metadata["dataset"]
    case_map = {case["id"]: case for case in dataset["cases"]}

    overall = score_model_group(_group_by_model(canonical), models)
    overall.sort(key=lambda item: (item["model_score"] is None, -(item["model_score"] or -1)))

    by_category: list[dict[str, Any]] = []
    for category in metadata["categories"]:
        selected = [row for row in canonical if row["category"] == category]
        by_category.extend(_with_scope(score_model_group(_group_by_model(selected), models), category=category))

    by_difficulty: list[dict[str, Any]] = []
    for difficulty in DIFFICULTIES:
        selected = [row for row in canonical if row["difficulty"] == difficulty]
        by_difficulty.extend(_with_scope(score_model_group(_group_by_model(selected), models), difficulty=difficulty))

    category_index = _indexed(by_category, "category", "model_alias")
    by_cell: list[dict[str, Any]] = []
    routing_matrix: list[dict[str, Any]] = []
    for category in metadata["categories"]:
        for difficulty in DIFFICULTIES:
            cell_rows = [
                row for row in canonical
                if row["category"] == category and row["difficulty"] == difficulty
            ]
            cell_scores = score_model_group(_group_by_model(cell_rows), models)
            benchmark_case_n = sum(
                1 for case in dataset["cases"]
                if case["category"] == category and case["difficulty"] == difficulty
            )
            representative = cell_scores[0]
            basis, confidence = choose_cell_basis(
                direct_scored_n=representative["quality_scored_n"],
                benchmark_case_n=benchmark_case_n,
                manual_pending_n=representative["manual_review_pending_n"],
            )
            selection_candidates: list[dict[str, Any]] = []
            for direct in cell_scores:
                if basis == "category_difficulty":
                    source = direct
                elif basis.startswith("category_fallback"):
                    source = category_index[(category, direct["model_alias"])]
                else:
                    source = None
                row = {
                    "category": category,
                    "difficulty": difficulty,
                    "benchmark_case_n": benchmark_case_n,
                    **direct,
                    "routing_basis": basis,
                    "routing_confidence": confidence,
                    "selection_quality": source.get("quality") if source else None,
                    "selection_reliability": source.get("reliability") if source else None,
                    "selection_suitability": source.get("suitability") if source else None,
                    "selection_cost_efficiency": source.get("cost_efficiency") if source else None,
                    "selection_latency_efficiency": source.get("latency_efficiency") if source else None,
                    "selection_model_score": source.get("model_score") if source else None,
                    "selection_evidence_n": source.get("quality_scored_n") if source else 0,
                    "selection_quality_gate_pass": (
                        passes_quality_gate(source.get("quality")) if source else False
                    ),
                }
                by_cell.append(row)
                selection_candidates.append({
                    **row,
                    "quality": row["selection_quality"],
                    "model_score": row["selection_model_score"],
                })
            primary, fallback = select_primary_fallback(selection_candidates)
            if basis == "pending_human_review":
                explanation = (
                    "No model selected: every benchmark case in this routing cell requires "
                    "human rubric scoring, and no human scores are present."
                )
            elif primary:
                explanation = (
                    f"{primary['model_alias']} has the highest quality-gated score on "
                    f"{basis.replace('_', ' ')} evidence; {fallback['model_alias'] if fallback else 'no model'} "
                    f"is the next eligible candidate. Direct scored cases per model: "
                    f"{representative['quality_scored_n']}; selection evidence: "
                    f"{primary['selection_evidence_n']}."
                )
            else:
                explanation = (
                    f"No model met the {QUALITY_GATE:.1f}/10 quality gate using "
                    f"{basis.replace('_', ' ')} evidence."
                )
            routing_matrix.append({
                "category": category,
                "difficulty": difficulty,
                "benchmark_case_n": benchmark_case_n,
                "direct_scored_n_per_model": representative["quality_scored_n"],
                "manual_pending_n_per_model": representative["manual_review_pending_n"],
                "evidence_basis": basis,
                "confidence": confidence,
                "primary_model": primary["model_alias"] if primary else None,
                "primary_model_score": primary["selection_model_score"] if primary else None,
                "primary_quality": primary["selection_quality"] if primary else None,
                "primary_evidence_n": primary["selection_evidence_n"] if primary else 0,
                "fallback_model": fallback["model_alias"] if fallback else None,
                "fallback_model_score": fallback["selection_model_score"] if fallback else None,
                "fallback_quality": fallback["selection_quality"] if fallback else None,
                "fallback_evidence_n": fallback["selection_evidence_n"] if fallback else 0,
                "quality_gate": QUALITY_GATE,
                "explanation": explanation,
            })

    manual_rows = []
    for row in canonical:
        evaluation = row.get("evaluation") or {}
        if evaluation.get("manual_review_required"):
            case = case_map[row["benchmark_id"]]
            manual_rows.append({
                "benchmark_id": row["benchmark_id"], "category": row["category"],
                "difficulty": row["difficulty"], "model_alias": row["model_alias"],
                "status": row["status"], "human_score": evaluation.get("human_score"),
                "llm_judge_score": evaluation.get("llm_judge_score"),
                "included_in_quality": evaluation.get("human_score") is not None,
                "rubric": json.dumps(case.get("rubric", []), ensure_ascii=False),
                "source_file": row["_source_file"],
            })
    exclusion_rows = [{
        "benchmark_id": row["benchmark_id"], "category": row["category"],
        "difficulty": row["difficulty"], "model_alias": row["model_alias"],
        "status": row["status"], "http_status": row.get("http_status"),
        "exclusion_reason": row["exclusion_reason"],
        "replacement_file": row["replacement_file"], "source_file": row["_source_file"],
        "error": row.get("error"),
    } for row in exclusions]

    output_dir.mkdir(parents=True, exist_ok=True)
    _write_csv(output_dir / "model_score_overall.csv", overall)
    _write_csv(output_dir / "model_score_by_category.csv", by_category)
    _write_csv(output_dir / "model_score_by_difficulty.csv", by_difficulty)
    _write_csv(output_dir / "model_score_by_category_difficulty.csv", by_cell)
    _write_csv(output_dir / "model_score_routing_matrix.csv", routing_matrix)
    _write_csv(output_dir / "model_score_manual_review_pending.csv", manual_rows)
    _write_csv(output_dir / "model_score_exclusions.csv", exclusion_rows)

    dominance = _dominance(overall)
    report = render_report(
        metadata=metadata, overall=overall, by_category=by_category,
        by_difficulty=by_difficulty, routing_matrix=routing_matrix,
        manual_rows=manual_rows, exclusions=exclusion_rows, dominance=dominance,
    )
    (output_dir / "model_score_report.md").write_text(report, encoding="utf-8")
    manifest = {
        key: value for key, value in metadata.items() if key != "dataset"
    }
    manifest.update({
        "quality_gate": QUALITY_GATE,
        "formula": "0.40*Quality + 0.20*Reliability + 0.20*Suitability + 0.10*CostEfficiency + 0.10*LatencyEfficiency",
        "manual_review_pending_rows": len(manual_rows),
        "outputs": sorted(path.name for path in output_dir.iterdir() if path.is_file()),
    })
    (output_dir / "model_score_manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )
    return {
        "overall": overall, "by_category": by_category,
        "by_difficulty": by_difficulty, "by_cell": by_cell,
        "routing_matrix": routing_matrix, "manual_rows": manual_rows,
        "exclusions": exclusion_rows, "dominance": dominance,
        "metadata": metadata,
    }


def render_report(
    *, metadata: dict[str, Any], overall: list[dict[str, Any]],
    by_category: list[dict[str, Any]], by_difficulty: list[dict[str, Any]],
    routing_matrix: list[dict[str, Any]], manual_rows: list[dict[str, Any]],
    exclusions: list[dict[str, Any]], dominance: dict[str, list[str]],
) -> str:
    lines = [
        "# CTC ARCH Model Score analysis",
        "",
        "## Executive summary",
        "",
        f"This analysis compares {len(overall)} models across {metadata['canonical_rows']} canonical model/case observations. "
        f"It excludes and preserves {len(exclusions)} superseded GPT-5.6 Sol temperature-compatibility failures as infrastructure failures. "
        f"There are {len(manual_rows)} successful responses awaiting human rubric scores; none received an automatic quality score.",
        "",
        "The routing matrix is an experimental recommendation only. It has not been deployed to the AI Router.",
        "",
        "## Overall comparison",
        "",
        "| Rank | Model | Score | Q | R | S | Cost eff. | Latency eff. | Total cost | Avg cost | Avg latency ms | Tokens | Scored n | Manual pending |",
        "|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for rank, row in enumerate(overall, 1):
        lines.append(
            f"| {rank} | {row['model_alias']} | {_fmt(row['model_score'])} | {_fmt(row['quality'])} | "
            f"{_fmt(row['reliability'])} | {_fmt(row['suitability'])} | {_fmt(row['cost_efficiency'])} | "
            f"{_fmt(row['latency_efficiency'])} | ${_fmt(row['total_cost_usd'], 6)} | "
            f"${_fmt(row['average_cost_usd'], 6)} | {_fmt(row['average_latency_ms'], 1)} | "
            f"{row['total_tokens']} | {row['quality_scored_n']} | {row['manual_review_pending_n']} |"
        )
    lines.extend([
        "",
        "## Category comparison",
        "",
        "| Category | Primary (score) | Fallback (score) | Quality n/model | Confidence |",
        "|---|---|---|---:|---|",
    ])
    category_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in by_category:
        category_groups[row["category"]].append(row)
    for category in metadata["categories"]:
        candidates = category_groups[category]
        primary, fallback = select_primary_fallback(candidates)
        sample = candidates[0]
        primary_text = f"{primary['model_alias']} ({_fmt(primary['model_score'])})" if primary else "Pending human review"
        fallback_text = f"{fallback['model_alias']} ({_fmt(fallback['model_score'])})" if fallback else "—"
        lines.append(
            f"| {category} | {primary_text} | {fallback_text} | "
            f"{sample['quality_scored_n']} | {sample['confidence']} |"
        )
    lines.extend([
        "",
        "## Difficulty comparison",
        "",
        "| Difficulty | Primary (score) | Fallback (score) | Quality n/model | Confidence |",
        "|---|---|---|---:|---|",
    ])
    difficulty_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in by_difficulty:
        difficulty_groups[row["difficulty"]].append(row)
    for difficulty in DIFFICULTIES:
        candidates = difficulty_groups[difficulty]
        primary, fallback = select_primary_fallback(candidates)
        sample = candidates[0]
        primary_text = f"{primary['model_alias']} ({_fmt(primary['model_score'])})" if primary else "Pending"
        fallback_text = f"{fallback['model_alias']} ({_fmt(fallback['model_score'])})" if fallback else "—"
        lines.append(
            f"| {difficulty} | {primary_text} | {fallback_text} | "
            f"{sample['quality_scored_n']} | {sample['confidence']} |"
        )
    lines.extend([
        "",
        "## Routing matrix",
        "",
        "Confidence describes evidence coverage, not a statistical confidence interval. Cells with one direct automatically scored case use category-level measured evidence; cells with two use direct category × difficulty evidence. Manual-only cells remain unassigned.",
        "",
        "| Category | Difficulty | Primary (score) | Fallback (score) | Direct n/model | Basis | Confidence |",
        "|---|---|---|---|---:|---|---|",
    ])
    for row in routing_matrix:
        primary = f"{row['primary_model']} ({_fmt(row['primary_model_score'])})" if row["primary_model"] else "Pending"
        fallback = f"{row['fallback_model']} ({_fmt(row['fallback_model_score'])})" if row["fallback_model"] else "—"
        lines.append(
            f"| {row['category']} | {row['difficulty']} | {primary} | {fallback} | "
            f"{row['direct_scored_n_per_model']} | {row['evidence_basis']} | {row['confidence']} |"
        )
    lines.extend([
        "",
        "## Method",
        "",
        "`ModelScore = 0.40*Quality + 0.20*Reliability + 0.20*Suitability + 0.10*CostEfficiency + 0.10*LatencyEfficiency`.",
        "",
        f"The production-selection quality gate is unchanged at **{QUALITY_GATE:.1f}/10**. Quality is the mean of available deterministic scores for automatically evaluated cases and explicit human scores for rubric cases. Pending manual cases are excluded from the quality denominator, disclosed through coverage fields, and listed separately. Reliability is the successful-request rate on canonical attempts. Suitability is measured quality for the routing scope; sparse cells explicitly use category-level measured evidence rather than model-family labels.",
        "All eight models completed all 50 canonical requests successfully, so reliability is 10/10 for every model and does not differentiate this run. The 8/10 quality gate is retained because the current evidence does not justify changing it: it blocks the clearly weak low-cost result while the remaining boundary evidence is sparse and manual scoring is incomplete.",
        "",
        "Cost and latency efficiency are relative to the candidates in the same comparison. Raw average values are log transformed, winsorized at the 10th and 90th percentiles, and mapped lower-is-better to 0–10. This limits domination by one extreme while retaining the raw measurements.",
        "",
        "## Manual evaluation gap",
        "",
        f"{len(manual_rows)} model/case responses remain unscored by a human: five professional-writing cases and ARC-04 for each model. Professional-writing routing and the architecture/hard cell are therefore deliberately unassigned.",
        "",
        "## Infrastructure failures and provenance",
        "",
        f"The original {len(exclusions)} `ctc-openai-sol` HTTP 400 records are retained in `model_score_exclusions.csv` and excluded because the clean rerun supersedes the unsupported-temperature infrastructure failure. Smoke files are excluded because they duplicate benchmark cases and were not full comparable runs.",
        "",
    ])
    for source in metadata["sources"]:
        lines.append(f"- `{source['file']}` — {source['rows']} rows, SHA-256 `{source['sha256']}`")
    lines.extend(["", "## Potentially redundant or dominated candidates", ""])
    if dominance:
        for model, dominators in sorted(dominance.items()):
            lines.append(f"- `{model}` is overall Pareto-dominated by: {', '.join(f'`{item}`' for item in sorted(dominators))}. Do not remove it until manual scores and repeated runs are available.")
    else:
        lines.append("- No model is strictly Pareto-dominated on quality, reliability, average cost, and average latency.")
    lines.extend([
        "",
        "## Limitations",
        "",
        "- Each model/case has one canonical execution, so latency and correctness variability are not estimated.",
        "- Manual rubric scores are still absent, preventing evidence-based writing and one architecture-hard selection.",
        "- Category × difficulty cells contain zero, one, or two cases per model; confidence labels make this sparsity explicit.",
        "- Relative efficiency scores will change if the candidate set changes. Raw cost and latency are retained for recomputation.",
        "- These outputs are analysis artifacts only and do not change production routing.",
        "",
    ])
    return "\n".join(lines)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build CTC ARCH Model Score analysis outputs")
    parser.add_argument("--results-dir", type=Path, default=RESULTS_ROOT)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    result = analyze(args.results_dir, args.output_dir)
    print(json.dumps({
        "canonical_rows": result["metadata"]["canonical_rows"],
        "models": result["metadata"]["models"],
        "infrastructure_failures_excluded": len(result["exclusions"]),
        "manual_review_pending": len(result["manual_rows"]),
        "routing_cells": len(result["routing_matrix"]),
        "output_dir": str(args.output_dir),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
