# CTC ARCH Intelligent Router V2 validation

Offline replay through `RoutingService.preview`; no provider or model call was made and no prompt text is stored here.

## Difficulty classification on the 50 canonical benchmark cases

V2 thresholds: Easy 0–10.61, Medium >10.61–15.35, Hard >15.35–20.1, Critical >20.1.

| Metric | Router V1 | Router V2 |
|---|---:|---:|
| Exact accuracy | 52.0% | 64.0% |
| Macro F1 | 0.523 | 0.640 |
| Within one class | 80.0% | 96.0% |
| Off-by-two-or-more errors | 10 | 2 |
| Mean absolute class error | 0.68 | 0.40 |

### Router V1 per class

| Class | Precision | Recall | F1 | Support |
|---|---:|---:|---:|---:|
| Easy | 0.60 | 0.82 | 0.69 | 11 |
| Medium | 0.54 | 0.37 | 0.44 | 19 |
| Hard | 0.40 | 0.33 | 0.36 | 12 |
| Critical | 0.50 | 0.75 | 0.60 | 8 |

### Router V2 per class

| Class | Precision | Recall | F1 | Support |
|---|---:|---:|---:|---:|
| Easy | 0.89 | 0.73 | 0.80 | 11 |
| Medium | 0.71 | 0.63 | 0.67 | 19 |
| Hard | 0.50 | 0.58 | 0.54 | 12 |
| Critical | 0.50 | 0.62 | 0.56 | 8 |

### Router V1 confusion matrix

| Expected \ Predicted | Easy | Medium | Hard | Critical |
|---|---:|---:|---:|---:|
| Easy | 9 | 1 | 1 | 0 |
| Medium | 3 | 7 | 5 | 4 |
| Hard | 3 | 3 | 4 | 2 |
| Critical | 0 | 2 | 0 | 6 |

### Router V2 confusion matrix

| Expected \ Predicted | Easy | Medium | Hard | Critical |
|---|---:|---:|---:|---:|
| Easy | 8 | 3 | 0 | 0 |
| Medium | 1 | 12 | 4 | 2 |
| Hard | 0 | 2 | 7 | 3 |
| Critical | 0 | 0 | 3 | 5 |

Task-category accuracy (unchanged classifier): **98.0%** on the benchmark (GEN-05 (general -> complex_reasoning)).

## Held-out CTC validation set (frozen before calibration)

20 synthetic CTC-style cases from `benchmarks/validation/ctc_validation_v2.json`, evaluated once with the frozen thresholds.

| Metric | Router V1 | Router V2 |
|---|---:|---:|
| Exact accuracy | 40.0% | 60.0% |
| Macro F1 | 0.332 | 0.577 |
| Within one class | 70.0% | 95.0% |
| Off-by-two-or-more errors | 6 | 1 |

### Router V2 per class (held-out)

| Class | Precision | Recall | F1 | Support |
|---|---:|---:|---:|---:|
| Easy | 1.00 | 1.00 | 1.00 | 6 |
| Medium | 1.00 | 0.33 | 0.50 | 6 |
| Hard | 0.40 | 0.33 | 0.36 | 6 |
| Critical | 0.29 | 1.00 | 0.44 | 2 |

### Router V2 confusion matrix (held-out)

| Expected \ Predicted | Easy | Medium | Hard | Critical |
|---|---:|---:|---:|---:|
| Easy | 6 | 0 | 0 | 0 |
| Medium | 0 | 2 | 3 | 1 |
| Hard | 0 | 0 | 2 | 4 |
| Critical | 0 | 0 | 0 | 2 |

Task-category accuracy on the held-out set: **75.0%** (VAL-CON-01 (construction -> general); VAL-QS-01 (estimating_qs -> general); VAL-ARC-03 (architecture_design -> professional_writing); VAL-WRI-03 (professional_writing -> construction); VAL-REA-02 (complex_reasoning -> construction)).

## Routing simulation (50 cases, no provider calls)

### v1

Selected models: ctc-openai 39, ctc-openai-sol 6, ctc-qwen-balanced 5.
Fallbacks: ctc-gemini 5, ctc-openai-sol 28, ctc-qwen-balanced 12, ctc-qwen-strong 5.
Evidence basis: category 45, difficulty 5.
Mean score margin over runner-up: 1.0034 (min 0.1562).

