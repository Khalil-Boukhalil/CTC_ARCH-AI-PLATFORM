<#
.SYNOPSIS
  Decrypt a CTC ARCH secret escrow bundle (Export-CTCArchSecrets.ps1) into a directory.

.DESCRIPTION
  Writes .env and .openwebui_secret_key into -Destination (default: project root).
  Existing files are never overwritten unless -Force is given. A wrong passphrase
  or any tampering fails authentication and writes nothing. Nothing is printed.
  Requires PowerShell 7+.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [string]$BundlePath,
    [string]$Destination,
    [securestring]$Passphrase,
    [switch]$Force
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
if ($PSVersionTable.PSVersion.Major -lt 7) { throw "PowerShell 7 or later is required (AES-GCM)." }

$projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot "..\.."))
if (-not $Destination) { $Destination = $projectRoot }
$destinationFull = [IO.Path]::GetFullPath($Destination)
if (-not (Test-Path -LiteralPath $destinationFull -PathType Container)) { throw "Destination does not exist: $destinationFull" }
if (-not $Passphrase) { $Passphrase = Read-Host -AsSecureString "Escrow passphrase" }

$bundle = Get-Content -LiteralPath $BundlePath -Raw | ConvertFrom-Json
if ($bundle.format -ne "ctc-arch-secrets-bundle/1" -or $bundle.cipher -ne "AES-256-GCM") { throw "Unsupported bundle format." }
$salt = [Convert]::FromBase64String($bundle.kdf.salt)
$key = [Security.Cryptography.Rfc2898DeriveBytes]::Pbkdf2(
    [Text.Encoding]::UTF8.GetBytes((ConvertFrom-SecureString $Passphrase -AsPlainText)), $salt, [int]$bundle.kdf.iterations,
    [Security.Cryptography.HashAlgorithmName]::SHA256, 32)
$ciphertext = [Convert]::FromBase64String($bundle.ciphertext)
$plaintext = New-Object byte[] $ciphertext.Length
$aes = [Security.Cryptography.AesGcm]::new($key, 16)
try {
    $aes.Decrypt([Convert]::FromBase64String($bundle.nonce), $ciphertext, [Convert]::FromBase64String($bundle.tag), $plaintext)
} catch {
    throw "Decryption failed: wrong passphrase or damaged bundle. Nothing was written."
} finally {
    $aes.Dispose()
    [Array]::Clear($key, 0, $key.Length)
}
$payload = [Text.Encoding]::UTF8.GetString($plaintext) | ConvertFrom-Json
[Array]::Clear($plaintext, 0, $plaintext.Length)
if ($payload.format -ne "ctc-arch-secrets/1") { throw "Unsupported secret payload." }

$names = @($payload.files.PSObject.Properties.Name)
foreach ($name in $names) {
    if ($name -notin @(".env", ".openwebui_secret_key")) { throw "Unexpected file in bundle: $name" }
    if ((Test-Path -LiteralPath (Join-Path $destinationFull $name)) -and -not $Force) {
        throw "Refusing to overwrite $name in $destinationFull (use -Force deliberately)."
    }
}
foreach ($name in $names) {
    [IO.File]::WriteAllBytes((Join-Path $destinationFull $name), [Convert]::FromBase64String($payload.files.$name))
}
Write-Output "Restored $($names -join ', ') into $destinationFull (bundle created $($payload.created_at))."
