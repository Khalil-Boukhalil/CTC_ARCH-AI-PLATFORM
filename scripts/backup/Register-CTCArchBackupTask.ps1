[CmdletBinding()]
param(
    [switch]$Register,
    [switch]$ConfirmRegistration
)

$ErrorActionPreference = "Stop"
$isAdministrator = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator
)
if (-not $isAdministrator) {
    throw "S4U task registration requires an elevated PowerShell window. No Windows password is requested or stored."
}
if (-not $Register -or -not $ConfirmRegistration) {
    throw "Registration requires both -Register and -ConfirmRegistration."
}

$backupScript = (Resolve-Path (Join-Path $PSScriptRoot "Invoke-CTCArchNightlyBackup.ps1")).Path
$projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot "..\.."))
# S4U stores no Windows password and can launch without an interactive token.
# It has no network or EFS access, so the task intentionally targets local,
# plaintext backup storage protected externally by BitLocker and NTFS ACLs.
$powerShell = (Get-Command powershell.exe -ErrorAction Stop).Source
$identity = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$taskName = "CTC-ARCH Nightly Backup"

$action = New-ScheduledTaskAction -Execute $powerShell `
    -Argument "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$backupScript`"" `
    -WorkingDirectory $projectRoot
$trigger = New-ScheduledTaskTrigger -Daily -At "02:00"
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -WakeToRun `
    -ExecutionTimeLimit (New-TimeSpan -Hours 1) `
    -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId $identity -LogonType S4U -RunLevel Limited
$task = New-ScheduledTask -Action $action -Trigger $trigger -Settings $settings -Principal $principal `
    -Description "Runs the local CTC-ARCH backup at 02:00 without storing a Windows password. Docker Desktop must already be available."

Register-ScheduledTask -TaskName $taskName -InputObject $task -Force | Out-Null
Write-Output "Registered '$taskName' for 02:00 daily with an S4U principal (no stored password)."
Write-Warning "The task can launch without an active session, but backup completion still requires the user-session-dependent Docker Desktop backend to be available."
