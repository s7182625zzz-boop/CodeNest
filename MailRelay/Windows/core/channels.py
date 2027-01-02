#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
多通道推送分发引擎（纯 Python 标准库）
- 支持 8 种通知通道：Bark / 飞书卡片 / 企业微信 / 钉钉加签 / Telegram / PushPlus / Server酱 / 自定义 Webhook
- 内置通道级熔断器 (Circuit Breaker) 与令牌桶限速 (Rate Limiter)，自动识别 HTTP 429 Retry-After
- 结构化投递回执 DeliveryResult（含延迟 ms、HTTP 状态码、错误原因与建议退避时间）
- 支持自定义消息样式（standard / compact / custom template）
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import datetime
import hashlib
import hmac
import html
import json
import logging
import random
import re
import threading
import time
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple

from core.net import http_request_detailed

logger = logging.getLogger("mail_forwarder")


@dataclass
class DeliveryResult:
    ok: bool
    latency_ms: int = 0
    http_status: int = 0
    error: str = ""
    retry_after: Optional[float] = None
    circuit_open: bool = False


CHANNEL_META: List[Dict[str, Any]] = [
    {
        "id": "bark",
        "label": "Bark (iPhone)",
        "color": "#EF4444",
        "hint": "在 iPhone 打开 Bark 首页复制推送地址（如 https://api.day.app/你的Key/），支持按邮箱自动分组和一键复制验证码。",
    },
    {
        "id": "feishu",
        "label": "飞书机器人",
        "color": "#3370FF",
        "hint": "在飞书群 → 设置 → 群机器人 → 添加「自定义机器人」复制 Webhook 地址；若开启了签名校验，把密钥一并填入。",
    },
    {
        "id": "wecom",
        "label": "企业微信",
        "color": "#07C160",
        "hint": "在企业微信群 → 右上角 → 添加群机器人 → 复制 Webhook 地址（含 key=xxx）。",
    },
    {
        "id": "dingtalk",
        "label": "钉钉机器人",
        "color": "#1677FF",
        "hint": "在钉钉群 → 群设置 → 机器人 → 添加「自定义」机器人；安全设置推荐选「加签」并填入 SEC 开头的密钥。",
    },
    {
        "id": "telegram",
        "label": "Telegram",
        "color": "#229ED9",
        "hint": "向 @BotFather 申请 Bot Token，并填写接收消息的 Chat ID（可通过 @userinfobot 获取）；国内请设置代理模式为跟随系统代理。",
    },
    {
        "id": "pushplus",
        "label": "PushPlus 微信",
        "color": "#10B981",
        "hint": "登录 pushplus.plus 微信扫码获取 Token 填入即可在微信接收推送，群组编码可选填。",
    },
    {
        "id": "serverchan",
        "label": "Server酱 微信",
        "color": "#F59E0B",
        "hint": "填入 Server酱 Turbo 的 SCT 开头 SendKey、Server酱³ 的 sctp 开头 SendKey，或直接填完整推送 URL。",
    },
    {
        "id": "webhook",
        "label": "自定义 Webhook",
        "color": "#64748B",
        "hint": "向任意 HTTP/HTTPS 接口 POST 标准 JSON（包含 account/sender/subject/code/attachments/summary/tags 等字段），兼容自建服务与 ntfy。",
    },
]

# 各上游通道默认最小请求间隔（防触发官方机器人频率限制）
CHANNEL_MIN_INTERVAL_SEC: Dict[str, float] = {
    "bark": 0.15,
    "feishu": 0.25,
    "wecom": 0.45,
    "dingtalk": 0.45,
    "telegram": 0.60,
    "pushplus": 0.50,
    "serverchan": 0.50,
    "webhook": 0.10,
}


