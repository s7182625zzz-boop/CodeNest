#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MIME 邮件解析、正文清洗、附件识别、智能分类与高精度验证码提取（纯 Python 标准库）
- 支持 RFC 2047 编码头与 RFC 2231 / RFC 5987 编码附件名 + 附件体积估算
- 自动跳过 HTML 隐藏预读 span (display:none / font-size:0)、脚本与样式
- 高精度 OTP 验证码提取（纯数字、连字符/空格分隔、多行模板、字母数字混合，排除年份/订单号/金额/手机号）
- 智能语义标签分类（验证码 / 安全告警 / 账单发票 / 附件）
"""

from __future__ import annotations

import email
import email.header
import email.message
import email.utils
import html.parser
import re
from typing import Dict, List, Optional, Tuple


class _HTMLTextExtractor(html.parser.HTMLParser):
    SKIP_TAGS = {"script", "style", "head", "title", "noscript", "svg", "template"}
    BLOCK_TAGS = {
        "p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6",
        "blockquote", "section", "article", "header", "footer", "hr",
    }
    _HIDDEN_STYLE_RE = re.compile(
        r"(display\s*:\s*none|visibility\s*:\s*hidden|opacity\s*:\s*0(?:[;\s]|$)|max-height\s*:\s*0|font-size\s*:\s*0(?:px|pt|em|rem)?\b)",
        re.IGNORECASE,
    )

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._parts: List[str] = []

    def _is_hidden(self, attrs: List[Tuple[str, Optional[str]]]) -> bool:
        for k, v in attrs:
            kl = k.lower()
            if kl == "hidden":
                return True
            if kl == "aria-hidden" and (v or "").strip().lower() == "true":
                return True
            if kl == "style" and v and self._HIDDEN_STYLE_RE.search(v):
                return True
        return False

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if self._skip_depth > 0:
            self._skip_depth += 1
            return
        if t in self.SKIP_TAGS or self._is_hidden(attrs):
            self._skip_depth = 1
            return
        if t in self.BLOCK_TAGS:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if self._skip_depth > 0:
            self._skip_depth -= 1
            return
        if t in self.BLOCK_TAGS:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0 and data:
            self._parts.append(data)

    def get_text(self) -> str:
        return "".join(self._parts)


def _normalize_charset(charset: Optional[str]) -> str:
    if not charset:
        return "utf-8"
    c = charset.strip().lower().replace("_", "-")
    if c in ("gb2312", "gbk", "gb-2312", "x-gbk", "csgb2312", "cp936"):
        return "gb18030"
    if c in ("utf8", "utf-8-sig"):
        return "utf-8"
    if c in ("iso-8859-1", "us-ascii"):
        return "latin1"
    return c


def decode_mime_header(value: Optional[str]) -> str:
    if not value:
        return ""
    if isinstance(value, tuple):
        # RFC 2231 (charset, language, raw_val)
        value = email.utils.collapse_rfc2231_value(value)
    chunks: List[str] = []
    try:
        for part, charset in email.header.decode_header(str(value)):
            if isinstance(part, bytes):
                enc = _normalize_charset(charset)
                try:
                    chunks.append(part.decode(enc, errors="replace"))
                except LookupError:
                    chunks.append(part.decode("utf-8", errors="replace"))
            else:
                chunks.append(str(part))
    except Exception:
        return str(value)
    return re.sub(r"\s+", " ", "".join(chunks)).strip()


def decode_payload(part: email.message.Message) -> str:
    payload = part.get_payload(decode=True)
    if payload is None:
        raw = part.get_payload()
        return str(raw) if isinstance(raw, str) else ""
    charset = _normalize_charset(part.get_content_charset())
    for enc in (charset, "utf-8", "gb18030", "latin1"):
        try:
            return payload.decode(enc)
        except Exception:
            continue
    return payload.decode("utf-8", errors="replace")


def html_to_text(html_content: str) -> str:
    parser = _HTMLTextExtractor()
    try:
        parser.feed(html_content)
        parser.close()
        return parser.get_text()
    except Exception:
        return re.sub(r"<[^>]+>", " ", html_content)


def format_bytes(size: int) -> str:
    if size <= 0:
        return ""
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.1f} MB"


def extract_body_text(msg: email.message.Message) -> str:
    plain_parts: List[str] = []
    html_parts: List[str] = []

    if msg.is_multipart():
        for part in msg.walk():
            disposition = (part.get("Content-Disposition") or "").lower()
            if "attachment" in disposition:
                continue
            ctype = (part.get_content_type() or "").lower()
            if ctype == "text/plain":
                text = decode_payload(part).strip()
                if text:
                    plain_parts.append(text)
            elif ctype == "text/html":
                raw_html = decode_payload(part).strip()
                if raw_html:
                    html_parts.append(raw_html)
    else:
        ctype = (msg.get_content_type() or "").lower()
        content = decode_payload(msg).strip()
        if ctype == "text/html":
            html_parts.append(content)
        else:
            plain_parts.append(content)

    raw_text = "\n".join(plain_parts).strip() if plain_parts else html_to_text("\n".join(html_parts))
    # 清除零宽字符、软连字符和多余空白
    cleaned_lines: List[str] = []
    for line in raw_text.splitlines():
        line = re.sub(r"[\u00a0\u200b\u200c\u200d\ufeff\u00ad]+", " ", line)
        line = re.sub(r"[ \t]+", " ", line).strip()
        if line:
            cleaned_lines.append(line)
    return "\n".join(cleaned_lines).strip()


def parse_sender(msg: email.message.Message) -> Tuple[str, str]:
    raw_from = msg.get("From", "")
    name, addr = email.utils.parseaddr(raw_from)
    decoded_name = decode_mime_header(name)
    addr = addr.strip()
    display = f"{decoded_name} <{addr}>" if decoded_name and addr else (decoded_name or addr or "未知发件人")
    return display, addr.lower()


def parse_email_date_iso(msg: email.message.Message) -> str:
    """解析邮件头中的 Date 字段为本地 ISO 时间字符串（失败返回空）。"""
    raw = msg.get("Date")
    if not raw:
        return ""
    try:
        dt = email.utils.parsedate_to_datetime(raw)
        if dt is None:
            return ""
        if dt.tzinfo is not None:
            dt = dt.astimezone()
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return ""


def extract_attachments(msg: email.message.Message) -> List[str]:
    """提取邮件附件文件名清单（支持 RFC 2231 / RFC 2047，并自动附带文件大小）。"""
    names: List[str] = []
    seen_base: set[str] = set()
    if not msg.is_multipart():
        return names
    for part in msg.walk():
        if part.is_multipart():
            continue
        disposition = (part.get("Content-Disposition") or "").lower()
        raw_name = part.get_filename()
        ctype = (part.get_content_type() or "").lower()
        if "attachment" in disposition or (raw_name and not ctype.startswith("text/")):
            name = decode_mime_header(raw_name) if raw_name else "未命名附件"
            if not name or name in seen_base:
                continue
            seen_base.add(name)
            try:
                payload = part.get_payload(decode=True)
                size_str = format_bytes(len(payload)) if payload else ""
            except Exception:
                size_str = ""
            names.append(f"{name} ({size_str})" if size_str else name)
    return names


# =========================
# 高精度 OTP 验证码提取
# =========================

_CODE_TRIGGER_RE = re.compile(
    r"(验证码|校验码|动态码|动态密码|安全码|确认码|登录码|认证码|一次性密码|提取码|"
    r"verification\s*code|security\s*code|guard\s*code|access\s*code|passcode|"
    r"one[\s-]*time\s*(?:pass)?code|\botp\b|login\s*code|sign[\s-]*in\s*code|"
    r"auth(?:entication)?\s*code|confirm(?:ation)?\s*code|2fa\s*code)",
    re.IGNORECASE,
)
_CODE_NEAR_NUM_RE = re.compile(
    r"(?:验证码|校验码|动态码|动态密码|安全码|确认码|登录码|认证码|"
    r"verification\s*code|security\s*code|guard\s*code|access\s*code|passcode|otp|login\s*code|2fa\s*code|code)"
    r"[^\dA-Za-z]{0,18}(?:is|为|是|:|：|\s){0,6}(\d{4,8}|\d{3}[-\s]\d{3})\b",
    re.IGNORECASE,
)
_CODE_NEAR_ALNUM_RE = re.compile(
    r"(?:验证码|校验码|动态码|安全码|verification\s*code|security\s*code|passcode|"
    r"steam\s*guard\s*code|guard\s*code|access\s*code|otp|code)"
    r"[^\n]{0,28}?(?:is|为|是|:|：)\s*([A-Z0-9]{5,8})\b",
    re.IGNORECASE,
)
_CODE_BEFORE_RE = re.compile(
    r"\b(\d{4,8}|\d{3}[-\s]\d{3})\b[^\n]{0,24}(?:是您的验证码|为您的验证码|验证码|verification\s*code|security\s*code|otp)",
    re.IGNORECASE,
)
_CODE_STANDALONE_LINE_RE = re.compile(
    r"^\s*(\d{4,8}|\d{3}[-\s]\d{3}|(?=[A-Z0-9]{5,8}$)(?=.*\d)(?=.*[A-Z])[A-Z0-9]{5,8})\s*$"
)
_AMOUNT_OR_ORDER_PREFIX_RE = re.compile(r"(?:¥|\$|€|£|rmb|usd|订单号|单号|order\s*#|invoice\s*#|tel|phone)\s*$", re.IGNORECASE)


def _clean_otp_candidate(raw: str, prefix_context: str = "") -> str:
    if prefix_context and _AMOUNT_OR_ORDER_PREFIX_RE.search(prefix_context[-24:]):
        return ""
    cleaned = re.sub(r"[-\s]+", "", (raw or "").strip())
    if not cleaned:
        return ""
    if cleaned.isdigit():
        if len(cleaned) == 4 and 2020 <= int(cleaned) <= 2035:
            return ""
        if len(cleaned) < 4 or len(cleaned) > 8:
            return ""
        return cleaned
    # 字母数字混合验证码要求原文本即为大写且同时含字母与数字，避免误匹配 base64 / utf8 / 10min 等小写词
    if (
        cleaned == cleaned.upper()
        and any(c.isdigit() for c in cleaned)
        and any(c.isalpha() for c in cleaned)
        and 5 <= len(cleaned) <= 8
    ):
        return cleaned
    return ""


def extract_verification_code(subject: str, body: str) -> str:
    combined = f"{subject}\n{body[:1600]}"
    trig = _CODE_TRIGGER_RE.search(combined)
    if not trig:
        return ""

    # 1) 紧邻关键词的纯数字 / 分隔数字验证码（优先级最高）
    for pattern in (_CODE_NEAR_NUM_RE, _CODE_BEFORE_RE):
        for m in pattern.finditer(combined):
            prefix = combined[max(0, m.start(1) - 24):m.start(1)]
            cand = _clean_otp_candidate(m.group(1), prefix_context=prefix)
            if cand:
                return cand

    # 2) 独立成行的验证码（适配 GitHub / OpenAI / Apple / Cloudflare / Stripe 多行模板）
    tail = combined[max(0, trig.start() - 120):]
    for line in tail.splitlines()[:20]:
        m = _CODE_STANDALONE_LINE_RE.match(line.strip())
        if m:
            cand = _clean_otp_candidate(m.group(1))
            if cand:
                return cand

    # 3) 显式标注的字母数字混合验证码（如 Steam Guard / AWS）
    for m_alnum in _CODE_NEAR_ALNUM_RE.finditer(combined):
        prefix = combined[max(0, m_alnum.start(1) - 24):m_alnum.start(1)]
        cand = _clean_otp_candidate(m_alnum.group(1), prefix_context=prefix)
        if cand:
            return cand
    return ""


# =========================
# 智能邮件语义标签分类
# =========================

_SECURITY_RE = re.compile(
    r"(异地登录|新设备登录|密码重置|密码修改|安全警报|安全提醒|异常登录|"
    r"security\s*alert|new\s*sign[\s-]*in|password\s*reset|suspicious\s*activity|unusual\s*sign[\s-]*in)",
    re.IGNORECASE,
)
_BILLING_RE = re.compile(
    r"(电子发票|账单|收据|扣款成功|支付成功|续费提醒|信用卡账单|"
    r"\binvoice\b|\breceipt\b|payment\s*(?:received|confirmed|failed)|billing\s*statement)",
    re.IGNORECASE,
)
_ALERT_RE = re.compile(
    r"(告警|报警|故障|宕机|磁盘已满|服务异常|ci\s*failed|build\s*failed|incident|outage|critical\s*alert)",
    re.IGNORECASE,
)


def classify_email_tags(
    subject: str,
    body: str,
    code: str = "",
    attachments: Optional[List[str]] = None,
) -> List[str]:
    """根据主题、正文与提取结果生成轻量语义标签。"""
    tags: List[str] = []
    hay = f"{subject}\n{body[:800]}"
    if code:
        tags.append("验证码")
    if _SECURITY_RE.search(hay):
        tags.append("安全提醒")
    if _ALERT_RE.search(hay):
        tags.append("系统告警")
    if _BILLING_RE.search(hay):
        tags.append("账单发票")
    if attachments:
        tags.append("含附件")
    return tags[:3]
