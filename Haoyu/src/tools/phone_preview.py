"""Time-limited same-subnet viewer for the built-in sample. Accepts no uploads."""
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import base64
import hashlib
import html
import io
import json
from pathlib import Path
import re
import secrets
import sys
import time
import webbrowser
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"tools"/"python-build"/"segno.whl"))
import segno

PREVIEW_ADDRESS = ROOT / "previews" / ".lan-address.json"
INSTALL_PACKAGE = ROOT / "Bindly.zip"
UPDATE_PACKAGE = ROOT / "Haoyu-iPhone.hyu"
WEB_PAGE = ROOT / "index.html"
RELEASE_SOURCE = None


def select_release(version):
    """Keep the installer, HTML and preview controls on the requested release."""
    global INSTALL_PACKAGE, UPDATE_PACKAGE, WEB_PAGE, RELEASE_SOURCE
    if not re.fullmatch(r'[0-9]+\.[0-9]+(\.[0-9]+)?', version):
        raise ValueError("版本号格式错误")
    folder = ROOT.parent / version
    files = [folder/'苹果/Bindly.zip', folder/'苹果/Haoyu-iPhone.hyu',
             folder/'网页版/index.html', folder/'源码/Source.zip']
    if not all(file.is_file() for file in files):
        raise FileNotFoundError("指定版本的安装文件不完整")
    INSTALL_PACKAGE, UPDATE_PACKAGE, WEB_PAGE, RELEASE_SOURCE = files


def iphone_asset(name):
    if RELEASE_SOURCE:
        with zipfile.ZipFile(RELEASE_SOURCE) as source:
            return source.read("source/iphone/"+name)
    return (ROOT/"source"/"iphone"/name).read_bytes()

def recovery_package(package):
    """The existing local worker contains a full copy of the app, including index.html.
    Send a tiny first response to request it before iOS can suspend the terminal.
    Fixed ZIP timestamps keep the guide's checksum stable across HTTP requests.
    """
    boot=iphone_asset("recover.html")
    out=io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(package)) as original, zipfile.ZipFile(out,'w') as target:
        for name in ('index.html','sw.js','app.webmanifest','icon-180.png','icon-192.png','icon-512.png'):
            body=boot if name=='index.html' else original.read(name)
            target.writestr(zipfile.ZipInfo(name),body,compress_type=zipfile.ZIP_DEFLATED)
    return out.getvalue()

def installation_page(hostport,route):
    # Both values come from the validated listener, never from request headers.
    if not re.fullmatch(r'[0-9.]+:[0-9]+',hostport) or not re.fullmatch(r'/[a-zA-Z0-9_-]{16}/',route):
        raise ValueError("Invalid installer URL")
    guide=iphone_asset("install.html").decode("utf-8")
    icon=base64.b64encode(iphone_asset("icon-180.png")).decode("ascii")
    package=INSTALL_PACKAGE.read_bytes()
    recovery=recovery_package(package)
    with zipfile.ZipFile(io.BytesIO(package)) as archive:
        revision=re.search(rb"const build='([a-f0-9]{16})'",archive.read("index.html"))
    label="本机版"+(" · "+revision[1][:8].decode("ascii") if revision else "")
    size=f"{len(package)/1048576:.1f} MB"
    update_size=f"{UPDATE_PACKAGE.stat().st_size/1048576:.1f} MB" if UPDATE_PACKAGE.is_file() else "暂不可用"
    return (guide.replace("ICON_DATA",icon).replace("FILE_SIZE",size)
            .replace("PATCH_SIZE",update_size)
            .replace("PHONE_RELEASE",label)
            .replace("BOOT_SIZE",f"{len(recovery)/1048576:.1f} MB")
            .replace("BOOT_LENGTH",str(len(recovery)+1))
            .replace("BOOT_HASH",hashlib.sha256(recovery).hexdigest())
            .replace("BOOT_PATH",route+'install/Haoyu-Start.zip')
            .replace("PACKAGE_HOST",hostport).replace("PACKAGE_PATH",route+'install/Bindly.zip')
            .replace("PACKAGE_LENGTH",str(len(package)+1))
            .replace("PACKAGE_HASH",hashlib.sha256(package).hexdigest()).encode("utf-8"))

def previous_endpoint(path=PREVIEW_ADDRESS):
    """Keep a bookmark working across launches without reusing customer data."""
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        port,route=saved["port"],saved["route"]
        if type(port) is int and 1024<=port<=65535 and re.fullmatch(r'/[a-zA-Z0-9_-]{16}/',route):
            return port,route
    except (OSError,ValueError,TypeError,KeyError):
        pass
    return 0,None

