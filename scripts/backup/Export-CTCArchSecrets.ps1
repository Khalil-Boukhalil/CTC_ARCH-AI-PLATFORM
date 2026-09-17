<#
.SYNOPSIS
  Write an encrypted escrow bundle of the CTC ARCH service secrets.

.DESCRIPTION
  Routine backups exclude secrets. Recovery needs, in addition to a data backup:
    .env                    database password, LiteLLM master key, provider API keys,
                            CTC_INTERNAL_API_KEY
    .openwebui_secret_key   Open WebUI session signing key (existing sessions/API keys)
  This script encrypts both files into one bundle with AES-256-GCM, using a key
  derived from an administrator passphrase (PBKDF2-HMAC-SHA256, 600,000 iterations).
  Store the bundle off the host (e.g. company password manager attachment or an
  offline admin medium) and the passphrase separately. Nothing is printed.

  Re-export after every secret rotation. Requires PowerShell 7+.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [string]$OutFile,
    [securestring]$Passphrase
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
if ($PSVersionTable.PSVersion.Major -lt 7) { throw "PowerShell 7 or later is required (AES-GCM)." }

$projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot "..\.."))
$secretFiles = @(".env", ".openwebui_secret_key")
if (-not $Passphrase) {
    $Passphrase = Read-Host -AsSecureString "Escrow passphrase (min 16 characters)"
    $confirm = Read-Host -AsSecureString "Repeat passphrase"
    if ((ConvertFrom-SecureString $Passphrase -AsPlainText) -cne (ConvertFrom-SecureString $confirm -AsPlainText)) {
        throw "Passphrases do not match."
    }
}
$passphraseText = ConvertFrom-SecureString $Passphrase -AsPlainText
if ($passphraseText.Length -lt 16) { throw "Passphrase must be at least 16 characters." }

$payload = [ordered]@{ format = "ctc-arch-secrets/1"; created_at = (Get-Date).ToString("o"); files = [ordered]@{} }
foreach ($name in $secretFiles) {
    $path = Join-Path $projectRoot $name
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "Missing secret file: $name" }
    $payload.files[$name] = [Convert]::ToBase64String([IO.File]::ReadAllBytes($path))
}
$plaintext = [Text.Encoding]::UTF8.GetBytes(($payload | ConvertTo-Json -Depth 4 -Compress))

$iterations = 600000
$salt = [Security.Cryptography.RandomNumberGenerator]::GetBytes(32)
$nonce = [Security.Cryptography.RandomNumberGenerator]::GetBytes(12)
$key = [Security.Cryptography.Rfc2898DeriveBytes]::Pbkdf2(
    [Text.Encoding]::UTF8.GetBytes($passphraseText), $salt, $iterations,
    [Security.Cryptography.HashAlgorithmName]::SHA256, 32)
$ciphertext = New-Object byte[] $plaintext.Length
$tag = New-Object byte[] 16
$aes = [Security.Cryptography.AesGcm]::new($key, 16)
try { $aes.Encrypt($nonce, $plaintext, $ciphertext, $tag) } finally { $aes.Dispose() }
[Array]::Clear($plaintext, 0, $plaintext.Length)
[Array]::Clear($key, 0, $key.Length)

$bundle = [ordered]@{
    format = "ctc-arch-secrets-bundle/1"
    cipher = "AES-256-GCM"
    kdf = [ordered]@{ name = "PBKDF2-HMAC-SHA256"; iterations = $iterations; salt = [Convert]::ToBase64String($salt) }
    nonce = [Convert]::ToBase64String($nonce)
    tag = [Convert]::ToBase64String($tag)
    ciphertext = [Convert]::ToBase64String($ciphertext)
}
$outFull = [IO.Path]::GetFullPath($OutFile)
if (Test-Path -LiteralPath $outFull) { throw "Refusing to overwrite existing file: $outFull" }
[IO.File]::WriteAllText($outFull, ($bundle | ConvertTo-Json -Depth 4), (New-Object Text.UTF8Encoding($false)))
Write-Output "Encrypted secret bundle written: $outFull (contains: $($secretFiles -join ', '))"
