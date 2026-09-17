# CTC ARCH Artifact Generation V1 (Word / Excel / PowerPoint) and image-path repair

## Status

Implemented on branch `experiment/artifact-generation-v1` (baseline: Router V2 commit `916b804`). Deployed locally on 2026-09-16 for testing (not merged). Implementation and automated tests used mocked content only; two authorized live calls were then made: one Excel estimate (GPT-5.6 Luna, 814 + 182 tokens, USD 0.0006) and one image (gpt-image-1.5, USD 0.137), both successful end to end.

Employees can now ask, in the normal chat, for a downloadable `.docx`, `.xlsx` or `.pptx` and receive a real Office file attached to the assistant message. Image generation, which had been failing on every attempt, is repaired.

## 1. Image generation: root cause and fix

Trace of the failing request (production Open WebUI database and container logs, 2026-09-16):

```
User "can you generate an image for paris"
→ Open WebUI middleware hook asks AI Router /v1/modality → image_generation   (OK)
→ Open WebUI native handler posts to AI Router /v1/images/generations        (OK, key valid)
→ AI Router substitutes IMAGE_MODEL=ctc-openai-image and proxies to LiteLLM  (OK)
→ LiteLLM: 400 "Invalid model name passed in model=ctc-openai-image"         ← ROOT CAUSE
→ Router relays 400 → Open WebUI status "An error occurred while generating an image"
→ chat continues; model narrates "[ERROR: Bad Request]"
```

`litellm/config.yaml` never contained the `ctc-openai-image` alias that `docker-compose.yml` configures as the router's `IMAGE_MODEL` (the git history shows the alias only ever existed in compose and the router). Fix: the alias is added to `litellm/config.yaml` (`openai/gpt-image-1.5`, key from `OPENAI_API_KEY`, `mode: image_generation`). Verified by starting a throwaway LiteLLM with the repaired file: `/v1/models` lists `ctc-openai-image` and `/model/info` reports mode `image_generation`. Applying it to production requires recreating the `litellm` container (config is a read-only bind mount); this was deliberately **not** done.

A second defect surfaced in the same trace: with intelligent routing enabled, the router's chat endpoint rejected any completion whose latest user text matched image wording with HTTP 400 `modality_error`. Open WebUI legitimately sends such completions: the narration call after native image generation, and background tasks (retrieval-query, title, tags generation) whose prompts embed the chat history. The log showed a retrieval-query task failing this way at 18:25:29 UTC. Fix: `IMAGE_PROMPTS_IN_CHAT=text` (default) routes those completions as text and records `modality_guard: image_prompt_routed_as_text` in the decision, preview and log; `IMAGE_PROMPTS_IN_CHAT=reject` restores the strict behaviour. The dedicated `/v1/images/generations` path is unchanged and the modality endpoint still reports `image_generation` to Open WebUI, so dispatch is unaffected.

Verified end to end with mocked provider content: Open WebUI (rebuilt image) → stub router → Open WebUI storage → `GET /api/v1/files/{id}/content` returned a PNG (70 bytes, `Content-Disposition: attachment; filename*=UTF-8''generated-image.png`), refused to another user and to anonymous clients.

## 2. Architecture

```
User request (Open WebUI chat, model ctc-arch-auto)
→ process_chat_payload hook (ctc-artifact-generation.patch)
   → image request?  → native image path (unchanged)
   → else artifact-service POST /v1/artifacts/intent   (explicit intent only)
      → artifact-service POST /v1/artifacts/generate
           → AI Router /v1/chat/completions (planning prompt + conversation, non-stream)
                → Router V2 selects the model; LiteLLM executes; usage/cost accounted
           → JSON extraction → schema validation (bounded repair loop, default 1 retry)
           → trusted renderer (python-docx / openpyxl / python-pptx) → bytes
      → Open WebUI upload_file_handler (owner = user, linked to chat + message)
      → "files" event → attachment card in the message
      → system context → the model's normal reply says the file is ready
→ Download: GET /api/v1/files/{id}/content (owner or admin only)
```

