<# Fail-closed uninstall for the CTC ARCH LAN controller. #>
[CmdletBinding()]
param([switch]$ConfirmRemoval)
$ErrorActionPreference = "Stop"
if (-not $ConfirmRemoval) { throw "Pass -ConfirmRemoval to uninstall the controller." }
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw "Run this uninstaller elevated." }
$taskName = "CTC ARCH LAN Controller"
$installRoot = Join-Path $env:ProgramFiles "CTC ARCH\LanController"
$controller = Join-Path $installRoot "CTCArchLanController.ps1"
if (Test-Path -LiteralPath $controller) { & $controller -Mode DisableOnly }
if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) { Stop-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue; Unregister-ScheduledTask -TaskName $taskName -Confirm:$false }
if (Test-Path -LiteralPath $installRoot) { Remove-Item -LiteralPath $installRoot -Recurse -Force }
Write-Output "The LAN controller was removed. LAN forwarding remains disabled and blocking rules remain in place."
