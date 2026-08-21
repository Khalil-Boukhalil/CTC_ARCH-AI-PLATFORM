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
$powerShell = (Get-Command pwsh.exe -ErrorAction Stop).Source
$identity = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$taskName = "CTC-ARCH Platform Startup"

$action = New-ScheduledTaskAction -Execute $powerShell `
    -Argument "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$startupScript`""
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $identity
$trigger.Delay = "PT1M"
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 15) `
    -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited
$task = New-ScheduledTask -Action $action -Trigger $trigger -Settings $settings -Principal $principal `
    -Description "Starts and verifies the CTC-ARCH AI Platform after user logon."

Register-ScheduledTask -TaskName $taskName -InputObject $task -Force | Out-Null
Write-Output "Registered current-user task '$taskName' with a one-minute logon delay."
