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
