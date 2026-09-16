"""Offline validation and routing simulation for Intelligent Router V2.

Replays the 50 canonical benchmark cases and the frozen held-out CTC validation
set through Router V1 and Router V2 using ``RoutingService.preview`` only.
No provider or model call is made and no prompt text is written to the outputs.

Outputs (benchmarks/analysis/outputs/):
  complexity_validation_v2.csv          per-case V1/V2 complexity and difficulty
  complexity_validation_v2_holdout.csv  per-case V2 results on the held-out set
  routing_simulation_v2.csv             per-case routing for V1 and each V2 variant
  qwen_balanced_analysis_v2.csv         every simulated selection of Qwen Balanced
  intelligent_router_v2_validation_summary.json
  intelligent_router_v2_validation_report.md
"""
from __future__ import annotations

import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ai-router"))

from router.config import Settings  # noqa: E402
from router.model_scoring import METRICS, dominates  # noqa: E402
from router.policy import DynamicWeightParameters  # noqa: E402
from router.service import RoutingService  # noqa: E402

DATASET = ROOT / "benchmarks" / "benchmark.json"
HOLDOUT = ROOT / "benchmarks" / "validation" / "ctc_validation_v2.json"
MODEL_SCORE_BY_CATEGORY = ROOT / "benchmarks" / "analysis" / "outputs" / "model_score_by_category.csv"
OUTPUT_DIR = Path(__file__).resolve().parent / "outputs"
LEVELS = ("easy", "medium", "hard", "critical")
QWEN_BALANCED = "ctc-qwen-balanced"

# V2 policy variants evaluated for the scoring decision. Each entry overrides
# fields of the loaded V2 policy; "v2" is the shipped policy file as-is.
PARITY_WEIGHTS = {
    "base": {"quality": 0.35, "reliability": 0.20, "suitability": 0.15, "cost": 0.15, "latency": 0.15},
    "complexity": {"quality": 0.15, "reliability": 0.0, "suitability": 0.10, "cost": -0.10, "latency": -0.15},
}
V2_VARIANTS: dict[str, dict[str, Any]] = {
    "v2": {},
    "v2_dominance": {"dominance_enabled": True},
    "v2_vision_evidenced": {"vision_eligibility": "declared_or_evidenced"},
    "v2_dominance_vision": {"dominance_enabled": True, "vision_eligibility": "declared_or_evidenced"},
    "v2_parity": {"dynamic_weights": PARITY_WEIGHTS},
    "v2_parity_vision": {"dynamic_weights": PARITY_WEIGHTS, "vision_eligibility": "declared_or_evidenced"},
}


# ----------------------------------------------------------------- data loading
def load_benchmark_cases() -> list[dict[str, Any]]:
    dataset = json.loads(DATASET.read_text(encoding="utf-8"))
    cases = []
    for case in dataset["cases"]:
        paths = [ROOT / "benchmarks" / name for name in case.get("input_files", [])]
        attachments = [{"name": path.name, "size": path.stat().st_size} for path in paths]
        context = "\n".join(
            path.read_text(encoding="utf-8", errors="ignore")
            for path in paths
            if path.suffix.casefold() not in {".png", ".jpg", ".jpeg", ".webp"}
        )
        cases.append({
            "id": case["id"], "category": case["category"], "difficulty": case["difficulty"],
            "prompt": case["prompt"], "context": context, "attachments": attachments,
            "vision": case["category"] == "vision",
        })
    return cases


def load_holdout_cases() -> list[dict[str, Any]]:
    dataset = json.loads(HOLDOUT.read_text(encoding="utf-8"))
    return [{
        "id": case["id"], "category": case["category"], "difficulty": case["difficulty"],
        "prompt": case["prompt"], "context": case.get("context", ""),
        "attachments": case.get("attachments", []), "vision": False,
    } for case in dataset["cases"]]


def messages_for(case: dict[str, Any]) -> list[dict]:
    if case["vision"]:
        return [{
            "role": "user",
            "content": [
                {"type": "text", "text": case["prompt"]},
                {"type": "image_url", "image_url": {"url": "benchmark-fixture"}},
            ],
        }]
    messages: list[dict] = []
    if case["context"]:
        messages.append({"role": "system", "content": case["context"]})
    messages.append({"role": "user", "content": case["prompt"]})
    return messages


