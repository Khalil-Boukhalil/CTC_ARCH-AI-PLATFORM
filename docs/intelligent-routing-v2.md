# CTC ARCH Intelligent Routing Engine V2

## Status

Implemented behind `INTELLIGENT_ROUTING_VERSION=v2` (default `v1`). Router V1 is untouched and remains the active production engine until V2 is switched on. Every number below comes from an offline replay (`RoutingService.preview`); no provider or model call was made.

| Measure | Router V1 | Router V2 |
|---|---:|---:|
| Difficulty accuracy, 50 benchmark cases (fit) | 52.0% | 64.0% |
| Leave-one-out cross-validated accuracy | not measured | 58.0% |
| 5-fold stratified CV (10 repeats, mean) | not measured | 56.4% |
| Macro F1 (50 cases) | 0.52 | 0.64 |
| Within one class (50 cases) | 80% | 96% |
| Off-by-two-or-more errors (50 cases) | 10 | 2 |
| Held-out CTC set, exact accuracy (20 cases) | 40.0% | 60.0% |
| Held-out within one class | 70% | 95% |
| Task-category accuracy (50 cases) | 98% | 98% (classifier unchanged) |
| Qwen Balanced selected as primary (50-case simulation) | 5 | 0 |

The 70% exact-accuracy target was **not** reached honestly. V2 improves every difficulty metric materially, especially Hard recall (33% → 58%) and the near-elimination of two-class errors, but the exact four-class accuracy is 64% in-sample and 56–60% out-of-sample. Sections 5 and 14 show the residual errors and why they remain.

## 1. Router V1 baseline and architecture assessment

V1 flow (unchanged in V2 except for the complexity engine and two scoring policy switches):

```
request → modality (image_generation → dedicated endpoint; image_analysis; text)
        → task category (regex classifier, 98%)
        → complexity (six components → weighted sum → thresholds → difficulty)
        → candidate eligibility (declared modality capability)
        → evidence lookup (category×difficulty → category → difficulty → overall, minimum n)
        → quality gate (Q ≥ 8.0)
        → dynamic model score (weights move with complexity)
        → primary = best score, fallback = second best → LiteLLM executor
        → response annotated with the ACTUAL final model; structured decision log
```

Assessment: the pipeline is sound and well separated (policy JSON, evidence artifact, executor, logging). V1's weakness is confined to the complexity engine, whose six components were keyword counters: numeric literals (including inside attached documents) counted as "math", function words (`if`, `only`, `then`, `where`) counted as "constraints", operation verbs and JSON key names inflated "task depth", and PNG bytes were converted to tokens. The measured effect: Easy recall 82%, Medium 37%, Hard 33%, Critical 75%, with ten cases misclassified by two or more classes.

## 2. Root causes of the V1 difficulty errors

| Case | Expected → V1 | Structural cause in V1 | V2 |
|---|---|---|---|
| GEN-03 | medium → critical | "then / first / due today / only" counted as 7 constraint hits (99/100) although they are one ordering rule | hard (18.9) |
| WRI-04 | hard → easy | no signal for consequence (tender, bidders, contractual/legal prohibition); no arithmetic, no logic keywords | hard ✓ |
| WRI-05 | critical → medium | same; "variance" and percentages counted as math instead of executive-synthesis burden | hard (19.6) |
| QS-03 | medium → critical | math saturated at 100 because two percentages and three numbers were present; the chain is two explicit steps | medium ✓ |
| ARC-04 | hard → easy | open-ended narrative with four prohibitions had zero keyword hits | hard ✓ |
| DOC-01 | easy → hard | attached report scanned for numbers → math 100 for a pure lookup | medium (12.4) |
| DOC-03 | medium → critical | "must be null", "where", output keys → constraints 77, depth 65 | hard (20.0) |
| XLS-03 | medium → critical | per-row date arithmetic stacked keyword bonuses (reasoning 42, constraints 66, math 100) | critical (26.0) ✗ |
| VIS-05 | critical → medium | PNG bytes → tokens; all vision cases collapsed to 22–29 regardless of task | hard (15.4) |
| COD-04 | hard → easy | number of transformation rules (uppercase, join, zero-pad, prefix) had no signal | hard ✓ |

