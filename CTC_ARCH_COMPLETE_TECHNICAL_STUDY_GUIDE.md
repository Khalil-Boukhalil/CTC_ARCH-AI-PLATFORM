# CTC-ARCH AI Platform — Complete Technical Study Guide & Master Defense Manual

---

## 1. Project Objective & Business Context

### What is CTC-ARCH?
**CTC-ARCH** is a technical firm specializing in:
1. **Construction**: Site supervision, materials evaluation, project execution, and safety compliance.
2. **Estimating & Quantity Surveying (QS)**: Bill of Quantities (BOQ), tender document analysis, cost breakdown, and project budgeting.
3. **Architecture & Design**: Specifications, spatial planning, design briefs, and technical methodology statements.

---

### The Problem
Before this project, employees either used separate personal AI subscriptions (ChatGPT, Claude, etc.) or shared unmanaged accounts. This created four major corporate problems:

```text
[UNGOVERNED MODEL]
Employee A (Cost Estimator)   ─┐
Employee B (Site Engineer)     ┼─► Public Commercial Web UI (Shared/Personal Accounts)
Employee C (Architect)         ─┘    • Data leaves company perimeter
                                     • Zero visibility on tokens/costs
                                     • No audit trail or attribution
                                     • Inefficient hardware utilization
```

1. **Confidentiality & Data Sovereignty**: Project blueprints, client budgets, and tender proposals were submitted to external public cloud services without data privacy guarantees.
2. **Zero Governance & Cost Blindness**: Management had no visibility into who used AI, what models were used, how many tokens were consumed, or what it cost.
3. **Uneconomic Model Allocation**: Employees used massive, expensive models for simple tasks (like fixing an email sentence) and small models for complex tasks (like analyzing tender risk).
4. **Credential Chaos & Security Holes**: Shared keys and accounts made individual attribution, quota enforcement, and offboarding impossible.

---

### The CTC-ARCH Solution
The **CTC-ARCH AI Platform** is a private, on-premise, containerized AI infrastructure delivering a single unified web interface with intelligent request routing, automated fallback resilience, per-employee usage and token governance, and an administrative analytics dashboard.

```text
[GOVERNED CTC-ARCH PLATFORM]
Employees (Browser)
       │ (http://ai.ctc-arch.local)
       ▼
   ┌────────────────────────────────────────────────────────┐
   │ Caddy Reverse Proxy (Single Hostname & Path Router)    │
   └───────┬───────────────────┬───────────────────┬────────┘
           │ /                 │ /admin/           │ /admin-api/
           ▼                   ▼                   ▼
   ┌───────────────┐   ┌───────────────┐   ┌───────────────┐
   │  Open WebUI   │   │  React Admin  │   │ FastAPI Admin │
   │  (Chat UI &   │   │   Dashboard   │   │  API (Auth &  │
   │  Auth Master) │   │ (Metrics & UI)│   │  Aggregations)│
   └───────┬───────┘   └───────────────┘   └───────┬───────┘
           │ (ctc-arch-auto + Identity Headers)    │
           ▼                                       │
   ┌───────────────────────┐                       │
   │  CTC-ARCH AI Router   │                       │
   │ (Rules & Fallback)    │                       │
   └───────┬───────────────┘                       │
           │ (Resolved Alias + User Headers)       │
           ▼                                       │
   ┌───────────────────────────────────────┐       │
   │ LiteLLM Proxy (OpenAI Gateway & Spend)│       │
   └───────┬───────────────────────┬───────┘       │
           │                       │               │
           ▼                       ▼               ▼
   ┌───────────────┐       ┌───────────────────────────────┐
   │ Ollama Engine │       │ PostgreSQL Database           │
   │ (Local LLMs)  │       │ ("LiteLLM_SpendLogs")         │
   └───────────────┘       └───────────────────────────────┘
```

---

## 2. Complete Repository Map

```text
CTC_ARCH/
│
├── Caddyfile                          # Caddy reverse proxy routing rules
├── docker-compose.yml                 # Multi-container orchestration specification
├── README.md                          # Platform operations and architectural notes
├── .env.example                       # Template for environment secrets
├── .env                               # Git-ignored runtime secrets (DB pass, Master key)
├── .openwebui_secret_key              # Git-ignored persistent session signing key
├── install.cmd                        # Internal tool bootstrap script
│
├── ai-router/                         # CUSTOM SERVICE: Intelligent AI Router V1.1
│   ├── Dockerfile                     # Python 3.12-slim container build
│   ├── requirements.txt               # fastapi, uvicorn, httpx
│   ├── requirements-dev.txt           # pytest, pytest-asyncio
│   ├── router/
│   │   ├── __init__.py                # Package declaration
│   │   ├── config.py                  # Environment settings & model mapping
│   │   ├── models.py                  # Domain models & enums (TaskCategory, Decision)
│   │   ├── rules.py                   # Compiled regex rules for 5 task categories
│   │   ├── classifier.py              # Rule evaluation and task classification engine
│   │   ├── service.py                 # Routing decision coordinator & word heuristics
│   │   ├── executor.py                # Upstream LiteLLM caller with 2-attempt fallback
│   │   ├── decision_logging.py        # Structured JSON logger (zero prompt leaks)
│   │   └── main.py                    # FastAPI entrypoint (/chat/completions, /models)
│   └── tests/
│       ├── test_routing.py            # Unit tests for category classification & length
│       └── test_fallback.py           # Unit tests for primary model failure & retry
│
├── admin-api/                         # CUSTOM SERVICE: Backend Admin Analytics API
│   ├── Dockerfile                     # Python 3.12-slim container build
│   ├── requirements.txt               # fastapi, uvicorn, psycopg2-binary, httpx
│   ├── requirements-dev.txt           # pytest, pytest-asyncio
│   ├── main.py                        # FastAPI endpoints (/admin/usage, /admin/model-usage)
│   ├── auth.py                        # Server-to-server Open WebUI RBAC validation
│   ├── database.py                    # PostgreSQL queries & Open WebUI user sync
│   ├── analytics.py                   # Aggregation, metric formatting, & zero-fill
│   └── tests/
│       ├── conftest.py                # Python module resolution helper
│       └── test_model_usage.py        # RBAC, model aggregation, and fallback count tests
│
├── admin-dashboard/                   # CUSTOM SERVICE: React/Vite Administrative Web UI
│   ├── Dockerfile                     # Production Nginx 1.29-alpine serving built bundle
│   ├── nginx.conf                     # Nginx static file and SPA fallback config
│   ├── package.json                   # React 19, Lucide icons, Recharts
│   ├── vite.config.js                 # Vite build setup (base /admin/)
│   ├── dist/                          # Pre-built deterministic production bundle
│   ├── src/
│   │   ├── main.jsx                   # React root mount
│   │   ├── App.jsx                    # App shell, state management, RBAC boundary
│   │   ├── modelUsage.js              # Pure helper functions for dynamic model parsing
│   │   ├── styles.css                 # Enterprise CTC styling
│   │   └── components/
│   │       ├── KpiCard.jsx            # Top KPI metrics card
│   │       ├── UsageTable.jsx         # Employee aggregated usage table
│   │       ├── UsageChart.jsx         # Bar charts for users and models
│   │       ├── ModelUsageTable.jsx    # Model breakdown table (requests, share, cost)
│   │       ├── UserModelUsageTable.jsx# Dynamic matrix table: employee vs model mix
│   │       └── EmployeeModelChart.jsx # Stacked bar chart of employee model distribution
│   └── tests/
│       └── modelUsage.test.js         # Node.js tests for dynamic model discovery
│
├── litellm/                           # CONFIGURATION: LiteLLM Proxy Gateway
│   └── config.yaml                    # Model aliases, Ollama base URLs, identity headers
│
├── openwebui-custom/                  # CUSTOMIZED FRONTEND: Open WebUI
│   ├── Dockerfile                     # Multi-stage build applying custom patch
│   ├── README.md                      # Patch application & upgrade instructions
│   └── patches/
│       └── admin-dashboard-nav.patch  # Adds "Admin Dashboard" button to UserMenu.svelte
│
├── reverse-proxy/                     # CONFIGURATION: Caddy Gateway
│   └── Dockerfile                     # caddy:2-alpine image definition
│
├── scripts/                           # PLATFORM MANAGEMENT & DEVOPS SCRIPTS
│   ├── browser-smoke.mjs              # End-to-end headless browser verification
│   ├── configure-openwebui-router.ps1 # Migrates Open WebUI SQLite DB to point to router
│   ├── disable-openwebui-direct-ollama.ps1 # Disables direct Ollama bypass in SQLite
│   ├── init-openwebui-secret.ps1      # Generates persistent 256-bit signing key
│   ├── remove-openwebui-external-openai.ps1 # Removes cloud connections & restricts ACL
│   ├── rotate-development-credentials.ps1  # Zero-downtime DB & Master Key rotation
│   ├── test-ai-router.ps1             # Live integration & fallback validation script
│   ├── backup/                        # ENTERPRISE BACKUP & RESTORATION
│   │   ├── Backup-CTCArch.ps1         # Atomic snapshot (pg_dump, SQLite snapshot, config)
│   │   ├── Restore-CTCArch.ps1        # Disaster recovery restore procedure
│   │   ├── Test-CTCArchRestore.ps1    # Non-destructive restore verification drill
│   │   ├── Invoke-CTCArchNightlyBackup.ps1 # Wrapper for scheduled task
│   │   └── Register-CTCArchBackupTask.ps1  # Registers Windows 02:00 AM scheduled task
│   └── startup/                       # AUTOMATIC STARTUP & RECOVERY
│       ├── Start-CTCArch.ps1          # Starts Docker, Ollama, verifies models, checks health
│       └── Register-CTCArchStartupTask.ps1 # Registers Windows logon startup task
│
└── docs/
    └── operations-recovery.md         # Full operational, DR, and maintenance runbook
```

