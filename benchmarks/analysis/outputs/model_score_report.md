# CTC ARCH Model Score analysis

## Executive summary

This analysis compares 8 models across 400 canonical model/case observations. It excludes and preserves 50 superseded GPT-5.6 Sol temperature-compatibility failures as infrastructure failures. There are 48 successful responses awaiting human rubric scores; none received an automatic quality score.

The routing matrix is an experimental recommendation only. It has not been deployed to the AI Router.

## Overall comparison

| Rank | Model | Score | Q | R | S | Cost eff. | Latency eff. | Total cost | Avg cost | Avg latency ms | Tokens | Scored n | Manual pending |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | ctc-openai | 9.588 | 9.360 | 10.000 | 9.360 | 9.720 | 10.000 | $0.006920 | $0.000138 | 2078.7 | 12741 | 44 | 6 |
| 2 | ctc-openai-sol | 8.839 | 9.595 | 10.000 | 9.595 | 1.794 | 9.027 | $0.094916 | $0.001898 | 3290.3 | 11441 | 44 | 6 |
| 3 | ctc-claude-sonnet | 8.170 | 9.273 | 10.000 | 9.273 | 1.239 | 4.821 | $0.113608 | $0.002272 | 5864.3 | 20932 | 44 | 6 |
| 4 | ctc-qwen-balanced | 7.723 | 8.913 | 10.000 | 8.913 | 3.749 | 0.000 | $0.050321 | $0.001006 | 11939.8 | 31708 | 44 | 6 |
| 5 | ctc-qwen-strong | 7.683 | 8.951 | 10.000 | 8.951 | 1.166 | 1.955 | $0.116324 | $0.002326 | 8633.0 | 25972 | 44 | 6 |
| 6 | ctc-claude-opus | 7.674 | 8.927 | 10.000 | 8.927 | 0.000 | 3.181 | $0.408270 | $0.008165 | 7320.3 | 25902 | 44 | 6 |
| 7 | ctc-gemini | 7.390 | 8.004 | 10.000 | 8.004 | 1.754 | 4.123 | $0.096164 | $0.001923 | 6445.6 | 34319 | 44 | 6 |
| 8 | ctc-qwen-flash | 5.111 | 3.485 | 10.000 | 3.485 | 10.000 | 0.201 | $0.004992 | $0.000100 | 10919.8 | 44684 | 44 | 6 |

## Category comparison

| Category | Primary (score) | Fallback (score) | Quality n/model | Confidence |
|---|---|---|---:|---|
| general | ctc-openai (9.300) | ctc-openai-sol (8.510) | 5 | medium |
| professional_writing | Pending human review | — | 0 | none |
| construction | ctc-openai (10.000) | ctc-openai-sol (9.051) | 5 | medium |
| estimating_qs | ctc-openai (9.739) | ctc-openai-sol (9.053) | 5 | medium |
| architecture_design | ctc-openai (8.965) | ctc-qwen-strong (8.673) | 4 | low |
| document_analysis | ctc-openai (9.739) | ctc-openai-sol (8.966) | 5 | medium |
| excel_data | ctc-openai (9.981) | ctc-qwen-balanced (8.918) | 5 | medium |
| vision | ctc-openai (9.939) | ctc-openai-sol (9.053) | 5 | medium |
| complex_reasoning | ctc-openai-sol (8.645) | ctc-qwen-balanced (7.277) | 5 | medium |
| coding_automation | ctc-openai (9.928) | ctc-openai-sol (9.341) | 5 | medium |

## Difficulty comparison

| Difficulty | Primary (score) | Fallback (score) | Quality n/model | Confidence |
|---|---|---|---:|---|
| easy | ctc-openai (9.642) | ctc-openai-sol (8.666) | 10 | medium |
| medium | ctc-openai (9.552) | ctc-openai-sol (8.662) | 17 | high |
| hard | ctc-openai (9.463) | ctc-openai-sol (9.127) | 10 | medium |
| critical | ctc-openai (9.787) | ctc-openai-sol (9.106) | 7 | medium |

## Routing matrix

Confidence describes evidence coverage, not a statistical confidence interval. Cells with one direct automatically scored case use category-level measured evidence; cells with two use direct category × difficulty evidence. Manual-only cells remain unassigned.

