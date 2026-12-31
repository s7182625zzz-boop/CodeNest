"""号屿 · offline account manager for Windows, hosted by CPython."""
from __future__ import annotations

import ctypes as ct
import json
import logging
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

APP = Path(__file__).resolve().parent
HOME = Path(os.environ['LOCALAPPDATA']) / 'Bindly'
TITLE = '号屿 · 账号管理'
ORIGIN = 'https://bindly.invalid/'
dll_path = os.add_dll_directory(str(APP))
ct.windll.user32.SetProcessDPIAware()
ct.windll.ole32.OleInitialize(None)
ct.windll.combase.RoInitialize(0)

import clr
for assembly in ('System.Drawing', 'System.Windows.Forms', 'System.Security',
                 'Microsoft.Web.WebView2.Core','Microsoft.Web.WebView2.WinForms'):
    clr.AddReference(assembly)
from System import Action, Array, Byte, IntPtr
from System.Drawing import Color, Graphics, Icon, Point, Size
from System.IO import MemoryStream
from System.Windows.Forms import (Application, Form, FormWindowState, FormStartPosition,
    CloseReason, ContextMenuStrip, DialogResult, DockStyle, MessageBox, MessageBoxButtons,
    MessageBoxDefaultButton, MessageBoxIcon, NotifyIcon, SaveFileDialog, Screen, Timer, ToolTipIcon)
from Microsoft.Web.WebView2.Core import CoreWebView2WebResourceContext as Context, CoreWebView2PermissionState
from Microsoft.Web.WebView2.WinForms import WebView2, CoreWebView2CreationProperties
from records import Vault, atomic_write, decode_records, due_count
from security import PrivateClipboard, WindowsHello


