"""Build the offline web page and portable Windows app with Python 3.12."""
import base64
import hashlib
import io
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zipfile

ROOT=Path(__file__).resolve().parent
SRC=ROOT/"source"
CACHE=ROOT/"tools"/"python-build"
DEST=ROOT/"Bindly"


def read(file):
    return file.read_text(encoding="utf-8-sig")


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",",":"))


def encoded(blob):
    return base64.b64encode(blob).decode("ascii")


def scenery():
    variants=json.loads(read(SRC/"palettes.json"))
    styles=[":root{--ribbons:url(data:image/svg+xml;base64,"+encoded((SRC/"ribbons.svg").read_bytes())+")}"]
    for i,(name,colors) in enumerate(variants["palettes"].items()):
        svg=read(SRC/(name+".svg"))
        night=re.sub(r"#([0-9a-fA-F]{6})\b",lambda m:"#"+colors.get(m[1],m[1]),svg)
        night=re.sub(r'<g fill="#fff" opacity="[^"]+">','<g fill="#bdcffe" opacity=".14">',night,count=1)
        sky='d="M0 0H380V164H0Z"/>'
        night=night.replace(sky,sky+variants["stars"],1)
        for prefix,image in (("",svg),(":root[data-theme=dark] ",night)):
            styles.append(prefix+".scene"+str(i)+"{--landscape:url(data:image/svg+xml;base64,"+encoded(image.encode())+")}")
    return "\n".join(styles)


def web():
    vendor=ROOT/"tools"/"package"
    icons={file.stem:re.split(r"<svg[^>]*>",read(file))[1].split("</svg>")[0].strip()
           for file in sorted((vendor/"icons").glob("*.svg"))}
    apps=[]
    for source in json.loads(read(ROOT/"tools"/"apps.json")):
        x={k:source[k] for k in ("id","name","c","region") if k in source}
        x["img"]="data:image/jpeg;base64,"+encoded((ROOT/"assets"/(str(x["id"])+".jpg")).read_bytes())
        apps.append(x)
    html=read(SRC/"shell.html").replace("/*STYLES*/","\n".join([read(SRC/"style.css"),read(SRC/"glass.css"),scenery(),read(SRC/"themes.css"),read(SRC/"settings.css"),read(SRC/"organize.css"),read(SRC/"selection.css"),read(SRC/"library.css")]))
    html=html.replace("</style>",read(SRC/"transfer.css")+"\n"+read(SRC/"care.css")+"\n"+read(SRC/"relations.css")+"\n</style>",1)
    html=html.replace("/*BUNDLE*/","const bundle="+compact(dict(icons=icons,apps=apps)))
    html=html.replace("/*LOGIC*/","\n".join(read(SRC/f) for f in ("model.js","device.js","relations.js","merge.js","organize.js","agenda.js","selection.js","library.js","app.js")))
    html=html.replace("// DEVICE_EXTENSIONS",read(SRC/"transfer.js")+"\n"+read(SRC/"care.js"),1)
    html=html.replace("/*BRAND_SVG*/",read(SRC/"brand.svg").strip())
    html=html.replace("/*FAVICON*/",encoded((SRC/"favicon.png").read_bytes()))
    html=html.replace("<!--CREDITS-->","<!-- App artwork from Apple App Store. See tools/apps.json for source URLs.\n"+read(vendor/"LICENSE")+"-->")
    (ROOT/"index.html").write_bytes(html.encode())
    print(len(apps),"offline apps")
    return html


def native_page(html,platform):
    html=html.replace("const platform='web'",f"const platform='{platform}'")
    return html


def android(html):
    from runpy import run_path
    html=native_page(html,"android")
    html=html.replace("<body>","<body>\n"+read(SRC/"android-compat.html"),1)
    html=html.replace("</style>",read(SRC/"android.css")+"\n</style>",1)
    run_path(str(ROOT/"android"/"build_apk.py"))["build"](html)