Responsibilities:

| Component | Owns | Does not do |
|---|---|---|
| Open WebUI module `ctc_artifacts.py` + patch | intent call, storage via upstream files API, chat linkage, UI events, narration context | rendering, model calls |
| `artifact-service` (new container) | intent detection, planning prompt, JSON/schema validation, rendering, filename choice, limits | storage, authentication of end users, model selection |
| AI Router (V1/V2) | model selection, fallback, LiteLLM execution, attribution, decision logs | anything artifact-specific |

Why a separate service: the router must stay a routing engine (the Router V2 brief forbids turning it into a file generator); Open WebUI is patched upstream code that should carry as little logic as possible; the Office libraries are heavy dependencies that belong in one container. The service is internal only (no published port), authenticated with the platform's internal key, and stateless.

## 3. Artifact intent

Explicit only. A creation verb (create, generate, make, build, produce, prepare, draft, write, export, turn, convert, need, want, save, download…) within 80 characters before an artifact noun (Excel/spreadsheet/workbook/xlsx; Word/document/docx; PowerPoint/pptx/slide deck, or "presentation/slides" only as the direct object of the verb), or a "as/into/in/to a <noun>" phrase. Questions and analysis requests ("how do I…", "analyze this spreadsheet", "review this Word document", "compare bids") never trigger generation. Tests cover 12 positive and 11 negative phrasings, including the real chat that motivated the feature ("generate a powerpoint slides for this project , 5 slides", "i need it as powerpoint").

## 4. Structured specification (model output contract)

The model returns one JSON object `{"spec": …}`; `artifact-service/app/schema.py` validates it with pydantic (`extra="forbid"`, discriminated unions):

- **docx**: `title`, `subtitle`, `author`, `blocks[]` of `heading(level 1–3)`, `paragraph(style normal|quote|emphasis)`, `bullets`, `numbered`, `table(headers, rows, caption)`, `page_break`.
- **xlsx**: `title`, `sheets[]` with `name`, `columns[](header, format general|integer|decimal|currency|percent|date|text, width)`, `rows[][]` of literals or `{"formula": …}`, `totals{header: sum|average|min|max|count}`, `freeze_header`, `as_table`.
- **pptx**: `title`, `slides[]` of `title`, `section`, `bullets(≤10 bullets, ≤220 chars each, notes)`, `table(≤12×8)`.

Limits (single place: `LIMITS`): 300 blocks, 500 table rows, 12 sheets × 2000 rows × 40 columns, 40 slides, 4000 characters per text, 600 KB of spec JSON, 15 MB rendered file. Rows must be rectangular; sheet names must be Excel-legal and unique; totals must reference existing columns.

Formulas are whitelisted, not evaluated: cell/range references, arithmetic, and `SUM AVERAGE MIN MAX COUNT ROUND IF ABS COUNTA PRODUCT`. External links, `HYPERLINK`, `WEBSERVICE`, `INDIRECT`, DDE-style `cmd|…` and sheet/book references are rejected by tests.

Trailing total rows supplied by the model inside `rows` are dropped when `totals` is declared, so the server-generated totals row is the only total (first live run: the model added a Grand Total row and `totals`, which double-counted; fixed with a regression test in `tests/test_live_regressions.py`).

Invalid output triggers one repair round (the validation errors are sent back to the model); a second failure returns HTTP 422 and the chat continues with a failure context. Bare specs and a missing `artifact_type` are tolerated; a spec of the wrong type is rejected.

## 5. Rendering

