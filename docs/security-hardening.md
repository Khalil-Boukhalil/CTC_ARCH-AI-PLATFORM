# CTC ARCH Security Hardening (pre-pilot)

Branch `experiment/artifact-generation-v1`. Not merged to `main`.

## Findings and fixes

| # | Finding | Severity | Fix |
|---|---|---|---|
| 1 | AI Router `/v1/chat/completions` and `/v1/models` accepted unauthenticated calls. Any container on the Docker network could make paid calls and set `X-OpenWebUI-User-Id` to any employee (forged attribution, budget bypass on someone else's budget). | High | Every router endpoint except `/health` requires `Authorization: Bearer <CTC_INTERNAL_API_KEY>` (constant-time compare; no key configured = everything refused). |
| 2 | One secret (`LITELLM_MASTER_KEY`) served both as router key and LiteLLM master key and was held by Open WebUI, artifact-service, admin-api and the collaboration worker. Any of them could call LiteLLM directly, bypassing Router V2 and budgets. The router forwarded the caller's `Authorization` header to LiteLLM. | High | New `CTC_INTERNAL_API_KEY` for service-to-service calls. The router authenticates to LiteLLM with its own `LITELLM_API_KEY`; the caller's header is never forwarded. The master key is now held only by `litellm` and `ai-router` (verified in the running containers). |
| 3 | Chat/image/artifact request bodies were passed to LiteLLM unchanged, so LiteLLM proxy controls in the body (`user`, `metadata`, `litellm_metadata`, `fallbacks`, `api_base`, `api_key`, `mock_response`, `tags`, …) could reach LiteLLM from any caller able to shape the payload. | Medium | The router strips a denylist of LiteLLM control fields before every upstream call (`router/executor.py: LITELLM_CONTROL_FIELDS`). |
| 4 | Admin API published `/docs`, `/redoc` and `/openapi.json` through Caddy (unauthenticated description of the admin surface). | Low | Disabled unless `ADMIN_API_DOCS_ENABLED=true`. Verified 404 through Caddy. |
| 5 | The LAN entry point `http://<host-ip>/` serves Open WebUI over plain HTTP (session tokens in cleartext on the LAN). | Medium | Not changed in Phase 1 (existing temporary LAN validation path). Replaced by trusted HTTPS in Phase 4; must be closed before the employee pilot. |

## Verified without change (evidence: security acceptance suite, 117 checks)

`scripts/security/e2e/Run-SecurityE2E.ps1` starts a disposable stack from the real
images (Open WebUI, AI Router, artifact-service, Admin API, PostgreSQL, Redis) with
a recording fake LiteLLM (no provider key exists in that stack), all data in tmpfs,
ports on 127.0.0.1. It creates an admin and two employees and attacks the APIs directly:

- **Anonymous:** chats, files, users, models, auth and every admin-api route → 401.
- **Employee → admin functions:** Open WebUI user list/create/update/delete, connection
  config (read and update), auth config, config export, image config → 401/403; role not
  escalated. Admin API: usage, model usage, costs overview/users/audit/blocked,
  collaboration analytics, budget/settings changes → 403 (also with a forged
  `X-OpenWebUI-User-Role: admin` header).
- **User isolation (Bob vs Alice):** chats unreadable and not listed; generated DOCX,
  XLSX, PPTX, image, uploaded text and uploaded photo: metadata, download and listing all
  denied to Bob and to anonymous; Bob cannot delete/overwrite Alice's file; Bob posting
  into Alice's chat id does not add messages.
- **Ownership bypass via file ids:** Bob referencing Alice's file ids/URLs for Office
  edit, image edit, document retrieval and vision → no file produced, no edit planning or
  image edit call made for Bob, and neither Alice's document text nor her private image
  bytes reached the model in Bob's calls. Artifact Continuity resolves only
  `Files.get_file_by_id_and_user_id(id, user.id)`.
- **Owner path still works:** Alice generates DOCX/XLSX/PPTX/image and edits her own
  Word, Excel, PowerPoint and generated image in the same chats (continuity), and edits an
  uploaded HEIC phone photo (the provider receives a normalized PNG/JPEG). This check
  found a real defect: every PowerPoint edit failed (fixed, see commit `240511e`).
- **Identity forging:** Alice sends `X-OpenWebUI-User-Id/Email` of Bob, a forged
  `x-litellm-call-id`, and body `user`/`metadata`/`litellm_metadata`/`api_base`/`fallbacks`
  → LiteLLM receives Alice's identity (set by Open WebUI from the session), no control
  fields, no forged call id, and the router's credential.
- **Service auth:** router chat/models/images/artifacts/modality without key, with a
  wrong key, or with the LiteLLM key → 401; artifact service without key → 401; LiteLLM
  rejects the internal key; rejected calls never reach LiteLLM; `/health` public.
- **Budget + attribution through the full stack:** admin sets Bob to $0 → Bob's chat,
  Word request and image request show the budget message, produce no file and cause zero
  LiteLLM calls; blocks recorded with reason; Alice's spend attributed to Alice, no
  unattributed spend, work types artifact/image/chat recorded.

Also covered by unit tests: `ai-router/tests/test_service_auth.py` (every endpoint ×
missing/empty/wrong/Basic/unprefixed key; empty configured key; credential and body
sanitization) and `admin-api/tests/test_admin_authorization.py` (every `/admin*` route
discovered from the app × employee/pending/anonymous/forged token; role headers/cookies
ignored; docs disabled).

## Trusted identity path

```
Browser (session JWT/cookie)
 → Open WebUI: authenticates the session; builds X-OpenWebUI-User-* from the user record
   (client-sent X-OpenWebUI-* headers are not forwarded)
 → [artifact-service: requires CTC_INTERNAL_API_KEY; forwards only X-OpenWebUI-* it received]
 → AI Router: requires CTC_INTERNAL_API_KEY; only then trusts X-OpenWebUI-User-*;
   budget admission; strips LiteLLM control fields; adds x-litellm-call-id
 → LiteLLM (router credential): user_header_mappings → user_api_key_user_id
 → "LiteLLM_SpendLogs"
```

Live confirmation on 2026-09-17: real employee traffic at 13:08–13:09 UTC (an Office
file and chat) was recorded with the employee's Open WebUI id and linked to its budget
holds (`artifact`, `chat`).

## Host exposure (development host)

| Port | Bound | Service | Why |
|---|---|---|---|
| 443/tcp | 0.0.0.0, :: | Caddy | HTTPS entry (`ai.ctc-arch.lan/.local`): Open WebUI, `/admin/`, `/admin-api/` |
| 80/tcp | 0.0.0.0, :: | Caddy | HTTP→HTTPS redirect for the hostnames, and (temporarily) plain-HTTP Open WebUI by IP — finding 5 |

Not published on the host: PostgreSQL 5432, Redis 6379, LiteLLM 4000, AI Router 8000,
Admin API 5000, artifact-service 8100, Open WebUI 8080, admin dashboard 80,
collaboration worker. They are reachable only on the `ctc_arch_default` Docker network,
whose members are exclusively CTC ARCH containers. Redis has no password and relies on
this isolation; PostgreSQL requires its password.

## Secrets review

- No provider key, master key, database password or internal key in tracked files,
  git history, the built admin dashboard or the Open WebUI index/config/model responses.
- No secret value and no `Authorization: Bearer` line in any container log.
- `.env`, `.openwebui_secret_key`, `*.key`, `*.pem`, `backups/` are git-ignored.
- Routine backups (format 4) exclude `.env`/signing key and blank credentials stored in
  Open WebUI settings; they still contain the Caddy CA key. Two backups taken on
  2026-09-17 before that change contain secrets: `2026-09-17_163345` (`config/.env`,
  signing key) and `2026-09-17_163950` (internal key in `webui.db`); older backups
  contain `.env` too. Treat them as secret material.
- Administrators can see the router connection key in Open WebUI's admin connection
  settings; it is the internal key, which cannot call LiteLLM.

## Operations

- Create or rotate the internal key: `scripts/security/Set-CTCArchInternalServiceKey.ps1 [-Rotate]`
  (updates `.env`, Open WebUI's persisted `openai.api_keys` and
  `image_generation.openai.api_key`, records fingerprints of the previous values, and
  recreates ai-router, artifact-service, admin-api, collaboration-worker, open-webui).
- `docker compose` refuses to start without `CTC_INTERNAL_API_KEY`.
- Rotating the LiteLLM master key (`scripts/rotate-development-credentials.ps1`) now
  recreates only litellm, ai-router, admin-api and the collaboration worker.
- Benchmark tooling (`benchmarks/runner`) still talks to LiteLLM directly with the master
  key: operator-only, not reachable by employees, bypasses budgets by design.
- Rollback images: `ctc-arch/*:rollback-pre-security`.
