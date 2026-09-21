# LAN access management

## Security model

The safe default is `CTC_WEB_BIND_ADDRESS=127.0.0.1`, which publishes Caddy only
on the host loopback interface. PostgreSQL, Redis, LiteLLM, AI Router, Admin API,
artifact service, Open WebUI and the dashboard remain unpublished on every
Docker interface in both modes.

The Admin Dashboard does not control Docker or Windows. A SUPERADMIN action at
`/admin/` records a requested state in PostgreSQL and writes an audit entry. It
does not claim success. The UI shows the effective state and “host action
required” until an operator applies it. This avoids mounting the Docker socket,
running a privileged container, or accepting shell commands from a browser.

## Enable

1. Sign in as SUPERADMIN, open **System → LAN Access**, and select **Enable LAN
   Access**.
2. On the Windows host, open elevated PowerShell in the project root and run:

   ```powershell
   .\scripts\deployment\Set-CTCArchLanAccess.ps1 -ApplyRequestedState -LanSubnet '192.168.1.0/24' -ConfirmConfiguration
   ```

   Use the canonical CIDR of the actual trusted employee subnet. The helper
   refuses Public networks and subnets that do not contain an active host IPv4
   address. It creates only the named CTC rules for TCP 80/443 on the Private
   profile, changes the allowlisted bind value to `0.0.0.0`, recreates only
   Caddy, verifies the binding, and verifies every internal container still has
   no published port.
3. Configure local DNS (or a temporary client hosts entry) so
   `ai.ctc-arch.lan` resolves to the host's private IPv4 address. Install/trust
   Caddy's internal root certificate on managed clients if that deployment mode
   is used. Do not configure router port forwarding or public DNS exposure.
4. From another LAN device run
   `Test-CTCArchLanClient.ps1 -Hostname ai.ctc-arch.lan`. It must reach only
   80/443 and must reject 5432, 4000, 8000, 8080, 5000 and 11434.

## Disable

1. Select **Disable LAN Access** in the SUPERADMIN panel.
2. Run:

   ```powershell
   .\scripts\deployment\Set-CTCArchLanAccess.ps1 -ApplyRequestedState -ConfirmConfiguration
   ```

The helper first restores the loopback-only bind, recreates Caddy, verifies it,
then removes only `CTC-ARCH HTTPS (LAN)` and `CTC-ARCH HTTP Redirect (LAN)`.
It never disables Windows Firewall globally. If any apply step fails, it attempts
to restore loopback-only binding and remove those two rules, records a sanitized
failure, and leaves the dashboard in a visible pending/error state.

`ai.ctc-arch.local` remains the intended local-machine name. LAN clients should
use the managed `ai.ctc-arch.lan` name and trusted HTTPS, not the temporary
plain-HTTP IP path.