Generalisable causes: (a) counting numbers instead of measuring the computation chain; (b) counting function words instead of substantive, interacting constraints; (c) no consequence/risk signal; (d) no judgment/verification signal for open-ended or edge-case-laden tasks; (e) input size and image bytes leaking into difficulty; (f) identifiers such as `net_variance_usd` hiding their semantics behind underscores.

## 3. Complexity Engine V2

`ai-router/router/complexity_v2.py`. Eight bounded components (0–100), each with the matched signals exposed in `complexity.signals` for explanation:

| Component | Weight | Measures |
|---|---:|---|
| reasoning | 0.20 | rule statements (must/cannot/before/after/adjacent), inference verbs, optimisation objectives, counterfactual propagation (slips, delayed, becomes), logic-puzzle constructs, enumerated alternatives, uncertainty terms |
| constraints | 0.15 | substantive constraint clauses after stripping output-format phrases, prohibitions, entities referenced by constraints (interaction), format clauses at low weight |
| context | 0.05 | estimated tokens of prompt + conversation + text files; images count as a fixed 400-token allowance |
| artifacts | 0.10 | number of sources, structured data, image perception, cross-source comparison, per-row processing, composite visuals |
| computation | 0.15 | distinct operation types (aggregate, percentage, rate, deduction, comparison, weighted, rounding, temporal, conditional, probability, conversion, geometry, grouping), numerals, requested output identifiers, domain concepts whose procedure must be inferred (retention, certificate, float, expected value, …) |
| task_depth | 0.15 | non-trivial stages (compute, compare, decide, transform, handle), sequence markers, output fields, nested output, sections |
| risk | 0.10 | consequence vocabulary (tender, contract, certificate, invoice, payroll, safety, legal, executive, client…), explicit prohibitions on claims/opinions, external audience; halved when the output is a pure extraction |
| judgment | 0.10 | deliverable type (sentence / short / long document), required inclusions, edge cases (null, tie, negative, empty, impossible, rounding rules), tone requirements |

```
ComplexityScore = Σ w_i · component_i        (weights above, Σ w_i = 1, linear)
Difficulty:  Easy ≤ 10.61 < Medium ≤ 15.35 < Hard ≤ 20.10 < Critical
```

The engine is deterministic, dependency-free, and category-agnostic (no category priors). A weighted power mean (`aggregation_exponent` in the policy, default 1.0) was evaluated and did not improve cross-validated accuracy, so the linear form is kept.

Weights were fixed a priori from the design rationale before calibration. Three alternative profiles (correlation-derived, equal, and a revised design profile) were compared by cross-validation; the a priori profile had the best ordinal behaviour (fewest two-class errors, highest Hard recall) and is the one shipped.

## 4. Calibration and validation methodology

1. **Held-out set frozen first.** `benchmarks/validation/ctc_validation_v2.json` (20 synthetic CTC-style cases: 6 easy, 6 medium, 6 hard, 2 critical across construction, QS, architecture, document analysis, Excel, writing, reasoning, general) was written and labelled with a documented rubric before any calibration run, and never used for tuning.
2. **Feature design on the 50 canonical cases.** The failure analysis in section 2 drove the component definitions. This is acknowledged as using the 50 cases as design material.
3. **Thresholds only are fitted.** The three thresholds are found by exhaustive search over midpoints between sorted scores, maximising accuracy + 0.5·macro-F1 (the F1 term prevents collapsing onto the majority class). Weights are not fitted.
4. **Cross-validation of the threshold fit:** leave-one-out 58.0%; 5-fold stratified ×10 repeats mean 56.4% (range 54–60%). The fitted thresholds are stable across folds (easy 10.5–10.7, medium 15.2–15.6, hard 18.4–22.0).
5. **Single held-out evaluation** with the frozen thresholds: 60% exact, 95% within one class, macro-F1 0.58. Every held-out error is an over-prediction by one class except one (VAL-REA-01, medium → critical). Over-prediction routes to a stronger model than necessary, which is the safer failure direction.

