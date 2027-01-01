"""Exercise the packaged Python app without modifying live storage or the clipboard."""
from pathlib import Path
from datetime import date
import json, sys, tempfile, time, traceback
import bindly as app
from security import WindowsHello, release
from Microsoft.Web.WebView2.Core import CoreWebView2CapturePreviewImageFormat
from System.IO import File

class Check(app.Desktop):
    def __init__(self):
        super().__init__(Path(tempfile.mkdtemp(prefix="BindlyPythonCheck-")))
        self.window.StartPosition=app.FormStartPosition.Manual
        self.window.Location=app.Point(-15000,-15000)
        self.window.ShowInTaskbar=False
        self.window.ClientSize=app.Size(1950,1350)
        self.until=time.monotonic()+45
        self.steps=self.scenario()
        self.next_step=None
        self.current=None
        self.ok=False

    def failed(self):
        print("WebView2 initialization failed")
        self.closing=True
        self.window.Close()

    def tick(self,*args):
        super().tick(*args)
        try:
            if time.monotonic()>self.until:
                raise TimeoutError(str(self.current))
            if not self.ready:
                return
            if self.current is None:
                self.current=next(self.steps)
                return
            if isinstance(self.current,str):
                if self.next_step is None:
                    self.next_step=self.core.ExecuteScriptAsync(self.current)
                if self.next_step.IsCompleted:
                    if self.next_step.Result!="true":
                        raise ValueError(self.current+" => "+self.next_step.Result)
                    self.next_step=None
                    self.current=None
            elif isinstance(self.current,float):
                if time.monotonic()>self.current:
                    self.current=None
            elif self.current.IsCompleted:
                if self.current.IsFaulted:raise RuntimeError(self.current.Exception)
                self.current=None
        except StopIteration:
            self.ok=True
            self.closing=True
            self.window.Close()
        except BaseException:
            traceback.print_exc()
            self.closing=True
            self.window.Close()

    def capture(self,label):
        yield time.monotonic()+.35
        f=File.Create(str(Path("previews")/("desktop-"+label+".png")))
        try:yield self.core.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png,f)
        finally:f.Dispose()

    def scenario(self):
        yield time.monotonic()+.6
        assert self.window.Text=='号屿 · 账号管理' and self.window.Icon is not None
        yield "document.querySelector('.brand strong').textContent==='号屿' && !!document.querySelector('.brand>svg #hy-sun')"
        yield "platform==='windows' && !!document.querySelector('.welcome')"
        yield from self.capture('home')
        yield "document.querySelector('.get-started [data-action=sample]').click();document.querySelector('#editor').requestSubmit();true"
        yield time.monotonic()+.5
        yield "!writeCount && !readOnly && document.querySelector('#warning').hidden && document.querySelectorAll('.account').length===32"
        yield "localStorage.getItem(KEY)===null && !document.body.innerText.includes('13800008621') && !document.body.innerText.includes('linzhou-dev')"
        assert b'13800008621' not in self.vault.path.read_bytes()
        assert '13800008621' in self.vault.read()
        yield "appearance.setGlass('light',true);notice.classList.remove('show');true"
        yield from self.capture('overview')
        yield "document.querySelector('.appname').click();document.querySelector('[name=user]').readOnly && !document.querySelector('[name=user]').value"
        yield "document.querySelector('[name=accountId]').value='wx_00072';document.querySelector('[name=note]').value='WindowsNote\\nLine2';document.querySelector('[name=date]').value='2030-03-08';document.querySelector('#editor').requestSubmit();true"
        yield time.monotonic()+.5
        assert "2030-03-08" in self.vault.read()
        assert json.loads(self.vault.read())["accounts"][0]["user"]=="林舟"
        assert json.loads(self.vault.read())["accounts"][0]["accountId"]=="wx_00072"
        assert b'wx_00072' not in self.vault.path.read_bytes()
        assert b'WindowsNote' not in self.vault.path.read_bytes()
        yield "!document.body.innerText.includes('wx_00072')"
        yield "document.querySelector('.appname').click();document.querySelector('[name=accountId]').readOnly && !document.querySelector('[name=accountId]').value"
        yield "document.querySelector('[name=note]').readOnly && !document.querySelector('[name=note]').value"
        yield "document.querySelector('#editor').requestSubmit();true"
        yield time.monotonic()+.3
        assert json.loads(self.vault.read())["accounts"][0]["accountId"]=="wx_00072"
        assert json.loads(self.vault.read())["accounts"][0]["note"]=="WindowsNote\nLine2"
        yield "transferHome();!!crypto.subtle && !!document.querySelector('[data-action=send-transfer]')"
        yield "window.testCode=newTransferCode();sealTransfer(backup(data),testCode).then(t=>openTransfer(t,testCode)).then(r=>window.testCount=mergeTransfer(data,r).counts.same);true"
        yield time.monotonic()+1.2
        yield "window.testCount===32"
        yield "dismiss();moveToRecent([data.accounts[0]]);true"
        yield time.monotonic()+.6
        assert len(json.loads(self.vault.read())['recent']) == 1
        assert len(self.vault.records['accounts']) == 31
        assert b'WindowsNote' not in self.vault.path.read_bytes()
        yield "!backup(data).includes('WindowsNote') && !backup(data).includes('recent')"
        yield "document.querySelector('#notice [data-action=undo]').click();true"
        yield time.monotonic()+.6
        assert 'recent' not in json.loads(self.vault.read())
        assert len(self.vault.records['accounts']) == 32
        print('Windows: local deleted records encrypted, excluded from backup and restored with undo.')
        yield "dismiss();settings();!dialog.open && !settingsPage.hidden"
        yield "let field=document.querySelector('#alarm-time');field.value='18:42';field.dispatchEvent(new Event('change'));true"
        yield time.monotonic()+.4
        assert self.time_file.read_bytes()==b'18:42' and self.reminder_time=='18:42'
        assert not self.valid_time("24:00") and not self.valid_time("00:60")
        yield from self.capture('settings')
        yield "document.querySelector('[name=styleMode][value=minimal]').click();document.documentElement.dataset.style==='minimal'"
        yield "document.querySelector('[name=styleMode][value=neon]').click();document.querySelector('[name=palette][value=ocean]').click();JSON.parse(localStorage.getItem('bindly-style')).palette==='ocean'"
        yield "document.querySelector('[name=styleMode][value=classic]').click();!document.documentElement.dataset.style"
        yield "document.querySelector('[data-action=tray]').click();true"
        yield time.monotonic()+.4
        assert self.in_tray
        yield "document.querySelector('[data-action=tray]').click();true"
        yield time.monotonic()+.4
        assert not self.in_tray
        yield """leaveSettings();document.querySelector('#header [data-action=add]').click();
        document.querySelector('#app-search').value='微信';
        document.querySelector('#app-search').dispatchEvent(new Event('input'));
        document.querySelector('#bulk-list [data-action=toggle-app]').click();
        document.querySelector('#next').click();
        document.querySelector('[data-add-entry]').click();
        document.querySelector('.bulk-user input').value='只填昵称';
        document.querySelectorAll('.bulk-id input')[1].value='00000012';
        document.querySelector('#editor').requestSubmit();
        committingBatch && dialog.open && data.accounts.length===32"""
        yield time.monotonic()+.5
        yield "!dialog.open && !committingBatch && !writeCount && document.querySelector('#warning').hidden"
        reopened=json.loads(app.Vault(self.vault.path.parent).read())["accounts"]
        assert len(reopened)==34
        assert [(a['user'],a.get('accountId',''),a.get('note',''),a['links']) for a in reopened[:2]]==[
            ('只填昵称','','',[]),('','00000012','',[])]
        print("Windows: verified nickname-only and ID-only with empty notes in reopened encrypted storage.")
        print("Verified native startup, web bridge, DPAPI roundtrip, hidden account fields, date edit, encrypted transfer, reminder time, tray on/off.")
        try:
            factory=WindowsHello.factory()
            release(factory)
            print("Windows Hello factory available. No biometric prompt invoked.")
        except OSError as exc:
            print("Windows Hello not accessible in this environment:",exc)
            if "--require-hello" in sys.argv:raise

if __name__=="__main__":
    app.Application.EnableVisualStyles()
    test=Check()
    test.check_alerts=lambda:None
    app.Application.Run(test.window)
    sys.exit(0 if test.ok else 1)

