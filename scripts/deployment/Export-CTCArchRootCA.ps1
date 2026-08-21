[CmdletBinding()]
param(
    [string]$Destination
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot "..\.."))
if (-not $Destination) {
    $Destination = Join-Path $projectRoot "certificates\ctc-arch-internal-root-ca.crt"
}
$destinationFull = [IO.Path]::GetFullPath($Destination)
$destinationDirectory = [IO.Path]::GetDirectoryName($destinationFull)
[IO.Directory]::CreateDirectory($destinationDirectory) | Out-Null

$running = (& docker inspect --format '{{.State.Running}}' ctc-reverse-proxy 2>$null)
if ($LASTEXITCODE -ne 0 -or $running -ne "true") {
    throw "The ctc-reverse-proxy container is not running."
}

$temporary = Join-Path $destinationDirectory ".ctc-root-ca-$PID.tmp"
try {
    & docker cp "ctc-reverse-proxy:/data/caddy/pki/authorities/local/root.crt" $temporary
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $temporary -PathType Leaf)) {
        throw "Could not export the Caddy public root certificate."
    }
    $content = Get-Content -LiteralPath $temporary -Raw
    if ($content -match "PRIVATE KEY") {
        throw "Safety check rejected a file containing private-key material."
    }
    $certificate = [Security.Cryptography.X509Certificates.X509Certificate2]::new($temporary)
    if ($certificate.Subject -ne $certificate.Issuer) {
        throw "The exported certificate is not a self-issued root certificate."
    }
    $basicConstraints = $certificate.Extensions | Where-Object { $_.Oid.Value -eq "2.5.29.19" } | Select-Object -First 1
    if (-not $basicConstraints -or -not $basicConstraints.CertificateAuthority) {
        throw "The exported certificate is not marked as a certificate authority."
    }
    Move-Item -LiteralPath $temporary -Destination $destinationFull -Force
    Write-Output "Public Caddy root certificate exported: $destinationFull"
    Write-Output "Subject: $($certificate.Subject)"
    Write-Output "Thumbprint: $($certificate.Thumbprint)"
    Write-Output "Valid until: $($certificate.NotAfter.ToString('u'))"
} finally {
    if (Test-Path -LiteralPath $temporary) {
        Remove-Item -LiteralPath $temporary -Force
    }
}
