# CTC-ARCH pilot operations and recovery

## Recovery boundary

The current Compose project is `ctc_arch`. Its critical persistent data is:

| Resource | Current name/path | Recovery treatment |
|---|---|---|
| Open WebUI | External Docker volume `open-webui`, mounted at `/app/backend/data` | Online SQLite snapshots for `webui.db` and Chroma plus an archive of all remaining files |
| PostgreSQL (LiteLLM spend history, Collaboration V1–V3, AI cost budgets/limits/audit `ctc_budget`) | Docker volume `ctc_arch_litellm_postgres_data` | Custom-format `pg_dump`; never copy live database files |
| Uploaded and generated files (Office artifacts, images, uploads) | `open-webui` volume, `uploads/` | Inside the Open WebUI archive; per-file SHA-256 inventory `openwebui/uploads-inventory.json` |
| Service credentials | `.env` | **Not in routine backups.** Encrypted secret escrow (`Export-CTCArchSecrets.ps1`) |
| Open WebUI signing secret | `.openwebui_secret_key` | **Not in routine backups.** Encrypted secret escrow |
| Caddy internal CA and certificates | Docker volumes `ctc_arch_caddy_data` and `ctc_arch_caddy_config` | Consistent tar archives; includes confidential CA private keys |
| Collaboration project files | Docker volume `ctc_arch_collaboration_files` | `collaboration/files.tar.gz`; authorization metadata is in PostgreSQL |
| Platform configuration | `docker-compose.yml`, `Caddyfile`, `litellm/config.yaml` | Copied individually |
| Custom application source | Repository files | Stored as `config/platform-source.tar.gz`, excluding secrets, backups, dependencies, caches, and Git metadata |

The Caddy volumes are critical after Stage 3. Restoring the same CA state preserves employee certificate trust. Never distribute or inspect the private keys from these volumes; employees receive only the exported public root certificate.

The platform no longer uses a host Ollama runtime; startup does not check for it.

Intentionally excluded: Docker images (rebuilt from source or pulled by pinned
digest), Redis (ephemeral presence/pub-sub only), container logs, LiteLLM's own
container (stateless; its data is in PostgreSQL), and service secrets (escrow).

## Backups

Run a backup from the repository root:

```powershell
.\scripts\backup\Backup-CTCArch.ps1
```

Defaults:

- output: `backups/YYYY-MM-DD_HHMMSS/`
- retention: 14 completed backups
- incomplete backups use a temporary `.incomplete-*` directory and are never treated as valid
- retention only deletes timestamped child directories directly inside the configured backup root
- any failure produces a non-zero process result
- a backup is rejected if any Open WebUI file record has no content in the archive
- secrets are excluded unless `-IncludeSecrets` is passed deliberately

Use a different protected disk and retention count when required. The script does
not encrypt backup files; first verify that the destination volume is protected by
BitLocker and that its NTFS ACL grants access only to platform administrators and
`SYSTEM`:

```powershell
.\scripts\backup\Backup-CTCArch.ps1 -BackupRoot 'D:\CTC-ARCH-Backups' -RetentionCount 14
```

Each backup contains:

```text
manifest.json
postgres/litellm.dump
openwebui/webui.db
openwebui/vector_db/chroma.sqlite3
openwebui/openwebui-files.tar.gz
openwebui/uploads-inventory.json
caddy/caddy-data.tar.gz
caddy/caddy-config.tar.gz
collaboration/files.tar.gz
config/docker-compose.yml
config/Caddyfile
config/litellm/config.yaml
config/platform-source.tar.gz
```

`manifest.json` (format 4) records per-artifact SHA-256 hashes, Open WebUI users/chats/
settings/files counts, upload file count and bytes, LiteLLM spend-log count and total
successful spend, `ctc_budget` settings version and limits/audit/blocked/reservation
counts, collaboration counts, whether secrets are included, and which Open WebUI
settings were redacted. Credentials persisted in Open WebUI settings (for example the
AI Router connection key) are blanked in the backup copy of `webui.db` only; after a
restore they are re-applied from `.env` by `scripts/security/Set-CTCArchInternalServiceKey.ps1`
(the live restore script does this automatically).

Hashes detect damage; they do **not** provide encryption or access control. Backups
contain confidential company data (employees, chats, files, spend) and the Caddy
root/intermediate CA private keys. `backups/` is Git ignored and is not under a Caddy-served directory,
but it is plaintext. Store it only on an administrator-verified BitLocker-protected
disk with NTFS access restricted to platform administrators and `SYSTEM`. A copied
backup remains plaintext unless the destination is independently encrypted.