def preview(standalone_demo=False):
    original = WEB_PAGE.read_text(encoding="utf-8")
    # Isolate changes from both the hosted app and any prior demo on this origin.
    # Keep style preferences, but never store demo account data between sessions.
    original = original.replace("localStorage.getItem(KEY)", "sessionStorage.getItem(KEY)")
    original = original.replace("localStorage.setItem(KEY,", "sessionStorage.setItem(KEY,")
    original = original.replace("'bindly-demo-v1'", "'bindly-preview-'+location.pathname")
    original = original.replace("raw==null||raw===''?blankData()", "raw==null||raw===''?previewRecords()")
    original = original.replace("case 'import':$('#import-file').click()", "case 'import':feedback('局域网试用版不导入私人备份')")
    mobile = iphone_asset("phone.css").decode("utf-8")
    controls = iphone_asset("phone.js").decode("utf-8")
    original = original.replace("// PHONE_START", """
    function previewRecords(){
      const demo=sample()
      Object.assign(demo.accounts[0],{accountId:'wx_demo_0001',note:'工作联系用'})
      demo.accounts[1].note='我的剧单'
      return demo
    }
    """+controls, 1)
    css = """
    .preview-note{color:var(--ink);background:var(--tint);padding:9px 12px;
      font-size:14px;line-height:1.55;border-radius:14px;margin-top:12px}
    [data-action=import]{display:none!important}
    .preview-note a{display:inline-flex;min-height:44px;align-items:center;color:var(--blue);font-weight:600}
    """
    original = original.replace("</style>", mobile + css + "</style>",1)
    if standalone_demo:
        # A file:// preview never touches account storage, even when opened next to the actual app.
        original = original.replace("<main>",'<main><div class="preview-note" hidden></div>',1)
        original = original.replace('localStorage','demoStore').replace('sessionStorage','demoStore')
        original = original.replace('<script>',"""<script>
        window.addEventListener('message',event=>{
          if(event.source!==parent)return
          if(event.data?.type==='preview-style')appearance.selectStyle(event.data.style)
          if(event.data?.type!=='preview-scene')return
          const scene=event.data.scene
          if(!['links','dates','import','select','services'].includes(scene))return
          dismiss()
          navigate(scene==='dates'?1:scene==='services'?3:0)
          if(scene==='services'){
            state.library='multi'
            catalog()
            const first=document.querySelector('.service-card')
            if(first)first.click()
            else feedback('点「还原示例」恢复试用账号')
          }else if(scene==='select'){
            selectRecords(!data.accounts.length,data.accounts[0]?.id)
          }else if(scene==='links'){
            const binding=data.bindings.find(b=>data.accounts.some(a=>a.links.includes(b.id)))
            if(binding)organizeLinks(binding.id)
            else feedback('点「还原示例」恢复试用账号和手机号')
          }else if(scene==='dates'){
            agenda.folded=false
            const next=results().find(a=>days(a.date)>=0)
            if(next)agenda.month=next.date.slice(0,7)
            content()
          }else{
            // Supply a fictional second device. The demo never opens a real backup.
            const incoming=previewRecords()
            incoming.accounts[0].note='仅用于客户沟通'
            incoming.accounts[1].date=deltaDate(33)
            incoming.accounts.push({...incoming.accounts[0],id:'travel',user:'林舟 · 旅行',accountId:'wx_demo_travel',note:'旅行交流',star:false})
            previewImport(incoming)
            const details=document.querySelector('.import-diffs')
            if(details)details.open=true
          }
        })
        window.addEventListener('haoyu-appearance',({detail})=>{
          const root=document.documentElement
          const stops=[0,1,2].map(i=>root.style.getPropertyValue('--neon-'+i))
          parent.postMessage({type:'preview-appearance',...detail,stops},'*')
        })
        const demoValues=new Map(), demoStore={
          getItem:k=>demoValues.get(k)??null, setItem:(k,v)=>demoValues.set(k,String(v)),
          removeItem:k=>demoValues.delete(k)
        }
        </script><script>""",1)
        return original
    original = original.replace("<main>",'<main><div class="preview-note"><b>局域网试用</b> · 仅用示例，关闭标签页后不保留。请勿录入个人信息。</div>',1)
    if INSTALL_PACKAGE.is_file():
        original=original.replace('请勿录入个人信息。</div>','请勿录入个人信息。<br><a href="./install/">安装 iPhone 本机版</a></div>',1)
    return original.encode("utf-8")

def desktop_demo():
    template=(ROOT/"source"/"iphone"/"preview.html").read_text(encoding="utf-8")
    icon=base64.b64encode((ROOT/"source"/"iphone"/"icon-180.png").read_bytes()).decode("ascii")
    page=template.replace("ICON_DATA",icon).replace("APP_DOCUMENT",html.escape(preview(True)))
    (ROOT/"号屿-iPhone预览.html").write_text(page,encoding="utf-8")

class PreviewServer(ThreadingHTTPServer):
    def verify_request(self, sock, address):
        return ipaddress.ip_address(address[0]) in self.network

