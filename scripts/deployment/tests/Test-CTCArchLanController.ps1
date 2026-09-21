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
foreach ($required in @('ValidateSet("Run", "RunOnce", "DisableOnly")', '$ports = @(443, 80)', '127.0.0.1', 'ctc-reverse-proxy', 'heartbeat', 'Get-NetAdapter -Physical', 'IPv4DefaultGateway', 'Multiple active physical LAN interfaces are ambiguous', 'NetworkCategory -ne "Private"')) {
    if (-not $controller.Contains($required)) { throw "Missing controller safety invariant: $required" }
}
$installer = Get-Content -LiteralPath $installerPath -Raw
foreach ($required in @("ProgramFiles", "icacls.exe", "S-1-5-18", "CTC_WEB_BIND_ADDRESS=127.0.0.1", "New-ScheduledTaskPrincipal", "Test-CaddyLoopbackBinding", "Wait-HostWebPortsReleased", "-not (Test-CaddyLoopbackBinding)", "attempt -le 6", "Test-CaddyHealthy")) {
    if (-not $installer.Contains($required)) { throw "Missing installer safety invariant: $required" }
}
if ($installer.Contains('LanSubnet')) { throw "Installer must not require or persist a LAN subnet." }
$stopIndex = $installer.IndexOf('Stop-ScheduledTask -TaskName $taskName')
$cleanupIndex = $installer.IndexOf('& $installedController -Mode DisableOnly')
$copyIndex = $installer.IndexOf('Copy-Item -LiteralPath $sourceController')
if ($stopIndex -lt 0 -or $cleanupIndex -lt $stopIndex -or $copyIndex -lt $cleanupIndex) {
    throw "Installer must stop and clean the existing controller before replacing its tracked configuration."
}

# Execute the actual detection helpers with narrow cmdlet fakes. This verifies
# CIDR derivation and the fail-closed ambiguous-interface branch without making
# firewall, portproxy, Docker, or Scheduled Task changes.
$ast = [Management.Automation.Language.Parser]::ParseFile($controllerPath, [ref]$null, [ref]$null)
$helperNames = @('ConvertTo-IPv4Number', 'ConvertFrom-IPv4Number', 'Test-PrivateIPv4', 'Get-DetectedLan', 'Test-FirewallSubnet')
foreach ($name in $helperNames) {
    $definition = $ast.Find({ param($node) $node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq $name }, $true)
    if (-not $definition) { throw "Missing detection helper $name." }
    . ([scriptblock]::Create($definition.Extent.Text))
}
$script:multipleAdapters = $false
function Get-NetAdapter {
    param([switch]$Physical)
    $items = @([pscustomobject]@{ Status='Up'; HardwareInterface=$true; Name='Wi-Fi'; InterfaceDescription='Physical Wi-Fi'; ifIndex=8 })
    if ($script:multipleAdapters) { $items += [pscustomobject]@{ Status='Up'; HardwareInterface=$true; Name='Ethernet'; InterfaceDescription='Physical Ethernet'; ifIndex=9 } }
    return $items
}
function Get-NetIPConfiguration {
    param([int]$InterfaceIndex)
    return [pscustomobject]@{ IPv4DefaultGateway=@([pscustomobject]@{ NextHop='192.168.10.1' }) }
}
function Get-NetConnectionProfile {
    param([int]$InterfaceIndex, [object]$ErrorAction)
    return [pscustomobject]@{ NetworkCategory='Private' }
}
function Get-NetIPAddress {
    param([int]$InterfaceIndex, [string]$AddressFamily, [object]$ErrorAction)
    $ip = if ($InterfaceIndex -eq 8) { '192.168.10.106' } else { '10.20.30.40' }
    return [pscustomobject]@{ AddressState='Preferred'; PrefixOrigin='Dhcp'; IPAddress=$ip; PrefixLength=24 }
}
$detected = Get-DetectedLan ([pscustomobject]@{ PreferredInterfaceAlias=''; DockerPath='docker.exe'; AppliedAddresses=@() })
if ($detected.HostIp -ne '192.168.10.106' -or $detected.Subnet -ne '192.168.10.0/24' -or $detected.InterfaceAlias -ne 'Wi-Fi') {
    throw "Automatic physical LAN detection returned an unexpected result."
}
$script:multipleAdapters = $true
$ambiguousFailed = $false
try { Get-DetectedLan ([pscustomobject]@{ PreferredInterfaceAlias=''; DockerPath='docker.exe'; AppliedAddresses=@() }) | Out-Null } catch {
    $ambiguousFailed = $_.Exception.Message -like 'Multiple active physical LAN interfaces*'
}
if (-not $ambiguousFailed) { throw "Multiple physical LAN interfaces did not fail closed." }
if (-not (Test-FirewallSubnet '192.168.10.0/24' '192.168.10.0/24')) { throw "CIDR firewall subnet verification failed." }
if (-not (Test-FirewallSubnet '192.168.10.0/255.255.255.0' '192.168.10.0/24')) { throw "Windows dotted-mask firewall subnet verification failed." }
if (Test-FirewallSubnet 'Any' '192.168.10.0/24') { throw "Broad firewall subnet was incorrectly accepted." }
if (Test-FirewallSubnet '192.168.11.0/255.255.255.0' '192.168.10.0/24') { throw "Different firewall subnet was incorrectly accepted." }
Write-Output "PASS: LAN controller syntax and fixed-function safety invariants"
