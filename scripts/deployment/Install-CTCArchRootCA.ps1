[CmdletBinding()]
param(
    [string]$CertificatePath,
    [ValidateSet("CurrentUser", "LocalMachine")]
    [string]$StoreLocation = "CurrentUser",
    [Parameter(Mandatory)]
    [switch]$ConfirmInstallation
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot "..\.."))
if (-not $CertificatePath) {
    $CertificatePath = Join-Path $projectRoot "certificates\ctc-arch-internal-root-ca.crt"
}
$certificateFull = (Resolve-Path -LiteralPath $CertificatePath).Path
$content = Get-Content -LiteralPath $certificateFull -Raw
if ($content -match "PRIVATE KEY") {
    throw "Safety check rejected a file containing private-key material."
}
$certificate = [Security.Cryptography.X509Certificates.X509Certificate2]::new($certificateFull)
if ($certificate.Subject -ne $certificate.Issuer) {
    throw "Certificate is not a self-issued root certificate."
}
$basicConstraints = $certificate.Extensions | Where-Object { $_.Oid.Value -eq "2.5.29.19" } | Select-Object -First 1
if (-not $basicConstraints -or -not $basicConstraints.CertificateAuthority) {
    throw "Certificate is not marked as a certificate authority."
}
if ($StoreLocation -eq "LocalMachine") {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = [Security.Principal.WindowsPrincipal]::new($identity)
    if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw "LocalMachine trust installation requires an elevated PowerShell session."
    }
}

$storePath = "Cert:\$StoreLocation\Root"
$existing = Get-ChildItem -Path $storePath | Where-Object Thumbprint -eq $certificate.Thumbprint
if ($existing) {
    Write-Output "The CTC-ARCH root CA is already trusted in $StoreLocation."
} else {
    Import-Certificate -FilePath $certificateFull -CertStoreLocation $storePath | Out-Null
    Write-Output "The CTC-ARCH root CA is now trusted in $StoreLocation."
}
Write-Output "Thumbprint: $($certificate.Thumbprint)"
