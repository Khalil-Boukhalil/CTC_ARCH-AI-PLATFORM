[CmdletBinding()]
param(
    [switch]$Register,
    [switch]$ConfirmRegistration
)

$ErrorActionPreference = "Stop"
if (-not $Register -or -not $ConfirmRegistration) {
    throw "Registration requires both -Register and -ConfirmRegistration."
}

$startupScript = (Resolve-Path (Join-Path $PSScriptRoot "Start-CTCArch.ps1")).Path
$projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot "..\.."))
# Use the inbox executable rather than the per-user Microsoft Store pwsh path.
# Docker Desktop still requires an interactive Windows sign-in on this pilot.
$powerShell = (Get-Command powershell.exe -ErrorAction Stop).Source
$identity = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$taskName = "CTC-ARCH Platform Startup"

$action = New-ScheduledTaskAction -Execute $powerShell `
    -Argument "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$startupScript`"" `
    -WorkingDirectory $projectRoot
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $identity
$trigger.Delay = "PT1M"
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 15) `
    -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited
$task = New-ScheduledTask -Action $action -Trigger $trigger -Settings $settings -Principal $principal `
    -Description "Logon fallback: starts and verifies CTC-ARCH after Docker Desktop can enter the interactive user session. Pre-login recovery is not supported."

Register-ScheduledTask -TaskName $taskName -InputObject $task -Force | Out-Null
Write-Output "Registered '$taskName' with a one-minute interactive-logon delay."
Write-Warning "Docker Desktop is user-session dependent; this task does not provide pre-login recovery."
