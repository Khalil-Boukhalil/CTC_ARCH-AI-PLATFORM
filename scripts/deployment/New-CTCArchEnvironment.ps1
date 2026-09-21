<#
.SYNOPSIS
  Create fresh secrets and the production .env for a NEW CTC ARCH installation.

.DESCRIPTION
  Generates, without printing any value:
    POSTGRES_PASSWORD, LITELLM_MASTER_KEY (sk-...), CTC_INTERNAL_API_KEY  (random, distinct)
    .openwebui_secret_key                                                 (random)
  and asks for the provider API keys (hidden input) unless passed as SecureStrings.

  Writes the production profile explicitly (Router V2 enabled, budget enforcement
  on and fail-closed) instead of the conservative .env.example defaults.
  Refuses to overwrite an existing .env or signing key. After creating them,
  export the encrypted escrow: scripts/backup/Export-CTCArchSecrets.ps1.
#>
[CmdletBinding()]
param(
    [string]$ProjectRoot,
    [securestring]$OpenAIApiKey,
    [securestring]$OpenRouterApiKey,
    [string]$LanOrigin = ""
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
if (-not $ProjectRoot) { $ProjectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot "..\..")) }
$envPath = Join-Path $ProjectRoot ".env"
$secretPath = Join-Path $ProjectRoot ".openwebui_secret_key"
foreach ($path in @($envPath, $secretPath)) {
    if (Test-Path -LiteralPath $path) { throw "Refusing to overwrite existing $path. This script is for new installations only." }
}

function New-Token([int]$bytes, [string]$prefix = "") {
    $buffer = New-Object byte[] $bytes
    [Security.Cryptography.RandomNumberGenerator]::Fill($buffer)
    return $prefix + [Convert]::ToBase64String($buffer).TrimEnd("=").Replace("+", "-").Replace("/", "_")
}
function Read-Secret([securestring]$value, [string]$prompt) {
    if (-not $value) { $value = Read-Host -AsSecureString $prompt }
    $plain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($value))
    if ([string]::IsNullOrWhiteSpace($plain)) { throw "$prompt is required." }
    if ($plain -match '\s') { throw "$prompt must not contain whitespace." }
    return $plain
}

$openAI = Read-Secret $OpenAIApiKey "OpenAI API key"
$openRouter = Read-Secret $OpenRouterApiKey "OpenRouter API key"
$master = New-Token 32 "sk-"
$internal = New-Token 48
if ($internal -eq $master) { throw "Key generation collision." }

$lines = @(
    "# CTC ARCH production environment - generated $(Get-Date -Format s). Never commit this file.",
    "POSTGRES_USER=litellm",
    "POSTGRES_PASSWORD=$(New-Token 32)",
    "POSTGRES_DB=litellm",
    "LITELLM_MASTER_KEY=$master",
    "CTC_INTERNAL_API_KEY=$internal",
    "OPENAI_API_KEY=$openAI",
    "OPENROUTER_API_KEY=$openRouter",
    "VIDEO_MODEL_LITE=google/veo-3.1-lite",
    "VIDEO_MODEL_FAST=google/veo-3.1-fast",
    "VIDEO_MODEL_MAX=google/veo-3.1",
    "OPENROUTER_VIDEO_BASE_URL=https://openrouter.ai/api/v1",
    "OPENROUTER_SITE_URL=https://ai.ctc-arch.lan",
    "VIDEO_MAX_REQUESTS_PER_HOUR=5",
    "VIDEO_MAX_ACTIVE_JOBS_PER_USER=2",
    "CTC_SUPERADMIN_USER_IDS=",
    "CTC_WEB_BIND_ADDRESS=127.0.0.1",
    "INTELLIGENT_ROUTING_ENABLED=true",
    "INTELLIGENT_ROUTING_VERSION=v2",
    "ARTIFACT_SPECIALIST_EXPERIMENT_ENABLED=false",
    "CTC_ARTIFACT_SERVICE_BASE_URL=http://artifact-service:8100",
    "IMAGE_PROMPTS_IN_CHAT=text",
    "BUDGET_ENFORCEMENT_ENABLED=true",
    "BUDGET_FAIL_OPEN=false"
)
if ($LanOrigin) { $lines += "CTC_LAN_ORIGIN=$LanOrigin" }

$utf8 = New-Object Text.UTF8Encoding($false)
[IO.File]::WriteAllLines($envPath, [string[]]$lines, $utf8)
$signing = New-Object byte[] 32
[Security.Cryptography.RandomNumberGenerator]::Fill($signing)
[IO.File]::WriteAllText($secretPath, [Convert]::ToBase64String($signing), $utf8)
$openAI = $null; $openRouter = $null

Write-Output "Created $envPath and $secretPath (no values printed)."
Write-Output "Next: restrict their NTFS/file permissions to administrators, then run scripts/backup/Export-CTCArchSecrets.ps1."