Restrict the local backup directory after creating it (and whenever changing the
destination). This is an explicit ACL change and does not enable encryption:

```powershell
.\scripts\backup\Protect-CTCArchBackupDirectory.ps1 -ConfirmAclChange
```

From an elevated PowerShell window, verify BitLocker independently with
`Get-BitLockerVolume` or `manage-bde -status`. Do not treat the ACL command or
SHA-256 checksums as encryption.

## Secret escrow

Routine backups do not contain `.env` or `.openwebui_secret_key`. Keep an encrypted
escrow bundle instead, and re-export it after every secret rotation (PowerShell 7):

```powershell
.\scripts\backup\Export-CTCArchSecrets.ps1 -OutFile 'E:\ctc-arch-secrets-2026-09-17.json'
```

AES-256-GCM with a key derived from an administrator passphrase (PBKDF2-HMAC-SHA256,
600,000 iterations). Store the bundle off the host (company password manager
attachment or offline admin medium) and the passphrase separately. To recover:

```powershell
.\scripts\backup\Import-CTCArchSecrets.ps1 -BundlePath 'E:\ctc-arch-secrets-2026-09-17.json'
```

A wrong passphrase or a damaged bundle writes nothing; existing files are not
overwritten without `-Force`. Without the escrow, recovery is still possible with new
secrets: generate a new `.env` (new provider keys from the providers, new database
password aligned with `ALTER ROLE`, new `CTC_INTERNAL_API_KEY`) and a new Open WebUI
signing key (all employees sign in again).

## Restore validation drill

The drill never connects to or modifies live persistent resources. Using uniquely
named scratch containers, volumes and an `--internal` Docker network (removed
afterwards, also on failure) it:

1. verifies every artifact against its manifest SHA-256;
2. restores collaboration files, Caddy state (root CA files present), Open WebUI
   (SQLite integrity, users/chats/settings counts) and PostgreSQL (`pg_restore`);
3. verifies every restored upload against the backup's per-file SHA-256 inventory and
   that every file record has content;
4. scans all backup artifacts, including archive members and the PostgreSQL dump
   expanded to SQL, for the current `.env` secret values (a hit fails the drill);
5. compares spend-log count, total successful spend and all `ctc_budget` counts;
6. starts the restored Open WebUI and Admin API (throwaway signing key, no AI Router or
   provider, no host ports) and, through their HTTP APIs: reads every chat as its owner,
   downloads every file as its owner with a matching SHA-256, confirms another user gets
   404, lists users as admin, and confirms the Admin API reports the same total spend,
   budget settings version and audit log.

```powershell
.\scripts\backup\Test-CTCArchRestore.ps1 -BackupPath '.\backups\2026-09-17_165019'
```

`-SkipApplicationCheck` limits it to steps 1–5. Run the drill monthly and after any
upgrade of Open WebUI, PostgreSQL or the backup scripts.

## Live restore

The live restore is destructive by design and must not be used for routine validation. It:

1. validates every backup checksum;
2. requires `-ConfirmRestore` and the exact typed phrase `RESTORE CTC-ARCH`;
3. creates a new live safety backup;
4. stops only services that can access application data;
5. restores PostgreSQL with `pg_restore`;
6. replaces the `open-webui` volume from the validated archive and SQLite snapshots;
7. restores both Caddy volumes, including the existing internal CA;
8. restores platform configuration;
9. optionally restores secrets from a legacy (format ≤ 3) backup and aligns the PostgreSQL role password;
10. starts Compose and waits for every service defined in `docker-compose.yml` to become healthy;
11. re-applies the internal service key to Open WebUI settings from `.env`.

```powershell
.\scripts\backup\Restore-CTCArch.ps1 `
  -BackupPath '.\backups\2026-08-21_020000' `
  -ConfirmRestore
```

For format 4 backups, import secrets from the escrow first (see above) and restore
without `-RestoreSecrets`. For legacy backups that still contain secrets, add
`-RestoreSecrets` when the signing/credential files must match the selected backup:

```powershell
.\scripts\backup\Restore-CTCArch.ps1 `
  -BackupPath '.\backups\2026-08-21_020000' `
  -ConfirmRestore `
  -RestoreSecrets
