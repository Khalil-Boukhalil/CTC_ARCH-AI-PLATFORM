# CTC ARCH — Company Host Deployment & LAN HTTPS Runbook

Status: **prepared, not executed.** The company machine, its network and DNS have not
been accessed. Every host-specific value below is a placeholder to be filled from the
host report (`scripts/deployment/Get-CTCArchHostReport.ps1` or `get-ctc-arch-host-report.sh`).

## 1. Decision: fresh deployment (recommended) vs migration

| | A. Fresh deployment | B. Migrate development data |
|---|---|---|
| Data on the new host | Clean; accounts created for pilot employees | 3 dev/test accounts, 65 test chats, 30 test files, benchmark spend history, test budgets |
| Spend history | Starts at $0 (correct baseline for pilot budgets) | Includes development/benchmark spend and ~2 days of unattributed spend |
| Secrets | New, never used on a laptop | Reuses development secrets (should be rotated anyway) |
| Procedure | Proven components (security e2e stack starts from empty volumes) | Proven by the restore drill (isolated) |

**Recommendation: A.** Nothing in the development data is needed for the pilot. If a
specific item must be kept (e.g. an Office template someone generated), download it
and re-upload it on the new host. Choose B only if you explicitly want the dev chats
and spend history; the procedure is §8.

## 2. Host requirements

| Item | Requirement |
|---|---|
| Role | Always-on machine (not a laptop, not on Wi-Fi if avoidable), sleep/hibernate disabled |
| CPU / RAM | ≥ 4 cores, ≥ 16 GB RAM (all models are remote; local load is Open WebUI + PostgreSQL + builds) |
| Disk | ≥ 60 GB free for images/data + backup storage (≈ 300 MB per backup today, 14 retained) on a **separate encrypted disk** if possible |
| Network | Wired, **static IP or DHCP reservation**, same LAN/VLAN as employees |
| Egress | TCP 443 to `api.openai.com`, `openrouter.ai`, `ghcr.io`, Docker Hub, `codeload.github.com` (image builds) |
| Inbound | TCP 443 (and 80 for redirect) from the employee subnet only. No internet exposure, no port forwarding |
| OS option 1 (**preferred**) | Linux server (Ubuntu 24.04 LTS or similar) + Docker Engine + Compose plugin: starts before login via systemd |
| OS option 2 | Windows 11 Pro/Server + Docker Desktop: works, but Docker Desktop only starts after an interactive user logon (current scripts and scheduled tasks are built for this) |

The backup/startup automation in this repository is PowerShell + Task Scheduler. On a
Linux host, PowerShell 7 can run the backup scripts, but the scheduling (systemd timer)
and a few Windows-specific commands (`tar.exe`, NTFS ACL/BitLocker checks) must be
adapted before the pilot. That work is not done because the host OS is unknown.

## 3. Fresh deployment procedure (Windows + Docker Desktop; host OS option 2)

Run in an elevated PowerShell 7 on the company host. `<...>` values come from the host report.

