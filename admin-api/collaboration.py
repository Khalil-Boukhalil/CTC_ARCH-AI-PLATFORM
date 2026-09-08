"""PostgreSQL-backed shared projects and Redis-backed real-time collaboration."""

import asyncio
import json
import logging
import os
import time
import uuid
from contextlib import closing
from datetime import datetime, timezone

import psycopg2
import psycopg2.extras
import redis.asyncio as redis
from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field, field_validator

from auth import authenticate_token, require_authenticated_user


log = logging.getLogger(__name__)
router = APIRouter(prefix="/collaboration", tags=["collaboration"])
ROLES = {"owner", "editor", "viewer"}
WRITERS = {"owner", "editor"}
PRESENCE_TTL_SECONDS = 45


def _connection():
    return psycopg2.connect(
        host=os.environ["POSTGRES_HOST"], port=os.getenv("POSTGRES_PORT", "5432"),
        dbname=os.environ["POSTGRES_DB"], user=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"], connect_timeout=5,
    )


def _dict_cursor(connection):
    return connection.cursor(cursor_factory=psycopg2.extras.RealDictCursor)


def _serialize(value):
    if isinstance(value, (uuid.UUID,)):
        return str(value)
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


def _row(row):
    return {key: _serialize(value) for key, value in dict(row).items()} if row else None


def _identity(user):
    email = (user.get("email") or "").strip().lower()
    if not email:
        raise HTTPException(status_code=403, detail="An email address is required for collaboration")
    return {
        "id": str(user["id"]), "email": email,
        "name": (user.get("name") or email).strip(), "role": user.get("role"),
    }


def _membership(cursor, project_id, user, *, lock=False):
    identity = _identity(user)
    suffix = " FOR UPDATE" if lock else ""
    cursor.execute(
        """SELECT project_id, user_id, email, display_name, role
           FROM ctc_collab.project_members
           WHERE project_id = %s AND (user_id = %s OR lower(email) = %s)""" + suffix,
        (project_id, identity["id"], identity["email"]),
    )
    member = cursor.fetchone()
    if not member:
        raise HTTPException(status_code=403, detail="Project membership required")
    if member["user_id"] != identity["id"] or member["display_name"] != identity["name"]:
        cursor.execute(
            """UPDATE ctc_collab.project_members SET user_id=%s, display_name=%s, updated_at=now()
               WHERE project_id=%s AND lower(email)=%s""",
            (identity["id"], identity["name"], project_id, identity["email"]),
        )
    return {**_row(member), "user_id": identity["id"], "display_name": identity["name"]}


def _require_role(member, allowed):
    if member["role"] not in allowed:
        raise HTTPException(status_code=403, detail=f"One of these project roles is required: {', '.join(sorted(allowed))}")


def _require_active(cursor, project_id):
    cursor.execute("SELECT archived_at FROM ctc_collab.projects WHERE id=%s", (project_id,))
    project = cursor.fetchone()
    if not project:
        raise HTTPException(status_code=404, detail="Shared project not found")
    if project["archived_at"] is not None:
        raise HTTPException(status_code=409, detail="Archived projects are read-only")


def _audit(cursor, project_id, identity, action, *, chat_id=None, message_id=None, target_type=None, target_id=None, details=None):
    cursor.execute(
        """INSERT INTO ctc_collab.audit_events
           (project_id,chat_id,message_id,actor_user_id,actor_name,actor_email,action,target_type,target_id,details)
           VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb)""",
        (
            project_id, chat_id, message_id, identity["id"], identity["name"], identity["email"],
            action, target_type, str(target_id) if target_id else None, json.dumps(details or {}),
        ),
    )


def _chat_project(cursor, chat_id):
    cursor.execute("SELECT project_id FROM ctc_collab.chats WHERE id=%s", (chat_id,))
    chat = cursor.fetchone()
    if not chat:
        raise HTTPException(status_code=404, detail="Shared chat not found")
    return str(chat["project_id"])


def _authorize_member(project_id, user):
    with closing(_connection()) as connection, _dict_cursor(connection) as cursor:
        member = _membership(cursor, project_id, user)
        connection.commit()
        return member


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("Project name cannot be empty")
        return value


