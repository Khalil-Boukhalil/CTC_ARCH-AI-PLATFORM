# Automatic LAN access controller

## Architecture and trust boundary

The Admin Dashboard records a SUPERADMIN's desired state in PostgreSQL. A
fixed-function Windows Scheduled Task polls that versioned state every five
seconds and understands only enable or disable. It reports a heartbeat,
applying state, verified effective state and sanitized failures back through a
fixed Admin API CLI. The dashboard polls every three seconds and displays
Disabled, Enabling, Enabled, Disabling or Error.

The controller is not a web service and has no listening management port. It
does not accept shell commands, command text, Docker arguments, paths, subnets
or ports from the browser. Its installed script and configuration are copied to
`C:\Program Files\CTC ARCH\LanController` and ACLed to SYSTEM and the local
Administrators group. The SYSTEM task never executes scripts or Compose files
from the user-writable project checkout.

Caddy remains published only on `127.0.0.1:80/443` in both states. When enabled,
the controller creates exactly two Windows TCP port-proxy entries from the
host's detected private IPv4 address to loopback ports 80/443, plus two named
Private-profile firewall allow rules limited to the detected CIDR. When
disabled it removes only its tracked proxies and allow rules and installs named
fail-closed block rules for remote traffic to ports 80/443. Internal Docker
services are inspected on every transition and must have no published ports.

## One-time installation

Open an elevated Windows PowerShell in the project root and run:

```powershell
.\scripts\deployment\Install-CTCArchLanController.ps1 `
  -ConfirmConfiguration
```

No IP address or subnet is stored in the installation command. On every cycle,
the controller ignores virtual, Docker, WSL, Hyper-V, loopback, VPN/tunnel and
disconnected adapters; requires exactly one physical adapter with an RFC1918
IPv4 address and default route; and derives the canonical network from its
current prefix length. It fails closed on a Public profile or ambiguous multiple
physical interfaces. For the unusual intentional multi-NIC case, reinstall
with `-PreferredInterfaceAlias '<exact physical adapter name>'`.

The installer also refuses a Docker CLI resolved from a user-writable location. It:

1. protects the installed controller under Program Files;
2. resets `CTC_WEB_BIND_ADDRESS=127.0.0.1`; if Caddy is not already correct,
   stops it, waits for Docker Desktop's host sockets to quiesce, recreates only
   Caddy, and retries transient port-binding failures before verifying health;
3. establishes the disabled/blocking baseline;
4. registers `CTC ARCH LAN Controller` as an elevated SYSTEM task at startup;
5. starts it immediately.

After this one-time installation, normal operation requires only the dashboard
button. If Docker Desktop or the task is unavailable, the heartbeat becomes
stale and the dashboard reports Error rather than claiming Enabled.

If DHCP changes the host address or the computer moves networks, the five-second
reconciliation loop removes the old port proxies and firewall allow rules before
applying and verifying the newly detected IP/CIDR. It never continues trusting
the previous subnet.

Configure internal DNS so `ai.ctc-arch.lan` resolves to the host private IPv4
address and install/trust Caddy's internal root certificate on managed clients.
Do not add public DNS or router port forwarding.

## Verification

After enabling, run from a managed LAN client:

```powershell
.\Test-CTCArchLanClient.ps1 -Hostname ai.ctc-arch.lan
```

Only 80/443 may be reachable. Ports 5432, 4000, 5000, 8000, 8080, 8100, 6379
and 11434 must remain unreachable. On the host, the Caddy container must still
show only `127.0.0.1:80/443`; LAN listening is owned by Windows portproxy, not a
broad Docker publication.

## Recovery and uninstall

The old helper is retained only as a fixed recovery trigger for the protected
installed controller:

```powershell
.\scripts\deployment\Set-CTCArchLanAccess.ps1 -ApplyRequestedState -ConfirmConfiguration
```

To uninstall, first request Disabled and wait for the dashboard to confirm it,
then run elevated:

```powershell
.\scripts\deployment\Uninstall-CTCArchLanController.ps1 -ConfirmRemoval
```

The uninstaller performs fail-closed cleanup before removing the Scheduled Task
and protected installation. Blocking rules remain in place so uninstall cannot
silently expose a stale broad listener. Remove those named block rules manually
only if the entire CTC ARCH deployment is also being removed.