---

## 3. The Big Picture — Architectural Explanations

### 1. What problem does the platform solve?
It provides a governed, secure, private, cost-optimized, and observable corporate AI environment for CTC-ARCH employees.

### 2. Why do we need Open WebUI?
**What is it?** An enterprise-grade, responsive chat interface.  
**Why do we need it?** Building a chat UI from scratch with streaming, Markdown rendering, conversation history, and user authentication takes months. Open WebUI provides this out of the box. It also serves as the identity provider that authenticates employees and issues their JWT session tokens.

### 3. Why do we need the custom AI Router?
**What is it?** A lightweight FastAPI microservice sitting between Open WebUI and LiteLLM.  
**Why do we need it?** Open WebUI and LiteLLM do not have business-rule intelligence to classify prompts. The router inspects user prompts (e.g., detecting keywords like `code`, `tender`, `risk` or prompt length $\ge 100$ words) to route requests to the most appropriate model (`ctc-qwen-small` vs `ctc-qwen-strong`), and retries with a fallback model if the primary model fails.

### 4. Why do we still need LiteLLM if we already have a router?
**What is it?** An open-source, universal AI gateway.  
**Why do we need it?** The Router is a **decision engine** (deciding *which* model to pick). LiteLLM is an **execution gateway** (knowing *how* to translate OpenAI-format API calls into Ollama, Hugging Face, Anthropic, or OpenAI protocols). LiteLLM also calculates tokens, tracks costs, manages virtual keys, and writes every transaction into PostgreSQL. Without LiteLLM, we would have had to write hundreds of lines of provider-specific client code and spend-tracking logic inside the router.

### 5. Why do we need PostgreSQL?
**What is it?** A robust relational database.  
**Why do we need it?** LiteLLM records every completed AI interaction into a table called `"LiteLLM_SpendLogs"`. PostgreSQL provides ACID compliance, fast indexing, structured JSON querying, and aggregate functions so the Admin API can calculate per-user and per-model consumption.

### 6. Why do we need the Admin API?
**What is it?** A custom FastAPI service.  
**Why do we need it?** PostgreSQL stores raw token logs keyed by user UUIDs. Open WebUI stores user metadata (names, emails, roles). The Admin API acts as the secure bridge: it validates the caller's admin privileges, fetches live users from Open WebUI, fetches spend logs from PostgreSQL, joins them on `user_id`, and serves aggregated metrics.

### 7. Why do we need the Admin Dashboard?
**What is it?** A React single-page application (SPA).  
**Why do we need it?** Non-technical managers at CTC-ARCH cannot run SQL queries or curl APIs. The React dashboard visualizes KPIs, token trends, employee usage tables, and model distribution charts in real time.

### 8. Why do we need Caddy?
**What is it?** A modern, fast reverse proxy with automated TLS/HTTP handling.  
**Why do we need it?** 
1. **Single Entrypoint**: Exposes all services on a single domain (`http://ai.ctc-arch.local`) on port 80.
2. **Path-based Routing**: Routes `/` to Open WebUI, `/admin/` to the React Dashboard, and `/admin-api/` to FastAPI.
3. **Network Isolation**: Keeps sensitive services (PostgreSQL, LiteLLM, AI Router) hidden inside the private Docker network so they cannot be accessed directly from the host or network.

### 9. Why do we need Docker & Docker Compose?
**What is it?** Containerization and multi-container orchestration.  
**Why do we need it?** It packages all 7 services (Caddy, Open WebUI, AI Router, LiteLLM, PostgreSQL, Admin API, Admin Dashboard) along with their specific runtimes (Python 3.12, Node 22, Nginx, PostgreSQL) into isolated, reproducible containers that start with a single command (`docker compose up -d`).

### 10. Why is Ollama used currently?
**What is it?** A fast local inference engine for open-source LLMs.  
**Why do we need it?** For pilot deployment and local development at CTC-ARCH, Ollama runs quantized models (`qwen2.5:0.5b` and `qwen2.5:1.5b`) completely offline on the host hardware with zero API costs and total privacy.

---

## 4. Complete End-to-End Request Flow

```text
[REQUEST 1: Simple Prompt]
"What is concrete?"
      │
      ▼
Open WebUI (User: Khalil, UUID: usr-123)
      │ Adds headers: X-OpenWebUI-User-Id: usr-123
      │ Calls: POST http://ai-router:8000/v1/chat/completions (model: ctc-arch-auto)
      ▼
AI Router (main.py)
      │ classifier.py: No special keywords -> Category: GENERAL
      │ service.py: Word count = 3 (< 100) -> Model: ctc-qwen-small (Fallback: ctc-qwen-strong)
      ▼
LiteLLM (executor.py -> POST http://litellm:4000/v1/chat/completions)
      │ Reads config.yaml: ctc-qwen-small -> ollama/qwen2.5:0.5b
      ▼
Ollama (http://host.docker.internal:11434)
      │ Runs qwen2.5:0.5b -> Generates answer
      ▼
LiteLLM
      │ Writes row to PostgreSQL "LiteLLM_SpendLogs":
      │   user_id: "usr-123", model_group: "ctc-qwen-small", status: "success", tokens: 42
      ▼
AI Router -> Streams answer back to Open WebUI -> Displayed to User
```

```text
[REQUEST 2: Complex Prompt]
"Analyze the main risks of this construction project and compare possible mitigation strategies."
      │
      ▼
Open WebUI (User: Sarah, UUID: usr-456)
      │ Adds headers: X-OpenWebUI-User-Id: usr-456
      │ Calls: POST http://ai-router:8000/v1/chat/completions (model: ctc-arch-auto)
      ▼
AI Router (main.py)
      │ classifier.py: Matches r"\b(analy[sz]e|analysis)\b" -> Category: ANALYSIS
      │ service.py: Category ANALYSIS -> Model: ctc-qwen-strong (Fallback: ctc-qwen-small)
      ▼
LiteLLM (executor.py -> POST http://litellm:4000/v1/chat/completions)
      │ Reads config.yaml: ctc-qwen-strong -> ollama/qwen2.5:1.5b
      ▼
Ollama (http://host.docker.internal:11434)
      │ Runs qwen2.5:1.5b -> Generates deep technical answer
      ▼
LiteLLM
      │ Writes row to PostgreSQL "LiteLLM_SpendLogs":
      │   user_id: "usr-456", model_group: "ctc-qwen-strong", status: "success", tokens: 380
      ▼
AI Router -> Streams answer back to Open WebUI -> Displayed to User
```

### Detailed Step-by-Step Breakdown

