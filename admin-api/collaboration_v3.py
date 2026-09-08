"""Collaboration V3: durable employee features and lifecycle controls."""

import os
import re
import uuid
from contextlib import closing
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from auth import require_admin_user, require_authenticated_user
from collaboration import (
    WRITERS, _audit, _chat_project, _connection, _dict_cursor, _identity,
    _membership, _require_active, _require_role, _row, publish, publish_project,
)

router = APIRouter(prefix="/collaboration", tags=["collaboration-v3"])
admin_router = APIRouter(prefix="/admin/collaboration", tags=["collaboration-admin"], dependencies=[Depends(require_admin_user)])
FILES_ROOT = Path(os.getenv("COLLABORATION_FILES_PATH", "/data/collaboration-files"))
MAX_FILE_BYTES = 25 * 1024 * 1024
MENTION_PATTERN = re.compile(r"(?<![\w@])@([A-Za-z0-9._+\-@]+)")


def _notify(cursor, recipient_email, kind, title, identity, *, recipient_user_id=None, project_id=None, chat_id=None, message_id=None):
    notification_id = str(uuid.uuid4())
    cursor.execute(
        """INSERT INTO ctc_collab.notifications
           (id,recipient_user_id,recipient_email,kind,title,project_id,chat_id,message_id,actor_user_id,actor_name)
           VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (notification_id, recipient_user_id, recipient_email.lower(), kind, title, project_id, chat_id, message_id, identity["id"], identity["name"]),
    )
    return notification_id


def record_mentions(cursor, project_id, chat_id, message_id, content, identity):
    """Resolve mentions only against unique project-member aliases."""
    tokens = {token.casefold() for token in MENTION_PATTERN.findall(content)}
    if not tokens:
        return []
    cursor.execute("SELECT user_id,email,display_name FROM ctc_collab.project_members WHERE project_id=%s", (project_id,))
    aliases = {}
    for member in cursor.fetchall():
        candidates = {member["email"].casefold(), member["email"].split("@", 1)[0].casefold()}
        if member["display_name"]:
            candidates.add(member["display_name"].split()[0].casefold())
        for alias in candidates:
            aliases.setdefault(alias, []).append(member)
    resolved = []
    for token in tokens:
        matches = aliases.get(token, [])
        if len(matches) != 1:
            continue
        member = matches[0]
        cursor.execute(
            """INSERT INTO ctc_collab.message_mentions(message_id,mentioned_user_id,mentioned_email)
               VALUES(%s,%s,%s) ON CONFLICT DO NOTHING""",
            (message_id, member["user_id"], member["email"]),
        )
        if cursor.rowcount and member["user_id"] != identity["id"]:
            _notify(cursor, member["email"], "mention", f"{identity['name']} mentioned you", identity,
                    recipient_user_id=member["user_id"], project_id=project_id, chat_id=chat_id, message_id=message_id)
            resolved.append(member["email"])
    return resolved


class VersionedName(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    expected_version: int = Field(ge=1)


class ExpectedVersion(BaseModel):
    expected_version: int = Field(ge=1)


class TransferOwner(ExpectedVersion):
    member_email: str = Field(min_length=3, max_length=320)


@router.patch("/projects/{project_id}")
async def rename_project(project_id: uuid.UUID, body: VersionedName, user=Depends(require_authenticated_user)):
    identity = _identity(user)
    name = body.name.strip()
    if not name:
        raise HTTPException(422, "Project name cannot be empty")
    with closing(_connection()) as connection, _dict_cursor(connection) as cursor:
        member = _membership(cursor, str(project_id), user)
        _require_role(member, {"owner"})
        cursor.execute("UPDATE ctc_collab.projects SET name=%s,version=version+1,updated_at=now() WHERE id=%s AND version=%s RETURNING *", (name, str(project_id), body.expected_version))
        project = cursor.fetchone()
        if not project:
            raise HTTPException(409, "Project changed; reload before saving")
        _audit(cursor, str(project_id), identity, "project.renamed", target_type="project", target_id=project_id, details={"name": name})
        connection.commit()
    await publish_project(str(project_id), {"type": "project.updated", "project": _row(project)})
    return _row(project)


async def _set_archived(project_id, body, user, archived):
    identity = _identity(user)
    with closing(_connection()) as connection, _dict_cursor(connection) as cursor:
        member = _membership(cursor, str(project_id), user)
        _require_role(member, {"owner"})
        cursor.execute(
            f"UPDATE ctc_collab.projects SET archived_at={'now()' if archived else 'NULL'},version=version+1,updated_at=now() WHERE id=%s AND version=%s RETURNING *",
            (str(project_id), body.expected_version),
        )
        project = cursor.fetchone()
        if not project:
            raise HTTPException(409, "Project changed; reload before saving")
        _audit(cursor, str(project_id), identity, f"project.{'archived' if archived else 'restored'}", target_type="project", target_id=project_id)
        connection.commit()
    await publish_project(str(project_id), {"type": "project.updated", "project": _row(project)})
    return _row(project)


@router.post("/projects/{project_id}/archive")
async def archive_project(project_id: uuid.UUID, body: ExpectedVersion, user=Depends(require_authenticated_user)):
    return await _set_archived(project_id, body, user, True)


@router.post("/projects/{project_id}/restore")
async def restore_project(project_id: uuid.UUID, body: ExpectedVersion, user=Depends(require_authenticated_user)):
    return await _set_archived(project_id, body, user, False)


@router.post("/projects/{project_id}/transfer-ownership")
async def transfer_ownership(project_id: uuid.UUID, body: TransferOwner, user=Depends(require_authenticated_user)):
    identity = _identity(user)
    target_email = body.member_email.strip().lower()
    with closing(_connection()) as connection, _dict_cursor(connection) as cursor:
        member = _membership(cursor, str(project_id), user, lock=True)
        _require_role(member, {"owner"})
        cursor.execute("SELECT * FROM ctc_collab.projects WHERE id=%s AND version=%s FOR UPDATE", (str(project_id), body.expected_version))
        if not cursor.fetchone():
            raise HTTPException(409, "Project changed; reload before saving")
        cursor.execute("SELECT user_id,email FROM ctc_collab.project_members WHERE project_id=%s AND lower(email)=%s AND role<>'owner' FOR UPDATE", (str(project_id), target_email))
        target = cursor.fetchone()
        if not target or not target["user_id"]:
            raise HTTPException(409, "The new owner must have signed in and joined this project")
        cursor.execute("UPDATE ctc_collab.project_members SET role='editor',version=version+1,updated_at=now() WHERE project_id=%s AND role='owner'", (str(project_id),))
        cursor.execute("UPDATE ctc_collab.project_members SET role='owner',version=version+1,updated_at=now() WHERE project_id=%s AND lower(email)=%s", (str(project_id), target_email))
        cursor.execute("UPDATE ctc_collab.projects SET owner_user_id=%s,version=version+1,updated_at=now() WHERE id=%s RETURNING *", (target["user_id"], str(project_id)))
        project = cursor.fetchone()
        _audit(cursor, str(project_id), identity, "project.ownership_transferred", target_type="member", target_id=target_email)
        _notify(cursor, target_email, "ownership", f"{identity['name']} transferred project ownership to you", identity, recipient_user_id=target["user_id"], project_id=str(project_id))
        connection.commit()
    await publish_project(str(project_id), {"type": "project.members_changed"})
    return _row(project)


@router.get("/notifications")
def notifications(user=Depends(require_authenticated_user)):
    identity = _identity(user)
    with closing(_connection()) as connection, _dict_cursor(connection) as cursor:
        cursor.execute("""UPDATE ctc_collab.notifications SET recipient_user_id=%s
                          WHERE recipient_user_id IS NULL AND lower(recipient_email)=%s""", (identity["id"], identity["email"]))
        cursor.execute("""SELECT * FROM ctc_collab.notifications
                          WHERE recipient_user_id=%s OR lower(recipient_email)=%s ORDER BY created_at DESC LIMIT 200""", (identity["id"], identity["email"]))
        result = [_row(row) for row in cursor.fetchall()]
        connection.commit()
    return result


@router.post("/notifications/{notification_id}/read")
def read_notification(notification_id: uuid.UUID, user=Depends(require_authenticated_user)):
    identity = _identity(user)
    with closing(_connection()) as connection, _dict_cursor(connection) as cursor:
        cursor.execute("""UPDATE ctc_collab.notifications SET read_at=COALESCE(read_at,now())
                          WHERE id=%s AND (recipient_user_id=%s OR lower(recipient_email)=%s) RETURNING *""", (str(notification_id), identity["id"], identity["email"]))
        row = cursor.fetchone()
        if not row:
            raise HTTPException(404, "Notification not found")
        connection.commit()
    return _row(row)


@router.post("/chats/{chat_id}/read")
def mark_chat_read(chat_id: uuid.UUID, user=Depends(require_authenticated_user)):
    identity = _identity(user)
    with closing(_connection()) as connection, _dict_cursor(connection) as cursor:
        project_id = _chat_project(cursor, str(chat_id)); _membership(cursor, project_id, user)
        cursor.execute("SELECT COALESCE(max(sequence),0) AS sequence FROM ctc_collab.messages WHERE chat_id=%s", (str(chat_id),))
        sequence = cursor.fetchone()["sequence"]
        cursor.execute("""INSERT INTO ctc_collab.chat_reads(chat_id,user_id,last_read_sequence) VALUES(%s,%s,%s)
                          ON CONFLICT(chat_id,user_id) DO UPDATE SET last_read_sequence=GREATEST(ctc_collab.chat_reads.last_read_sequence,excluded.last_read_sequence),updated_at=now()""", (str(chat_id), identity["id"], sequence))
        connection.commit()
    return {"last_read_sequence": sequence}


@router.get("/unread")
def unread_counts(user=Depends(require_authenticated_user)):
    identity = _identity(user)
    with closing(_connection()) as connection, _dict_cursor(connection) as cursor:
        cursor.execute("""SELECT c.project_id,c.id AS chat_id,count(m.id) AS unread
                          FROM ctc_collab.chats c JOIN ctc_collab.project_members pm ON pm.project_id=c.project_id
                          LEFT JOIN ctc_collab.chat_reads r ON r.chat_id=c.id AND r.user_id=%s
                          LEFT JOIN ctc_collab.messages m ON m.chat_id=c.id AND m.sequence>COALESCE(r.last_read_sequence,0)
                              AND COALESCE(m.sender_user_id,'')<>%s
                          WHERE pm.user_id=%s OR lower(pm.email)=%s GROUP BY c.project_id,c.id""", (identity["id"], identity["id"], identity["id"], identity["email"]))
        chats = [_row(row) for row in cursor.fetchall()]
        cursor.execute("SELECT count(*) AS count FROM ctc_collab.notifications WHERE (recipient_user_id=%s OR lower(recipient_email)=%s) AND read_at IS NULL", (identity["id"], identity["email"]))
        notification_count = cursor.fetchone()["count"]
        connection.commit()
    projects = {}
    for chat in chats:
        projects[chat["project_id"]] = projects.get(chat["project_id"], 0) + chat["unread"]
    return {"chats": {item["chat_id"]: item["unread"] for item in chats}, "projects": projects, "notifications": notification_count}


@router.get("/messages/{message_id}/reactions")
def list_reactions(message_id: uuid.UUID, user=Depends(require_authenticated_user)):
    with closing(_connection()) as connection, _dict_cursor(connection) as cursor:
        cursor.execute("SELECT chat_id FROM ctc_collab.messages WHERE id=%s", (str(message_id),)); message = cursor.fetchone()
        if not message: raise HTTPException(404, "Message not found")
        project_id = _chat_project(cursor, str(message["chat_id"])); _membership(cursor, project_id, user)
        _require_active(cursor, project_id)
        cursor.execute("SELECT emoji,user_id,user_name,created_at FROM ctc_collab.message_reactions WHERE message_id=%s ORDER BY created_at", (str(message_id),))
        return [_row(row) for row in cursor.fetchall()]


@router.put("/messages/{message_id}/reactions/{emoji}")
async def add_reaction(message_id: uuid.UUID, emoji: str, user=Depends(require_authenticated_user)):
    if emoji not in {"❤️", "✅", "👍", "👀"}: raise HTTPException(422, "Unsupported reaction")
    identity = _identity(user)
    with closing(_connection()) as connection, _dict_cursor(connection) as cursor:
        cursor.execute("SELECT chat_id FROM ctc_collab.messages WHERE id=%s", (str(message_id),)); message = cursor.fetchone()
        if not message: raise HTTPException(404, "Message not found")
        project_id = _chat_project(cursor, str(message["chat_id"])); _membership(cursor, project_id, user)
        cursor.execute("""INSERT INTO ctc_collab.message_reactions(message_id,user_id,user_name,emoji) VALUES(%s,%s,%s,%s)
                          ON CONFLICT DO NOTHING""", (str(message_id), identity["id"], identity["name"], emoji))
        connection.commit()
    await publish(str(message["chat_id"]), {"type": "reaction.changed", "message_id": str(message_id)})
    return {"status": "added"}


@router.delete("/messages/{message_id}/reactions/{emoji}", status_code=204)
async def remove_reaction(message_id: uuid.UUID, emoji: str, user=Depends(require_authenticated_user)):
    identity = _identity(user)
    with closing(_connection()) as connection, _dict_cursor(connection) as cursor:
        cursor.execute("SELECT chat_id FROM ctc_collab.messages WHERE id=%s", (str(message_id),)); message = cursor.fetchone()
        if not message: raise HTTPException(404, "Message not found")
        project_id = _chat_project(cursor, str(message["chat_id"])); _membership(cursor, project_id, user)
        _require_active(cursor, project_id)
        cursor.execute("DELETE FROM ctc_collab.message_reactions WHERE message_id=%s AND user_id=%s AND emoji=%s", (str(message_id), identity["id"], emoji))
        connection.commit()
    await publish(str(message["chat_id"]), {"type": "reaction.changed", "message_id": str(message_id)})


@router.get("/projects/{project_id}/files")
def list_files(project_id: uuid.UUID, user=Depends(require_authenticated_user)):
    with closing(_connection()) as connection, _dict_cursor(connection) as cursor:
        _membership(cursor, str(project_id), user)
        cursor.execute("SELECT id,project_id,original_name,content_type,size_bytes,version,uploaded_by_user_id,uploaded_by_name,created_at,updated_at FROM ctc_collab.project_files WHERE project_id=%s ORDER BY created_at DESC", (str(project_id),))
        return [_row(row) for row in cursor.fetchall()]


@router.post("/projects/{project_id}/files", status_code=201)
async def upload_file(project_id: uuid.UUID, upload: UploadFile = File(...), user=Depends(require_authenticated_user)):
    identity = _identity(user); file_id = str(uuid.uuid4()); storage_name = file_id
    content = await upload.read(MAX_FILE_BYTES + 1)
    if len(content) > MAX_FILE_BYTES: raise HTTPException(413, "File exceeds 25 MB")
    original_name = Path(upload.filename or "file").name[:255]
    FILES_ROOT.mkdir(parents=True, exist_ok=True)
    with closing(_connection()) as connection, _dict_cursor(connection) as cursor:
        member = _membership(cursor, str(project_id), user); _require_role(member, WRITERS)
        _require_active(cursor, str(project_id))
        path = FILES_ROOT / storage_name
        try:
            path.write_bytes(content)
            cursor.execute("""INSERT INTO ctc_collab.project_files(id,project_id,storage_name,original_name,content_type,size_bytes,uploaded_by_user_id,uploaded_by_name)
                              VALUES(%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""", (file_id, str(project_id), storage_name, original_name, upload.content_type or "application/octet-stream", len(content), identity["id"], identity["name"]))
            result = cursor.fetchone()
            _audit(cursor, str(project_id), identity, "file.added", target_type="file", target_id=file_id, details={"name": original_name, "size_bytes": len(content)})
            connection.commit()
        except Exception:
            path.unlink(missing_ok=True); raise
    await publish_project(str(project_id), {"type": "file.added", "file": _row(result)})
    return _row(result)


@router.get("/files/{file_id}")
def download_file(file_id: uuid.UUID, user=Depends(require_authenticated_user)):
    with closing(_connection()) as connection, _dict_cursor(connection) as cursor:
        cursor.execute("SELECT * FROM ctc_collab.project_files WHERE id=%s", (str(file_id),)); item = cursor.fetchone()
        if not item: raise HTTPException(404, "File not found")
        _membership(cursor, str(item["project_id"]), user)
    path = FILES_ROOT / item["storage_name"]
    if not path.is_file(): raise HTTPException(410, "Stored file is unavailable")
    return FileResponse(path, media_type=item["content_type"], filename=item["original_name"])


@router.delete("/files/{file_id}", status_code=204)
async def delete_file(file_id: uuid.UUID, user=Depends(require_authenticated_user)):
    identity = _identity(user)
    with closing(_connection()) as connection, _dict_cursor(connection) as cursor:
        cursor.execute("SELECT * FROM ctc_collab.project_files WHERE id=%s FOR UPDATE", (str(file_id),)); item = cursor.fetchone()
        if not item: raise HTTPException(404, "File not found")
        member = _membership(cursor, str(item["project_id"]), user); _require_role(member, WRITERS)
        _require_active(cursor, str(item["project_id"]))
        cursor.execute("DELETE FROM ctc_collab.project_files WHERE id=%s", (str(file_id),))
        _audit(cursor, str(item["project_id"]), identity, "file.removed", target_type="file", target_id=file_id, details={"name": item["original_name"]})
        connection.commit()
    (FILES_ROOT / item["storage_name"]).unlink(missing_ok=True)
    await publish_project(str(item["project_id"]), {"type": "file.removed", "file_id": str(file_id)})


@admin_router.get("/analytics")
def collaboration_analytics():
    with closing(_connection()) as connection, _dict_cursor(connection) as cursor:
        cursor.execute("SELECT count(*) FILTER (WHERE archived_at IS NULL) active_projects,count(*) FILTER (WHERE archived_at IS NOT NULL) archived_projects FROM ctc_collab.projects"); totals = _row(cursor.fetchone())
        cursor.execute("SELECT count(*) memberships FROM ctc_collab.project_members"); totals.update(_row(cursor.fetchone()))
        cursor.execute("SELECT count(*) shared_chats FROM ctc_collab.chats"); totals.update(_row(cursor.fetchone()))
        cursor.execute("SELECT count(*) shared_messages FROM ctc_collab.messages WHERE role='user'"); totals.update(_row(cursor.fetchone()))
        cursor.execute("SELECT count(*) ai_requests FROM ctc_collab.ai_jobs"); totals.update(_row(cursor.fetchone()))
        cursor.execute("""SELECT project_id,count(*) ai_requests FROM ctc_collab.ai_jobs GROUP BY project_id ORDER BY count(*) DESC"""); by_project = [_row(row) for row in cursor.fetchall()]
        cursor.execute("""SELECT requested_by_user_id user_id,requested_by_name name,count(*) ai_requests FROM ctc_collab.ai_jobs GROUP BY requested_by_user_id,requested_by_name ORDER BY count(*) DESC"""); by_employee = [_row(row) for row in cursor.fetchall()]
    return {"totals": totals, "ai_by_project": by_project, "ai_by_employee": by_employee,
            "cost_note": "Project cost is not reported because LiteLLM spend rows do not contain a verified collaboration project ID."}