class ChannelGuardRegistry:
    """通道级熔断器 + 最小间隔限流器（线程安全）。"""

    def __init__(self, failure_threshold: int = 4, open_seconds: float = 45.0) -> None:
        self.failure_threshold = failure_threshold
        self.open_seconds = open_seconds
        self._lock = threading.Lock()
        self._states: Dict[str, Dict[str, Any]] = {}

    def _entry(self, key: str) -> Dict[str, Any]:
        st = self._states.get(key)
        if st is None:
            st = {
                "consecutive_failures": 0,
                "open_until": 0.0,
                "last_call_mono": 0.0,
                "last_error": "",
                "total_ok": 0,
                "total_fail": 0,
            }
            self._states[key] = st
        return st

    def check_and_pace(self, channel_id: str, channel_type: str, bypass_breaker: bool = False) -> Optional[float]:
        """若通道熔断中返回剩余冷却秒数；否则执行平滑限速并返回 None。"""
        now = time.monotonic()
        wait_for = 0.0
        with self._lock:
            st = self._entry(channel_id)
            if not bypass_breaker and st["open_until"] > now:
                return round(st["open_until"] - now, 1)
            min_gap = CHANNEL_MIN_INTERVAL_SEC.get(channel_type, 0.2)
            delta = now - st["last_call_mono"]
            if delta < min_gap:
                wait_for = min_gap - delta
                st["last_call_mono"] = now + wait_for
            else:
                st["last_call_mono"] = now
        if wait_for > 0:
            time.sleep(wait_for)
        return None

    def record_success(self, channel_id: str) -> None:
        with self._lock:
            st = self._entry(channel_id)
            st["consecutive_failures"] = 0
            st["open_until"] = 0.0
            st["last_error"] = ""
            st["total_ok"] += 1

    def record_failure(self, channel_id: str, error: str, retry_after: Optional[float] = None) -> None:
        now = time.monotonic()
        with self._lock:
            st = self._entry(channel_id)
            st["consecutive_failures"] += 1
            st["total_fail"] += 1
            st["last_error"] = error
            if retry_after and retry_after > 0:
                st["open_until"] = max(st["open_until"], now + min(retry_after, 120.0))
            elif st["consecutive_failures"] >= self.failure_threshold:
                st["open_until"] = now + self.open_seconds

    def snapshot(self) -> Dict[str, Dict[str, Any]]:
        now = time.monotonic()
        out: Dict[str, Dict[str, Any]] = {}
        with self._lock:
            for cid, st in self._states.items():
                rem = max(0.0, st["open_until"] - now)
                out[cid] = {
                    "circuit_open": rem > 0,
                    "cooldown_seconds": round(rem, 1),
                    "consecutive_failures": st["consecutive_failures"],
                    "last_error": st["last_error"],
                    "session_ok": st["total_ok"],
                    "session_fail": st["total_fail"],
                }
        return out

    def reset(self, channel_id: Optional[str] = None) -> None:
        with self._lock:
            if channel_id is None:
                self._states.clear()
            else:
                self._states.pop(channel_id, None)


default_guard_registry = ChannelGuardRegistry()


