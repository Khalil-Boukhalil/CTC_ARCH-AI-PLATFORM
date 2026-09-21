from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

import auth
import main
import video


USER_ID = "33333333-3333-4333-8333-333333333333"
SECRET = "test-openrouter-secret-never-return"


def catalog():
    return {"data": [
        {"id": "test/lite", "name": "Lite", "supported_durations": [4, 8], "supported_resolutions": ["720p"], "supported_aspect_ratios": ["16:9", "9:16"], "pricing_skus": {"duration_seconds_with_audio_720p": "0.05"}},
        {"id": "test/fast", "name": "Fast", "supported_durations": [4, 6], "supported_resolutions": ["720p", "1080p"], "supported_aspect_ratios": ["16:9"], "pricing_skus": {"duration_seconds_with_audio_720p": "0.10", "duration_seconds_with_audio": "0.12"}},
        {"id": "test/max", "name": "Max", "supported_durations": [8], "supported_resolutions": ["1080p"], "supported_aspect_ratios": ["16:9", "9:16"], "pricing_skus": {"duration_seconds_with_audio": "0.40"}},
    ]}


class FakeContent:
    status_code = 200
    is_success = True
    headers = {"content-type": "video/mp4"}

    def iter_bytes(self):
        yield b"video-bytes"

    def close(self):
        pass


class FakeClient:
    submit_result = {"id": "provider-job", "status": "pending"}
    poll_result = {"id": "provider-job", "status": "in_progress"}
    submitted = None

    def models(self):
        return catalog()

    def submit(self, payload):
        type(self).submitted = payload
        if isinstance(type(self).submit_result, Exception):
            raise type(self).submit_result
        return type(self).submit_result

    def poll(self, _provider_job_id):
        return type(self).poll_result

    def open_content(self, _provider_job_id, _index):
        return FakeContent()

    def close(self):
        pass


def job(**changes):
    value = {
        "id": UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"),
        "provider_job_id": "provider-job",
        "provider_generation_id": None,
        "user_id": USER_ID,
        "user_email": "user@example.com",
        "tier": "LITE",
        "model_id": "test/lite",
        "prompt_sha256": "0" * 64,
        "prompt_chars": 12,
        "aspect_ratio": "16:9",
        "duration_seconds": 4,
        "resolution": "720p",
        "generate_audio": True,
        "status": "pending",
        "output_count": 0,
        "provider_cost_usd": None,
        "error_message": None,
        "created_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
        "updated_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
        "completed_at": None,
    }
    value.update(changes)
    return value


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    monkeypatch.setenv("VIDEO_MODEL_LITE", "test/lite")
    monkeypatch.setenv("VIDEO_MODEL_FAST", "test/fast")
    monkeypatch.setenv("VIDEO_MODEL_MAX", "test/max")
    monkeypatch.setenv("OPENROUTER_API_KEY", SECRET)
    monkeypatch.setattr(video, "video_client_factory", FakeClient)
    monkeypatch.setattr(auth, "authenticate_token", lambda token: {"id": USER_ID, "email": "user@example.com", "name": "User", "role": "user"} if token == "user" else (_ for _ in ()).throw(auth._authentication_error()))
    video._catalog_cache.update(expires=0.0, models=None)
    FakeClient.submit_result = {"id": "provider-job", "status": "pending"}
    FakeClient.poll_result = {"id": "provider-job", "status": "in_progress"}
    FakeClient.submitted = None
    main.app.dependency_overrides.clear()


def headers():
    return {"Authorization": "Bearer user"}


def test_config_requires_auth_and_maps_tiers_with_reliable_estimates():
    with TestClient(main.app) as client:
        assert client.get("/videos/config").status_code == 401
        response = client.get("/videos/config", headers=headers())
    assert response.status_code == 200
    body = response.json()
    assert [item["model_id"] for item in body["tiers"]] == ["test/lite", "test/fast", "test/max"]
    assert body["tiers"][0]["estimated_cost_usd"]["720p"]["4"] == 0.2
    assert SECRET not in response.text


