#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
生产级 IMAP 客户端引擎（纯 Python 标准库）
- 支持 RFC 3501 Modified UTF-7 文件夹名编解码（完美兼容中文文件夹如“已发送/重要邮件”）
- 支持 RFC 2971 IMAP ID（网易 163/126/Yeah）、RFC 2177 IMAP IDLE（正确处理前置 untagged 响应与休眠时钟跳变）
- O(1) 首次初始化基线（UIDNEXT / FETCH * (UID)），避免大邮箱 UID SEARCH ALL 内存爆炸
- 大邮件智能拉取（超过 2MB 自动仅拉取头+文本片段+BODYSTRUCTURE，避免下载 25MB 附件）
- TCP KeepAlive + 断线自动重连 + 微软 Outlook OAuth2（本地令牌经 DPAPI 加密保护）
"""

from __future__ import annotations

import base64
import email
import imaplib
import json
import logging
import re
import select
import socket
import ssl
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.crypto import dpapi_protect, dpapi_unprotect
from core.net import (
    client_tls_context,
    create_proxied_socket,
    enable_tcp_keepalive,
    http_request_json,
    resolve_effective_proxy,
)

logger = logging.getLogger("mail_forwarder")

# 注册 RFC 2971 IMAP ID 命令
if "ID" not in imaplib.Commands:
    imaplib.Commands["ID"] = ("AUTH", "SELECTED")

LARGE_EMAIL_THRESHOLD_BYTES = 2 * 1024 * 1024  # 2 MB
PARTIAL_TEXT_LIMIT_BYTES = 131072  # 128 KB

PROVIDER_PRESETS: Dict[str, Dict[str, Any]] = {
    "qq": {"imap_host": "imap.qq.com", "imap_port": 993, "use_ssl": True, "send_imap_id": False},
    "exmail": {"imap_host": "imap.exmail.qq.com", "imap_port": 993, "use_ssl": True, "send_imap_id": False},
    "163": {"imap_host": "imap.163.com", "imap_port": 993, "use_ssl": True, "send_imap_id": True},
    "126": {"imap_host": "imap.126.com", "imap_port": 993, "use_ssl": True, "send_imap_id": True},
    "yeah": {"imap_host": "imap.yeah.net", "imap_port": 993, "use_ssl": True, "send_imap_id": True},
    "gmail": {"imap_host": "imap.gmail.com", "imap_port": 993, "use_ssl": True, "send_imap_id": False},
    "outlook": {
        "imap_host": "outlook.office365.com",
        "imap_port": 993,
        "use_ssl": True,
        "send_imap_id": False,
        "default_auth_type": "oauth2_microsoft",
    },
    "aliyun": {"imap_host": "imap.aliyun.com", "imap_port": 993, "use_ssl": True, "send_imap_id": False},
    "qiye_aliyun": {"imap_host": "imap.qiye.aliyun.com", "imap_port": 993, "use_ssl": True, "send_imap_id": False},
    "feishu": {"imap_host": "imap.feishu.cn", "imap_port": 993, "use_ssl": True, "send_imap_id": False},
    "sina": {"imap_host": "imap.sina.com", "imap_port": 993, "use_ssl": True, "send_imap_id": False},
    "custom": {"imap_host": "", "imap_port": 993, "use_ssl": True, "send_imap_id": False},
}

DOMAIN_TO_PROVIDER: Dict[str, str] = {
    "qq.com": "qq",
    "foxmail.com": "qq",
    "163.com": "163",
    "126.com": "126",
    "yeah.net": "yeah",
    "gmail.com": "gmail",
    "googlemail.com": "gmail",
    "outlook.com": "outlook",
    "hotmail.com": "outlook",
    "live.com": "outlook",
    "msn.com": "outlook",
    "aliyun.com": "aliyun",
    "sina.com": "sina",
    "sina.cn": "sina",
}


# =========================
# RFC 3501 Modified UTF-7（支持中文/Unicode 邮箱文件夹名）
# =========================

def encode_imap_utf7(name: str) -> str:
    """将 Unicode 文件夹名编码为 IMAP RFC 3501 Modified UTF-7。"""
    if not name:
        return ""
    out: List[str] = []
    non_ascii_buf: List[str] = []

    def _flush() -> None:
        if not non_ascii_buf:
            return
        raw = "".join(non_ascii_buf).encode("utf-16-be")
        b64 = base64.b64encode(raw).decode("ascii").rstrip("=").replace("/", ",")
        out.append(f"&{b64}-")
        non_ascii_buf.clear()

    for ch in name:
        code = ord(ch)
        if 0x20 <= code <= 0x7E:
            _flush()
            if ch == "&":
                out.append("&-")
            else:
                out.append(ch)
        else:
            non_ascii_buf.append(ch)
    _flush()
    return "".join(out)


def decode_imap_utf7(encoded: str) -> str:
    """将 IMAP RFC 3501 Modified UTF-7 解码回可读 Unicode 文件夹名。"""
    if not encoded or "&" not in encoded:
        return encoded
    out: List[str] = []
    i = 0
    n = len(encoded)
    while i < n:
        ch = encoded[i]
        if ch != "&":
            out.append(ch)
            i += 1
            continue
        end = encoded.find("-", i + 1)
        if end == -1:
            out.append(encoded[i:])
            break
        if end == i + 1:
            out.append("&")
            i = end + 1
            continue
        b64 = encoded[i + 1:end].replace(",", "/")
        pad = (-len(b64)) % 4
        try:
            raw = base64.b64decode(b64 + ("=" * pad))
            out.append(raw.decode("utf-16-be", errors="replace"))
        except Exception:
            out.append(encoded[i:end + 1])
        i = end + 1
    return "".join(out)


# =========================
# 代理增强型 IMAP 连接类
# =========================

class ProxyIMAP4_SSL(imaplib.IMAP4_SSL):
    def __init__(
        self,
        host: str = "",
        port: int = imaplib.IMAP4_SSL_PORT,
        *,
        ssl_context: Optional[ssl.SSLContext] = None,
        timeout: Optional[float] = 30.0,
        proxy: str = "",
    ):
        self._proxy = resolve_effective_proxy(proxy)
        super().__init__(host=host, port=port, ssl_context=ssl_context, timeout=timeout)

    def _create_socket(self, timeout: Optional[float]) -> socket.socket:
        if not self._proxy:
            sock = super()._create_socket(timeout)
            enable_tcp_keepalive(sock)
            return sock
        raw_sock = create_proxied_socket(self.host, self.port, self._proxy, timeout=timeout)
        return self.ssl_context.wrap_socket(raw_sock, server_hostname=self.host)


class ProxyIMAP4(imaplib.IMAP4):
    def __init__(
        self,
        host: str = "",
        port: int = imaplib.IMAP4_PORT,
        timeout: Optional[float] = 30.0,
        proxy: str = "",
    ):
        self._proxy = resolve_effective_proxy(proxy)
        super().__init__(host=host, port=port, timeout=timeout)

    def _create_socket(self, timeout: Optional[float]) -> socket.socket:
        if not self._proxy:
            sock = super()._create_socket(timeout)
            enable_tcp_keepalive(sock)
            return sock
        return create_proxied_socket(self.host, self.port, self._proxy, timeout=timeout)


# =========================
# 微软 Outlook OAuth2 令牌管理（支持 DPAPI 静态保护）
# =========================

def token_path_for(token_dir: Path, account_key: str) -> Path:
    token_dir.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", account_key).strip("_") or "outlook"
    return token_dir / f"{safe}.json"


def save_oauth_token_file(tpath: Path, data: Dict[str, Any]) -> None:
    protected = dict(data)
    for k in ("access_token", "refresh_token"):
        if isinstance(protected.get(k), str) and protected[k]:
            protected[k] = dpapi_protect(protected[k])
    tmp = tpath.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(protected, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(tpath)


def load_oauth_token_file(tpath: Path) -> Dict[str, Any]:
    data = json.loads(tpath.read_text(encoding="utf-8"))
    for k in ("access_token", "refresh_token"):
        if isinstance(data.get(k), str) and data[k]:
            data[k] = dpapi_unprotect(data[k])
    return data


def microsoft_device_code_auth(account: Dict[str, Any], token_dir: Path, proxy: str = "") -> Dict[str, Any]:
    client_id = (account.get("oauth2_client_id") or "").strip()
    if not client_id:
        raise ValueError(
            "Outlook OAuth2 模式需要在该账号配置中填写 oauth2_client_id（Azure 应用程序客户端 ID）。\n"
            "如果不想申请 Azure 客户端 ID，更简单的方法是在 Outlook 网页端设置“自动转发”到你的 QQ/163 邮箱。"
        )
    tenant = (account.get("oauth2_tenant") or "consumers").strip()
    scope = "offline_access https://outlook.office.com/IMAP.AccessAsUser.All"
    dc_url = f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/devicecode"
    status, text = http_request_json(
        "POST",
        dc_url,
        form_body={"client_id": client_id, "scope": scope},
        proxy=proxy,
        timeout=20.0,
    )
    if status != 200:
        raise RuntimeError(f"获取微软设备登录码失败 (HTTP {status}): {text}")

    dc = json.loads(text)
    print("\n================ Outlook OAuth2 授权 ================")
    print(dc.get("message") or f"请打开 {dc.get('verification_uri')} 并输入代码: {dc.get('user_code')}")
    print("=====================================================\n")

    token_url = f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"
    interval = int(dc.get("interval", 5))
    expires_at = time.time() + int(dc.get("expires_in", 900))
    device_code = dc["device_code"]

    while time.time() < expires_at:
        time.sleep(interval)
        st, body = http_request_json(
            "POST",
            token_url,
            form_body={
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "client_id": client_id,
                "device_code": device_code,
            },
            proxy=proxy,
            timeout=20.0,
        )
        data = json.loads(body) if body else {}
        if st == 200 and "access_token" in data:
            data["expires_at"] = time.time() + int(data.get("expires_in", 3600)) - 120
            tpath = token_path_for(token_dir, account["email"])
            save_oauth_token_file(tpath, data)
            print(f"[成功] Outlook 授权已完成，令牌已安全保存至: {tpath}")
            return data
        err = data.get("error")
        if err == "authorization_pending":
            continue
        if err == "slow_down":
            interval += 5
            continue
        raise RuntimeError(f"Outlook 授权失败: {data.get('error_description') or body}")
    raise TimeoutError("Outlook 设备码已过期，请重新运行授权命令")


def get_microsoft_access_token(account: Dict[str, Any], token_dir: Path, proxy: str = "") -> str:
    tpath = token_path_for(token_dir, account["email"])
    if not tpath.exists():
        raise RuntimeError(
            f"账号 [{account['name']}] 尚未完成 Outlook OAuth2 授权，请先在界面点击「浏览器授权」或运行 CLI --auth-outlook。"
        )
    data = load_oauth_token_file(tpath)
    if data.get("access_token") and time.time() < float(data.get("expires_at", 0)):
        return data["access_token"]

    refresh_token = data.get("refresh_token")
    client_id = (account.get("oauth2_client_id") or "").strip()
    if not refresh_token or not client_id:
        raise RuntimeError(f"账号 [{account['name']}] 令牌已失效且缺少 refresh_token/client_id，请重新授权")

    tenant = (account.get("oauth2_tenant") or "consumers").strip()
    token_url = f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"
    status, body = http_request_json(
        "POST",
        token_url,
        form_body={
            "client_id": client_id,
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "scope": "offline_access https://outlook.office.com/IMAP.AccessAsUser.All",
        },
        proxy=proxy,
        timeout=20.0,
    )
    if status != 200:
        raise RuntimeError(f"刷新 Outlook 令牌失败 (HTTP {status}): {body}")
    new_data = json.loads(body)
    if "refresh_token" not in new_data:
        new_data["refresh_token"] = refresh_token
    new_data["expires_at"] = time.time() + int(new_data.get("expires_in", 3600)) - 120
    save_oauth_token_file(tpath, new_data)
    return new_data["access_token"]


# =========================
# IMAP 连接、文件夹枚举、O(1) 基线与大邮件优化拉取
# =========================

def connect_imap(acc: Dict[str, Any], token_dir: Path, timeout: float = 30.0) -> imaplib.IMAP4:
    if not acc["imap_host"]:
        raise ValueError(f"账号 [{acc['name']}] 未配置 imap_host，请检查邮箱类型或手动填写服务器地址")

    if acc["use_ssl"]:
        ctx = client_tls_context()
        conn: imaplib.IMAP4 = ProxyIMAP4_SSL(
            host=acc["imap_host"],
            port=acc["imap_port"],
            ssl_context=ctx,
            timeout=timeout,
            proxy=acc["proxy"],
        )
    else:
        conn = ProxyIMAP4(
            host=acc["imap_host"],
            port=acc["imap_port"],
            timeout=timeout,
            proxy=acc["proxy"],
        )

    try:
        if acc["auth_type"] == "oauth2_microsoft":
            access_token = get_microsoft_access_token(acc, token_dir, proxy=acc["proxy"])
            auth_str = f"user={acc['username']}\x01auth=Bearer {access_token}\x01\x01".encode("utf-8")
            typ, resp = conn.authenticate("XOAUTH2", lambda _: auth_str)
            if typ != "OK":
                raise imaplib.IMAP4.error(f"XOAUTH2 登录失败: {resp}")
        else:
            pwd = acc["password"]
            if acc["provider"] == "gmail":
                pwd = pwd.replace(" ", "")
            if not acc["username"] or not pwd:
                raise ValueError(f"账号 [{acc['name']}] 缺少邮箱地址或授权码/密码")
            conn.login(acc["username"], pwd)

        if acc.get("send_imap_id"):
            try:
                conn._simple_command(
                    "ID",
                    '("name" "MailForwarder" "version" "1.0.0" "vendor" "local" "support-email" "support@local")',
                )
            except Exception as exc:
                logger.debug("[%s] 发送 IMAP ID 命令跳过: %s", acc["name"], exc)

        return conn
    except Exception:
        try:
            conn.logout()
        except Exception:
            pass
        raise


def _quote_imap_mailbox(folder: str) -> str:
    raw = folder.strip()
    if raw.startswith('"') and raw.endswith('"'):
        raw = raw[1:-1]
    encoded = encode_imap_utf7(raw)
    escaped = encoded.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def select_folder(conn: imaplib.IMAP4, folder: str, readonly: bool = True) -> Tuple[str, Optional[int], int]:
    """选择文件夹（自动编码中文文件夹名），返回 (uidvalidity, uidnext, exists_count)。"""
    quoted = _quote_imap_mailbox(folder)
    typ, data = conn.select(quoted, readonly=readonly)
    if typ != "OK":
        raise RuntimeError(f"无法打开文件夹 {folder}: {data}")

    exists_count = 0
    try:
        if data and data[0]:
            exists_count = int(data[0].decode("ascii", errors="ignore").strip())
    except Exception:
        pass

    uidvalidity = ""
    try:
        _, uv_resp = conn.response("UIDVALIDITY")
        if uv_resp and uv_resp[0]:
            uidvalidity = uv_resp[0].decode("ascii", errors="ignore").strip()
    except Exception:
        pass

    uidnext: Optional[int] = None
    try:
        _, un_resp = conn.response("UIDNEXT")
        if un_resp and un_resp[0]:
            val = un_resp[0].decode("ascii", errors="ignore").strip()
            if val.isdigit():
                uidnext = int(val)
    except Exception:
        pass

    return uidvalidity, uidnext, exists_count


_LIST_LINE_RE = re.compile(r'^\((?P<flags>[^)]*)\)\s+(?:"(?P<delim>[^"]*)"|NIL)\s+(?P<name>.+)$')


def list_folders(conn: imaplib.IMAP4) -> List[Dict[str, Any]]:
    """枚举邮箱服务器所有可读文件夹（自动解码 Modified UTF-7 中文名）。"""
    typ, data = conn.list()
    if typ != "OK" or not data:
        return []
    folders: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for item in data:
        raw_line = item[0] if isinstance(item, tuple) else item
        if not isinstance(raw_line, bytes):
            continue
        text = raw_line.decode("ascii", errors="replace").strip()
        m = _LIST_LINE_RE.match(text)
        if not m:
            continue
        flags = m.group("flags") or ""
        if "\\noselect" in flags.lower():
            continue
        raw_name = m.group("name").strip()
        if raw_name.startswith('"') and raw_name.endswith('"'):
            raw_name = raw_name[1:-1].replace('\\"', '"').replace("\\\\", "\\")
        decoded = decode_imap_utf7(raw_name)
        if decoded and decoded not in seen:
            seen.add(decoded)
            folders.append({"name": decoded, "raw": raw_name, "flags": flags})
    # 确保 INBOX 排在最前面
    folders.sort(key=lambda f: (0 if f["name"].upper() == "INBOX" else 1, f["name"].lower()))
    return folders


def get_baseline_uid_o1(conn: imaplib.IMAP4, uidnext: Optional[int], exists_count: int) -> int:
    """O(1) 获取文件夹当前最新 UID（避免对十万封邮箱执行 UID SEARCH ALL）。"""
    if exists_count == 0:
        return max(0, (uidnext - 1) if uidnext and uidnext > 0 else 0)
    # 1) 优先通过 FETCH * (UID) 获取最后一封邮件的精确 UID（O(1) 且不依赖 UIDNEXT 是否虚高）
    try:
        typ, data = conn.fetch("*", "(UID)")
        if typ == "OK" and data:
            for item in data:
                line = item[0] if isinstance(item, tuple) else item
                if isinstance(line, bytes):
                    m = re.search(rb"UID\s+(\d+)", line, re.IGNORECASE)
                    if m:
                        return int(m.group(1))
    except Exception:
        pass
    # 2) 回退到 SELECT 返回的 UIDNEXT - 1
    if uidnext is not None and uidnext > 0:
        return uidnext - 1
    # 3) 最终回退 UID SEARCH ALL
    uids = search_uids(conn, "ALL")
    return uids[-1] if uids else 0


def search_uids(conn: imaplib.IMAP4, criteria: str) -> List[int]:
    typ, data = conn.uid("SEARCH", None, criteria)
    if typ != "OK":
        raise IOError("IMAP SEARCH 未成功，保留上次收信进度")
    if not data or not data[0]:
        return []
    raw = data[0].decode("ascii").strip()
    if not raw:
        return []
    if not all(token.isdigit() and int(token) > 0 for token in raw.split()):
        raise IOError("IMAP SEARCH 返回了无效 UID")
    uids = [int(tok) for tok in raw.split()]
    uids.sort()
    return uids


def get_latest_uid_o1(conn: imaplib.IMAP4, exists_count: int) -> Optional[int]:
    """O(1) 获取文件夹最新 1 封邮件的 UID（用于“推最新 1 封”测试）。"""
    if exists_count <= 0:
        return None
    try:
        typ, data = conn.fetch("*", "(UID)")
        if typ == "OK" and data:
            for item in data:
                line = item[0] if isinstance(item, tuple) else item
                if isinstance(line, bytes):
                    m = re.search(rb"UID\s+(\d+)", line, re.IGNORECASE)
                    if m:
                        return int(m.group(1))
    except Exception:
        pass
    uids = search_uids(conn, "ALL")
    return uids[-1] if uids else None


def _fetch_rfc822_size(conn: imaplib.IMAP4, uid: int) -> int:
    try:
        typ, data = conn.uid("FETCH", str(uid), "(RFC822.SIZE)")
        if typ == "OK" and data:
            for item in data:
                line = item[0] if isinstance(item, tuple) else item
                if isinstance(line, bytes):
                    m = re.search(rb"RFC822\.SIZE\s+(\d+)", line, re.IGNORECASE)
                    if m:
                        return int(m.group(1))
    except Exception:
        pass
    return 0


def _extract_bodystructure_filenames(bs_text: str) -> List[str]:
    names: List[str] = []
    for m in re.finditer(r'"(?:filename|name)"\s+"([^"]+)"', bs_text, re.IGNORECASE):
        raw = m.group(1).strip()
        if raw and raw not in names:
            names.append(raw)
    return names


def _batch_fetch(conn, ids, fields):
    try:
        typ, rows = conn.uid("FETCH", ",".join(map(str, ids)), fields)
    except imaplib.IMAP4.abort:
        raise
    except imaplib.IMAP4.error:
        return []
    return rows if typ == "OK" and isinstance(rows, (list, tuple)) else []


def prefetch_small_messages(conn, ids):
    """Read-only optimization. Unknown sizes, missing parts and large mail use the single-UID path."""
    if len(ids) < 2:
        return {}
    sizes = {}
    wanted = set(ids)
    for line in _batch_fetch(conn, ids, "(UID RFC822.SIZE)"):
        if not isinstance(line, bytes):
            continue
        uid = re.search(rb"\bUID\s+(\d+)\b", line, re.I)
        size = re.search(rb"\bRFC822\.SIZE\s+(\d+)\b", line, re.I)
        if uid and size and int(uid[1]) in wanted:
            sizes[int(uid[1])] = int(size[1])
    budget = 4 * 1024 * 1024
    selected = {}
    for uid in ids:
        n = sizes.get(uid, 0)
        if 0 < n <= min(budget, LARGE_EMAIL_THRESHOLD_BYTES):
            selected[uid] = n
            budget -= n
    if len(selected) < 2:
        return {}
    rows = _batch_fetch(conn, selected, "(UID BODY.PEEK[])")
    return _validated_literals(rows, selected)


def fetch_recent_window(conn, last_uid, uidnext, limit):
    """Probe only a bounded, contiguous UID interval. Any hole triggers normal SEARCH."""
    if not uidnext or not 0 < uidnext - last_uid - 1 <= min(48, limit):
        return {}
    ids = range(last_uid+1, uidnext)
    rows = _batch_fetch(conn, ids, "(UID RFC822.SIZE BODY.PEEK[]<0.65536>)")
    found = _validated_literals(rows, dict.fromkeys(ids))
    return found if len(found) == len(ids) else {}


def _validated_literals(rows, selected):
    result = {}
    for index, item in enumerate(rows):
        if not isinstance(item, tuple) or len(item) != 2:
            continue
        header, raw = item
        if not isinstance(header, bytes) or not isinstance(raw, bytes):
            continue
        literal = re.search(rb"\bBODY\[\](?:<0>)?\s+\{(\d+)\}\s*$", header, re.I)
        if not literal or int(literal[1]) != len(raw):
            continue
        # imaplib splits a literal and its closing line. UID can follow the literal.
        trailer = rows[index+1] if index+1 < len(rows) else None
        if not isinstance(trailer, bytes) or b"(" in trailer or not trailer.rstrip().endswith(b")"):
            continue
        found = re.findall(rb"\bUID\s+(\d+)\b", header+b" "+trailer, re.I)
        if len(found) != 1:
            continue
        uid = int(found[0])
        if uid not in selected:
            continue
        expected = selected[uid]
        if expected is None:
            size = re.search(rb"\bRFC822\.SIZE\s+(\d+)\b", header+b" "+trailer, re.I)
            if not size or int(size[1]) > 65536:
                continue
            expected = int(size[1])
        if raw and len(raw) == expected:
            result[uid] = raw
    return result


def fetch_raw_email(
    conn: imaplib.IMAP4,
    uid: int,
    mark_as_read: bool = False,
    large_threshold: int = LARGE_EMAIL_THRESHOLD_BYTES,
) -> Optional[bytes]:
    """智能拉取邮件：常规邮件拉取完整 RFC822；超大邮件（>2MB）仅拉取头+文本前缀，避免下载数十 MB 附件。"""
    size = _fetch_rfc822_size(conn, uid)
    if size > large_threshold:
        logger.info("检测到超大邮件 UID=%d (%.1f MB)，启用轻量头部+正文前缀拉取模式", uid, size / (1024 * 1024))
        hdr_item = "BODY[HEADER]" if mark_as_read else "BODY.PEEK[HEADER]"
        txt_item = f"BODY[TEXT]<0.{PARTIAL_TEXT_LIMIT_BYTES}>" if mark_as_read else f"BODY.PEEK[TEXT]<0.{PARTIAL_TEXT_LIMIT_BYTES}>"
        typ, data = conn.uid("FETCH", str(uid), f"({hdr_item} {txt_item} BODYSTRUCTURE)")
        if typ == "OK" and data:
            hdr_bytes = b""
            txt_bytes = b""
            bs_text = ""
            for item in data:
                if isinstance(item, tuple) and len(item) >= 2 and isinstance(item[1], (bytes, bytearray)):
                    tag_line = item[0].decode("latin1", errors="ignore").upper()
                    if "HEADER" in tag_line and not hdr_bytes:
                        hdr_bytes = bytes(item[1])
                    elif "TEXT" in tag_line and not txt_bytes:
                        txt_bytes = bytes(item[1])
                    if "BODYSTRUCTURE" in tag_line:
                        bs_text += " " + tag_line
                elif isinstance(item, bytes):
                    s = item.decode("latin1", errors="ignore")
                    if "BODYSTRUCTURE" in s.upper():
                        bs_text += " " + s
            if hdr_bytes:
                extra_att = _extract_bodystructure_filenames(bs_text)
                if extra_att:
                    hint_hdr = f"X-MF-Large-Attachments: {', '.join(extra_att)}\r\n".encode("utf-8", errors="ignore")
                    hdr_bytes = hint_hdr + hdr_bytes
                return hdr_bytes + b"\r\n" + txt_bytes

        # A failed partial fetch must not silently download a huge attachment.
        raise IOError(f"大邮件 UID={uid} 分段拉取失败，请检查服务器响应")

    fetch_item = "(BODY[])" if mark_as_read else "(BODY.PEEK[])"
    typ, data = conn.uid("FETCH", str(uid), fetch_item)
    if typ != "OK" or not data:
        return None
    for item in data:
        if isinstance(item, tuple) and len(item) >= 2 and isinstance(item[1], (bytes, bytearray)):
            return bytes(item[1])
    return None


def friendly_hint(acc: Dict[str, Any], err: Exception) -> str:
    msg = str(err).lower()
    if "unsafe login" in msg:
        return "提示：网易 163/126 邮箱要求在网页端开启 IMAP 服务并使用 16 位授权码。"
    if "authentication failed" in msg or "login failed" in msg or "invalid credentials" in msg or "authorize" in msg:
        if acc["provider"] in ("qq", "exmail", "163", "126", "yeah"):
            return "提示：QQ/163/126 邮箱的密码框必须填【客户端授权码】（不是网页登录密码），且需先在网页端开启 IMAP 服务。"
        if acc["provider"] == "gmail":
            return "提示：Gmail 必须开启“两步验证”后生成 16 位【应用专用密码】填入密码框。"
        if acc["provider"] == "outlook":
            return "提示：微软已关闭个人 Outlook 密码登录 IMAP，请使用 OAuth2 浏览器授权或在网页端设置自动转发。"
    if "timed out" in msg or "10060" in msg or "10061" in msg or "getaddrinfo" in msg:
        if acc["provider"] in ("gmail", "outlook"):
            return "提示：连接超时或无法连接。请在代理设置中选择「系统代理」或填好代理地址，并确认代理软件已开启。"
        return "提示：网络连接失败，请检查网络、代理地址或 IMAP 服务器/端口是否正确。"
    return ""


class PersistentIMAPSession:
    """复用单邮箱 IMAP 长连接，支持 RFC 2177 IDLE 实时推送、休眠恢复感知、NOOP 探活与断线自动重连。"""

    def __init__(self, acc: Dict[str, Any], token_dir: Path, max_age_seconds: int = 1500) -> None:
        self.acc = acc
        self.token_dir = token_dir
        self.max_age_seconds = max_age_seconds
        self.conn: Optional[imaplib.IMAP4] = None
        self.connected_at: float = 0.0
        self._idle_supported: Optional[bool] = None

    def ensure_connected(self) -> imaplib.IMAP4:
        now = time.time()
        if self.conn is not None:
            if now - self.connected_at >= self.max_age_seconds:
                self.close()
            else:
                try:
                    typ, _ = self.conn.noop()
                    if typ == "OK":
                        return self.conn
                except Exception:
                    pass
                self.close()

        self.conn = connect_imap(self.acc, self.token_dir)
        self.connected_at = now
        self._idle_supported = None
        return self.conn

    def supports_idle(self) -> bool:
        if self._idle_supported is not None:
            return self._idle_supported
        if self.conn is None:
            return False
        try:
            caps = getattr(self.conn, "capabilities", ()) or ()
            if not caps:
                typ, data = self.conn.capability()
                if typ == "OK" and data and data[0]:
                    raw_caps = data[0].decode("ascii", errors="ignore").upper().split()
                    self._idle_supported = "IDLE" in raw_caps
                    return self._idle_supported
            upper_caps = {
                (c.decode("ascii", errors="ignore") if isinstance(c, bytes) else str(c)).upper()
                for c in caps
            }
            self._idle_supported = "IDLE" in upper_caps
        except Exception:
            self._idle_supported = False
        return bool(self._idle_supported)

    def idle_wait(
        self,
        stop_ev: threading.Event,
        wake_ev: threading.Event,
        max_seconds: int = 120,
    ) -> str:
        """进入 RFC 2177 IMAP IDLE 实时等待；返回 'exists'/'wake'/'stop'/'timeout'/'sleep_resume'/'unsupported'。"""
        if self.conn is None or not self.supports_idle():
            return "unsupported"
        conn = self.conn
        sock = conn.sock
        if sock is None:
            return "unsupported"

        old_timeout = sock.gettimeout()
        tag = conn._new_tag()
        reason = "timeout"
        in_idle = False
        saw_exists_before_cont = False
        try:
            sock.settimeout(8.0)
            sock.sendall(tag + b" IDLE\r\n")

            # RFC 2177: 服务器可能在 '+' 续行前先发送 untagged '* ...' 行，必须循环吸收直到 '+' 或 tagged 应答
            cont_deadline = time.monotonic() + 8.0
            while time.monotonic() < cont_deadline:
                line = conn.readline()
                if not line:
                    raise ConnectionError("IMAP IDLE 握手期间连接关闭")
                if line.startswith(b"+"):
                    in_idle = True
                    break
                if line.startswith(tag):
                    self._idle_supported = False
                    return "unsupported"
                upper = line.upper()
                if b" EXISTS" in upper or b" RECENT" in upper:
                    saw_exists_before_cont = True
                elif b"* BYE" in upper:
                    raise ConnectionError("IMAP 服务器主动断开 IDLE")

            if not in_idle:
                self.close()
                return "unsupported"

            if saw_exists_before_cont:
                return "exists"

            deadline = time.monotonic() + max(20, max_seconds)
            last_wall = time.time()
            last_mono = time.monotonic()

            while not stop_ev.is_set() and not wake_ev.is_set():
                now_wall = time.time()
                now_mono = time.monotonic()
                # 检测 Windows 休眠/唤醒导致的系统墙钟跳变（TCP socket 往往已半开失效）
                wall_drift = abs((now_wall - last_wall) - (now_mono - last_mono))
                if wall_drift > 20.0:
                    logger.info("[%s] 检测到系统休眠唤醒（时钟漂移 %.0fs），主动重建 IMAP 长连接", self.acc["name"], wall_drift)
                    self.close()
                    return "sleep_resume"
                last_wall, last_mono = now_wall, now_mono

                rem = deadline - now_mono
                if rem <= 0:
                    reason = "timeout"
                    break
                has_pending = hasattr(sock, "pending") and sock.pending() > 0
                if not has_pending:
                    rlist, _, _ = select.select([sock], [], [], min(0.5, rem))
                    if not rlist:
                        continue
                line = conn.readline()
                if not line:
                    raise ConnectionError("IMAP IDLE 连接被远端关闭")
                upper = line.upper()
                if b" EXISTS" in upper or b" RECENT" in upper:
                    reason = "exists"
                    break
                if b"* BYE" in upper:
                    raise ConnectionError("IMAP 服务器主动断开 IDLE")

            if stop_ev.is_set():
                reason = "stop"
            elif wake_ev.is_set():
                reason = "wake"
        finally:
            if in_idle and self.conn is not None and self.conn.sock is not None:
                try:
                    self.conn.sock.settimeout(6.0)
                    self.conn.sock.sendall(b"DONE\r\n")
                    done_deadline = time.monotonic() + 6.0
                    while time.monotonic() < done_deadline:
                        line = self.conn.readline()
                        if not line:
                            self.close()
                            break
                        if line.startswith(tag):
                            break
                except Exception:
                    self.close()
            if self.conn is not None and self.conn.sock is not None:
                try:
                    self.conn.sock.settimeout(old_timeout)
                except Exception:
                    pass
        return reason

    def close(self) -> None:
        if self.conn is not None:
            try:
                self.conn.logout()
            except Exception:
                try:
                    self.conn.shutdown()
                except Exception:
                    pass
            self.conn = None
            self.connected_at = 0.0
            self._idle_supported = None
