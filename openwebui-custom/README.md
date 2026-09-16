# CTC-ARCH Open WebUI customization

This image keeps the pinned upstream Open WebUI source and applies small, auditable
CTC-ARCH patches during the reproducible Docker build.

The patch adds an **Admin Dashboard** item inside Open WebUI's existing
`role === 'admin'` menu block. It uses a full navigation to `/admin/`, where Caddy
serves the dashboard. The existing Open WebUI **Admin Panel** route remains `/admin`.

`ctc-branding.patch` customizes only user-facing identity: login presentation,
empty-chat wording, sidebar logo, browser/PWA metadata, splash artwork, and the
display name. The official `branding/ctc-arch-logo.jpg` is provided through a
Compose named build context and copied byte-for-byte. Upstream internal identifiers,
authentication, chat behavior, and APIs are unchanged.

`ctc-employee-experience.patch` removes the generic empty-chat suggestions and keeps
the branded home screen compact, leaving the existing composer as the primary focus.
The normal chat submission and model path are unchanged.

`collaboration-nav.patch` adds only the **Shared Projects** sidebar link. The
collaboration API client and Svelte route live under `frontend/src` and are copied
into the pinned source during the build. Keeping new files outside a large patch
makes future upstream review clearer. Normal Open WebUI chat routes are untouched.

## The CTC ARCH design system (premium UI v2)

> Branch `experiment/premium-ui-v2`. The stable presentation (v1, single
> `ctc-arch.css` + `ctc-premium-ui.patch`) is preserved on the previous branch and
> tag `stable-before-premium-ui-v2`; `ctc-premium-ui.patch` is kept in this folder for
> reference but is no longer applied by the Dockerfile on this branch.

`frontend/src/ctc-arch.css` is the entry point, imported once from
`src/routes/+layout.svelte` after Tailwind and after upstream `app.css`. It pulls in
the system by concern from `frontend/src/ctc-arch/`:

| File | Owns |
| --- | --- |
| `tokens.css` | brand, colour, type, spacing, radius, elevation and motion tokens; light and dark palettes designed separately; Tailwind `gray-*`/`blue-*` ramp retune |
| `base.css` | document defaults, focus treatment, scrollbars, type utilities, reduced-motion |
| `components.css` | buttons, icon buttons, fields, search, switch, badges, status, avatars, cards, stat tiles, rows, tables, tabs, segmented controls, menus, dialogs, alerts, skeletons, empty states, tooltip and toast restyle |
| `shell.css` | primary rail, mobile navigation, conversations panel (`#sidebar`), page header, page scaffolding |
| `chat.css` | conversation header, message layout, response metadata, markdown/tables/code, composer |
| `pages.css` | home, project view, Projects hub, Image studio, Shared Projects, login, admin panel, settings modal |

CTC-owned Svelte lives in `frontend/src/lib/ctc/` and is copied into the pinned
source during the build:

- `Rail.svelte` — the persistent primary navigation (Home, Chats, Projects, Shared,
  Images, Insights/Admin for administrators, Settings, user menu). Rendered from
  `src/routes/(app)/+layout.svelte`; also renders the mobile list inside the sidebar.
- `PageHeader.svelte`, `Icon.svelte`, `icons.ts` — shared header and icon set.
- `HomeStart.svelte` — the home "workstreams" and recent work; uses only the existing
  composer contract `onSelect({ type: 'prompt' })` and the stores the sidebar fills.
- `ResponseMeta.svelte` — compact response metadata (model used incl. fallback, time,
  tokens) rendered from `message.actualModel`, which `ctc-model-attribution.patch`
  already stores.