| Category | Difficulty | Primary (score) | Fallback (score) | Direct n/model | Basis | Confidence |
|---|---|---|---|---:|---|---|
| general | easy | ctc-openai (9.250) | ctc-openai-sol (8.471) | 2 | category_difficulty | low |
| general | medium | ctc-openai (9.000) | ctc-openai-sol (8.379) | 2 | category_difficulty | low |
| general | hard | ctc-openai (9.300) | ctc-openai-sol (8.510) | 1 | category_fallback | very_low |
| general | critical | ctc-openai (9.300) | ctc-openai-sol (8.510) | 0 | category_fallback_unobserved | very_low |
| professional_writing | easy | Pending | — | 0 | pending_human_review | none |
| professional_writing | medium | Pending | — | 0 | pending_human_review | none |
| professional_writing | hard | Pending | — | 0 | pending_human_review | none |
| professional_writing | critical | Pending | — | 0 | pending_human_review | none |
| construction | easy | ctc-openai (10.000) | ctc-openai-sol (9.051) | 1 | category_fallback | very_low |
| construction | medium | ctc-openai (10.000) | ctc-openai-sol (9.156) | 2 | category_difficulty | low |
| construction | hard | ctc-openai (10.000) | ctc-openai-sol (9.051) | 1 | category_fallback | very_low |
| construction | critical | ctc-openai (10.000) | ctc-openai-sol (9.051) | 1 | category_fallback | very_low |
| estimating_qs | easy | ctc-openai (9.739) | ctc-openai-sol (9.053) | 1 | category_fallback | very_low |
| estimating_qs | medium | ctc-openai (9.982) | ctc-openai-sol (9.128) | 2 | category_difficulty | low |
| estimating_qs | hard | ctc-openai (9.739) | ctc-openai-sol (9.053) | 1 | category_fallback | very_low |
| estimating_qs | critical | ctc-openai (9.739) | ctc-openai-sol (9.053) | 1 | category_fallback | very_low |
| architecture_design | easy | ctc-openai (8.965) | ctc-qwen-strong (8.673) | 1 | category_fallback | very_low |
| architecture_design | medium | ctc-qwen-balanced (9.130) | ctc-claude-sonnet (8.688) | 2 | category_difficulty | low |
| architecture_design | hard | Pending | — | 0 | pending_human_review | none |
| architecture_design | critical | ctc-openai (8.965) | ctc-qwen-strong (8.673) | 1 | category_fallback | very_low |
| document_analysis | easy | ctc-openai (9.739) | ctc-openai-sol (8.966) | 1 | category_fallback | very_low |
| document_analysis | medium | ctc-openai (9.384) | ctc-gemini (9.270) | 2 | category_difficulty | low |
| document_analysis | hard | ctc-openai (9.739) | ctc-openai-sol (8.966) | 1 | category_fallback | very_low |
| document_analysis | critical | ctc-openai (9.739) | ctc-openai-sol (8.966) | 1 | category_fallback | very_low |
| excel_data | easy | ctc-openai (9.981) | ctc-qwen-balanced (8.918) | 1 | category_fallback | very_low |
| excel_data | medium | ctc-openai (9.981) | ctc-openai-sol (9.191) | 2 | category_difficulty | low |
| excel_data | hard | ctc-openai (9.987) | ctc-qwen-balanced (8.976) | 2 | category_difficulty | low |
| excel_data | critical | ctc-openai (9.981) | ctc-qwen-balanced (8.918) | 0 | category_fallback_unobserved | very_low |
| vision | easy | ctc-openai (9.939) | ctc-openai-sol (9.053) | 1 | category_fallback | very_low |
| vision | medium | ctc-openai (9.936) | ctc-openai-sol (9.052) | 2 | category_difficulty | low |
| vision | hard | ctc-openai (9.939) | ctc-openai-sol (9.053) | 1 | category_fallback | very_low |
| vision | critical | ctc-openai (9.939) | ctc-openai-sol (9.053) | 1 | category_fallback | very_low |
| complex_reasoning | easy | ctc-openai-sol (8.645) | ctc-qwen-balanced (7.277) | 1 | category_fallback | very_low |
| complex_reasoning | medium | ctc-openai-sol (8.645) | ctc-qwen-balanced (7.277) | 1 | category_fallback | very_low |
| complex_reasoning | hard | ctc-openai-sol (9.273) | — | 2 | category_difficulty | low |
| complex_reasoning | critical | ctc-openai-sol (8.645) | ctc-qwen-balanced (7.277) | 1 | category_fallback | very_low |
| coding_automation | easy | ctc-openai (9.928) | ctc-openai-sol (9.341) | 1 | category_fallback | very_low |
| coding_automation | medium | ctc-openai (9.998) | ctc-openai-sol (9.248) | 2 | category_difficulty | low |
| coding_automation | hard | ctc-openai (9.928) | ctc-openai-sol (9.341) | 1 | category_fallback | very_low |
| coding_automation | critical | ctc-openai (9.928) | ctc-openai-sol (9.341) | 1 | category_fallback | very_low |