def ensure_channels_in_config(cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    """确保配置中包含 channels 列表与 default_channel_id；兼容旧版配置自动迁移 Bark。"""
    channels = cfg.get("channels")
    if not isinstance(channels, list):
        channels = []
        bark = cfg.get("bark") or {}
        bark_url = (bark.get("url") or "").strip()
        if bark_url and "你的专属Key" not in bark_url:
            channels.append(
                {
                    "id": "ch_bark_default",
                    "name": "iPhone Bark",
                    "type": "bark",
                    "enabled": True,
                    "url": bark_url,
                    "level": (bark.get("level") or "active").strip(),
                    "sound": (bark.get("sound") or "").strip(),
                    "icon": (bark.get("icon") or "").strip(),
                    "proxy": (bark.get("proxy") or "").strip(),
                }
            )
        cfg["channels"] = channels

    cur_def = str(cfg.get("default_channel_id") or "").strip()
    valid_ids = {str(c.get("id")) for c in channels if c.get("id")}
    if cur_def != "__ALL__" and cur_def not in valid_ids:
        first_enabled = next((c for c in channels if c.get("enabled", True) and c.get("id")), None)
        first_any = next((c for c in channels if c.get("id")), None)
        picked = first_enabled or first_any
        cfg["default_channel_id"] = str(picked["id"]) if picked else ""
    return channels


class _SafeDict(dict):
    def __missing__(self, key: str) -> str:
        return ""


def format_event_plain_body(event: Dict[str, Any], template: str = "") -> str:
    sender = event.get("sender") or "未知发件人"
    code = event.get("code") or ""
    summary = event.get("summary") or ""
    attachments = event.get("attachments") or []
    att_text = (
        ", ".join(attachments[:3]) + (f" 等共{len(attachments)}个" if len(attachments) > 3 else "")
        if attachments
        else ""
    )

    tpl = (template or "").strip()
    if tpl and tpl not in ("standard", "compact"):
        try:
            rendered = tpl.format_map(
                _SafeDict(
                    account=event.get("account") or "",
                    email=event.get("email") or "",
                    sender=sender,
                    subject=event.get("subject") or "(无主题)",
                    code=code,
                    summary=summary,
                    attachments=att_text,
                    time=event.get("time") or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    tags=" / ".join(event.get("tags") or []),
                )
            ).strip()
            if rendered:
                return rendered
        except Exception:
            pass

    if tpl == "compact":
        parts = [f"发件人: {sender}"]
        if code:
            parts.append(f"验证码: {code}")
        elif summary:
            parts.append(summary[:120])
        return "\n".join(parts)

    lines = [f"发件人: {sender}"]
    if code:
        lines.append(f"验证码: {code}（长按/点击可复制）")
    if attachments:
        lines.append(f"📎 附件({len(attachments)}): {att_text}")
    if summary:
        lines.append(summary)
    return "\n".join(lines)


def normalize_bark_endpoint(raw_url: str) -> str:
    url = (raw_url or "").strip()
    if not url:
        raise ValueError("Bark 推送地址为空，请先填写 Bark 推送地址")
    if not url.startswith(("http://", "https://")):
        url = "https://" + url

    parsed = urllib.parse.urlsplit(url)
    segments = [seg for seg in parsed.path.split("/") if seg]
    if not segments:
        raise ValueError(f"Bark 推送地址缺少专属 Key: {raw_url}")

    if parsed.hostname and parsed.hostname.lower() == "api.day.app":
        path = "/" + segments[0]
    else:
        if len(segments) >= 2 and segments[-1] in ("这里改成你自己的推送内容", "推送内容"):
            segments = segments[:-1]
        path = "/" + "/".join(segments)

    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))


def _parse_headers_field(raw_headers: Any) -> Dict[str, str]:
    if isinstance(raw_headers, dict):
        return {str(k).strip(): str(v).strip() for k, v in raw_headers.items() if str(k).strip()}
    if isinstance(raw_headers, str) and raw_headers.strip():
        txt = raw_headers.strip()
        if txt.startswith("{"):
            try:
                parsed = json.loads(txt)
                if isinstance(parsed, dict):
                    return {str(k).strip(): str(v).strip() for k, v in parsed.items() if str(k).strip()}
            except Exception:
                pass
        out: Dict[str, str] = {}
        for line in txt.splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                if k.strip():
                    out[k.strip()] = v.strip()
        return out
    return {}


