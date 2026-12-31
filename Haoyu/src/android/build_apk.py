"""Build an offline, installable APK using the project-local SDK and Kotlin compiler."""
import ctypes as ct
import os
import secrets
import shutil
import subprocess
import zipfile
from pathlib import Path

SRC=Path(__file__).resolve().parent
ROOT=SRC.parent
CACHE=ROOT/"tools"/"android-build"
OUT=CACHE/"output"
KEYS=ROOT/".android-signing"
JDK=next((CACHE/"jdk").glob("*/bin/java.exe")).parent
SDK=next((CACHE/"sdk").glob("*/aapt2.exe")).parent
PLATFORM=next((CACHE/"platform").glob("*/android.jar"))
KOTLIN=CACHE/"kotlin"
STDLIB=KOTLIN/"kotlin-stdlib-2.1.21.jar"


def run(*args,env=None):
    subprocess.run([str(v) for v in args],cwd=OUT,check=True,env=env)


def protect(data,encrypt):
    """Keep the local release signing password protected by the current Windows user."""
    class Blob(ct.Structure):
        _fields_=[("length",ct.c_uint),("address",ct.c_void_p)]
    buffer=ct.create_string_buffer(data)
    source=Blob(len(data),ct.addressof(buffer))
    dest=Blob()
    api=ct.windll.crypt32
    fn=api.CryptProtectData if encrypt else api.CryptUnprotectData
    if not fn(ct.byref(source),None,None,None,None,1,ct.byref(dest)):
        raise ct.WinError()
    try:
        return ct.string_at(dest.address,dest.length)
    finally:
        ct.windll.kernel32.LocalFree(ct.c_void_p(dest.address))


def sign(unsigned,output):
    KEYS.mkdir(exist_ok=True)
    key=KEYS/"haoyu.p12"
    auth=KEYS/"auth.dat"
    if key.exists()!=auth.exists():
        raise RuntimeError('签名文件不完整，请先恢复原有的签名文件。')
    if auth.exists():
        secret=protect(auth.read_bytes(),False).decode('ascii')
    else:
        secret=secrets.token_urlsafe(32)
        with auth.open('xb') as file:
            file.write(protect(secret.encode(),True))
    env=dict(os.environ,HAOYU_STORE_PASS=secret)
    if not key.exists():
        run(JDK/'keytool.exe','-genkeypair','-alias','haoyu','-keystore',key,
            '-storetype','PKCS12','-keyalg','RSA','-keysize','3072','-validity','10000',
            '-dname','CN=Haoyu Local Android','-storepass:env','HAOYU_STORE_PASS',env=env)
    signer=[JDK/'java.exe','-jar',SDK/'lib/apksigner.jar']
    run(*signer,'sign','--ks',key,'--ks-key-alias','haoyu','--ks-pass','env:HAOYU_STORE_PASS',
        '--v4-signing-enabled','false','--out',output,unsigned,env=env)
    run(*signer,'verify','--verbose','--print-certs',output)


def build(page):
    OUT.mkdir(exist_ok=True)
    assets=OUT/'assets'
    assets.mkdir(exist_ok=True)
    (assets/'index.html').write_bytes(page.encode())
    aapt=SDK/'aapt2.exe'
    resources=OUT/'res'
    if resources.exists():
        shutil.rmtree(resources)
    shutil.copytree(SRC/'res',resources)
    run(aapt,'compile','--dir',resources,'-o','resources.zip')
    run(aapt,'link','--manifest',SRC/'AndroidManifest.xml','-I',PLATFORM,'--min-sdk-version','28',
        '--target-sdk-version','36','-A',assets,'-o','base.apk','resources.zip')
    run(JDK/'java.exe','-Xmx1200m','-cp',str(KOTLIN/'*'),'org.jetbrains.kotlin.cli.jvm.K2JVMCompiler',
        '-jvm-target','1.8','-no-reflect','-no-stdlib','-classpath',os.pathsep.join(map(str,[PLATFORM,STDLIB])),
        '-d','haoyu.jar',*sorted(SRC.glob('*.kt')))
    run(JDK/'java.exe','-Xmx1200m','-cp',SDK/'lib/d8.jar','com.android.tools.r8.D8',
        '--release','--min-api','28','--lib',PLATFORM,'--output','bytecode.zip',
        'haoyu.jar',STDLIB,KOTLIN/'annotations-13.0.jar')
    with zipfile.ZipFile(OUT/'base.apk','a') as apk,zipfile.ZipFile(OUT/'bytecode.zip') as dex:
        for name in dex.namelist():
            if name.endswith('.dex'):
                apk.writestr(name,dex.read(name),zipfile.ZIP_DEFLATED)
    run(SDK/'zipalign.exe','-f','4','base.apk','aligned.apk')
    result=OUT/'Haoyu.apk'
    sign(OUT/'aligned.apk',result)
    shutil.copyfile(result,ROOT/'Haoyu.apk')
    print('Android APK:',result.stat().st_size)

