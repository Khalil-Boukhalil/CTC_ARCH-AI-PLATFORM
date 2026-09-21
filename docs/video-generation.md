# Video Generation

## Architecture

CTC ARCH uses a narrowly scoped server-side adapter for OpenRouter's dedicated
asynchronous video API. The pinned LiteLLM 1.99.0 exposes an OpenAI-shaped video
surface but has no OpenRouter video provider implementation, so it cannot
translate OpenRouter's capability catalog, request schema, asynchronous job
schema, polling, or content retrieval. Forcing this path through LiteLLM would
break generation rather than centralize it:

1. Authenticated browser submits `POST /admin-api/videos/jobs`.
2. Admin API validates the prompt and selected capabilities against the current
   OpenRouter `GET /api/v1/videos/models` catalog (cached for five minutes).
3. Admin API sends `POST https://openrouter.ai/api/v1/videos` with the provider
   key held only in the container environment, then stores job metadata.
4. The browser polls the CTC job endpoint every 30 seconds. Admin API polls
   OpenRouter and records `pending`, `in_progress`, `completed`, `failed`,
   `cancelled` or `expired`.
5. On completion, the browser retrieves the media through the authenticated CTC
   content endpoint. Admin API streams OpenRouter's protected content response;
   provider URLs and credentials never enter frontend configuration or JSON.

No prompt text or video bytes are persisted. PostgreSQL stores only a SHA-256
prompt fingerprint, prompt length, authenticated user identity, tier/model,
options, timestamps, lifecycle state, output count and final provider-reported
cost. Browser Blob URLs are temporary and are revoked when the page closes.

OpenRouter documents that asynchronous video output is temporarily retained and
is not eligible for Zero Data Retention. Employees should download important
outputs promptly. See the official [video generation documentation](https://openrouter.ai/docs/guides/overview/multimodal/video-generation).

## Tier mapping

Mappings are configuration, not application constants:

| Tier | Default verified model ID | UX |
|---|---|---|
| LITE | `google/veo-3.1-lite` | Lowest cost / efficient |
| FAST | `google/veo-3.1-fast` | Balance of speed and quality |
| MAX | `google/veo-3.1` | Highest quality / highest cost |

Set `VIDEO_MODEL_LITE`, `VIDEO_MODEL_FAST` and `VIDEO_MODEL_MAX` in `.env` to
change them. The three IDs must be distinct and present in OpenRouter's live
video catalog. Duration, resolution and aspect ratio selectors are populated
only from each selected model's advertised capability arrays. At implementation
time the live catalog advertised 4/6/8 seconds and 16:9/9:16 across the three
Veo models, with resolution differences by tier; these values are deliberately
not frozen in frontend code.

## Pricing and usage

The configuration response derives an estimate only when the live model catalog
contains a matching `duration_seconds_with_audio` pricing SKU for the selected
resolution. The UI multiplies that provider rate by the selected duration. If a
matching SKU is absent it says **Cost depends on current provider pricing**; it
never invents a value. Audio is explicitly enabled so the selected pricing SKU
and provider request agree.

After completion, OpenRouter's `usage.cost` is stored as
`provider_cost_usd`. `GET /admin-api/admin/videos/usage` aggregates job counts
and costs by tier, model and status, and the Admin Dashboard includes the total.
Video metadata and provider-reported cost are stored in the same PostgreSQL and
surfaced in the Admin Dashboard, but video spend remains separate from LiteLLM
chat/image spend and does not consume the existing LiteLLM-backed monthly
budget. This is a known experimental limitation until LiteLLM implements the
OpenRouter async video contract. Configure conservative accepted-job limits and
OpenRouter workspace limits before enabling employee access.

## Limits and errors

- Prompt: 3–2000 trimmed characters.
- Parameters: exact match to discovered capabilities.
- Default hourly provider attempts per user: 5 (`VIDEO_MAX_REQUESTS_PER_HOUR`).
  Validation/database failures and definitive provider rejections release their
  atomic reservation. Accepted jobs retain it; ambiguous network/response
  failures retain it conservatively because the provider may have accepted the
  job. Reservations expire with the hourly window.
- Default simultaneous active jobs per user: 2 (`VIDEO_MAX_ACTIVE_JOBS_PER_USER`).
- Redis rate-limit failure is fail-closed; provider and database failures return
  explicit errors without logging credentials.
- A user can list, poll, stream and download only rows owned by their
  authenticated Open WebUI user ID.
- Cancellation state is displayed if OpenRouter reports it. OpenRouter's current
  public API does not document a client cancellation endpoint, so the UI does
  not present a fake Cancel control.

## Manual test

1. Ensure the three model mappings and `OPENROUTER_API_KEY` are present in the
   untracked `.env`, then rebuild/recreate `admin-api` and `open-webui`.
2. Sign in as an employee and open **Video** in the navigation rail.
3. Confirm Lite/Fast/Max show provider-discovered options. Change tiers and
   verify unsupported options disappear. Confirm an estimate appears only when
   the provider supplies a matching SKU.
4. Submit a benign 4-second LITE prompt. Confirm the page returns immediately as
   Queued, remains responsive, changes to Generating while polled, then shows a
   playable result and Download action when Completed.
5. Refresh or leave/reopen the page; the job metadata must remain. Completed
   content remains available only while OpenRouter retains it.
6. In browser developer tools verify no response, JS bundle or page source
   contains the OpenRouter key or provider `unsigned_urls`.
7. As another employee, request the first employee's job/content UUID directly;
   expect 404. Without authentication expect 401.
8. Submit invalid duration/resolution/aspect values directly; expect 400/422 and
   no provider job. Exceed the hourly or active limit; expect 429.
9. As an administrator, open `/admin/` and confirm Video jobs/provider cost in
   Overview. Compare the completed job's recorded cost with OpenRouter usage.
