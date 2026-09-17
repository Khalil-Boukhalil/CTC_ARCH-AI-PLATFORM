"""Durable shared-chat AI worker. PostgreSQL owns jobs; Redis only wakes workers."""

import asyncio
import json
import logging
import os
import time
from contextlib import closing

import httpx

from collaboration import _connection, _dict_cursor, _row, publish


log = logging.getLogger(__name__)
QUEUE_KEY = "ctc:collab:ai:queue"
STALE_JOB_SECONDS = 300


def claim_job(job_id=None):
    """Atomically claim one queued job; duplicate Redis entries are harmless."""
    with closing(_connection()) as connection, _dict_cursor(connection) as cursor:
        if job_id:
            cursor.execute(
                """SELECT * FROM ctc_collab.ai_jobs
                   WHERE id=%s AND status='queued' AND cancel_requested=false
                   FOR UPDATE SKIP LOCKED""",
                (job_id,),
            )
        else:
            cursor.execute(
                """SELECT * FROM ctc_collab.ai_jobs
                   WHERE status='queued' AND cancel_requested=false
                   ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1"""
            )
        job = cursor.fetchone()
        if not job:
            connection.commit()
            return None
        cursor.execute(
            """UPDATE ctc_collab.ai_jobs
               SET status='running', attempts=attempts+1, locked_at=now(), updated_at=now()
               WHERE id=%s RETURNING *""",
            (job["id"],),
        )
        result = _row(cursor.fetchone())
        connection.commit()
        return result


def recover_stale_jobs(force=False):
    with closing(_connection()) as connection, connection.cursor() as cursor:
        cursor.execute(
            """UPDATE ctc_collab.ai_jobs
               SET status=CASE WHEN attempts < max_attempts THEN 'queued' ELSE 'failed' END,
                   last_error='Worker interrupted before completion', locked_at=NULL, updated_at=now()
               WHERE status='running' AND (%s OR locked_at < now() - (%s * interval '1 second'))""",
            (force, STALE_JOB_SECONDS),
        )
        cursor.execute(
            """UPDATE ctc_collab.messages m SET status='failed',updated_at=now()
               FROM ctc_collab.ai_jobs j
               WHERE j.assistant_message_id=m.id AND j.status='failed' AND m.status IN ('pending','streaming')"""
        )
        connection.commit()


def _history(job):
    with closing(_connection()) as connection, _dict_cursor(connection) as cursor:
        cursor.execute("SELECT sequence FROM ctc_collab.messages WHERE id=%s", (job["user_message_id"],))
        message = cursor.fetchone()
        if not message:
            raise RuntimeError("User message no longer exists")
        cursor.execute(
            """SELECT role,content FROM ctc_collab.messages
               WHERE chat_id=%s AND sequence<=%s AND status='completed' AND content<>''
               ORDER BY sequence""",
            (job["chat_id"], message["sequence"]),
        )
        return [dict(item) for item in cursor.fetchall()]


def _cancel_requested(job_id):
    with closing(_connection()) as connection, connection.cursor() as cursor:
        cursor.execute("SELECT cancel_requested FROM ctc_collab.ai_jobs WHERE id=%s", (job_id,))
        row = cursor.fetchone()
        return not row or row[0]


def _checkpoint(job, content, message_status="streaming"):
    with closing(_connection()) as connection, connection.cursor() as cursor:
        cursor.execute(
            "UPDATE ctc_collab.messages SET content=%s,status=%s,updated_at=now() WHERE id=%s",
            (content, message_status, job["assistant_message_id"]),
        )
        connection.commit()


def _finish(job, content, job_status, message_status, error=None):
    with closing(_connection()) as connection, connection.cursor() as cursor:
        cursor.execute(
            "UPDATE ctc_collab.messages SET content=%s,status=%s,updated_at=now() WHERE id=%s",
            (content, message_status, job["assistant_message_id"]),
        )
        cursor.execute(
            """UPDATE ctc_collab.ai_jobs SET status=%s,last_error=%s,locked_at=NULL,
               updated_at=now(),completed_at=CASE WHEN %s IN ('completed','cancelled') THEN now() ELSE completed_at END
               WHERE id=%s""",
            (job_status, error, job_status, job["id"]),
        )
        cursor.execute(
            """INSERT INTO ctc_collab.audit_events
               (project_id,chat_id,message_id,actor_user_id,actor_name,actor_email,action,target_type,target_id,details)
               VALUES(%s,%s,%s,%s,%s,%s,%s,'ai_job',%s,%s::jsonb)""",
            (
                job["project_id"], job["chat_id"], job["assistant_message_id"],
                job["requested_by_user_id"], job["requested_by_name"], job["requested_by_email"],
                f"ai.{job_status}", job["id"], json.dumps({"attempts": job["attempts"], "error": error}),
            ),
        )
        connection.commit()