def validate_receipt(provider: str, text: str) -> str:
    """An HTTP 2xx alone is insufficient for providers with a JSON contract."""
    try:
        data = json.loads(text)
    except (ValueError, TypeError, RecursionError):
        return f"{provider} 回执为空或格式异常，未确认送达"
    if not isinstance(data, dict):
        return f"{provider} 回执格式异常，未确认送达"
    if provider == "Telegram":
        ok = data.get("ok") is True
    else:
        keys = {"飞书": ("code", "StatusCode"), "企业微信": ("errcode",),
                "钉钉": ("errcode",)}.get(provider, ("code",))
        values = [data[k] for k in keys if k in data]
        expected = 200 if provider in ("Bark", "PushPlus") else 0
        ok = bool(values) and all(type(v) is int and v == expected for v in values)
    return "" if ok else f"{provider} 未返回有效成功码，请检查通道设置"


def _deliver_once_http(
    url: str,
    payload: Dict[str, Any],
    *,
    headers: Optional[Dict[str, str]] = None,
    proxy: str = "",
    timeout: float = 15.0,
    validate_body: bool = False,
    provider_label: str = "通道",
) -> DeliveryResult:
    try:
        res = http_request_detailed("POST", url, json_body=payload, headers=headers, proxy=proxy, timeout=timeout)
    except Exception as exc:
        return DeliveryResult(ok=False, error=f"{provider_label}网络异常: {exc}")

    if res.status == 429:
        return DeliveryResult(
            ok=False,
            latency_ms=res.latency_ms,
            http_status=429,
            error=f"{provider_label}触发频率限制 (HTTP 429)",
            retry_after=res.retry_after or 5.0,
        )

    if not (200 <= res.status < 300):
        return DeliveryResult(
            ok=False,
            latency_ms=res.latency_ms,
            http_status=res.status,
            error=f"{provider_label} HTTP {res.status}",
        )

    if validate_body:
        err = validate_receipt(provider_label, res.text)
        if err:
            return DeliveryResult(ok=False, latency_ms=res.latency_ms, http_status=res.status, error=err)

    return DeliveryResult(ok=True, latency_ms=res.latency_ms, http_status=res.status)


def deliver_to_channel_once(
    ch: Dict[str, Any],
    event: Dict[str, Any],
    *,
    acc_overrides: Optional[Dict[str, Any]] = None,
    guard: Optional[ChannelGuardRegistry] = default_guard_registry,
    bypass_breaker: bool = False,
) -> DeliveryResult:
    """单次向指定通道投递消息（带熔断与限速保护），返回结构化 DeliveryResult。"""
    ctype = (ch.get("type") or "").strip().lower()
    cid = str(ch.get("id") or f"anon_{ctype}")
    proxy = (ch.get("proxy") or "").strip()
    ov = acc_overrides or {}
    tpl = str(ch.get("message_template") or ov.get("message_template") or "").strip()

    if guard is not None:
        cooldown = guard.check_and_pace(cid, ctype, bypass_breaker=bypass_breaker)
        if cooldown is not None:
            return DeliveryResult(
                ok=False,
                circuit_open=True,
                retry_after=cooldown,
                error=f"通道处于熔断保护冷却期（剩余 {cooldown:.0f}s 后自动恢复探测）",
            )

    try:
        res = _dispatch_provider_once(ctype, ch, event, ov=ov, proxy=proxy, template=tpl)
    except Exception as exc:
        res = DeliveryResult(ok=False, error=str(exc))

    if guard is not None:
        if res.ok:
            guard.record_success(cid)
        else:
            guard.record_failure(cid, res.error, retry_after=res.retry_after)
    return res