class Desktop:
    def __init__(self, folder=HOME):
        self.vault = Vault(folder)
        self.transfer_folder = None
        self.tray_setting = folder / 'tray.on'
        self.stamp = folder / 'last-reminder'
        self.time_file = folder / 'reminder-time'
        self.reminder_time = '09:00'
        if self.time_file.is_file():
            saved = self.time_file.read_text(encoding='ascii',errors='ignore').strip()
            if self.valid_time(saved):
                self.reminder_time = saved
        self.in_tray = self.tray_setting.exists()
        self.closing = self.exiting = self.ready = self.checking_close = False
        self.waiting = None
        self.tasks = []
        self.hello = WindowsHello()
        self.clip = PrivateClipboard()
        self.next_check = 0
        self.core = None
        self.window = w = Form()
        w.Text = TITLE
        w.BackColor = Color.FromArgb(247,248,252)
        w.StartPosition = FormStartPosition.CenterScreen
        screen = Screen.PrimaryScreen.WorkingArea
        graphics = Graphics.FromHwnd(IntPtr.Zero)
        scale = graphics.DpiX / 96
        graphics.Dispose()
        w.MinimumSize = Size(int(355*scale),int(455*scale))
        w.Size = Size(min(screen.Width-48,int(1320*scale)),min(screen.Height-48,int(900*scale)))
        icon = APP/'bindly.ico'
        if icon.exists():
            w.Icon = Icon(str(icon))
        self.web = WebView2()
        props = CoreWebView2CreationProperties()
        props.UserDataFolder = str(folder/'Browser')
        self.web.CreationProperties = props
        self.web.Dock = DockStyle.Fill
        self.web.DefaultBackgroundColor = w.BackColor
        self.web.CoreWebView2InitializationCompleted += self.initialize
        w.Controls.Add(self.web)
        w.Shown += self.on_show
        w.FormClosing += self.before_close
        w.FormClosed += self.on_close
        w.Deactivate += self.mask_on_blur
        self.tray = NotifyIcon()
        self.tray.Text = TITLE
        self.tray.Icon = w.Icon
        menu = ContextMenuStrip()
        for label, action in [('打开号屿',self.restore),('续费提醒',self.show_alerts),('退出号屿',self.quit)]:
            item = menu.Items.Add(label)
            item.Click += action
        self.tray.ContextMenuStrip = menu
        self.tray.DoubleClick += self.restore
        self.tray.BalloonTipClicked += self.show_alerts
        self.timer = Timer()
        self.timer.Interval = 120
        self.timer.Tick += self.tick

    def on_show(self,*_):
        self.timer.Start()
        self.web.EnsureCoreWebView2Async(None)

    def mask_on_blur(self,*_):
        if self.ready and not self.closing:
            self.core.ExecuteScriptAsync('backgroundMask()')

    @staticmethod
    def valid_time(value):
        return re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]',value) is not None

    def update_time(self,value):
        if value:
            if not self.valid_time(value):
                raise ValueError()
            atomic_write(self.time_file,value.encode('ascii'))
            self.reminder_time=value
            self.check_alerts()
        return self.reminder_time

    def initialize(self,sender,event):
        try:
            if not event.IsSuccess:
                raise RuntimeError(str(event.InitializationException))
            self.core = core = self.web.CoreWebView2
            settings = core.Settings
            settings.AreDevToolsEnabled = False
            settings.AreDefaultContextMenusEnabled = False
            settings.AreBrowserAcceleratorKeysEnabled = False
            settings.AreHostObjectsAllowed = False
            settings.IsStatusBarEnabled = False
            settings.IsGeneralAutofillEnabled = False
            settings.IsPasswordAutosaveEnabled = False
            settings.IsSwipeNavigationEnabled = False
            settings.IsWebMessageEnabled = True
            self.page = Array[Byte]((APP/'ui.html').read_bytes())
            core.AddWebResourceRequestedFilter('*',Context.All)
            core.WebResourceRequested += self.resource
            core.NavigationStarting += self.navigation
            core.NewWindowRequested += lambda _,e:setattr(e,'Handled',True)
            core.PermissionRequested += lambda _,e:setattr(e,'State',CoreWebView2PermissionState.Deny)
            core.DownloadStarting += lambda _,e:setattr(e,'Cancel',True)
            core.WebMessageReceived += self.receive
            core.NavigationCompleted += self.opened
            core.Navigate(ORIGIN)
        except Exception:
            logging.exception("WebView2 initialization")
            self.failed()

    def failed(self):
        self.closing = True
        MessageBox.Show('无法打开本地页面，请检查 WebView2 运行时及程序目录是否完整。','号屿')
        self.window.Close()

    def resource(self,_,event):
        create = self.core.Environment.CreateWebResourceResponse
        if event.Request.Uri==ORIGIN and event.ResourceContext==Context.Document:
            headers = 'Content-Type: text/html; charset=utf-8\r\nCache-Control: no-store\r\nX-Content-Type-Options: nosniff'
            event.Response = create(MemoryStream(self.page,False),200,'OK',headers)
        else:
            event.Response = create(None,403,'Blocked','')

    def navigation(self,_,event):
        if event.Uri!=ORIGIN or self.ready:
            event.Cancel = True

    def opened(self,_,event):
        if not event.IsSuccess:
            if not self.ready:
                self.failed()
            return
        self.ready = True
        self.tray.Visible = self.in_tray
        self.check_alerts()

    def restore(self,*_):
        self.window.Show()
        if self.window.WindowState==FormWindowState.Minimized:
            self.window.WindowState=FormWindowState.Normal
        self.window.Activate()

    def show_alerts(self,*_):
        self.restore()
        if self.ready:
            self.core.ExecuteScriptAsync('if(!dialog.open)reminders()')

    def quit(self,*_):
        self.exiting = True
        self.window.Close()

    def before_close(self,_,event):
        if self.closing or not self.ready or event.CloseReason!=CloseReason.UserClosing:
            return
        event.Cancel = True
        if self.waiting or self.checking_close:
            return
        if self.in_tray and not self.exiting:
            self.core.ExecuteScriptAsync('backgroundMask()')
            self.window.Hide()
            return
        self.checking_close = True
        self.evaluate("!writeCount && (readOnly || document.querySelector('#warning').hidden)",self.close_after_save)

    def close_after_save(self,safe):
        self.checking_close = False
        if not safe and MessageBox.Show(self.window,'还有记录尚未保存。确定要退出吗？','号屿',
                MessageBoxButtons.YesNo,MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)!=DialogResult.Yes:
            self.exiting=False
            return
        self.closing=True
        self.window.Close()

    def on_close(self,*_):
        self.timer.Stop()
        self.tray.Visible = False
        self.tray.Dispose()
        self.clip.clear_if_due(force=True)
        self.hello.close()

    def check_alerts(self):
        self.next_check=time.monotonic()+30
        if not self.in_tray or not self.ready:
            return
        now = datetime.now()
        today = now.date()
        if now.strftime('%H:%M')<self.reminder_time:
            return
        count = due_count(self.vault.records,today)
        if not count or (self.stamp.exists() and self.stamp.read_text()==today.isoformat()):
            return
        self.tray.ShowBalloonTip(8000,'号屿 · 续费提醒',f'有 {count} 个账号需要关注到期日。点击查看详情。',ToolTipIcon.Info)
        self.stamp.write_text(today.isoformat())

    def verify(self,request,reason,success):
        if self.waiting:
            self.reply(request,error='请先完成当前验证')
            return
        try:
            self.hello.begin(self.window.Handle.ToInt64(),reason[:80])
            self.waiting=(request,success)
        except OSError:
            self.reply(request,error='系统验证不可用，请先在 Windows 登录选项中设置 Windows Hello 或 PIN。')

    def finish_verification(self):
        request,success = self.waiting
        try:
            result=self.hello.result()
        except OSError:
            result=False
        if result is None:
            return
        self.waiting=None
        self.hello.close()
        if not result:
            self.reply(request,error='验证已取消或未通过')
            return
        self.perform(request,success)

    def evaluate(self,script,done):
        self.tasks.append((self.core.ExecuteScriptAsync(script),done))

    def tick(self,*_):
        try:
            self.clip.clear_if_due()
            if self.waiting:
                self.finish_verification()
            if time.monotonic()>=self.next_check:
                self.check_alerts()
            for task,done in self.tasks.copy():
                if task.IsCompleted:
                    self.tasks.remove((task,done))
                    done(None if task.IsFaulted or task.IsCanceled else json.loads(task.Result))
        except Exception:
            logging.exception('Local desktop event')

    def reply(self,request,value=True,error=None):
        if not self.window.IsDisposed and self.core.Source==ORIGIN:
            response=dict(id=request,value=value,error=error)
            self.core.PostWebMessageAsJson(json.dumps(response,ensure_ascii=False))

    def perform(self,request,action):
        try:
            value = action()
            self.reply(request,True if value is None else value)
        except Exception:
            self.reply(request,error='操作未完成，请检查本机权限、存储空间或文件格式。')

    def export(self,name,text):
        calendar=name.endswith('.ics')
        transfer=name.endswith('.haoyu')
        if transfer:
            if not text.startswith('HAOYU-1\n') or len(text)>21400000 or not text.isascii():
                raise ValueError()
        elif not calendar:
            decode_records(text)
        elif not text.startswith('BEGIN:VCALENDAR'):
            raise ValueError()
        picker=SaveFileDialog()
        try:
            picker.Title='导出续费日历' if calendar else '导出明文备份，请妥善保管'
            picker.Filter='日历文件 (*.ics)|*.ics' if calendar else '号屿备份 (*.json)|*.json'
            picker.DefaultExt='ics' if calendar else 'json'
            if transfer:
                picker.Title='保存加密迁移文件'
                picker.Filter='号屿加密迁移文件 (*.haoyu)|*.haoyu'
                picker.DefaultExt='haoyu'
            picker.FileName=Path(name).name
            if picker.ShowDialog(self.window)!=DialogResult.OK:
                return False
            target=Path(picker.FileName)
            if target.suffix.lower()!='.'+picker.DefaultExt:
                raise ValueError('文件类型无效')
            atomic_write(target,text.encode('utf-8'))
            if transfer:
                self.transfer_folder=target.parent
            return True
        finally:
            picker.Dispose()

    def set_tray(self,enabled):
        if enabled:
            self.tray_setting.touch()
        else:
            self.tray_setting.unlink(missing_ok=True)
        self.tray.Visible=self.in_tray=enabled
        self.check_alerts()

    def receive(self,_,event):
        if event.Source!=ORIGIN or self.core.Source!=ORIGIN:
            return
        request=0
        try:
            obj=json.loads(event.TryGetWebMessageAsString())
            request,action,value=obj['id'],obj['action'],obj['value']
            if type(request)!=int or request<1 or not isinstance(value,str):
                return
            if action=='verify':
                self.verify(request,value,lambda:True)
            elif action=='copy':
                self.verify(request,'复制到剪贴板，30 秒后清除',lambda:self.clip.copy(value))
            elif action=='export':
                file=json.loads(value)
                name,text=file['filename'],file['text']
                def save():
                    return self.export(name,text)
                if name.endswith('.json'):
                    self.verify(request,'导出含昵称、账号 ID、备注和绑定信息的明文备份',save)
                elif name.endswith(('.ics','.haoyu')):
                    self.window.BeginInvoke(Action(lambda:self.perform(request,save)))
                else:
                    raise ValueError()
            elif action=='load':
                self.perform(request,self.vault.read)
            elif action=='locate-transfer' and self.transfer_folder is not None:
                self.perform(request,lambda:os.startfile(self.transfer_folder,'explore'))
            elif action=='write':
                self.perform(request,lambda:self.vault.save(value))
            elif action=='tray-state':
                self.reply(request,self.in_tray)
            elif action=='reminder-time':
                self.perform(request,lambda:self.update_time(value))
            elif action=='tray':
                self.perform(request,lambda:self.set_tray(value=='1'))
            elif action=='alerts':
                self.perform(request,self.check_alerts)
            elif action=='external':
                url=urlsplit(value)
                if url.scheme not in ('https','http') or not url.hostname or url.username or url.password:
                    raise ValueError()
                self.perform(request,lambda:os.startfile(value))
            else:
                raise ValueError()
        except Exception:
            if request:
                self.reply(request,error='无法执行该操作')


def main():
    HOME.mkdir(parents=True,exist_ok=True)
    logging.basicConfig(filename=HOME/'startup.log',level=logging.ERROR,encoding='utf-8')
    Application.EnableVisualStyles()
    Application.SetCompatibleTextRenderingDefault(False)
    import System.Threading as threading
    guard = threading.Mutex(False,'Local\\BindlyPythonDesktop')
    try:
        owned=guard.WaitOne(0)
    except threading.AbandonedMutexException:
        owned=True
    if not owned:
        user=ct.windll.user32
        user.FindWindowW.restype=ct.c_void_p
        h=user.FindWindowW(None,TITLE)
        if h:
            user.ShowWindow(ct.c_void_p(h),9)
            user.SetForegroundWindow(ct.c_void_p(h))
        return
    try:
        app=Desktop()
        Application.Run(app.window)
    except Exception:
        logging.exception('Bindly startup')
        MessageBox.Show('启动失败，请确认整个 Bindly 目录已解压，且 WebView2 可用。','号屿')
    finally:
        guard.ReleaseMutex()
        guard.Dispose()

if __name__=='__main__':
    main()