| Step | Component | File & Code Reference | Exact Action |
| :--- | :--- | :--- | :--- |
| **1** | **Browser** | Client | User submits message at `http://ai.ctc-arch.local/`. |
| **2** | **Caddy** | `Caddyfile` | Matches `/` route and proxies request to `open-webui:8080`. |
| **3** | **Open WebUI** | Internal Backend | Validates user JWT session, identifies user UUID (`usr-123`), and prepares OpenAI-compatible payload. |
| **4** | **Identity Injection** | Open WebUI Engine | Attaches HTTP headers: `X-OpenWebUI-User-Id: usr-123`, `X-OpenWebUI-User-Email: user@ctc-arch.local`. |
| **5** | **AI Router Entry** | `ai-router/router/main.py` | Function `chat_completions()` extracts latest user prompt using `extract_latest_user_prompt()`. |
| **6** | **Classification** | `ai-router/router/classifier.py` | Function `classify(prompt)` tests prompt against regexes in `rules.py`. |
| **7** | **Decision** | `ai-router/router/service.py` | `RoutingService.decide()` checks category and word count threshold ($\ge 100$) and selects primary & fallback models. |
| **8** | **Execution** | `ai-router/router/executor.py` | `LiteLLMExecutor.execute()` sets `payload["model"] = "ctc-qwen-small"` and sends async POST to LiteLLM. |
| **9** | **LiteLLM Resolution** | `litellm/config.yaml` | LiteLLM resolves `ctc-qwen-small` to `ollama/qwen2.5:0.5b` at `http://host.docker.internal:11434`. |
| **10** | **Inference** | Ollama | Ollama runs the model on CPU/GPU and streams generation tokens back. |
| **11** | **Spend Persistence** | LiteLLM Core | LiteLLM writes an entry to PostgreSQL `"LiteLLM_SpendLogs"` with token metrics and user UUID. |
| **12** | **Decision Log** | `ai-router/router/decision_logging.py` | `log_decision()` outputs structured JSON to container stdout (latency, category, model, fallback status). |
| **13** | **Streaming Out** | `ai-router/router/main.py` | Router streams raw SSE chunks (`text/event-stream`) back to Open WebUI. |
| **14** | **Admin Analytics** | `admin-api/database.py` | SQL queries group tokens by `user_id` and `model_group`, displaying live analytics in React Admin Dashboard. |

---

## 5. Open WebUI Deep Dive

```text
               ┌──────────────────────────────────────────────┐
               │              Open WebUI v0.11.0               │
               │                                              │
               │  ┌────────────────────┐ ┌─────────────────┐  │
               │  │  Upstream Backend  │ │ Customized UI   │  │
               │  │  (Auth, DB, Chats) │ │ (UserMenu.svelte│  │
               │  └─────────┬──────────┘ └────────┬────────┘  │
               └────────────┼─────────────────────┼───────────┘
                            │                     │
               SQLite: /app/backend/data/webui.db  │
               - Users, Roles (admin/user)        │ Link to /admin/
               - Config: OpenAI Base URLs         │ (Admin Dashboard)
```

### Role in the Platform
Open WebUI is the user-facing web portal. It manages user authentication, chat sessions, prompt history, and model display.

### Authentication & User Management
- **Signup Disabled**: In `docker-compose.yml`, `ENABLE_SIGNUP: "false"`. Only administrators can create employee accounts via Open WebUI.
- **Roles**:
  - `admin`: Has access to Open WebUI settings and can open the CTC-ARCH Admin Dashboard.
  - `user` (default employee): Can only chat using authorized models. Cannot access administrative settings or the Admin Dashboard.
- **Session Security**: Open WebUI issues an `HttpOnly` JWT cookie (`token`) signed with a persistent 256-bit secret stored in `.openwebui_secret_key` (mounted read-only at `/app/backend/.webui_secret_key:ro`).

### Model Visibility & `ctc-arch-auto`
- Employees do **not** choose raw models like `qwen2.5:0.5b` or `qwen2.5:1.5b`.
- The only model exposed to employees is **`ctc-arch-auto`** (CTC-ARCH Auto).
- **Why direct Ollama models were disabled**: If direct Ollama or individual models were exposed, employees could bypass the router. This would disable intelligent cost routing, break fallback resilience, and cause unmanaged hardware load.
- Script `scripts/remove-openwebui-external-openai.ps1` configures Open WebUI's internal SQLite database (`/app/backend/data/webui.db`) to ensure:
  1. Only `http://ai-router:8000/v1` is configured as an OpenAI connection.
  2. The `access_grant` table gives all users access *strictly* to `ctc-arch-auto`.

### Open WebUI Customization vs Upstream
**What did we customize?**
We maintained upstream backend code untouched while patching one single frontend component:
- File patched: `src/lib/components/layout/Sidebar/UserMenu.svelte`
- Patch file: `openwebui-custom/patches/admin-dashboard-nav.patch`

```svelte
<!-- Code added by our patch in UserMenu.svelte -->
{#if role === 'admin'}
    <a
        href="/admin/"
        draggable="false"
        class="flex h-[1.6875rem] items-center gap-2 rounded-xl px-2 text-[13px] w-full hover:bg-gray-50/40 dark:hover:bg-gray-800/40 transition cursor-pointer select-none"
        on:click={async (e) => {
            if (e.metaKey || e.ctrlKey || e.shiftKey || e.button === 1) return;
            e.preventDefault();
            show = false;
            window.location.assign('/admin/');
        }}
    >
        <div class="self-center">
            <ChartBar className="size-3.5" />
        </div>
        <div class=" self-center truncate">Admin Dashboard</div>
    </a>
```

- **Why a patch?** When a new version of Open WebUI is released, we don't have a messy fork. The multi-stage `openwebui-custom/Dockerfile` downloads the official source, applies our `.patch` cleanly with `git apply`, compiles the frontend with Node.js, and copies the resulting `/build` directory into the official Open WebUI container.

---

## 6. Custom AI Router Deep Dive

The AI Router (`ai-router/`) is the central intelligence hub of the platform.

```text
                        ┌──────────────────────────────┐
                        │      AI Router (FastAPI)     │
                        └──────────────┬───────────────┘
                                       │
                        1. extract_latest_user_prompt()
                                       │
                                       ▼
                        2. classify(prompt) [classifier.py]
                           Evaluates regex rules [rules.py]
                           Returns: TaskCategory (e.g. CODING)
                                       │
                                       ▼
                        3. decide(prompt) [service.py]
                           Applies word count heuristics
                           Returns: RoutingDecision
                           (Selected: strong, Fallback: small)
                                       │
                                       ▼
                        4. execute() [executor.py]
                           Attempt 1: Selected Model
                           ├── Success (200) ──► Return Stream
                           └── Failure (5xx/400/Timeout)
                                       │
                                       ▼
                           Attempt 2: Fallback Model
                           ├── Success (200) ──► Return Stream
                           └── Failure ──► HTTP 502 Bad Gateway
```

### Breakdown of Router Code Files

#### 1. `router/config.py`
- **Purpose**: Centralizes runtime configuration using immutable frozen dataclass `Settings`.
- **Key Logic**:
  - `DEFAULT_CATEGORY_ROUTES`: Maps `GENERAL` and `WRITING` to `small`, and `DOCUMENT`, `CODING`, `REASONING`, and `ANALYSIS` to `strong`.
  - `resolve_model(model_tier_or_alias)`: Resolves logical tiers (`small` $\rightarrow$ `ctc-qwen-small`, `strong` $\rightarrow$ `ctc-qwen-strong`).
  - Supports overriding via environment variables (e.g., `LONG_PROMPT_WORDS=100`, `UPSTREAM_RESPONSE_TIMEOUT_SECONDS=180.0`).

#### 2. `router/models.py`
- **Purpose**: Defines domain models and enums.
- **Classes**:
  - `TaskCategory(StrEnum)`: `GENERAL`, `WRITING`, `DOCUMENT`, `CODING`, `REASONING`, `ANALYSIS`.
  - `Classification`: Holds `category`, `reason`, `word_count`.
  - `RoutingDecision`: Holds `category`, `selected_model`, `fallback_model`, `reason`.

#### 3. `router/rules.py`
- **Purpose**: Defines explicit regex patterns ordered from most specific to most general.
- **Rules Structure**:
  - `CODING`: Matches `\b(code|coding|program|debug|refactor|python|javascript|typescript|sql|api|function|class|dockerfile)\b`.
  - `DOCUMENT`: Matches `\b(report|proposal|tender|business plan|project plan|specification|scope of work|method statement)\b`.
  - `ANALYSIS`: Matches `\b(analy[sz]e|analysis|assess|compare|evaluate|risks?|mitigation|trade[- ]?offs?)\b`.
  - `REASONING`: Matches `\b(reason|deduce|infer|best solution|solve|step by step|pros and cons)\b`.
  - `WRITING`: Matches `\b(rewrite|rephrase|proofread|paraphrase)\b` or draft/compose emails/paragraphs.
  - `DETAIL_SIGNALS`: Matches `\b(detailed|comprehensive|in[- ]depth|recommendations?|executive summary)\b`.

#### 4. `router/classifier.py`
- **Purpose**: Executes regex classification against normalized prompt.
- **Function**: `classify(prompt: str) -> Classification`:
  - Normalizes whitespace with `" ".join(prompt.split())`.
  - Iterates through `COMPILED_CATEGORY_RULES`.
  - Returns the first matching `Classification`. If no regex matches, returns `TaskCategory.GENERAL`.

