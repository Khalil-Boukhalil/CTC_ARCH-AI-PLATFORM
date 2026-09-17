# CTC ARCH AI Costs, Budgets & Limits V1

## Status

Implemented on branch `experiment/artifact-generation-v1`. Not merged to `main`.
Automated tests use mocked providers and a disposable PostgreSQL only; no paid provider
call was made while building or testing.

## What existed before

- LiteLLM records every provider call in `"LiteLLM_SpendLogs"`, with the actual cost
  (`spend`), tokens, model alias (`model_group`), provider (`custom_llm_provider`),
  call type and timestamps (UTC).
- Admin API `/admin/usage` and `/admin/model-usage` reported **lifetime** totals per
  employee/model/provider. There were no time periods, no budgets and no enforcement;
  the dashboard said so explicitly.
- Admin authorization: Open WebUI role `admin`, checked server-side in `auth.py`.

**Regression found and fixed:** the `user_header_mappings` block (and the
`store_prompts_in_spend_logs: false` / `turn_off_message_logging: true` privacy
settings) was dropped from `litellm/config.yaml` in the 2026-09-16 checkpoint commit.
Since 2026-09-16 12:36 UTC every spend row was attributed to `default_user_id`. The block
is restored. Rows written in that window cannot be re-attributed; they count toward the
company budget only and appear as *unattributed* in the console.

## Architecture

```
Employee → Open WebUI (authenticated; forwards X-OpenWebUI-User-Id/Email)
   ├─ chat / background tasks ─────────────┐
   ├─ image generation / image edit ───────┤
   └─ artifact-service (DOCX/XLSX/PPTX) ───┤
                                           ▼
                      AI Router ── Router V2 decision (unchanged)
                           │
                           ├─ budget admission (PostgreSQL, advisory lock)
                           │     blocked → HTTP 402 employee-safe message, no provider call
                           ▼
                        LiteLLM ── provider      (x-litellm-call-id = hold id)
                           │
                           └─ "LiteLLM_SpendLogs" (actual cost, user, model, provider)

Admin console → Admin API /admin/costs/* (admin role) → ctc_budget.* + spend logs
```

The AI Router is the only component that calls LiteLLM for employees, so it is the single
enforcement point. LiteLLM and the router have no host ports; only internal services hold
the master key.

## Source of truth for cost

LiteLLM's `"LiteLLM_SpendLogs"` rows with `status = 'success'`: the actual cost LiteLLM
computed for each provider call. Nothing is estimated from message length. Failed attempts
cost nothing and are excluded. Local/free models record `spend = 0`, so they never consume
budget; aliases listed in `BUDGET_FREE_MODEL_ALIASES` also skip the budget check.

## Schema (admin-api migration `0004_cost_budgets`, additive)

Schema `ctc_budget`:

| Object | Purpose |
|---|---|
| `settings` (single row) | warning threshold % (default 80), default employee monthly budget (NULL = none), period time zone (default `UTC`) |
| `limits (scope_type, scope_key)` | `global/*` and `user/<open-webui-id>`: monthly limit (NULL = none, 0 = block) and `paid_access_enabled`. Provider/model limits can be added later by widening the `scope_type` check |
| `reservations` | in-flight holds taken before a paid call |
| `blocked_requests` | every refused request: user, reason, work type, model, period, used and limit at the time |
| `audit_log` | admin id + email, action, target, previous value, new value, timestamp |
| `period_bounds(at, tz)` | calendar month bounds in the configured time zone |
| `period_usage(user, start, end, now, grace)` | **the** definition of budget usage, shared by enforcement and reporting |

No existing table is modified. The downgrade deliberately refuses to drop audit history.

## Budget hierarchy

1. Company paused (`global` `paid_access_enabled = false`) → block everyone.
2. Employee paid access disabled → block that employee.
3. Company monthly limit: used (all spend, including system/unattributed) ≥ limit → block.
4. Employee monthly limit (individual override, else company default): used ≥ limit → block.

