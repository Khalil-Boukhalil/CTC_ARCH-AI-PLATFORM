[CmdletBinding()]
param(
    [switch]$Register,
    [switch]$ConfirmRegistration
)

$ErrorActionPreference = "Stop"
if (-not $Register -or -not $ConfirmRegistration) {
    throw "Registration requires both -Register and -ConfirmRegistration."
}

$backupScript = (Resolve-Path (Join-Path $PSScriptRoot "Invoke-CTCArchNightlyBackup.ps1")).Path
$powerShell = (Get-Command pwsh.exe -ErrorAction Stop).Source
$identity = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$taskName = "CTC-ARCH Nightly Backup"

$action = New-ScheduledTaskAction -Execute $powerShell `
    -Argument "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$backupScript`""
$trigger = New-ScheduledTaskTrigger -Daily -At "02:00"
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable `
    -ExecutionTimeLimit (New-TimeSpan -Hours 1) `
    -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited
$task = New-ScheduledTask -Action $action -Trigger $trigger -Settings $settings -Principal $principal `
    -Description "Verifies CTC-ARCH dependencies and creates a 14-backup retained nightly backup."

Register-ScheduledTask -TaskName $taskName -InputObject $task -Force | Out-Null
Write-Output "Registered current-user task '$taskName' for 02:00 daily."
