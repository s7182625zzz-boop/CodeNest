#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
本地凭据安全与会话令牌模块（纯 Python 标准库）
- Windows DPAPI (CryptProtectData / CryptUnprotectData) 本地静态加密，绑定当前 Windows 登录用户
- 完整向后兼容明文 config.json，支持一键迁移加密与跨机导出解密
- API 响应凭据脱敏（浏览器 DOM 与 /api/state 永不暴露明文密码或密钥）
- 加密安全的会话令牌生成与常量时间比对
"""

from __future__ import annotations

import base64
import copy
import ctypes
from ctypes import wintypes
import hmac
import os
import secrets
from typing import Any, Dict, List, Tuple

DPAPI_PREFIX = "dpapi:v1:"
DPAPI_ENTROPY = b"MailForwarderDesktopRelay::v3::LocalSecret"

ACCOUNT_SECRET_FIELDS: Tuple[str, ...] = ("password", "bark_url")
CHANNEL_SECRET_FIELDS: Tuple[str, ...] = (
    "url",
    "webhook_url",
    "secret",
    "bot_token",
    "token",
    "sendkey",
    "headers",
)
BARK_SECRET_FIELDS: Tuple[str, ...] = ("url",)


def generate_session_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def verify_token(provided: str, expected: str) -> bool:
    if not provided or not expected:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))


def is_dpapi_available() -> bool:
    if os.name != "nt":
        return False
    try:
        return hasattr(ctypes.windll, "crypt32") and hasattr(ctypes.windll.crypt32, "CryptProtectData")
    except Exception:
        return False


def is_encrypted_value(value: Any) -> bool:
    return isinstance(value, str) and value.startswith(DPAPI_PREFIX)


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _setup_dpapi_funcs() -> Tuple[Any, Any]:
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        wintypes.LPCWSTR,
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    crypt32.CryptProtectData.restype = wintypes.BOOL
    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        ctypes.POINTER(wintypes.LPWSTR),
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    crypt32.CryptUnprotectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    return crypt32, kernel32


def dpapi_protect(plaintext: str) -> str:
    """使用 Windows DPAPI 加密敏感字符串；若已加密或非 Windows 则原样返回。"""
    if not plaintext:
        return ""
    if is_encrypted_value(plaintext):
        return plaintext
    if not is_dpapi_available():
        return plaintext

    crypt32, kernel32 = _setup_dpapi_funcs()
    raw = plaintext.encode("utf-8")
    in_buf = ctypes.create_string_buffer(raw, len(raw))
    ent_buf = ctypes.create_string_buffer(DPAPI_ENTROPY, len(DPAPI_ENTROPY))

    in_blob = _DATA_BLOB(len(raw), in_buf)
    ent_blob = _DATA_BLOB(len(DPAPI_ENTROPY), ent_buf)
    out_blob = _DATA_BLOB()

    CRYPTPROTECT_UI_FORBIDDEN = 0x01
    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "MailForwarderSecret",
        ctypes.byref(ent_blob),
        None,
        None,
        CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError(f"Windows DPAPI 加密失败 (err={ctypes.get_last_error()})")
    try:
        cipher = ctypes.string_at(out_blob.pbData, out_blob.cbData)
        return DPAPI_PREFIX + base64.b64encode(cipher).decode("ascii")
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(out_blob.pbData)


def dpapi_unprotect(value: str) -> str:
    """解密 Windows DPAPI 字符串；明文输入直接透传。"""
    if not value:
        return ""
    if not is_encrypted_value(value):
        return value
    if not is_dpapi_available():
        raise RuntimeError("当前运行环境不支持 Windows DPAPI 解密")

    crypt32, kernel32 = _setup_dpapi_funcs()
    cipher = base64.b64decode(value[len(DPAPI_PREFIX):].encode("ascii"))
    in_buf = ctypes.create_string_buffer(cipher, len(cipher))
    ent_buf = ctypes.create_string_buffer(DPAPI_ENTROPY, len(DPAPI_ENTROPY))

    in_blob = _DATA_BLOB(len(cipher), in_buf)
    ent_blob = _DATA_BLOB(len(DPAPI_ENTROPY), ent_buf)
    out_blob = _DATA_BLOB()

    CRYPTPROTECT_UI_FORBIDDEN = 0x01
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        ctypes.byref(ent_blob),
        None,
        None,
        CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError("Windows DPAPI 解密失败（可能是其他 Windows 用户加密的配置文件）")
    try:
        plain = ctypes.string_at(out_blob.pbData, out_blob.cbData)
        return plain.decode("utf-8")
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(out_blob.pbData)


def mask_secret(value: str, *, is_url: bool = False) -> str:
    """生成用于 UI 展示的安全脱敏预览，绝不泄露完整密钥。"""
    raw = (value or "").strip()
    if not raw:
        return ""
    if is_url:
        if "://" in raw:
            scheme, rest = raw.split("://", 1)
            host_part = rest.split("/", 1)[0]
            tail = raw[-4:] if len(raw) > len(scheme) + len(host_part) + 10 else ""
            return f"{scheme}://{host_part}/••••{tail}"
        if len(raw) <= 10:
            return "••••"
        return raw[:4] + "••••" + raw[-4:]
    if len(raw) <= 6:
        return "••••••"
    return raw[:2] + "••••" + raw[-2:]


def decrypt_config_in_memory(raw_cfg: Dict[str, Any]) -> Dict[str, Any]:
    """将配置文件中所有 DPAPI 密文字段解密为内存运行时配置。"""
    cfg = copy.deepcopy(raw_cfg)
    bark = cfg.get("bark")
    if isinstance(bark, dict):
        for field in BARK_SECRET_FIELDS:
            if isinstance(bark.get(field), str) and bark[field]:
                bark[field] = dpapi_unprotect(bark[field])

    for acc in cfg.get("accounts") or []:
        if not isinstance(acc, dict):
            continue
        for field in ACCOUNT_SECRET_FIELDS:
            if isinstance(acc.get(field), str) and acc[field]:
                acc[field] = dpapi_unprotect(acc[field])

    for ch in cfg.get("channels") or []:
        if not isinstance(ch, dict):
            continue
        for field in CHANNEL_SECRET_FIELDS:
            if isinstance(ch.get(field), str) and ch[field]:
                ch[field] = dpapi_unprotect(ch[field])

    return cfg


def encrypt_config_for_disk(plain_cfg: Dict[str, Any], *, enable_dpapi: bool) -> Dict[str, Any]:
    """准备写入磁盘的配置：若启用 DPAPI 则加密全部凭据字段，否则保持明文兼容。"""
    cfg = copy.deepcopy(plain_cfg)
    if not enable_dpapi or not is_dpapi_available():
        return cfg

    bark = cfg.get("bark")
    if isinstance(bark, dict):
        for field in BARK_SECRET_FIELDS:
            val = bark.get(field)
            if isinstance(val, str) and val.strip() and "你的专属Key" not in val:
                bark[field] = dpapi_protect(val.strip())

    for acc in cfg.get("accounts") or []:
        if not isinstance(acc, dict):
            continue
        for field in ACCOUNT_SECRET_FIELDS:
            val = acc.get(field)
            if isinstance(val, str) and val.strip():
                acc[field] = dpapi_protect(val.strip())

    for ch in cfg.get("channels") or []:
        if not isinstance(ch, dict):
            continue
        for field in CHANNEL_SECRET_FIELDS:
            val = ch.get(field)
            if isinstance(val, str) and val.strip():
                ch[field] = dpapi_protect(val.strip())

    return cfg


def inspect_disk_encryption_status(raw_cfg: Dict[str, Any]) -> Dict[str, Any]:
    """统计磁盘配置中已加密/未加密的敏感字段数量，用于安全体检。"""
    total = 0
    encrypted = 0

    def _count(val: Any) -> None:
        nonlocal total, encrypted
        if isinstance(val, str) and val.strip() and "你的专属Key" not in val:
            total += 1
            if is_encrypted_value(val.strip()):
                encrypted += 1

    bark = raw_cfg.get("bark")
    if isinstance(bark, dict):
        for f in BARK_SECRET_FIELDS:
            _count(bark.get(f))
    for acc in raw_cfg.get("accounts") or []:
        if isinstance(acc, dict):
            for f in ACCOUNT_SECRET_FIELDS:
                _count(acc.get(f))
    for ch in raw_cfg.get("channels") or []:
        if isinstance(ch, dict):
            for f in CHANNEL_SECRET_FIELDS:
                _count(ch.get(f))

    return {
        "dpapi_supported": is_dpapi_available(),
        "total_secrets": total,
        "encrypted_secrets": encrypted,
        "plaintext_secrets": max(0, total - encrypted),
        "fully_encrypted": total > 0 and encrypted == total,
    }


def redact_config_for_ui(plain_cfg: Dict[str, Any]) -> Dict[str, Any]:
    """生成下发给前端 UI 的脱敏配置：移除所有明文密码/密钥，附加 _has_* 与 _masked_* 指示字段。"""
    cfg = copy.deepcopy(plain_cfg)

    bark = cfg.get("bark")
    if isinstance(bark, dict):
        raw_url = str(bark.get("url") or "").strip()
        bark["url_masked"] = mask_secret(raw_url, is_url=True) if raw_url else ""
        bark["has_url"] = bool(raw_url)
        bark["url"] = ""

    for acc in cfg.get("accounts") or []:
        if not isinstance(acc, dict):
            continue
        pwd = str(acc.get("password") or "").strip()
        acc["has_password"] = bool(pwd)
        acc["password_masked"] = mask_secret(pwd) if pwd else ""
        acc["password"] = ""

        burl = str(acc.get("bark_url") or "").strip()
        acc["has_bark_url"] = bool(burl)
        acc["bark_url_masked"] = mask_secret(burl, is_url=True) if burl else ""
        acc["bark_url"] = ""

    url_like = {"url", "webhook_url"}
    for ch in cfg.get("channels") or []:
        if not isinstance(ch, dict):
            continue
        masked_preview = ""
        for field in CHANNEL_SECRET_FIELDS:
            raw = str(ch.get(field) or "").strip()
            ch[f"has_{field}"] = bool(raw)
            if raw:
                m = mask_secret(raw, is_url=(field in url_like))
                ch[f"{field}_masked"] = m
                if not masked_preview and field in ("url", "webhook_url", "token", "sendkey", "bot_token"):
                    masked_preview = m
            else:
                ch[f"{field}_masked"] = ""
            ch[field] = ""
        ch["endpoint_preview"] = masked_preview

    return cfg


def merge_preserved_secrets(
    incoming: Dict[str, Any],
    existing: Dict[str, Any],
    fields: Tuple[str, ...],
) -> Dict[str, Any]:
    """保存编辑时，若前端某密钥字段留空且未显式要求清除，则自动保留旧密钥。"""
    merged = copy.deepcopy(incoming)
    clear_list: List[str] = list(merged.pop("_clear_fields", []) or [])
    for field in fields:
        if field in clear_list:
            merged[field] = ""
            continue
        val = str(merged.get(field) or "").strip()
        if not val and existing and existing.get(field):
            merged[field] = existing[field]
    return merged