New routes, copied like the collaboration route: `frontend/src/routes/projects`
(Projects hub over the existing folders API) and `frontend/src/routes/images`
(Image studio: starts a conversation through the existing `/?q=` prefill and lists the
user's image files from the existing files API).

`ctc-premium-ui-v2.patch` is applied last and covers what CSS and copied files
cannot: the design-system import, the rail in the app layout, the sidebar
restructure (collapsed icon rail removed, "Conversations" panel header, New/Search
tools, mobile nav, `Projects` label), the conversation header (`Navbar.svelte`),
the home/project composition (`Placeholder.svelte`), the response metadata
component (`ResponseMessage.svelte`), the routed-model label (`ModelSelector.svelte`),
the login page, the administration header (`admin/+layout.svelte`), a message
top-padding tweak in `Chat.svelte`, the `42px` collapsed-rail offset in the admin and
workspace layouts, and administrator-only gating of the upstream release toast.
Every handler, store and API call in the patched files is the upstream one.

To re-cut the patch after editing: apply every other patch in Dockerfile order to
the pinned source, copy the CTC files in, make the presentation edits, then
`git diff` the upstream files listed above.

The admin dashboard carries the same tokens in `admin-dashboard/src/console.css`.

`ctc-model-attribution.patch` preserves the AI Router's safe OpenAI-compatible
`model` response metadata as `actualModel` on the assistant message and renders it
below the response actions. The field is saved with Open WebUI's existing message
record, so it survives reopening a conversation; generated response content is not
modified. Display-name aliases are controlled by the router's
`MODEL_DISPLAY_NAMES_JSON` mapping, and unknown aliases are not exposed.

`ctc-image-generation.patch` adds automatic server-side modality dispatch for
the routed CTC model. It sends only the latest user prompt to the authenticated
AI Router `/v1/modality` endpoint. Explicit image-creation requests use Open
WebUI's existing image handler, file storage, chat association, permissions and
inline rendering. If classification is unavailable, the request safely remains
on the established text path. Image bytes are obtained through the AI Router and
LiteLLM; the browser never receives a provider credential.

For an existing Open WebUI volume, enable and point the persisted image settings
at the internal route after rebuilding:

```powershell
.\scripts\configure-openwebui-images.ps1
```

The admin dashboard carries the same tokens in
`admin-dashboard/src/ctc-arch-theme.css`, loaded after its existing `styles.css`.
That file is styling-only by design so working analytics code is not put at risk.

When upgrading Open WebUI, re-cut `ctc-premium-ui-v2.patch` last, after the other
patches apply cleanly, and re-run the production build.

The upstream `LICENSE`, `LICENSE_NOTICE`, and copyright notices remain in the image.
See `CTC-ARCH-CUSTOMIZATION-NOTICE.md` for the license boundary and pilot user limit.

The Dockerfile pins both the upstream source commit and the upstream image digest so
the build is reproducible. When upgrading Open WebUI, update both pins, run a build,
and review/reapply the small patches if the upstream sidebar files changed. Also
build-test the copied collaboration route against the new pinned source.

Build from the project root:

```powershell
docker compose build open-webui
```

## Artifact generation (Word / Excel / PowerPoint)

> Branch `experiment/artifact-generation-v1`. See `docs/artifact-generation-v1.md`.

`ctc-artifact-generation.patch` adds one hook to `process_chat_payload`, right after the
image dispatch: when the message is not an image request, the CTC-owned module
`backend/open_webui/utils/ctc_artifacts.py` (copied into the image next to upstream
utils) asks the internal artifact service whether the latest user message explicitly
requests a `.docx`, `.xlsx` or `.pptx`. If so, the service plans the file through the AI
Router's routed model, renders it with trusted server code and returns the bytes; the
module stores them with upstream `upload_file_handler` (owner = requesting user, linked
to the chat message), emits the native `files` event so the message shows a downloadable
attachment, and adds a system context so the model's reply can tell the user the file is
ready. Every failure path leaves the normal text chat unchanged.

The feature is enabled by `CTC_ARTIFACT_SERVICE_BASE_URL` / `CTC_ARTIFACT_SERVICE_API_KEY`;
an empty URL disables it at runtime without a rebuild. The module is unit-tested without
the Open WebUI runtime: `py -3.12 -m pytest -q openwebui-custom/tests`.

The same image also carries the repaired image-generation flow: the missing LiteLLM alias
`ctc-openai-image` and the router's `IMAGE_PROMPTS_IN_CHAT` policy (see the artifact doc).
