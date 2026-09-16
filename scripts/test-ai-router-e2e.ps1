param(
    [string]$Prompt = "What is concrete? Answer in one sentence.",
    [string]$RequestId = ("ctc-router-e2e-" + [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds())
)

$ErrorActionPreference = "Stop"

# Exercise the same OpenAI-compatible network/authentication path as Open WebUI.
# The existing credential is read only inside the Open WebUI container and is
# never copied into ai-router or printed by this helper.
$testProgram = @'
import json
import os
import sys

import httpx

headers = {
    "authorization": "Bearer " + os.environ["OPENAI_API_KEY"],
    "content-type": "application/json",
    "x-request-id": os.environ["CTC_E2E_REQUEST_ID"],
    "x-openwebui-user-id": "personal-router-e2e",
}
payload = {
    "model": os.environ.get("CTC_AUTO_MODEL_ID", "ctc-arch-auto"),
    "messages": [{"role": "user", "content": os.environ["CTC_E2E_PROMPT"]}],
    "stream": False,
    "max_tokens": 40,
}

response = httpx.post(
    "http://ai-router:8000/v1/chat/completions",
    headers=headers,
    json=payload,
    timeout=180,
)
try:
    body = response.json()
except ValueError:
    body = {}

result = {
    "request_id": os.environ["CTC_E2E_REQUEST_ID"],
    "status_code": response.status_code,
    "attributed_model": body.get("model"),
    "content": (body.get("choices") or [{}])[0].get("message", {}).get("content"),
    "usage": body.get("usage"),
    "error": body.get("error"),
}
print(json.dumps(result, ensure_ascii=False))
if not response.is_success:
    sys.exit(1)
'@

$testProgram | docker exec -i `
    -e "CTC_E2E_REQUEST_ID=$RequestId" `
    -e "CTC_E2E_PROMPT=$Prompt" `
    open-webui python -

if ($LASTEXITCODE -ne 0) {
    throw "AI Router end-to-end request failed."
}