## 5. Results

### 50 canonical cases (V2 thresholds)

| Class | Precision | Recall | F1 | Support |
|---|---:|---:|---:|---:|
| Easy | 0.89 | 0.73 | 0.80 | 11 |
| Medium | 0.71 | 0.63 | 0.67 | 19 |
| Hard | 0.50 | 0.58 | 0.54 | 12 |
| Critical | 0.50 | 0.62 | 0.56 | 8 |

Confusion matrix (rows expected, columns predicted):

| | Easy | Medium | Hard | Critical |
|---|---:|---:|---:|---:|
| Easy | 8 | 3 | 0 | 0 |
| Medium | 1 | 12 | 4 | 2 |
| Hard | 0 | 2 | 7 | 3 |
| Critical | 0 | 0 | 3 | 5 |

V1 for comparison: Easy recall 82%, Medium 37%, Hard 33%, Critical 75%; macro-F1 0.52; 10 two-class errors.

### Held-out CTC set (20 cases, evaluated once)

| Class | Precision | Recall | F1 | Support |
|---|---:|---:|---:|---:|
| Easy | 1.00 | 1.00 | 1.00 | 6 |
| Medium | 1.00 | 0.33 | 0.50 | 6 |
| Hard | 0.40 | 0.33 | 0.36 | 6 |
| Critical | 0.29 | 1.00 | 0.44 | 2 |

| | Easy | Medium | Hard | Critical |
|---|---:|---:|---:|---:|
| Easy | 6 | 0 | 0 | 0 |
| Medium | 0 | 2 | 3 | 1 |
| Hard | 0 | 0 | 2 | 4 |
| Critical | 0 | 0 | 0 | 2 |

Router V1 on the same held-out set: 40% exact, 70% within one class, 6 two-class errors.

### Category classifier

Unchanged. 98% on the 50 cases (GEN-05 → complex_reasoning, as before). On the held-out set the classifier reaches only 75% (five misses: two short QS/construction arithmetic prompts fall to `general`, a design rationale is read as professional writing, a client response about a delay notice is read as construction, a crew-scheduling puzzle is read as construction). This is a V1 classifier limitation exposed by new prompts, not a V2 regression; it is left for a dedicated follow-up because the routing outcome is the same model in all five cases.

## 6. Dynamic Model Score

V1 formula evaluated on the 50-case simulation:

```
k = ComplexityScore/100
Wq = 0.35 + 0.15k   Wr = 0.20   Ws = 0.15 + 0.10k   Wc = 0.20 − 0.15k   Wl = 0.10 − 0.10k
```

Behaviour: correct in every text category. GPT-5.6 Luna has the highest or tied quality, the lowest cost and the lowest latency in eight of nine scored categories, so it wins with margins of 0.6–1.3 points; GPT-5.6 Sol wins complex reasoning on quality (Luna fails the 8.0 gate there with 7.67). The one misbehaviour is in the vision pool: Qwen Balanced (12.9 s average) beat Gemini (4.9 s) with equal quality because Wc (0.18 at k≈0.15) applied to a cost-efficiency gap of 3.1 outweighed Wl (0.09) applied to a latency-efficiency gap of 4.7. The underlying cost difference is USD 0.0012 per request.

V2 change (policy `router_policy_v2.json`, V1 policy untouched): latency parity with cost at low complexity.

```
Wq = 0.35 + 0.15k   Wr = 0.20   Ws = 0.15 + 0.10k   Wc = 0.15 − 0.10k   Wl = 0.15 − 0.15k
Σ = 1 for all k; all weights ≥ 0; Wl reaches 0 at k = 1 (quality dominates critical work).
```