```

For recovery on a replacement installation, restore/extract `config/platform-source.tar.gz` (or check out the tagged Git revision), import the secret escrow into the project root, create the required external volume with `docker volume create open-webui`, start the pinned stack, and then run the restore script. Do not create or initialize an unrelated `open-webui` volume name.

## Startup and automatic recovery

Run the startup verifier manually:

```powershell
.\scripts\startup\Start-CTCArch.ps1
```

It checks Docker, starts Docker Desktop if necessary, runs `docker compose up -d` without pulling or rebuilding, waits until every service defined in `docker-compose.yml` is running and healthy, and validates Caddy/Open WebUI over HTTPS using the exported public CA certificate.

Every Compose service uses `restart: unless-stopped`. This restarts a container after its main process crashes. Docker health checks report unhealthy dependencies, but Docker Engine does not restart a process solely because a health check is unhealthy.

Current Windows recovery is login-dependent:

- Docker Desktop has a current-user Windows Run entry.
- scheduled task `CTC-ARCH Platform Startup` runs the verifier one minute after the configured pilot operator logs on. It uses the stable inbox `powershell.exe`, an explicit project working directory, and ignores battery transitions during a run.

Docker Desktop is not operating as an automatically started pre-login Windows service on this pilot machine. Therefore recovery before user login is not claimed. Moving to a native Linux host or a Windows service-oriented container runtime would be required for reliable pre-login recovery.

## Nightly schedule

The `Register-CTCArchBackupTask.ps1` script configures `CTC-ARCH Nightly Backup`
for 02:00 daily with a limited S4U principal. After the required elevated
registration, Task Scheduler stores no Windows password and the task is eligible
to launch without an interactive user token. The definition uses
`StartWhenAvailable`, `WakeToRun`, an explicit project working directory, and
`IgnoreNew` to prevent overlap. S4U cannot access network shares or EFS-encrypted
files, so this task is for local plaintext backup storage only. Until the elevated
registration has succeeded and `LogonType` reads `S4U`, an older
`InteractiveToken` task remains session-dependent.

This does not remove the Docker Desktop boundary. The backup can complete only if
the per-user Docker Desktop backend is already available. If the operator has
signed out and Docker Desktop has stopped, the task fails with a non-zero result;
it is not an unattended pre-login backup solution. A true service-hosted container
runtime is required to remove that limitation. A manually started task proves the
definition and script, but does not prove an unattended 02:00 run while signed out.

Before 2026-09-17 both scheduled tasks failed (last result 1) because the startup
verifier still required Ollama and exactly nine services; the nightly backup runs
the verifier first, so no automatic backup had succeeded since 2026-09-11. Fixed and
verified through Task Scheduler: startup task result 0, nightly backup result 0, and
the nightly backup passed the full restore drill.

Task inspection and manual tests:

```powershell
Get-ScheduledTask -TaskName 'CTC-ARCH Platform Startup','CTC-ARCH Nightly Backup'
Get-ScheduledTaskInfo -TaskName 'CTC-ARCH Nightly Backup'
Start-ScheduledTask -TaskName 'CTC-ARCH Nightly Backup'
Get-WinEvent -LogName 'Microsoft-Windows-TaskScheduler/Operational' -MaxEvents 50
```

Re-register only when intentionally changing a task:

```powershell
.\scripts\startup\Register-CTCArchStartupTask.ps1 -Register -ConfirmRegistration
.\scripts\backup\Register-CTCArchBackupTask.ps1 -Register -ConfirmRegistration
```

The backup registration command must be run once from an **elevated PowerShell**
window because changing the task to an S4U/batch principal requires administrator
approval. It does not request, print, or store the Windows account password. After
registration, confirm that `LogonType` is `S4U` before relying on the schedule:

```powershell
(Get-ScheduledTask -TaskName 'CTC-ARCH Nightly Backup').Principal
```

Remove tasks if the project is decommissioned:

```powershell
Unregister-ScheduledTask -TaskName 'CTC-ARCH Platform Startup' -Confirm
Unregister-ScheduledTask -TaskName 'CTC-ARCH Nightly Backup' -Confirm
```

## Disk and logs

All containers use Docker's `json-file` log driver with:

- maximum file size: 10 MB
- rotated files retained per container: 3

Inspect disk use without deleting anything:

```powershell
docker system df
docker compose logs --tail 200
Get-ChildItem .\backups -Directory
```

No automatic image, volume, or build-cache pruning is configured. Never use `docker system prune` as part of routine startup or backup.
