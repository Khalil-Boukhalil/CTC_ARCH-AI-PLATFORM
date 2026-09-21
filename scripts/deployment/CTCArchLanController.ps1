<#
.SYNOPSIS
  Fixed-function CTC ARCH LAN controller. Installed copy only; not a web shell.
#>
[CmdletBinding()]
param([ValidateSet("Run", "RunOnce", "DisableOnly")][string]$Mode = "Run")

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
$controllerVersion = "1.0.0"
$configPath = Join-Path $PSScriptRoot "controller.json"
$allowRules = @("CTC-ARCH HTTPS (LAN)", "CTC-ARCH HTTP Redirect (LAN)")
$blockRules = @("CTC-ARCH HTTPS (LAN Disabled)", "CTC-ARCH HTTP (LAN Disabled)")
$ports = @(443, 80)
$internalContainers = @("ctc-postgres", "litellm", "ctc-ai-router", "ctc-admin-api", "ctc-artifact-service", "open-webui", "ctc-redis", "ctc-admin-dashboard", "ctc-collaboration-worker")
$portProxyKey = "HKLM:\SYSTEM\CurrentControlSet\Services\PortProxy\v4tov4\tcp"

function Assert-Administrator {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = [Security.Principal.WindowsPrincipal]::new($identity)
    if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw "The installed LAN controller must run elevated." }
}
function Read-ControllerConfig {
    if (-not (Test-Path -LiteralPath $configPath)) { throw "Controller configuration is missing." }
    $value = Get-Content -LiteralPath $configPath -Raw | ConvertFrom-Json
    if (-not $value.LanSubnet -or -not $value.DockerPath) { throw "Controller configuration is incomplete." }
    return $value
}
function Save-ControllerConfig($Config) {
    $temporary = "$configPath.tmp"
    $Config | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $temporary -Encoding UTF8
    Move-Item -LiteralPath $temporary -Destination $configPath -Force
}
function ConvertTo-IPv4Number([Net.IPAddress]$Address) {
    $bytes = $Address.GetAddressBytes()
    return ([uint64]$bytes[0] -shl 24) -bor ([uint64]$bytes[1] -shl 16) -bor ([uint64]$bytes[2] -shl 8) -bor [uint64]$bytes[3]
}
function Resolve-LanAddress([string]$Subnet) {
    $parts = $Subnet.Split('/')
    if ($parts.Count -ne 2) { throw "Configured LAN subnet is invalid." }
    $network = $null
    if (-not [Net.IPAddress]::TryParse($parts[0], [ref]$network) -or $network.AddressFamily -ne [Net.Sockets.AddressFamily]::InterNetwork) { throw "Configured LAN subnet is not IPv4." }
    $prefix = 0
    if (-not [int]::TryParse($parts[1], [ref]$prefix) -or $prefix -lt 1 -or $prefix -gt 32) { throw "Configured LAN prefix is invalid." }
    $allBits = [uint64]4294967295
    $mask = ($allBits -shl (32 - $prefix)) -band $allBits
    $networkNumber = ConvertTo-IPv4Number $network
    if (($networkNumber -band $mask) -ne $networkNumber) { throw "LAN subnet must be canonical." }
    $profiles = @(Get-NetConnectionProfile | Where-Object IPv4Connectivity -ne "Disconnected")
    if (-not $profiles -or $profiles.NetworkCategory -contains "Public") { throw "An active network profile is Public or unavailable." }
    $addresses = @(Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.InterfaceIndex -in $profiles.InterfaceIndex -and $_.IPAddress -ne "127.0.0.1" })
    $match = $addresses | Where-Object { $candidate = [Net.IPAddress]::Parse($_.IPAddress); ((ConvertTo-IPv4Number $candidate) -band $mask) -eq $networkNumber } | Select-Object -First 1
    if (-not $match) { throw "No active private host address belongs to $Subnet." }
    return [string]$match.IPAddress
}
function Invoke-Docker($Config, [string[]]$Arguments) {
    $output = & $Config.DockerPath @Arguments 2>&1 | Out-String
    if ($LASTEXITCODE -ne 0) { throw "Required Docker operation failed." }
    return $output.Trim()
}
function Assert-DockerExposure($Config) {
    $bindings = Invoke-Docker $Config @("inspect", "ctc-reverse-proxy", "--format", "{{json .HostConfig.PortBindings}}") | ConvertFrom-Json
    foreach ($port in @("80/tcp", "443/tcp")) {
        $binding = $bindings.$port
        if (-not $binding -or $binding.Count -ne 1 -or $binding[0].HostIp -ne "127.0.0.1") { throw "Caddy is not exclusively bound to host loopback." }
    }
    foreach ($container in $internalContainers) {
        $published = Invoke-Docker $Config @("inspect", $container, "--format", "{{json .HostConfig.PortBindings}}")
        if ($published -and $published -ne "null" -and $published -ne "{}") { throw "Internal service $container has a published host port." }
    }
}
function Get-PortProxyValue([string]$Address, [int]$Port) {
    if (-not (Test-Path -LiteralPath $portProxyKey)) { return $null }
    $property = (Get-ItemProperty -LiteralPath $portProxyKey).PSObject.Properties | Where-Object Name -eq "$Address/$Port" | Select-Object -First 1
    if ($property) { return [string]$property.Value }
    return $null
}
function Remove-ExactPortProxy([string]$Address, [int]$Port) {
    if (Get-PortProxyValue $Address $Port) {
        & $env:SystemRoot\System32\netsh.exe interface portproxy delete v4tov4 listenaddress=$Address listenport=$Port protocol=tcp | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "Could not remove CTC port proxy $Address`:$Port." }
    }
}
function Remove-NamedRules([string[]]$Names) {
    foreach ($name in $Names) { Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue | Remove-NetFirewallRule }
}
function Set-DisabledNetwork($Config) {
    foreach ($address in @($Config.AppliedAddresses)) { foreach ($port in $ports) { Remove-ExactPortProxy ([string]$address) $port } }
    $Config.AppliedAddresses = @()
    Save-ControllerConfig $Config
    Remove-NamedRules $allowRules
    Remove-NamedRules $blockRules
    New-NetFirewallRule -DisplayName $blockRules[0] -Direction Inbound -Action Block -Protocol TCP -LocalPort 443 -Profile Any | Out-Null
    New-NetFirewallRule -DisplayName $blockRules[1] -Direction Inbound -Action Block -Protocol TCP -LocalPort 80 -Profile Any | Out-Null
}
function Set-EnabledNetwork($Config, [string]$HostIp) {
    Set-DisabledNetwork $Config
    foreach ($port in $ports) { if (Get-PortProxyValue $HostIp $port) { throw "A non-CTC port proxy already owns $HostIp`:$port." } }
    Remove-NamedRules $blockRules
    $ipHelper = Get-Service -Name iphlpsvc
    if ($ipHelper.Status -ne "Running") { Start-Service -Name iphlpsvc }
    New-NetFirewallRule -DisplayName $allowRules[0] -Direction Inbound -Action Allow -Protocol TCP -LocalAddress $HostIp -LocalPort 443 -RemoteAddress $Config.LanSubnet -Profile Private | Out-Null
    New-NetFirewallRule -DisplayName $allowRules[1] -Direction Inbound -Action Allow -Protocol TCP -LocalAddress $HostIp -LocalPort 80 -RemoteAddress $Config.LanSubnet -Profile Private | Out-Null
    foreach ($port in $ports) {
        & $env:SystemRoot\System32\netsh.exe interface portproxy add v4tov4 listenaddress=$HostIp listenport=$Port connectaddress=127.0.0.1 connectport=$Port protocol=tcp | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "Could not create CTC port proxy $HostIp`:$port." }
    }
    $Config.AppliedAddresses = @($HostIp)
    Save-ControllerConfig $Config
}
function Test-NetworkEnabled($Config, [string]$HostIp) {
    if (@($Config.AppliedAddresses).Count -ne 1 -or [string]$Config.AppliedAddresses[0] -ne $HostIp) { return $false }
    foreach ($port in $ports) { if ((Get-PortProxyValue $HostIp $port) -ne "127.0.0.1/$port") { return $false } }
    for ($index = 0; $index -lt $allowRules.Count; $index++) {
        $name = $allowRules[$index]
        $rule = Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue
        if (-not $rule -or $rule.Enabled -ne "True" -or $rule.Action -ne "Allow" -or $rule.Profile -notmatch "Private") { return $false }
        $portFilter = $rule | Get-NetFirewallPortFilter
        $addressFilter = $rule | Get-NetFirewallAddressFilter
        if ([int]$portFilter.LocalPort -ne $ports[$index] -or $addressFilter.LocalAddress -notcontains $HostIp -or $addressFilter.RemoteAddress -notcontains [string]$Config.LanSubnet) { return $false }
    }
    if ((Get-Service -Name iphlpsvc).Status -ne "Running") { return $false }
    return $true
}
function Get-RequestedState($Config) { return (Invoke-Docker $Config @("exec", "ctc-admin-api", "python", "lan_cli.py", "get-requested") | ConvertFrom-Json) }
function Send-Heartbeat($Config, [string]$Actor, [string]$HostIp) {
    Invoke-Docker $Config @("exec", "ctc-admin-api", "python", "lan_cli.py", "heartbeat", "--controller-id", $Actor, "--controller-version", $controllerVersion, "--subnet", [string]$Config.LanSubnet, "--host-ip", $HostIp) | Out-Null
}
function Begin-Apply($Config, [string]$Actor, [int]$Version) {
    $claim = Invoke-Docker $Config @("exec", "ctc-admin-api", "python", "lan_cli.py", "begin-apply", "--version", [string]$Version, "--actor", $Actor) | ConvertFrom-Json
    return [bool]$claim.claimed
}
function Record-Result($Config, [string]$Actor, [int]$Version, [bool]$Enabled, [string]$HostIp = "", [string]$ErrorText = "") {
    $arguments = @("exec", "ctc-admin-api", "python", "lan_cli.py", "record-result", "--enabled", $Enabled.ToString().ToLowerInvariant(), "--actor", $Actor, "--version", [string]$Version)
    if ($HostIp) { $arguments += @("--host-ip", $HostIp) }
    if ($Enabled) { $arguments += @("--subnet", [string]$Config.LanSubnet) }
    if ($ErrorText) { $arguments += @("--error", $ErrorText.Substring(0, [Math]::Min(500, $ErrorText.Length))) }
    Invoke-Docker $Config $arguments | Out-Null
}
function Invoke-ControllerCycle {
    $config = Read-ControllerConfig
    $actor = "host:$env:COMPUTERNAME:CTCArchLanController"
    $hostIp = ""
    try {
        $hostIp = Resolve-LanAddress ([string]$config.LanSubnet)
        Assert-DockerExposure $config
        Send-Heartbeat $config $actor $hostIp
        $state = Get-RequestedState $config
        $actualEnabled = Test-NetworkEnabled $config $hostIp
        $needsApply = ([bool]$state.requested_enabled -ne $actualEnabled) -or ([bool]$state.effective_enabled -ne $actualEnabled) -or [bool]$state.last_error
        if (-not $needsApply) { return }
        if (-not (Begin-Apply $config $actor ([int]$state.version))) { return }
        if ([bool]$state.requested_enabled) {
            Set-EnabledNetwork $config $hostIp
            Assert-DockerExposure $config
            if (-not (Test-NetworkEnabled $config $hostIp)) { throw "Enabled network verification failed." }
            Record-Result $config $actor ([int]$state.version) $true $hostIp
        } else {
            Set-DisabledNetwork $config
            Assert-DockerExposure $config
            Record-Result $config $actor ([int]$state.version) $false $hostIp
        }
    } catch {
        $safeError = $_.Exception.Message
        try { Set-DisabledNetwork $config } catch { $safeError = "Fail-closed cleanup failed." }
        try { $state = Get-RequestedState $config; Record-Result $config $actor ([int]$state.version) $false $hostIp $safeError } catch { }
        throw
    }
}

Assert-Administrator
if ($Mode -eq "DisableOnly") { $config = Read-ControllerConfig; Set-DisabledNetwork $config; exit 0 }
if ($Mode -eq "RunOnce") { Invoke-ControllerCycle; exit 0 }
while ($true) {
    try { Invoke-ControllerCycle } catch { Write-EventLog -LogName Application -Source "Windows PowerShell" -EntryType Error -EventId 4100 -Message "CTC ARCH LAN controller: $($_.Exception.Message)" -ErrorAction SilentlyContinue }
    Start-Sleep -Seconds 5
}
