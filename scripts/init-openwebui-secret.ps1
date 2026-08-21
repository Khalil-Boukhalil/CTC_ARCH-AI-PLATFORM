$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
$secretPath = Join-Path $projectRoot ".openwebui_secret_key"

if (Test-Path $secretPath) {
    Write-Output "Open WebUI signing key already exists; it was not changed."
    exit 0
}

$bytes = [byte[]]::new(32)
[System.Security.Cryptography.RandomNumberGenerator]::Fill($bytes)
$secret = [Convert]::ToBase64String($bytes)
[System.IO.File]::WriteAllText($secretPath, $secret, [System.Text.UTF8Encoding]::new($false))

Write-Output "Created the ignored Open WebUI signing-key file."
