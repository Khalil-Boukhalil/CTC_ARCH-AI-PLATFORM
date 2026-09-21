"""Authenticated asynchronous OpenRouter video generation.

The browser never receives the provider credential or provider content URLs.
Only job metadata is persisted; completed media is streamed on demand.
"""

import hashlib
import os
import re
import threading
import time
from contextlib import closing
from decimal import Decimal, InvalidOperation
from typing import Literal
from uuid import UUID, uuid4

import httpx
import redis
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from psycopg2.extras import RealDictCursor

from auth import require_admin_user, require_authenticated_user
from platform_roles import _connection


router = APIRouter(
    prefix="/videos",
    tags=["videos"],
    dependencies=[Depends(require_authenticated_user)],
)
admin_router = APIRouter(
    prefix="/admin/videos",
    tags=["videos-admin"],
    dependencies=[Depends(require_admin_user)],
)

TERMINAL_STATUSES = {"completed", "failed", "cancelled", "expired"}
PROVIDER_STATUSES = {"pending", "in_progress", *TERMINAL_STATUSES}
PROVIDER_JOB_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,200}$")
TIER_ENV = {
    "LITE": "VIDEO_MODEL_LITE",
    "FAST": "VIDEO_MODEL_FAST",
    "MAX": "VIDEO_MODEL_MAX",
}
TIER_SUMMARIES = {
    "LITE": "Lowest cost / efficient",
    "FAST": "Balance of speed and quality",
    "MAX": "Highest quality / highest cost",
}


class VideoRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    prompt: str = Field(min_length=3, max_length=2000)
    tier: Literal["LITE", "FAST", "MAX"]
    aspect_ratio: str = Field(min_length=3, max_length=16)
    duration: int = Field(ge=1, le=60)
    resolution: str = Field(min_length=2, max_length=16)

    @field_validator("prompt")
    @classmethod
    def normalize_prompt(cls, value):
        value = value.strip()
        if len(value) < 3:
            raise ValueError("Prompt is too short")
        return value


class ProviderError(Exception):
    def __init__(self, status_code, detail, *, acceptance_unknown=False):
        self.status_code = status_code
        self.detail = str(detail)[:500]
        self.acceptance_unknown = acceptance_unknown
        super().__init__(self.detail)


class OpenRouterVideoClient:
    def __init__(self):
        self.api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
        self.base_url = os.getenv("OPENROUTER_VIDEO_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/")
        if not self.api_key:
            raise ValueError("OpenRouter video generation is not configured")
        self.client = httpx.Client(
            timeout=httpx.Timeout(60.0, connect=10.0),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "HTTP-Referer": os.getenv("OPENROUTER_SITE_URL", "https://ai.ctc-arch.lan"),
                "X-Title": "CTC-ARCH AI",
            },
        )

    def close(self):
        self.client.close()

    def _json(self, method, path, **kwargs):
        try:
            response = self.client.request(method, f"{self.base_url}{path}", **kwargs)
        except httpx.RequestError as error:
            # A connect/pool failure cannot have created a provider job. A read
            # or write failure can occur after the provider accepted it, so its
            # quota reservation must be retained to prevent bypass.
            acceptance_unknown = not isinstance(error, (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout))
            raise ProviderError(
                503, "OpenRouter video service is unavailable",
                acceptance_unknown=acceptance_unknown,
            ) from error
        if not response.is_success:
            detail = f"OpenRouter returned HTTP {response.status_code}"
            try:
                payload = response.json()
                candidate = payload.get("error") or payload.get("message")
                if isinstance(candidate, dict):
                    candidate = candidate.get("message")
                if isinstance(candidate, str) and candidate.strip():
                    detail = candidate.strip()
            except ValueError:
                pass
            raise ProviderError(response.status_code, detail)
        try:
            return response.json()
        except ValueError as error:
            raise ProviderError(
                502, "OpenRouter returned an invalid response", acceptance_unknown=True
            ) from error

    def models(self):
        return self._json("GET", "/videos/models")

    def submit(self, payload):
        return self._json("POST", "/videos", json=payload)

    def poll(self, provider_job_id):
        return self._json("GET", f"/videos/{provider_job_id}")

    def open_content(self, provider_job_id, index):
        request = self.client.build_request(
            "GET", f"{self.base_url}/videos/{provider_job_id}/content", params={"index": index}
        )
        try:
            response = self.client.send(request, stream=True)
        except httpx.RequestError as error:
            raise ProviderError(503, "OpenRouter video content is unavailable") from error
        if not response.is_success:
            status = response.status_code
            response.close()
            raise ProviderError(status, f"OpenRouter content returned HTTP {status}")
        return response


