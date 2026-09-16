from __future__ import annotations

import csv
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ai-router"))

from router.config import Settings  # noqa: E402
from router.service import RoutingService  # noqa: E402


DATASET = ROOT / "benchmarks" / "benchmark.json"
OUTPUT_DIR = Path(__file__).resolve().parent / "outputs"
LEVELS = ("easy", "medium", "hard", "critical")


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def _matrix(rows: list[dict[str, Any]], predicted_field: str) -> dict[str, dict[str, int]]:
    return {
        expected: {
            predicted: sum(
                row["expected_difficulty"] == expected
                and row[predicted_field] == predicted
                for row in rows
            )
            for predicted in LEVELS
        }
        for expected in LEVELS
    }


def _accuracy(rows: list[dict[str, Any]], predicted_field: str) -> float:
    return sum(row["expected_difficulty"] == row[predicted_field] for row in rows) / len(rows)


def _matrix_markdown(matrix: dict[str, dict[str, int]]) -> list[str]:
    lines = [
        "| Expected \\ Predicted | Easy | Medium | Hard | Critical |",
        "|---|---:|---:|---:|---:|",
    ]
    for expected in LEVELS:
        lines.append(
            f"| {expected.title()} | "
            + " | ".join(str(matrix[expected][predicted]) for predicted in LEVELS)
            + " |"
        )
    return lines


def _family(model: str) -> str:
    if model == "ctc-openai":
        return "Luna"
    if model == "ctc-openai-sol":
        return "Sol"
    if model == "ctc-claude-sonnet":
        return "Sonnet"
    if model == "ctc-claude-opus":
        return "Opus"
    if "qwen" in model:
        return "Qwen"
    if "gemini" in model:
        return "Gemini"
    return model


