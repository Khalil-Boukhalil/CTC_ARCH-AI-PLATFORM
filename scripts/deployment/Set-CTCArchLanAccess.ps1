<#
.SYNOPSIS
  Safely apply the SUPERADMIN-requested LAN exposure state on a Windows host.

.DESCRIPTION
  This fixed-function host helper is intentionally not callable by a container.
  It accepts no command text. It changes only CTC_WEB_BIND_ADDRESS, the two named
  CTC firewall rules, and the reverse-proxy container; then it verifies that no
  internal service acquired a host port and records the effective state.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [switch]$ApplyRequestedState,
    [ValidatePattern('^\d{1,3}(\.\d{1,3}){3}/\d{1,2}$')]
    [string]$LanSubnet,
    [Parameter(Mandatory)]
    [switch]$ConfirmConfiguration
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
$projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot "..\.."))
$envPath = Join-Path $projectRoot ".env"
$ruleNames = @("CTC-ARCH HTTPS (LAN)", "CTC-ARCH HTTP Redirect (LAN)")
$internalContainers = @("ctc-postgres", "litellm", "ctc-ai-router", "ctc-admin-api", "ctc-artifact-service", "open-webui", "ctc-redis", "ctc-admin-dashboard", "ctc-collaboration-worker")

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw "Run this script from an elevated PowerShell session."
}
if (-not (Test-Path -LiteralPath $envPath)) { throw "Missing $envPath." }

Push-Location $projectRoot
try {
    $requestText = (& docker exec ctc-admin-api python lan_cli.py get-requested 2>&1 | Out-String).Trim()
    if ($LASTEXITCODE -ne 0) { throw "Could not read the requested LAN state from Admin API." }
    $request = $requestText | ConvertFrom-Json
    $enable = [bool]$request.requested_enabled
    if ($enable -and -not $LanSubnet) { throw "-LanSubnet is required for an enable request." }

    $utf8 = [Text.UTF8Encoding]::new($false)
    function Set-BindAddress([string]$Address) {
        if ($Address -notin @("127.0.0.1", "0.0.0.0")) { throw "Invalid bind address." }
        $lines = [Collections.Generic.List[string]]::new()
        $found = $false
        foreach ($line in [IO.File]::ReadAllLines($envPath)) {
            if ($line -match '^CTC_WEB_BIND_ADDRESS=') {
                $lines.Add("CTC_WEB_BIND_ADDRESS=$Address")
                $found = $true
            } else { $lines.Add($line) }
        }
        if (-not $found) { $lines.Add("CTC_WEB_BIND_ADDRESS=$Address") }
        [IO.File]::WriteAllLines($envPath, $lines, $utf8)
    }
    function Remove-LanRules {
        foreach ($name in $ruleNames) {
            Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue | Remove-NetFirewallRule
        }
    }
    function Start-ReverseProxy {
        & docker compose up -d --no-deps --force-recreate reverse-proxy | Out-Host
        if ($LASTEXITCODE -ne 0) { throw "Reverse proxy recreation failed." }
    }
    function Assert-Exposure([string]$ExpectedAddress) {
        $bindings = (& docker inspect ctc-reverse-proxy --format '{{json .HostConfig.PortBindings}}') | ConvertFrom-Json
        foreach ($port in @("80/tcp", "443/tcp")) {
            $binding = $bindings.$port
            if (-not $binding -or $binding[0].HostIp -ne $ExpectedAddress) {
                throw "Reverse proxy $port is not bound to $ExpectedAddress."
            }
        }
        foreach ($container in $internalContainers) {
            $published = (& docker inspect $container --format '{{json .HostConfig.PortBindings}}').Trim()
            if ($LASTEXITCODE -ne 0) { throw "Could not inspect $container." }
            if ($published -and $published -ne "null" -and $published -ne "{}") {
                throw "Internal service $container unexpectedly has a published host port."
            }
        }
    }

    try {
        if ($enable) {
            & (Join-Path $PSScriptRoot "Configure-CTCArchFirewall.ps1") -LanSubnet $LanSubnet -ConfirmConfiguration
            Set-BindAddress "0.0.0.0"
            Start-ReverseProxy
            Assert-Exposure "0.0.0.0"
        } else {
            Set-BindAddress "127.0.0.1"
            Start-ReverseProxy
            Assert-Exposure "127.0.0.1"
            Remove-LanRules
        }

        $actor = "host:$([Environment]::MachineName):$([Environment]::UserName)"
        $recordArgs = @("exec", "ctc-admin-api", "python", "lan_cli.py", "record-result", "--enabled", $enable.ToString().ToLowerInvariant(), "--actor", $actor)
        if ($enable) { $recordArgs += @("--subnet", $LanSubnet) }
        & docker @recordArgs | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "Applied state could not be recorded." }
        Write-Output ("LAN access is now {0}." -f $(if ($enable) { "enabled for $LanSubnet" } else { "disabled (local-only)" }))
        Write-Output "Only reverse-proxy ports 80/443 are published; internal services remain private."
    } catch {
        # Fail closed even if enablement only partially completed.
        Set-BindAddress "127.0.0.1"
        try { Start-ReverseProxy } catch { Write-Warning "Could not restore the local reverse-proxy binding automatically." }
        try { Remove-LanRules } catch { Write-Warning "Could not remove the CTC LAN firewall rules automatically." }
        $actor = "host:$([Environment]::MachineName):$([Environment]::UserName)"
        $safeError = $_.Exception.Message
        try {
            & docker exec ctc-admin-api python lan_cli.py record-result --enabled false --actor $actor --error $safeError | Out-Null
        } catch { Write-Warning "Could not record the failed host operation." }
        throw
    }
} finally {
    Pop-Location
}
