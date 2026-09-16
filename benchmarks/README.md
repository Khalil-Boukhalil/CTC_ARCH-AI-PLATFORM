# CTC ARCH Model Benchmark v1

## Purpose and safety boundary

This is an experimental, reproducible evaluation layer for models already exposed by LiteLLM. It does **not** call the employee-facing CTC AI Router, change routing rules, or feed scores into production. Every completion request goes directly to LiteLLM and explicitly names the alias under test.

Version 1 uses only synthetic data. It does not make legal, regulatory, engineering-certification, or safety-compliance determinations. Do not run the full benchmark until its cases, rubrics, pricing metadata, and budget have been reviewed.

## Architecture

`benchmark.json` is the fixed, versioned source of cases, capability fallbacks, reproducibility settings, model-parameter compatibility rules, normalization anchors, and placeholder score weights. `inputs/` contains synthetic document, CSV, and image fixtures. `runner/` discovers aliases from `../litellm/config.yaml`, filters unsupported modalities, calls LiteLLM, and appends one JSONL record after every combination. `scoring/` keeps deterministic, human, and future LLM-judge scores distinct. `results/` is local output and is ignored except for its placeholder.

LiteLLM has no host port in this repository. By default, the runner uses `docker exec` to execute an authenticated HTTP request inside the existing `litellm` container. The master key is read from the container environment and never crosses the process command line or enters a result. If the runner itself is inside the Compose network, set `BENCHMARK_LITELLM_BASE_URL=http://litellm:4000/v1` and provide `LITELLM_MASTER_KEY` through the existing environment mechanism, or pass `--base-url`.

## Dataset

There are 50 fixed cases, five in each category:

1. General employee tasks (`GEN`)
2. Professional writing (`WRI`)
3. Construction (`CON`)
4. Quantity Surveying / Estimation (`QS`)
5. Architecture & Design (`ARC`)
6. Document analysis (`DOC`)
7. Excel / Data (`XLS`)
8. Vision / image understanding (`VIS`)
9. Complex reasoning (`REA`)
10. Coding / Automation (`COD`)

Aliases are not hardcoded as the execution list. The runner parses the repository's current `litellm/config.yaml`, then optionally confirms those aliases with authenticated `GET /v1/models`. The `model_capabilities` section is a conservative offline fallback. When live LiteLLM metadata supplies `supports_vision`, it is authoritative. An ineligible pair is recorded as `SKIPPED_UNSUPPORTED`, never as a model failure. Image generation is deliberately outside v1.

## Measurements and evaluation

Each JSONL record preserves benchmark ID/category/difficulty, alias, safe provider/model identifier, UTC start time, latency, tokens, reported cost when available, HTTP status, error, retry count, request settings, raw response, evaluation, and benchmark version. The adjacent CSV is a compact summary. Results are flushed and `fsync`ed after every combination.

### Reproducible model-parameter compatibility

The benchmark requests the same `temperature: 0` setting wherever the model supports it. Compatibility exceptions are explicit and version-controlled in `model_parameter_compatibility`; they are not inferred silently during a paid run. `ctc-openai` and `ctc-openai-sol` omit `temperature` because their configured `openai/gpt-5.6-luna` and `openai/gpt-5.6-sol` provider models accept only the provider default. `ctc-claude-sonnet` also omits it because OpenRouter's live catalog does not list `temperature` for `anthropic/claude-sonnet-5`. Models without a compatibility exception continue to receive `temperature: 0`.

Every result records three separate views: `requested_settings` (the common benchmark intent), `settings` (the parameters actually transmitted), and `parameter_adjustments` (omissions and their reasons). This preserves comparability while making unavoidable model-specific differences auditable. If an alias is remapped to a different provider model, review this compatibility map and increment the benchmark version when the effective methodology changes.