def iphone_update(worker, files, version):
    """Sign a UI-only release. The underlying worker, manifest and icons must be compatible."""
    sequence=ROOT/".iphone-signing"/"release.json"
    previous=json.loads(read(sequence)) if sequence.is_file() else {}
    stamp=previous["stamp"] if previous.get("version")==version else max(int(time.time()),previous.get("stamp",0)+1)
    assets=b"".join(value for name,value in files.items() if name!="index.html")
    base=hashlib.sha256(worker.encode()+assets).hexdigest()
    info={"version":version,"stamp":stamp,"base":base}
    payload=compact(dict(info,app="haoyu-ios-1",html=files["index.html"].decode("utf-8"))).encode()
    public,signature=subprocess.check_output(
        ["pwsh","-NoProfile","-NonInteractive","-File",str(ROOT/"tools"/"iphone_sign.ps1")],
        input=payload,creationflags=subprocess.CREATE_NO_WINDOW).decode("ascii").splitlines()
    signed=base64.b64decode(signature,validate=True)
    if len(signed)!=64:
        raise ValueError("Invalid iPhone signature size")
    (ROOT/"Haoyu-iPhone.hyu").write_bytes(signed+payload)
    sequence.write_text(compact(info),encoding="utf-8")
    return worker.replace("/*FILE_UPDATES*/null",compact(dict(info,public=public)),1)


def iphone(html, standalone=False, phone_local=False):
    """Produce a self-contained static site. No access to desktop data is needed."""
    source=SRC/"iphone"
    output=(ROOT/"Bindly-Safari") if standalone else ROOT/"Bindly-iPhone"/"dist"
    if phone_local:
        output=ROOT/"Bindly-Local"
    output.mkdir(parents=True,exist_ok=True)
    manifest={
        "name":"号屿","short_name":"号屿","lang":"zh-CN",
        "description":"在本机管理账号、绑定方式和续费提醒",
        "display":"standalone","start_url":"./","scope":"./","id":"./",
        "background_color":"#f7f8fc","theme_color":"#f7f8fc",
        "icons":[{"src":f"./icon-{size}.png?v=haoyu","sizes":f"{size}x{size}",
                  "type":"image/png","purpose":"any maskable"} for size in (192,512)]}
    header="""<link rel="manifest" href="./app.webmanifest?v=haoyu">
<link rel="apple-touch-icon" sizes="180x180" href="./icon-180.png?v=haoyu">
<meta name="apple-mobile-web-app-title" content="号屿">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="default">
<meta name="referrer" content="no-referrer">
<meta name="bindly-page" content="offline">"""
    html=html.replace("img-src data:;", "img-src 'self' data:; manifest-src 'self'; worker-src 'self';")
    html=html.replace("<title>",header+"\n<title>",1)
    html=html.replace("</style>",read(source/"phone.css")+"\n</style>",1)
    html=html.replace("const platform='web'","const platform='iphone'")
    phone_js=read(source/"phone.js")
    if phone_local:
        phone_js=phone_js.replace("const localInstall=false","const localInstall=true",1)
        html=html.replace('<meta name="referrer"', '<meta name="bindly-local" content="1">\n<meta name="referrer"',1)
    html=html.replace("// PHONE_START",phone_js,1)
    files={"index.html":html.encode(),"app.webmanifest":compact(manifest).encode()}
    for size in (180,192,512):
        name=f"icon-{size}.png"
        files[name]=(source/name).read_bytes()
    worker=read(source/"worker.js").replace("/*STATIC_FILES*/",compact(list(files)))
    # Use the same revision in the page, the embedded offline copy and the cache name.
    version=hashlib.sha256(worker.encode()+b"".join(files.values())).hexdigest()[:16]
    files["index.html"]=files["index.html"].replace(b"__PHONE_BUILD__",version.encode())
    if phone_local:
        worker=iphone_update(worker,files,version)
        # iOS can suspend a terminal after switching to Safari. The first successful
        # worker download therefore contains everything required to populate storage.
        types={".html":"text/html; charset=utf-8",".webmanifest":"application/manifest+json",".png":"image/png"}
        embedded={name:[types[Path(name).suffix],encoded(value)] for name,value in files.items()}
        worker=worker.replace("/*LOCAL_ASSETS*/null",compact(embedded),1)
    files["sw.js"]=worker.replace("__VERSION__",version).encode()
    archive_name="Bindly-Safari.zip" if standalone else "Bindly-iPhone.zip"
    if phone_local:
        archive_name="Bindly.zip"
    with zipfile.ZipFile(ROOT/archive_name,"w",zipfile.ZIP_DEFLATED) as archive:
        for name,blob in files.items():
            (output/name).write_bytes(blob)
            archive.writestr(name,blob)
    print("iPhone web app",version,output)