def test_provider_client_uses_server_side_bearer_and_documented_base_url(monkeypatch):
    monkeypatch.setattr(video, "video_client_factory", video.OpenRouterVideoClient)
    monkeypatch.setenv("OPENROUTER_VIDEO_BASE_URL", "https://openrouter.ai/api/v1")
    client = video.OpenRouterVideoClient()
    try:
        assert client.base_url == "https://openrouter.ai/api/v1"
        assert client.client.headers["Authorization"] == f"Bearer {SECRET}"
        assert client.client.headers["Content-Type"] == "application/json"
    finally:
        client.close()


def test_authenticated_generation_uses_server_mapping_and_never_exposes_key(monkeypatch):
    monkeypatch.setattr(video, "reserve_rate_limit", lambda _user_id: ("key", "token"))
    monkeypatch.setattr(video, "create_job", lambda user, body, tier: job(status="submitting"))
    monkeypatch.setattr(video, "update_submitted", lambda _id, payload: job(status=payload["status"]))
    with TestClient(main.app) as client:
        response = client.post("/videos/jobs", headers=headers(), json={"prompt": "A timber tower at sunrise", "tier": "LITE", "aspect_ratio": "16:9", "duration": 4, "resolution": "720p"})
    assert response.status_code == 202
    assert FakeClient.submitted["model"] == "test/lite"
    assert FakeClient.submitted["generate_audio"] is True
    assert SECRET not in response.text and "provider_job_id" not in response.text


@pytest.mark.parametrize("change", [
    {"tier": "UNKNOWN"}, {"aspect_ratio": "1:1"}, {"duration": 7},
    {"resolution": "4K"}, {"prompt": "  "}, {"command": "whoami"},
])
def test_invalid_parameters_are_rejected_before_provider(monkeypatch, change):
    monkeypatch.setattr(video, "reserve_rate_limit", lambda _user_id: pytest.fail("rate limiter called"))
    body = {"prompt": "A valid video prompt", "tier": "LITE", "aspect_ratio": "16:9", "duration": 4, "resolution": "720p"}
    body.update(change)
    with TestClient(main.app) as client:
        response = client.post("/videos/jobs", headers=headers(), json=body)
    assert response.status_code in (400, 422)
    assert FakeClient.submitted is None


def test_provider_failure_marks_job_failed(monkeypatch):
    FakeClient.submit_result = video.ProviderError(500, "provider unavailable")
    monkeypatch.setattr(video, "reserve_rate_limit", lambda _user_id: ("key", "token"))
    released = []
    monkeypatch.setattr(video, "release_rate_limit", lambda value: released.append(value))
    monkeypatch.setattr(video, "create_job", lambda *_: job(status="submitting"))
    failed = []
    monkeypatch.setattr(video, "fail_job", lambda job_id, message: failed.append((job_id, message)))
    with TestClient(main.app) as client:
        response = client.post("/videos/jobs", headers=headers(), json={"prompt": "A valid video prompt", "tier": "LITE", "aspect_ratio": "16:9", "duration": 4, "resolution": "720p"})
    assert response.status_code == 502
    assert failed and failed[0][1] == "provider unavailable"
    assert released == [("key", "token")]


@pytest.mark.parametrize("status", ["pending", "in_progress", "completed", "failed", "cancelled", "expired"])
def test_polling_lifecycle(monkeypatch, status):
    FakeClient.poll_result = {"id": "provider-job", "status": status, "unsigned_urls": ["private-provider-url"] if status == "completed" else [], "usage": {"cost": 1.25} if status == "completed" else {}}
    monkeypatch.setattr(video, "get_job", lambda _id, user_id: job())
    monkeypatch.setattr(video, "update_polled", lambda current, payload: job(status=payload["status"], output_count=len(payload.get("unsigned_urls", [])), provider_cost_usd=Decimal(str(payload.get("usage", {}).get("cost"))) if payload.get("usage", {}).get("cost") else None))
    with TestClient(main.app) as client:
        response = client.get("/videos/jobs/aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", headers=headers())
    assert response.status_code == 200 and response.json()["status"] == status
    assert "private-provider-url" not in response.text
    if status == "completed":
        assert response.json()["provider_cost_usd"] == 1.25