def _dispatch_provider_once(
    ctype: str,
    ch: Dict[str, Any],
    event: Dict[str, Any],
    *,
    ov: Dict[str, Any],
    proxy: str,
    template: str,
) -> DeliveryResult:
    acc_name = event.get("account") or "邮箱"
    subject = event.get("subject") or "(无主题)"
    sender = event.get("sender") or "未知发件人"
    code = event.get("code") or ""
    summary = event.get("summary") or ""
    attachments = event.get("attachments") or []
    tags = event.get("tags") or []
    ev_time = event.get("time") or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    plain_body = format_event_plain_body(event, template=template)

    if ctype == "bark":
        endpoint = normalize_bark_endpoint(ch.get("url") or "")
        base_level = ov.get("bark_level") or ch.get("level") or "active"
        level = "timeSensitive" if code and base_level == "active" else base_level
        payload: Dict[str, Any] = {
            "title": f"[{acc_name}] {subject}"[:120],
            "body": plain_body[:2000] if plain_body else "(无正文内容)",
            "group": event.get("group") or ov.get("bark_group") or f"邮件-{acc_name}",
            "isArchive": 1,
        }
        if level in ("active", "timeSensitive", "passive", "critical"):
            payload["level"] = level
        sound = ov.get("bark_sound") or ch.get("sound") or ""
        if sound:
            payload["sound"] = sound
        icon = ov.get("bark_icon") or ch.get("icon") or ""
        if icon:
            payload["icon"] = icon
        if code:
            payload["copy"] = code
            payload["autoCopy"] = 1

        return _deliver_once_http(endpoint, payload, proxy=proxy, validate_body=True, provider_label="Bark")

    if ctype == "feishu":
        url = (ch.get("webhook_url") or ch.get("url") or "").strip()
        if not url:
            raise ValueError("飞书机器人 Webhook 地址为空")
        md_lines = [f"**来源邮箱**：{acc_name}", f"**发件人**：{sender}"]
        if code:
            md_lines.append(f"**验证码**：`{code}`")
        if attachments:
            preview = ", ".join(attachments[:3]) + (f" 等共{len(attachments)}个" if len(attachments) > 3 else "")
            md_lines.append(f"**附件({len(attachments)})**：{preview}")
        if summary:
            md_lines.append(f"\n{summary}")
        tag_note = f" · {' / '.join(tags)}" if tags else ""
        payload = {
            "msg_type": "interactive",
            "card": {
                "config": {"wide_screen_mode": True},
                "header": {
                    "title": {"tag": "plain_text", "content": f"[{acc_name}] {subject}"[:120]},
                    "template": "orange" if code else ("red" if "安全提醒" in tags or "系统告警" in tags else "blue"),
                },
                "elements": [
                    {"tag": "div", "text": {"tag": "lark_md", "content": "\n".join(md_lines)[:3500]}},
                    {"tag": "note", "elements": [{"tag": "plain_text", "content": f"时间：{ev_time}{tag_note}"}]},
                ],
            },
        }
        sec = (ch.get("secret") or "").strip()
        if sec:
            ts = str(int(time.time()))
            string_to_sign = f"{ts}\n{sec}".encode("utf-8")
            sign = base64.b64encode(hmac.new(string_to_sign, digestmod=hashlib.sha256).digest()).decode("utf-8")
            payload["timestamp"] = ts
            payload["sign"] = sign

        return _deliver_once_http(url, payload, proxy=proxy, validate_body=True, provider_label="飞书")

    if ctype == "wecom":
        url = (ch.get("webhook_url") or ch.get("url") or "").strip()
        if not url:
            raise ValueError("企业微信机器人 Webhook 地址为空")
        lines = [f"### [{acc_name}] {subject}", f"> **发件人**：{sender}"]
        if code:
            lines.append(f'> **验证码**：<font color="warning">{code}</font>')
        if attachments:
            preview = ", ".join(attachments[:3]) + (f" 等共{len(attachments)}个" if len(attachments) > 3 else "")
            lines.append(f"> **附件({len(attachments)})**：{preview}")
        if summary:
            lines.append(f"\n{summary}")
        payload = {"msgtype": "markdown", "markdown": {"content": "\n".join(lines)[:3800]}}

        return _deliver_once_http(url, payload, proxy=proxy, validate_body=True, provider_label="企业微信")

    if ctype == "dingtalk":
        url = (ch.get("webhook_url") or ch.get("url") or "").strip()
        if not url:
            raise ValueError("钉钉机器人 Webhook 地址为空")
        lines = [f"### [{acc_name}] {subject}", f"- **发件人**：{sender}"]
        if code:
            lines.append(f"- **验证码**：`{code}`")
        if attachments:
            preview = ", ".join(attachments[:3]) + (f" 等共{len(attachments)}个" if len(attachments) > 3 else "")
            lines.append(f"- **附件({len(attachments)})**：{preview}")
        if summary:
            lines.append(f"\n{summary}")
        payload = {
            "msgtype": "markdown",
            "markdown": {"title": f"[{acc_name}] {subject}"[:120], "text": "\n".join(lines)[:3800]},
        }
        req_url = url
        sec = (ch.get("secret") or "").strip()
        if sec:
            ts = str(int(time.time() * 1000))
            sign_raw = hmac.new(sec.encode("utf-8"), f"{ts}\n{sec}".encode("utf-8"), hashlib.sha256).digest()
            sign = urllib.parse.quote_plus(base64.b64encode(sign_raw).decode("utf-8"))
            sep = "&" if "?" in req_url else "?"
            req_url = f"{req_url}{sep}timestamp={ts}&sign={sign}"

        return _deliver_once_http(req_url, payload, proxy=proxy, validate_body=True, provider_label="钉钉")

    if ctype == "telegram":
        token = (ch.get("bot_token") or "").strip()
        cid = str(ch.get("chat_id") or "").strip()
        if not token or not cid:
            raise ValueError("Telegram 需要同时填写 Bot Token 和 Chat ID")
        base = (ch.get("api_base") or "https://api.telegram.org").strip().rstrip("/")
        url = f"{base}/bot{token}/sendMessage"
        lines = [
            f"<b>[{html.escape(str(acc_name))}] {html.escape(str(subject))}</b>",
            f"<b>发件人</b>: {html.escape(str(sender))}",
        ]
        if code:
            lines.append(f"<b>验证码</b>: <code>{html.escape(str(code))}</code>")
        if attachments:
            preview = html.escape(", ".join(attachments[:3]) + (f" 等共{len(attachments)}个" if len(attachments) > 3 else ""))
            lines.append(f"<b>📎 附件({len(attachments)})</b>: {preview}")
        if summary:
            lines.append(f"\n{html.escape(str(summary))}")
        payload = {
            "chat_id": cid,
            "text": "\n".join(lines)[:3900],
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }

        return _deliver_once_http(url, payload, proxy=proxy, validate_body=True, provider_label="Telegram")

    if ctype == "pushplus":
        tk = (ch.get("token") or "").strip()
        if not tk:
            raise ValueError("PushPlus Token 为空")
        payload = {
            "token": tk,
            "title": f"[{acc_name}] {subject}"[:120],
            "content": plain_body,
            "template": "txt",
        }
        topic = (ch.get("topic") or "").strip()
        if topic:
            payload["topic"] = topic

        return _deliver_once_http(
            "https://www.pushplus.plus/send",
            payload,
            proxy=proxy,
            validate_body=True,
            provider_label="PushPlus",
        )

    if ctype == "serverchan":
        sk = (ch.get("sendkey") or ch.get("url") or "").strip()
        if not sk:
            raise ValueError("Server酱 SendKey 为空")
        if sk.startswith(("http://", "https://")):
            url = sk
        else:
            m = re.match(r"^sctp(\d+)t", sk, re.IGNORECASE)
            url = f"https://{m.group(1)}.push.ft07.com/send/{sk}.send" if m else f"https://sctapi.ftqq.com/{sk}.send"
        payload = {"title": f"[{acc_name}] {subject}"[:120], "desp": plain_body}

        return _deliver_once_http(url, payload, proxy=proxy, validate_body=True, provider_label="Server酱")

    if ctype == "webhook":
        target = (ch.get("url") or ch.get("webhook_url") or "").strip()
        if not target:
            raise ValueError("自定义 Webhook URL 为空")
        payload = {
            "title": f"[{acc_name}] {subject}",
            "body": plain_body,
            "account": acc_name,
            "email": event.get("email") or "",
            "group": event.get("group") or f"邮件-{acc_name}",
            "sender": sender,
            "subject": subject,
            "code": code,
            "tags": tags,
            "attachments": attachments,
            "summary": summary,
            "time": ev_time,
        }
        return _deliver_once_http(
            target,
            payload,
            headers=_parse_headers_field(ch.get("headers")),
            proxy=proxy,
            provider_label="Webhook",
        )

    raise ValueError(f"不支持的发送通道类型: {ctype}")