## Method

`ModelScore = 0.40*Quality + 0.20*Reliability + 0.20*Suitability + 0.10*CostEfficiency + 0.10*LatencyEfficiency`.

The production-selection quality gate is unchanged at **8.0/10**. Quality is the mean of available deterministic scores for automatically evaluated cases and explicit human scores for rubric cases. Pending manual cases are excluded from the quality denominator, disclosed through coverage fields, and listed separately. Reliability is the successful-request rate on canonical attempts. Suitability is measured quality for the routing scope; sparse cells explicitly use category-level measured evidence rather than model-family labels.
All eight models completed all 50 canonical requests successfully, so reliability is 10/10 for every model and does not differentiate this run. The 8/10 quality gate is retained because the current evidence does not justify changing it: it blocks the clearly weak low-cost result while the remaining boundary evidence is sparse and manual scoring is incomplete.

Cost and latency efficiency are relative to the candidates in the same comparison. Raw average values are log transformed, winsorized at the 10th and 90th percentiles, and mapped lower-is-better to 0–10. This limits domination by one extreme while retaining the raw measurements.

## Manual evaluation gap

48 model/case responses remain unscored by a human: five professional-writing cases and ARC-04 for each model. Professional-writing routing and the architecture/hard cell are therefore deliberately unassigned.

## Infrastructure failures and provenance

The original 50 `ctc-openai-sol` HTTP 400 records are retained in `model_score_exclusions.csv` and excluded because the clean rerun supersedes the unsupported-temperature infrastructure failure. Smoke files are excluded because they duplicate benchmark cases and were not full comparable runs.

- `full-benchmark-v101.jsonl` — 250 rows, SHA-256 `d65c75ad7480725edfa331e836f375886b06f04cb451cdc24c5d821c400d0ea3`
- `benchmark-new-models-v101.jsonl` — 150 rows, SHA-256 `52626ef4ebce29e23472578fc756d3e73158e24ca022903472cba4200735f333`
- `benchmark-openai-sol-v101-rerun.jsonl` — 50 rows, SHA-256 `f41d8e6d5e861c78ad4ae255a66fe5eeeed84bd33b52d54558371dbb1565a83d`

## Potentially redundant or dominated candidates

- `ctc-claude-opus` is overall Pareto-dominated by: `ctc-claude-sonnet`, `ctc-openai`, `ctc-openai-sol`. Do not remove it until manual scores and repeated runs are available.
- `ctc-claude-sonnet` is overall Pareto-dominated by: `ctc-openai`, `ctc-openai-sol`. Do not remove it until manual scores and repeated runs are available.
- `ctc-gemini` is overall Pareto-dominated by: `ctc-openai`, `ctc-openai-sol`. Do not remove it until manual scores and repeated runs are available.
- `ctc-qwen-balanced` is overall Pareto-dominated by: `ctc-openai`. Do not remove it until manual scores and repeated runs are available.
- `ctc-qwen-strong` is overall Pareto-dominated by: `ctc-claude-sonnet`, `ctc-openai`, `ctc-openai-sol`. Do not remove it until manual scores and repeated runs are available.

## Limitations

- Each model/case has one canonical execution, so latency and correctness variability are not estimated.
- Manual rubric scores are still absent, preventing evidence-based writing and one architecture-hard selection.
- Category × difficulty cells contain zero, one, or two cases per model; confidence labels make this sparsity explicit.
- Relative efficiency scores will change if the candidate set changes. Raw cost and latency are retained for recomputation.
- These outputs are analysis artifacts only and do not change production routing.