- **DOCX** (`python-docx`): Aptos typography, optional cover metadata, black heading hierarchy, controlled spacing and margins, headers/footers/page numbers, bullet and numbered lists, repeating professional table headers with light borders and striped rows, captions, page breaks, and core properties.
- **XLSX** (`openpyxl`): optional workbook/sheet title areas, styled and frozen headers, typed currency/number/percentage/date formats, explicit or measured column widths, formulas, totals, conditional formats, Excel table objects, multiple sheets, filters, and print settings.
- **PPTX** (`python-pptx`): 16:9 semantic title, section, bullet, two-column, comparison, metrics, table, and conclusion layouts with bounded text, speaker notes, slide numbering, and overflow-aware sizing.

Every generated file is re-opened by the corresponding library in tests and passes a zip integrity check.

## 6. Storage and download

Files are stored exactly like uploads and generated images: `upload_file_handler(process=False)` writes to Open WebUI's storage (`/app/backend/data/uploads`, `open-webui` volume), creates the `file` row with `user_id` = requesting user and `meta.data.ctc_artifact` (type, planning model, summary, attempts), and `Chats.insert_chat_files` links it to the chat and message. The message receives a `files` entry `{type: "file", id, name, url: /api/v1/files/{id}/content, size, content_type, meta.ctc_artifact}`. The existing `FileItem` still opens its preview, while a CTC-owned button performs a direct native authenticated download. Download requires a verified session and passes only for the owner, an admin, or an explicit share (`get_file_content_by_id`); other users receive 404 and anonymous clients are refused.

## 7. Security model

