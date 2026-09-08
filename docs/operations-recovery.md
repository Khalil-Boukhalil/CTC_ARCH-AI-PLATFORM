# CTC-ARCH pilot operations and recovery

## Recovery boundary

The current Compose project is `ctc_arch`. Its critical persistent data is:

| Resource | Current name/path | Recovery treatment |
|---|---|---|
| Open WebUI | External Docker volume `open-webui`, mounted at `/app/backend/data` | Online SQLite snapshots for `webui.db` and Chroma plus an archive of all remaining files |
| PostgreSQL (LiteLLM and Collaboration V1–V3) | Docker volume `ctc_arch_litellm_postgres_data` | Custom-format `pg_dump`; never copy live database files |
| Service credentials | `.env` | Copied without displaying its contents |
| Open WebUI signing secret | `.openwebui_secret_key` | Copied without displaying its contents |
| Caddy internal CA and certificates | Docker volumes `ctc_arch_caddy_data` and `ctc_arch_caddy_config` | Consistent tar archives; includes confidential CA private keys |
| Collaboration project files | Docker volume `ctc_arch_collaboration_files` | `collaboration/files.tar.gz`; authorization metadata is in PostgreSQL |
| Platform configuration | `docker-compose.yml`, `Caddyfile`, `litellm/config.yaml` | Copied individually |
| Custom application source | Repository files | Stored as `config/platform-source.tar.gz`, excluding secrets, backups, dependencies, caches, and Git metadata |

The Caddy volumes are critical after Stage 3. Restoring the same CA state preserves employee certificate trust. Never distribute or inspect the private keys from these volumes; employees receive only the exported public root certificate.

Ollama models are not company records and are not included in daily backups. The startup script verifies that `qwen2.5:0.5b` and `qwen2.5:1.5b` already exist and never downloads them automatically.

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
caddy/caddy-data.tar.gz
caddy/caddy-config.tar.gz
collaboration/files.tar.gz
config/.env
config/.openwebui_secret_key
config/docker-compose.yml
config/Caddyfile
config/litellm/config.yaml
config/platform-source.tar.gz
```

`manifest.json` records data counts, sizes, and SHA-256 hashes. These hashes detect
damage; they do **not** provide encryption or access control. Backups contain
confidential company data and plaintext recovery secrets, including `.env`, the
Open WebUI signing key, employee/chat databases, and Caddy root/intermediate CA
private keys. `backups/` is Git ignored and is not under a Caddy-served directory,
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

## Restore validation drill

The drill never connects to or modifies live persistent resources. It restores Open WebUI, PostgreSQL, and Caddy HTTPS state into uniquely named temporary resources, validates counts, database integrity, and required CA files, then removes those scratch resources.

```powershell
.\scripts\backup\Test-CTCArchRestore.ps1 -BackupPath '.\backups\2026-08-21_020000'
```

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
9. optionally restores secrets and aligns the PostgreSQL role password;
10. starts Compose and waits for every service to become healthy.

```powershell
.\scripts\backup\Restore-CTCArch.ps1 `
  -BackupPath '.\backups\2026-08-21_020000' `
  -ConfirmRestore
```

Add `-RestoreSecrets` for full disaster recovery or when the signing/credential files must match the selected backup:

```powershell
.\scripts\backup\Restore-CTCArch.ps1 `
  -BackupPath '.\backups\2026-08-21_020000' `
  -ConfirmRestore `
  -RestoreSecrets
```

For recovery on a replacement installation, restore/extract `config/platform-source.tar.gz`, put the secret configuration files back in the project root, create the required external volume with `docker volume create open-webui`, start the pinned stack, and then run the restore script. Do not create or initialize an unrelated `open-webui` volume name.

## Startup and automatic recovery

Run the startup verifier manually:

```powershell
.\scripts\startup\Start-CTCArch.ps1
```

It checks Docker, starts Docker Desktop if necessary, checks/starts Ollama, verifies both local models, runs `docker compose up -d` without pulling or rebuilding, waits for all nine health checks, and validates Caddy/Open WebUI over HTTPS using the exported public CA certificate.

Every Compose service uses `restart: unless-stopped`. This restarts a container after its main process crashes. Docker health checks report unhealthy dependencies, but Docker Engine does not restart a process solely because a health check is unhealthy.

Current Windows recovery is login-dependent:

- Docker Desktop has a current-user Windows Run entry.
- Ollama has a current-user Startup shortcut.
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
