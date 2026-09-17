<#
.SYNOPSIS
  Run the CTC ARCH security acceptance suite in a disposable stack.

.DESCRIPTION
  Starts project "ctc-security-e2e" from the current local images
  (ctc-arch/open-webui:0.11.0, ai-router:1.0, artifact-service:1.0, admin-api:1.0)
  with a recording fake LiteLLM. All data lives in tmpfs, ports bind to
  127.0.0.1 only, and nothing from the production project is used or touched.
  No paid provider call is possible: there is no provider key in this stack.

  The stack is always removed afterwards (tmpfs, so no volume remains).
  Requires Python 3.12 with httpx on the host (py -3.12).
#>
param([switch]$KeepStack)

$ErrorActionPreference = "Stop"
$compose = Join-Path $PSScriptRoot "docker-compose.security.yml"

& docker compose -f $compose up -d --wait
if ($LASTEXITCODE -ne 0) { throw "Security e2e stack failed to start." }
try {
    & py -3.12 (Join-Path $PSScriptRoot "run_security.py")
    $exitCode = $LASTEXITCODE
} finally {
    if (-not $KeepStack) { & docker compose -f $compose down | Out-Null }
}
if ($exitCode -ne 0) { throw "Security acceptance checks failed." }
Write-Output "All security acceptance checks passed."
