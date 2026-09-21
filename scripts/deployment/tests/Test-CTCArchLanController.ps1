$ErrorActionPreference = "Stop"
$deployment = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$controllerPath = Join-Path $deployment "CTCArchLanController.ps1"
$installerPath = Join-Path $deployment "Install-CTCArchLanController.ps1"
$uninstallerPath = Join-Path $deployment "Uninstall-CTCArchLanController.ps1"
$files = @($controllerPath, $installerPath, $uninstallerPath)
foreach ($file in $files) {
    $tokens = $null; $errors = $null
    [Management.Automation.Language.Parser]::ParseFile($file, [ref]$tokens, [ref]$errors) | Out-Null
    if ($errors.Count) { throw "PowerShell syntax errors in $file." }
}
$controller = Get-Content -LiteralPath $controllerPath -Raw
foreach ($forbidden in @("Invoke-Expression", "iex ", "Start-Process", "docker compose", "-EncodedCommand", "ScriptBlock::Create")) {
    if ($controller.IndexOf($forbidden, [StringComparison]::OrdinalIgnoreCase) -ge 0) {
        throw "Forbidden general execution primitive in installed controller: $forbidden"
    }
}
foreach ($required in @('ValidateSet("Run", "RunOnce", "DisableOnly")', '$ports = @(443, 80)', '127.0.0.1', 'ctc-reverse-proxy', 'heartbeat')) {
    if (-not $controller.Contains($required)) { throw "Missing controller safety invariant: $required" }
}
$installer = Get-Content -LiteralPath $installerPath -Raw
foreach ($required in @("ProgramFiles", "icacls.exe", "S-1-5-18", "CTC_WEB_BIND_ADDRESS=127.0.0.1", "New-ScheduledTaskPrincipal")) {
    if (-not $installer.Contains($required)) { throw "Missing installer safety invariant: $required" }
}
Write-Output "PASS: LAN controller syntax and fixed-function safety invariants"
