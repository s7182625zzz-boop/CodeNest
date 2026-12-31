# Local release signing only. Keep the private key protected by the current Windows profile.
$ErrorActionPreference = 'Stop'
$folder = Join-Path (Split-Path -Parent $PSScriptRoot) '.iphone-signing'
[void][IO.Directory]::CreateDirectory($folder)
$path = Join-Path $folder 'signer.dpapi'
$scope = [Security.Cryptography.DataProtectionScope]::CurrentUser
$signer = [Security.Cryptography.ECDsa]::Create([Security.Cryptography.ECCurve+NamedCurves]::nistP256)
try {
    if ([IO.File]::Exists($path)) {
        $key = [Security.Cryptography.ProtectedData]::Unprotect([IO.File]::ReadAllBytes($path), $null, $scope)
        $used = 0
        $signer.ImportPkcs8PrivateKey($key, [ref]$used)
    } else {
        if ([IO.File]::Exists((Join-Path $folder 'release.json'))) { throw 'Missing iPhone signing key. Restore the original key before rebuilding.' }
        $key = $signer.ExportPkcs8PrivateKey()
        $wrapped = [Security.Cryptography.ProtectedData]::Protect($key, $null, $scope)
        $file = [IO.File]::Open($path, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write)
        try { $file.Write($wrapped, 0, $wrapped.Length) } finally { $file.Dispose() }
    }
    $format = [Security.Cryptography.DSASignatureFormat]::IeeeP1363FixedFieldConcatenation
    $hash = [Security.Cryptography.HashAlgorithmName]::SHA256
    $signature = $signer.SignData([Console]::OpenStandardInput(), $hash, $format)
    [Console]::WriteLine([Convert]::ToBase64String($signer.ExportSubjectPublicKeyInfo()))
    [Console]::WriteLine([Convert]::ToBase64String($signature))
} finally {
    if ($key) { [Array]::Clear($key) }
    $signer.Dispose()
}