Both the company and the employee limit must allow a request. Admins are subject to the
same limits. Requests without a user identity (internal system traffic) are checked
against the company budget only.

Status shown in the console (text, colour is only reinforcement): **Normal** (below the
warning threshold), **Warning** (≥ threshold), **Blocked** (≥ 100%), **No limit**,
**Paid AI off**.

## Enforcement flow

`ai-router/router/budget.py`, called from `router/main.py` in all four paid endpoints:
`/v1/chat/completions` (normal chat, Open WebUI background tasks, artifact narration,
collaboration AI), `/v1/images/generations`, `/v1/images/edits`,
`/v1/artifacts/completions` (DOCX/XLSX/PPTX generation and editing plans).

1. Router V2 computes its decision exactly as before (no model call is involved).
2. Admission transaction: `pg_advisory_xact_lock` → read settings/limits → `period_usage`
   for company and employee → block (record in `blocked_requests`) or insert a hold.
3. Blocked: HTTP 402 `{"error": {"type": "ctc_budget_exceeded", "code": <reason>, "message": ...}}`.
   Messages contain no amounts, provider or database details:
   - employee: *Your monthly AI budget has been reached. Contact an administrator if additional usage is required.*
   - company: *The company's monthly AI budget has been reached. Paid AI requests are temporarily unavailable.*
4. Allowed: the executor sends `x-litellm-call-id: <hold id>` (chat attempts append `.1`, `.2`
   for the Router V2 fallback) so LiteLLM's spend row links back to the hold. Callers cannot
   set this header; it is not in the forwarded header list.
5. Completion: the hold becomes `completed` (with the `x-litellm-response-cost` actual cost
   when LiteLLM returns it) or `released` on failure.

The artifact service passes a budget 402 through unchanged instead of converting it to a
generic 502, and never retries it in its repair loop. In chat the employee then sees the
budget message from the following narration call.

If the budget database is unreachable the router **fails closed** (HTTP 503,
"AI requests are temporarily unavailable") unless `BUDGET_FAIL_OPEN=true`.
`BUDGET_ENFORCEMENT_ENABLED=false` disables enforcement entirely (emergency only).

## Concurrency and overshoot

- All admissions are serialized by one transaction-scoped advisory lock (a few
  milliseconds per paid request at pilot scale), so no two requests read the same balance.
- Used = committed LiteLLM spend + holds not yet recorded by LiteLLM. A hold stops counting
  as soon as a successful spend row carries its call id (never double counted), when the
  call failed, when a completed hold is not matched within 180 s (LiteLLM writes spend rows
  in ~10 s batches), or when an active hold is older than 15 min.
- Hold sizes (`BUDGET_HOLD_CHAT_USD` 0.02, `BUDGET_HOLD_ARTIFACT_USD` 0.10,
  `BUDGET_HOLD_IMAGE_USD` 0.10) are admission reservations, not cost estimates.
- A request is admitted while used < limit. The exact provider cost is only known after
  execution, so **the last request admitted can overshoot a limit by up to its own cost**
  (for example one Opus planning call). Holds stop simultaneous requests multiplying that
  overshoot: the concurrency test admits exactly 3 of 20 simultaneous requests for a
  balance of three holds.
- For streaming chat the cost comes only from LiteLLM's spend row, so the hold covers the
  request until that row exists; a hold can make an employee's budget look briefly fuller
  than its final spend (conservative direction).

## Monthly reset

Calendar month in `ctc_budget.settings.period_timezone` (default `UTC`, the time base of
every existing platform log). A new month is simply a new period: nothing is deleted and
all previous months stay available in the console period selector and history.
To use local time instead: `UPDATE ctc_budget.settings SET period_timezone = 'Asia/Beirut';`
(affects enforcement and reporting together).

## How each work type is accounted