video_client_factory = OpenRouterVideoClient
_catalog_lock = threading.Lock()
_catalog_cache = {"expires": 0.0, "models": None}


def _db_uuid(value):
    """psycopg2 does not adapt stdlib UUID values unless globally registered."""
    return str(value)


def configured_tiers():
    result = {}
    for tier, variable in TIER_ENV.items():
        model_id = os.getenv(variable, "").strip()
        if not model_id:
            raise ValueError(f"{variable} is not configured")
        result[tier] = model_id
    if len(set(result.values())) != len(result):
        raise ValueError("Video tiers must map to distinct model IDs")
    return result


def positive_env_int(name, default):
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError as error:
        raise ValueError(f"{name} must be a positive integer") from error
    if value < 1:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _provider_catalog(client, *, force=False):
    now = time.monotonic()
    with _catalog_lock:
        if not force and _catalog_cache["models"] is not None and _catalog_cache["expires"] > now:
            return _catalog_cache["models"]
        payload = client.models()
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, list):
            raise ProviderError(502, "OpenRouter video model catalog is invalid")
        models = {item.get("id"): item for item in data if isinstance(item, dict) and item.get("id")}
        _catalog_cache.update(models=models, expires=now + 300)
        return models


def _rate_for(model, resolution):
    skus = model.get("pricing_skus")
    if not isinstance(skus, dict):
        return None
    suffix = resolution.lower()
    candidates = [f"duration_seconds_with_audio_{suffix}"]
    if suffix != "4k":
        candidates.append("duration_seconds_with_audio")
    for key in candidates:
        try:
            value = Decimal(str(skus[key]))
            if value >= 0:
                return value
        except (KeyError, InvalidOperation, TypeError):
            continue
    return None


def build_video_config(client):
    mappings = configured_tiers()
    catalog = _provider_catalog(client)
    tiers = []
    for tier in ("LITE", "FAST", "MAX"):
        model_id = mappings[tier]
        model = catalog.get(model_id)
        if model is None:
            raise ProviderError(503, f"Configured {tier} video model is not available")
        durations = sorted({int(value) for value in model.get("supported_durations", [])})
        resolutions = list(dict.fromkeys(str(value) for value in model.get("supported_resolutions", [])))
        aspects = list(dict.fromkeys(str(value) for value in model.get("supported_aspect_ratios", [])))
        if not durations or not resolutions or not aspects:
            raise ProviderError(503, f"Configured {tier} video model has incomplete capabilities")
        estimates = {}
        for resolution in resolutions:
            rate = _rate_for(model, resolution)
            if rate is not None:
                estimates[resolution] = {
                    str(duration): float(rate * duration) for duration in durations
                }
        tiers.append({
            "tier": tier,
            "summary": TIER_SUMMARIES[tier],
            "model_id": model_id,
            "model_name": model.get("name") or model_id,
            "supported_durations": durations,
            "supported_resolutions": resolutions,
            "supported_aspect_ratios": aspects,
            "estimated_cost_usd": estimates,
        })
    return {"tiers": tiers, "generate_audio": True, "pricing_source": "OpenRouter video model catalog"}


def validate_selection(body, config):
    tier = next((item for item in config["tiers"] if item["tier"] == body.tier), None)
    if tier is None:
        raise HTTPException(status_code=400, detail="Unknown video quality tier")
    checks = (
        (body.duration, tier["supported_durations"], "duration"),
        (body.resolution, tier["supported_resolutions"], "resolution"),
        (body.aspect_ratio, tier["supported_aspect_ratios"], "aspect ratio"),
    )
    for value, supported, label in checks:
        if value not in supported:
            raise HTTPException(status_code=400, detail=f"Unsupported {label} for {body.tier}")
    return tier


_RATE_RESERVE_SCRIPT = """
local count = redis.call('ZCARD', KEYS[1])
if count >= tonumber(ARGV[2]) then return 0 end
redis.call('ZADD', KEYS[1], ARGV[3], ARGV[1])
redis.call('EXPIRE', KEYS[1], 3700)
return 1
"""


def reserve_rate_limit(user_id):
    try:
        limit = positive_env_int("VIDEO_MAX_REQUESTS_PER_HOUR", 5)
    except ValueError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    client = redis.Redis.from_url(os.getenv("REDIS_URL", "redis://redis:6379/0"), socket_timeout=3)
    key = f"ctc:video:quota:{user_id}:{int(time.time() // 3600)}"
    token = str(uuid4())
    try:
        reserved = client.eval(_RATE_RESERVE_SCRIPT, 1, key, token, limit, time.time())
    except redis.RedisError as error:
        raise HTTPException(status_code=503, detail="Video rate limiter is unavailable") from error
    if not reserved:
        raise HTTPException(status_code=429, detail="Hourly video generation limit reached")
    return key, token


