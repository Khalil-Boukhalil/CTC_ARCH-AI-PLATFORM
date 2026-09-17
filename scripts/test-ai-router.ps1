param(
    [switch]$IncludeFallback
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$envFile = Join-Path $projectRoot ".env"
$keyLine = Get-Content -LiteralPath $envFile |
    Where-Object { $_ -match '^CTC_INTERNAL_API_KEY=' } |
    Select-Object -First 1

if (-not $keyLine) {
    throw "CTC_INTERNAL_API_KEY was not found in .env"
}

$testKey = $keyLine.Substring($keyLine.IndexOf("=") + 1)
$testFallbackValue = if ($IncludeFallback) { "1" } else { "0" }

$testProgram = @'
import asyncio
import json
import os

import httpx

PROMPTS = [
    "What is concrete?",
    "Write a Python function that calculates the total cost of a construction project.",
    "Analyze the main risks of this construction project and compare possible mitigation strategies.",
    "Rewrite this sentence professionally: the project is late.",
    "Generate a detailed professional tender evaluation report.",
]


async def test_routes():
    headers = {
        "Authorization": f"Bearer {os.environ['CTC_TEST_KEY']}",
        "X-OpenWebUI-User-Id": "router-manual-test-user",
        "X-OpenWebUI-User-Email": "router-manual-test@ctc-arch.local",
    }
    async with httpx.AsyncClient(timeout=240) as client:
        for prompt in PROMPTS:
            response = await client.post(
                "http://localhost:8000/v1/chat/completions",
                headers=headers,
                json={
                    "model": "ctc-arch-auto",
                    "messages": [{"role": "user", "content": prompt}],
                    "max_tokens": 24,
                },
            )
            body = response.json()
            print(json.dumps({
                "prompt": prompt,
                "status": response.status_code,
                "selected_model": body.get("model"),
                "error": body.get("error"),
            }))


async def test_real_fallback():
    from router.config import Settings
    from router.executor import LiteLLMExecutor
    from router.service import RoutingService

    settings = Settings(
        litellm_base_url="http://litellm:4000/v1",
        small_model="ctc-intentionally-unavailable",
        strong_model="ctc-qwen-strong",
    )
    decision = RoutingService(settings).decide("What is concrete?")
    executor = LiteLLMExecutor(settings)
    try:
        result = await executor.execute(
            payload={
                "model": "ctc-arch-auto",
                "messages": [{"role": "user", "content": "What is concrete?"}],
                "max_tokens": 8,
            },
            incoming_headers={
                "authorization": f"Bearer {os.environ['CTC_TEST_KEY']}",
                "x-openwebui-user-id": "router-manual-fallback-test-user",
            },
            decision=decision,
            request_id="manual-real-fallback-test",
        )
        print(json.dumps({
            "fallback_test": True,
            "selected_model": decision.selected_model,
            "fallback_used": result.fallback_used,
            "final_model": result.final_model,
            "status": result.response.status_code,
        }))
    finally:
        await executor.close()


async def main():
    await test_routes()
    if os.environ.get("CTC_TEST_FALLBACK") == "1":
        await test_real_fallback()


asyncio.run(main())
'@

$testProgram | docker exec -i `
    -e "CTC_TEST_KEY=$testKey" `
    -e "CTC_TEST_FALLBACK=$testFallbackValue" `
    ctc-ai-router python -

if ($LASTEXITCODE -ne 0) {
    throw "Router integration tests failed."
}

Write-Output "`nRouting decision logs:"
docker compose -f (Join-Path $projectRoot "docker-compose.yml") logs --tail 30 ai-router