def build_service(version: str, overrides: dict[str, Any] | None = None) -> RoutingService:
    service = RoutingService(Settings(
        intelligent_routing_enabled=True, intelligent_routing_version=version,
    ))
    for name, value in (overrides or {}).items():
        if name == "dynamic_weights":
            value = DynamicWeightParameters(base=dict(value["base"]), complexity=dict(value["complexity"]))
            value.at(0)
            value.at(100)
        object.__setattr__(service.policy, name, value)
    return service


# ----------------------------------------------------------------- metrics
def confusion(rows: list[dict], expected: str, predicted: str) -> dict[str, dict[str, int]]:
    return {
        e: {p: sum(r[expected] == e and r[predicted] == p for r in rows) for p in LEVELS}
        for e in LEVELS
    }


def class_metrics(rows: list[dict], expected: str, predicted: str) -> dict[str, dict[str, float]]:
    out = {}
    for level in LEVELS:
        tp = sum(r[expected] == level and r[predicted] == level for r in rows)
        fp = sum(r[expected] != level and r[predicted] == level for r in rows)
        fn = sum(r[expected] == level and r[predicted] != level for r in rows)
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        out[level] = {"precision": precision, "recall": recall, "f1": f1, "support": tp + fn}
    return out


def summary_metrics(rows: list[dict], expected: str, predicted: str) -> dict[str, Any]:
    per_class = class_metrics(rows, expected, predicted)
    distances = [abs(LEVELS.index(r[expected]) - LEVELS.index(r[predicted])) for r in rows]
    return {
        "accuracy": sum(d == 0 for d in distances) / len(rows),
        "within_one_class": sum(d <= 1 for d in distances) / len(rows),
        "major_errors": sum(d >= 2 for d in distances),
        "mean_absolute_class_error": sum(distances) / len(rows),
        "macro_f1": sum(m["f1"] for m in per_class.values()) / len(LEVELS),
        "per_class": per_class,
        "confusion_matrix": confusion(rows, expected, predicted),
    }


def matrix_markdown(matrix: dict[str, dict[str, int]]) -> list[str]:
    lines = ["| Expected \\ Predicted | Easy | Medium | Hard | Critical |", "|---|---:|---:|---:|---:|"]
    for e in LEVELS:
        lines.append(f"| {e.title()} | " + " | ".join(str(matrix[e][p]) for p in LEVELS) + " |")
    return lines


def class_table(per_class: dict[str, dict[str, float]]) -> list[str]:
    lines = ["| Class | Precision | Recall | F1 | Support |", "|---|---:|---:|---:|---:|"]
    for level in LEVELS:
        m = per_class[level]
        lines.append(f"| {level.title()} | {m['precision']:.2f} | {m['recall']:.2f} | {m['f1']:.2f} | {m['support']} |")
    return lines


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


# ----------------------------------------------------------------- replay
def replay(service: RoutingService, cases: list[dict]) -> list[dict[str, Any]]:
    decisions = []
    for case in cases:
        decision = service.preview(
            case["prompt"], messages=messages_for(case), payload={"attachments": case["attachments"]}
        )
        decisions.append({"case": case, "decision": decision})
    return decisions


def routing_row(variant: str, case: dict, decision) -> dict[str, Any]:
    ranked = [c for c in decision.candidates if c["eligible"]]
    primary = next((c for c in decision.candidates if c["model"] == decision.selected_model), None)
    runner = ranked[1] if len(ranked) > 1 else None
    return {
        "variant": variant,
        "case": case["id"],
        "benchmark_category": case["category"],
        "expected_difficulty": case["difficulty"],
        "category": decision.category.value,
        "difficulty": decision.complexity["difficulty"],
        "complexity_score": decision.complexity["final_score"],
        "selected_model": decision.selected_model,
        "fallback_model": decision.fallback_model,
        "dynamic_score": primary["score"] if primary else None,
        "runner_up": runner["model"] if runner else None,
        "runner_up_score": runner["score"] if runner else None,
        "score_margin": decision.score_margin,
        "evidence_basis": decision.evidence_basis,
        "evidence_sample_size": decision.evidence_sample_size,
        "evidence_confidence": decision.evidence_confidence,
        "eligible_count": len(ranked),
        "rejected": ";".join(f"{c['model']}={c['rejection_reason']}" for c in decision.candidates if not c["eligible"]),
        "dominated": ";".join(f"{c['model']}<{c['dominated_by']}" for c in decision.candidates if c.get("dominated_by")),
    }


