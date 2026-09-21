# CTC-ARCH AI Platform — Internal Pilot v1.0

This runbook deploys the existing platform on the company LAN only. It does not authorize public DNS, router port forwarding, public ACME, or internet exposure.

## Verified server facts (2026-08-21)

| Item | Value |
|---|---|
| Windows server | `DESKTOP-PI8R542` |
| Active interface | Wi-Fi (Private profile) |
| MAC address | `40-1A-58-22-7A-2E` |
| Current address | `192.168.10.106/24` (DHCP) |
| Current LAN subnet | `192.168.10.0/24` |
| Gateway/DNS/DHCP | `192.168.10.1` |
| Primary pilot name | `ai.ctc-arch.lan` |
| Local compatibility alias | `ai.ctc-arch.local` |

`.local` is reserved for multicast DNS and can resolve inconsistently on mixed networks. The employee-facing name is therefore `ai.ctc-arch.lan`, matching the LAN's current `lan` DNS suffix. The old `.local` name remains only as a server-local compatibility alias.

## Network administrator deployment steps

These steps require access to the company router/DNS and must not be guessed or applied on another network.

1. Create a DHCP reservation for `DESKTOP-PI8R542`, MAC `40-1A-58-22-7A-2E`, at its current address `192.168.10.106`.
2. Add an internal DNS A record for `ai.ctc-arch.lan` pointing to the host's
   current private IPv4 address.
3. Do not add public DNS and do not configure NAT/port forwarding.
4. From an elevated PowerShell session on the server, install the fixed-function
   controller once. It automatically detects the active physical Private LAN,
   derives its CIDR, and reconciles DHCP/network changes:

```powershell
Set-Location C:\Users\Khalil\Desktop\CTC_ARCH
.\scripts\deployment\Install-CTCArchLanController.ps1 -ConfirmConfiguration
```

The controller exposes only TCP 80 and 443 to the detected subnet on the
Private profile. It does not disable Windows Firewall or publish Docker
application/database ports. Normal enable/disable operation is then controlled
only by the SUPERADMIN dashboard button.

If internal DNS cannot be configured for a short pilot, an administrator may temporarily add this one line to each test PC's hosts file:

```text
192.168.10.106 ai.ctc-arch.lan
```

This fallback is temporary and must be removed after DNS is available.

## HTTPS and certificate trust

Caddy serves both configured names using its internal CA. HTTP redirects permanently to HTTPS. Public ACME is not used.

The CA private key stays in `ctc_arch_caddy_data` and is also present in plaintext backup archives. The backup script does not encrypt them. The backup destination must therefore be on an administrator-verified BitLocker-protected disk with NTFS access restricted to platform administrators. Distribute only:

```text
certificates\ctc-arch-internal-root-ca.crt
```

Verify the certificate thumbprint with the platform administrator through a separate trusted channel before installation. On a test PC, use either current-user trust:

```powershell
.\Install-CTCArchRootCA.ps1 `
  -CertificatePath .\ctc-arch-internal-root-ca.crt `
  -StoreLocation CurrentUser `
  -ConfirmInstallation
```

or have IT import it into `Trusted Root Certification Authorities` for the local computer using Group Policy/MMC. Windows may show an intentional root-certificate confirmation; verify the thumbprint, then accept. Never install a file containing a private key.

After trust installation, fully close and reopen the browser and open:

```text
https://ai.ctc-arch.lan
```

## LAN acceptance test

Run on a second Windows PC—not on the server:

```powershell
.\Test-CTCArchLanClient.ps1 -Hostname ai.ctc-arch.lan
```

Then verify in a browser:

1. no certificate warning;
2. the login page opens;
3. an employee can sign in;
4. only `CTC-ARCH Auto` is available;
5. `What is concrete?` receives a response;
6. `Write a Python function that calculates construction project cost.` receives a response;
7. the administrator confirms the employee and final models in model-usage analytics.

The client script requires 80/443 to be reachable and fails if 5432, 4000, 8000, 8080, 5000, or 11434 is reachable.

## Employee guide

1. Open `https://ai.ctc-arch.lan` in the company browser.
2. Sign in with the account created by the platform administrator. Signup remains disabled.
3. Use `CTC-ARCH Auto`; do not expect direct model choices.
4. Do not submit information beyond the approved internal-pilot data classification.
5. Report the time, visible error, and affected action to the platform administrator. Do not send passwords, session cookies, or confidential prompt text in the report.

## Administrator guide

- Manage approved employee accounts and roles from the Open WebUI admin interface. Grant the admin role only when required.
- Open `/admin/` through `https://ai.ctc-arch.lan` to view users, requests, tokens, costs, model usage, and charts.
- Check services: `docker compose ps`.
- Inspect recent logs: `docker compose logs --tail 200 <service>`.
- Run a backup: `.\scripts\backup\Backup-CTCArch.ps1`.
- Inspect nightly task state: `Get-ScheduledTaskInfo -TaskName 'CTC-ARCH Nightly Backup'`.
- Start/verify normally: `.\scripts\startup\Start-CTCArch.ps1`.
- Restart one service only when needed: `docker compose restart <service>`.
- Never use `docker system prune`, remove volumes, expose an internal port, or add public port forwarding.

## Multi-user validation

Use two or three existing approved test accounts in separate browser profiles or devices. Do not share sessions.

| User | Prompt | Expected route |
|---|---|---|
| A | `What is concrete?` | current small-model rule |
| B | `Analyze the risks of this construction project.` | current strong-model rule |
| C | `Rewrite this sentence professionally.` | current router rule |

Send requests at approximately the same time. Each user checks only their own chat history. The administrator then verifies separate user UUIDs, correct final-model attribution, request counts, and no session/chat crossover. Delete clearly labeled test chats only if normal retention policy permits it.

## Pilot monitoring

Use existing lightweight tools:

```powershell
docker compose ps
docker stats --no-stream
docker system df
docker compose logs --tail 100 ai-router litellm
ollama ps
Get-Counter '\Processor(_Total)\% Processor Time','\Memory\Available MBytes'
```

Use Task Manager for CPU/RAM/disk and `nvidia-smi` only if an NVIDIA driver/tool is already installed. Router structured logs provide request latency without prompt bodies. Do not install a monitoring platform for this pilot unless measurements show a need.

## Rollout

- Day 1: administrator plus one technical test user.
- Day 2: two or three employees.
- Days 3–5: review failures, latency, routing, attribution, host resources, and nightly-backup success.
- After stable acceptance: expand gradually while retaining the name **CTC-ARCH AI Platform — Internal Pilot v1.0**.

## Reboot acceptance

After DHCP, DNS, firewall, and client trust are applied, schedule an approved reboot window. Confirm Docker Desktop, Ollama, the startup task, all nine services, HTTPS, and a second LAN client recover. Do not claim Stage 3 reboot recovery from the earlier HTTP-only Stage 2 test.