#### 5. `router/service.py`
- **Purpose**: Coordinates classification and secondary heuristics (prompt length and detail request).
- **Functions**:
  - `extract_latest_user_prompt(messages)`: Reverses the message history to extract the latest text prompt where `role == "user"`.
  - `RoutingService.decide(prompt)`:
    - Calls `classify(prompt)`.
    - **Length Heuristic**: If category is `GENERAL` or `WRITING` but `word_count >= 100`, upgrades route to `strong`.
    - **Detail Heuristic**: If category is `WRITING` and prompt contains `DETAIL_SIGNALS`, upgrades route to `strong`.
    - Sets `fallback_model` to the opposite tier (`strong` if `small` was selected, and vice-versa).

#### 6. `router/executor.py`
- **Purpose**: Asynchronous HTTP client making calls to LiteLLM with built-in fallback resilience.
- **Key Mechanics**:
  - `FORWARDED_HEADERS`: Forwards `authorization`, `x-openwebui-user-id`, `x-openwebui-user-email`, `x-request-id`.
  - `RETRYABLE_STATUS_CODES`: `{400, 404, 408, 409, 429, 500, 502, 503, 504}`. Note: 401/403 (auth) and 422 (validation error) are **never** retried.
  - `execute()`: Loops through `(decision.selected_model, decision.fallback_model)`.
    - If attempt 1 succeeds (HTTP $2xx$), returns `ExecutionResult(fallback_used=False)`.
    - If attempt 1 fails or times out, logs `routing_attempt_failed` and immediately tries attempt 2 (`fallback_model`).
    - If attempt 2 succeeds, returns `ExecutionResult(fallback_used=True, final_model=fallback_model)`.
    - If both fail, raises `UpstreamModelsFailed`.

#### 7. `router/decision_logging.py`
- **Purpose**: Emits structured single-line JSON logs to standard output.
- **Privacy Assurance**: Prompt bodies, user queries, answers, API keys, and bearer tokens are **never** logged.
- **Sample Log Record**:
```json
{
  "event": "routing_decision",
  "request_id": "8f3b6c2a-9e1d-4a7b-8c2e-1d5f6a7b8c9d",
  "category": "analysis",
  "selected_model": "ctc-qwen-strong",
  "reason": "analysis-related keyword or phrase detected",
  "fallback_used": false,
  "final_model": "ctc-qwen-strong",
  "success": true,
  "latency_ms": 1420.55
}
```

#### 8. `router/main.py`
- **Purpose**: FastAPI application exposing `/health`, `/v1/models`, and `/v1/chat/completions`.
- **Streaming Support**: Handles `stream: true` using `StreamingResponse` and async generator `aiter_raw()`. If upstream stream fails before headers arrive, fallback triggers; once streaming starts, chunks are passed directly to client.

---

### Limitations of Current Rule-Based Router
1. **Semantic Nuance & Synonyms**: If an employee writes an analysis prompt in French or Arabic, or uses unlisted slang, the regex will miss it and default to `GENERAL` (`ctc-qwen-small`).
2. **Intent Ambiguity**: Short queries like *"Concrete vs Steel"* could be a simple definition question or a deep structural engineering trade-off comparison. Regex alone cannot judge contextual depth without semantic embeddings.
3. **Fragility of Keyword Overlap**: A prompt like *"Write a simple poem about coding"* might match `coding` and trigger the strong model when a small model would have sufficed.

---

## 7. Why Router + LiteLLM (The Architectural Separation)

```text
┌─────────────────────────────────────────────────────────────┐
│                 CUSTOM AI ROUTER                            │
│                 "The Decision Brain"                        │
│  • Domain-specific business logic for CTC-ARCH              │
│  • Classifies construction, QS, and architecture prompts    │
│  • Applies prompt-length & detail heuristics                │
│  • Orchestrates automatic fallback policies                 │
│  • Emits structured audit & decision metrics                │
└──────────────────────────────┬──────────────────────────────┘
                               │ (Selected Model Alias)
                               ▼
┌─────────────────────────────────────────────────────────────┐
│                 LITELLM PROXY                               │
│                 "The Execution & Spend Engine"              │
│  • Universal translator across 100+ LLM APIs                │
│  • Manages hardware endpoints & base URLs                   │
│  • Maps incoming user identity headers                      │
│  • Calculates exact prompt & completion tokens              │
│  • Computes financial costs ($ USD)                         │
│  • Persists transactional records into PostgreSQL           │
└─────────────────────────────────────────────────────────────┘
```

### Comparison Matrix

| Responsibility | Handled by AI Router | Handled by LiteLLM |
| :--- | :---: | :---: |
| Prompt analysis & category classification | **Yes** | No |
| Business heuristics (prompt length / keyword rules) | **Yes** | No |
| Selecting model tier (`small` vs `strong`) | **Yes** | No |
| Fallback orchestration on model failure | **Yes** | No |
| Translating OpenAI format to Ollama/Claude/GPT | No | **Yes** |
| Mapping user identity headers (`X-OpenWebUI-User-Id`) | Forwards headers | **Stores in DB** |
| Token calculation (Input/Output/Total) | No | **Yes** |
| Spend logging to PostgreSQL | No | **Yes** |

### Why not write provider calls inside the Router?
If we eliminated LiteLLM and wrote Ollama calls directly in the router, adding Claude or GPT-4o tomorrow would require rewriting the router, creating our own database schema, implementing tokenizers for every model family, and calculating pricing tables ourselves.

### Why not use LiteLLM's built-in routing?
LiteLLM's built-in routing is limited to basic round-robin, least-busy, or latency-based load balancing across identical models. It does not understand domain-specific semantic categories (like Quantity Surveying vs General Inquiries).

---

## 8. LiteLLM Configuration & Future Model Extensibility

### The Configuration File: `litellm/config.yaml`

```yaml
model_list:
  # Kept for backward compatibility with Phase 1
  - model_name: ctc-local
    litellm_params:
      model: ollama/qwen2.5:0.5b
      api_base: http://host.docker.internal:11434

  # Router-facing aliases
  - model_name: ctc-qwen-small
    litellm_params:
      model: ollama/qwen2.5:0.5b
      api_base: http://host.docker.internal:11434

  - model_name: ctc-qwen-strong
    litellm_params:
      model: ollama/qwen2.5:1.5b
      api_base: http://host.docker.internal:11434

general_settings:
  # Privacy: Never store sensitive prompt or response text in DB
  store_prompts_in_spend_logs: false
  user_header_mappings:
    - header_name: X-OpenWebUI-User-Id
      litellm_user_role: internal_user
    - header_name: X-OpenWebUI-User-Email
      litellm_user_role: customer

litellm_settings:
  turn_off_message_logging: true
```

### Model Aliases & Decoupling
The AI Router selects abstract model aliases: `ctc-qwen-small` and `ctc-qwen-strong`.  
LiteLLM maps these aliases to concrete backend providers (`ollama/qwen2.5:0.5b` and `ollama/qwen2.5:1.5b`).

### How Future Commercial APIs (GPT-4o, Claude 3.5, Gemini 1.5) Will Be Added
To upgrade CTC-ARCH to commercial models in the future:
1. **Zero changes to frontend**: Open WebUI still calls `ctc-arch-auto`.
2. **Zero changes to router logic**: Router still selects `small` or `strong`.
3. **Change only `litellm/config.yaml`**:
```yaml
  - model_name: ctc-qwen-strong
    litellm_params:
      model: anthropic/claude-3-5-sonnet-20240620
      api_key: os.environ/ANTHROPIC_API_KEY
```
LiteLLM will automatically handle Anthropic's authentication, token streaming, cost calculation per token, and PostgreSQL logging.

---

## 9. PostgreSQL & Database Schema

### Role of PostgreSQL
PostgreSQL is dedicated exclusively to **LiteLLM transactional spend logging**.

```text
                               Table: "LiteLLM_SpendLogs"
┌──────────────────────────────────────┬─────────────────────────────────────────────────────────────┐
│ Column                               │ Description                                                 │
├──────────────────────────────────────┼─────────────────────────────────────────────────────────────┤
│ request_id                           │ Unique transaction UUID                                     │
│ api_key                              │ Virtual key / Master key used                               │
│ user                                 │ Internal user identifier                                    │
│ model_group                          │ Model alias requested (e.g. "ctc-qwen-strong")              │
│ model                                │ Concrete model executed (e.g. "ollama/qwen2.5:1.5b")         │
│ custom_llm_provider                  │ Provider name (e.g. "ollama", "openai", "anthropic")       │
│ prompt_tokens                        │ Number of input tokens                                      │
│ completion_tokens                    │ Number of generated output tokens                           │
│ total_tokens                         │ prompt_tokens + completion_tokens                           │
│ spend                                │ Cost in USD (calculated automatically by LiteLLM)           │
│ status                               │ "success" or "failure"                                      │
│ metadata                             │ JSONB containing {"user_api_key_user_id": "usr-123", ...}  │
│ startTime / endTime                  │ Timestamps for latency calculation                          │
└──────────────────────────────────────┴─────────────────────────────────────────────────────────────┘
```