Rationale: measured per-request cost is below one cent for every non-Opus model while latency spans 1.7–22.7 s; for an interactive assistant a sub-cent saving cannot justify a multi-second wait. Effect on the simulation: no change in any text category; in vision, Gemini replaces Qwen Balanced under the declared pool.

Cost and latency normalisation is unchanged: raw averages are log10-transformed, winsorised at the 10th/90th percentiles of the candidate set, and mapped lower-is-better to 0–10. Quality gate 8.0, evidence hierarchy and minimum sample sizes are unchanged; sample size and confidence stay in every candidate record.

## 7. Eligibility rules evaluated

**Evidence-based vision eligibility (enabled in V2).** The evidence artifact declares only Gemini and Qwen Balanced as vision-capable (a conservative offline fallback), but the benchmark runner attached the real images to every model and GPT-5.6 Luna passed all deterministic checks on all five vision cases (7/7 checks on VIS-04). V2 treats a model as vision-eligible when it is declared vision-capable **or** the benchmark holds at least three quality-scored, fully successful vision observations for it (`vision_eligibility: declared_or_evidenced`, `minimum_vision_evidence: 3`). The source is reported per candidate (`eligibility_source: declared|evidenced`). Result: Luna wins vision with quality 10, 1.7 s and the lowest cost, margin 1.19–1.24.

**Pareto dominance tiering (implemented, disabled).** Demoting candidates that are no better on any of the five metrics never changed a primary selection and, because strict dominance is weak, it promoted Qwen Balanced into the fallback slot in cells where its quality edges Luna by 0.4 while its latency efficiency is 0.24. Kept as a configurable rule (`pareto_dominance_enabled`) with its evaluation recorded in the policy file.

**Artifact specialist.** Unchanged: disabled, experimental, configurable.

## 8. Qwen Balanced analysis and recommendation

Per category (benchmark evidence, `qwen_balanced_pareto_by_category.csv`):

| Category | Qwen quality | Qwen latency | Fastest | Pareto-dominated by |
|---|---:|---:|---|---|
| architecture_design | 7.5 | 15.7 s | Luna 2.3 s | Luna |
| coding_automation | 8.0 | 14.0 s | Sol 1.9 s | Luna |
| complex_reasoning | 8.0 | 11.4 s | Luna 2.2 s | none (Luna fails gate; Sol wins on quality 9.33) |
| construction | 10.0 | 6.0 s | Luna 1.8 s | Luna |
| document_analysis | 9.6 | 22.7 s | Luna 2.3 s | Luna, Sol, Sonnet |
| estimating_qs | 8.0 | 11.2 s | Luna 1.7 s | Luna |
| excel_data | 10.0 | 5.8 s | Luna 2.1 s | Luna |
| general | 8.83 | 7.2 s | Luna 1.9 s | Luna |
| vision | 10.0 | 12.9 s | Luna 1.7 s | Luna (evidenced) |

Every V1 selection of Qwen Balanced (five vision cases) is explained by the declared two-model pool plus the cost-heavy low-complexity weights; the per-case Q/R/S/C/L, weights, runner-up and margins are in `qwen_balanced_analysis_v2.csv`. Under V2 Qwen Balanced is never primary; it remains the fallback in 11 of 50 cases (complex reasoning behind Sol, Excel behind Luna) where it is the second-best eligible model by score.

**Recommendation: KEEP in the default pool without a hard-coded restriction.** The evidence removes it from primary selection naturally; it remains a legitimate fallback (quality 8.0–10.0, reliability 10). No category or difficulty shows a measurable quality advantage that would justify its latency.

## 9. Routing simulation (50 cases, no provider calls)

| Variant | Luna | Sol | Qwen Balanced | Gemini | Fallbacks |
|---|---:|---:|---:|---:|---|
| V1 | 39 | 6 | 5 | 0 | Sol 28, Qwen Balanced 12, Qwen Strong 5, Gemini 5 |
| V2 (shipped) | 44 | 6 | 0 | 0 | Sol 34, Qwen Balanced 11, Qwen Strong 5 |

