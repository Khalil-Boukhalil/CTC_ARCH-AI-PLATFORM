<# One-time elevated installer for the protected fixed-function LAN controller. #>
[CmdletBinding()]
param(
    [string]$PreferredInterfaceAlias,
    [switch]$ConfirmConfiguration
)
$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
if (-not $ConfirmConfiguration) { throw "Pass -ConfirmConfiguration after reviewing the controller installation changes." }
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw "Run this installer elevated." }
$projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot "..\.."))
$envPath = Join-Path $projectRoot ".env"
$sourceController = Join-Path $PSScriptRoot "CTCArchLanController.ps1"
$installRoot = Join-Path $env:ProgramFiles "CTC ARCH\LanController"
$installedController = Join-Path $installRoot "CTCArchLanController.ps1"
$configPath = Join-Path $installRoot "controller.json"
$taskName = "CTC ARCH LAN Controller"
$dockerPath = [IO.Path]::GetFullPath((Get-Command docker -ErrorAction Stop).Source)
if (-not $dockerPath.StartsWith([IO.Path]::GetFullPath($env:ProgramFiles), [StringComparison]::OrdinalIgnoreCase)) {
    throw "Docker CLI must resolve from protected Program Files, not a user-writable path."
}
if (-not (Test-Path -LiteralPath $envPath)) { throw "Missing $envPath." }
$existingTask = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($existingTask) {
    Stop-ScheduledTask -TaskName $taskName -ErrorAction Stop
    $stopDeadline = (Get-Date).AddSeconds(15)
    do {
        $existingTask = Get-ScheduledTask -TaskName $taskName -ErrorAction Stop
        if ($existingTask.State -ne 'Running') { break }
        Start-Sleep -Milliseconds 250
    } while ((Get-Date) -lt $stopDeadline)
    if ($existingTask.State -eq 'Running') { throw "The existing LAN controller did not stop safely." }
    if ((Test-Path -LiteralPath $installedController) -and (Test-Path -LiteralPath $configPath)) {
        & $installedController -Mode DisableOnly
        if ($LASTEXITCODE -ne 0) { throw "The existing LAN controller could not remove its applied network state." }
    }
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
}
New-Item -ItemType Directory -Path $installRoot -Force | Out-Null
Copy-Item -LiteralPath $sourceController -Destination $installedController -Force
[ordered]@{ PreferredInterfaceAlias = $PreferredInterfaceAlias; DockerPath = $dockerPath; AppliedAddresses = @() } | ConvertTo-Json | Set-Content -LiteralPath $configPath -Encoding UTF8
& $env:SystemRoot\System32\icacls.exe $installRoot /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Could not protect the controller installation directory." }
$utf8 = [Text.UTF8Encoding]::new($false)
$lines = [Collections.Generic.List[string]]::new(); $found = $false
foreach ($line in [IO.File]::ReadAllLines($envPath)) { if ($line -match '^CTC_WEB_BIND_ADDRESS=') { $lines.Add("CTC_WEB_BIND_ADDRESS=127.0.0.1"); $found = $true } else { $lines.Add($line) } }
if (-not $found) { $lines.Add("CTC_WEB_BIND_ADDRESS=127.0.0.1") }
[IO.File]::WriteAllLines($envPath, $lines, $utf8)

function Test-CaddyLoopbackBinding {
    $raw = & $dockerPath inspect ctc-reverse-proxy --format '{{json .HostConfig.PortBindings}}' 2>$null
    if ($LASTEXITCODE -ne 0 -or -not $raw) { return $false }
    try { $bindings = $raw | ConvertFrom-Json } catch { return $false }
    foreach ($port in @('80/tcp', '443/tcp')) {
        $binding = $bindings.$port
        if (-not $binding -or @($binding).Count -ne 1 -or $binding[0].HostIp -ne '127.0.0.1' -or $binding[0].HostPort -ne $port.Split('/')[0]) { return $false }
    }
    return $true
}
function Test-CaddyHealthy {
    $status = & $dockerPath inspect ctc-reverse-proxy --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' 2>$null
    return $LASTEXITCODE -eq 0 -and $status -eq 'healthy'
}
function Wait-HostWebPortsReleased([int]$TimeoutSeconds = 30) {
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    do {
        $listeners = @(Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object LocalPort -in @(80, 443))
        if ($listeners.Count -eq 0) {
            # Docker Desktop removes its Windows listener before its internal
            # wildcard forwarding socket is always reusable. Give that backend
            # a short quiescence interval before changing 0.0.0.0 to loopback.
            Start-Sleep -Milliseconds 1000
            return
        }
        Start-Sleep -Milliseconds 500
    } while ((Get-Date) -lt $deadline)
    $owners = ($listeners | ForEach-Object { "$($_.LocalAddress):$($_.LocalPort) PID $($_.OwningProcess)" }) -join ', '
    throw "TCP 80/443 did not become free after stopping Caddy: $owners"
}

Push-Location $projectRoot
try {
    $needsRecreate = -not (Test-CaddyLoopbackBinding)
    if ($needsRecreate) {
        & $dockerPath compose stop -t 15 reverse-proxy | Out-Host
        if ($LASTEXITCODE -ne 0) { throw "Could not stop Caddy before changing its host binding." }
        Wait-HostWebPortsReleased
    }
    $started = $false
    for ($attempt = 1; $attempt -le 6; $attempt++) {
        $arguments = @('compose', 'up', '-d', '--no-deps')
        if ($needsRecreate -and $attempt -eq 1) { $arguments += '--force-recreate' }
        $arguments += 'reverse-proxy'
        & $dockerPath @arguments | Out-Host
        if ($LASTEXITCODE -eq 0 -and (Test-CaddyLoopbackBinding)) {
            $healthDeadline = (Get-Date).AddSeconds(45)
            do {
                if (Test-CaddyHealthy) { $started = $true; break }
                Start-Sleep -Seconds 1
            } while ((Get-Date) -lt $healthDeadline)
        }
        if ($started) { break }
        Start-Sleep -Seconds ([Math]::Min(5, $attempt))
    }
    if (-not $started) { throw "Could not restore and verify Caddy on loopback-only TCP 80/443 after six attempts." }
} finally { Pop-Location }
& $installedController -Mode DisableOnly
if ($LASTEXITCODE -ne 0) { throw "Could not establish the fail-closed LAN baseline." }
$powerShellPath = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
$action = New-ScheduledTaskAction -Execute $powerShellPath -Argument "-NoLogo -NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -File `"$installedController`" -Mode Run"
$trigger = New-ScheduledTaskTrigger -AtStartup
$principalSettings = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -RestartCount 10 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Principal $principalSettings -Settings $settings -Description "Fixed-function CTC ARCH LAN enable/disable controller" | Out-Null
Start-ScheduledTask -TaskName $taskName
Write-Output "Installed and started $taskName with automatic physical LAN detection."
Write-Output "Caddy remains loopback-only; LAN access is provided only by controlled TCP 80/443 forwarding."
