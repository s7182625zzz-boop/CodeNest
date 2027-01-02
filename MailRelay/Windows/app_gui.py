#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
多邮箱转发助手 Windows v1.0 - 生产级桌面软件服务与原生 Win32 托盘宿主（纯 Python 标准库）
- 仅绑定 127.0.0.1 + 每次启动生成高熵会话令牌 (X-MF-Token + SameSite=Strict Cookie)
- 严格安全响应头 (CSP script-src 'self', X-Frame-Options DENY, nosniff, no-referrer)
- 静态资源路径穿越防护 + 前端零明文凭据暴露 + Windows DPAPI 静态加密
- Win32 单实例命名互斥锁、窗口前置复用（防重复弹窗）、TaskbarCreated 托盘自愈、WM_POWERBROADCAST 休眠唤醒恢复
- 实时 SSE 状态与日志流 + SQLite WAL 持久化投递队列 + 死信重试 + 规则沙盒 + 健康体检
"""

from __future__ import annotations

import argparse
from collections import deque
import ctypes
from ctypes import wintypes
from datetime import datetime
import http.cookies
import http.server
import json
import logging
import mimetypes
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import threading
import urllib.parse
import webbrowser
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import mail_forwarder as mf
from core.crypto import generate_session_token, verify_token
from core.engine import MonitorManager

UI_DIR = BASE_DIR / "ui"
ICON_PATH = BASE_DIR / "app_icon.ico"
PORT_FILE = BASE_DIR / "gui_port.txt"
TOKEN_FILE = BASE_DIR / "gui_token.txt"
UI_PROFILE_DIR = BASE_DIR / ".ui_profile"
DEFAULT_PORT = 18625

STRICT_CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' data:; "
    "connect-src 'self'; "
    "font-src 'self'; "
    "frame-ancestors 'none'; "
    "base-uri 'none'; "
    "object-src 'none'; "
    "form-action 'self'"
)

PROVIDER_META: List[Dict[str, Any]] = [
    {
        "id": "qq",
        "label": "QQ 邮箱",
        "color": "#1677FF",
        "imap_host": "imap.qq.com",
        "imap_port": 993,
        "auth_type": "password",
        "hint": "网页版 QQ 邮箱 → 设置 → 账号 → 开启 IMAP/SMTP 服务 → 生成 16 位授权码填入密码框。",
    },
    {
        "id": "163",
        "label": "网易 163",
        "color": "#E53935",
        "imap_host": "imap.163.com",
        "imap_port": 993,
        "auth_type": "password",
        "hint": "网页版 163 邮箱 → 设置 → POP3/SMTP/IMAP → 开启 IMAP 并新增授权密码（已自动发送 RFC 2971 ID）。",
    },
    {
        "id": "126",
        "label": "网易 126",
        "color": "#D81B60",
        "imap_host": "imap.126.com",
        "imap_port": 993,
        "auth_type": "password",
        "hint": "网页版 126 邮箱 → 设置 → POP3/SMTP/IMAP → 开启 IMAP 并新增授权密码。",
    },
    {
        "id": "exmail",
        "label": "腾讯企业邮",
        "color": "#00A870",
        "imap_host": "imap.exmail.qq.com",
        "imap_port": 993,
        "auth_type": "password",
        "hint": "腾讯企业邮设置 → 账号安全 → 开启安全登录 → 生成客户端专用密码。",
    },
    {
        "id": "gmail",
        "label": "Gmail",
        "color": "#EA4335",
        "imap_host": "imap.gmail.com",
        "imap_port": 993,
        "auth_type": "password",
        "default_proxy": "system",
        "hint": "Google 账号需先开启「两步验证」，再生成 16 位「应用专用密码」；代理可选「系统代理」或留空（TUN 模式）。",
    },
    {
        "id": "qiye_aliyun",
        "label": "阿里企业邮",
        "color": "#FF6A00",
        "imap_host": "imap.qiye.aliyun.com",
        "imap_port": 993,
        "auth_type": "password",
        "hint": "阿里企业邮网页端 → 设置 → 账户与安全 → 开启 IMAP 并生成第三方客户端密码。",
    },
    {
        "id": "feishu",
        "label": "飞书邮箱",
        "color": "#3370FF",
        "imap_host": "imap.feishu.cn",
        "imap_port": 993,
        "auth_type": "password",
        "hint": "飞书邮箱设置 → 第三方邮箱客户端登录 → 生成专用密码。",
    },
    {
        "id": "aliyun",
        "label": "阿里个人邮",
        "color": "#FA8C16",
        "imap_host": "imap.aliyun.com",
        "imap_port": 993,
        "auth_type": "password",
        "hint": "阿里云个人邮箱设置中开启 IMAP 后使用邮箱密码或专用密码。",
    },
    {
        "id": "outlook",
        "label": "Outlook",
        "color": "#0078D4",
        "imap_host": "outlook.office365.com",
        "imap_port": 993,
        "auth_type": "oauth2_microsoft",
        "hint": "微软已停用普通密码 IMAP：可填写 Azure 客户端 ID 后点下方 OAuth2 授权，或在 Outlook 网页端设自动转发到 QQ/163。",
    },
    {
        "id": "custom",
        "label": "自定义 IMAP",
        "color": "#64748B",
        "imap_host": "",
        "imap_port": 993,
        "auth_type": "password",
        "hint": "手动填写邮箱服务商提供的 IMAP 服务器地址和 SSL 端口（通常为 993）。",
    },
]


# =========================
# 实时日志缓冲（带序号，供 SSE 实时推送）
# =========================

class MemoryLogHandler(logging.Handler):
    def __init__(self, maxlen: int = 500, on_log: Optional[Callable[[], None]] = None) -> None:
        super().__init__()
        self._lock = threading.Lock()
        self._records: Deque[Dict[str, Any]] = deque(maxlen=maxlen)
        self._seq = 0
        self._on_log = on_log

    def set_listener(self, fn: Optional[Callable[[], None]]) -> None:
        self._on_log = fn

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record)
            with self._lock:
                self._seq += 1
                item = {
                    "seq": self._seq,
                    "time": datetime.fromtimestamp(record.created).strftime("%H:%M:%S"),
                    "level": record.levelname,
                    "thread": record.threadName,
                    "message": record.getMessage(),
                    "formatted": msg,
                }
                self._records.append(item)
            if self._on_log:
                try:
                    self._on_log()
                except Exception:
                    pass
        except Exception:
            pass

    def get_logs(self, level: str = "ALL", since_seq: int = 0) -> List[Dict[str, Any]]:
        with self._lock:
            items = [x for x in self._records if x["seq"] > since_seq]
        lv = (level or "ALL").upper()
        if lv == "WARN":
            return [x for x in items if x["level"] in ("WARNING", "ERROR", "CRITICAL")]
        if lv == "INFO":
            return [x for x in items if x["level"] == "INFO"]
        return items

    def export_text(self) -> bytes:
        with self._lock:
            lines = [x["formatted"] for x in self._records]
        return ("\n".join(lines) + "\n").encode("utf-8")

    def clear(self) -> None:
        with self._lock:
            self._records.clear()


# =========================
# 开机自启、桌面快捷方式 & 64位安全剪贴板
# =========================

def _startup_lnk_path() -> Path:
    appdata = os.environ.get("APPDATA", "")
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "MailForwarderBark.lnk"


def _run_hidden_ps(ps_script: str) -> str:
    creationflags = 0x08000000 if os.name == "nt" else 0
    res = subprocess.run(
        ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_script],
        check=True,
        capture_output=True,
        text=True,
        creationflags=creationflags,
    )
    return (res.stdout or "").strip()


def is_autostart_enabled() -> bool:
    try:
        return _startup_lnk_path().exists()
    except Exception:
        return False


def set_autostart(enable: bool) -> bool:
    lnk = _startup_lnk_path()
    if not enable:
        if lnk.exists():
            lnk.unlink()
        return False

    vbs_path = str(BASE_DIR / "启动可视化软件.vbs").replace("'", "''")
    ps_base = str(BASE_DIR).replace("'", "''")
    ps_icon = str(ICON_PATH).replace("'", "''")
    lnk.parent.mkdir(parents=True, exist_ok=True)
    esc_lnk = str(lnk).replace("'", "''")
    ps_script = (
        "$ws = New-Object -ComObject WScript.Shell; "
        f"$s = $ws.CreateShortcut('{esc_lnk}'); "
        "$s.TargetPath = 'wscript.exe'; "
        f"$s.Arguments = '\"{vbs_path}\" --minimized'; "
        f"$s.WorkingDirectory = '{ps_base}'; "
        f"$s.IconLocation = '{ps_icon}'; "
        "$s.Save()"
    )
    _run_hidden_ps(ps_script)
    return True


def create_desktop_shortcut() -> str:
    vbs_path = str(BASE_DIR / "启动可视化软件.vbs").replace("'", "''")
    ps_base = str(BASE_DIR).replace("'", "''")
    ps_icon = str(ICON_PATH).replace("'", "''")
    ps_script = (
        "$desk = [Environment]::GetFolderPath('Desktop'); "
        "$lnk = Join-Path $desk '多邮箱转发助手.lnk'; "
        "$ws = New-Object -ComObject WScript.Shell; "
        "$s = $ws.CreateShortcut($lnk); "
        "$s.TargetPath = 'wscript.exe'; "
        f"$s.Arguments = '\"{vbs_path}\"'; "
        f"$s.WorkingDirectory = '{ps_base}'; "
        f"$s.IconLocation = '{ps_icon}'; "
        "$s.Save(); Write-Output $lnk"
    )
    return _run_hidden_ps(ps_script)


def copy_to_clipboard(text: str) -> bool:
    if os.name != "nt" or not text:
        return False
    try:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        user32.OpenClipboard.argtypes = [wintypes.HWND]
        user32.OpenClipboard.restype = wintypes.BOOL
        user32.EmptyClipboard.argtypes = []
        user32.EmptyClipboard.restype = wintypes.BOOL
        user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
        user32.SetClipboardData.restype = wintypes.HANDLE
        user32.CloseClipboard.argtypes = []
        user32.CloseClipboard.restype = wintypes.BOOL
        kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
        kernel32.GlobalAlloc.restype = wintypes.HANDLE
        kernel32.GlobalLock.argtypes = [wintypes.HANDLE]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes = [wintypes.HANDLE]
        kernel32.GlobalUnlock.restype = wintypes.BOOL
        kernel32.GlobalFree.argtypes = [wintypes.HANDLE]
        kernel32.GlobalFree.restype = wintypes.HANDLE

        data = text.encode("utf-16-le") + b"\x00\x00"
        hmem = kernel32.GlobalAlloc(0x0002, len(data))
        if not hmem:
            return False
        ptr = kernel32.GlobalLock(hmem)
        if not ptr:
            kernel32.GlobalFree(hmem)
            return False
        try:
            ctypes.memmove(ptr, data, len(data))
        finally:
            kernel32.GlobalUnlock(hmem)

        if not user32.OpenClipboard(None):
            kernel32.GlobalFree(hmem)
            return False
        try:
            user32.EmptyClipboard()
            if not user32.SetClipboardData(13, hmem):
                kernel32.GlobalFree(hmem)
                return False
            return True
        finally:
            user32.CloseClipboard()
    except Exception as exc:
        mf.logger.debug("写入系统剪贴板失败: %s", exc)
        return False


# =========================
# 桌面窗口管理（优先前置已有窗口，防重复打开多窗）
# =========================

def focus_existing_app_window() -> bool:
    """若桌面端独立窗口已打开，直接恢复并前置到最上层，避免重复弹窗。"""
    if os.name != "nt":
        return False
    try:
        user32 = ctypes.windll.user32
        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
        user32.EnumWindows.restype = wintypes.BOOL
        user32.IsWindowVisible.argtypes = [wintypes.HWND]
        user32.IsWindowVisible.restype = wintypes.BOOL
        user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        user32.GetWindowTextLengthW.restype = ctypes.c_int
        user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        user32.GetWindowTextW.restype = ctypes.c_int
        user32.IsIconic.argtypes = [wintypes.HWND]
        user32.IsIconic.restype = wintypes.BOOL
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.ShowWindow.restype = wintypes.BOOL
        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        user32.SetForegroundWindow.restype = wintypes.BOOL

        found_hwnd: List[int] = []

        def _enum_cb(hwnd: int, _lparam: int) -> bool:
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value
            if "多邮箱转发助手" in title:
                found_hwnd.append(hwnd)
                return False
            return True

        cb = WNDENUMPROC(_enum_cb)
        user32.EnumWindows(cb, 0)
        if found_hwnd:
            hwnd = found_hwnd[0]
            if user32.IsIconic(hwnd):
                user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            else:
                user32.ShowWindow(hwnd, 5)  # SW_SHOW
            user32.SetForegroundWindow(hwnd)
            return True
    except Exception:
        pass
    return False


def find_app_browser() -> Optional[str]:
    candidates = [
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
    ]
    for p in candidates:
        if p.exists():
            return str(p)
    return shutil.which("msedge") or shutil.which("chrome")


def open_desktop_window(url: str) -> None:
    if focus_existing_app_window():
        return
    browser = find_app_browser()
    if browser:
        UI_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
        cmd = [
            browser,
            f"--app={url}",
            f"--user-data-dir={UI_PROFILE_DIR}",
            "--window-size=1180,790",
            "--no-first-run",
            "--no-default-browser-check",
        ]
        try:
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        except Exception as exc:
            mf.logger.warning("以独立桌面窗口启动失败，回退至默认浏览器: %s", exc)
    webbrowser.open(url)


# =========================
# 原生 Windows 系统托盘（TaskbarCreated 自愈 + WM_POWERBROADCAST 休眠唤醒恢复）
# =========================

class Win32TrayIcon:
    WM_USER = 0x0400
    WM_TRAY = WM_USER + 20
    WM_UPDATE_TIP = WM_USER + 21
    WM_NOTIFY_BALLOON = WM_USER + 22
    WM_DESTROY = 0x0002
    WM_CLOSE = 0x0010
    WM_NULL = 0x0000
    WM_POWERBROADCAST = 0x0218
    PBT_APMRESUMESUSPEND = 0x0007
    PBT_APMRESUMEAUTOMATIC = 0x0012
    WM_LBUTTONUP = 0x0202
    WM_LBUTTONDBLCLK = 0x0203
    WM_RBUTTONUP = 0x0205

    NIM_ADD = 0x00000000
    NIM_MODIFY = 0x00000001
    NIM_DELETE = 0x00000002
    NIF_MESSAGE = 0x00000001
    NIF_ICON = 0x00000002
    NIF_TIP = 0x00000004
    NIF_INFO = 0x00000010
    NIIF_INFO = 0x00000001

    IMAGE_ICON = 1
    LR_LOADFROMFILE = 0x0010
    LR_DEFAULTSIZE = 0x0040
    MF_STRING = 0x0000
    MF_SEPARATOR = 0x0800
    TPM_LEFTALIGN = 0x0000
    TPM_BOTTOMALIGN = 0x0020
    TPM_RETURNCMD = 0x0100

    ID_OPEN = 1001
    ID_POLL_NOW = 1002
    ID_TOGGLE = 1003
    ID_QUIT = 1004
    ID_COPY_OTP = 1005
    ID_RETRY_DL = 1006

    def __init__(self, manager: MonitorManager, on_open: Any, on_quit: Any) -> None:
        self.manager = manager
        self.on_open = on_open
        self.on_quit = on_quit
        self.hwnd: int = 0
        self._thread: Optional[threading.Thread] = None
        self._wndproc_ref: Any = None
        self._nid: Any = None
        self._balloon_lock = threading.Lock()
        self._pending_balloon: Tuple[str, str] = ("", "")

    def start(self) -> None:
        if os.name != "nt":
            return
        self._thread = threading.Thread(target=self._run_loop, name="TrayIcon", daemon=True)
        self._thread.start()

    def refresh_tooltip(self) -> None:
        if os.name != "nt" or not self.hwnd:
            return
        try:
            ctypes.windll.user32.PostMessageW(self.hwnd, self.WM_UPDATE_TIP, 0, 0)
        except Exception:
            pass

    def show_notification(self, title: str, message: str) -> None:
        if os.name != "nt" or not self.hwnd:
            return
        with self._balloon_lock:
            self._pending_balloon = (str(title or "多邮箱转发助手")[:63], str(message or "")[:255])
        try:
            ctypes.windll.user32.PostMessageW(self.hwnd, self.WM_NOTIFY_BALLOON, 0, 0)
        except Exception:
            pass

    def stop(self) -> None:
        if os.name != "nt" or not self.hwnd:
            return
        try:
            ctypes.windll.user32.PostMessageW(self.hwnd, self.WM_CLOSE, 0, 0)
        except Exception:
            pass

    def _run_loop(self) -> None:
        try:
            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
            shell32 = ctypes.windll.shell32

            LRESULT = ctypes.c_ssize_t
            WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

            class WNDCLASSW(ctypes.Structure):
                _fields_ = [
                    ("style", wintypes.UINT),
                    ("lpfnWndProc", WNDPROC),
                    ("cbClsExtra", ctypes.c_int),
                    ("cbWndExtra", ctypes.c_int),
                    ("hInstance", wintypes.HINSTANCE),
                    ("hIcon", wintypes.HICON),
                    ("hCursor", wintypes.HICON),
                    ("hbrBackground", wintypes.HBRUSH),
                    ("lpszMenuName", wintypes.LPCWSTR),
                    ("lpszClassName", wintypes.LPCWSTR),
                ]

            class NOTIFYICONDATAW(ctypes.Structure):
                _fields_ = [
                    ("cbSize", wintypes.DWORD),
                    ("hWnd", wintypes.HWND),
                    ("uID", wintypes.UINT),
                    ("uFlags", wintypes.UINT),
                    ("uCallbackMessage", wintypes.UINT),
                    ("hIcon", wintypes.HICON),
                    ("szTip", wintypes.WCHAR * 128),
                    ("dwState", wintypes.DWORD),
                    ("dwStateMask", wintypes.DWORD),
                    ("szInfo", wintypes.WCHAR * 256),
                    ("uTimeout", wintypes.UINT),
                    ("szInfoTitle", wintypes.WCHAR * 64),
                    ("dwInfoFlags", wintypes.DWORD),
                ]

            user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            user32.DefWindowProcW.restype = LRESULT
            user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
            user32.RegisterWindowMessageW.restype = wintypes.UINT
            user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
            user32.RegisterClassW.restype = wintypes.ATOM
            user32.CreateWindowExW.argtypes = [
                wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
            ]
            user32.CreateWindowExW.restype = wintypes.HWND
            user32.LoadImageW.argtypes = [
                wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT
            ]
            user32.LoadImageW.restype = wintypes.HANDLE
            user32.LoadIconW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR]
            user32.LoadIconW.restype = wintypes.HICON
            shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
            shell32.Shell_NotifyIconW.restype = wintypes.BOOL
            kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
            kernel32.GetModuleHandleW.restype = wintypes.HMODULE

            wm_taskbar_created = user32.RegisterWindowMessageW("TaskbarCreated")

            def show_menu(hwnd: int) -> None:
                hmenu = user32.CreatePopupMenu()
                try:
                    running = self.manager.is_running()
                    latest_otp = self.manager.get_latest_otp()
                    q_counts = self.manager.storage.get_delivery_queue_counts()
                    dl_cnt = q_counts.get("dead_letter", 0)

                    user32.AppendMenuW(hmenu, self.MF_STRING, self.ID_OPEN, "打开主界面")
                    if latest_otp:
                        user32.AppendMenuW(
                            hmenu,
                            self.MF_STRING,
                            self.ID_COPY_OTP,
                            f"复制最新验证码：{latest_otp['code']}",
                        )
                    if dl_cnt > 0:
                        user32.AppendMenuW(
                            hmenu,
                            self.MF_STRING,
                            self.ID_RETRY_DL,
                            f"重试失败投递 ({dl_cnt} 条)",
                        )
                    if running:
                        user32.AppendMenuW(hmenu, self.MF_STRING, self.ID_POLL_NOW, "立即检查新邮件")
                    user32.AppendMenuW(
                        hmenu,
                        self.MF_STRING,
                        self.ID_TOGGLE,
                        "停止邮箱监控" if running else "启动邮箱监控",
                    )
                    user32.AppendMenuW(hmenu, self.MF_SEPARATOR, 0, None)
                    user32.AppendMenuW(hmenu, self.MF_STRING, self.ID_QUIT, "完全退出程序")
                    pt = wintypes.POINT()
                    user32.GetCursorPos(ctypes.byref(pt))
                    user32.SetForegroundWindow(hwnd)
                    cmd = user32.TrackPopupMenu(
                        hmenu,
                        self.TPM_LEFTALIGN | self.TPM_BOTTOMALIGN | self.TPM_RETURNCMD,
                        pt.x,
                        pt.y,
                        0,
                        hwnd,
                        None,
                    )
                    user32.PostMessageW(hwnd, self.WM_NULL, 0, 0)
                    if cmd == self.ID_OPEN:
                        threading.Thread(target=self.on_open, daemon=True).start()
                    elif cmd == self.ID_COPY_OTP and latest_otp:
                        def _do_copy(c: str = latest_otp["code"]) -> None:
                            if copy_to_clipboard(c):
                                self.show_notification("验证码已复制", f"验证码 {c} 已写入剪贴板，可直接 Ctrl+V 粘贴。")
                        threading.Thread(target=_do_copy, daemon=True).start()
                    elif cmd == self.ID_RETRY_DL:
                        threading.Thread(target=self.manager.retry_all_dead_letters, daemon=True).start()
                    elif cmd == self.ID_POLL_NOW:
                        threading.Thread(target=self.manager.trigger_poll_now, daemon=True).start()
                    elif cmd == self.ID_TOGGLE:
                        if self.manager.is_running():
                            threading.Thread(target=self.manager.stop, daemon=True).start()
                        else:
                            threading.Thread(target=self.manager.start, daemon=True).start()
                    elif cmd == self.ID_QUIT:
                        threading.Thread(target=self.on_quit, daemon=True).start()
                finally:
                    user32.DestroyMenu(hmenu)

            def wndproc(hwnd: int, msg: int, wparam: int, lparam: int) -> int:
                if wm_taskbar_created and msg == wm_taskbar_created:
                    # Windows Explorer 重启后自动重新挂载托盘图标
                    if self._nid is not None:
                        self._nid.uFlags = self.NIF_MESSAGE | self.NIF_ICON | self.NIF_TIP
                        self._nid.szTip = self.manager.get_tray_tooltip()[:127]
                        shell32.Shell_NotifyIconW(self.NIM_ADD, ctypes.byref(self._nid))
                    return 0
                if msg == self.WM_POWERBROADCAST:
                    if wparam in (self.PBT_APMRESUMESUSPEND, self.PBT_APMRESUMEAUTOMATIC):
                        threading.Thread(target=self.manager.notify_power_resume, daemon=True).start()
                    return 1
                if msg == self.WM_TRAY:
                    ev = lparam & 0xFFFF
                    if ev in (self.WM_LBUTTONDBLCLK, self.WM_LBUTTONUP):
                        threading.Thread(target=self.on_open, daemon=True).start()
                    elif ev == self.WM_RBUTTONUP:
                        show_menu(hwnd)
                    return 0
                if msg == self.WM_UPDATE_TIP:
                    if self._nid is not None:
                        self._nid.uFlags = self.NIF_TIP
                        self._nid.szTip = self.manager.get_tray_tooltip()[:127]
                        shell32.Shell_NotifyIconW(self.NIM_MODIFY, ctypes.byref(self._nid))
                    return 0
                if msg == self.WM_NOTIFY_BALLOON:
                    if self._nid is not None:
                        with self._balloon_lock:
                            b_title, b_msg = self._pending_balloon
                        self._nid.uFlags = self.NIF_INFO
                        self._nid.szInfoTitle = b_title
                        self._nid.szInfo = b_msg
                        self._nid.dwInfoFlags = self.NIIF_INFO
                        shell32.Shell_NotifyIconW(self.NIM_MODIFY, ctypes.byref(self._nid))
                    return 0
                if msg == self.WM_CLOSE:
                    if self._nid is not None:
                        shell32.Shell_NotifyIconW(self.NIM_DELETE, ctypes.byref(self._nid))
                        self._nid = None
                    user32.DestroyWindow(hwnd)
                    return 0
                if msg == self.WM_DESTROY:
                    user32.PostQuitMessage(0)
                    return 0
                return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

            self._wndproc_ref = WNDPROC(wndproc)
            hinst = kernel32.GetModuleHandleW(None)
            cls_name = f"MailForwarderTrayCls_{os.getpid()}"

            wc = WNDCLASSW()
            wc.lpfnWndProc = self._wndproc_ref
            wc.hInstance = hinst
            wc.lpszClassName = cls_name
            user32.RegisterClassW(ctypes.byref(wc))

            hwnd = user32.CreateWindowExW(0, cls_name, "MailForwarderTray", 0, 0, 0, 0, 0, None, None, hinst, None)
            if not hwnd:
                return
            self.hwnd = hwnd

            hicon = None
            if ICON_PATH.exists():
                hicon = user32.LoadImageW(
                    None, str(ICON_PATH), self.IMAGE_ICON, 0, 0, self.LR_LOADFROMFILE | self.LR_DEFAULTSIZE
                )
            if not hicon:
                hicon = user32.LoadIconW(None, ctypes.cast(32512, wintypes.LPCWSTR))

            nid = NOTIFYICONDATAW()
            nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
            nid.hWnd = hwnd
            nid.uID = 1
            nid.uFlags = self.NIF_MESSAGE | self.NIF_ICON | self.NIF_TIP
            nid.uCallbackMessage = self.WM_TRAY
            nid.hIcon = hicon
            nid.szTip = self.manager.get_tray_tooltip()[:127]
            self._nid = nid
            shell32.Shell_NotifyIconW(self.NIM_ADD, ctypes.byref(nid))

            msg = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception as exc:
            mf.logger.debug("系统托盘初始化跳过: %s", exc)


# =========================
# 安全加固本地 HTTP + SSE 服务器
# =========================

class AppHTTPServer(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        server_address: Any,
        manager: MonitorManager,
        log_handler: MemoryLogHandler,
        open_cb: Any,
        quit_cb: Any,
        *,
        session_token: str,
        notify_cb: Optional[Callable[[str, str], None]] = None,
        ui_dir: Path = UI_DIR,
    ) -> None:
        self.manager = manager
        self.log_handler = log_handler
        self.open_cb = open_cb
        self.quit_cb = quit_cb
        self.notify_cb = notify_cb
        self.session_token = session_token
        self.ui_dir = ui_dir.resolve()
        super().__init__(server_address, AppRequestHandler)


class AppRequestHandler(http.server.BaseHTTPRequestHandler):
    server: AppHTTPServer  # type: ignore[assignment]

    def handle_one_request(self) -> None:
        # Browsers cancel speculative localhost sockets on reload or closing a tab.
        try:
            super().handle_one_request()
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            self.close_connection = True

    def log_message(self, format: str, *args: Any) -> None:
        pass

    def _send_security_headers(self, *, is_html: bool = False) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if is_html:
            self.send_header("Content-Security-Policy", STRICT_CSP)

    def _is_local_request(self) -> bool:
        host = (self.headers.get("Host") or "").split(":")[0].lower()
        if host and host not in ("127.0.0.1", "localhost"):
            return False
        origin = (self.headers.get("Origin") or "").strip()
        if origin:
            o_host = (urllib.parse.urlsplit(origin).hostname or "").lower()
            if o_host not in ("127.0.0.1", "localhost"):
                return False
        sfs = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        if sfs and sfs not in ("same-origin", "same-site", "none"):
            return False
        return True

    def _cookie_token(self) -> str:
        raw = self.headers.get("Cookie") or ""
        if not raw:
            return ""
        c = http.cookies.SimpleCookie()
        try:
            c.load(raw)
        except Exception:
            return ""
        morsel = c.get("mf_session")
        return morsel.value if morsel else ""

    def _is_authorized(self, *, require_header: bool = False) -> bool:
        header_tok = (self.headers.get("X-MF-Token") or "").strip()
        cookie_tok = self._cookie_token().strip()
        expected = self.server.session_token
        if verify_token(header_tok, expected):
            return True
        if not require_header and verify_token(cookie_tok, expected):
            return True
        return False

    def _send_json(self, data: Any, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self._send_security_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(
        self,
        data: bytes,
        content_type: str,
        *,
        status: int = 200,
        filename: str = "",
        is_html: bool = False,
        extra_headers: Optional[List[Tuple[str, str]]] = None,
    ) -> None:
        self.send_response(status)
        self._send_security_headers(is_html=is_html)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        if extra_headers:
            for k, v in extra_headers:
                self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _read_json(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length") or "0")
        if length <= 0:
            return {}
        if length > 4 * 1024 * 1024:
            raise ValueError("请求体超过 4MB 限制")
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def _serve_static_asset(self, rel_path: str) -> None:
        # 严格路径穿越防御
        clean_rel = rel_path.lstrip("/")
        if ".." in clean_rel or "\\" in clean_rel:
            self._send_json({"ok": False, "message": "Forbidden"}, status=403)
            return
        candidate = (self.server.ui_dir / clean_rel).resolve()
        try:
            candidate.relative_to(self.server.ui_dir)
        except ValueError:
            self._send_json({"ok": False, "message": "Forbidden"}, status=403)
            return
        if not candidate.exists() or not candidate.is_file():
            self._send_json({"ok": False, "message": "Not Found"}, status=404)
            return
        ctype, _ = mimetypes.guess_type(str(candidate))
        if candidate.suffix == ".js":
            ctype = "application/javascript; charset=utf-8"
        elif candidate.suffix == ".css":
            ctype = "text/css; charset=utf-8"
        elif not ctype:
            ctype = "application/octet-stream"
        self._send_bytes(candidate.read_bytes(), ctype)

    def do_GET(self) -> None:
        if not self._is_local_request():
            self._send_json({"ok": False, "message": "Forbidden"}, status=403)
            return

        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if path in ("/", "/index.html"):
            html_file = self.server.ui_dir / "index.html"
            if not html_file.exists():
                self._send_json({"ok": False, "message": "缺少 ui/index.html"}, status=404)
                return
            html_text = html_file.read_text(encoding="utf-8")
            html_text = html_text.replace("__MF_SESSION_TOKEN__", self.server.session_token)
            cookie_val = f"mf_session={self.server.session_token}; Path=/; HttpOnly; SameSite=Strict"
            self._send_bytes(
                html_text.encode("utf-8"),
                "text/html; charset=utf-8",
                is_html=True,
                extra_headers=[("Set-Cookie", cookie_val)],
            )
            return

        if path == "/favicon.ico":
            if ICON_PATH.exists():
                self._send_bytes(ICON_PATH.read_bytes(), "image/x-icon")
                return
            self.send_response(204)
            self._send_security_headers()
            self.end_headers()
            return

        if path.startswith(("/styles/", "/js/", "/assets/")):
            self._serve_static_asset(path)
            return

        if path == "/api/ping":
            self._send_json({"ok": True, "app": "mail_forwarder_gui", "version": mf.__version__})
            return

        # 以下所有 API 均强制校验会话令牌（Header 或 SameSite=Strict HttpOnly Cookie）
        if not self._is_authorized(require_header=False):
            self._send_json({"ok": False, "message": "Unauthorized: invalid or missing session token"}, status=403)
            return

        if path == "/api/state":
            self._send_json({"ok": True, "data": self.server.manager.get_state_snapshot()})
            return

        if path == "/api/metrics":
            self._send_json({"ok": True, "data": self.server.manager.get_metrics_snapshot()})
            return

        if path == "/api/diagnostics":
            self._send_json({"ok": True, "data": self.server.manager.get_diagnostics_report()})
            return

        if path == "/api/diagnostics/download":
            report = self.server.manager.get_diagnostics_report()
            body = json.dumps(report, ensure_ascii=False, indent=2).encode("utf-8")
            fname = f"mail_forwarder_diagnostics_{datetime.now().strftime('%Y%m%d_%H%M')}.json"
            self._send_bytes(body, "application/json; charset=utf-8", filename=fname)
            return

        if path == "/api/events":
            try:
                limit = int((qs.get("limit") or ["200"])[0])
                offset = int((qs.get("offset") or ["0"])[0])
            except ValueError:
                self._send_json({"ok": False, "message": "分页参数无效"}, status=400)
                return
            info = {}
            events = self.server.manager.storage.list_events(
                limit=limit, offset=offset, page_info=info,
                keyword=(qs.get("keyword") or [""])[0],
                account=(qs.get("account") or ["ALL"])[0],
                status=(qs.get("status") or ["ALL"])[0],
                code_only=(qs.get("code_only") or ["0"])[0] in ("1", "true"),
            )
            self._send_json({"ok": True, "events": events, **info})
            return

        if path == "/api/events/detail":
            ev_id = (qs.get("id") or [""])[0]
            detail = self.server.manager.get_event_detail(ev_id)
            if not detail:
                self._send_json({"ok": False, "message": "找不到该记录"}, status=404)
                return
            self._send_json({"ok": True, "data": detail})
            return

        if path == "/api/history/export":
            fmt = (qs.get("format") or ["csv"])[0].lower()
            stamp = datetime.now().strftime("%Y%m%d_%H%M")
            if fmt == "json":
                items = self.server.manager.storage.export_events(limit=2000)
                body = json.dumps(items, ensure_ascii=False, indent=2).encode("utf-8")
                self._send_bytes(body, "application/json; charset=utf-8", filename=f"mail_history_{stamp}.json")
            else:
                body = self.server.manager.storage.export_events_csv(limit=2000)
                self._send_bytes(body, "text/csv; charset=utf-8", filename=f"mail_history_{stamp}.csv")
            return

        if path == "/api/stream":
            self.send_response(200)
            self._send_security_headers()
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
            self.server.manager.register_sse_client(+1)
            try:
                ver, _, closed = self.server.manager.wait_for_update(-1, timeout=0.01)
                self.wfile.write(f'data: {{"v":{ver},"kind":"hello"}}\n\n'.encode("utf-8"))
                self.wfile.flush()
                while not closed:
                    next_ver, kind, closed = self.server.manager.wait_for_update(ver, timeout=18.0)
                    if closed:
                        break
                    if next_ver != ver:
                        ver = next_ver
                        payload = json.dumps({"v": ver, "kind": kind}, ensure_ascii=False)
                        self.wfile.write(f"data: {payload}\n\n".encode("utf-8"))
                    else:
                        self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                pass
            finally:
                self.server.manager.register_sse_client(-1)
            return

        if path == "/api/config/export":
            masked = (qs.get("masked") or ["0"])[0] in ("1", "true", "yes")
            cfg = self.server.manager.export_config(masked=masked)
            body = json.dumps(cfg, ensure_ascii=False, indent=2).encode("utf-8")
            fname = f"mail_forwarder_{'masked_' if masked else 'backup_'}{datetime.now().strftime('%Y%m%d_%H%M')}.json"
            self._send_bytes(body, "application/json; charset=utf-8", filename=fname)
            return

        if path == "/api/system-proxy":
            self._send_json({"ok": True, "system_proxy": mf.detect_system_proxy()})
            return

        if path == "/api/logs":
            level = (qs.get("level") or ["ALL"])[0]
            self._send_json({"ok": True, "logs": self.server.log_handler.get_logs(level)})
            return

        if path == "/api/logs/export":
            fname = f"mail_forwarder_logs_{datetime.now().strftime('%Y%m%d_%H%M')}.log"
            self._send_bytes(self.server.log_handler.export_text(), "text/plain; charset=utf-8", filename=fname)
            return

        if path == "/api/outlook/auth-status":
            flow_id = (qs.get("flow_id") or [""])[0]
            self._send_json(self.server.manager.get_outlook_flow_status(flow_id))
            return

        self._send_json({"ok": False, "message": "Not Found"}, status=404)

    def do_POST(self) -> None:
        if not self._is_local_request() or not self._is_authorized(require_header=True):
            # Windows may reset a socket closed with an unread request body. Discard
            # small denied bodies without ever parsing them or waiting indefinitely.
            self.close_connection = True
            try:
                length = int(self.headers.get("Content-Length") or "0")
                if 0 < length <= 65536:
                    self.connection.settimeout(1.0)
                    self.rfile.read(length)
            except (ValueError, OSError):
                pass
            self._send_json({"ok": False, "message": "Forbidden"}, status=403)
            return

        path = urllib.parse.urlsplit(self.path).path
        try:
            body = self._read_json()
        except Exception as exc:
            self._send_json({"ok": False, "message": f"请求数据解析失败: {exc}"}, status=400)
            return

        try:
            if path == "/api/open-window":
                threading.Thread(target=self.server.open_cb, daemon=True).start()
                self._send_json({"ok": True})
                return

            if path == "/api/config/global":
                snap = self.server.manager.update_global(body)
                self._send_json({"ok": True, "message": "全局设置已保存", "data": snap})
                return

            if path == "/api/config/import":
                snap = self.server.manager.import_config(body.get("config") if "config" in body else body)
                self._send_json({"ok": True, "message": "配置已从备份恢复（原配置已自动备份为 config.json.bak）", "data": snap})
                return

            if path == "/api/security/dpapi":
                enable = bool(body.get("enable", True))
                snap = self.server.manager.encrypt_secrets_now(enable=enable)
                msg = "已使用 Windows DPAPI 加密本地全部敏感凭据" if enable else "已切换为明文配置模式（不推荐）"
                self._send_json({"ok": True, "message": msg, "data": snap})
                return

            if path == "/api/desktop-notify/test":
                if self.server.notify_cb:
                    self.server.notify_cb("多邮箱转发助手 · 桌面提醒正常", "收到验证码或重要新邮件时，Windows 右下角会按此样式弹出提醒。")
                    self._send_json({"ok": True, "message": "已发送 Windows 桌面提醒，请留意屏幕右下角"})
                else:
                    self._send_json({"ok": False, "message": "当前环境不支持 Windows 桌面托盘提醒"})
                return

            if path == "/api/accounts/save":
                idx = body.get("index")
                acc_data = body.get("account") or {}
                snap = self.server.manager.save_account(int(idx) if idx is not None else None, acc_data)
                self._send_json({"ok": True, "message": "邮箱配置已保存", "data": snap})
                return

            if path == "/api/accounts/route":
                idx = int(body["index"])
                cids = body.get("channel_ids") or []
                snap = self.server.manager.set_account_route(idx, cids)
                self._send_json({"ok": True, "message": "邮箱分流路由已即时生效（零断线）", "data": snap})
                return

            if path == "/api/accounts/folders":
                idx = body.get("index")
                res = self.server.manager.list_account_folders(
                    body.get("account") or {},
                    index=int(idx) if idx is not None else None,
                )
                self._send_json(res)
                return

            if path == "/api/accounts/toggle":
                idx = int(body["index"])
                enabled = bool(body["enabled"])
                snap = self.server.manager.toggle_account(idx, enabled)
                self._send_json({"ok": True, "data": snap})
                return

            if path == "/api/accounts/delete":
                idx = int(body["index"])
                snap = self.server.manager.delete_account(idx)
                self._send_json({"ok": True, "message": "已删除该邮箱", "data": snap})
                return

            if path == "/api/channels/save":
                idx = body.get("index")
                ch_data = body.get("channel") or {}
                snap = self.server.manager.save_channel(int(idx) if idx is not None else None, ch_data)
                self._send_json({"ok": True, "message": "发送通道已保存", "data": snap})
                return

            if path == "/api/channels/toggle":
                idx = int(body["index"])
                enabled = bool(body["enabled"])
                snap = self.server.manager.toggle_channel(idx, enabled)
                self._send_json({"ok": True, "data": snap})
                return

            if path == "/api/channels/delete":
                idx = int(body["index"])
                snap = self.server.manager.delete_channel(idx)
                self._send_json({"ok": True, "message": "已删除该发送通道", "data": snap})
                return

            if path == "/api/channels/set-default":
                cid = str(body.get("channel_id") or "").strip()
                snap = self.server.manager.set_default_channel(cid)
                self._send_json({"ok": True, "message": "默认发送通道已切换并即时生效（零断线）", "data": snap})
                return

            if path == "/api/channels/test":
                idx = body.get("index")
                res = self.server.manager.test_channel(
                    body.get("channel") or {},
                    index=int(idx) if idx is not None else None,
                )
                self._send_json(res)
                return

            if path == "/api/channels/test-all":
                self._send_json(self.server.manager.test_all_channels())
                return

            if path == "/api/rules/save":
                snap = self.server.manager.save_routing_rules(body.get("rules") or [])
                self._send_json({"ok": True, "message": "智能内容路由规则已保存并即时生效", "data": snap})
                return

            if path == "/api/rules/dry-run":
                res = self.server.manager.dry_run_rules(body)
                self._send_json({"ok": True, "data": res})
                return

            if path == "/api/deliveries/retry":
                did = int(body["delivery_id"])
                self._send_json(self.server.manager.retry_delivery(did))
                return

            if path == "/api/deliveries/retry-all":
                self._send_json(self.server.manager.retry_all_dead_letters())
                return

            if path == "/api/test/account":
                idx = body.get("index")
                res = self.server.manager.test_account(
                    body.get("account") or {},
                    index=int(idx) if idx is not None else None,
                )
                self._send_json(res)
                return

            if path == "/api/test/all":
                self._send_json(self.server.manager.test_all_enabled())
                return

            if path == "/api/test/latest":
                self._send_json(self.server.manager.test_latest_for_account(int(body["index"])))
                return

            if path == "/api/history/resend":
                res = self.server.manager.resend_history_item(
                    str(body.get("id") or ""),
                    channel_id=body.get("channel_id"),
                )
                self._send_json(res)
                return

            if path == "/api/history/clear":
                self.server.manager.clear_history()
                self._send_json({"ok": True, "message": "历史记录已清空", "data": self.server.manager.get_state_snapshot()})
                return

            if path == "/api/outlook/start-auth":
                idx = body.get("index")
                res = self.server.manager.start_outlook_auth(
                    body.get("account") or {},
                    index=int(idx) if idx is not None else None,
                )
                self._send_json(res)
                return

            if path == "/api/monitor/start":
                ok, msg = self.server.manager.start()
                self._send_json({"ok": ok, "message": msg, "data": self.server.manager.get_state_snapshot()})
                return

            if path == "/api/monitor/stop":
                ok, msg = self.server.manager.stop()
                self._send_json({"ok": ok, "message": msg, "data": self.server.manager.get_state_snapshot()})
                return

            if path == "/api/monitor/poll-now":
                acc_idx = body.get("index")
                ok, msg = self.server.manager.trigger_poll_now(int(acc_idx) if acc_idx is not None else None)
                self._send_json({"ok": ok, "message": msg})
                return

            if path == "/api/logs/clear":
                self.server.log_handler.clear()
                self._send_json({"ok": True})
                return

            if path == "/api/autostart":
                enable = bool(body.get("enable"))
                state = set_autostart(enable)
                self._send_json(
                    {
                        "ok": True,
                        "autostart": state,
                        "message": "已开启 Windows 开机自启（静默托盘运行）" if state else "已取消开机自启",
                    }
                )
                return

            if path == "/api/desktop-shortcut":
                lnk = create_desktop_shortcut()
                self._send_json({"ok": True, "message": f"已创建桌面快捷方式：{lnk}"})
                return

            if path == "/api/open-dir":
                target = mf.LOG_DIR if body.get("target") == "logs" else BASE_DIR
                target.mkdir(parents=True, exist_ok=True)
                if os.name == "nt":
                    os.startfile(str(target))
                self._send_json({"ok": True})
                return

            if path == "/api/quit":
                self._send_json({"ok": True, "message": "正在安全退出程序..."})
                threading.Thread(target=self.server.quit_cb, daemon=True).start()
                return

            self._send_json({"ok": False, "message": "Not Found"}, status=404)
        except Exception as exc:
            self._send_json({"ok": False, "message": str(exc)}, status=500)


# =========================
# 单实例命名互斥锁 & 唤醒入口
# =========================

def try_wake_existing_instance(minimized: bool) -> bool:
    if not PORT_FILE.exists():
        return False
    try:
        port = int(PORT_FILE.read_text(encoding="utf-8").strip())
        status, text = mf.http_request_json("GET", f"http://127.0.0.1:{port}/api/ping", timeout=1.5)
        if status == 200 and "mail_forwarder_gui" in text:
            if not minimized:
                tok = TOKEN_FILE.read_text(encoding="utf-8").strip() if TOKEN_FILE.exists() else ""
                hdrs = {"X-MF-Token": tok} if tok else {}
                mf.http_request_json(
                    "POST",
                    f"http://127.0.0.1:{port}/api/open-window",
                    json_body={},
                    headers=hdrs,
                    timeout=2.0,
                )
            return True
    except Exception:
        pass
    return False


def pick_port(preferred: int) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", preferred))
            return preferred
        except OSError:
            s.bind(("127.0.0.1", 0))
            return int(s.getsockname()[1])


def main() -> int:
    mf.setup_console_utf8()
    parser = argparse.ArgumentParser(description="多邮箱转发助手（生产级桌面可视化版）")
    parser.add_argument("--minimized", action="store_true", help="启动后仅驻留系统托盘，不弹出窗口")
    parser.add_argument("--no-browser", action="store_true", help="仅启动服务，不自动打开桌面窗口")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="本地界面服务端口")
    args = parser.parse_args()

    if try_wake_existing_instance(minimized=args.minimized or args.no_browser):
        return 0

    got_mutex, mutex_handle = mf.acquire_single_instance_mutex()
    if not got_mutex:
        try_wake_existing_instance(minimized=args.minimized or args.no_browser)
        return 0

    mf.setup_logging("INFO")
    mem_handler = MemoryLogHandler(maxlen=500)
    mem_handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", datefmt="%H:%M:%S"))
    mf.logger.addHandler(mem_handler)

    tray_holder: List[Win32TrayIcon] = []
    server_holder: List[AppHTTPServer] = []

    def on_status_change() -> None:
        if tray_holder:
            tray_holder[0].refresh_tooltip()

    def on_new_mail(meta: Dict[str, Any]) -> None:
        cfg_now = manager.get_config()
        code = str(meta.get("code") or "").strip()
        copied = False
        if code and bool(cfg_now.get("auto_copy_code", False)):
            copied = copy_to_clipboard(code)
        dn = str(cfg_now.get("desktop_notify", "code")).strip().lower()
        should_notify = (dn == "all") or (dn == "code" and bool(code))
        if should_notify and tray_holder:
            acc = str(meta.get("account") or "邮箱")
            subj = str(meta.get("subject") or "(无主题)")
            if code:
                title = f"[{acc}] 验证码 {code}"
                body = f"{subj}" + ("（已自动复制到剪贴板）" if copied else "")
            else:
                title = f"[{acc}] 新邮件"
                body = f"{subj} · {meta.get('sender') or ''}"
            tray_holder[0].show_notification(title, body)

    manager = MonitorManager(
        mf.DEFAULT_CONFIG_PATH,
        mf.DEFAULT_STATE_PATH,
        db_path=mf.DEFAULT_DB_PATH,
        history_path=BASE_DIR / "history.json",
        token_dir=mf.TOKEN_DIR,
        providers_meta=PROVIDER_META,
        on_status_change=on_status_change,
        on_new_mail=on_new_mail,
        autostart_checker=is_autostart_enabled,
    )
    mem_handler.set_listener(lambda: manager._notify_change("log", refresh_tray=False))

    session_token = generate_session_token(32)
    port = pick_port(args.port)
    url = f"http://127.0.0.1:{port}/"
    PORT_FILE.write_text(str(port), encoding="utf-8")
    TOKEN_FILE.write_text(session_token, encoding="utf-8")

    quit_event = threading.Event()

    def do_open() -> None:
        open_desktop_window(url)

    def do_quit() -> None:
        if quit_event.is_set():
            return
        quit_event.set()
        try:
            manager.shutdown()
        except Exception:
            pass
        if tray_holder:
            tray_holder[0].stop()
        if server_holder:
            try:
                server_holder[0].shutdown()
            except Exception:
                pass
        for fp, expected in ((PORT_FILE, str(port)), (TOKEN_FILE, session_token)):
            try:
                if fp.exists() and fp.read_text(encoding="utf-8").strip() == expected:
                    fp.unlink()
            except Exception:
                pass

    def do_notify(title: str, message: str) -> None:
        if tray_holder:
            tray_holder[0].show_notification(title, message)

    server = AppHTTPServer(
        ("127.0.0.1", port),
        manager,
        mem_handler,
        do_open,
        do_quit,
        session_token=session_token,
        notify_cb=do_notify,
    )
    server_holder.append(server)

    tray = Win32TrayIcon(manager, do_open, do_quit)
    tray_holder.append(tray)
    tray.start()

    cfg = manager.get_config()
    has_channel = any(c.get("enabled", True) for c in mf.ensure_channels_in_config(cfg))
    has_enabled = any(a.get("enabled") for a in cfg.get("accounts", []))
    if has_channel and has_enabled:
        manager.start()

    mf.logger.info("多邮箱转发助手 v%s 桌面服务已就绪: %s", mf.__version__, url)

    if not args.minimized and not args.no_browser:
        threading.Timer(0.25, do_open).start()

    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        do_quit()
        try:
            server.server_close()
        except Exception:
            pass
        if mutex_handle and os.name == "nt":
            try:
                ctypes.windll.kernel32.CloseHandle(mutex_handle)
            except Exception:
                pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
