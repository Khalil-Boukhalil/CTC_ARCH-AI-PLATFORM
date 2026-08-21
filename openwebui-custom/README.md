# CTC-ARCH Open WebUI customization

This image keeps the upstream Open WebUI backend and changes one frontend component:
`src/lib/components/layout/Sidebar/UserMenu.svelte`.

The patch adds an **Admin Dashboard** item inside Open WebUI's existing
`role === 'admin'` menu block. It uses a full navigation to `/admin/`, where Caddy
serves the dashboard. The existing Open WebUI **Admin Panel** route remains `/admin`.

The Dockerfile pins both the upstream source commit and the upstream image digest so
the build is reproducible. When upgrading Open WebUI, update both pins, run a build,
and review/reapply the small patch if the upstream `UserMenu.svelte` changed.

Build from the project root:

```powershell
docker compose build open-webui
```