V2 by difficulty: easy Luna 8 / Sol 1; medium Luna 16 / Sol 1; hard Luna 14; critical Luna 6 / Sol 4. By category: Sol takes all six complex-reasoning cases; Luna everything else. Evidence basis: category 45, difficulty 5 (professional writing has no quality-scored category rows). Mean margin over the runner-up 1.10 (minimum 0.60).

The concentration on Luna is not pathological: it is the measured consequence of Luna having top-tier quality at the lowest cost and latency in the benchmark. Difficulty does not select the model on its own; Sol wins critical cases only where its category quality is higher. The only surprising V1 decisions were the five vision selections, and they are the ones V2 changes.

## 10. Inspection, logging, attribution

`POST /v1/routing/preview` (authenticated, never calls a model) now returns `router_version`, `policy_version`, `score_margin`, the V2 component values and matched signals, per-candidate `score_breakdown` (weight × metric), `eligibility_source`, `dominated_by`, and the existing rejection reasons (`quality_gate:<q><<gate>`, `missing_benchmark_evidence`). Decision logs gain the same three top-level fields. Prompts and file contents are still never logged. Response attribution is unchanged: the annotated model is the model that actually answered, including after fallback (verified by test).

## 11. Tests

`ai-router/tests/test_intelligent_routing_v2.py` (33 test functions, 39 collected with parametrisation) covers component bounds, determinism, thresholds, token/image isolation, consequence and chain-depth behaviour, category preservation (≥ 96%), dynamic weight sums and latency parity, quality gate, evidence hierarchy, normalisation bounds, dominance helper and tiering, Qwen never-primary in text categories, evidenced vision pool under V2 versus declared pool under V1, image-generation isolation, next-best fallback and margin, actual-model attribution after fallback, decision-log content, and the preview endpoint (fields, 401 without key, no secret in output).

## 12. Activation and rollback

Enable V2 (image already contains both policies):

```text
INTELLIGENT_ROUTING_ENABLED=true
INTELLIGENT_ROUTING_VERSION=v2
```

then `docker compose up -d ai-router` (recreate only the router). Roll back by setting `INTELLIGENT_ROUTING_VERSION=v1` (or removing the key) and recreating `ai-router` again. No rebuild, no LiteLLM, Open WebUI, image or provider-key change is involved. `INTELLIGENT_ROUTING_ENABLED=false` still restores the legacy keyword router.

## 13. Reproduction

```powershell
py -3.12 benchmarks/analysis/intelligent_router_v2_validation.py
py -3.12 -m pytest -q          # run inside ai-router/
```

Outputs under `benchmarks/analysis/outputs/`: `complexity_validation_v2.csv`, `complexity_validation_v2_holdout.csv`, `routing_simulation_v2.csv`, `qwen_balanced_analysis_v2.csv`, `qwen_balanced_pareto_by_category.csv`, `intelligent_router_v2_validation_summary.json`, `intelligent_router_v2_validation_report.md`.

## 14. Limitations

- Exact four-class accuracy remains 56–64%. The benchmark labels are partly a within-category ladder; a single category-agnostic scale cannot fully reproduce them from prompt text alone, and several residual errors are label judgement calls between adjacent classes (XLS-03, ARC-03, GEN-05, REA-03).
- The 50 cases served both as design material for the features and as the threshold-calibration set; only the thresholds were fitted, and the held-out set is the honest generalisation estimate.
- Held-out errors are systematically one class high, suggesting the thresholds calibrated on the concise benchmark prompts are slightly low for longer, realistic CTC prompts. They were deliberately not re-tuned on the held-out set.
- The category classifier generalises worse than its 98% suggests (75% on held-out); routing impact is nil today because Luna wins most categories, but it should be revisited when the model pool diversifies.
- Evidence cells are sparse (n = 4–5 per category); confidence is reported, not hidden.
- Professional writing has no quality-scored evidence, so routing there rests on difficulty-level evidence.