def send_to_channel(
    ch: Dict[str, Any],
    event: Dict[str, Any],
    *,
    acc_overrides: Optional[Dict[str, Any]] = None,
    retries: int = 3,
    bypass_breaker: bool = False,
) -> DeliveryResult:
    """带指数退避+抖动的同步推送接口（用于即时测试与 CLI 模式）。"""
    last_res = DeliveryResult(ok=False, error="未执行推送")
    for attempt in range(1, max(1, retries) + 1):
        res = deliver_to_channel_once(ch, event, acc_overrides=acc_overrides, bypass_breaker=bypass_breaker)
        if res.ok:
            return res
        last_res = res
        if res.circuit_open or attempt >= retries:
            break
        base_wait = res.retry_after if res.retry_after else (attempt * 1.5)
        time.sleep(base_wait + random.uniform(0.05, 0.35))
    raise RuntimeError(last_res.error or "推送失败")


def send_bark(
    bark_url: str,
    title: str,
    body: str,
    *,
    group: str = "邮件",
    level: str = "active",
    sound: str = "",
    icon: str = "",
    copy_text: str = "",
    is_archive: bool = True,
    proxy: str = "",
    retries: int = 3,
) -> None:
    """向后兼容的直接 Bark 推送方法。"""
    endpoint = normalize_bark_endpoint(bark_url)
    payload: Dict[str, Any] = {
        "title": title[:120],
        "body": body[:2000] if body else "(无正文内容)",
        "group": group or "邮件",
        "isArchive": 1 if is_archive else 0,
    }
    if level in ("active", "timeSensitive", "passive", "critical"):
        payload["level"] = level
    if sound:
        payload["sound"] = sound
    if icon:
        payload["icon"] = icon
    if copy_text:
        payload["copy"] = copy_text
        payload["autoCopy"] = 1

    last_err = ""
    for attempt in range(1, max(1, retries) + 1):
        res = _deliver_once_http(endpoint, payload, proxy=proxy, validate_body=True, provider_label="Bark")
        if res.ok:
            return
        last_err = res.error
        if attempt < retries:
            time.sleep(attempt * 1.5)
    raise RuntimeError(f"Bark 推送失败（重试 {retries} 次）: {last_err}")


def dispatch_event_to_channels(
    channels: List[Dict[str, Any]],
    event: Dict[str, Any],
    *,
    acc_overrides: Optional[Dict[str, Any]] = None,
) -> Tuple[List[str], List[str]]:
    """向所有目标通道同步推送；单通道失败不影响其余通道送达。"""
    if not channels:
        raise ValueError("没有可用的发送通道，请先在「发送通道」中启用至少 1 个通道（如 Bark / 飞书等）")

    sent: List[str] = []
    failed: List[str] = []
    for ch in channels:
        ch_name = ch.get("name") or ch.get("type") or "通道"
        try:
            send_to_channel(ch, event, acc_overrides=acc_overrides, bypass_breaker=True)
            sent.append(ch_name)
        except Exception as exc:
            logger.error("通道 [%s] 推送失败: %s", ch_name, exc)
            failed.append(f"{ch_name}({exc})")

    if not sent and failed:
        raise RuntimeError("所有目标通道均推送失败: " + "; ".join(failed))
    return sent, failed
