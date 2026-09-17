<#
.SYNOPSIS
  Read-only readiness report for a candidate CTC ARCH company host (Windows).

.DESCRIPTION
  Collects the facts needed to plan the deployment. Changes nothing, prints no
  secrets, installs nothing. Run in an ELEVATED PowerShell for BitLocker and
  full firewall detail (it still works unelevated, with those fields marked).

  Output: a readable summary plus a JSON file next to -OutFile to send to the
  platform administrator. Review it before sharing: it contains hostnames,
  IP addresses and MAC addresses.
#>
[CmdletBinding()]
param([string]$OutFile = ".\ctc-arch-host-report.json")

$ErrorActionPreference = "Continue"
function Try-Get([scriptblock]$Block, $Default = "unavailable") { try { & $Block } catch { $Default } }

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
$os = Get-CimInstance Win32_OperatingSystem
$cs = Get-CimInstance Win32_ComputerSystem
$cpu = Get-CimInstance Win32_Processor | Select-Object -First 1

$report = [ordered]@{
    collected_at = (Get-Date).ToString("o")
    elevated = $isAdmin
    host = [ordered]@{
        hostname = $env:COMPUTERNAME
        domain_joined = [bool]$cs.PartOfDomain
        domain_or_workgroup = if ($cs.PartOfDomain) { $cs.Domain } else { $cs.Workgroup }
        os = "$($os.Caption) $($os.Version) build $($os.BuildNumber)"
        uptime_hours = [math]::Round(((Get-Date) - $os.LastBootUpTime).TotalHours, 1)
        timezone = (Get-TimeZone).Id
        cpu = "$($cpu.Name) ($($cpu.NumberOfCores) cores / $($cpu.NumberOfLogicalProcessors) threads)"
        virtualization_firmware_enabled = [bool]$cpu.VirtualizationFirmwareEnabled
        memory_gb = [math]::Round($cs.TotalPhysicalMemory / 1GB, 1)
        power_plan = Try-Get { (powercfg /getactivescheme) -replace '.*\((.*)\).*', '$1' }
        sleep_ac_minutes = Try-Get { ((powercfg /query SCHEME_CURRENT SUB_SLEEP STANDBYIDLE | Select-String "Current AC Power Setting Index") -replace '.*: 0x', '') | ForEach-Object { [Convert]::ToInt32($_, 16) / 60 } }
    }
    disks = @(Get-CimInstance Win32_LogicalDisk -Filter "DriveType=3" | ForEach-Object {
        [ordered]@{
            drive = $_.DeviceID; size_gb = [math]::Round($_.Size / 1GB, 1); free_gb = [math]::Round($_.FreeSpace / 1GB, 1)
            bitlocker = if ($isAdmin) { Try-Get { (Get-BitLockerVolume -MountPoint $_.DeviceID).ProtectionStatus.ToString() } } else { "requires elevation" }
        }
    })
    network = @(Get-NetIPConfiguration | Where-Object { $_.IPv4Address -and $_.NetAdapter.Status -eq "Up" } | ForEach-Object {
        $ip = $_.IPv4Address | Select-Object -First 1
        [ordered]@{
            interface = $_.InterfaceAlias
            media = $_.NetAdapter.MediaType
            link_speed = $_.NetAdapter.LinkSpeed
            mac = $_.NetAdapter.MacAddress
            ipv4 = "$($ip.IPAddress)/$($ip.PrefixLength)"
            dhcp = (Get-NetIPInterface -InterfaceIndex $_.InterfaceIndex -AddressFamily IPv4).Dhcp.ToString()
            gateway = ($_.IPv4DefaultGateway | Select-Object -First 1).NextHop
            dns_servers = @($_.DNSServer | Where-Object AddressFamily -eq 2 | ForEach-Object ServerAddresses)
            dns_suffix = (Get-DnsClient -InterfaceIndex $_.InterfaceIndex).ConnectionSpecificSuffix
            firewall_profile = (Get-NetConnectionProfile -InterfaceIndex $_.InterfaceIndex -ErrorAction SilentlyContinue).NetworkCategory.ToString()
        }
    })
    firewall_profiles = @(Try-Get { Get-NetFirewallProfile | ForEach-Object { [ordered]@{ name = $_.Name; enabled = $_.Enabled.ToString(); default_inbound = $_.DefaultInboundAction.ToString() } } } @())
    ports_in_use = @(80, 443 | ForEach-Object {
        $port = $_
        $listener = Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue | Select-Object -First 1
        [ordered]@{ port = $port; in_use = [bool]$listener; process = if ($listener) { (Get-Process -Id $listener.OwningProcess -ErrorAction SilentlyContinue).ProcessName } else { $null } }
    })
    software = [ordered]@{
        docker_cli = Try-Get { (& docker version --format '{{.Client.Version}}' 2>$null) } $null
        docker_server = Try-Get { (& docker version --format '{{.Server.Version}} {{.Server.Os}}/{{.Server.Arch}}' 2>$null) } $null
        docker_desktop_installed = Test-Path (Join-Path $env:ProgramFiles "Docker\Docker\Docker Desktop.exe")
        docker_compose = Try-Get { (& docker compose version --short 2>$null) } $null
        wsl = Try-Get { ((& wsl.exe --status 2>$null) -join " ") -replace "`0", "" } $null
        git = Try-Get { (& git --version 2>$null) } $null
        pwsh7 = Try-Get { (& pwsh -NoProfile -Command '$PSVersionTable.PSVersion.ToString()' 2>$null) } $null
        python = Try-Get { (& py -3.12 --version 2>$null) } $null
    }
    existing_ctc_arch = [ordered]@{
        containers = Try-Get { @(& docker ps -a --format '{{.Names}}' 2>$null | Where-Object { $_ -match 'ctc|open-webui|litellm' }) } @()
        volumes = Try-Get { @(& docker volume ls --format '{{.Name}}' 2>$null | Where-Object { $_ -match 'ctc|open-webui' }) } @()
    }
    internet_egress = [ordered]@{
        openai_api = Try-Get { (Test-NetConnection api.openai.com -Port 443 -WarningAction SilentlyContinue).TcpTestSucceeded } $false
        openrouter_api = Try-Get { (Test-NetConnection openrouter.ai -Port 443 -WarningAction SilentlyContinue).TcpTestSucceeded } $false
        docker_registries = Try-Get { (Test-NetConnection ghcr.io -Port 443 -WarningAction SilentlyContinue).TcpTestSucceeded } $false
    }
}

$json = $report | ConvertTo-Json -Depth 6
[IO.File]::WriteAllText([IO.Path]::GetFullPath($OutFile), $json, (New-Object Text.UTF8Encoding($false)))
$json
Write-Output "`nReport written to $([IO.Path]::GetFullPath($OutFile)). Review before sharing (contains host/IP/MAC details, no secrets)."
