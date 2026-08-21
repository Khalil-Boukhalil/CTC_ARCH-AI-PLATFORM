$ErrorActionPreference = "Stop"
$projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot "..\.."))

& (Join-Path $projectRoot "scripts\startup\Start-CTCArch.ps1")
if ($LASTEXITCODE -ne 0) { throw "Platform startup verification failed before backup." }

& (Join-Path $PSScriptRoot "Backup-CTCArch.ps1")
if ($LASTEXITCODE -ne 0) { throw "Nightly backup failed." }