def release_rate_limit(reservation):
    if not reservation:
        return
    key, token = reservation
    client = redis.Redis.from_url(os.getenv("REDIS_URL", "redis://redis:6379/0"), socket_timeout=3)
    try:
        client.zrem(key, token)
    except redis.RedisError:
        # Failure is deliberately conservative: an unconfirmed provider
        # submission must not become a quota-bypass path.
        pass


def _serialize_job(row):
    result = dict(row)
    for key in ("created_at", "updated_at", "completed_at"):
        if result.get(key):
            result[key] = result[key].isoformat()
    if result.get("provider_cost_usd") is not None:
        result["provider_cost_usd"] = float(result["provider_cost_usd"])
    result.pop("prompt_sha256", None)
    result.pop("provider_job_id", None)
    return result


def create_job(user, body, tier):
    job_id = _db_uuid(uuid4())
    prompt_hash = hashlib.sha256(body.prompt.encode("utf-8")).hexdigest()
    try:
        max_active = positive_env_int("VIDEO_MAX_ACTIVE_JOBS_PER_USER", 2)
    except ValueError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    with closing(_connection()) as connection:
        try:
            with connection.cursor(cursor_factory=RealDictCursor) as cursor:
                # Serialize the count/insert pair per user so concurrent requests
                # cannot race past the active-job limit.
                cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (user["id"],))
                cursor.execute(
                    """SELECT count(*) AS count FROM ctc_video.jobs
                         WHERE user_id = %s AND status IN ('submitting', 'pending', 'in_progress')""",
                    (user["id"],),
                )
                if cursor.fetchone()["count"] >= max_active:
                    raise HTTPException(status_code=429, detail="Too many active video jobs")
                cursor.execute(
                    """INSERT INTO ctc_video.jobs
                       (id, user_id, user_email, tier, model_id, prompt_sha256,
                        prompt_chars, aspect_ratio, duration_seconds, resolution,
                        generate_audio, status)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,true,'submitting')
                       RETURNING *""",
                    (job_id, user["id"], user.get("email"), body.tier, tier["model_id"], prompt_hash,
                     len(body.prompt), body.aspect_ratio, body.duration, body.resolution),
                )
                row = cursor.fetchone()
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
    return dict(row)


def update_submitted(job_id, payload):
    provider_id = payload.get("id")
    status = payload.get("status", "pending")
    if not isinstance(provider_id, str) or not PROVIDER_JOB_ID_PATTERN.fullmatch(provider_id) or status not in PROVIDER_STATUSES:
        raise ProviderError(502, "OpenRouter returned an invalid video job", acceptance_unknown=True)
    with closing(_connection()) as connection:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                """UPDATE ctc_video.jobs SET provider_job_id=%s, provider_generation_id=%s,
                     status=%s, updated_at=now() WHERE id=%s RETURNING *""",
                (provider_id, payload.get("generation_id"), status, _db_uuid(job_id)),
            )
            row = cursor.fetchone()
        connection.commit()
    return dict(row)


def fail_job(job_id, message):
    with closing(_connection()) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """UPDATE ctc_video.jobs SET status='failed', error_message=%s,
                     updated_at=now(), completed_at=now() WHERE id=%s""",
                (str(message)[:500], _db_uuid(job_id)),
            )
        connection.commit()


def get_job(job_id, user_id):
    with closing(_connection()) as connection:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("SELECT * FROM ctc_video.jobs WHERE id=%s AND user_id=%s", (_db_uuid(job_id), user_id))
            row = cursor.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Video job not found")
    return dict(row)


def list_jobs(user_id, limit):
    with closing(_connection()) as connection:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                "SELECT * FROM ctc_video.jobs WHERE user_id=%s ORDER BY created_at DESC LIMIT %s",
                (user_id, limit),
            )
            rows = cursor.fetchall()
    return [_serialize_job(row) for row in rows]


def update_polled(job, payload):
    status = payload.get("status")
    if status not in PROVIDER_STATUSES:
        raise ProviderError(502, "OpenRouter returned an unknown video job status")
    usage = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}
    cost = usage.get("cost")
    try:
        cost = Decimal(str(cost)) if cost is not None else None
    except InvalidOperation:
        cost = None
    urls = payload.get("unsigned_urls") if isinstance(payload.get("unsigned_urls"), list) else []
    error_message = payload.get("error") if isinstance(payload.get("error"), str) else None
    with closing(_connection()) as connection:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                """UPDATE ctc_video.jobs SET status=%s, provider_generation_id=%s,
                     output_count=%s, provider_cost_usd=%s, error_message=%s,
                     updated_at=now(), completed_at=CASE WHEN %s THEN now() ELSE completed_at END
                   WHERE id=%s RETURNING *""",
                (status, payload.get("generation_id"), len(urls), cost,
                 error_message[:500] if error_message else None, status in TERMINAL_STATUSES, _db_uuid(job["id"])),
            )
            row = cursor.fetchone()
        connection.commit()
    return dict(row)


