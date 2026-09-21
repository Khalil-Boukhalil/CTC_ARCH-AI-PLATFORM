# CTC ARCH AI Platform

An internal multi-model AI platform for CTC ARCH. It gives employees secure,
governed access to AI models through one workspace, with benchmark-driven model
routing, Office document and image workflows, per-employee cost controls and
company-level administration.

> **Status:** pre-pilot. Security hardening and backup/restore validation are
> complete; deployment to the dedicated company host and the controlled employee
> pilot have not started yet. See [Deployment status](#deployment-status).

## Contents

- [Main features](#main-features)
- [Architecture](#architecture)
- [AI Router V2](#ai-router-v2)
- [Artifact workflows](#artifact-workflows)
- [Cost governance](#cost-governance)
- [Security](#security)
- [Backup and recovery](#backup-and-recovery)
- [Testing](#testing)
- [Deployment status](#deployment-status)
- [Technology stack](#technology-stack)
- [Repository and branches](#repository-and-branches)
- [Security notice](#security-notice)
- [Documentation](#documentation)

## Main features

| Area | Capabilities |
|---|---|
| Workspace | Multi-user authenticated AI workspace (customised Open WebUI); one employee-facing model entry, `CTC-ARCH Auto`; shared collaboration projects |
| Models | Multi-model access through LiteLLM (OpenAI direct; Anthropic Claude, Google Gemini and Qwen via OpenRouter) |
| Routing | Benchmark-driven AI Router V2 with automatic model selection and one fallback attempt per request |
| Documents | DOCX, XLSX and PPTX generation and editing, with new versions on every edit |
| Images | Image generation and editing; HEIC/HEIF and other mobile photos normalised before editing |
| Continuity | Artifact Continuity: natural follow-up edits apply to the latest work product |
| Ownership | Server-side user and file ownership isolation; model/work-product attribution on every result |
| Costs | Actual API cost tracking; per-employee, per-model, per-provider and per-work-type analytics |
| Budgets | Company and per-employee monthly budgets, warning thresholds, automatic blocking of paid requests, protection against concurrent overspend |
| Administration | Administrative cost dashboard, budget audit log, usage and collaboration analytics |
| Platform security | Authenticated service-to-service calls, trusted identity propagation, request sanitisation, internal network isolation |
| Operations | Automated backups with checksums, encrypted secret escrow, validated isolated restore, recorded update/rollback workflow, Docker Compose deployment |

## Architecture

```mermaid
flowchart LR
    E[Employee browser] -->|HTTPS| C[Caddy reverse proxy]
    C --> W[Open WebUI<br/>customised]
    C --> D[Admin Dashboard<br/>React]
    C --> A[Admin API<br/>FastAPI]
    W --> S[Artifact Service<br/>DOCX / XLSX / PPTX]
    W --> R
    S --> R[AI Router<br/>budget enforcement<br/>+ Router V2]
    R --> L[LiteLLM gateway]
    L --> P[(AI providers)]
    L --> PG[(PostgreSQL)]
    R --> PG
    A --> PG
    A --> RD[(Redis)]
    A --> W
    J[Collaboration worker] --> R
```

Request path for a paid AI call:

1. The employee signs in to Open WebUI through Caddy.
2. Open WebUI (or the Artifact Service, for Office files) calls the AI Router with an
   internal service credential and the authenticated employee identity.
3. The AI Router checks the company and employee budgets, then Router V2 selects the
   model for chat requests (images and Office planning use dedicated configured models).
4. LiteLLM calls the provider and records the actual cost against the employee.

| Component | Responsibility |
|---|---|
| Caddy | Single entry point; TLS termination; routes `/`, `/admin/`, `/admin-api/` |
| Open WebUI | Authentication, chats, files, image workflows, Artifact Continuity (CTC patches on a pinned upstream release) |
| Artifact Service | Validated Office file specifications and safe edit plans rendered with python-docx, openpyxl and python-pptx |
| AI Router | Service authentication, budget admission, Router V2 decisions, fallback, sanitised upstream calls |
| LiteLLM | Provider gateway, model aliases, spend logging |
| Admin API | Usage and cost analytics, budget configuration, audit log, collaboration backend |
| Admin Dashboard | Administrator console, including **AI Costs & Limits** |
| PostgreSQL | LiteLLM spend history, collaboration data, budgets and audit records |
| Redis | Transient collaboration presence and real-time messaging |

Internal services communicate on a private Docker network. Only the reverse proxy
publishes host ports (HTTP for redirect, HTTPS); PostgreSQL, Redis, LiteLLM, the AI
Router, the Admin API, the Artifact Service and Open WebUI are not reachable directly
from the LAN.

## AI Router V2

Employees do not choose a model. The router classifies each request and chooses the
model with the best measured fit:

- **Task category**: a deterministic classifier aligned with the benchmark categories
  (general, professional writing, construction, estimating/QS, architecture and design,
  document analysis, Excel/data, vision, complex reasoning, coding/automation).
- **Complexity**: the Complexity Engine V2 scores reasoning, constraints, context,
  artifacts, computation, task depth, risk and judgment into four difficulty classes.
- **Evidence-based selection**: candidates are scored from benchmark evidence for the
  category and difficulty (quality, reliability, suitability, cost efficiency, latency
  efficiency), with a quality gate and difficulty-dependent weights, so simple
  requests favour fast, economical models and difficult ones favour quality.
- **Fallback**: if the selected model fails with a retryable error, the next-best
  eligible model is tried once. The model that actually answered is shown to the
  employee and recorded for analytics.

The evidence comes from the CTC ARCH model benchmark: **50 synthetic cases × 8 model
configurations = 400 canonical observations** (`benchmarks/`,
`ai-router/router/data/model_evidence_v1.json`).

Measured difficulty-classification results, as documented in
[docs/intelligent-routing-v2.md](docs/intelligent-routing-v2.md):

| Metric | Router V1 | Router V2 |
|---|---|---|
| Difficulty accuracy, 50 benchmark cases | 52.0% | 64.0% |
| Leave-one-out cross-validated accuracy | — | 58.0% |
| Held-out CTC set (20 cases), exact | 40.0% | 60.0% |
| Held-out CTC set, within one class | 70% | 95% |

The documented 70% exact-accuracy target was not reached; residual errors are mostly
one class too high, which routes to a stronger model rather than a weaker one. V2 is
selected with `INTELLIGENT_ROUTING_VERSION=v2` and is the configured production profile.
Budget enforcement only allows or blocks a decision; it never changes Router V2 scoring.

## Artifact workflows

### Documents

Explicit requests such as *"Create an Excel BOQ from this information"* produce a real
`.docx`, `.xlsx` or `.pptx` attached to the reply. A specialist model returns a
structured specification that is strictly validated (unknown fields rejected, formula
whitelist, size limits) and then rendered by the Artifact Service; model output is never
executed as code. Edits (*"Increase all rates by 5%"*) are applied as validated operations
on the existing file and saved as a new version (`_v2`, `_v3`, …). The original is kept.

### Images

- Generation through the configured image model.
- Editing of generated or uploaded images, saved as a new version.
- Mobile photos (HEIC/HEIF, WebP, EXIF-rotated images) are normalised to a
  provider-compatible format before editing.

### Artifact Continuity

Employees can keep working on the latest result in natural language:

> "Remove section 2.2 as well."
>
> "Make the image more realistic."

The platform resolves the active work product from the conversation (explicit file
name, current attachment, latest generated or uploaded file) and applies the change to
that file. Resolution only considers files owned by the requesting employee; references
to other users' files are ignored. Each edited result records its source file, version,
chat and the model that produced it.

## Cost governance

- **Source of truth:** the actual cost LiteLLM records for each successful provider
  call. Costs are not estimated from message length.
- **Budgets:** a company monthly budget and per-employee monthly budgets (individual or
  company default), plus a company-wide pause and per-employee paid-access switch.
- **Warning threshold:** configurable (default 80%). Status is shown as text —
  Normal, Warning, Blocked, No limit, Paid AI off.
- **Hard enforcement:** budgets are checked server-side before every paid provider
  call: chat (including fallback), image generation, image editing and Office planning.
  A blocked employee sees a clear message; no provider call is made.
- **Concurrency:** budget admission is serialised and reserves a small hold for requests
  still in flight, so simultaneous requests cannot all spend the same remaining balance.
  The last request admitted before a limit can exceed it by at most its own cost.
- **Periods:** calendar months (UTC by default). A new month starts a new budget period;
  history is never deleted.
- **Analytics:** spend by employee, model, provider and work type; daily trend; 12-month
  history; blocked requests with reasons.
- **Audit:** every administrative budget change records the administrator, action,
  target, previous value, new value and time.

Details: [docs/cost-budgets-v1.md](docs/cost-budgets-v1.md).

## Security

CTC platform SUPERADMIN privileges are separate from Open WebUI's native admin
role and are keyed by stable authenticated user UUIDs. No password or bypass is
stored in the repository. See [docs/superadmin.md](docs/superadmin.md) for secure
initialization and recovery on a cloned host.

The reverse proxy binds to localhost by default. SUPERADMIN can request LAN
exposure from the System page, but a privileged container is never used: an
administrator performs a one-time installation of the protected, fixed-function
Windows LAN controller documented in [docs/lan-access.md](docs/lan-access.md).
After installation, dashboard enable/disable requests apply automatically.

Employees also have a dedicated asynchronous Video Generation workspace backed
by a narrowly scoped server-side adapter for OpenRouter's video API because the
pinned LiteLLM release does not implement OpenRouter async video. Model tiers,
supported options, pricing estimates,
polling, retention and operational limits are documented in
[docs/video-generation.md](docs/video-generation.md).

- **Authenticated users:** every workspace and API action requires an Open WebUI
  session; self-signup is disabled.
- **Ownership:** chats, uploads, generated artifacts and edits are enforced server-side
  per user; file identifiers cannot be used to reach another user's data.
- **Admin authorization:** administrator APIs verify the live administrator role on the
  server for every request.
- **Service authentication:** internal services authenticate to the AI Router with a
  dedicated internal credential; the LiteLLM credential is held only by the router and
  LiteLLM.
- **Trusted identity propagation:** employee identity is derived from the authenticated
  session, not from client-supplied headers or request fields.
- **Request sanitisation:** gateway control fields are removed before requests reach the
  provider gateway.
- **Network isolation:** internal services are reachable only on the private Docker
  network.
- **Secrets:** kept outside source control; not included in routine backups.

The protections are covered by automated tests, including a disposable end-to-end
attack suite. Summary: [docs/security-hardening.md](docs/security-hardening.md).

## Backup and recovery

- Nightly automated backup (Windows Task Scheduler) with a retention of 14 backups.
- PostgreSQL (spend history, collaboration, budgets, audit) as a consistent dump.
- Open WebUI database snapshot and all uploaded/generated files, with a per-file
  SHA-256 inventory; collaboration files; reverse-proxy TLS state; platform configuration.
- A manifest with checksums and record counts for every backup.
- Service secrets excluded from routine backups and kept in a passphrase-encrypted
  escrow bundle (AES-256-GCM).
- A restore drill that restores a backup into isolated, temporary resources, starts the
  restored application, and verifies through its APIs that every chat and file is
  readable by its owner with matching checksums, that ownership is preserved, and that
  spend, budget and audit data match the backup.

The restore drill has been run successfully against the current backups. Procedures:
[docs/operations-recovery.md](docs/operations-recovery.md).

## Testing

Latest verified results on `experiment/artifact-generation-v1`:

| Suite | Result |
|---|---|
| AI Router (includes Router V2 regression) | 153 passed |
| Admin API | 87 passed |
| Artifact Service | 81 passed |
| Open WebUI continuity and image modules | 65 passed |
| Admin Dashboard | 6 passed |
| Disposable end-to-end stack | 117 / 117 checks |

Coverage includes Router V2 regression, budget enforcement (including concurrency and
month rollover, against a disposable PostgreSQL), cost attribution, admin authorization,
service authentication, user and file isolation, identity forging, DOCX/XLSX/PPTX
generation and editing, image generation and editing, HEIC normalisation, Artifact
Continuity, and backup/restore validation. Provider calls are mocked or replaced by a
recording fake; the automated suites make no paid API calls.

These are automated and pre-pilot results; the platform has not yet been validated by
employees in production use.

```powershell
cd ai-router;          py -3.12 -m pytest -q
cd admin-api;          py -3.12 -m pytest -q tests
cd artifact-service;   .venv\Scripts\python -m pytest -q
py -3.12 -m pytest -q openwebui-custom/tests
cd admin-dashboard;    npm test
.\scripts\security\e2e\Run-SecurityE2E.ps1        # disposable stack, no provider keys
.\scripts\backup\Test-CTCArchRestore.ps1 -BackupPath <backup folder>
```

The 15 PostgreSQL-backed router budget tests (included in the 153) and the database-backed
Admin API tests run only when `BUDGET_TEST_DATABASE_URL` points at a disposable
database; otherwise they are skipped (see [docs/cost-budgets-v1.md](docs/cost-budgets-v1.md)).

## Deployment status

| Current | Next |
|---|---|
| Local Docker Compose deployment working | Deployment to a dedicated CTC ARCH company host |
| LAN access validated on the development host | Company internal DNS name |
| Backup and isolated restore validated | Trusted HTTPS for all employee devices |
| Production security hardening completed | Controlled employee pilot |
| Update and rollback workflow tested | Pilot feedback and fixes |
| | Stable production release |

The company-host procedure, requirements and open decisions are in
[docs/company-host-deployment.md](docs/company-host-deployment.md).

## Technology stack

| Layer | Technology |
|---|---|
| Workspace | Open WebUI 0.11.0 (pinned upstream, CTC patches and modules) |
| Services | Python 3.12, FastAPI, Pydantic, httpx, asyncpg, psycopg2, Alembic |
| Documents | python-docx, openpyxl, python-pptx; Pillow and pillow-heif for images |
| AI gateway | LiteLLM (pinned image) |
| Data | PostgreSQL, Redis (pinned images) |
| Admin console | React 19, Vite, Recharts, served by Nginx |
| Edge | Caddy 2 |
| Runtime | Docker, Docker Compose |
| Operations | PowerShell scripts, Windows Task Scheduler |
| Tests | pytest, pytest-asyncio, Node test runner |

## Repository and branches

Active production-readiness work (cost governance, security hardening,
backup/restore validation, company-host preparation) lives on
**`experiment/artifact-generation-v1`**. These changes are **not merged into `main`**.

| Path | Contents |
|---|---|
| `ai-router/` | AI Router, Router V2, budget enforcement |
| `artifact-service/` | Office artifact generation and editing |
| `admin-api/` | Admin and collaboration API, database migrations |
| `admin-dashboard/` | Administrator console |
| `openwebui-custom/` | Open WebUI build, patches and CTC modules |
| `litellm/` | Model aliases and gateway configuration |
| `benchmarks/` | Model benchmark, scoring and routing evidence |
| `scripts/` | Backup, restore, startup, security and deployment tooling |
| `docs/` | Design, operations and deployment documentation |

## Security notice

- `.env`, the Open WebUI signing key and backups are git-ignored and must never be
  committed. `.env.example` contains placeholders only.
- API keys and other secrets must never be committed, pasted into issues or included
  in logs.
- Generate production secrets independently on the target host
  (`scripts/deployment/New-CTCArchEnvironment.ps1`); do not reuse development secrets.
- Deploy and operate the platform following the deployment and recovery documentation.
- The platform is intended for the company LAN and is not designed to be exposed to the
  public internet.

## Documentation

| Document | Topic |
|---|---|
| [docs/intelligent-routing-v2.md](docs/intelligent-routing-v2.md) | Router V2 design, calibration and results |
| [docs/intelligent-routing-v1.md](docs/intelligent-routing-v1.md) | Router V1 evidence-based routing |
| [benchmarks/README.md](benchmarks/README.md) | Model benchmark methodology |
| [docs/artifact-generation-v1.md](docs/artifact-generation-v1.md) | Office artifact generation and image path |
| [docs/cost-budgets-v1.md](docs/cost-budgets-v1.md) | Cost tracking, budgets, enforcement and audit |
| [docs/security-hardening.md](docs/security-hardening.md) | Security review, fixes and verification |
| [docs/operations-recovery.md](docs/operations-recovery.md) | Backups, secret escrow, restore drill, startup |
| [docs/company-host-deployment.md](docs/company-host-deployment.md) | Company host deployment, updates/rollback, LAN HTTPS options |
| [docs/internal-pilot-deployment.md](docs/internal-pilot-deployment.md) | Earlier internal pilot runbook (development host) |
| [docs/collaboration-v1.md](docs/collaboration-v1.md), [docs/collaboration-v2-v3.md](docs/collaboration-v2-v3.md) | Shared projects and collaboration |
| [docs/premium-ui-v2.md](docs/premium-ui-v2.md) | Workspace user interface |
| [openwebui-custom/README.md](openwebui-custom/README.md) | Open WebUI customisation and upgrade notes |
