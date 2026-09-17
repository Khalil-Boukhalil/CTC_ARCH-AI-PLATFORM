from dataclasses import dataclass

import httpx

from .config import Settings
from .decision_logging import log_attempt_failure
from .models import RoutingDecision


FORWARDED_HEADERS = {
    "authorization",
    "content-type",
    "user-agent",
    "x-openwebui-user-id",
    "x-openwebui-user-name",
    "x-openwebui-user-email",
    "x-openwebui-user-role",
    "x-request-id",
}
# LiteLLM reports an unknown/unavailable model alias as HTTP 400. Authentication
# (401/403) and schema validation (422) are deliberately not retried.
RETRYABLE_STATUS_CODES = {400, 404, 408, 409, 429, 500, 502, 503, 504}


@dataclass
class ExecutionResult:
    response: httpx.Response
    final_model: str
    fallback_used: bool


@dataclass
class ImageExecutionResult:
    response: httpx.Response
    final_model: str


class UpstreamModelsFailed(Exception):
    pass


class LiteLLMExecutor:
    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None):
        self.settings = settings
        self.client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(
                settings.upstream_response_timeout_seconds,
                connect=settings.upstream_connect_timeout_seconds,
            )
        )
        self._owns_client = client is None

    async def close(self) -> None:
        if self._owns_client:
            await self.client.aclose()

    async def execute(
        self,
        *,
        payload: dict,
        incoming_headers: dict[str, str],
        decision: RoutingDecision,
        request_id: str,
    ) -> ExecutionResult:
        candidates = (decision.selected_model, decision.fallback_model)
        last_error = "unknown upstream error"
        is_streaming = payload.get("stream") is True
        headers = {
            key: value
            for key, value in incoming_headers.items()
            if key.lower() in FORWARDED_HEADERS
        }

        for attempt, model in enumerate(candidates, start=1):
            request_payload = dict(payload)
            request_payload["model"] = model
            try:
                request = self.client.build_request(
                    "POST",
                    f"{self.settings.litellm_base_url}/chat/completions",
                    headers=headers,
                    json=request_payload,
                )
                response = await self.client.send(request, stream=is_streaming)
            except (httpx.TimeoutException, httpx.RequestError) as error:
                last_error = type(error).__name__
                log_attempt_failure(request_id, model, attempt, last_error)
                continue

            if response.is_success:
                return ExecutionResult(
                    response=response,
                    final_model=model,
                    fallback_used=attempt > 1,
                )

            status = response.status_code
            await response.aclose()
            last_error = f"LiteLLM returned HTTP {status}"
            log_attempt_failure(request_id, model, attempt, last_error)
            if status not in RETRYABLE_STATUS_CODES:
                break

        raise UpstreamModelsFailed(last_error)

    async def execute_image(
        self,
        *,
        payload: dict,
        incoming_headers: dict[str, str],
    ) -> ImageExecutionResult:
        """Proxy an image request through LiteLLM using the trusted alias.

        The caller-provided model is never honored. Provider selection remains a
        server-side configuration decision and credentials remain in LiteLLM.
        """
        request_payload = dict(payload)
        request_payload["model"] = self.settings.image_model
        headers = {
            key: value
            for key, value in incoming_headers.items()
            if key.lower() in FORWARDED_HEADERS
        }
        request = self.client.build_request(
            "POST",
            f"{self.settings.litellm_base_url}/images/generations",
            headers=headers,
            json=request_payload,
        )
        response = await self.client.send(request)
        return ImageExecutionResult(
            response=response,
            final_model=self.settings.image_model,
        )

    async def execute_image_edit(
        self,
        *,
        multipart_body: bytes,
        content_type: str,
        incoming_headers: dict[str, str],
    ) -> ImageExecutionResult:
        """Proxy a multipart image edit while forcing the trusted alias.

        The original multipart body is preserved byte-for-byte. LiteLLM's
        query-level model parameter takes precedence over any stale or
        caller-controlled multipart model field.
        """
        headers = {
            key: value
            for key, value in incoming_headers.items()
            if key.lower() in FORWARDED_HEADERS and key.lower() != "content-type"
        }
        headers["content-type"] = content_type
        request = self.client.build_request(
            "POST",
            f"{self.settings.litellm_base_url}/images/edits",
            params={"model": self.settings.image_model},
            headers=headers,
            content=multipart_body,
        )
        response = await self.client.send(request)
        return ImageExecutionResult(
            response=response,
            final_model=self.settings.image_model,
        )

    async def execute_artifact(
        self,
        *,
        payload: dict,
        incoming_headers: dict[str, str],
    ) -> ExecutionResult:
        """Execute a trusted artifact-planning request with the configured specialist.

        This endpoint is internal-only. The caller-provided model is ignored so
        normal Router V2 scoring remains untouched and the specialist policy has
        one auditable configuration source.
        """
        request_payload = dict(payload)
        request_payload["model"] = self.settings.artifact_model
        request_payload["stream"] = False
        headers = {
            key: value for key, value in incoming_headers.items()
            if key.lower() in FORWARDED_HEADERS
        }
        request = self.client.build_request(
            "POST", f"{self.settings.litellm_base_url}/chat/completions",
            headers=headers, json=request_payload,
        )
        response = await self.client.send(request)
        return ExecutionResult(response=response, final_model=self.settings.artifact_model, fallback_used=False)