class MemberCreate(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    role: str
    display_name: str | None = Field(default=None, max_length=160)

    @field_validator("email")
    @classmethod
    def clean_email(cls, value):
        value = value.strip().lower()
        if "@" not in value:
            raise ValueError("A valid employee email is required")
        return value

    @field_validator("role")
    @classmethod
    def valid_role(cls, value):
        if value not in {"editor", "viewer"}:
            raise ValueError("Members must be editors or viewers")
        return value


class MemberUpdate(BaseModel):
    role: str
    expected_version: int = Field(ge=1)

    @field_validator("role")
    @classmethod
    def valid_role(cls, value):
        if value not in {"editor", "viewer"}:
            raise ValueError("Members must be editors or viewers")
        return value


class ChatCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)

    @field_validator("title")
    @classmethod
    def clean_title(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("Chat title cannot be empty")
        return value


class MessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=100_000)
    generate_ai: bool = True

    @field_validator("content")
    @classmethod
    def clean_content(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("Message cannot be empty")
        return value


@router.get("/projects")
def list_projects(user=Depends(require_authenticated_user)):
    identity = _identity(user)
    with closing(_connection()) as connection, _dict_cursor(connection) as cursor:
        cursor.execute(
            """SELECT p.id, p.name, p.owner_user_id, p.version, p.archived_at, m.role AS current_user_role,
                      p.created_at, p.updated_at
               FROM ctc_collab.projects p JOIN ctc_collab.project_members m ON m.project_id=p.id
               WHERE m.user_id=%s OR lower(m.email)=%s ORDER BY p.updated_at DESC""",
            (identity["id"], identity["email"]),
        )
        result = [_row(item) for item in cursor.fetchall()]
        connection.commit()
        return result


@router.post("/projects", status_code=201)
def create_project(body: ProjectCreate, user=Depends(require_authenticated_user)):
    identity = _identity(user)
    project_id = str(uuid.uuid4())
    with closing(_connection()) as connection, _dict_cursor(connection) as cursor:
        cursor.execute(
            "INSERT INTO ctc_collab.projects(id,name,owner_user_id) VALUES(%s,%s,%s) RETURNING *",
            (project_id, body.name, identity["id"]),
        )
        project = _row(cursor.fetchone())
        cursor.execute(
            """INSERT INTO ctc_collab.project_members(project_id,user_id,email,display_name,role)
               VALUES(%s,%s,%s,%s,'owner')""",
            (project_id, identity["id"], identity["email"], identity["name"]),
        )
        _audit(cursor, project_id, identity, "project.created", target_type="project", target_id=project_id, details={"name": body.name})
        connection.commit()
    return {**project, "current_user_role": "owner"}


@router.get("/projects/{project_id}")
def get_project(project_id: uuid.UUID, user=Depends(require_authenticated_user)):
    with closing(_connection()) as connection, _dict_cursor(connection) as cursor:
        member = _membership(cursor, str(project_id), user)
        cursor.execute("SELECT * FROM ctc_collab.projects WHERE id=%s", (str(project_id),))
        project = cursor.fetchone()
        if not project:
            raise HTTPException(status_code=404, detail="Shared project not found")
        cursor.execute(
            """SELECT user_id,email,display_name,role,version,created_at,updated_at
               FROM ctc_collab.project_members WHERE project_id=%s
               ORDER BY CASE role WHEN 'owner' THEN 0 WHEN 'editor' THEN 1 ELSE 2 END, lower(email)""",
            (str(project_id),),
        )
        members = [_row(item) for item in cursor.fetchall()]
        cursor.execute(
            "SELECT id,title,created_by_user_id,created_at,updated_at FROM ctc_collab.chats WHERE project_id=%s ORDER BY updated_at DESC",
            (str(project_id),),
        )
        chats = [_row(item) for item in cursor.fetchall()]
        connection.commit()
    return {**_row(project), "current_user_role": member["role"], "members": members, "chats": chats}


@router.post("/projects/{project_id}/members", status_code=201)
async def add_member(project_id: uuid.UUID, body: MemberCreate, user=Depends(require_authenticated_user)):
    identity = _identity(user)
    with closing(_connection()) as connection, _dict_cursor(connection) as cursor:
        member = _membership(cursor, str(project_id), user)
        _require_role(member, {"owner"})
        _require_active(cursor, str(project_id))
        try:
            cursor.execute(
                """INSERT INTO ctc_collab.project_members(project_id,email,display_name,role)
                   VALUES(%s,%s,%s,%s) RETURNING user_id,email,display_name,role,version,created_at,updated_at""",
                (str(project_id), body.email, body.display_name, body.role),
            )
        except psycopg2.errors.UniqueViolation as error:
            raise HTTPException(status_code=409, detail="This employee is already a project member") from error
        result = _row(cursor.fetchone())
        from collaboration_v3 import _notify
        _notify(cursor, body.email, "project_added", f"{identity['name']} added you to {str(project_id)}", identity,
                project_id=str(project_id), recipient_user_id=result.get("user_id"))
        _audit(cursor, str(project_id), identity, "member.added", target_type="member", target_id=body.email, details={"role": body.role})
        connection.commit()
    await publish_project(str(project_id), {"type": "project.members_changed"})
    return result


@router.patch("/projects/{project_id}/members/{member_email}")
async def update_member(project_id: uuid.UUID, member_email: str, body: MemberUpdate, user=Depends(require_authenticated_user)):
    identity = _identity(user)
    with closing(_connection()) as connection, _dict_cursor(connection) as cursor:
        member = _membership(cursor, str(project_id), user)
        _require_role(member, {"owner"})
        _require_active(cursor, str(project_id))
        cursor.execute("SELECT role,version,user_id,email FROM ctc_collab.project_members WHERE project_id=%s AND lower(email)=%s", (str(project_id), member_email.strip().lower()))
        previous = cursor.fetchone()
        cursor.execute(
            """UPDATE ctc_collab.project_members SET role=%s,version=version+1,updated_at=now()
               WHERE project_id=%s AND lower(email)=%s AND role<>'owner' AND version=%s
               RETURNING user_id,email,display_name,role,version,created_at,updated_at""",
            (body.role, str(project_id), member_email.strip().lower(), body.expected_version),
        )
        result = cursor.fetchone()
        if not result:
            raise HTTPException(status_code=409, detail="Member changed or is not editable; reload before saving")
        from collaboration_v3 import _notify
        _notify(cursor, result["email"], "role_changed", f"{identity['name']} changed your project role to {body.role}", identity,
                project_id=str(project_id), recipient_user_id=result["user_id"])
        _audit(cursor, str(project_id), identity, "member.role_changed", target_type="member", target_id=member_email.lower(), details={"from": previous["role"] if previous else None, "to": body.role})
        connection.commit()
    await publish_project(str(project_id), {"type": "project.members_changed"})
    return _row(result)


@router.delete("/projects/{project_id}/members/{member_email}", status_code=204)
async def remove_member(project_id: uuid.UUID, member_email: str, user=Depends(require_authenticated_user)):
    identity = _identity(user)
    with closing(_connection()) as connection, _dict_cursor(connection) as cursor:
        member = _membership(cursor, str(project_id), user)
        _require_role(member, {"owner"})
        _require_active(cursor, str(project_id))
        cursor.execute(
            "DELETE FROM ctc_collab.project_members WHERE project_id=%s AND lower(email)=%s AND role<>'owner'",
            (str(project_id), member_email.strip().lower()),
        )
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Removable project member not found")
        _audit(cursor, str(project_id), identity, "member.removed", target_type="member", target_id=member_email.lower())
        connection.commit()
    await publish_project(str(project_id), {"type": "project.members_changed"})


@router.post("/projects/{project_id}/chats", status_code=201)
async def create_chat(project_id: uuid.UUID, body: ChatCreate, user=Depends(require_authenticated_user)):
    identity = _identity(user)
    chat_id = str(uuid.uuid4())
    with closing(_connection()) as connection, _dict_cursor(connection) as cursor:
        member = _membership(cursor, str(project_id), user)
        _require_role(member, WRITERS)
        _require_active(cursor, str(project_id))
        cursor.execute(
            """INSERT INTO ctc_collab.chats(id,project_id,title,created_by_user_id)
               VALUES(%s,%s,%s,%s) RETURNING id,project_id,title,created_by_user_id,created_at,updated_at""",
            (chat_id, str(project_id), body.title, identity["id"]),
        )
        result = _row(cursor.fetchone())
        cursor.execute("UPDATE ctc_collab.projects SET updated_at=now() WHERE id=%s", (str(project_id),))
        _audit(cursor, str(project_id), identity, "chat.created", chat_id=chat_id, target_type="chat", target_id=chat_id, details={"title": body.title})
        connection.commit()
    await publish_project(str(project_id), {"type": "chat.created", "chat": result})
    return result


@router.get("/chats/{chat_id}")
def get_chat(chat_id: uuid.UUID, user=Depends(require_authenticated_user)):
    with closing(_connection()) as connection, _dict_cursor(connection) as cursor:
        project_id = _chat_project(cursor, str(chat_id))
        member = _membership(cursor, project_id, user)
        cursor.execute("SELECT id,project_id,title,created_by_user_id,created_at,updated_at FROM ctc_collab.chats WHERE id=%s", (str(chat_id),))
        result = _row(cursor.fetchone())
        connection.commit()
    return {**result, "current_user_role": member["role"]}


@router.get("/chats/{chat_id}/messages")
def list_messages(chat_id: uuid.UUID, after_sequence: int = 0, user=Depends(require_authenticated_user)):
    with closing(_connection()) as connection, _dict_cursor(connection) as cursor:
        project_id = _chat_project(cursor, str(chat_id))
        _membership(cursor, project_id, user)
        cursor.execute(
            """SELECT id,chat_id,sequence,role,sender_user_id,sender_name,sender_email,content,status,created_at,updated_at
               FROM ctc_collab.messages WHERE chat_id=%s AND sequence>%s ORDER BY sequence""",
            (str(chat_id), max(after_sequence, 0)),
        )
        result = [_row(item) for item in cursor.fetchall()]
        connection.commit()
    return result


@router.get("/chats/{chat_id}/sync")
def sync_chat(chat_id: uuid.UUID, after_sequence: int = 0, updated_after: datetime | None = None, user=Depends(require_authenticated_user)):
    """Return inserts and earlier messages changed since the caller's cursor."""
    updated_after = updated_after or datetime.fromtimestamp(0, tz=timezone.utc)
    with closing(_connection()) as connection, _dict_cursor(connection) as cursor:
        project_id = _chat_project(cursor, str(chat_id))
        _membership(cursor, project_id, user)
        cursor.execute(
            """SELECT m.id,m.chat_id,m.sequence,m.role,m.sender_user_id,m.sender_name,m.sender_email,
                      m.content,m.status,m.created_at,m.updated_at,j.id AS ai_job_id,j.status AS ai_job_status
               FROM ctc_collab.messages m LEFT JOIN ctc_collab.ai_jobs j ON j.assistant_message_id=m.id
               WHERE m.chat_id=%s AND (m.sequence>%s OR m.updated_at>%s) ORDER BY m.sequence""",
            (str(chat_id), max(after_sequence, 0), updated_after),
        )
        messages = [_row(item) for item in cursor.fetchall()]
        cursor.execute("SELECT COALESCE(max(sequence),0) AS max_sequence FROM ctc_collab.messages WHERE chat_id=%s", (str(chat_id),))
        max_sequence = cursor.fetchone()["max_sequence"]
        cursor.execute("SELECT now() AS server_time")
        server_time = _row(cursor.fetchone())["server_time"]
        connection.commit()
    return {"messages": messages, "cursor": {"max_sequence": max_sequence, "server_time": server_time}}


@router.get("/projects/{project_id}/activity")
def project_activity(project_id: uuid.UUID, limit: int = 100, user=Depends(require_authenticated_user)):
    with closing(_connection()) as connection, _dict_cursor(connection) as cursor:
        _membership(cursor, str(project_id), user)
        cursor.execute(
            """SELECT id,project_id,chat_id,message_id,actor_user_id,actor_name,actor_email,
                      action,target_type,target_id,details,created_at
               FROM ctc_collab.audit_events WHERE project_id=%s ORDER BY id DESC LIMIT %s""",
            (str(project_id), min(max(limit, 1), 250)),
        )
        result = [_row(item) for item in cursor.fetchall()]
        connection.commit()
    return result


def _create_message_pair(chat_id, user, content, generate_ai):
    identity = _identity(user)
    with closing(_connection()) as connection, _dict_cursor(connection) as cursor:
        project_id = _chat_project(cursor, chat_id)
        member = _membership(cursor, project_id, user)
        _require_role(member, WRITERS)
        _require_active(cursor, project_id)
        cursor.execute("SELECT next_sequence FROM ctc_collab.chats WHERE id=%s FOR UPDATE", (chat_id,))
        sequence = cursor.fetchone()["next_sequence"]
        user_message_id = str(uuid.uuid4())
        assistant_message_id = str(uuid.uuid4()) if generate_ai else None
        cursor.execute(
            """INSERT INTO ctc_collab.messages
               (id,chat_id,sequence,role,sender_user_id,sender_name,sender_email,content,status)
               VALUES(%s,%s,%s,'user',%s,%s,%s,%s,'completed') RETURNING *""",
            (user_message_id, chat_id, sequence, identity["id"], identity["name"], identity["email"], content),
        )
        user_message = _row(cursor.fetchone())
        job_id = None
        if generate_ai:
            cursor.execute(
                """INSERT INTO ctc_collab.messages
                   (id,chat_id,sequence,role,sender_name,content,status)
                   VALUES(%s,%s,%s,'assistant','CTC-ARCH AI','','pending') RETURNING *""",
                (assistant_message_id, chat_id, sequence + 1),
            )
            assistant_message = _row(cursor.fetchone())
            job_id = str(uuid.uuid4())
            cursor.execute(
                """INSERT INTO ctc_collab.ai_jobs
                   (id,project_id,chat_id,user_message_id,assistant_message_id,requested_by_user_id,requested_by_name,requested_by_email)
                   VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",
                (job_id, project_id, chat_id, user_message_id, assistant_message_id, identity["id"], identity["name"], identity["email"]),
            )
        else:
            assistant_message = None
        cursor.execute(
            "UPDATE ctc_collab.chats SET next_sequence=%s,updated_at=now() WHERE id=%s",
            (sequence + (2 if generate_ai else 1), chat_id),
        )
        cursor.execute("UPDATE ctc_collab.projects SET updated_at=now() WHERE id=%s", (project_id,))
        _audit(cursor, project_id, identity, "message.sent", chat_id=chat_id, message_id=user_message_id, target_type="message", target_id=user_message_id)
        if job_id:
            _audit(cursor, project_id, identity, "ai.requested", chat_id=chat_id, message_id=assistant_message_id, target_type="ai_job", target_id=job_id)
        from collaboration_v3 import record_mentions
        mentions = record_mentions(cursor, project_id, chat_id, user_message_id, content, identity)
        connection.commit()
    return identity, user_message, assistant_message, job_id, mentions


@router.post("/chats/{chat_id}/messages", status_code=201)
async def create_message(chat_id: uuid.UUID, body: MessageCreate, user=Depends(require_authenticated_user)):
    from collaboration_jobs import enqueue
    identity, user_message, assistant_message, job_id, mentions = _create_message_pair(str(chat_id), user, body.content, body.generate_ai)
    await publish(str(chat_id), {"type": "message.created", "message": user_message})
    if assistant_message:
        await publish(str(chat_id), {"type": "message.created", "message": assistant_message})
        await enqueue(job_id)
    return {"message": user_message, "assistant_message": assistant_message, "ai_job_id": job_id, "mentions": mentions}


@router.post("/ai-jobs/{job_id}/cancel")
async def cancel_ai_job(job_id: uuid.UUID, user=Depends(require_authenticated_user)):
    identity = _identity(user)
    with closing(_connection()) as connection, _dict_cursor(connection) as cursor:
        cursor.execute("SELECT * FROM ctc_collab.ai_jobs WHERE id=%s", (str(job_id),))
        job = cursor.fetchone()
        if not job:
            raise HTTPException(status_code=404, detail="AI job not found")
        member = _membership(cursor, str(job["project_id"]), user)
        _require_role(member, WRITERS)
        cursor.execute(
            """UPDATE ctc_collab.ai_jobs
               SET cancel_requested=true,
                   status=CASE WHEN status='queued' THEN 'cancelled' ELSE status END,
                   completed_at=CASE WHEN status='queued' THEN now() ELSE completed_at END,
                   updated_at=now()
               WHERE id=%s AND status IN ('queued','running') RETURNING status""",
            (str(job_id),),
        )
        changed = cursor.fetchone()
        if not changed:
            raise HTTPException(status_code=409, detail="AI job is no longer cancellable")
        if changed["status"] == "cancelled":
            cursor.execute(
                "UPDATE ctc_collab.messages SET status='cancelled',updated_at=now() WHERE id=%s",
                (job["assistant_message_id"],),
            )
        _audit(cursor, str(job["project_id"]), identity, "ai.cancel_requested", chat_id=str(job["chat_id"]), message_id=str(job["assistant_message_id"]), target_type="ai_job", target_id=job_id)
        connection.commit()
    if changed["status"] == "cancelled":
        await publish(str(job["chat_id"]), {"type": "message.cancelled", "message_id": str(job["assistant_message_id"]), "content": ""})
    return {"status": changed["status"]}


@router.post("/ai-jobs/{job_id}/retry")
async def retry_ai_job(job_id: uuid.UUID, user=Depends(require_authenticated_user)):
    from collaboration_jobs import enqueue
    identity = _identity(user)
    with closing(_connection()) as connection, _dict_cursor(connection) as cursor:
        cursor.execute("SELECT * FROM ctc_collab.ai_jobs WHERE id=%s FOR UPDATE", (str(job_id),))
        job = cursor.fetchone()
        if not job:
            raise HTTPException(status_code=404, detail="AI job not found")
        member = _membership(cursor, str(job["project_id"]), user)
        _require_role(member, WRITERS)
        if job["status"] not in {"failed", "cancelled"}:
            raise HTTPException(status_code=409, detail="Only failed or cancelled AI jobs can be retried")
        cursor.execute("UPDATE ctc_collab.ai_jobs SET status='queued',attempts=0,cancel_requested=false,last_error=NULL,completed_at=NULL,updated_at=now() WHERE id=%s", (str(job_id),))
        cursor.execute("UPDATE ctc_collab.messages SET content='',status='pending',updated_at=now() WHERE id=%s", (job["assistant_message_id"],))
        _audit(cursor, str(job["project_id"]), identity, "ai.retried", chat_id=str(job["chat_id"]), message_id=str(job["assistant_message_id"]), target_type="ai_job", target_id=job_id)
        connection.commit()
    await enqueue(str(job_id))
    return {"status": "queued"}


def _redis():
    return redis.from_url(os.getenv("REDIS_URL", "redis://redis:6379/0"), decode_responses=True, socket_connect_timeout=2)


def _channel(chat_id):
    return f"ctc:collab:chat:{chat_id}"


def _project_channel(project_id):
    return f"ctc:collab:project:{project_id}"


async def publish(chat_id, event):
    client = _redis()
    try:
        await client.publish(_channel(chat_id), json.dumps(event))
    except Exception:
        log.warning("Redis publish unavailable; PostgreSQL state remains authoritative", exc_info=True)
    finally:
        try:
            await client.aclose()
        except Exception:
            pass


async def publish_project(project_id, event):
    client = _redis()
    try:
        await client.publish(_project_channel(project_id), json.dumps(event))
    except Exception:
        log.warning("Redis project publish unavailable; PostgreSQL remains authoritative", exc_info=True)
    finally:
        try:
            await client.aclose()
        except Exception:
            pass


async def _presence(client, key):
    now = time.time()
    values = await client.hgetall(key)
    present, stale = {}, []
    for connection_id, raw in values.items():
        try:
            value = json.loads(raw)
            if now - value["last_seen"] <= PRESENCE_TTL_SECONDS:
                present[value["user_id"]] = {
                    field: value.get(field)
                    for field in ("user_id", "name", "email", "scope", "project_id", "chat_id")
                }
            else:
                stale.append(connection_id)
        except (ValueError, KeyError, TypeError):
            stale.append(connection_id)
    if stale:
        await client.hdel(key, *stale)
    return list(present.values())


async def _typing_users(client, chat_id):
    key = f"ctc:collab:typing:{chat_id}"
    now = time.time()
    values = await client.hgetall(key)
    users, stale = [], []
    for user_id, raw in values.items():
        try:
            value = json.loads(raw)
            if value["expires_at"] > now:
                users.append({field: value[field] for field in ("user_id", "name")})
            else:
                stale.append(user_id)
        except (ValueError, KeyError, TypeError):
            stale.append(user_id)
    if stale:
        await client.hdel(key, *stale)
    return users


async def _expire_typing(chat_id, user_id, expected_expiry):
    await asyncio.sleep(max(expected_expiry - time.time(), 0) + 0.1)
    client = _redis()
    try:
        key = f"ctc:collab:typing:{chat_id}"
        raw = await client.hget(key, user_id)
        if raw and json.loads(raw).get("expires_at") <= time.time():
            await client.hdel(key, user_id)
            await publish(chat_id, {"type": "typing", "users": await _typing_users(client, chat_id)})
    except Exception:
        log.warning("Could not expire collaboration typing state", exc_info=True)
    finally:
        await client.aclose()


@router.websocket("/projects/{project_id}/ws")
async def project_websocket(websocket: WebSocket, project_id: uuid.UUID):
    """Notify open project views when chats or memberships change."""
    await websocket.accept()
    client = _redis()
    pubsub = client.pubsub()
    forward_task = None
    connection_id = None
    identity = None
    presence_key = f"ctc:collab:presence:project:{project_id}"

    async def forward_events():
        async for item in pubsub.listen():
            if item["type"] == "message":
                try:
                    await asyncio.to_thread(_authorize_member, str(project_id), user)
                except HTTPException:
                    await websocket.close(code=4403, reason="Project membership required")
                    return
                await websocket.send_text(item["data"])

    try:
        authentication = await asyncio.wait_for(websocket.receive_json(), timeout=10)
        if authentication.get("type") != "authenticate":
            await websocket.close(code=4401, reason="Authenticate first")
            return
        try:
            user = await asyncio.to_thread(authenticate_token, authentication.get("token", ""))
            identity = _identity(user)
            with closing(_connection()) as connection, _dict_cursor(connection) as cursor:
                member = _membership(cursor, str(project_id), user)
                connection.commit()
        except HTTPException as error:
            await websocket.close(code=4403, reason=error.detail)
            return
        await pubsub.subscribe(_project_channel(str(project_id)))
        forward_task = asyncio.create_task(forward_events())
        connection_id = str(uuid.uuid4())
        presence_value = {
            "user_id": identity["id"], "name": identity["name"], "email": identity["email"],
            "scope": "project", "project_id": str(project_id), "chat_id": None, "last_seen": time.time(),
        }
        await client.hset(presence_key, connection_id, json.dumps(presence_value))
        await client.expire(presence_key, PRESENCE_TTL_SECONDS * 2)
        await publish_project(str(project_id), {"type": "project.user_joined", "user": identity})
        await publish_project(str(project_id), {"type": "project.presence", "users": await _presence(client, presence_key)})
        await websocket.send_json({"type": "project.joined", "project_id": str(project_id), "role": member["role"]})
        while True:
            event = await websocket.receive_json()
            if event.get("type") == "heartbeat":
                presence_value["last_seen"] = time.time()
                await client.hset(presence_key, connection_id, json.dumps(presence_value))
                await client.expire(presence_key, PRESENCE_TTL_SECONDS * 2)
                await publish_project(str(project_id), {"type": "project.presence", "users": await _presence(client, presence_key)})
                await websocket.send_json({"type": "heartbeat_ack"})
    except (WebSocketDisconnect, asyncio.TimeoutError, RuntimeError):
        pass
    finally:
        if forward_task:
            forward_task.cancel()
        if connection_id:
            try:
                await client.hdel(presence_key, connection_id)
                await publish_project(str(project_id), {"type": "project.user_left", "user": identity})
                await publish_project(str(project_id), {"type": "project.presence", "users": await _presence(client, presence_key)})
            except Exception:
                log.warning("Could not update project presence on disconnect", exc_info=True)
        await pubsub.aclose()
        await client.aclose()


@router.websocket("/ws")
async def collaboration_websocket(websocket: WebSocket):
    await websocket.accept()
    client = _redis()
    pubsub = client.pubsub()
    forward_task = None
    chat_id = connection_id = project_id = None
    identity = None

    async def forward_events():
        async for item in pubsub.listen():
            if item["type"] == "message":
                try:
                    await asyncio.to_thread(_authorize_member, project_id, user)
                except HTTPException:
                    await websocket.close(code=4403, reason="Project membership required")
                    return
                await websocket.send_text(item["data"])

    try:
        authentication = await asyncio.wait_for(websocket.receive_json(), timeout=10)
        if authentication.get("type") != "authenticate":
            await websocket.close(code=4401, reason="Authenticate first")
            return
        try:
            user = await asyncio.to_thread(authenticate_token, authentication.get("token", ""))
        except HTTPException as error:
            await websocket.close(code=4401 if error.status_code == 401 else 4503, reason=error.detail)
            return
        identity = _identity(user)
        await websocket.send_json({"type": "authenticated", "user": identity})

        join = await asyncio.wait_for(websocket.receive_json(), timeout=15)
        if join.get("type") != "join_chat":
            await websocket.close(code=4400, reason="Join a chat after authenticating")
            return
        try:
            chat_id = str(uuid.UUID(join.get("chat_id", "")))
            with closing(_connection()) as connection, _dict_cursor(connection) as cursor:
                project_id = _chat_project(cursor, chat_id)
                member = _membership(cursor, project_id, user)
                connection.commit()
        except (ValueError, HTTPException) as error:
            await websocket.close(code=4403, reason=getattr(error, "detail", "Invalid chat"))
            return

        connection_id = str(uuid.uuid4())
        presence_key = f"ctc:collab:presence:chat:{chat_id}"
        presence_value = {
            "user_id": identity["id"], "name": identity["name"], "email": identity["email"],
            "scope": "chat", "project_id": project_id, "chat_id": chat_id, "last_seen": time.time(),
        }
        await pubsub.subscribe(_channel(chat_id))
        forward_task = asyncio.create_task(forward_events())
        await client.hset(presence_key, connection_id, json.dumps(presence_value))
        await client.expire(presence_key, PRESENCE_TTL_SECONDS * 2)
        await publish(chat_id, {"type": "user.joined", "user": identity})
        await publish(chat_id, {"type": "presence", "users": await _presence(client, presence_key)})
        await websocket.send_json({"type": "joined", "chat_id": chat_id, "role": member["role"]})

        while True:
            event = await websocket.receive_json()
            event_type = event.get("type")
            if event_type == "heartbeat":
                presence_value["last_seen"] = time.time()
                await client.hset(presence_key, connection_id, json.dumps(presence_value))
                await client.expire(presence_key, PRESENCE_TTL_SECONDS * 2)
                await publish(chat_id, {"type": "presence", "users": await _presence(client, presence_key)})
                await websocket.send_json({"type": "heartbeat_ack"})
            elif event_type == "typing":
                try:
                    member = await asyncio.to_thread(_authorize_member, project_id, user)
                except HTTPException:
                    await websocket.close(code=4403, reason="Project membership required")
                    return
                if member["role"] not in WRITERS:
                    await websocket.send_json({"type": "error", "detail": "Viewer cannot type in this chat"})
                    continue
                typing_key = f"ctc:collab:typing:{chat_id}"
                if bool(event.get("active")):
                    expires_at = time.time() + 4
                    await client.hset(typing_key, identity["id"], json.dumps({
                        "user_id": identity["id"], "name": identity["name"], "expires_at": expires_at,
                    }))
                    await client.expire(typing_key, 10)
                    asyncio.create_task(_expire_typing(chat_id, identity["id"], expires_at))
                else:
                    await client.hdel(typing_key, identity["id"])
                await publish(chat_id, {"type": "typing", "users": await _typing_users(client, chat_id)})
    except (WebSocketDisconnect, asyncio.TimeoutError, RuntimeError):
        pass
    finally:
        if forward_task:
            forward_task.cancel()
        if chat_id and connection_id:
            try:
                await client.hdel(f"ctc:collab:presence:chat:{chat_id}", connection_id)
                await client.hdel(f"ctc:collab:typing:{chat_id}", identity["id"])
                await publish(chat_id, {"type": "user.left", "user": identity})
                await publish(chat_id, {"type": "presence", "users": await _presence(client, f"ctc:collab:presence:chat:{chat_id}")})
                await publish(chat_id, {"type": "typing", "users": await _typing_users(client, chat_id)})
            except Exception:
                log.warning("Could not update collaboration presence on disconnect", exc_info=True)
        await pubsub.aclose()
        await client.aclose()
