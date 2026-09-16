# CTC-ARCH AI local platform

The complete local platform is exposed through Caddy on one hostname:

```text
Browser: http://ai.ctc-arch.local
                 |
               Caddy
        +--------+---------+
        |        |         |
        /      /admin/  /admin-api/
    Open WebUI  React     FastAPI
        |                    |
   CTC-ARCH Router           |
        |                    |
        +---- LiteLLM -------+---- PostgreSQL
                             +---- Collaboration V1
                                      |
                                    Redis
                 |
               Ollama
```

- `http://ai.ctc-arch.local/` - Open WebUI
- `http://ai.ctc-arch.local/admin/` - CTC-ARCH Admin Dashboard
- `http://ai.ctc-arch.local/admin-api/` - FastAPI Admin API

The exact `/admin` route still belongs to Open WebUI's built-in Admin Panel.
The trailing-slash `/admin/` route is the CTC-ARCH usage dashboard. LiteLLM,
PostgreSQL, and Redis have no host ports and remain on the private Compose network.

## One-time Windows setup

Open Notepad as Administrator, edit `C:\Windows\System32\drivers\etc\hosts`, and add:

```text
127.0.0.1 ai.ctc-arch.local
```

Prepare the ignored local configuration and persistent Open WebUI signing key:

```powershell
Copy-Item .env.example .env
# Edit .env and replace every placeholder.
.\scripts\init-openwebui-secret.ps1
```

For this existing installation, keep the current `.env` and
`.openwebui_secret_key`; replacing the signing key invalidates existing sessions.
Neither file is committed.

## Start

```powershell
cd C:\Users\Khalil\Desktop\CTC_ARCH
docker compose up -d --build
docker compose ps
```

The dashboard Docker image serves the reviewed `admin-dashboard/dist` production
bundle with Nginx. Run `npm test` and `npm run build` after dashboard source
changes, then include the updated bundle with the corresponding source change.
This keeps pilot deployment builds deterministic without downloading npm
packages inside Docker.

Do not use `docker compose down -v`: the named volumes contain Open WebUI and
PostgreSQL data.

The existing external volume named `open-webui` is mounted at
`/app/backend/data`. The existing Compose volume
`ctc_arch_litellm_postgres_data` remains attached to PostgreSQL.

## Authentication

The dashboard sends same-origin requests with the browser's Open WebUI HttpOnly
`token` cookie. FastAPI forwards the token server-to-server to Open WebUI's
`/api/v1/auths/` endpoint, then requires the returned live role to be `admin`.
The Open WebUI menu link is also inside its existing `role === 'admin'` block,
but FastAPI remains the final authority (401 for missing/invalid authentication,
403 for a verified non-admin).

No PostgreSQL password, LiteLLM master key, Open WebUI signing key, or admin
credential is included in the React bundle.

## Open WebUI customization

`openwebui-custom/patches/admin-dashboard-nav.patch` changes only
`src/lib/components/layout/Sidebar/UserMenu.svelte` at the pinned v0.11.0 source
revision. It adds an admin-only chart link that performs a full navigation to
`/admin/`. See `openwebui-custom/README.md` before upgrading Open WebUI.

## Collaboration V1–V3

Authenticated employees can open **Shared Projects** from the normal Open WebUI
sidebar. Shared projects use the same individual Open WebUI identities, but
their projects, memberships, chats, and ordered messages are stored in the
isolated PostgreSQL `ctc_collab` schema. Redis provides only transient presence
and WebSocket Pub/Sub; restarting Redis cannot remove conversation history.

Shared-chat AI responses follow the existing Router -> LiteLLM -> provider path
and carry the initiating employee's Open WebUI identity headers, so normal
routing and usage analytics remain in force. Standard Open WebUI chats are not
changed. See [docs/collaboration-v1.md](docs/collaboration-v1.md) for the data
model and original V1 behavior. See
[docs/collaboration-v2-v3.md](docs/collaboration-v2-v3.md) for reliable
reconnect/AI jobs, presence and typing, audit, notifications, mentions,
reactions, shared files, lifecycle controls, analytics, testing, and rollback.

## AI Router V1

The employee-facing model is `ctc-arch-auto`. The request path is:

```text
Open WebUI
     |
CTC-ARCH AI Router
     |
LiteLLM
     |
Ollama
  /       \
0.5B      1.5B
```

The router decides which configured model alias should handle the latest user
message. LiteLLM remains the provider gateway: it calls Ollama, maps forwarded
Open WebUI identity headers, and writes usage records to PostgreSQL. Keeping
these responsibilities separate means routing rules can change without
reimplementing provider integrations, authentication, or cost tracking.

### Current rules

- `general` and ordinary `writing` use `ctc-qwen-small`, mapped by LiteLLM to
  `qwen2.5:0.5b`.
- `document`, `coding`, `reasoning`, and `analysis` use `ctc-qwen-strong`,
  mapped to `qwen2.5:1.5b`.