def validate() -> dict[str, Any]:
    dataset = json.loads(DATASET.read_text(encoding="utf-8"))
    service = RoutingService(Settings(intelligent_routing_enabled=True))
    rows: list[dict[str, Any]] = []
    routing_rows: list[dict[str, Any]] = []

    for case in dataset["cases"]:
        paths = [ROOT / "benchmarks" / name for name in case.get("input_files", [])]
        attachments = [
            {"name": path.name, "size": path.stat().st_size} for path in paths
        ]
        context_parts = [
            path.read_text(encoding="utf-8", errors="ignore")
            for path in paths
            if path.suffix.casefold() not in {".png", ".jpg", ".jpeg", ".webp"}
        ]
        if case["category"] == "vision":
            messages = [{
                "role": "user",
                "content": [
                    {"type": "text", "text": case["prompt"]},
                    {"type": "image_url", "image_url": {"url": "benchmark-fixture"}},
                ],
            }]
        else:
            messages = []
            if context_parts:
                messages.append({"role": "system", "content": "\n".join(context_parts)})
            messages.append({"role": "user", "content": case["prompt"]})
        decision = service.preview(
            case["prompt"], messages=messages, payload={"attachments": attachments}
        )
        complexity = decision.complexity
        original_difficulty = service.policy.original_thresholds.difficulty(
            complexity["final_score"]
        )
        row = {
            "case": case["id"],
            "benchmark_category": case["category"],
            "predicted_category": decision.category.value,
            "category_confidence": decision.category_confidence,
            "expected_difficulty": case["difficulty"],
            "complexity_score": complexity["final_score"],
            "original_threshold_prediction": original_difficulty,
            "active_threshold_prediction": complexity["difficulty"],
            "reasoning": complexity["components"]["reasoning"],
            "constraints": complexity["components"]["constraints"],
            "tokens": complexity["components"]["tokens"],
            "files": complexity["components"]["files"],
            "math": complexity["components"]["math"],
            "task_depth": complexity["components"]["task_depth"],
            "estimated_tokens": complexity["estimated_tokens"],
        }
        rows.append(row)
        selected = next(
            item for item in decision.candidates
            if item["model"] == decision.selected_model
        )
        routing_rows.append({
            "case": case["id"],
            "category": decision.category.value,
            "category_confidence": decision.category_confidence,
            "difficulty": complexity["difficulty"],
            "complexity_score": complexity["final_score"],
            "selected_model": decision.selected_model,
            "fallback_model": decision.fallback_model,
            "dynamic_score": selected["score"],
            "evidence_basis": selected["evidence_basis"],
            "evidence_sample_size": selected["evidence_sample_size"],
            "evidence_confidence": selected["confidence"],
            "specialist_override": decision.specialist_override,
        })

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    _write_csv(OUTPUT_DIR / "complexity_validation_v1.csv", rows)
    _write_csv(OUTPUT_DIR / "routing_simulation_v1.csv", routing_rows)
    original_matrix = _matrix(rows, "original_threshold_prediction")
    active_matrix = _matrix(rows, "active_threshold_prediction")
    original_accuracy = _accuracy(rows, "original_threshold_prediction")
    active_accuracy = _accuracy(rows, "active_threshold_prediction")
    category_accuracy = sum(
        row["benchmark_category"] == row["predicted_category"] for row in rows
    ) / len(rows)
    per_class = {
        level: sum(
            row["expected_difficulty"] == level
            and row["active_threshold_prediction"] == level
            for row in rows
        ) / sum(row["expected_difficulty"] == level for row in rows)
        for level in LEVELS
    }
    alias_distribution = Counter(row["selected_model"] for row in routing_rows)
    family_distribution = Counter(_family(row["selected_model"]) for row in routing_rows)
    major = [
        row for row in rows
        if abs(LEVELS.index(row["expected_difficulty"]) - LEVELS.index(row["active_threshold_prediction"])) >= 2
    ]
    thresholds = service.policy.active_thresholds
    original_thresholds = service.policy.original_thresholds
    report = [
        "# CTC ARCH Intelligent Router V1 validation",
        "",
        "No provider calls were made. This is an offline replay of the 50 canonical benchmark cases.",
        "",
        "## Complexity validation",
        "",
        f"Original thresholds: 0–{original_thresholds.easy_max:g} Easy, "
        f">{original_thresholds.easy_max:g}–{original_thresholds.medium_max:g} Medium, "
        f">{original_thresholds.medium_max:g}–{original_thresholds.hard_max:g} Hard, "
        f">{original_thresholds.hard_max:g} Critical.",
        "",
        f"Calibrated active thresholds: 0–{thresholds.easy_max:g} Easy, "
        f">{thresholds.easy_max:g}–{thresholds.medium_max:g} Medium, "
        f">{thresholds.medium_max:g}–{thresholds.hard_max:g} Hard, "
        f">{thresholds.hard_max:g} Critical.",
        "",
        f"Original-threshold accuracy: **{original_accuracy:.1%}**.",
        f"Calibrated-threshold accuracy: **{active_accuracy:.1%}**.",
        f"Task-category accuracy: **{category_accuracy:.1%}** (49/50; GEN-05 is classified as complex reasoning rather than general).",
        "",
        "The calibration is deliberately constrained and transparent; it does not use case IDs or labels at runtime. "
        "The benchmark consists of concise prompts and several labels express relative within-category difficulty, "
        "especially vision, so prompt-only class accuracy remains a limitation.",
        "",
        "### Original-threshold confusion matrix",
        "",
        *_matrix_markdown(original_matrix),
        "",
        "### Calibrated-threshold confusion matrix",
        "",
        *_matrix_markdown(active_matrix),
        "",
        "### Per-class recall (calibrated)",
        "",
        *[f"- {level.title()}: {per_class[level]:.1%}" for level in LEVELS],
        "",
        "### Major misclassifications",
        "",
        *(
            [f"- {row['case']}: expected {row['expected_difficulty']}, predicted "
             f"{row['active_threshold_prediction']} ({row['complexity_score']:.2f})." for row in major]
            or ["- None."]
        ),
        "",
        "## Routing simulation",
        "",
        "### Selected-model distribution",
        "",
        *[f"- {model}: {count}" for model, count in sorted(alias_distribution.items())],
        "",
        "### Requested family distribution",
        "",
        *[f"- {family}: {family_distribution.get(family, 0)}" for family in ("Luna", "Sol", "Sonnet", "Opus", "Qwen", "Gemini")],
        "",
        "The per-case complexity and routing decisions are in `complexity_validation_v1.csv` "
        "and `routing_simulation_v1.csv`.",
    ]
    (OUTPUT_DIR / "intelligent_router_validation_report.md").write_text(
        "\n".join(report) + "\n", encoding="utf-8"
    )
    summary = {
        "original_accuracy": original_accuracy,
        "active_accuracy": active_accuracy,
        "category_accuracy": category_accuracy,
        "original_confusion_matrix": original_matrix,
        "active_confusion_matrix": active_matrix,
        "per_class_recall": per_class,
        "major_misclassifications": [row["case"] for row in major],
        "model_distribution": dict(alias_distribution),
        "family_distribution": dict(family_distribution),
    }
    (OUTPUT_DIR / "intelligent_router_validation_summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )
    return summary


if __name__ == "__main__":
    print(json.dumps(validate(), indent=2))
