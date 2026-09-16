# CTC ARCH premium UI v2 (experimental)

Branch: `experiment/premium-ui-v2`. Stable state: tag `stable-before-premium-ui-v2`
(commit `3aaa413` on `premium-admin-dashboard-v1`). The experiment is frontend-only:
no API, routing, attribution, RBAC, provider, database or Docker-network change.

## What changed

| Area | v2 |
| --- | --- |
| Shell | Persistent dark primary rail (Home, Chats, Projects, Shared, Images, Insights + Admin for administrators, Settings, user) beside a "Conversations" panel; every screen has a 48px page header. Upstream's collapsed icon rail is gone. |
| Home | Date, greeting, composer, then CTC workstreams grouped by discipline (Estimating & QS, Documents, Communication, Design & Engineering, Visualisation) plus recent conversations and projects. Actions only insert a brief into the composer. |
| Chat | Document-style responses in a 50rem reading column, bordered request sheets, compact response metadata (model used incl. fallback, time, tokens), square send action, engineering-grade table/code rendering. |
| Projects | New `/projects` hub over Open WebUI folders (search, scope, sort, grid/list, create); project pages get a proper header and "Conversations in this project". |
| Shared Projects | Overview tab (stats, recent chats, files, team, activity), tables for files and members, dialogs for create/rename/transfer/archive. All existing realtime, reactions, presence and notifications retained. |
| Images | New `/images` Image studio: prompt that starts a conversation through the existing `/?q=` prefill (generation path unchanged), gallery of the user's image files with prompt, model and a link to the source conversation. |
| Login | Split brand panel + focused form; every upstream handler retained. |
| Admin panel | CTC header with segmented section navigation; users table restyled. |
| Insights dashboard | React console rebuilt: rail + header shell, section pages, validated 5-hue chart palette with an "Other" fold, dark mode toggle. Still reads only the three existing admin endpoints. |

## Running the experiment (production untouched)

```powershell
.\scripts\experimental\prepare-volume.ps1   # copies the open-webui volume once
.\scripts\experimental\up.ps1               # builds :premium-ui-v2 images, starts on https://localhost:8443
.\scripts\experimental\down.ps1             # stops it (add -RemoveVolume to drop the copy)
```

The experimental stack has its own image tags, container names, Caddy on
`127.0.0.1:8443` and a copied data volume. It joins the production network only to reach
the AI Router and the Admin API. Employees keep using `https://ai.ctc-arch.local`.

## Returning to the stable UI

```powershell
git checkout premium-admin-dashboard-v1      # or: git checkout stable-before-premium-ui-v2
```

Production containers were never rebuilt or restarted by the experiment, so nothing else
is required. To remove the experiment's containers: `.\scripts\experimental\down.ps1`.

## Maintaining the patch

See `openwebui-custom/README.md` ("The CTC ARCH design system (premium UI v2)").
