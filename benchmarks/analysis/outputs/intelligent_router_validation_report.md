# CTC ARCH Intelligent Router V1 validation

No provider calls were made. This is an offline replay of the 50 canonical benchmark cases.

## Complexity validation

Original thresholds: 0–25 Easy, >25–50 Medium, >50–75 Hard, >75 Critical.

Calibrated active thresholds: 0–23.5 Easy, >23.5–29.5 Medium, >29.5–35.5 Hard, >35.5 Critical.

Original-threshold accuracy: **46.0%**.
Calibrated-threshold accuracy: **52.0%**.
Task-category accuracy: **98.0%** (49/50; GEN-05 is classified as complex reasoning rather than general).

The calibration is deliberately constrained and transparent; it does not use case IDs or labels at runtime. The benchmark consists of concise prompts and several labels express relative within-category difficulty, especially vision, so prompt-only class accuracy remains a limitation.

### Original-threshold confusion matrix

| Expected \ Predicted | Easy | Medium | Hard | Critical |
|---|---:|---:|---:|---:|
| Easy | 9 | 2 | 0 | 0 |
| Medium | 5 | 13 | 1 | 0 |
| Hard | 3 | 8 | 1 | 0 |
| Critical | 0 | 7 | 1 | 0 |

### Calibrated-threshold confusion matrix

| Expected \ Predicted | Easy | Medium | Hard | Critical |
|---|---:|---:|---:|---:|
| Easy | 9 | 1 | 1 | 0 |
| Medium | 3 | 7 | 5 | 4 |
| Hard | 3 | 3 | 4 | 2 |
| Critical | 0 | 2 | 0 | 6 |

### Per-class recall (calibrated)

- Easy: 81.8%
- Medium: 36.8%
- Hard: 33.3%
- Critical: 75.0%

### Major misclassifications

- GEN-03: expected medium, predicted critical (37.08).
- WRI-04: expected hard, predicted easy (16.29).
- WRI-05: expected critical, predicted medium (26.14).
- QS-03: expected medium, predicted critical (35.88).
- ARC-04: expected hard, predicted easy (10.84).
- DOC-01: expected easy, predicted hard (33.74).
- DOC-03: expected medium, predicted critical (47.35).
- XLS-03: expected medium, predicted critical (54.29).
- VIS-05: expected critical, predicted medium (26.65).
- COD-04: expected hard, predicted easy (21.04).

## Routing simulation

### Selected-model distribution

- ctc-openai: 39
- ctc-openai-sol: 6
- ctc-qwen-balanced: 5

### Requested family distribution

- Luna: 39
- Sol: 6
- Sonnet: 0
- Opus: 0
- Qwen: 5
- Gemini: 0

The per-case complexity and routing decisions are in `complexity_validation_v1.csv` and `routing_simulation_v1.csv`.
