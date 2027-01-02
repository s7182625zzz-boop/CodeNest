"""Offline checks on an AccountIsland checkout. Requires only Python 3.10+."""
from pathlib import Path
from hashlib import sha256
from zipfile import ZipFile
from urllib.parse import unquote
import json
import re
import subprocess
import sys

SRC = Path(__file__).resolve().parents[1]
ROOT = SRC.parent
FILES = {"Android/Haoyu.apk", "Windows/Bindly-Python-Windows.zip", "Web/index.html",
         "iPhone/Bindly.zip", "iPhone/Haoyu-iPhone.hyu"}

def check(condition, message):
    if not condition:
        raise ValueError(message)

def verify():
    manifest = (ROOT/"SHA256SUMS.txt").read_text("utf-8").splitlines()
    targets = {name:digest for digest,name in (line.split("  ",1) for line in manifest)}
    check(set(targets)==FILES and len(manifest)==len(FILES),"Invalid artifact list")
    for name,expected in targets.items():
        file = ROOT/name
        check(sha256(file.read_bytes()).hexdigest()==expected,name)
        if name.endswith((".zip",".apk")):
            with ZipFile(file) as z:
                check(z.testzip() is None,name)
                for path in z.namelist():
                    check(not re.search(r'(?i)(?:^|/)(?:\.env|\.git|__pycache__|\.android-signing|\.iphone-signing)(?:$|/)|\.(?:pem|key|p12|pfx|jks|keystore|dpapi|haoyu|db|bak|log|dat|sqlite)$',path),path)
    with ZipFile(ROOT/"iPhone/Bindly.zip") as z:
        check(set(z.namelist())==set("index.html sw.js app.webmanifest icon-180.png icon-192.png icon-512.png".split()),"Phone package contents")
        payload=json.loads((ROOT/"iPhone/Haoyu-iPhone.hyu").read_bytes()[64:])
        check(payload["html"].encode()==z.read("index.html"),"iPhone update does not match the installer")
        check("function manageRelations(" in payload["html"],"iPhone missing account relationships")
        check(payload["version"] in (ROOT/"iPhone/README.md").read_text("utf8"),"Wrong iPhone revision")
    for name,asset,system in [("Android/Haoyu.apk","assets/index.html","android"),
                              ("Windows/Bindly-Python-Windows.zip","Bindly/app/ui.html","windows")]:
        with ZipFile(ROOT/name) as z:
            html=z.read(asset).decode()
            check(f"const platform='{system}'" in html and "function commitImport(" in html and "function manageRelations(" in html,system)
            if system=="windows":
                check(z.read("Bindly/app/records.py").replace(b"\r\n",b"\n")==
                      (SRC/"desktop/records.py").read_bytes().replace(b"\r\n",b"\n"),"Windows storage module mismatch")
    links=0
    for doc in [ROOT.parent/"README.md",ROOT/"README.md",*ROOT.glob("*/README.md"),
                ROOT/"src/ios/README.md",ROOT/"PRIVACY.md",ROOT/"SECURITY.md",ROOT/"CHANGELOG.md",ROOT/"README.en.md"]:
        for target in re.findall(r'(?:\]\(|<img src=")([^)"\s]+)',doc.read_text("utf-8")):
            target=unquote(target.split('#')[0])
            if not target:
                continue
            if doc.parent==ROOT.parent and not target.startswith('AccountIsland/'):
                continue
            if target.startswith('https://github.com/s7182625zzz-boop/CodeNest/raw/refs/heads/main/'):
                linked=ROOT.parent/target.split('/main/',1)[1]
            elif '://' in target:
                continue
            else:
                linked=doc.parent/target
            check(linked.exists(),f"Broken link {doc.name}: {target}")
            links+=1
    subprocess.run([sys.executable,"-B","build.py","--web"],cwd=SRC,check=True)
    check((SRC/"index.html").read_bytes()==(ROOT/"Web/index.html").read_bytes(),"Web build differs")
    print(f"PASS {links} documentation paths, 5 hashes, packages and exact offline rebuild")

if __name__=="__main__":
    verify()