```powershell
# 3.1 Prerequisites: Docker Desktop (WSL2 backend), Git, PowerShell 7, Python 3.12 (tests only)
docker version; docker compose version; git --version

# 3.2 Code at a reviewed commit (never copy the development folder: it contains .env, backups, venvs)
git clone <repository-url> C:\CTC-ARCH
cd C:\CTC-ARCH
git checkout <release-commit>          # e.g. the Phase 1–4 commit you approve

# 3.3 Fresh secrets (hidden prompts for provider keys; nothing printed)
.\scripts\deployment\New-CTCArchEnvironment.ps1
icacls .env /inheritance:r /grant:r "Administrators:F" "SYSTEM:F"
icacls .openwebui_secret_key /inheritance:r /grant:r "Administrators:F" "SYSTEM:F"
.\scripts\backup\Export-CTCArchSecrets.ps1 -OutFile '<offline-admin-medium>\ctc-arch-secrets-<date>.json'

# 3.4 Hostname configuration (Phase 4 values) — see §6 before building
# 3.5 Build and start (the open-webui volume is external by design)
docker volume create open-webui
docker compose build
docker compose up -d
docker compose ps                      # all services running/healthy

# 3.6 First administrator — BEFORE opening the firewall (first signup becomes admin)
#     Browse locally to https://<hostname>/ (or http://127.0.0.1/ until HTTPS is set) and sign up.
# 3.7 Admin → Settings → Models: make "ctc-arch-auto" visible to all users (Public/read).
# 3.8 Admin → Users: create pilot employee accounts (signup stays disabled).
# 3.9 Admin console /admin/ → AI Costs & Limits: company budget, default employee budget, threshold.

# 3.10 Firewall: TCP 80/443 from the employee subnet only
.\scripts\deployment\Configure-CTCArchFirewall.ps1 -LanSubnet '<employee-subnet/prefix>' -ConfirmConfiguration

# 3.11 Automatic start and nightly backup
.\scripts\startup\Register-CTCArchStartupTask.ps1 -Register -ConfirmRegistration
.\scripts\backup\Register-CTCArchBackupTask.ps1  -Register -ConfirmRegistration
# Configure Windows automatic logon for the service account only if the company policy allows it;
# otherwise document that the platform starts after the operator signs in.

# 3.12 Backups to the protected disk, then prove restore
.\scripts\backup\Backup-CTCArch.ps1 -BackupRoot '<protected-disk>\CTC-ARCH-Backups'
.\scripts\backup\Test-CTCArchRestore.ps1 -BackupPath '<that backup>'
```

The nightly task uses the default `backups\` folder; to use another disk, re-register it
with a `-BackupRoot` argument (edit `Invoke-CTCArchNightlyBackup.ps1`) after verifying
BitLocker on that disk (`manage-bde -status`).

## 4. Validation on the company host (no paid calls)

```powershell
.\scripts\security\e2e\Run-SecurityE2E.ps1      # 112 checks against the built images (disposable stack)
.\scripts\startup\Start-CTCArch.ps1             # all services healthy + HTTPS probe
docker compose restart ai-router; docker compose ps   # container restart recovery
# Reboot the host in an approved window, sign in (Windows option), wait 2 minutes:
Get-ScheduledTaskInfo -TaskName 'CTC-ARCH Platform Startup'   # LastTaskResult 0
```

From a second employee PC on the LAN: `.\scripts\deployment\Test-CTCArchLanClient.ps1 -Hostname <hostname>`
(must reach 80/443 only; 5432/4000/8000/8080/5000 must be closed). Then the browser
checks in §7 of the final report procedure (login, chat, budget block with a $0 test
budget, file download).

## 5. Updates and rollback

```powershell
.\scripts\deployment\Update-CTCArch.ps1 -Ref <new-commit> -DryRun
.\scripts\deployment\Update-CTCArch.ps1 -Ref <new-commit> -ConfirmUpdate
# on failure (the script prints the exact command):
.\scripts\deployment\Undo-CTCArchUpdate.ps1 -RecordPath .\backups\update-<timestamp>.json -ConfirmRollback
```

`Update-CTCArch.ps1` requires a clean tree, backs up, tags every built image
`rollback-<timestamp>`, records the previous commit/image IDs/Alembic revision, checks
out the target, builds, recreates changed services (volumes untouched) and verifies.
`Undo-CTCArchUpdate.ps1` re-tags the saved images, checks out the previous commit and
recreates; it refuses when the database schema moved (restore the pre-update backup
instead). `-Services` rolls back single components.

## 6. Phase 4 — LAN hostname and trusted HTTPS

Target: `https://<hostname>` from every employee device with no certificate warning and
no hosts-file edits; internal services unreachable; HTTP redirects to HTTPS.

Choose based on what the company actually has (to be confirmed):