- A general or writing prompt with at least 100 words uses the strong model.
- Detailed/comprehensive writing also uses the strong model.
- The rules use readable keyword patterns and prompt length only. No LLM or ML
  classifier is involved.

The model aliases, public model name, length threshold, LiteLLM URL, and category
assignments are environment-configurable. `CATEGORY_ROUTES_JSON` can map a
category to `small`, `strong`, or any future LiteLLM model alias. A future Claude,
GPT, or Gemini route therefore requires a LiteLLM model entry and a routing
configuration/rule; the router does not need provider-specific execution code.

### Fallback and logs

Each request has at most two attempts. If the selected model times out, is
unavailable, or produces a retryable LiteLLM error, the router tries the other
configured local model once. Authentication and schema errors are not retried.
For streaming requests, fallback is possible until upstream response headers
arrive; a stream that breaks after bytes have reached the employee cannot safely
be restarted.

The router writes JSON records to standard container logs. A final record has
the category, selected model, reason, fallback flag, final model, success, and
latency. Failed attempts are logged separately. Prompt bodies, bearer tokens,
API keys, and credentials are never logged.

```powershell
docker compose logs -f ai-router
```

### Existing Open WebUI volume

Open WebUI provider settings are persistent. After starting Router V1 for the
first time, run the idempotent helper once. It modifies only the existing CTC
connection URL/model and restarts Open WebUI; it does not change credentials,
users, sessions, or volumes.

```powershell
docker compose up -d --build
.\scripts\configure-openwebui-router.ps1
```

The direct Ollama connector from Phase 1 is intentionally left enabled during
Router V1 validation. The CTC connection uses `ctc-arch-auto`; administrators can
disable the direct connector later after organizational rollout is approved.

### Tests and manual verification

Run the fast rule and simulated-fallback tests:

```powershell
cd C:\Users\Khalil\Desktop\CTC_ARCH\ai-router
python -m pip install -r requirements-dev.txt
python -m pytest tests -q
```

Run all five real prompts through Router -> LiteLLM -> Ollama, followed by a real
fallback test that uses a deliberately nonexistent temporary alias. Neither
installed Ollama model is changed or removed.

```powershell
cd C:\Users\Khalil\Desktop\CTC_ARCH
.\scripts\test-ai-router.ps1 -IncludeFallback
```

Check service health and installed Ollama models:

```powershell
docker compose ps
docker exec open-webui python -c "import requests; print(requests.get('http://ai-router:8000/health').json())"
ollama list
```

Finally, refresh `http://ai.ctc-arch.local`, select **CTC-ARCH Auto**, send a
simple and a coding prompt, then inspect the router logs and the existing admin
usage dashboard. This browser step confirms the currently signed-in employee's
real identity and UI session end to end.

## Router V1.1 model usage analytics

The protected `GET /admin-api/admin/model-usage` endpoint adds dynamic overall
and per-user model analytics without a new database table. It reads successful
rows from LiteLLM's existing `LiteLLM_SpendLogs` table:

- `metadata->>'user_api_key_user_id'` identifies the Open WebUI user.
- `model_group` is the user-facing LiteLLM alias that handled the request.
- `model` and `custom_llm_provider` preserve the internal model/provider.
- `prompt_tokens`, `completion_tokens`, `total_tokens`, and `spend` provide the
  usage and cost measures.
- `status = 'success'` excludes failed selected-model attempts. A fallback is
  counted once under its successful final model.

The Admin Dashboard keeps the original Phase 1 KPIs, charts, and user table. Its
Model Usage Analytics section adds requests/tokens by model, model mix by
employee, overall model statistics, dynamically generated per-model employee
columns, most-used model, provider identifiers, cost, and request share. Model
names are discovered from the API; adding a LiteLLM alias requires no frontend
condition or hardcoded column.

Gateway-wide model, provider, token, request, and billed-spend totals include
every successful LiteLLM row, including benchmark/system traffic recorded under
`default_user_id` or without a current Open WebUI identity. Employee tables
remain restricted to current Open WebUI users, so unattributed spend is visible
without being assigned to a person. The dashboard aggregates LiteLLM's common
USD `spend` field for every provider; it does not maintain provider-specific
prices. Zero-cost local models remain valid zero-spend rows.

Run the Router V1.1 tests and builds:

```powershell
cd C:\Users\Khalil\Desktop\CTC_ARCH\admin-api
python -m pip install -r requirements-dev.txt
python -m pytest tests -q

cd C:\Users\Khalil\Desktop\CTC_ARCH\admin-dashboard
npm test
npm run build

cd C:\Users\Khalil\Desktop\CTC_ARCH
docker compose up -d --build
docker compose ps
```

Then sign in as an Open WebUI administrator and open
`http://ai.ctc-arch.local/admin/`. A normal employee receives HTTP 403 from both
admin endpoints even if they call them directly.
