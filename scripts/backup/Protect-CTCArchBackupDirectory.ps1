[CmdletBinding()]
param(
    [string]$BackupRoot,
    [switch]$ConfirmAclChange
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

if (-not $ConfirmAclChange) {
    throw "Changing backup permissions requires -ConfirmAclChange."
}

$projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot "..\.."))
if (-not $BackupRoot) {
    $BackupRoot = Join-Path $projectRoot "backups"
} elseif (-not [IO.Path]::IsPathRooted($BackupRoot)) {
    $BackupRoot = Join-Path $projectRoot $BackupRoot
}

$backupRootFull = [IO.Path]::GetFullPath($BackupRoot).TrimEnd("\")
if (-not (Test-Path -LiteralPath $backupRootFull -PathType Container)) {
    throw "Backup directory does not exist: $backupRootFull"
}

$currentSid = [Security.Principal.WindowsIdentity]::GetCurrent().User
$systemSid = [Security.Principal.SecurityIdentifier]::new("S-1-5-18")
$administratorsSid = [Security.Principal.SecurityIdentifier]::new("S-1-5-32-544")
$inheritance = [Security.AccessControl.InheritanceFlags]::ContainerInherit -bor
    [Security.AccessControl.InheritanceFlags]::ObjectInherit
$propagation = [Security.AccessControl.PropagationFlags]::None
$allow = [Security.AccessControl.AccessControlType]::Allow
$rights = [Security.AccessControl.FileSystemRights]::FullControl

$acl = [Security.AccessControl.DirectorySecurity]::new()
$acl.SetOwner($currentSid)
$acl.SetAccessRuleProtection($true, $false)
foreach ($sid in @($currentSid, $systemSid, $administratorsSid)) {
    $acl.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new(
        $sid, $rights, $inheritance, $propagation, $allow
    ))
}

Set-Acl -LiteralPath $backupRootFull -AclObject $acl

$verified = Get-Acl -LiteralPath $backupRootFull
$allowedSids = @($currentSid.Value, $systemSid.Value, $administratorsSid.Value)
$unexpected = @($verified.Access | Where-Object {
    $_.AccessControlType -eq "Allow" -and
    $_.IdentityReference.Translate([Security.Principal.SecurityIdentifier]).Value -notin $allowedSids
})
if ($unexpected.Count -gt 0) {
    throw "Backup ACL verification found an unexpected allowed identity."
}

Write-Output "Restricted backup directory ACL to the current operator, SYSTEM, and local Administrators."
Write-Warning "This ACL is access control, not encryption. Verify BitLocker separately from an elevated Windows session."