def test_completed_video_is_streamed_through_authenticated_backend(monkeypatch):
    monkeypatch.setattr(video, "get_job", lambda _id, user_id: job(status="completed", output_count=1))
    with TestClient(main.app) as client:
        response = client.get("/videos/jobs/aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa/content", headers=headers())
    assert response.status_code == 200
    assert response.content == b"video-bytes"
    assert response.headers["content-type"].startswith("video/mp4")
    assert SECRET not in response.text


def test_missing_configuration_fails_closed(monkeypatch):
    monkeypatch.delenv("VIDEO_MODEL_FAST")
    with TestClient(main.app) as client:
        response = client.get("/videos/config", headers=headers())
    assert response.status_code == 503


def test_hourly_rate_limit_is_enforced(monkeypatch):
    class RedisClient:
        def eval(self, *_args): return 0
    monkeypatch.setenv("VIDEO_MAX_REQUESTS_PER_HOUR", "5")
    monkeypatch.setattr(video.redis.Redis, "from_url", lambda *_args, **_kwargs: RedisClient())
    with pytest.raises(video.HTTPException) as error:
        video.reserve_rate_limit(USER_ID)
    assert error.value.status_code == 429


def test_rate_reservation_is_atomic_and_releasable(monkeypatch):
    calls = []
    class RedisClient:
        def eval(self, script, key_count, key, token, limit, timestamp):
            calls.append((script, key_count, key, token, limit, timestamp))
            return 1
        def zrem(self, key, token):
            calls.append(("release", key, token))
    redis_client = RedisClient()
    monkeypatch.setattr(video.redis.Redis, "from_url", lambda *_args, **_kwargs: redis_client)
    reservation = video.reserve_rate_limit(USER_ID)
    assert reservation[0].startswith(f"ctc:video:quota:{USER_ID}:")
    assert calls[0][1] == 1 and calls[0][4] == 5
    video.release_rate_limit(reservation)
    assert calls[-1] == ("release", *reservation)


def test_rate_reservation_is_retained_after_provider_acceptance(monkeypatch):
    monkeypatch.setattr(video, "reserve_rate_limit", lambda _user_id: ("key", "token"))
    monkeypatch.setattr(video, "create_job", lambda *_: job(status="submitting"))
    monkeypatch.setattr(video, "update_submitted", lambda _id, payload: job(status=payload["status"]))
    monkeypatch.setattr(video, "release_rate_limit", lambda _value: pytest.fail("accepted quota released"))
    with TestClient(main.app) as client:
        response = client.post("/videos/jobs", headers=headers(), json={"prompt": "A valid video prompt", "tier": "LITE", "aspect_ratio": "16:9", "duration": 4, "resolution": "720p"})
    assert response.status_code == 202


def test_ambiguous_provider_failure_retains_reservation(monkeypatch):
    FakeClient.submit_result = video.ProviderError(503, "provider response lost", acceptance_unknown=True)
    monkeypatch.setattr(video, "reserve_rate_limit", lambda _user_id: ("key", "token"))
    monkeypatch.setattr(video, "create_job", lambda *_: job(status="submitting"))
    monkeypatch.setattr(video, "fail_job", lambda *_: None)
    monkeypatch.setattr(video, "release_rate_limit", lambda _value: pytest.fail("ambiguous quota released"))
    with TestClient(main.app) as client:
        response = client.post("/videos/jobs", headers=headers(), json={"prompt": "A valid video prompt", "tier": "LITE", "aspect_ratio": "16:9", "duration": 4, "resolution": "720p"})
    assert response.status_code == 503