By difficulty: critical: {'ctc-openai': 9, 'ctc-openai-sol': 3}; easy: {'ctc-openai': 13, 'ctc-qwen-balanced': 1, 'ctc-openai-sol': 1}; hard: {'ctc-openai': 9, 'ctc-openai-sol': 1}; medium: {'ctc-openai': 8, 'ctc-qwen-balanced': 4, 'ctc-openai-sol': 1}

### v2

Selected models: ctc-openai 44, ctc-openai-sol 6.
Fallbacks: ctc-openai-sol 34, ctc-qwen-balanced 11, ctc-qwen-strong 5.
Evidence basis: category 45, difficulty 5.
Mean score margin over runner-up: 1.0959 (min 0.6031).

By difficulty: critical: {'ctc-openai-sol': 4, 'ctc-openai': 6}; easy: {'ctc-openai': 8, 'ctc-openai-sol': 1}; hard: {'ctc-openai': 14}; medium: {'ctc-openai': 16, 'ctc-openai-sol': 1}

Differences from V1: VIS-01: ctc-qwen-balanced -> ctc-openai (vision/medium, margin 1.2008); VIS-02: ctc-qwen-balanced -> ctc-openai (vision/medium, margin 1.1965); VIS-03: ctc-qwen-balanced -> ctc-openai (vision/easy, margin 1.2398); VIS-04: ctc-qwen-balanced -> ctc-openai (vision/hard, margin 1.1905); VIS-05: ctc-qwen-balanced -> ctc-openai (vision/hard, margin 1.192)

### v2_dominance

Selected models: ctc-openai 44, ctc-openai-sol 6.
Fallbacks: ctc-openai-sol 32, ctc-qwen-balanced 13, ctc-qwen-strong 5.
Evidence basis: category 45, difficulty 5.
Mean score margin over runner-up: 1.1188 (min 0.6031).

By difficulty: critical: {'ctc-openai-sol': 4, 'ctc-openai': 6}; easy: {'ctc-openai': 8, 'ctc-openai-sol': 1}; hard: {'ctc-openai': 14}; medium: {'ctc-openai': 16, 'ctc-openai-sol': 1}

Differences from V1: VIS-01: ctc-qwen-balanced -> ctc-openai (vision/medium, margin 1.2008); VIS-02: ctc-qwen-balanced -> ctc-openai (vision/medium, margin 1.1965); VIS-03: ctc-qwen-balanced -> ctc-openai (vision/easy, margin 1.2398); VIS-04: ctc-qwen-balanced -> ctc-openai (vision/hard, margin 1.1905); VIS-05: ctc-qwen-balanced -> ctc-openai (vision/hard, margin 1.192)

### v2_vision_evidenced

Selected models: ctc-openai 44, ctc-openai-sol 6.
Fallbacks: ctc-openai-sol 34, ctc-qwen-balanced 11, ctc-qwen-strong 5.
Evidence basis: category 45, difficulty 5.
Mean score margin over runner-up: 1.0959 (min 0.6031).

By difficulty: critical: {'ctc-openai-sol': 4, 'ctc-openai': 6}; easy: {'ctc-openai': 8, 'ctc-openai-sol': 1}; hard: {'ctc-openai': 14}; medium: {'ctc-openai': 16, 'ctc-openai-sol': 1}

Differences from V1: VIS-01: ctc-qwen-balanced -> ctc-openai (vision/medium, margin 1.2008); VIS-02: ctc-qwen-balanced -> ctc-openai (vision/medium, margin 1.1965); VIS-03: ctc-qwen-balanced -> ctc-openai (vision/easy, margin 1.2398); VIS-04: ctc-qwen-balanced -> ctc-openai (vision/hard, margin 1.1905); VIS-05: ctc-qwen-balanced -> ctc-openai (vision/hard, margin 1.192)

### v2_dominance_vision

Selected models: ctc-openai 44, ctc-openai-sol 6.
Fallbacks: ctc-openai-sol 32, ctc-qwen-balanced 13, ctc-qwen-strong 5.
Evidence basis: category 45, difficulty 5.
Mean score margin over runner-up: 1.1188 (min 0.6031).

By difficulty: critical: {'ctc-openai-sol': 4, 'ctc-openai': 6}; easy: {'ctc-openai': 8, 'ctc-openai-sol': 1}; hard: {'ctc-openai': 14}; medium: {'ctc-openai': 16, 'ctc-openai-sol': 1}