def _retry_or_fail(job, content, error):
    retry = int(job["attempts"]) < int(job["max_attempts"]) and not _cancel_requested(job["id"])
    if retry:
        with closing(_connection()) as connection, connection.cursor() as cursor:
            cursor.execute(
                "UPDATE ctc_collab.ai_jobs SET status='queued',last_error=%s,locked_at=NULL,updated_at=now() WHERE id=%s",
                (error[:2000], job["id"]),
            )
            cursor.execute(
                "UPDATE ctc_collab.messages SET content=%s,status='pending',updated_at=now() WHERE id=%s",
                (content, job["assistant_message_id"]),
            )
            connection.commit()
        return True
    failure = content or "The AI response could not be completed. You can retry it."
    _finish(job, failure, "failed", "failed", error[:2000])
    return False


async def execute_job(job):
    content = ""
    try:
        _checkpoint(job, "", "streaming")
        await publish(job["chat_id"], {"type": "message.state", "message_id": job["assistant_message_id"], "status": "streaming", "content": ""})
        headers = {
            "Authorization": f"Bearer {os.environ['CTC_INTERNAL_API_KEY']}",
            "x-openwebui-user-id": job["requested_by_user_id"],
            "x-openwebui-user-name": job["requested_by_name"],
            "x-openwebui-user-email": job["requested_by_email"],
            "x-request-id": f"collab-{job['assistant_message_id']}",
        }
        payload = {"model": "ctc-arch-auto", "stream": True, "messages": _history(job)}
        timeout = httpx.Timeout(connect=10, read=None, write=30, pool=10)
        last_save = last_cancel_check = time.monotonic()
        async with httpx.AsyncClient(timeout=timeout) as client:
            async with client.stream(
                "POST", f"{os.getenv('AI_ROUTER_BASE_URL', 'http://ai-router:8000/v1').rstrip('/')}/chat/completions",
                headers=headers, json=payload,
            ) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    now = time.monotonic()
                    if now - last_cancel_check >= 0.5:
                        if _cancel_requested(job["id"]):
                            _finish(job, content, "cancelled", "cancelled")
                            await publish(job["chat_id"], {"type": "message.cancelled", "message_id": job["assistant_message_id"], "content": content})
                            return
                        last_cancel_check = now
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        delta = json.loads(data).get("choices", [{}])[0].get("delta", {}).get("content") or ""
                    except (ValueError, IndexError, TypeError):
                        continue
                    if delta:
                        content += delta
                        await publish(job["chat_id"], {"type": "message.delta", "message_id": job["assistant_message_id"], "delta": delta})
                        if now - last_save >= 0.5:
                            _checkpoint(job, content)
                            last_save = now
        _finish(job, content, "completed", "completed")
        await publish(job["chat_id"], {"type": "message.completed", "message_id": job["assistant_message_id"], "content": content})
    except Exception as error:
        log.exception("Durable shared-chat AI job %s failed", job["id"])
        if _retry_or_fail(job, content, str(error)):
            await enqueue(job["id"])
        else:
            await publish(job["chat_id"], {"type": "message.failed", "message_id": job["assistant_message_id"], "content": content or "The AI response could not be completed. You can retry it."})


async def enqueue(job_id):
    from collaboration import _redis
    client = _redis()
    try:
        await client.lpush(QUEUE_KEY, str(job_id))
    except Exception:
        log.warning("Redis wake-up unavailable; worker PostgreSQL scan will recover job", exc_info=True)
    finally:
        await client.aclose()


async def worker_loop():
    from collaboration import _redis
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    # Compose runs one collaboration worker. On process restart, all prior running
    # leases belong to the stopped worker and can be reclaimed immediately.
    recover_stale_jobs(force=True)
    while True:
        job = claim_job()
        if not job:
            client = _redis()
            try:
                item = await client.brpop(QUEUE_KEY, timeout=3)
                job = claim_job(item[1]) if item else None
            except Exception:
                log.warning("Redis queue unavailable; continuing PostgreSQL recovery scan")
                await asyncio.sleep(2)
            finally:
                await client.aclose()
        if job:
            await execute_job(job)


if __name__ == "__main__":
    asyncio.run(worker_loop())