| Option | Needs | Device trust | Renewal | Recommended when |
|---|---|---|---|---|
| **1. Company internal CA** (e.g. AD CS) issues a server certificate for `ai.<internal-domain>` | Internal DNS A record + IT issues cert (SAN = hostname) | Already trusted on domain-joined devices | Yearly/IT process (Caddy loads files) | Company has Active Directory with a CA |
| **2. Public domain + ACME DNS-01** (Let's Encrypt), name resolves only internally, e.g. `ai.internal.<company-domain>` | Company-owned public domain, DNS provider API token (DNS-01), internal DNS A record | Publicly trusted: nothing to install on devices (incl. phones) | Automatic every ~60 days | Company owns a domain with an API-capable DNS provider |
| **3. Caddy internal CA** (current dev setup) | Internal DNS A record | Root certificate must be installed on every device (GPO/MDM or manually) | Automatic | Neither 1 nor 2 is available; small, managed device fleet |

No option exposes CTC ARCH to the internet (DNS-01 needs outbound DNS API access only;
no inbound port). Options 1–2 avoid distributing a private root and are preferred.

Configuration changes once the hostname is known (not applied yet):
- `Caddyfile`: site address = `<hostname>`; option 1 `tls /certs/<cert>.pem /certs/<key>.pem`,
  option 2 `tls { dns <provider> {env.<TOKEN>} }` (requires a Caddy build with that DNS plugin),
  option 3 `tls internal`. Remove the temporary plain-HTTP `http://` IP block
  (security finding 5) and keep only the `http://<hostname>` → HTTPS redirect.
  Add `Strict-Transport-Security` after trust is confirmed on all devices.
- `docker-compose.yml` (open-webui): `WEBUI_URL=https://<hostname>`, `CORS_ALLOW_ORIGIN=https://<hostname>`; drop `CTC_LAN_ORIGIN`.
- `scripts/startup/Start-CTCArch.ps1` HTTPS probe hostname and CA file.
- DNS: A record `<hostname>` → `<host static IP>` on the company DNS server(s) used by employee devices.

WebSockets (Open WebUI streaming, collaboration) pass through Caddy's `reverse_proxy`
unchanged; authentication cookies remain host-only on the new name; artifact downloads use
relative `/api/v1/files/...` URLs and are unaffected by the hostname.

## 7. Information needed to execute Phases 3–4

See the checklist in the final report of this work (also reproduced here):

1. Host report output from the company machine (OS, CPU/RAM/disk, Docker, NIC/IP/DHCP, DNS, firewall, egress).
2. Host OS decision: Linux server (preferred) or Windows with Docker Desktop (logon-dependent start).
3. Static IP or DHCP reservation for the host, and the employee subnet(s)/VLANs that must reach it.
4. Whether employee devices are domain-joined / managed (GPO/Intune/MDM), and whether phones/tablets must connect.
5. Internal DNS: which server/router serves employee devices, and who can add an A record.
6. Hostname to use (e.g. `ai.<company-internal-domain>`).
7. Certificate path: internal CA available (who issues)? Or a company-owned public domain with DNS provider + API access? Otherwise approval to distribute a private root via GPO/MDM.
8. Backup destination on the company host (encrypted disk / NAS policy) and who holds the secret-escrow bundle and passphrase.
9. Remote/physical access method for the deployment session, and an approved reboot window.
10. Migration choice (A fresh, recommended / B migrate) and the list of pilot employees (name, email, role, initial budget).

## 8. Option B — migrating development data (only if chosen)

1. On the development PC: `Backup-CTCArch.ps1`, then `Test-CTCArchRestore.ps1` on that backup; `Export-CTCArchSecrets.ps1`.
2. Copy the backup folder and the escrow bundle to the company host over an admin-controlled medium.
3. On the company host: clone the same commit, `Import-CTCArchSecrets.ps1`, `docker volume create open-webui`, `docker compose build`, `docker compose up -d`, then
   `Restore-CTCArch.ps1 -BackupPath <copied backup> -ConfirmRestore` (it re-applies the internal service key).
4. Rotate secrets after migration: `Set-CTCArchInternalServiceKey.ps1 -Rotate` and `rotate-development-credentials.ps1`; new provider keys if the laptop is not trusted.
5. Re-run `Test-CTCArchRestore.ps1` on a fresh backup from the new host.
