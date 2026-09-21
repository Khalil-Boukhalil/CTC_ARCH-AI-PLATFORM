<# One-time elevated installer for the protected fixed-function LAN controller. #>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidatePattern('^\d{1,3}(\.\d{1,3}){3}/\d{1,2}$')][string]$LanSubnet,
    [switch]$ConfirmConfiguration
)
$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
if (-not $ConfirmConfiguration) { throw "Pass -ConfirmConfiguration after reviewing the LAN subnet." }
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
if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) { Stop-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue; Unregister-ScheduledTask -TaskName $taskName -Confirm:$false }
New-Item -ItemType Directory -Path $installRoot -Force | Out-Null
Copy-Item -LiteralPath $sourceController -Destination $installedController -Force
[ordered]@{ LanSubnet = $LanSubnet; DockerPath = $dockerPath; AppliedAddresses = @() } | ConvertTo-Json | Set-Content -LiteralPath $configPath -Encoding UTF8
& $env:SystemRoot\System32\icacls.exe $installRoot /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Could not protect the controller installation directory." }
$utf8 = [Text.UTF8Encoding]::new($false)
$lines = [Collections.Generic.List[string]]::new(); $found = $false
foreach ($line in [IO.File]::ReadAllLines($envPath)) { if ($line -match '^CTC_WEB_BIND_ADDRESS=') { $lines.Add("CTC_WEB_BIND_ADDRESS=127.0.0.1"); $found = $true } else { $lines.Add($line) } }
if (-not $found) { $lines.Add("CTC_WEB_BIND_ADDRESS=127.0.0.1") }
[IO.File]::WriteAllLines($envPath, $lines, $utf8)
Push-Location $projectRoot
try { & $dockerPath compose up -d --no-deps --force-recreate reverse-proxy | Out-Host; if ($LASTEXITCODE -ne 0) { throw "Could not restore Caddy to loopback-only binding." } } finally { Pop-Location }
& $installedController -Mode DisableOnly
if ($LASTEXITCODE -ne 0) { throw "Could not establish the fail-closed LAN baseline." }
$powerShellPath = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
$action = New-ScheduledTaskAction -Execute $powerShellPath -Argument "-NoLogo -NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -File `"$installedController`" -Mode Run"
$trigger = New-ScheduledTaskTrigger -AtStartup
$principalSettings = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -RestartCount 10 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Principal $principalSettings -Settings $settings -Description "Fixed-function CTC ARCH LAN enable/disable controller" | Out-Null
Start-ScheduledTask -TaskName $taskName
Write-Output "Installed and started $taskName for $LanSubnet."
Write-Output "Caddy remains loopback-only; LAN access is provided only by controlled TCP 80/443 forwarding."