class Viewer(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(5)

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.headers.get("Host") != self.server.hostport:
            self.send_error(404)
            return
        download=None
        if self.path==self.server.route:
            page=preview()
        elif self.path==self.server.route+'install/' and INSTALL_PACKAGE.is_file():
            page=installation_page(self.server.hostport,self.server.route)
        elif self.path==self.server.route+'install/Bindly.zip' and INSTALL_PACKAGE.is_file():
            page=INSTALL_PACKAGE.read_bytes()
            download=INSTALL_PACKAGE
        elif self.path==self.server.route+'install/Haoyu-Start.zip' and INSTALL_PACKAGE.is_file():
            page=recovery_package(INSTALL_PACKAGE.read_bytes())
            download=Path("Haoyu-Start.zip")
        elif self.path==self.server.route+'install/Haoyu-iPhone.hyu' and UPDATE_PACKAGE.is_file():
            page=UPDATE_PACKAGE.read_bytes()
            download=UPDATE_PACKAGE
        else:
            self.send_error(404)
            return
        self.send_response(200)
        media="text/html; charset=utf-8"
        if download:
            media="application/zip" if download.suffix==".zip" else "application/octet-stream"
            self.send_header("Content-Disposition",f'attachment; filename="{download.name}"')
        self.send_header("Content-Type",media)
        self.send_header("Content-Length",str(len(page)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Frame-Options","DENY")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","no-referrer")
        self.end_headers()
        if self.command == "GET":
            self.wfile.write(page)
    do_HEAD = do_GET

def serve(address, display=False, port=0, route=None, minutes=120):
    host=ipaddress.ip_address(address)
    if not any(host in ipaddress.ip_network(net) for net in ('192.168.0.0/16','10.0.0.0/8','172.16.0.0/12')):
        raise ValueError("请连接家庭 Wi-Fi 后重试。")
    if not port and not route:
        port,route=previous_endpoint()
    if route is not None and not re.fullmatch(r'/[a-zA-Z0-9_-]{16}/',route):
        raise ValueError('Invalid preview route')
    try:
        listener=PreviewServer((address,port), Viewer)
    except OSError as error:
        if not port or getattr(error,'winerror',None) not in (10048,10013):
            raise
        # A different process may own the previous port. Only use our own listener.
        listener=PreviewServer((address,0), Viewer)
        route=None
    with listener as server:
        server.network=ipaddress.ip_network(address+'/24',strict=False)
        server.hostport=f"{host}:{server.server_port}"
        server.route=route or '/'+secrets.token_urlsafe(12)+'/'
        server.timeout=1
        endpoint='http://'+server.hostport+server.route
        until=time.monotonic()+minutes*60
        end=(datetime.now()+timedelta(minutes=minutes)).strftime('%m-%d %H:%M')
        PREVIEW_ADDRESS.write_text(json.dumps(dict(port=server.server_port,route=server.route)),encoding='utf-8')
        code=segno.make_qr(endpoint,error='m')
        image=ROOT/"previews"/"iphone-local.png"
        code.save(str(image),scale=8,border=4,dark="#14203b",light="white")
        install_url=endpoint+'install/'
        segno.make_qr(install_url,error='m').save(str(ROOT/"previews"/"iphone-install-qr.png"),
            scale=8,border=4,dark="#14203b",light="white")
        guide=ROOT/"previews"/"iphone-local.html"
        guide.write_text(f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
        <meta name="viewport" content="width=device-width,initial-scale=1"><title>号屿 · 手机试用</title>
        <style>body{{background:#f3f6ff;color:#192342;font:16px/1.55 system-ui;text-align:center;padding:4vh 8px}}
        main{{background:white;max-width:460px;border-radius:28px;box-shadow:0 15px 50px #334fc817;margin:auto;padding:28px}}
        h1{{font-size:25px;margin:4px}}p{{margin:12px auto}}img{{width:min(310px,90%)}}
        small{{color:#526182;font-size:14px}}b{{color:#394dc5}}code{{display:block;font-size:14px;overflow-wrap:anywhere;margin:0 0 18px}}
        @media(prefers-color-scheme:dark){{body{{background:#111827;color:#fff}}main{{background:#202737}}b,small{{color:#bacbff}}}}</style>
        <main><h1>安装或更新号屿</h1><p>iPhone 与电脑连接同一家庭网络，用系统相机扫码，在 Safari 打开。</p>
        <img src="iphone-install-qr.png" alt="号屿手机本机安装二维码"><code>{install_url}</code>
        <p><b>电脑下载入口有效至 {end}</b></p>
        <small>首次安装请点「打开 a-Shell mini 并启动」。已支持文件更新的版本，请点「更新已有版本」下载更新文件。<br>电脑只提供程序文件，关闭命令窗口可提前结束。</small>
        <details><summary>只查看局域网示例</summary><img src="iphone-local.png" alt="号屿局域网试用二维码"><code id="sample">{endpoint}</code></details>
        </main></html>""",encoding="utf-8")
        print(install_url, 'ends', end,flush=True)
        if display:
            webbrowser.open(guide.as_uri())
        while time.monotonic()<until:
            server.handle_request()

if __name__=="__main__":
    import argparse
    args=argparse.ArgumentParser()
    args.add_argument("address")
    args.add_argument("--open",action="store_true")
    args.add_argument("--release")
    args.add_argument("--port",type=int,default=0)
    args.add_argument("--route")
    args.add_argument("--minutes",type=int,choices=range(1,121),metavar="1-120",default=120)
    opts=args.parse_args()
    if opts.release:
        select_release(opts.release)
    try:
        serve(opts.address, opts.open, opts.port, opts.route, opts.minutes)
    except KeyboardInterrupt:
        pass

