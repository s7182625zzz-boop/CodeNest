param([string]$BuildRoot = (Join-Path $PSScriptRoot 'build'))
$ErrorActionPreference='Stop'
Push-Location $PSScriptRoot
try {
$work=(Resolve-Path -LiteralPath $BuildRoot).Path
$jdk=(Get-ChildItem "$work\jdk" -Directory)[0].FullName+'\bin'
$tools="$work\tools\android-15"
$android="$work\platform\android-35\android.jar"
function Invoke-BuildStep($program) {
    & $program @args
    if ($LASTEXITCODE -ne 0) {throw "$program failed"}
}
$out=New-Item -ItemType Directory -Path "$work\$([guid]::NewGuid())"
New-Item -ItemType Directory -Path "$out\classes" | Out-Null
Invoke-BuildStep "$tools\aapt2.exe" compile --dir res -o "$out\res.zip"
Invoke-BuildStep "$tools\aapt2.exe" link -I $android --manifest AndroidManifest.xml -o "$out\base.apk" "$out\res.zip"
Invoke-BuildStep "$jdk\javac.exe" -encoding UTF-8 --release 8 -classpath "$android;$work\mail.jar;$work\activation.jar" -d "$out\classes" Main.java Relay.java Sync.java
Invoke-BuildStep "$jdk\jar.exe" cf "$out\app.jar" -C "$out\classes" .
Push-Location $out
try{
Invoke-BuildStep "$jdk\java.exe" -cp "$tools\lib\d8.jar" com.android.tools.r8.D8 --min-api 26 --lib $android --output . app.jar "$work\mail.jar" "$work\activation.jar"
Invoke-BuildStep "$jdk\jar.exe" xf "$work\mail.jar" META-INF
Invoke-BuildStep "$jdk\jar.exe" xf "$work\activation.jar" META-INF/mimetypes.default
Invoke-BuildStep "$jdk\jar.exe" uf base.apk classes.dex META-INF
Invoke-BuildStep "$tools\zipalign.exe" -f 4 base.apk aligned.apk
$key="$work\local.p12"
if(!(Test-Path $key)){
 $env:RELAY_PASS=[guid]::NewGuid().ToString('N')
 ConvertFrom-SecureString (ConvertTo-SecureString $env:RELAY_PASS -AsPlainText -Force) | Set-Content "$work\key.dpapi"
 Invoke-BuildStep "$jdk\keytool.exe" -genkeypair -alias relay -keystore $key '-storepass:env' RELAY_PASS -keyalg RSA -keysize 3072 -validity 10000 -dname "CN=Mail Relay Local"
}else{$env:RELAY_PASS=[Net.NetworkCredential]::new('',(Get-Content "$work\key.dpapi"|ConvertTo-SecureString)).Password}
$apk="$PSScriptRoot\MailRelay-Android-1.0.apk"
Invoke-BuildStep "$jdk\java.exe" -jar "$tools\lib\apksigner.jar" sign --ks $key --ks-pass env:RELAY_PASS --out $apk aligned.apk
Invoke-BuildStep "$jdk\java.exe" -jar "$tools\lib\apksigner.jar" verify --verbose $apk
Invoke-BuildStep "$tools\aapt2.exe" dump badging $apk
}finally{$env:RELAY_PASS=$null;Pop-Location}


} finally { Pop-Location }