### Important Architectural Distinction: What is stored where?
- **LiteLLM / PostgreSQL**: Stores **usage metrics only** (tokens, costs, user UUID, model alias, timestamp). It does **NOT** store prompt content or responses (`store_prompts_in_spend_logs: false`).
- **Open WebUI / SQLite (`webui.db`)**: Stores chat histories, prompt messages, conversation titles, user accounts, passwords (bcrypt hashes), and UI configurations.

---

## 10. User Identity Propagation (The Header Solution)

### The Problem We Solved

```text
[BEFORE: Identity Loss]
Employee A ──┐
Employee B ──┼──► Open WebUI ──[ Single Shared Master Key ]──► LiteLLM ──► PostgreSQL
Employee C ──┘                                                             All rows: user = "default_user_id"
```
Before this implementation, Open WebUI connected to LiteLLM using a single static Master Key. In PostgreSQL, every single request was logged under `default_user_id`. Management could not tell if one employee generated 10,000 tokens while others generated zero.

```text
[AFTER: Forwarded Identity Chain]
Employee A ──► Open WebUI (Authenticated as 'usr-123')
                     │
                     ▼ Adds Header: "X-OpenWebUI-User-Id: usr-123"
               AI Router (Preserves and forwards headers in FORWARDED_HEADERS)
                     │
                     ▼ Passes Header: "X-OpenWebUI-User-Id: usr-123"
               LiteLLM (Maps header via user_header_mappings into metadata)
                     │
                     ▼
               PostgreSQL: metadata->>'user_api_key_user_id' = 'usr-123'
```

### The Exact Implementation
1. **Open WebUI**: Injects `X-OpenWebUI-User-Id` containing the logged-in user's UUID.
2. **AI Router (`executor.py`)**:
```python
FORWARDED_HEADERS = {
    "authorization",
    "content-type",
    "user-agent",
    "x-openwebui-user-id",
    "x-openwebui-user-name",
    "x-openwebui-user-email",
    "x-request-id",
}
```
3. **LiteLLM (`config.yaml`)**:
```yaml
user_header_mappings:
  - header_name: X-OpenWebUI-User-Id
    litellm_user_role: internal_user
```
LiteLLM extracts this header and embeds it inside the PostgreSQL JSONB `metadata` field as `user_api_key_user_id`.

---

## 11. Admin API Deep Dive

The Admin API (`admin-api/`) is a dedicated FastAPI backend providing secure analytics endpoints.

```text
                               ┌──────────────────────────────┐
                               │   Admin API (FastAPI :5000)  │
                               └──────────────┬───────────────┘
                                              │
                     ┌────────────────────────┴────────────────────────┐
                     ▼                                                 ▼
             GET /admin/usage                               GET /admin/model-usage
                     │                                                 │
       1. require_admin_user()                           1. require_admin_user()
       2. get_openwebui_users()                          2. get_openwebui_users()
       3. get_usage_by_user() (SQL)                      3. get_model_usage_rows() (SQL)
       4. Join users on user_id                          4. build_model_usage() [analytics.py]
                     │                                                 │
                     ▼                                                 ▼
       Returns: User summary JSON                        Returns: Dynamic model analytics JSON
```

### Code Modules Breakdown

#### 1. `auth.py` — Server-Side RBAC
- **Function**: `require_admin_user(request: Request, credentials)`
- **Mechanism**:
  1. Extracts bearer token from `Authorization` header or `token` cookie.
  2. Calls Open WebUI's live verification endpoint server-to-server: `GET http://open-webui:8080/api/v1/auths/`.
  3. Verifies that `response.json()["role"] == "admin"`.
  4. If token is missing $\rightarrow$ raises **HTTP 401 Unauthorized**.
  5. If user is valid but role is `user` $\rightarrow$ raises **HTTP 403 Forbidden**.

#### 2. `database.py` — Data Fetching
- `get_openwebui_users(admin_token)`: Calls Open WebUI `GET /api/v1/users/all` to retrieve all registered employees (`id`, `name`, `email`, `role`).
- `get_usage_by_user()`: Executes SQL aggregate query:
```sql
SELECT
    metadata->>'user_api_key_user_id' AS user_id,
    COUNT(*) AS requests,
    COALESCE(SUM(prompt_tokens), 0) AS input_tokens,
    COALESCE(SUM(completion_tokens), 0) AS output_tokens,
    COALESCE(SUM(total_tokens), 0) AS total_tokens,
    COALESCE(SUM(spend), 0) AS cost
FROM "LiteLLM_SpendLogs"
WHERE NULLIF(metadata->>'user_api_key_user_id', '') IS NOT NULL
  AND metadata->>'user_api_key_user_id' <> 'default_user_id'
  AND status = 'success'
GROUP BY metadata->>'user_api_key_user_id';
```
- `get_model_usage_rows()`: Queries spend logs grouped by `user_id`, `model_group`, `model`, and `custom_llm_provider`.

#### 3. `analytics.py` — Analytics Engine
- `build_model_usage(users, usage_rows)`:
  - **Zero-Usage Employees**: Initializes every registered Open WebUI user with zero counts. Employees who have never submitted a prompt still appear in the dashboard with $0$ requests and $0$ tokens.
  - **Fallback Counting (Final Model Rule)**: Filters by `status = 'success'`. If a request initially failed on `ctc-qwen-strong` and succeeded on fallback `ctc-qwen-small`, it is counted **once** under its successful final model (`ctc-qwen-small`).
  - **Dynamic Model Aggregation**: Computes overall request shares (`request_percentage`), identifies each employee's `most_used_model`, and sums platform totals.

---

## 12. React Admin Dashboard Deep Dive

The Admin Dashboard (`admin-dashboard/`) is a React SPA built with Vite and served in production via Nginx.

```text
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ CTC-ARCH AI — Administrator Workspace                                                  │
├────────────────────────────────────────────────────────────────────────────────────────┤
│ [ Total Users: 12 ] [ Total Requests: 1,420 ] [ Total Tokens: 840,200 ] [ Cost: $0.00 ]│
├──────────────────────────────────────────┬─────────────────────────────────────────────┤
│ Chart: Requests Per User                 │ Chart: Token Usage Per User                 │
├──────────────────────────────────────────┴─────────────────────────────────────────────┤
│ Table: Employee AI Usage (Name, Email, Role, Requests, Input, Output, Total Tokens)    │
├────────────────────────────────────────────────────────────────────────────────────────┤
│ MODEL USAGE ANALYTICS (Router V1.1)                                                    │
├──────────────────────────────────────────┬─────────────────────────────────────────────┤
│ Chart: Requests by Model (Small vs Strong│ Chart: Tokens by Model                      │
├──────────────────────────────────────────┴─────────────────────────────────────────────┤
│ Chart: Model Usage by Employee (Stacked Bars: Mix of small vs strong per person)       │
├──────────────────────────────────────────┬─────────────────────────────────────────────┤
│ Table: Overall Model Breakdown           │ Table: Dynamic Employee vs Model Matrix     │
└──────────────────────────────────────────┴─────────────────────────────────────────────┘
```

### Component Structure
1. `App.jsx`: Top-level component. Handles state (`status`: `loading`, `ready`, `unauthenticated`, `forbidden`, `error`), parallel API fetching via `Promise.all()`, and topbar actions.
2. `KpiCard.jsx`: Renders headline metric cards.
3. `UsageTable.jsx`: Renders tabular user token totals.
4. `UsageChart.jsx`: Reusable Recharts bar chart for user and model token counts.
5. `ModelUsageTable.jsx`: Renders model aliases, providers, request shares, and token totals.
6. `UserModelUsageTable.jsx`: Dynamic grid displaying each employee and their usage broken down by each model alias.
7. `EmployeeModelChart.jsx`: Stacked bar chart showing model mix per employee.
8. `modelUsage.js`: Helper functions (`modelNames()`, `requestsForModel()`, `buildEmployeeModelChartData()`).

### Dynamic Model Discovery (Future-Proofing)
The React dashboard **contains no hardcoded model names**.  
In `modelUsage.js`, `modelNames(models)` extracts whatever model aliases the API returns. If you add `claude-3-5-sonnet` or `gpt-4o` to LiteLLM, the React tables automatically render new columns and the stacked charts render new colors without modifying frontend source code.

