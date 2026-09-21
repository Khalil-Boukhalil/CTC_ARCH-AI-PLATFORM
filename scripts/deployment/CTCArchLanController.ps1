<#
.SYNOPSIS
  Fixed-function CTC ARCH LAN controller. Installed copy only; not a web shell.
#>
[CmdletBinding()]
param([ValidateSet("Run", "RunOnce", "DisableOnly")][string]$Mode = "Run")

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
$controllerVersion = "1.1.1"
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
    if (-not $value.DockerPath) { throw "Controller configuration is incomplete." }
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
function ConvertFrom-IPv4Number([uint64]$Value) {
    return "$(($Value -shr 24) -band 255).$(($Value -shr 16) -band 255).$(($Value -shr 8) -band 255).$($Value -band 255)"
}
function Test-PrivateIPv4([Net.IPAddress]$Address) {
    $bytes = $Address.GetAddressBytes()
    return $bytes[0] -eq 10 -or ($bytes[0] -eq 172 -and $bytes[1] -ge 16 -and $bytes[1] -le 31) -or ($bytes[0] -eq 192 -and $bytes[1] -eq 168)
}
function Get-DetectedLan($Config) {
    $excluded = '(?i)(loopback|virtual|hyper-v|vethernet|docker|wsl|vmware|virtualbox|vpn|wireguard|tailscale|tunnel|tap|tun)'
    $adapters = @(Get-NetAdapter -Physical | Where-Object {
        $_.Status -eq "Up" -and $_.HardwareInterface -and
        $_.Name -notmatch $excluded -and $_.InterfaceDescription -notmatch $excluded
    })
    $preferredProperty = $Config.PSObject.Properties['PreferredInterfaceAlias']
    $preferredAlias = if ($preferredProperty) { [string]$preferredProperty.Value } else { "" }
    if ($preferredAlias) {
        $adapters = @($adapters | Where-Object Name -eq $preferredAlias)
        if ($adapters.Count -ne 1) { throw "The explicitly configured physical interface is not active." }
    }
    $candidates = @()
    foreach ($adapter in $adapters) {
        $configuration = Get-NetIPConfiguration -InterfaceIndex $adapter.ifIndex
        if (-not $configuration.IPv4DefaultGateway) { continue }
        $profile = Get-NetConnectionProfile -InterfaceIndex $adapter.ifIndex -ErrorAction SilentlyContinue
        $addresses = @(Get-NetIPAddress -InterfaceIndex $adapter.ifIndex -AddressFamily IPv4 -ErrorAction Stop | Where-Object {
            $_.AddressState -eq "Preferred" -and $_.PrefixOrigin -ne "WellKnown" -and $_.IPAddress -notlike "169.254.*"
        })
        foreach ($address in $addresses) {
            $parsed = [Net.IPAddress]::Parse([string]$address.IPAddress)
            if (-not (Test-PrivateIPv4 $parsed)) { continue }
            $prefix = [int]$address.PrefixLength
            if ($prefix -lt 8 -or $prefix -gt 30) { continue }
            $allBits = [uint64]4294967295
            $mask = ($allBits -shl (32 - $prefix)) -band $allBits
            $network = (ConvertTo-IPv4Number $parsed) -band $mask
            $candidates += [pscustomobject]@{
                InterfaceAlias = [string]$adapter.Name
                InterfaceIndex = [int]$adapter.ifIndex
                HostIp = [string]$address.IPAddress
                PrefixLength = $prefix
                Subnet = "$(ConvertFrom-IPv4Number $network)/$prefix"
                NetworkCategory = if ($profile) { [string]$profile.NetworkCategory } else { "Unknown" }
            }
        }
    }
    if ($candidates.Count -eq 0) { throw "No active physical Wi-Fi or Ethernet interface has a private IPv4 default route." }
    if ($candidates.Count -gt 1) { throw "Multiple active physical LAN interfaces are ambiguous; configure PreferredInterfaceAlias explicitly." }
    return $candidates[0]
}
function Assert-PrivateProfile($Detected) {
    if ($Detected.NetworkCategory -ne "Private") { throw "The detected LAN interface must use the Windows Private network profile before LAN access can be enabled." }
}
function Test-CanonicalSubnet([string]$Subnet) {
    $parts = $Subnet.Split('/')
    $network = [Net.IPAddress]::Parse($parts[0]); $prefix = [int]$parts[1]
    $allBits = [uint64]4294967295
    $mask = ($allBits -shl (32 - $prefix)) -band $allBits
    return ((ConvertTo-IPv4Number $network) -band $mask) -eq (ConvertTo-IPv4Number $network)
}
function Test-FirewallSubnet([object]$ActualAddresses, [string]$ExpectedSubnet) {
    $parts = $ExpectedSubnet.Split('/')
    if ($parts.Count -ne 2) { return $false }
    $network = [Net.IPAddress]::Parse($parts[0])
    $prefix = [int]$parts[1]
    if ($prefix -lt 0 -or $prefix -gt 32) { return $false }
    $maskNumber = if ($prefix -eq 0) { [uint64]0 } else { ([uint64]4294967295 -shl (32 - $prefix)) -band [uint64]4294967295 }
    $dottedMask = ConvertFrom-IPv4Number $maskNumber
    $accepted = @($ExpectedSubnet, "$($network.IPAddressToString)/$dottedMask")
    foreach ($address in @($ActualAddresses)) {
        if ($accepted -contains [string]$address) { return $true }
    }
    return $false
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
function Set-EnabledNetwork($Config, $Detected) {
    $HostIp = [string]$Detected.HostIp
    $Subnet = [string]$Detected.Subnet
    if (-not (Test-CanonicalSubnet $Subnet)) { throw "Detected LAN subnet is not canonical." }
    Set-DisabledNetwork $Config
    foreach ($port in $ports) { if (Get-PortProxyValue $HostIp $port) { throw "A non-CTC port proxy already owns $HostIp`:$port." } }
    Remove-NamedRules $blockRules
    $ipHelper = Get-Service -Name iphlpsvc
    if ($ipHelper.Status -ne "Running") { Start-Service -Name iphlpsvc }
    New-NetFirewallRule -DisplayName $allowRules[0] -Direction Inbound -Action Allow -Protocol TCP -LocalAddress $HostIp -LocalPort 443 -RemoteAddress $Subnet -Profile Private | Out-Null
    New-NetFirewallRule -DisplayName $allowRules[1] -Direction Inbound -Action Allow -Protocol TCP -LocalAddress $HostIp -LocalPort 80 -RemoteAddress $Subnet -Profile Private | Out-Null
    foreach ($port in $ports) {
        & $env:SystemRoot\System32\netsh.exe interface portproxy add v4tov4 listenaddress=$HostIp listenport=$Port connectaddress=127.0.0.1 connectport=$Port protocol=tcp | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "Could not create CTC port proxy $HostIp`:$port." }
    }
    $Config.AppliedAddresses = @($HostIp)
    Save-ControllerConfig $Config
}
function Test-NetworkEnabled($Config, $Detected) {
    $HostIp = [string]$Detected.HostIp
    $Subnet = [string]$Detected.Subnet
    if (@($Config.AppliedAddresses).Count -ne 1 -or [string]$Config.AppliedAddresses[0] -ne $HostIp) { return $false }
    foreach ($port in $ports) { if ((Get-PortProxyValue $HostIp $port) -ne "127.0.0.1/$port") { return $false } }
    for ($index = 0; $index -lt $allowRules.Count; $index++) {
        $name = $allowRules[$index]
        $rule = Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue
        if (-not $rule -or $rule.Enabled -ne "True" -or $rule.Action -ne "Allow" -or $rule.Profile -notmatch "Private") { return $false }
        $portFilter = $rule | Get-NetFirewallPortFilter
        $addressFilter = $rule | Get-NetFirewallAddressFilter
        if ([int]$portFilter.LocalPort -ne $ports[$index] -or $addressFilter.LocalAddress -notcontains $HostIp -or -not (Test-FirewallSubnet $addressFilter.RemoteAddress $Subnet)) { return $false }
    }
    if ((Get-Service -Name iphlpsvc).Status -ne "Running") { return $false }
    return $true
}
function Get-RequestedState($Config) { return (Invoke-Docker $Config @("exec", "ctc-admin-api", "python", "lan_cli.py", "get-requested") | ConvertFrom-Json) }
function Send-Heartbeat($Config, [string]$Actor, $Detected) {
    Invoke-Docker $Config @("exec", "ctc-admin-api", "python", "lan_cli.py", "heartbeat", "--controller-id", $Actor, "--controller-version", $controllerVersion, "--subnet", [string]$Detected.Subnet, "--host-ip", [string]$Detected.HostIp) | Out-Null
}
function Begin-Apply($Config, [string]$Actor, [int]$Version) {
    $claim = Invoke-Docker $Config @("exec", "ctc-admin-api", "python", "lan_cli.py", "begin-apply", "--version", [string]$Version, "--actor", $Actor) | ConvertFrom-Json
    return [bool]$claim.claimed
}
function Record-Result($Config, [string]$Actor, [int]$Version, [bool]$Enabled, $Detected = $null, [string]$ErrorText = "") {
    $arguments = @("exec", "ctc-admin-api", "python", "lan_cli.py", "record-result", "--enabled", $Enabled.ToString().ToLowerInvariant(), "--actor", $Actor, "--version", [string]$Version)
    if ($Detected) {
        $arguments += @("--host-ip", [string]$Detected.HostIp)
        $arguments += @("--subnet", [string]$Detected.Subnet)
    }
    if ($ErrorText) { $arguments += @("--error", $ErrorText.Substring(0, [Math]::Min(500, $ErrorText.Length))) }
    Invoke-Docker $Config $arguments | Out-Null
}
function Invoke-ControllerCycle {
    $config = Read-ControllerConfig
    $actor = "host:$env:COMPUTERNAME:CTCArchLanController"
    $detected = $null
    try {
        $detected = Get-DetectedLan $config
        $config | Add-Member -NotePropertyName DetectedHostIp -NotePropertyValue ([string]$detected.HostIp) -Force
        $config | Add-Member -NotePropertyName DetectedSubnet -NotePropertyValue ([string]$detected.Subnet) -Force
        $config | Add-Member -NotePropertyName DetectedInterfaceAlias -NotePropertyValue ([string]$detected.InterfaceAlias) -Force
        Save-ControllerConfig $config
        Assert-DockerExposure $config
        Send-Heartbeat $config $actor $detected
        $state = Get-RequestedState $config
        $actualEnabled = Test-NetworkEnabled $config $detected
        $needsApply = ([bool]$state.requested_enabled -ne $actualEnabled) -or ([bool]$state.effective_enabled -ne $actualEnabled) -or [bool]$state.last_error
        if (-not $needsApply) { return }
        if (-not (Begin-Apply $config $actor ([int]$state.version))) { return }
        if ([bool]$state.requested_enabled) {
            Assert-PrivateProfile $detected
            Set-EnabledNetwork $config $detected
            Assert-DockerExposure $config
            if (-not (Test-NetworkEnabled $config $detected)) { throw "Enabled network verification failed." }
            Record-Result $config $actor ([int]$state.version) $true $detected
        } else {
            Set-DisabledNetwork $config
            Assert-DockerExposure $config
            Record-Result $config $actor ([int]$state.version) $false $detected
        }
    } catch {
        $safeError = $_.Exception.Message
        try { Set-DisabledNetwork $config } catch { $safeError = "Fail-closed cleanup failed." }
        try { $state = Get-RequestedState $config; Record-Result $config $actor ([int]$state.version) $false $detected $safeError } catch { }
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