def test_post_acceptance_local_failure_retains_reservation(monkeypatch):
    monkeypatch.setattr(video, "reserve_rate_limit", lambda _user_id: ("key", "token"))
    monkeypatch.setattr(video, "create_job", lambda *_: job(status="submitting"))
    monkeypatch.setattr(video, "update_submitted", lambda *_: (_ for _ in ()).throw(RuntimeError("database unavailable")))
    monkeypatch.setattr(video, "release_rate_limit", lambda _value: pytest.fail("accepted quota released"))
    with TestClient(main.app, raise_server_exceptions=False) as client:
        response = client.post("/videos/jobs", headers=headers(), json={"prompt": "A valid video prompt", "tier": "LITE", "aspect_ratio": "16:9", "duration": 4, "resolution": "720p"})
    assert response.status_code == 500


def test_invalid_limit_configuration_fails_closed(monkeypatch):
    monkeypatch.setenv("VIDEO_MAX_REQUESTS_PER_HOUR", "unlimited")
    with pytest.raises(video.HTTPException) as error:
        video.reserve_rate_limit(USER_ID)
    assert error.value.status_code == 503


def test_poll_missing_provider_configuration_fails_cleanly(monkeypatch):
    monkeypatch.setattr(video, "get_job", lambda _id, user_id: job())
    monkeypatch.setattr(video, "video_client_factory", lambda: (_ for _ in ()).throw(ValueError("OpenRouter video generation is not configured")))
    with TestClient(main.app) as client:
        response = client.get("/videos/jobs/aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", headers=headers())
    assert response.status_code == 503


def test_completed_poll_records_provider_cost_and_output_count(monkeypatch):
    class Cursor:
        def __init__(self): self.params = None
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def execute(self, _query, params):
            self.params = params
            assert isinstance(params[-1], str)
            UUID(params[-1])
        def fetchone(self): return job(status=self.params[0], output_count=self.params[2], provider_cost_usd=self.params[3])
    class Connection:
        def __init__(self): self.value = Cursor(); self.committed = False
        def cursor(self, **_kwargs): return self.value
        def commit(self): self.committed = True
        def rollback(self): pass
        def close(self): pass
    connection = Connection()
    monkeypatch.setattr(video, "_connection", lambda: connection)
    result = video.update_polled(job(), {"status": "completed", "generation_id": "generation-1", "unsigned_urls": ["u1"], "usage": {"cost": 2.5}})
    assert result["provider_cost_usd"] == Decimal("2.5")
    assert result["output_count"] == 1
    assert connection.committed is True


def test_create_job_adapts_uuid_to_database_text(monkeypatch):
    class Cursor:
        def __init__(self):
            self.query = ""
            self.params = None
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def execute(self, query, params=None):
            self.query = query
            self.params = params
        def fetchone(self):
            if "count(*)" in self.query:
                return {"count": 0}
            if "INSERT INTO ctc_video.jobs" in self.query:
                assert isinstance(self.params[0], str)
                UUID(self.params[0])
                return job(id=self.params[0], status="submitting")
            return None
    class Connection:
        def __init__(self): self.cursor_value = Cursor(); self.committed = False
        def cursor(self, **_kwargs): return self.cursor_value
        def commit(self): self.committed = True
        def rollback(self): pass
        def close(self): pass
    connection = Connection()
    monkeypatch.setattr(video, "_connection", lambda: connection)
    body = video.VideoRequest(prompt="A safe database test", tier="LITE", aspect_ratio="16:9", duration=4, resolution="720p")
    created = video.create_job({"id": USER_ID, "email": "user@example.com"}, body, {"model_id": "test/lite"})
    assert isinstance(created["id"], str)
    assert connection.committed is True


def test_job_lookup_adapts_path_uuid_to_database_text(monkeypatch):
    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def execute(self, _query, params):
            assert isinstance(params[0], str)
            UUID(params[0])
        def fetchone(self): return job()
    class Connection:
        def cursor(self, **_kwargs): return Cursor()
        def close(self): pass
    monkeypatch.setattr(video, "_connection", lambda: Connection())
    found = video.get_job(UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"), USER_ID)
    assert found["user_id"] == USER_ID