---

## 13. Caddy Reverse Proxy & Network Architecture

### What is a Reverse Proxy?
A reverse proxy is a server that sits in front of backend web services, intercepting incoming browser requests and forwarding them to the appropriate container based on domain name or URL path.

```text
                                       http://ai.ctc-arch.local:80
                                                   │
                                                   ▼
                                         ┌───────────────────┐
                                         │   Caddy (Port 80) │
                                         └─────────┬─────────┘
                                                   │
                   ┌───────────────────────────────┼───────────────────────────────┐
                   │ Path: /admin/                 │ Path: /admin-api/*            │ Default (/*)
                   ▼                               ▼                               ▼
       ┌───────────────────────┐       ┌───────────────────────┐       ┌───────────────────────┐
       │ ctc-admin-dashboard   │       │ ctc-admin-api:5000    │       │ open-webui:8080       │
       │ (Nginx / Static SPA)  │       │ (FastAPI Backend)     │       │ (Chat Web UI)         │
       └───────────────────────┘       └───────────────────────┘       └───────────────────────┘
```

### The Caddy Configuration: `Caddyfile`

```caddy
http://ai.ctc-arch.local {
	encode zstd gzip

	@dashboard path /admin/ /admin/assets/*
	handle @dashboard {
		header Cache-Control "no-store"
		uri strip_prefix /admin
		reverse_proxy admin-dashboard:80
	}

	handle_path /admin-api/* {
		reverse_proxy admin-api:5000
	}

	handle {
		reverse_proxy open-webui:8080
	}
}
```

### Critical Route Disambiguation: `/admin` vs `/admin/`
- **`/admin`** (No trailing slash): Handled by the fallback `handle` block $\rightarrow$ Routes to **Open WebUI's built-in Admin Panel** (managing users, models, and system settings).
- **`/admin/`** (With trailing slash): Handled by the `@dashboard` named matcher $\rightarrow$ Strips prefix and routes to the **CTC-ARCH React Admin Dashboard**.

---

## 14. Docker & Multi-Container Orchestration

### The 7 Microservices in `docker-compose.yml`

| Service Name | Container Name | Image / Build Context | Internal Port | Exposed Host Port | Purpose |
| :--- | :--- | :--- | :---: | :---: | :--- |
| `reverse-proxy` | `ctc-reverse-proxy` | `ctc-arch/caddy:local` | 80 | **80:80** | Single public HTTP ingress gateway |
| `open-webui` | `open-webui` | `ctc-arch/open-webui:0.11.0` | 8080 | None (Private) | User chat interface & authentication master |
| `admin-api` | `ctc-admin-api` | `ctc-arch/admin-api:1.0` | 5000 | None (Private) | FastAPI administrative analytics backend |
| `admin-dashboard`| `ctc-admin-dashboard` | `ctc-arch/admin-dashboard:1.0` | 80 | None (Private) | Nginx serving React SPA static bundle |
| `postgres` | `ctc-postgres` | `postgres@sha256:e3841145...` | 5432 | None (Private) | LiteLLM relational spend database |
| `litellm` | `litellm` | `ghcr.io/berriai/litellm@sha256:...`| 4000 | None (Private) | LLM proxy, token counter, and spend logger |
| `ai-router` | `ctc-ai-router` | `ctc-arch/ai-router:1.0` | 8000 | None (Private) | Custom prompt classifier & fallback router |

### Compose Concepts Explained

- **`depends_on` with `condition: service_healthy`**: Containers do not just start simultaneously; each service waits until its dependencies pass their internal health check. For instance, `litellm` waits for `postgres` to be healthy, `ai-router` waits for `litellm`, and `open-webui` waits for `ai-router`.
- **`volumes`**:
  - `open-webui` (External Named Volume): Persists `/app/backend/data` (SQLite DB and vector embeddings).
  - `litellm_postgres_data` (Named Volume): Persists `/var/lib/postgresql/data`.
  - `./Caddyfile:/etc/caddy/Caddyfile:ro` (Read-only Bind Mount): Mounts proxy configuration.
  - `./.openwebui_secret_key:...:ro` (Read-only Bind Mount): Mounts session secret.

### `docker compose up -d` vs `docker compose up -d --build`
- **`docker compose up -d`**: Starts the container stack in detached (background) mode using existing, previously built images.
- **`docker compose up -d --build`**: Forces Docker to check Dockerfiles, recompile code (e.g., Python scripts or React assets), build fresh container images, and then start the updated containers.

---

## 15. Security Architecture & Threat Defense

### Security Checklist & Defense Controls

```text
[FIREWALL / NETWORK BOUNDARY]
Only Port 80 (Caddy) is exposed to the host / LAN
   ├── PostgreSQL (5432) ──► PRIVATE COMPOSE NETWORK ONLY
   ├── LiteLLM (4000)    ──► PRIVATE COMPOSE NETWORK ONLY
   ├── AI Router (8000)  ──► PRIVATE COMPOSE NETWORK ONLY
   ├── Admin API (5000)  ──► PRIVATE COMPOSE NETWORK ONLY
   └── Ollama (11434)    ──► HOST LOOPBACK ONLY (127.0.0.1)
```

1. **Host Port Lockdown**: Only Caddy binds to a host port (`80:80`). PostgreSQL, LiteLLM, AI Router, Admin API, and Dashboard containers have no host port mappings. They communicate strictly over Docker's internal virtual bridge network.
2. **Strict Server-Side RBAC**: Normal employees cannot view analytics. The React dashboard hides the link, but more importantly, `auth.py` in the Admin API verifies the caller's session token directly with Open WebUI and returns `HTTP 403 Forbidden` if role is not `admin`.
3. **No Prompt Body Storage**: LiteLLM spend logs set `store_prompts_in_spend_logs: false`. AI Router logs do not include prompt text. Confidential company blueprints and questions are never persisted in analytics tables or logs.
4. **Secret Isolation**: Database passwords and API keys are stored in a `.env` file excluded by `.gitignore`. The Open WebUI signing key is stored in an uncommitted file `.openwebui_secret_key`.
5. **Disabled Public Registration**: `ENABLE_SIGNUP: "false"` prevents unauthorized external users from creating accounts.
6. **Credential Rotation Script**: `scripts/rotate-development-credentials.ps1` generates cryptographically secure 256-bit passwords, executes `ALTER ROLE` on PostgreSQL, updates Open WebUI's internal SQLite database, stages new environment files, and recreates dependent containers atomically with automatic rollback on failure.

---

## 16. Backup, Restoration & Disaster Recovery

### What is Backed Up?
Script `scripts/backup/Backup-CTCArch.ps1` creates a point-in-time snapshot containing:

```text
backups/YYYY-MM-DD_HHMMSS/
├── manifest.json                  # SHA-256 hashes, file sizes, record counts
├── postgres/litellm.dump          # Binary pg_dump custom archive of LiteLLM DB
├── openwebui/
│   ├── webui.db                   # Online SQLite snapshot of Open WebUI DB
│   ├── vector_db/chroma.sqlite3   # Online SQLite snapshot of Chroma vector store
│   └── openwebui-files.tar.gz     # Tarball of uploaded documents and avatar assets
└── config/
    ├── .env                       # Environment secrets
    ├── .openwebui_secret_key      # Session signing secret
    ├── docker-compose.yml         # Container configuration
    ├── Caddyfile                  # Proxy configuration
    ├── litellm/config.yaml        # LiteLLM configuration
    └── platform-source.tar.gz     # Clean repository source code
```

### Non-Destructive Restore Drill: `Test-CTCArchRestore.ps1`
- **Why is it special?** A backup is useless unless proven restorable. This script tests restoration **without touching live production databases**.
- **How it works**:
  1. Verifies SHA-256 hashes of all backup files against `manifest.json`.
  2. Creates a temporary scratch Docker volume (`ctc-stage2-restore-webui-*`) and restores Open WebUI SQLite data into it.
  3. Runs `PRAGMA integrity_check` on the restored SQLite database and validates user/chat counts.
  4. Starts an isolated temporary PostgreSQL container (`ctc-stage2-restore-pg-*`) and restores `litellm.dump` using `pg_restore`.
  5. Validates spend log row counts against the manifest.
  6. Automatically destroys all temporary scratch containers and volumes upon completion.

