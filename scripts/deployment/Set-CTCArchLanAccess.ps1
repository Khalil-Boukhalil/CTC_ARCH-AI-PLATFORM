<# Legacy recovery entry point. Normal operation is automatic after installation. #>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][switch]$ApplyRequestedState,
    [string]$LanSubnet,
    [Parameter(Mandatory)][switch]$ConfirmConfiguration
)
$ErrorActionPreference = "Stop"
$controller = Join-Path $env:ProgramFiles "CTC ARCH\LanController\CTCArchLanController.ps1"
if (-not (Test-Path -LiteralPath $controller)) {
    throw "The LAN controller is not installed. Run Install-CTCArchLanController.ps1 once from elevated PowerShell."
}
& $controller -Mode RunOnce
if ($LASTEXITCODE -ne 0) { throw "The installed LAN controller could not apply the requested state." }
Write-Output "The requested LAN state was applied by the installed fixed-function controller."
