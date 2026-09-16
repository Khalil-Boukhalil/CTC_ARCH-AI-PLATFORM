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

## The CTC-ARCH design system

`frontend/src/ctc-arch.css` is the single source of truth for the CTC-ARCH visual
language. It is copied into the pinned source and imported once from
`src/routes/+layout.svelte`, after Tailwind and after upstream `app.css`, so every
rule in it is a deliberate override layered on unmodified upstream styling.

The file is organised in seven sections: brand tokens, the neutral ramp, the accent
ramp, base surfaces, the application shell, CTC-ARCH components, and states. Most of
the app-wide transformation comes from re-tuning Tailwind v4's `--color-gray-*` and
`--color-blue-*` custom properties: because every `gray-*` and `blue-*` utility
resolves through those variables, one block restyles the whole product with no
markup churn and no extra CSS weight. Component rules are keyed on stable upstream
ids (`#sidebar`, `#message-input-container`, `#messages-container`) or on `ctc-`
prefixed classes owned by CTC-ARCH, which keeps them readable across upgrades.

`ctc-premium-ui.patch` is applied after the other presentation patches because its
hunks are cut against that customized tree. It is deliberately small and covers
only what CSS cannot do:

- `src/routes/+layout.svelte` — one import line for the design system.
- `src/routes/auth/+page.svelte` — the split-panel login. Presentation only: the
  handlers, bindings, `$config` feature flags, OAuth links and LDAP toggle are the
  upstream ones.
- `src/lib/components/chat/Placeholder.svelte` — the welcome state: a time-of-day
  greeting and CTC-ARCH starter prompts that use the existing
  `onSelect({ type: 'prompt' })` contract, with no new API.
- `src/lib/components/layout/Sidebar.svelte` — brand lockup, grouped navigation
  labels and an active state for **Shared Projects**.
- `src/lib/components/chat/ModelSelector.svelte` — labels the routed
  `ctc-arch-auto` entry point as "CTC-ARCH AI" and marks it *Auto-routed*. The value
  sent to the backend is still the untouched upstream `model.id`, so AI Router and
  LiteLLM routing are unaffected.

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

When upgrading Open WebUI, re-cut `ctc-premium-ui.patch` last, after the other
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
