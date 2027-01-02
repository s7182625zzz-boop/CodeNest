#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
网络与代理基础设施（纯 Python 标准库）
- HTTP CONNECT / SOCKS5h（远端 DNS）代理隧道
- TCP SO_KEEPALIVE + Windows SIO_KEEPALIVE_VALS 半开连接检测
- 系统代理自动探测与优先级解析（direct / system / explicit）
- 轻量 HTTP/HTTPS JSON 客户端（携带延迟统计、响应头与 429 Retry-After 解析）
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
import http.client
import json
import os
import socket
import ssl
import struct
import time
import threading
import urllib.parse
import urllib.request
from typing import Any, Dict, Optional, Tuple


_context_lock = threading.Lock()
_client_context = None
_refresh_at = 0.0


def client_tls_context() -> ssl.SSLContext:
    """Shared immutable defaults. Each socket still negotiates and checks its own host."""
    global _client_context, _refresh_at
    with _context_lock:
        if _client_context is None or time.monotonic() >= _refresh_at:
            _client_context = ssl.create_default_context()
            _refresh_at = time.monotonic() + 60
        return _client_context


@dataclass
class HTTPResult:
    status: int
    text: str
    headers: Dict[str, str]
    latency_ms: int
    retry_after: Optional[float] = None


def enable_tcp_keepalive(
    sock: socket.socket,
    *,
    idle_ms: int = 30_000,
    interval_ms: int = 10_000,
) -> None:
    """开启 TCP KeepAlive，确保休眠恢复或 NAT 超时时及时感知死连接。"""
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        if os.name == "nt" and hasattr(socket, "SIO_KEEPALIVE_VALS"):
            sock.ioctl(socket.SIO_KEEPALIVE_VALS, (1, int(idle_ms), int(interval_ms)))
        else:
            if hasattr(socket, "TCP_KEEPIDLE"):
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, max(10, idle_ms // 1000))
            if hasattr(socket, "TCP_KEEPINTVL"):
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, max(5, interval_ms // 1000))
            if hasattr(socket, "TCP_KEEPCNT"):
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT, 3)
    except Exception:
        pass


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("代理连接意外断开")
        buf.extend(chunk)
    return bytes(buf)


def create_proxied_socket(
    dest_host: str,
    dest_port: int,
    proxy_url: str,
    timeout: Optional[float] = 30.0,
) -> socket.socket:
    """通过 HTTP CONNECT 或 SOCKS5 代理建立到目标地址的原始 TCP Socket。"""
    parsed = urllib.parse.urlsplit(proxy_url.strip())
    scheme = parsed.scheme.lower()
    proxy_host = parsed.hostname
    proxy_port = parsed.port

    if not proxy_host or not proxy_port:
        raise ValueError(
            f"代理地址格式无效: {proxy_url}（示例: http://127.0.0.1:7890 或 socks5://127.0.0.1:7891）"
        )

    sock = socket.create_connection((proxy_host, proxy_port), timeout=timeout)
    enable_tcp_keepalive(sock)
    try:
        if scheme in ("http", "https"):
            connect_req = [
                f"CONNECT {dest_host}:{dest_port} HTTP/1.1",
                f"Host: {dest_host}:{dest_port}",
                "Proxy-Connection: Keep-Alive",
            ]
            if parsed.username is not None:
                user = urllib.parse.unquote(parsed.username)
                pwd = urllib.parse.unquote(parsed.password or "")
                token = base64.b64encode(f"{user}:{pwd}".encode("utf-8")).decode("ascii")
                connect_req.append(f"Proxy-Authorization: Basic {token}")
            payload = ("\r\n".join(connect_req) + "\r\n\r\n").encode("ascii")
            sock.sendall(payload)

            resp_data = bytearray()
            while b"\r\n\r\n" not in resp_data:
                chunk = sock.recv(4096)
                if not chunk:
                    raise ConnectionError("HTTP 代理握手失败：连接被关闭")
                resp_data.extend(chunk)
                if len(resp_data) > 65536:
                    raise ConnectionError("HTTP 代理响应头过长")

            status_line = resp_data.split(b"\r\n", 1)[0].decode("latin1", errors="replace")
            parts = status_line.split(" ", 2)
            if len(parts) < 2 or not parts[1].startswith("2"):
                raise ConnectionError(f"HTTP 代理拒绝连接 {dest_host}:{dest_port}: {status_line}")
            return sock

        if scheme in ("socks5", "socks5h"):
            has_auth = parsed.username is not None
            methods = b"\x00\x02" if has_auth else b"\x00"
            sock.sendall(b"\x05" + bytes([len(methods)]) + methods)
            ver, method = _recv_exact(sock, 2)
            if ver != 5 or method == 0xFF:
                raise ConnectionError("SOCKS5 代理握手失败：不支持的认证方式")

            if method == 0x02:
                if not has_auth:
                    raise ConnectionError("SOCKS5 代理需要用户名和密码")
                u_bytes = urllib.parse.unquote(parsed.username or "").encode("utf-8")
                p_bytes = urllib.parse.unquote(parsed.password or "").encode("utf-8")
                sock.sendall(b"\x01" + bytes([len(u_bytes)]) + u_bytes + bytes([len(p_bytes)]) + p_bytes)
                auth_ver, auth_status = _recv_exact(sock, 2)
                if auth_ver != 1 or auth_status != 0:
                    raise ConnectionError("SOCKS5 代理用户名/密码认证失败")

            # ATYP=0x03（域名），让代理端做远端 DNS 解析
            host_bytes = dest_host.encode("idna")
            req = b"\x05\x01\x00\x03" + bytes([len(host_bytes)]) + host_bytes + struct.pack("!H", dest_port)
            sock.sendall(req)

            hdr = _recv_exact(sock, 4)
            if hdr[0] != 5 or hdr[1] != 0:
                raise ConnectionError(f"SOCKS5 代理连接 {dest_host}:{dest_port} 失败，错误码: {hdr[1]}")

            atyp = hdr[3]
            if atyp == 1:
                _recv_exact(sock, 4 + 2)
            elif atyp == 3:
                dlen = _recv_exact(sock, 1)[0]
                _recv_exact(sock, dlen + 2)
            elif atyp == 4:
                _recv_exact(sock, 16 + 2)
            else:
                raise ConnectionError(f"SOCKS5 返回未知地址类型: {atyp}")
            return sock

        raise ValueError(f"不支持的代理协议: {scheme}（请使用 http:// 或 socks5://）")
    except Exception:
        try:
            sock.close()
        except Exception:
            pass
        raise


def detect_system_proxy() -> str:
    """自动检测当前 Windows/系统代理地址（未开启则返回空字符串）。"""
    try:
        proxies = urllib.request.getproxies()
    except Exception:
        return ""
    for key in ("https", "http", "all", "socks"):
        val = (proxies.get(key) or "").strip()
        if not val:
            continue
        if "://" not in val:
            val = ("socks5://" if key == "socks" else "http://") + val
        return val
    return ""


def resolve_effective_proxy(raw_proxy: str) -> str:
    """将 'system'/'auto' 解析为系统代理，'direct'/'none' 强制直连，其余原样返回。"""
    p = (raw_proxy or "").strip()
    low = p.lower()
    if low in ("direct", "none"):
        return ""
    if low in ("system", "auto"):
        return detect_system_proxy()
    return p


def _parse_retry_after(header_val: Optional[str]) -> Optional[float]:
    if not header_val:
        return None
    val = header_val.strip()
    try:
        sec = float(val)
        return max(0.5, min(sec, 300.0))
    except ValueError:
        return None


def http_request_detailed(
    method: str,
    url: str,
    *,
    json_body: Optional[Dict[str, Any]] = None,
    form_body: Optional[Dict[str, str]] = None,
    headers: Optional[Dict[str, str]] = None,
    proxy: str = "",
    timeout: float = 20.0,
) -> HTTPResult:
    """支持直连、HTTP 代理与 SOCKS5 代理的 HTTP/HTTPS 请求，返回完整延迟与响应头信息。"""
    parsed = urllib.parse.urlsplit(url)
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        raise ValueError(f"不支持的 URL 协议: {scheme}")
    host = parsed.hostname or ""
    if not host:
        raise ValueError(f"URL 缺少主机名: {url}")
    port = parsed.port or (443 if scheme == "https" else 80)
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"

    req_headers = {"User-Agent": "MailForwarder/1.0"}
    if headers:
        req_headers.update(headers)

    body_bytes: Optional[bytes] = None
    if json_body is not None:
        body_bytes = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json; charset=utf-8")
    elif form_body is not None:
        body_bytes = urllib.parse.urlencode(form_body).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/x-www-form-urlencoded; charset=utf-8")

    eff_proxy = resolve_effective_proxy(proxy)
    t0 = time.perf_counter()
    if eff_proxy:
        sock = create_proxied_socket(host, port, eff_proxy, timeout=timeout)
        if scheme == "https":
            ctx = client_tls_context()
            sock = ctx.wrap_socket(sock, server_hostname=host)
            conn: http.client.HTTPConnection = http.client.HTTPSConnection(host, port, timeout=timeout, context=ctx)
        else:
            conn = http.client.HTTPConnection(host, port, timeout=timeout)
        conn.sock = sock
    else:
        if scheme == "https":
            conn = http.client.HTTPSConnection(host, port, timeout=timeout, context=client_tls_context())
        else:
            conn = http.client.HTTPConnection(host, port, timeout=timeout)

    try:
        conn.request(method.upper(), path, body=body_bytes, headers=req_headers)
        resp = conn.getresponse()
        raw = resp.read().decode("utf-8", errors="replace")
        latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
        resp_headers = {k.lower(): v for k, v in resp.getheaders()}
        return HTTPResult(
            status=resp.status,
            text=raw,
            headers=resp_headers,
            latency_ms=latency_ms,
            retry_after=_parse_retry_after(resp_headers.get("retry-after")),
        )
    finally:
        try:
            conn.close()
        except Exception:
            pass


def http_request_json(
    method: str,
    url: str,
    *,
    json_body: Optional[Dict[str, Any]] = None,
    form_body: Optional[Dict[str, str]] = None,
    headers: Optional[Dict[str, str]] = None,
    proxy: str = "",
    timeout: float = 20.0,
) -> Tuple[int, str]:
    """向后兼容简化接口：返回 (status_code, body_text)。"""
    res = http_request_detailed(
        method,
        url,
        json_body=json_body,
        form_body=form_body,
        headers=headers,
        proxy=proxy,
        timeout=timeout,
    )
    return res.status, res.text