def qwen_rows(variant: str, case: dict, decision) -> list[dict[str, Any]]:
    if decision.selected_model != QWEN_BALANCED:
        return []
    ranked = [c for c in decision.candidates if c["eligible"]]
    primary, runner = ranked[0], (ranked[1] if len(ranked) > 1 else None)
    weights = decision.dynamic_weights
    why = []
    if runner:
        for metric in METRICS:
            delta = primary["score_breakdown"][metric] - runner["score_breakdown"][metric]
            if abs(delta) >= 0.01:
                why.append(f"{metric}:{delta:+.3f}")
    return [{
        "variant": variant, "case": case["id"], "category": decision.category.value,
        "difficulty": decision.complexity["difficulty"], "complexity": decision.complexity["final_score"],
        "evidence_basis": primary["evidence_basis"], "evidence_n": primary["evidence_sample_size"],
        "quality": primary["metrics"]["quality"], "reliability": primary["metrics"]["reliability"],
        "suitability": primary["metrics"]["suitability"], "cost_efficiency": primary["metrics"]["cost_efficiency"],
        "latency_efficiency": primary["metrics"]["latency_efficiency"],
        "w_quality": round(weights["quality"], 4), "w_reliability": round(weights["reliability"], 4),
        "w_suitability": round(weights["suitability"], 4), "w_cost": round(weights["cost"], 4),
        "w_latency": round(weights["latency"], 4),
        "final_score": primary["score"], "runner_up": runner["model"] if runner else None,
        "runner_up_score": runner["score"] if runner else None,
        "score_difference": round(primary["score"] - runner["score"], 4) if runner else None,
        "eligible_pool": ",".join(c["model"] for c in ranked),
        "why_qwen_won": " ".join(why) or "only eligible candidate",
    }]


def pareto_table() -> list[dict[str, Any]]:
    """Per category: is Qwen Balanced Pareto-dominated on the five normalized metrics?"""
    with MODEL_SCORE_BY_CATEGORY.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    by_category: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        by_category[row["category"]].append(row)
    table = []
    for category, items in sorted(by_category.items()):
        qwen = next((r for r in items if r["model_alias"] == QWEN_BALANCED), None)
        if not qwen or not qwen["quality"]:
            table.append({"category": category, "qwen_quality": None, "note": "no quality evidence"})
            continue
        metrics = {m: {r["model_alias"]: float(r[m]) for r in items if r[m] != ""} for m in METRICS}
        qwen_metrics = {m: metrics[m][QWEN_BALANCED] for m in METRICS}
        dominators = [
            alias for alias in metrics["quality"]
            if alias != QWEN_BALANCED and all(alias in metrics[m] for m in METRICS)
            and dominates({m: metrics[m][alias] for m in METRICS}, qwen_metrics)
        ]
        fastest = min((r for r in items if r["average_latency_ms"]), key=lambda r: float(r["average_latency_ms"]))
        table.append({
            "category": category,
            "qwen_quality": round(float(qwen["quality"]), 3),
            "qwen_latency_ms": round(float(qwen["average_latency_ms"]), 0),
            "qwen_cost_usd": float(qwen["average_cost_usd"]),
            "best_quality_model": max(items, key=lambda r: float(r["quality"] or 0))["model_alias"],
            "fastest_model": fastest["model_alias"],
            "fastest_latency_ms": round(float(fastest["average_latency_ms"]), 0),
            "dominated_by": ",".join(sorted(dominators)) or "none",
            "note": "",
        })
    return table


