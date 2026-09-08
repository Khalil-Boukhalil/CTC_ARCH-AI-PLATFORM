[CmdletBinding()]
param(
    [ValidateRange(60, 1800)]
    [int]$TimeoutSeconds = 300
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot "..\.."))
$requiredModels = @("qwen2.5:0.5b", "qwen2.5:1.5b")
$expectedServiceCount = 9

function Test-DockerReady {
    & docker info 2>$null | Out-Null
    return $LASTEXITCODE -eq 0
}

function Test-OllamaReady {
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:11434/api/version" -TimeoutSec 3
        return $response.StatusCode -eq 200
    } catch {
        return $false
    }
}

Write-Output "Checking Docker..."
if (-not (Test-DockerReady)) {
    $dockerDesktop = Join-Path $env:ProgramFiles "Docker\Docker\Docker Desktop.exe"
    if (-not (Test-Path -LiteralPath $dockerDesktop -PathType Leaf)) {
        throw "Docker is unavailable and Docker Desktop was not found."
    }
    Write-Output "Starting Docker Desktop..."
    Start-Process -FilePath $dockerDesktop -WindowStyle Hidden
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline -and -not (Test-DockerReady)) {
        Start-Sleep -Seconds 5
    }
    if (-not (Test-DockerReady)) { throw "Docker did not become ready before the timeout." }
}
Write-Output "Docker is ready."

Write-Output "Checking Ollama..."
if (-not (Test-OllamaReady)) {
    $ollamaCommand = Get-Command ollama.exe -ErrorAction SilentlyContinue
    if (-not $ollamaCommand) { throw "Ollama is unavailable and ollama.exe was not found." }
    Write-Output "Starting Ollama..."
    Start-Process -FilePath $ollamaCommand.Source -ArgumentList "serve" -WindowStyle Hidden
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline -and -not (Test-OllamaReady)) {
        Start-Sleep -Seconds 3
    }
    if (-not (Test-OllamaReady)) { throw "Ollama did not become ready before the timeout." }
}
Write-Output "Ollama is ready."

$modelOutput = & ollama list
if ($LASTEXITCODE -ne 0) { throw "Could not list Ollama models." }
$installedModels = @($modelOutput | Select-Object -Skip 1 | ForEach-Object { ($_ -split '\s+')[0] })
$missingModels = @($requiredModels | Where-Object { $_ -notin $installedModels })
if ($missingModels.Count -gt 0) {
    throw "Required Ollama model(s) missing: $($missingModels -join ', '). Models were not downloaded automatically."
}
Write-Output "Required Ollama models are installed."

Write-Output "Starting CTC-ARCH services without rebuilding or pulling images..."
& docker compose -f (Join-Path $projectRoot "docker-compose.yml") up -d
if ($LASTEXITCODE -ne 0) { throw "Docker Compose failed to start the platform." }

$deadline = (Get-Date).AddSeconds($TimeoutSeconds)
$ready = $false
while ((Get-Date) -lt $deadline) {
    $services = @(
        & docker compose -f (Join-Path $projectRoot "docker-compose.yml") ps --format json |
            ForEach-Object { $_ | ConvertFrom-Json }
    )
    if ($LASTEXITCODE -eq 0 -and $services.Count -eq $expectedServiceCount -and
        -not ($services | Where-Object {
            $_.State -ne "running" -or ($_.Health -and $_.Health -ne "healthy")
        })) {
        $ready = $true
        break
    }
    Start-Sleep -Seconds 5
}
if (-not $ready) {
    & docker compose -f (Join-Path $projectRoot "docker-compose.yml") ps
    throw "Not all Compose services became healthy before the timeout."
}

$rootCertificate = Join-Path $projectRoot "certificates\ctc-arch-internal-root-ca.crt"
if (-not (Test-Path -LiteralPath $rootCertificate -PathType Leaf)) {
    throw "Caddy root certificate is missing. Run scripts\deployment\Export-CTCArchRootCA.ps1."
}
& curl.exe --silent --show-error --fail --ssl-no-revoke `
    --cacert $rootCertificate `
    --resolve "ai.ctc-arch.local:443:127.0.0.1" `
    "https://ai.ctc-arch.local/health" | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw "Caddy/Open WebUI HTTPS health probe failed."
}

& docker compose -f (Join-Path $projectRoot "docker-compose.yml") ps
Write-Output "CTC-ARCH startup verification completed successfully."
