# CTC-ARCH Collaboration V2 and V3

## Final architecture

Collaboration extends V1; it does not replace Open WebUI. Open WebUI remains the authentication authority and normal-chat application. The Admin API owns collaboration REST and WebSocket endpoints. PostgreSQL schema `ctc_collab` is authoritative. Redis contains only Pub/Sub, presence, typing state, and AI-worker wake-ups. Caddy continues to expose this through `/admin-api/*`.

A single `collaboration-worker` uses the Admin API image. PostgreSQL owns every AI job; Redis only reduces pickup latency. The worker calls AI Router with `ctc-arch-auto`, then LiteLLM and the selected provider. Existing employee identity headers preserve usage attribution.

## V2 reliability

Each message has a database-assigned sequence. `GET /collaboration/chats/{id}/sync` accepts the last sequence and server timestamp, returning new messages and earlier streamed messages that changed. The UI merges by UUID and sorts by sequence, so reconnects recover missed work without duplicates and never require Redis history.

Project and chat presence use separate Redis hashes. Each connection records identity, scope, and `last_seen`. Heartbeats refresh it; graceful disconnect removes it; entries older than 45 seconds expire after abrupt disconnect. Typing state expires after four seconds, and the browser throttles active events to one per 1.5 seconds. Neither presence nor typing is written to PostgreSQL.

`audit_events` records who, what, where, when, target, and details for meaningful project/member/chat/message/AI/file/lifecycle actions. It deliberately excludes typing and presence.

Creating an AI request inserts the user message, one assistant placeholder, and one unique `ai_jobs` row in one transaction. The worker uses `FOR UPDATE SKIP LOCKED`, broadcasts deltas, checkpoints about twice per second, and stores completion/failure/cancellation. Client disconnects do not stop it. Worker restart requeues interrupted jobs; retry and cancellation reuse the same job/message and do not create duplicate generations.

## V3 model and behavior

Migration `0003_collaboration_v3` adds project/member versions, project `archived_at`, durable `notifications`, `message_mentions`, per-user `chat_reads`, unique message reactions, and `project_files` metadata. File bytes live in private Docker volume `ctc_arch_collaboration_files`.

### Permission and isolation rules

- Owner manages members, lifecycle, and ownership, plus all editor operations.
- Editor creates chats, sends/requests AI, and uploads/removes files.
- Viewer reads/downloads authorized files and may react, but cannot type, send, or modify projects/files.

Every REST operation validates PostgreSQL membership. WebSocket joins reject outsiders; outbound events revalidate membership so removed users stop receiving updates, and typing rechecks the current role. Redis and the worker expose no host ports. Stored file names are server UUIDs, download names are sanitized, size is limited to 25 MB, and every list/download/change checks membership.

Archived projects are read-only. Rename, archive/restore, ownership transfer, and member-role changes use expected versions. A stale change returns HTTP 409. Destructive project deletion is intentionally absent; archive is the safe lifecycle control.

Mentions resolve only against unique current-member aliases: exact email, email local part, or first display-name word. Ambiguous/external names remain text. Valid mentions are highlighted and notify the employee. Invitations, role changes, and ownership transfer also produce durable notifications with read timestamps and navigation context.

Unread chat counts compare message sequences with each employee's read cursor and exclude their own messages. Project counts sum chat counts. Reactions are restricted to `❤️`, `✅`, `👍`, and `👀`; the `(message,user,emoji)` primary key prevents duplicates and WebSockets propagate changes.

Files are stored once, not duplicated into per-user Open WebUI storage. Metadata/audit are permanent and add/remove events are live. They are not silently added to AI context; RAG indexing is a later feature.

`GET /admin/collaboration/analytics` reuses admin authentication and reports project, membership, chat, message, and AI-request totals plus AI requests by project/employee. It deliberately does not report project cost because existing LiteLLM spend rows lack a verified project ID; employee attribution remains valid.

## Docker, backup, and restore

There are nine services. Build/restart changed services with:

```powershell
docker compose build admin-api open-webui
docker compose up -d admin-api collaboration-worker open-webui reverse-proxy
docker compose ps
```

Admin API startup applies Alembic through `0003_collaboration_v3`. Never mutate the schema manually or run `docker compose down -v`.

Backup format 3 includes PostgreSQL rows and `collaboration/files.tar.gz`. The restore drill restores it into an isolated volume and verifies file count. Format-2 backups remain accepted and naturally contain no V3 file archive.

## Verification

```powershell
python -m pytest admin-api/tests/test_model_usage.py admin-api/tests/test_collaboration_validation.py -q
$env:PYTHONPATH=(Resolve-Path 'ai-router'); python -m pytest ai-router/tests -q
docker compose exec -T admin-api python tests/collaboration_acceptance.py setup
docker compose restart redis
docker compose exec -T admin-api python tests/collaboration_acceptance.py verify
docker compose exec -T admin-api python tests/collaboration_v2_acceptance.py
docker compose exec -T admin-api python tests/collaboration_v3_acceptance.py
docker compose exec -T admin-api python tests/collaboration_acceptance.py ai
docker compose exec -T admin-api python tests/collaboration_load.py
```

For manual testing, use separate employee accounts in separate browsers and open the same shared chat. Verify presence, typing expiry, live messages/reactions, disconnect recovery, notification navigation, and viewer restrictions.

## Troubleshooting

- WebSocket upgrade fails: rebuild `admin-api`; its pinned `websockets` dependency is required.
- Live event is missed: check Redis/sockets, then chat sync recovers PostgreSQL state.
- AI remains pending: inspect `collaboration-worker`, `ai-router`, and `litellm`, then retry.
- File metadata exists but bytes do not: verify the private volume and matching format-3 archive.
- HTTP 409: reload; the version changed or the project is archived.

## Rollback

Take a format-3 backup first. Stop the worker and Admin API. Revert application/Compose files together with `alembic downgrade 0002_collaboration_v2` for V3 only, or `0001_collaboration_v1` for V2+V3, then restart. Downgrade deletes newer tables/columns, so the backup is mandatory. It does not delete the private file volume.

## Known boundaries / next version

- One worker is intentional for tens of employees; horizontal scale needs explicit worker leases.
- Advanced tool-call stream reconstruction is not included.
- Files are not yet version-replaced, malware-scanned, or RAG-indexed.
- Verified project cost requires project metadata propagated into LiteLLM spend rows.