def _provider_http_status(error):
    if error.status_code in (402, 429):
        return error.status_code
    if error.status_code == 503:
        return 503
    return 502


@router.get("/config")
def video_config():
    client = None
    try:
        client = video_client_factory()
        return build_video_config(client)
    except (ValueError, ProviderError) as error:
        status = _provider_http_status(error) if isinstance(error, ProviderError) else 503
        raise HTTPException(status_code=status, detail=str(error)) from error
    finally:
        if client:
            client.close()


@router.get("/jobs")
def video_jobs(request: Request, limit: int = Query(20, ge=1, le=50)):
    return list_jobs(request.state.openwebui_user["id"], limit)


@router.post("/jobs", status_code=202)
def submit_video(body: VideoRequest, request: Request):
    client = None
    job = None
    reservation = None
    provider_accepted_possible = False
    try:
        client = video_client_factory()
        config = build_video_config(client)
        tier = validate_selection(body, config)
        reservation = reserve_rate_limit(request.state.openwebui_user["id"])
        job = create_job(request.state.openwebui_user, body, tier)
        payload = client.submit({
            "model": tier["model_id"],
            "prompt": body.prompt,
            "aspect_ratio": body.aspect_ratio,
            "duration": body.duration,
            "resolution": body.resolution,
            "generate_audio": True,
        })
        provider_accepted_possible = True
        return _serialize_job(update_submitted(job["id"], payload))
    except ProviderError as error:
        if job:
            fail_job(job["id"], error.detail)
        if not error.acceptance_unknown and not provider_accepted_possible:
            release_rate_limit(reservation)
        raise HTTPException(status_code=_provider_http_status(error), detail=error.detail) from error
    except ValueError as error:
        if not provider_accepted_possible:
            release_rate_limit(reservation)
        raise HTTPException(status_code=503, detail=str(error)) from error
    except BaseException:
        if not provider_accepted_possible:
            release_rate_limit(reservation)
        raise
    finally:
        if client:
            client.close()


@router.get("/jobs/{job_id}")
def poll_video(job_id: UUID, request: Request):
    job = get_job(job_id, request.state.openwebui_user["id"])
    if job["status"] in TERMINAL_STATUSES:
        return _serialize_job(job)
    if not job.get("provider_job_id"):
        return _serialize_job(job)
    try:
        client = video_client_factory()
    except ValueError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    try:
        payload = client.poll(job["provider_job_id"])
        return _serialize_job(update_polled(job, payload))
    except ProviderError as error:
        raise HTTPException(status_code=_provider_http_status(error), detail=error.detail) from error
    finally:
        client.close()


@router.get("/jobs/{job_id}/content")
def video_content(
    job_id: UUID,
    request: Request,
    index: int = Query(0, ge=0, le=9),
    download: bool = False,
):
    job = get_job(job_id, request.state.openwebui_user["id"])
    if job["status"] != "completed":
        raise HTTPException(status_code=409, detail="Video is not completed")
    if index >= job["output_count"]:
        raise HTTPException(status_code=404, detail="Video output not found")
    try:
        client = video_client_factory()
    except ValueError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    try:
        response = client.open_content(job["provider_job_id"], index)
    except ProviderError as error:
        client.close()
        raise HTTPException(status_code=_provider_http_status(error), detail=error.detail) from error
    content_type = response.headers.get("content-type", "video/mp4").split(";")[0]
    if not content_type.startswith("video/"):
        response.close()
        client.close()
        raise HTTPException(status_code=502, detail="Provider returned non-video content")

    def stream():
        try:
            yield from response.iter_bytes()
        finally:
            response.close()
            client.close()

    headers = {"Cache-Control": "private, no-store"}
    if download:
        headers["Content-Disposition"] = f'attachment; filename="ctc-video-{job_id}.mp4"'
    return StreamingResponse(stream(), media_type=content_type, headers=headers)


@admin_router.get("/usage")
def video_usage():
    with closing(_connection()) as connection:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("""
                SELECT tier, model_id, status, count(*) AS jobs,
                       COALESCE(sum(provider_cost_usd), 0) AS provider_cost_usd
                  FROM ctc_video.jobs GROUP BY tier, model_id, status
                  ORDER BY tier, model_id, status
            """)
            rows = cursor.fetchall()
    return [
        {**dict(row), "provider_cost_usd": float(row["provider_cost_usd"])}
        for row in rows
    ]