### Startup Automation: `Start-CTCArch.ps1`
Executed automatically on Windows logon via Scheduled Task `CTC-ARCH Platform Startup`:
1. Checks if Docker Desktop is running (starts it if stopped).
2. Checks if Ollama is running (`http://127.0.0.1:11434/api/version`) (starts `ollama serve` if stopped).
3. Verifies that required models (`qwen2.5:0.5b` and `qwen2.5:1.5b`) exist locally (never downloads models unexpectedly).
4. Executes `docker compose up -d`.
5. Polls all 7 services until their Docker healthchecks report `healthy`.
6. Issues an HTTP probe to `http://127.0.0.1/health` with `Host: ai.ctc-arch.local`.

---

## 17. Testing Strategy Across the Platform

```text
┌────────────────────────────────────────────────────────────────────────┐
│                        TESTING PYRAMID                                 │
├────────────────────────────────────────────────────────────────────────┤
│  Browser E2E Smoke Tests: scripts/browser-smoke.mjs                   │
│  (CDP WebSocket automation, HttpOnly cookie simulation, DOM checks)    │
├────────────────────────────────────────────────────────────────────────┤
│  Live Integration Tests: scripts/test-ai-router.ps1                    │
│  (Real requests through Router -> LiteLLM -> Ollama + Real Fallback)   │
├────────────────────────────────────────────────────────────────────────┤
│  Backend & Frontend Unit Tests:                                        │
│  • ai-router/tests/ (Rule regex, length heuristic, MockTransport fallback)│
│  • admin-api/tests/ (FastAPI TestClient RBAC, SQL aggregation joins)   │
│  • admin-dashboard/tests/ (Dynamic model array transformations)        │
└────────────────────────────────────────────────────────────────────────┘
```

### 1. Router Tests (`ai-router/tests/`)
- `test_routing.py`: Tests prompt classification against each rule category and validates the $100$-word threshold.
- `test_fallback.py`: Uses `httpx.MockTransport` to simulate a primary model HTTP 503 failure and asserts that the executor automatically falls back to the secondary model and returns `fallback_used: True`.

### 2. Admin API Tests (`admin-api/tests/`)
- `test_model_usage.py`:
  - Validates RBAC: Normal employees receive `HTTP 403`, while admins receive `HTTP 200`.
  - Validates zero-usage users: Employees with no usage are returned with $0$ tokens.
  - Validates fallback accounting: Ensures failed primary attempts are ignored and only successful fallback requests are counted.

### 3. Frontend Unit Tests (`admin-dashboard/tests/`)
- `modelUsage.test.js`: Uses Node.js native test runner to prove that newly discovered model names dynamically produce table columns and chart datasets without code modifications.

### 4. End-to-End Live Validation (`scripts/test-ai-router.ps1`)
Executes 5 real prompts inside the running Docker container through `ctc-ai-router` $\rightarrow$ `litellm` $\rightarrow$ `ollama`, followed by an intentional fallback test using an unavailable model alias.

---

## 18. What We Built vs Existing Tools (Crucial for Soutenance)

```text
┌──────────────────────────────────────┬─────────────────────────────────────────────────────────────┐
│ Existing Open-Source Technologies    │ Custom Engineering & Software We Built                     │
├──────────────────────────────────────┼─────────────────────────────────────────────────────────────┤
│ Open WebUI (Upstream v0.11.0)        │ • Custom Svelte navigation patch (UserMenu.svelte)          │
│ LiteLLM Proxy Gateway                │ • Custom AI Router microservice (FastAPI, Python 3.12)      │
│ PostgreSQL Database                  │ • Domain-specific regex classification engine               │
│ Ollama Inference Engine              │ • Two-tier fallback & retry orchestration engine            │
│ Caddy Web Server                     │ • Custom Admin API microservice (FastAPI, psycopg2)         │
│ Docker & Docker Compose              │ • Dynamic Model Analytics aggregation algorithms            │
│                                      │ • Custom React 19 Admin Dashboard (Vite, Recharts)          │
│                                      │ • End-to-end user identity propagation architecture         │
│                                      │ • Atomic automated backup engine with manifest hashing      │
│                                      │ • Non-destructive containerized restore validation drill    │
│                                      │ • Zero-downtime cryptographic credential rotation script    │
│                                      │ • Host startup, Ollama auto-launch & healthcheck verifier   │
│                                      │ • Multi-tier automated testing suite (Unit, Mock, E2E)      │
└──────────────────────────────────────┴─────────────────────────────────────────────────────────────┘
```

---

## 19. 30 Master Soutenance Questions & High-Scoring Answers

### Level 1: Foundations & Architecture
1. **Q: What is Open WebUI and what is its role in this system?**  
   *A:* Open WebUI is our user-facing chat portal and authentication authority. It authenticates employees, maintains conversation history, and injects user identity headers (`X-OpenWebUI-User-Id`) into outgoing model requests.
2. **Q: What is LiteLLM and why do we use it?**  
   *A:* LiteLLM is an API gateway that translates standard OpenAI-format requests into any LLM backend (Ollama, Anthropic, OpenAI). It calculates token usage, calculates financial costs, and persists transactional records into PostgreSQL.
3. **Q: Why do we have both an AI Router and LiteLLM?**  
   *A:* They have distinct responsibilities: the AI Router is a **decision brain** that classifies prompts and selects model tiers; LiteLLM is an **execution and metering engine** that communicates with model backends and records token spend.
4. **Q: Why did you place the AI Router *in front* of LiteLLM instead of *behind* it?**  
   *A:* Open WebUI only requests a single model: `ctc-arch-auto`. The router must intercept this request first to inspect the prompt, classify it, and replace `ctc-arch-auto` with a concrete alias (like `ctc-qwen-strong`) before LiteLLM executes it.
5. **Q: Why is PostgreSQL used in this platform?**  
   *A:* PostgreSQL stores LiteLLM's structured transactional spend logs (`"LiteLLM_SpendLogs"`). It enables fast relational grouping, token aggregations, and cost analytics by user and model.
6. **Q: What is the purpose of Caddy in this stack?**  
   *A:* Caddy acts as our unified reverse proxy. It serves the entire platform over a single hostname (`ai.ctc-arch.local`) on port 80, routes paths (`/`, `/admin/`, `/admin-api/`), and keeps all other microservices isolated on a private Docker network.
7. **Q: Why use Docker Compose instead of installing services directly on the host OS?**  
   *A:* Docker Compose guarantees reproducibility, isolates dependencies (Node 22, Python 3.12, Postgres 16), ensures private network isolation, and allows the entire 7-service stack to start deterministically with health check synchronization.

### Level 2: Router Intelligence, Fallback & Identity
8. **Q: How does the AI Router classify user prompts?**  
   *A:* It uses compiled regular expressions categorized into 5 domain areas (Coding, Document, Analysis, Reasoning, Writing). If no specialized pattern matches, it defaults to General.
9. **Q: What secondary heuristics does the router apply?**  
   *A:* 1) A prompt length heuristic: any General or Writing prompt with $\ge 100$ words is upgraded to the strong model. 2) A detail heuristic: any Writing prompt requesting "comprehensive" or "in-depth" output is upgraded to the strong model.
10. **Q: What happens if the selected strong model crashes or times out?**  
    *A:* The router's `LiteLLMExecutor` catches the upstream error or retryable HTTP status code, logs `routing_attempt_failed`, and automatically attempts the request against the fallback small model. Only if both fail does it return HTTP 502.
11. **Q: What HTTP status codes are considered retryable by the router?**  
    *A:* Status codes 400 (unknown/unavailable model alias in LiteLLM), 404, 408, 409, 429, 500, 502, 503, and 504. Authentication errors (401/403) and validation errors (422) are never retried.
12. **Q: How does user identity travel from the browser to PostgreSQL?**  
    *A:* Open WebUI extracts the user UUID from the session token and sends `X-OpenWebUI-User-Id`. The AI Router forwards this header to LiteLLM. LiteLLM maps the header into its PostgreSQL `metadata` column as `user_api_key_user_id`.
13. **Q: How do you prevent employees from bypassing the AI Router?**  
    *A:* We disabled direct Ollama access in Open WebUI's database, removed direct port bindings for Ollama and LiteLLM, and configured Open WebUI's model access permissions so employees can only select `ctc-arch-auto`.
14. **Q: How does streaming work with the router's fallback mechanism?**  
    *A:* Fallback is supported right up until the upstream response headers arrive. Once streaming begins and tokens reach the client, fallback is disabled because half-streamed answers cannot be seamlessly rewritten.

### Level 3: Admin Analytics & Security
15. **Q: How does the Admin API authenticate administrative requests?**  
    *A:* It extracts the caller's JWT token and makes a server-to-server request to Open WebUI's `/api/v1/auths/` endpoint. If Open WebUI returns `role: "admin"`, access is granted; otherwise, it returns HTTP 403 Forbidden.
