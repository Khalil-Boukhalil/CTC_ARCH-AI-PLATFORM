# Collaboration V1

## Architecture

Collaboration V1 extends the existing FastAPI Admin API instead of adding
another microservice. That service already sits behind Caddy, validates Open
WebUI sessions, reaches PostgreSQL privately, and participates in the existing
backup procedures. Existing `/admin/*` routes remain admin-only; new
`/collaboration/*` routes accept authenticated employees and apply project
permissions separately.

```text
Open WebUI browser (one account per employee)
       | REST + WebSocket, same HTTPS origin
       v
Caddy /admin-api/collaboration/*
       |
       +-- FastAPI -> PostgreSQL ctc_collab schema
       |          -> Redis Pub/Sub and presence
       |
       +-- AI Router -> LiteLLM -> Ollama/external provider
                          |
                          +-> existing usage/cost records
```

Open WebUI's share-link feature is a shareable snapshot, not a live,
multi-account co-chat whose permanent source of truth is PostgreSQL. Normal Open
WebUI chats, folders, authentication, branding, and administration are therefore
left unchanged.

## Data model and ordering

Alembic runs `admin-api/migrations/versions/0001_collaboration_v1.py` before the
Admin API starts and creates an isolated `ctc_collab` schema.

| Table | Purpose |
| --- | --- |
| `projects` | Project ID/name, owner identity, and timestamps |
| `project_members` | Employee email/user binding and project role |
| `chats` | Project chats and their next authoritative sequence number |
| `messages` | Ordered content, sender identity, state, and timestamps |
| `alembic_version` | Applied collaboration schema revision |

PostgreSQL is authoritative because projects/messages must survive service,
host, and Redis restarts. The backend locks a chat row while allocating sequence
numbers, increments `next_sequence`, and enforces unique `(chat_id, sequence)`.
Two simultaneous senders can finish in either order, but every client receives
and reloads the same database order. Browser clocks never order messages.

Members are invited by normalized email. On first access, the membership is
bound to the verified Open WebUI user ID. Changing an ID in a URL cannot bypass
the backend membership query.

## Redis and WebSockets

Redis has no public port, persistent volume, snapshot, or append-only log. It
holds only chat event Pub/Sub and heartbeat-based presence. It is intentionally
not backed up. A reconnect reloads PostgreSQL history before opening a new
WebSocket, so an unavailable/restarted Redis does not lose permanent messages.

The browser connects to `/admin-api/collaboration/ws`, sends its token in the
first WebSocket frame (not the URL), and then requests `join_chat`. Membership
is checked before subscription. A second project-level socket keeps open project
views current when chats or memberships change. Events include `project.joined`,
`chat.created`, `project.members_changed`, `joined`, `user.joined`, `user.left`,
`presence`, `message.created`, `message.delta`, `message.completed`, and
`message.failed`. The browser heartbeats every 20 seconds; presence expires
after 45 seconds without continually writing PostgreSQL.

## Authentication and permissions

REST bearer tokens are validated server-to-server at Open WebUI's
`/api/v1/auths/` endpoint. The UI removes unavailable controls for clarity, but
FastAPI independently authorizes every operation.

| Role | Read | Create chat | Send | Manage members |
| --- | --- | --- | --- | --- |
| owner | yes | yes | yes | yes |
| editor | yes | yes | yes | no |
| viewer | yes | no | no | no |

An authenticated non-member receives HTTP 403, as does a viewer write.

## AI path

FastAPI commits the user message and assistant placeholder before publishing.
AI generation streams through the existing AI Router using `ctc-arch-auto`.
The server forwards the initiating employee ID/name/email, so LiteLLM still
applies provider configuration and attributes usage/cost to that employee.
Deltas are broadcast immediately; assistant content is checkpointed to
PostgreSQL at most twice per second and finalized when generation ends.

## Docker, backup, and startup

Compose adds one internal Redis service and supplies Admin API with `REDIS_URL`,
`AI_ROUTER_BASE_URL`, and the existing server-side `LITELLM_MASTER_KEY`. No
secret enters browser JavaScript. Caddy already proxies WebSocket upgrades, so
no public port or extra Caddy route is needed. Startup and restore scripts now
expect nine healthy services after the V2 durable-worker extension.

The normal `pg_dump` includes LiteLLM tables and `ctc_collab`. Backup manifests
and isolated restore drills compare collaboration project/message counts. Redis
is excluded because its data is temporary. See `operations-recovery.md`.

## Test with two or three users

1. Employee A opens **Shared Projects**, creates a project/chat, and adds B as
   editor and C as viewer using their exact Open WebUI emails.
2. In separate browsers/private profiles, all three open that chat. Online
   initials should appear.
3. A and B send nearly simultaneously. Both windows should show both employee
   names and identical `#sequence` ordering without refresh.
4. C can read, but the backend/UI do not allow C to send.
5. Disconnect B, send from A, then reconnect B. B should reload the missing
   messages.
6. Send an AI prompt. All viewers should see one streamed answer and the sender
   should receive the usage entry in the existing Admin Dashboard.

Automated live-container acceptance tests:

```powershell
docker compose exec -T admin-api python tests/collaboration_acceptance.py setup
docker compose restart redis
docker compose exec -T admin-api python tests/collaboration_acceptance.py verify
docker compose exec -T admin-api python tests/collaboration_acceptance.py ai
```

`setup` temporarily retains an isolated test project for the restart check;
`verify` confirms PostgreSQL persistence and deletes those rows. `ai` verifies
the real Router/LiteLLM path and analytics attribution, then removes its project
and exact synthetic spend-log rows.

## Troubleshooting

- Health: `docker compose ps`
- Migration/API logs: `docker compose logs --tail 200 admin-api`
- Redis: `docker compose exec redis redis-cli ping`
- Tables: `docker compose exec postgres psql -U <user> -d <db> -c "\\dt ctc_collab.*"`
- HTTP 401 means a missing/expired Open WebUI session. HTTP 403 means the
  verified employee lacks membership or role.
- If a socket drops, history should still load. Repeated drops point to Caddy,
  Redis, network reachability, or an expired session.
- For AI errors, inspect `ai-router` and `litellm`; collaboration never calls a
  model provider directly.

## Rollback

First take a platform backup. To disable Collaboration without deleting data,
remove the collaboration sidebar/copy steps and Redis/Admin API Compose wiring,
then rebuild Open WebUI/Admin API; leave `ctc_collab` intact. Normal chats are
independent. Only with an additional backup and explicit deletion approval
should Alembic downgrade be run: it drops the whole collaboration schema.
Never use `docker compose down -v`.

## Known V1 limits and V2 candidates

- No ownership transfer, file sharing, reactions, typing indicators, audit
  history, notifications, or collaborative rich-text editing.
- AI jobs run in the API process. A durable queue and cancellation/retry controls
  are suitable if future external-model calls become long-running.
- Presence is deliberately basic and takes up to 45 seconds to expire after an
  abrupt network loss.
- V2 can add mentions, lifecycle controls, durable notifications, richer mobile
  navigation, audit logs, and multi-worker load tests without changing the
  PostgreSQL/Redis responsibility split.