- The model never supplies code, paths or filenames: the server derives the filename from a slug of the validated title (`Weekly_Progress_Report.docx`), rejects traversal (`../`, `..\`), separators, reserved device names and over-long names; Open WebUI applies a second basename/extension check.
- Specifications are schema-validated with unknown fields forbidden; formulas whitelisted; sizes capped (rows, sheets, slides, characters, JSON bytes, 15 MB output).
- The service is reachable only on the compose network and requires the internal bearer key; the intent and generate endpoints return 401 otherwise. Internal server paths and exceptions are never returned (generic error types only).
- Employee identity headers (`X-OpenWebUI-User-*`, chat id) are forwarded to the router so routing logs, LiteLLM accounting and attribution keep the real user.
- Files inherit Open WebUI's ownership and access control; nothing is public.
- Any failure (service down, invalid spec, oversize) degrades to the normal text reply.

## 8. Router V2 integration and attribution

No new category or modality was added. Explicit artifact planning uses the
internal, bearer-authenticated `/v1/artifacts/completions` endpoint and the
configured `ARTIFACT_MODEL`; normal chat and the short narration after file
attachment continue through Router V2. The file's planning model is recorded
in file metadata and passed to the narration context. The assistant message is
attributed by the existing final-execution mechanism to the model that produced
the narration, including fallback. Both model calls flow through LiteLLM, so
usage and cost tracking remain centralized; file rendering creates no usage
record.

## 9. Docker

New service `artifact-service` (`python:3.12-slim`, with declared dependencies
in `artifact-service/requirements.txt`: FastAPI, HTTPX, Uvicorn, pydantic,
python-docx, openpyxl, python-pptx). Open WebUI depends on it (healthcheck) and
receives `CTC_ARTIFACT_SERVICE_BASE_URL` / `CTC_ARTIFACT_SERVICE_API_KEY`. The
Open WebUI image build copies `ctc_artifacts.py`, the CTC download component,
and applies `ctc-artifact-generation.patch` after the image patch. The router
image now includes the internal specialist endpoint. Isolated review images
were built as `ctc-arch/artifact-service:quality-test`,
`ctc-arch/ai-router:artifact-quality-test`, and
`ctc-arch/open-webui:artifact-quality-test`; production tags were not replaced.

## 10. Tests

| Suite | Count | Covers |
|---|---:|---|
| `artifact-service/tests` | 72 | intent (positives/negatives/determinism), schema limits and formula whitelist, filename sanitisation and traversal, real DOCX/XLSX/PPTX structure and professional semantics, endpoint auth (401), specialist request path, repair loop, hostile model output never executed, oversize (413), router failure (502) |
| `openwebui-custom/tests` | 15 | feature flag, intent gating (auto model only, internal requests skipped, failures fall back), payload validation (content type, base64, magic bytes, size), second-line filename defence, marked attachment/download contract, full handler with stubbed Open WebUI (storage, chat link, events, context), failure path |
| `ai-router/tests` | 97 | Router V1/V2 regression, fixed specialist endpoint/auth/attribution, alias configuration, and image/chat guard policy |
| benchmarks / admin-api / admin-dashboard | 28 / 10 / 2 | unchanged suites |

Acceptance (`artifact-service/e2e/`): a throwaway compose project (`ctc-e2e`, fresh volume, stub router returning canned specs and a PNG, real artifact-service and Open WebUI images) drove four chats through `/api/chat/completions` and downloaded the attachments through the authenticated files API:

| Artifact | File | Size | Owner | Other user | Anonymous | Parsed |
|---|---|---:|---:|---:|---:|---|
| Word | Weekly_Progress_Report.docx | 38,844 B | 200 | 404 | 404 | 13 paragraphs, 2 tables, core title set |
| Excel | BOQ_Estimate.xlsx | 7,346 B | 200 | 404 | 404 | sheets BOQ + Summary, `F4 = =SUM(F2:F3)` |
| PowerPoint | CTC_ARCH_AI_Platform.pptx | 39,115 B | 200 | 404 | 404 | 5 slides, semantic slide text |
| Image | generated-image.png | 70 B | 200 | 404 | 404 | PNG signature, `image/png` |

The acceptance also verifies that each Office file record owns the requesting
user id, stores the originating chat/message ids, appears on the assistant
message with `meta.ctc_artifact`, returns the correct Office MIME and
`Content-Disposition: attachment` filename, and remains inaccessible to the
other test user and an anonymous client.

## 11. How to run

```powershell
# unit tests
cd artifact-service; .venv\Scripts\python -m pytest -q          # or any Python with requirements-dev.txt
py -3.12 -m pytest -q openwebui-custom/tests
cd ai-router; py -3.12 -m pytest -q

# images
docker build -t ctc-arch/artifact-service:1.0 ./artifact-service
docker build -t ctc-arch/open-webui:0.11.0 --build-context branding=./branding ./openwebui-custom
docker build -t ctc-arch/ai-router:1.0 ./ai-router

# acceptance stack (no provider): from artifact-service/e2e
docker compose -p ctc-e2e -f docker-compose.e2e.yml up -d
python run_acceptance.py          # needs httpx, python-docx, openpyxl, python-pptx
docker compose -p ctc-e2e -f docker-compose.e2e.yml down
```

Deployment (after review): rebuild the three images, `docker compose up -d artifact-service litellm ai-router open-webui` (LiteLLM restart is required for the image alias). A first real end-to-end check with a provider call should be a single explicit request approved by the owner.

## 12. Rollback

- Disable artifacts only: set `CTC_ARTIFACT_SERVICE_BASE_URL=` (empty) and recreate `open-webui`; or stop `artifact-service` (every failure path falls back to text).
- Restore strict router behaviour: `IMAGE_PROMPTS_IN_CHAT=reject`, recreate `ai-router`.
- Full rollback: check out `main` (or the Router V2 branch), rebuild `open-webui`, `ai-router`; the persisted Open WebUI data is untouched by this feature (only new `file` rows and uploads, which remain readable).

## 13. Limitations and next steps

- V1 creates new files only. The architecture supports editing later: the service can accept an existing file id, and the module already has the storage path; a `base_file` field on the spec and a reader for the three formats would be the extension point. Not started, by design.
- No generated charts or embedded images in Office artifacts yet; formulas remain limited to the whitelist and slide tables remain bounded at 12×8.
- Quality of content depends on the routed model's JSON discipline; one repair round is configured (`ARTIFACT_SPEC_REPAIR_ATTEMPTS`), which is a second paid call when triggered.
- Two model calls per artifact (planning, narration), mirroring the native image flow.
- The narration model, not the planning model, is what the message attribution shows; the planning model is recorded in file metadata and in the narration context.
- Intent detection is English-only regular expressions.
- Acceptance used a stub router; the first real provider run awaits explicit approval.

## 14. Quality and download upgrade

The follow-up implementation on `experiment/artifact-generation-v1` keeps the
same trusted-renderer and native-storage architecture but makes four bounded
changes.

### Native authenticated download

The generated bytes were already stored correctly by `upload_file_handler`,
owned by the requesting user, linked through `Chats.insert_chat_files`, emitted
on the assistant message, and protected by `GET /api/v1/files/{id}/content`.
The defect was in the pinned frontend: `FileItem` handles every
`type: "file"` click as a preview-modal action. The original acceptance test
called the content endpoint directly, so it did not detect that the chat card
lacked a direct download action.

Generated artifact events now carry `meta.ctc_artifact`. Only those cards gain
an explicit **Download** button beside the existing native file card. The
button uses Open WebUI's authenticated `getFileContentById` client and a browser
object URL with the stored filename. No public route, alternate file store,
token, or weakened access rule was added. The existing preview remains
available through `FileItem`.

### Professional renderers and semantic schema

- DOCX adds an optional cover and metadata area, typographic hierarchy,
  controlled margins and spacing, repeating table headers, zebra rows,
  captions, page breaks, headers, footers, and page numbers.
- XLSX adds workbook and sheet title areas, multiple-sheet support, typed
  formats and alignment, filters and Excel tables, formulas and generated
  totals, freeze panes, widths and row heights, conditional formats, and print
  settings. Formula validation remains allow-list based.
- PPTX stays 16:9 and adds semantic `title`, `section`, `bullets`,
  `two_column`, `comparison`, `metrics`, `table`, and `conclusion` layouts.
  Each layout has bounded content and text sizing to reduce overflow. Slide
  footers and numbers are renderer controlled.

All specifications still use strict pydantic models with unknown fields
rejected. The model supplies content and semantic intent only. It cannot supply
Python, filesystem paths, arbitrary OOXML, macros, or executable code.

### Explicit artifact specialist

`ARTIFACT_MODEL` defaults to `ctc-claude-opus`. The artifact service calls the
AI Router's bearer-authenticated internal `/v1/artifacts/completions` endpoint.
That endpoint ignores a caller-provided model and executes only the configured
alias through LiteLLM, recording provider usage, cost, latency, and model
metadata. The alias currently resolves to
`openrouter/anthropic/claude-opus-5`.

Normal `/v1/chat/completions` remains on Intelligent Router V2 with no scoring,
threshold, evidence, or fallback change. The narration after attachment still
uses the normal chat route. The specialist endpoint is non-streaming and is not
exposed without the existing internal router bearer key.

### Image alias

The stable alias `ctc-openai-image` resolves to
`openai/gpt-image-2.5-sunburst`. Open WebUI requests the alias and the existing
image endpoint remains separate from both Router V2 text decisions and the
artifact specialist. This model identifier follows OpenAI's current image
generation guide; the pinned LiteLLM image transformation accepts the generic
GPT Image model family. Provider validation remains pending explicit approval.

### Deployment and rollback

After approval, recreate only the components whose code/config changed:
`artifact-service`, `ai-router`, `open-webui`, and `litellm`. Recreating
LiteLLM is required only for the updated image alias. Do not remove volumes.

Rollback can restore the prior commit/image tags and recreate those same
services. To disable artifact dispatch independently, clear
`CTC_ARTIFACT_SERVICE_BASE_URL` for Open WebUI and recreate `open-webui`;
normal Router V2 chat remains available.
