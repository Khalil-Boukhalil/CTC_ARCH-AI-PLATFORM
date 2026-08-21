[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidatePattern('^\d{1,3}(\.\d{1,3}){3}/\d{1,2}$')]
    [string]$LanSubnet,
    [Parameter(Mandatory)]
    [switch]$ConfirmConfiguration
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw "Run this script from an elevated PowerShell session."
}
$subnetParts = $LanSubnet.Split('/')
$networkAddress = $null
if (-not [Net.IPAddress]::TryParse($subnetParts[0], [ref]$networkAddress) -or
    $networkAddress.AddressFamily -ne [Net.Sockets.AddressFamily]::InterNetwork -or
    [int]$subnetParts[1] -lt 1 -or [int]$subnetParts[1] -gt 32) {
    throw "LanSubnet must be a valid IPv4 CIDR."
}
$prefixLength = [int]$subnetParts[1]
function ConvertTo-IPv4Number {
    param([Parameter(Mandatory)][Net.IPAddress]$Address)
    $bytes = $Address.GetAddressBytes()
    return ([uint64]$bytes[0] -shl 24) -bor ([uint64]$bytes[1] -shl 16) -bor `
        ([uint64]$bytes[2] -shl 8) -bor [uint64]$bytes[3]
}
$ipv4AllBits = [uint64]4294967295
$mask = ($ipv4AllBits -shl (32 - $prefixLength)) -band $ipv4AllBits
$networkNumber = ConvertTo-IPv4Number -Address $networkAddress
if (($networkNumber -band $mask) -ne $networkNumber) {
    throw "LanSubnet must use the canonical network address for its prefix."
}
$activeProfiles = @(Get-NetConnectionProfile | Where-Object IPv4Connectivity -ne "Disconnected")
if (-not $activeProfiles -or $activeProfiles.NetworkCategory -contains "Public") {
    throw "An active network is not Private/DomainAuthenticated; firewall configuration was not changed."
}
$activeAddresses = @(Get-NetIPAddress -AddressFamily IPv4 | Where-Object {
    $_.InterfaceIndex -in $activeProfiles.InterfaceIndex -and $_.IPAddress -ne "127.0.0.1"
})
$addressInSubnet = $activeAddresses | Where-Object {
    $candidate = [Net.IPAddress]::Parse($_.IPAddress)
    ((ConvertTo-IPv4Number -Address $candidate) -band $mask) -eq $networkNumber
}
if (-not $addressInSubnet) {
    throw "No active host IPv4 address belongs to $LanSubnet; firewall configuration was not changed."
}

$ruleNames = @("CTC-ARCH HTTPS (LAN)", "CTC-ARCH HTTP Redirect (LAN)")
foreach ($ruleName in $ruleNames) {
    Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue | Remove-NetFirewallRule
}
New-NetFirewallRule -DisplayName $ruleNames[0] -Direction Inbound -Action Allow `
    -Protocol TCP -LocalPort 443 -RemoteAddress $LanSubnet -Profile Private | Out-Null
New-NetFirewallRule -DisplayName $ruleNames[1] -Direction Inbound -Action Allow `
    -Protocol TCP -LocalPort 80 -RemoteAddress $LanSubnet -Profile Private | Out-Null

$staleRule = Get-NetFirewallRule -DisplayName "CTC-ARCH Open WebUI" -ErrorAction SilentlyContinue
if ($staleRule) {
    $staleRule | Disable-NetFirewallRule
}
Write-Output "CTC-ARCH inbound access is limited to TCP 80/443 from $LanSubnet on Private networks."
Write-Output "No internal application or database port was opened."