def windows_launcher():
    """Give the portable app its own icon without changing the bundled Python runtime."""
    import ctypes as ct
    api=ct.WinDLL("kernel32",use_last_error=True)
    handle=ct.c_void_p
    api.BeginUpdateResourceW.argtypes=[ct.c_wchar_p,ct.c_int]
    api.BeginUpdateResourceW.restype=handle
    api.UpdateResourceW.argtypes=[handle,handle,handle,ct.c_ushort,ct.c_char_p,ct.c_uint]
    api.EndUpdateResourceW.argtypes=[handle,ct.c_int]
    icon=(ROOT/"desktop"/"bindly.ico").read_bytes()
    count=struct.unpack_from("<H",icon,4)[0]
    group=bytearray(icon[:6])
    with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
        output=Path(tmp)/"Bindly.exe"
        shutil.copyfile(DEST/"runtime"/"distlib"/"w64.exe",output)
        session=api.BeginUpdateResourceW(str(output),False)
        if not session:
            raise ct.WinError(ct.get_last_error())
        def resource(kind,number,data):
            if not api.UpdateResourceW(session,kind,number,0,data,len(data)):
                raise ct.WinError(ct.get_last_error())
        try:
            # distlib w64 uses language-neutral icon group 101. A group entry
            # ends in a 16-bit resource ID instead of the ICO file offset.
            for index in range(count):
                pos=6+16*index
                length,start=struct.unpack_from("<II",icon,pos+8)
                group.extend(icon[pos:pos+12]+struct.pack("<H",index+1))
                resource(3,index+1,icon[start:start+length])
            resource(14,101,bytes(group))
        except BaseException:
            api.EndUpdateResourceW(session,True)
            raise
        if not api.EndUpdateResourceW(session,False):
            raise ct.WinError(ct.get_last_error())
        # Append the Python entry point after Windows has finalized the icon resources.
        payload=io.BytesIO()
        with zipfile.ZipFile(payload,"w") as archive:
            archive.writestr("__main__.py","from bindly import main\nmain()\n")
        with output.open("ab") as f:
            f.write(b"#!<launcher_dir>\\runtime\\pythonw.exe\n"+payload.getvalue())
        output.replace(DEST/"Bindly.exe")


def package(html):
    runtime=DEST/"runtime"
    runtime.mkdir(parents=True,exist_ok=True)
    for f in (CACHE/"runtime").iterdir():
        if f.is_file() and f.suffix not in (".cat","._pth"):
            shutil.copyfile(f,runtime/f.name)
    (runtime/"python312._pth").write_text("python312.zip\n.\n../app\n",encoding="ascii")
    for whl in CACHE.glob("*.whl"):
        with zipfile.ZipFile(whl) as wheel:
            wheel.extractall(runtime)
    folder=DEST/"app"
    folder.mkdir(exist_ok=True)
    sdk=ROOT/"tools"/"webview2"
    for name in ("Core","WinForms"):
        dll=f"Microsoft.Web.WebView2.{name}.dll"
        shutil.copyfile(sdk/"lib"/"net462"/dll,folder/dll)
    shutil.copyfile(sdk/"runtimes/win-x64/native/WebView2Loader.dll",folder/"WebView2Loader.dll")
    for name in ("LICENSE","NOTICE"):
        shutil.copyfile(sdk/(name+".txt"),DEST/("WebView2-"+name+".txt"))
    windows_launcher()
    refresh_ui(html)

def refresh_ui(html):
    # The installed Python runtime may be in use. UI-only changes need no runtime update.
    folder=DEST/"app"
    for py in (ROOT/"desktop").glob("*.py"):
        shutil.copyfile(py,folder/py.name)
    shutil.copyfile(ROOT/"desktop"/"使用说明.txt", DEST/"使用说明.txt")
    shutil.copyfile(ROOT/"desktop"/"bindly.ico",folder/"bindly.ico")
    (DEST/"app"/"ui.html").write_bytes(native_page(html,"windows").encode())
    with zipfile.ZipFile(ROOT/"Bindly-Python-Windows.zip","w",zipfile.ZIP_DEFLATED) as archive:
        for file in sorted(DEST.rglob("*")):
            if file.is_file() and "__pycache__" not in file.parts and file.suffix!=".pyc":
                archive.write(file,file.relative_to(ROOT))
    print("Portable Python app:",DEST)

if __name__=="__main__":
    page=web()
    if "--android" in sys.argv:
        android(page)
    if "--iphone" in sys.argv:
        iphone(page)
    if "--safari" in sys.argv:
        iphone(page,standalone=True)
    if "--phone-local" in sys.argv:
        iphone(page,phone_local=True)
        sys.path.insert(0,str(ROOT/"tools"))
        from phone_preview import desktop_demo
        desktop_demo()
    if "--refresh-ui" in sys.argv:
        if "--launcher" in sys.argv:
            windows_launcher()
        refresh_ui(page)
    elif not {"--web","--iphone","--safari","--phone-local","--android"}.intersection(sys.argv):
        package(page)

