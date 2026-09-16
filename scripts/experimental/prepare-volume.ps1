# Creates the `open-webui-experimental` Docker volume as a byte-for-byte copy of
# the production `open-webui` volume so the experimental UI can be reviewed with
# the same accounts, conversations and signing key. Production data is only read.
#
# Re-run to refresh the copy (the experimental volume is replaced).
$ErrorActionPreference = "Stop"

$source = "open-webui"
$target = "open-webui-experimental"

if (-not (docker volume ls --format '{{.Name}}' | Select-String -Quiet "^$source$")) {
    throw "Production volume '$source' not found."
}

if (docker volume ls --format '{{.Name}}' | Select-String -Quiet "^$target$") {
    Write-Host "Removing previous copy '$target'..."
    docker volume rm $target | Out-Null
}

docker volume create $target | Out-Null
Write-Host "Copying '$source' -> '$target' (production volume mounted read-only)..."
docker run --rm -v "${source}:/from:ro" -v "${target}:/to" alpine:latest sh -c "cp -a /from/. /to/ && du -sh /to"
Write-Host "Done. Start the experimental stack with .\scripts\experimental\up.ps1"