| Work type | Enforcement | Cost record | Work type attribution |
|---|---|---|---|
| Normal chat (incl. Router V2 fallback) | one admission per logical request before the first attempt; fallback runs under the same hold | one LiteLLM row per actual attempt (failures cost 0) | hold `request_kind = chat` |
| Open WebUI background tasks, narration | same as chat | own rows | chat |
| Image generation | admission before the provider call | `aimage_generation` row | `image_generation` |
| Image editing (incl. HEIC/mobile normalization upstream) | admission before the provider call | `aimage_edit` row | `image_edit` |
| DOCX/XLSX/PPTX generation and editing | admission for every planning call, including a repair attempt | chat row per planning call | `artifact` |

Retries/fallbacks: each real provider call has its own spend row, so accounting equals what
the provider billed; failed attempts are excluded; one hold per logical request prevents
double holds. Artifact narration is a separate real call with its own hold and row; neither
overwrites the other.

## Admin API (all require the Open WebUI admin role, enforced server-side)

| Method | Path | Purpose |
|---|---|---|
| GET | `/admin-api/admin/costs/overview?month=YYYY-MM` | period, company budget, totals, daily trend, spend by model/provider/work type, employee budgets, 12-month history |
| GET | `/admin-api/admin/costs/users/{id}?month=` | one employee's model/provider/work-type breakdown, daily spend, recent blocks |
| GET | `/admin-api/admin/costs/blocked?limit=` | refused requests with reasons |
| GET | `/admin-api/admin/costs/audit?limit=` | budget audit log |
| PUT | `/admin-api/admin/costs/settings` | `warning_threshold_percent`, `default_user_monthly_limit_usd` |
| PUT | `/admin-api/admin/costs/global` | `monthly_limit_usd`, `paid_access_enabled` |
| PUT | `/admin-api/admin/costs/users/{id}` | `monthly_limit_usd`, `paid_access_enabled` (employee must exist) |
| DELETE | `/admin-api/admin/costs/users/{id}` | remove the employee override (audited) |

Unknown fields are rejected; limits must be 0–1,000,000 USD.

Audit actions: `user_budget_set|changed|removed|reset`, `user_paid_access_enabled|disabled`,
`global_budget_set|changed|removed`, `global_paid_access_enabled|disabled`,
`warning_threshold_changed`, `default_user_budget_set|changed|removed`. The audit row is
written in the same transaction as the change. No keys or secrets are recorded.

## Admin console

New section **AI Costs & Limits** (`admin-dashboard/src/components/CostsSection.jsx`):
period selector, spend/budget/remaining/used tiles, company budget panel (limit, warning
threshold, default employee budget, pause/resume), daily spend chart, spend by model,
provider and work type, employee budget table (budget and its source, spend, remaining,
usage %, status, Manage → set budget, enable/disable paid AI, reset, usage breakdown),
blocked requests and audit log. Editing is offered for the current month only.

## Tests

```
docker run -d --rm --name ctc-budget-test-pg -e POSTGRES_PASSWORD=budgettest -e POSTGRES_USER=budgettest \
  -e POSTGRES_DB=budgettest -p 127.0.0.1:55432:5432 postgres
$env:BUDGET_TEST_DATABASE_URL = "postgresql://budgettest:budgettest@127.0.0.1:55432/budgettest"
cd ai-router; py -3.12 -m pytest -q                      # budget + Router V2 regression
cd admin-api; py -3.12 -m pytest -q tests/test_costs.py tests/test_model_usage.py tests/test_collaboration_validation.py
cd artifact-service; .venv\Scripts\python -m pytest -q
py -3.12 -m pytest -q openwebui-custom/tests
cd admin-dashboard; npm test
docker stop ctc-budget-test-pg
```

The PostgreSQL tests drop and recreate their schema and refuse to run against a database
that contains LiteLLM's real tables. Without `BUDGET_TEST_DATABASE_URL` they are skipped.

## Rollback

Images tagged `rollback-pre-budgets` before deployment. Rolling back the router to the
previous image removes enforcement; the `ctc_budget` schema can stay (unused). The LiteLLM
header mapping should be kept regardless: it only restores attribution.