# ----------------------------------------------------------------- main
def validate() -> dict[str, Any]:
    benchmark = load_benchmark_cases()
    holdout = load_holdout_cases()
    v1 = build_service("v1")
    v2_services = {name: build_service("v2", overrides) for name, overrides in V2_VARIANTS.items()}

    v1_bench = replay(v1, benchmark)
    v2_bench = {name: replay(service, benchmark) for name, service in v2_services.items()}
    v2_hold = replay(v2_services["v2"], holdout)
    v1_hold = replay(v1, holdout)

    # -- complexity rows
    complexity_rows = []
    for (item_v1, item_v2) in zip(v1_bench, v2_bench["v2"]):
        case = item_v1["case"]
        c1, c2 = item_v1["decision"].complexity, item_v2["decision"].complexity
        row = {
            "case": case["id"], "benchmark_category": case["category"],
            "predicted_category": item_v2["decision"].category.value,
            "category_confidence": item_v2["decision"].category_confidence,
            "expected_difficulty": case["difficulty"],
            "v1_score": c1["final_score"], "v1_difficulty": c1["difficulty"],
            "v2_score": c2["final_score"], "v2_difficulty": c2["difficulty"],
        }
        row.update({f"v2_{name}": value for name, value in c2["components"].items()})
        complexity_rows.append(row)
    holdout_rows = []
    for item, item_v1 in zip(v2_hold, v1_hold):
        case = item["case"]
        c2 = item["decision"].complexity
        row = {
            "case": case["id"], "expected_category": case["category"],
            "predicted_category": item["decision"].category.value,
            "expected_difficulty": case["difficulty"],
            "v1_difficulty": item_v1["decision"].complexity["difficulty"],
            "v2_score": c2["final_score"], "v2_difficulty": c2["difficulty"],
        }
        row.update({f"v2_{name}": value for name, value in c2["components"].items()})
        holdout_rows.append(row)

    v1_metrics = summary_metrics(complexity_rows, "expected_difficulty", "v1_difficulty")
    v2_metrics = summary_metrics(complexity_rows, "expected_difficulty", "v2_difficulty")
    holdout_metrics = summary_metrics(holdout_rows, "expected_difficulty", "v2_difficulty")
    holdout_v1_metrics = summary_metrics(holdout_rows, "expected_difficulty", "v1_difficulty")
    category_accuracy = sum(r["benchmark_category"] == r["predicted_category"] for r in complexity_rows) / len(complexity_rows)
    holdout_category_accuracy = sum(r["expected_category"] == r["predicted_category"] for r in holdout_rows) / len(holdout_rows)
    category_misses = [f"{r['case']} ({r['benchmark_category']} -> {r['predicted_category']})" for r in complexity_rows if r["benchmark_category"] != r["predicted_category"]]
    holdout_category_misses = [f"{r['case']} ({r['expected_category']} -> {r['predicted_category']})" for r in holdout_rows if r["expected_category"] != r["predicted_category"]]

    # -- routing rows
    routing_rows = [routing_row("v1", item["case"], item["decision"]) for item in v1_bench]
    qwen_analysis = []
    for name, items in v2_bench.items():
        for item in items:
            routing_rows.append(routing_row(name, item["case"], item["decision"]))
            qwen_analysis.extend(qwen_rows(name, item["case"], item["decision"]))
    for item in v1_bench:
        qwen_analysis.extend(qwen_rows("v1", item["case"], item["decision"]))

    def distribution(variant: str, key: str | None = None) -> dict[str, Any]:
        rows = [r for r in routing_rows if r["variant"] == variant]
        if key is None:
            return dict(Counter(r["selected_model"] for r in rows))
        grouped: dict[str, Counter] = defaultdict(Counter)
        for r in rows:
            grouped[r[key]][r["selected_model"]] += 1
        return {k: dict(v) for k, v in sorted(grouped.items())}

    variants = ["v1", *V2_VARIANTS]
    distributions = {
        v: {
            "overall": distribution(v),
            "by_category": distribution(v, "category"),
            "by_difficulty": distribution(v, "difficulty"),
            "evidence_basis": dict(Counter(r["evidence_basis"] for r in routing_rows if r["variant"] == v)),
            "fallbacks": dict(Counter(r["fallback_model"] for r in routing_rows if r["variant"] == v)),
            "mean_margin": round(sum(r["score_margin"] or 0 for r in routing_rows if r["variant"] == v) / len(benchmark), 4),
            "min_margin": min(r["score_margin"] or 0 for r in routing_rows if r["variant"] == v),
        }
        for v in variants
    }
    v1_by_case = {r["case"]: r for r in routing_rows if r["variant"] == "v1"}
    differences = {
        v: [
            f"{r['case']}: {v1_by_case[r['case']]['selected_model']} -> {r['selected_model']} "
            f"({r['category']}/{r['difficulty']}, margin {r['score_margin']})"
            for r in routing_rows if r["variant"] == v and r["selected_model"] != v1_by_case[r["case"]]["selected_model"]
        ]
        for v in V2_VARIANTS
    }
    pareto = pareto_table()

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    write_csv(OUTPUT_DIR / "complexity_validation_v2.csv", complexity_rows)
    write_csv(OUTPUT_DIR / "complexity_validation_v2_holdout.csv", holdout_rows)
    write_csv(OUTPUT_DIR / "routing_simulation_v2.csv", routing_rows)
    write_csv(OUTPUT_DIR / "qwen_balanced_analysis_v2.csv", qwen_analysis)
    write_csv(OUTPUT_DIR / "qwen_balanced_pareto_by_category.csv", pareto)

    policy = v2_services["v2"].policy
    t = policy.active_thresholds
    summary = {
        "router_v1": {"benchmark": v1_metrics, "holdout": holdout_v1_metrics},
        "router_v2": {"benchmark": v2_metrics, "holdout": holdout_metrics, "policy_version": policy.version,
                      "weights": policy.complexity_weights,
                      "thresholds": {"easy_max": t.easy_max, "medium_max": t.medium_max, "hard_max": t.hard_max}},
        "category_accuracy": {"benchmark": category_accuracy, "benchmark_misses": category_misses,
                              "holdout": holdout_category_accuracy, "holdout_misses": holdout_category_misses},
        "routing": distributions,
        "routing_differences_vs_v1": differences,
        "qwen_balanced_selections": {v: sum(r["variant"] == v for r in qwen_analysis) for v in variants},
        "qwen_pareto_by_category": pareto,
    }
    (OUTPUT_DIR / "intelligent_router_v2_validation_summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )

    def dist_lines(d: dict[str, Any]) -> list[str]:
        return [f"- {k}: {v}" for k, v in sorted(d.items())]

    report = [
        "# CTC ARCH Intelligent Router V2 validation",
        "",
        "Offline replay through `RoutingService.preview`; no provider or model call was made and no prompt text is stored here.",
        "",
        "## Difficulty classification on the 50 canonical benchmark cases",
        "",
        f"V2 thresholds: Easy 0–{t.easy_max:g}, Medium >{t.easy_max:g}–{t.medium_max:g}, Hard >{t.medium_max:g}–{t.hard_max:g}, Critical >{t.hard_max:g}.",
        "",
        "| Metric | Router V1 | Router V2 |",
        "|---|---:|---:|",
        f"| Exact accuracy | {v1_metrics['accuracy']:.1%} | {v2_metrics['accuracy']:.1%} |",
        f"| Macro F1 | {v1_metrics['macro_f1']:.3f} | {v2_metrics['macro_f1']:.3f} |",
        f"| Within one class | {v1_metrics['within_one_class']:.1%} | {v2_metrics['within_one_class']:.1%} |",
        f"| Off-by-two-or-more errors | {v1_metrics['major_errors']} | {v2_metrics['major_errors']} |",
        f"| Mean absolute class error | {v1_metrics['mean_absolute_class_error']:.2f} | {v2_metrics['mean_absolute_class_error']:.2f} |",
        "",
        "### Router V1 per class", "", *class_table(v1_metrics["per_class"]), "",
        "### Router V2 per class", "", *class_table(v2_metrics["per_class"]), "",
        "### Router V1 confusion matrix", "", *matrix_markdown(v1_metrics["confusion_matrix"]), "",
        "### Router V2 confusion matrix", "", *matrix_markdown(v2_metrics["confusion_matrix"]), "",
        f"Task-category accuracy (unchanged classifier): **{category_accuracy:.1%}** on the benchmark"
        + (f" ({'; '.join(category_misses)})" if category_misses else "") + ".",
        "",
        "## Held-out CTC validation set (frozen before calibration)",
        "",
        f"{len(holdout_rows)} synthetic CTC-style cases from `benchmarks/validation/ctc_validation_v2.json`, evaluated once with the frozen thresholds.",
        "",
        "| Metric | Router V1 | Router V2 |",
        "|---|---:|---:|",
        f"| Exact accuracy | {holdout_v1_metrics['accuracy']:.1%} | {holdout_metrics['accuracy']:.1%} |",
        f"| Macro F1 | {holdout_v1_metrics['macro_f1']:.3f} | {holdout_metrics['macro_f1']:.3f} |",
        f"| Within one class | {holdout_v1_metrics['within_one_class']:.1%} | {holdout_metrics['within_one_class']:.1%} |",
        f"| Off-by-two-or-more errors | {holdout_v1_metrics['major_errors']} | {holdout_metrics['major_errors']} |",
        "",
        "### Router V2 per class (held-out)", "", *class_table(holdout_metrics["per_class"]), "",
        "### Router V2 confusion matrix (held-out)", "", *matrix_markdown(holdout_metrics["confusion_matrix"]), "",
        f"Task-category accuracy on the held-out set: **{holdout_category_accuracy:.1%}**"
        + (f" ({'; '.join(holdout_category_misses)})" if holdout_category_misses else "") + ".",
        "",
        "## Routing simulation (50 cases, no provider calls)",
        "",
    ]
    for v in variants:
        d = distributions[v]
        report += [
            f"### {v}", "",
            "Selected models: " + ", ".join(f"{k} {n}" for k, n in sorted(d["overall"].items())) + ".",
            "Fallbacks: " + ", ".join(f"{k} {n}" for k, n in sorted(d["fallbacks"].items())) + ".",
            "Evidence basis: " + ", ".join(f"{k} {n}" for k, n in sorted(d["evidence_basis"].items())) + ".",
            f"Mean score margin over runner-up: {d['mean_margin']:.4f} (min {d['min_margin']:.4f}).",
            "",
            "By difficulty: " + "; ".join(f"{k}: {v_}" for k, v_ in d["by_difficulty"].items()), "",
        ]
        if v != "v1":
            report += ["Differences from V1: " + ("; ".join(differences[v]) if differences[v] else "none"), ""]
    report += [
        "## Qwen Balanced analysis",
        "",
        "Selections per variant: " + ", ".join(f"{k} {n}" for k, n in summary["qwen_balanced_selections"].items()) + ".",
        "",
        "| Category | Qwen quality | Qwen latency ms | Fastest model | Fastest ms | Pareto-dominated by |",
        "|---|---:|---:|---|---:|---|",
    ]
    for row in pareto:
        if row.get("qwen_quality") is None:
            report.append(f"| {row['category']} | n/a | | | | {row['note']} |")
        else:
            report.append(
                f"| {row['category']} | {row['qwen_quality']} | {row['qwen_latency_ms']:.0f} | {row['fastest_model']} | "
                f"{row['fastest_latency_ms']:.0f} | {row['dominated_by']} |"
            )
    report += ["", "Per-case Qwen selections with Q/R/S/C/L, dynamic weights, runner-up and margin are in `qwen_balanced_analysis_v2.csv`.", ""]
    (OUTPUT_DIR / "intelligent_router_v2_validation_report.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    return summary


if __name__ == "__main__":
    result = validate()
    print(json.dumps({
        "v1_accuracy": result["router_v1"]["benchmark"]["accuracy"],
        "v2_accuracy": result["router_v2"]["benchmark"]["accuracy"],
        "v2_holdout_accuracy": result["router_v2"]["holdout"]["accuracy"],
        "category_accuracy": result["category_accuracy"],
        "routing": {k: v["overall"] for k, v in result["routing"].items()},
        "qwen_selections": result["qwen_balanced_selections"],
    }, indent=2))