Differences from V1: VIS-01: ctc-qwen-balanced -> ctc-openai (vision/medium, margin 1.2008); VIS-02: ctc-qwen-balanced -> ctc-openai (vision/medium, margin 1.1965); VIS-03: ctc-qwen-balanced -> ctc-openai (vision/easy, margin 1.2398); VIS-04: ctc-qwen-balanced -> ctc-openai (vision/hard, margin 1.1905); VIS-05: ctc-qwen-balanced -> ctc-openai (vision/hard, margin 1.192)

### v2_parity

Selected models: ctc-openai 44, ctc-openai-sol 6.
Fallbacks: ctc-openai-sol 34, ctc-qwen-balanced 11, ctc-qwen-strong 5.
Evidence basis: category 45, difficulty 5.
Mean score margin over runner-up: 1.0959 (min 0.6031).

By difficulty: critical: {'ctc-openai-sol': 4, 'ctc-openai': 6}; easy: {'ctc-openai': 8, 'ctc-openai-sol': 1}; hard: {'ctc-openai': 14}; medium: {'ctc-openai': 16, 'ctc-openai-sol': 1}

Differences from V1: VIS-01: ctc-qwen-balanced -> ctc-openai (vision/medium, margin 1.2008); VIS-02: ctc-qwen-balanced -> ctc-openai (vision/medium, margin 1.1965); VIS-03: ctc-qwen-balanced -> ctc-openai (vision/easy, margin 1.2398); VIS-04: ctc-qwen-balanced -> ctc-openai (vision/hard, margin 1.1905); VIS-05: ctc-qwen-balanced -> ctc-openai (vision/hard, margin 1.192)

### v2_parity_vision

Selected models: ctc-openai 44, ctc-openai-sol 6.
Fallbacks: ctc-openai-sol 34, ctc-qwen-balanced 11, ctc-qwen-strong 5.
Evidence basis: category 45, difficulty 5.
Mean score margin over runner-up: 1.0959 (min 0.6031).

By difficulty: critical: {'ctc-openai-sol': 4, 'ctc-openai': 6}; easy: {'ctc-openai': 8, 'ctc-openai-sol': 1}; hard: {'ctc-openai': 14}; medium: {'ctc-openai': 16, 'ctc-openai-sol': 1}

Differences from V1: VIS-01: ctc-qwen-balanced -> ctc-openai (vision/medium, margin 1.2008); VIS-02: ctc-qwen-balanced -> ctc-openai (vision/medium, margin 1.1965); VIS-03: ctc-qwen-balanced -> ctc-openai (vision/easy, margin 1.2398); VIS-04: ctc-qwen-balanced -> ctc-openai (vision/hard, margin 1.1905); VIS-05: ctc-qwen-balanced -> ctc-openai (vision/hard, margin 1.192)

## Qwen Balanced analysis

Selections per variant: v1 5, v2 0, v2_dominance 0, v2_vision_evidenced 0, v2_dominance_vision 0, v2_parity 0, v2_parity_vision 0.

| Category | Qwen quality | Qwen latency ms | Fastest model | Fastest ms | Pareto-dominated by |
|---|---:|---:|---|---:|---|
| architecture_design | 7.5 | 15708 | ctc-openai | 2306 | ctc-openai |
| coding_automation | 8.0 | 14017 | ctc-openai-sol | 1907 | ctc-openai |
| complex_reasoning | 8.0 | 11394 | ctc-openai | 2249 | none |
| construction | 10.0 | 6037 | ctc-openai | 1767 | ctc-openai |
| document_analysis | 9.6 | 22720 | ctc-openai | 2256 | ctc-claude-sonnet,ctc-openai,ctc-openai-sol |
| estimating_qs | 8.0 | 11224 | ctc-openai | 1707 | ctc-openai |
| excel_data | 10.0 | 5846 | ctc-openai | 2086 | ctc-openai |
| general | 8.833 | 7234 | ctc-openai | 1931 | ctc-openai |
| professional_writing | n/a | | | | no quality evidence |
| vision | 10.0 | 12888 | ctc-openai | 1701 | ctc-openai |

Per-case Qwen selections with Q/R/S/C/L, dynamic weights, runner-up and margin are in `qwen_balanced_analysis_v2.csv`.

