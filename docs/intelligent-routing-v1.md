# CTC ARCH Intelligent Routing Engine V1

## Status

V1 is the default engine (`INTELLIGENT_ROUTING_VERSION=v1`). Router V2, an eight-component Complexity Engine with evidence-based vision eligibility and latency-parity dynamic weights, is available behind `INTELLIGENT_ROUTING_VERSION=v2`; see `docs/intelligent-routing-v2.md`. Nothing in this document changed for V2 and switching back to V1 is a restart of `ai-router` only.

Implemented behind a disabled-by-default feature flag. The offline benchmark replay does **not** yet justify employee production activation: calibrated difficulty accuracy is 52%, with 33.3% Hard recall. See `benchmarks/analysis/outputs/intelligent_router_validation_report.md`.

## Request flow

Chat requests use modality detection, benchmark-category classification, six-component complexity scoring, modality eligibility, hierarchical benchmark evidence, a configurable quality gate, dynamic model scoring, and next-best fallback selection. Image generation remains on the existing `/v1/images/generations` path and never enters text complexity scoring. Image analysis admits only models explicitly marked vision-capable in the evidence artifact.

When `INTELLIGENT_ROUTING_ENABLED=false`, the pre-existing keyword/tier router is used unchanged. The old path has not been deleted.

## Complexity model

Every component is bounded to 0–100:

```text
ComplexityScore =
    0.25*Reasoning
  + 0.15*Constraints
  + 0.10*Tokens
  + 0.15*Files
  + 0.15*Math
  + 0.20*TaskDepth
```

The original thresholds are retained in policy and validation output:

- Easy: 0–25
- Medium: >25–50
- Hard: >50–75
- Critical: >75–100

The active V1 calibration is:

- Easy: 0–23.5
- Medium: >23.5–29.5
- Hard: >29.5–35.5
- Critical: >35.5–100

The calibrated boundaries improved exact accuracy from 46% to 52% on the 50 cases. They remain engineering priors, not a scientifically settled model. The low numerical boundaries reflect the concise synthetic benchmark prompts and should be revisited with real, privacy-safe employee request metadata. Token/context size contributes only 10% and cannot independently make a request Critical.

## Dynamic model score

For `k = ComplexityScore / 100`:

```text
Wq = 0.35 + 0.15*k
Wr = 0.20
Ws = 0.15 + 0.10*k
Wc = 0.20 - 0.15*k
Wl = 0.10 - 0.10*k

DynamicModelScore = Wq*Q + Wr*R + Ws*S + Wc*C + Wl*L
```

Policy startup validation checks that weights never become negative and sum to 1 at the complexity endpoints; every request calculation repeats those checks.

## Evidence and quality gate

`ai-router/router/data/model_evidence_v1.json` is a versioned production artifact generated from the Model Score CSV outputs by `benchmarks/analysis/export_router_evidence.py`. Production does not read raw benchmark JSONL. The artifact records the benchmark version, source-manifest digest, formula, and robust efficiency normalization (log transform, 10th/90th percentile winsorization, lower-is-better mapped to 0–10).

Evidence selection is per model:

1. Category × difficulty when at least 3 scored observations exist.
2. Category when at least 3 exist.
3. Difficulty when at least 3 exist.
4. Overall when at least 1 exists.

The default quality gate is 8.0. Rejected candidates remain in routing metadata with `quality_gate:<observed><<gate>` or `missing_benchmark_evidence` as the reason.

## Specialist experiment

The artifact specialist is disabled by default. `ARTIFACT_SPECIALIST_EXPERIMENT_ENABLED=true` enables the policy-defined Opus score boost only for configured artifact categories and minimum complexity. Decisions are labeled `specialist_override=experimental`. Normal document and Excel analysis remain benchmark-driven.

## Inspection and logging

Authenticated `POST /v1/routing/preview` returns routing metadata without calling a provider. Send either `prompt` or OpenAI-style `messages`; optional `attachments` may include filename and size.

Decision logs contain request ID, modality, category/confidence, all complexity components, difficulty, candidate/rejection scores, selected/fallback/final model, evidence basis/sample/confidence, specialist label, fallback use, latency, token usage, and cost/provider metadata when LiteLLM supplies them. Prompts and file contents are not logged.

## Activation and rollback

Keep this in `.env` while validation is incomplete:

```text
INTELLIGENT_ROUTING_ENABLED=false
ARTIFACT_SPECIALIST_EXPERIMENT_ENABLED=false
```

After a future approval, set the first flag to `true` and recreate/restart only `ai-router`; no image, LiteLLM, Open WebUI, or provider-key change is required. Roll back by setting it to `false` and restarting the router container. A rebuild is not required.

## Reproducible validation

```powershell
python benchmarks/analysis/export_router_evidence.py
python benchmarks/analysis/intelligent_router_validation.py
python -m pytest -q ai-router
```

The validation script makes no provider calls and writes per-case complexity, routing simulation, confusion matrices, accuracy, and selection distributions under `benchmarks/analysis/outputs/`.