Deterministic checks cover exact numeric results, structured fields, expected facts, and Python syntax/AST requirements. Functional coding cases run in a short-lived, pinned-image Docker sandbox with no network, a read-only filesystem, dropped Linux capabilities, restricted memory/CPU/processes, no mounted host files, and no inherited secrets. Use `--skip-code-tests` to disable execution; those cases then require manual review. Writing and design tasks use transparent human rubrics. `human_score` and `llm_judge_score` have separate fields and are never substituted for deterministic truth. No LLM judge is enabled in v1.

The configurable framework uses normalized 0–10 inputs:

```text
Score(m,t) = w_q*Q + w_r*R + w_s*S - w_c*C_penalty - w_l*L_penalty
```

Raw cost and latency remain in results, so normalization anchors and weights can change without another paid run. The included default, general, and QS weights are placeholders—not scientifically validated parameters—and must be calibrated after human review. QS emphasizes reliability; general work gives cost and latency more influence.

## Offline Model Score analysis

After the comparable benchmark runs are complete, generate the experimental
routing analysis without making API requests:

```powershell
python -m benchmarks.analysis.model_score_analysis
```

The analysis reads the three declared full-run JSONL inputs and writes CSV and
Markdown artifacts under `benchmarks/analysis/outputs/`. Smoke runs are excluded
as duplicates. The original 50 `ctc-openai-sol` temperature failures are retained
in an exclusions ledger and superseded by the clean Sol rerun; they do not count
as model failures.

The analysis formula is:

```text
0.40*Quality + 0.20*Reliability + 0.20*Suitability
+ 0.10*CostEfficiency + 0.10*LatencyEfficiency
```

Every component is 0–10 with higher better. Cost and latency are normalized
relative to the candidate set after log transformation and 10th/90th percentile
winsorization. The production-selection quality gate is 8/10. Manual-rubric cases
remain unscored until an explicit human score exists, and sparse routing cells
use a documented category fallback rather than invented model-family suitability.
These outputs are advisory and do not alter the AI Router.

## Cost and failure controls

`--max-budget` is a hard scheduling gate based on the conservative maximum request cost (approximate input plus the case's maximum output tokens), reserving room for every permitted retry before scheduling. Actual reported cost replaces the successful-attempt estimate when available; retry estimates remain reserved. If pricing is unavailable, a run with a budget stops before scheduling that model request. Provider billing and image tokenization can still differ from metadata, so use a margin below the account's real credit ceiling.

Transient 408/409/429/5xx responses receive at most two retries by default. Authentication and request errors do not retry. `--resume` reads terminal `(test, model)` pairs and prior spend/reservations from JSONL, so it neither repeats paid requests nor resets the run's budget accounting. A non-resume run refuses to overwrite an existing result file; use a different `--output` for an independent run.

## Commands

Run commands from the repository root with Python 3.10 or later.

Validate, plan, and make no network calls:

```powershell
python benchmarks/runner/run_benchmark.py --dry-run
```

Validate, plan, and verify safe LiteLLM model discovery without a completion:

```powershell
python benchmarks/runner/run_benchmark.py --dry-run --check-connectivity
```

Run selected tests/models (paid):

```powershell
python benchmarks/runner/run_benchmark.py --models ctc-qwen-flash ctc-gemini --tests QS-01 QS-02 --max-budget 1 --output benchmarks/results/qs-smoke.jsonl
```

Run all eligible combinations only after explicit approval (paid):

```powershell
python benchmarks/runner/run_benchmark.py --max-budget 15
```

Resume the default run:

```powershell
python benchmarks/runner/run_benchmark.py --max-budget 15 --resume
```

Filter by category:

```powershell
python benchmarks/runner/run_benchmark.py --categories estimating_qs document_analysis --max-budget 3 --output benchmarks/results/qs-doc.jsonl
```

Run automated tests:

```powershell
python -m pytest benchmarks/tests -q
```

Results are written to `benchmarks/results/*.jsonl` and an adjacent `*.csv`. Raw results should be treated as internal operational data even though v1 prompts are synthetic.

## Future production use

After benchmark review, repeated runs, rubric calibration, and stakeholder approval, an offline analysis can aggregate suitable per-category evidence for router policy design. That later step must be a separately reviewed production change. This module neither updates router configuration nor serves a Model Score to production.