16. **Q: How are fallback requests counted in analytics?**  
    *A:* The SQL query filters by `status = 'success'`. If a request failed on `ctc-qwen-strong` and succeeded on `ctc-qwen-small`, it is counted exactly once under `ctc-qwen-small`.
17. **Q: How does the platform handle employees who have registered but never used AI?**  
    *A:* The Admin API performs an outer join between all Open WebUI users and PostgreSQL spend logs. Zero-usage employees are returned with $0$ requests and $0$ tokens.
18. **Q: Are employee prompts and AI answers stored in PostgreSQL?**  
    *A:* No. `store_prompts_in_spend_logs: false` is configured in LiteLLM, and the AI Router never logs prompt content. Only token numbers, model names, user IDs, and timestamps are persisted for governance.
19. **Q: How does the React dashboard support new models dynamically?**  
    *A:* The React application parses whatever model names are returned by the API array (`modelNames(models)`). It dynamically generates table headers and chart bars without hardcoded model strings.
20. **Q: How do you protect against secret leaks during credential rotation?**  
    *A:* Our PowerShell rotation script generates random 256-bit cryptographic tokens in memory, updates PostgreSQL via `psql` and Open WebUI via Python/SQLite, stages the `.env` file, and recreates containers without printing secret values to terminal output.

### Level 4: DevOps, Backup & Operational Resilience
21. **Q: What is the difference between your backup script and your restore validation drill?**  
    *A:* The backup script extracts live data (`pg_dump`, online SQLite snapshots, configs). The restore drill creates isolated temporary scratch containers and scratch volumes, restores the backup into them, validates PRAGMA integrity and row counts, and cleans up without touching production databases.
22. **Q: Why use `pg_dump` instead of copying PostgreSQL data directory files?**  
    *A:* Copying raw database files while PostgreSQL is running causes corrupted, inconsistent table files. `pg_dump` creates a consistent, ACID-compliant logical snapshot.
23. **Q: How does the system handle platform restarts upon server reboot?**  
    *A:* A Windows Scheduled Task triggers `Start-CTCArch.ps1`, which launches Docker Desktop, starts `ollama serve`, checks that local models exist, runs `docker compose up -d`, and verifies container healthchecks.
24. **Q: What happens if the PostgreSQL container crashes?**  
    *A:* LiteLLM becomes unhealthy and returns errors. The AI Router catches these errors, Open WebUI displays an error message, and Docker's `restart: unless-stopped` policy automatically restarts the PostgreSQL container.
25. **Q: Why are Ollama models excluded from daily backup archives?**  
    *A:* LLM model weights are static, multi-gigabyte open-source binaries, not company records. Backing them up daily would waste disk space. The startup script verifies that required models are present.

### Level 5: Advanced AI Engineering & Future Evolution
26. **Q: What are the primary technical limitations of a keyword/regex-based router?**  
    *A:* It lacks semantic understanding of synonyms, multilingual prompts (e.g., French or Arabic), and complex prompts with multiple conflicting instructions.
27. **Q: How would you improve the AI Router using Machine Learning in Phase 2?**  
    *A:* By implementing a lightweight embedding classifier: compute text embeddings of the user prompt using a fast, small model (like `all-MiniLM-L6-v2` or `bge-small`), compare cosine similarity against CTC-ARCH task centroids, or train a small logistic regression classifier on historical labeled prompts.
28. **Q: What changes when commercial cloud models (GPT-4o, Claude 3.5 Sonnet) are added?**  
    *A:* No changes are needed in Open WebUI or the React Dashboard. We only add the commercial model and API key into `litellm/config.yaml` and map it to a tier in `ai-router/router/config.py`.
29. **Q: What data privacy risks arise when transitioning from local Ollama to commercial cloud APIs?**  
    *A:* Prompts containing proprietary architectural blueprints or financial tender estimations leave the company perimeter. Mitigation requires enterprise zero-data-retention (ZDR) agreements with cloud providers or anonymizing sensitive entities before routing.
30. **Q: If you could redesign one architectural component of this platform, what would it be?**  
    *A:* Replacing Windows-dependent host startup scripts with a native Linux host (Ubuntu Server with systemd and Docker daemon running as a native service), enabling true headless pre-login recovery and native NVIDIA GPU container passthrough.

---

## 20. Structured Step-by-Step Learning & Defense Preparation Plan

```text
┌──────────────┐     ┌──────────────┐     ┌──────────────┐     ┌──────────────┐
│    DAY 1     │────►│    DAY 2     │────►│    DAY 3     │────►│    DAY 4     │
│ Architecture │     │  Open WebUI  │     │   AI Router  │     │   LiteLLM &  │
│   & Docker   │     │  & Identity  │     │  & Fallback  │     │  PostgreSQL  │
└──────────────┘     └──────────────┘     └──────────────┘     └──────────────┘
                                                                      │
┌──────────────┐     ┌──────────────┐     ┌──────────────┐            │
│    DAY 7     │◄────│    DAY 6     │◄────│    DAY 5     │◄───────────┘
│ Mock Defense │     │ Backups, DR  │     │ Admin API &  │
│  & 30 Q&A    │     │  & Security  │     │ React UI     │
└──────────────┘     └──────────────┘     └──────────────┘
```

### Day 1: The Big Picture & Container Infrastructure
- **Files to read**: `docker-compose.yml`, `Caddyfile`, `README.md`.
- **Core Concepts**: Service dependencies, health checks, port isolation, path routing (`/` vs `/admin/` vs `/admin-api/`).
- **Self-Test Question**: *Why are PostgreSQL and LiteLLM not exposed on host ports?*

### Day 2: Open WebUI & Identity Propagation
- **Files to read**: `openwebui-custom/Dockerfile`, `openwebui-custom/patches/admin-dashboard-nav.patch`, `scripts/remove-openwebui-external-openai.ps1`.
- **Core Concepts**: User authentication, JWT cookies, role management (`admin` vs `user`), model restrictions to `ctc-arch-auto`.
- **Self-Test Question**: *How does the patch add the Admin Dashboard link without breaking future Open WebUI updates?*

### Day 3: Custom AI Router & Fallback Mechanics
- **Files to read**: `ai-router/router/classifier.py`, `ai-router/router/rules.py`, `ai-router/router/service.py`, `ai-router/router/executor.py`, `ai-router/router/main.py`.
- **Core Concepts**: Regex categorization, prompt length threshold ($100$ words), 2-attempt execution loop, streaming chunks, retryable HTTP codes.
- **Self-Test Question**: *What happens when an employee sends a 120-word greeting? Which model is chosen and why?*

### Day 4: LiteLLM, Spend Logging & PostgreSQL
- **Files to read**: `litellm/config.yaml`, `admin-api/database.py`.
- **Core Concepts**: Model aliases, `user_header_mappings`, `"LiteLLM_SpendLogs"` schema, SQL aggregation queries.
- **Self-Test Question**: *Why do we separate the Router from LiteLLM? What does LiteLLM do that the router does not?*

### Day 5: Admin API & React Dashboard
- **Files to read**: `admin-api/auth.py`, `admin-api/analytics.py`, `admin-dashboard/src/App.jsx`, `admin-dashboard/src/modelUsage.js`.
- **Core Concepts**: Server-side RBAC token verification, outer joins for zero-usage employees, dynamic model discovery, Recharts visualization.
- **Self-Test Question**: *How does the frontend display a newly added model without changing React code?*

### Day 6: DevOps, Security, Backups & Recovery
- **Files to read**: `scripts/backup/Backup-CTCArch.ps1`, `scripts/backup/Test-CTCArchRestore.ps1`, `scripts/startup/Start-CTCArch.ps1`, `scripts/rotate-development-credentials.ps1`.
- **Core Concepts**: Atomic backups, manifest SHA-256 validation, non-destructive restore drill, credential rotation with automatic rollback.
- **Self-Test Question**: *Why can our restore test run safely while production is active?*

### Day 7: Full Mock Defense & Question Rehearsal
- **Activity**: Stand in front of a whiteboard or mirror. Draw the entire platform architecture diagram from memory.
- **Review**: Answer all 30 soutenance questions in Section 19 out loud until explanations are fluid, concise, and technically rigorous.

---

### Summary Checklist for Soutenance Day
- [ ] You can draw the complete architecture diagram from memory in under 60 seconds.
- [ ] You can clearly explain the separation between **AI Router** (decision brain) and **LiteLLM** (execution/spend gateway).
- [ ] You can trace a request from the browser down to Ollama and back to the database.
- [ ] You can list all custom engineering achievements vs open-source components.
- [ ] You can explain how server-side RBAC prevents non-admin employees from viewing corporate analytics.
- [ ] You can discuss the limitations of rule-based routing and outline an embedding-based ML future roadmap.
