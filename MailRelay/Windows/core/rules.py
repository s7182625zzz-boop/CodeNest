#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
过滤、免打扰、智能内容路由规则引擎与模拟测试沙盒（纯 Python 标准库）
- 支持子串、通配符 (* / ?) 与正则 (/pattern/ 或 /pattern/i) 匹配
- 支持三级路由决策：智能内容路由规则 > 单邮箱独立分流 > 全局默认发送出口
- 提供 dry_run_routing() 沙盒，无需真实发信即可预览过滤结果、验证码提取与最终出口
"""

from __future__ import annotations

from datetime import datetime
import fnmatch
import re
from typing import Any, Dict, List, Optional, Tuple

from core.channels import ensure_channels_in_config
from core.mime_parser import classify_email_tags, extract_verification_code


def _pattern_matches(pattern: str, text: str) -> bool:
    """支持三种匹配模式：
    1) /regex/ 或 /regex/i 正则表达式
    2) 含 * 或 ? 的大小写不敏感通配符
    3) 常规大小写不敏感子串
    """
    pat = (pattern or "").strip()
    if not pat:
        return False
    if len(pat) >= 3 and pat.startswith("/"):
        last_slash = pat.rfind("/")
        if last_slash > 0:
            body = pat[1:last_slash]
            flags_str = pat[last_slash + 1:]
            flags = re.IGNORECASE if ("i" in flags_str.lower() or not flags_str) else 0
            try:
                return bool(re.search(body, text, flags))
            except re.error:
                return False
    low_pat = pat.lower()
    low_text = text.lower()
    if "*" in low_pat or "?" in low_pat:
        return fnmatch.fnmatchcase(low_text, f"*{low_pat}*")
    return low_pat in low_text


def is_in_quiet_hours(quiet_spec: str, now: Optional[datetime] = None) -> bool:
    """检查指定时间是否处于免打扰时段，例如 '23:30-07:30'。"""
    spec = (quiet_spec or "").strip()
    if not spec or "-" not in spec:
        return False
    try:
        start_s, end_s = [p.strip() for p in spec.split("-", 1)]
        sh, sm = [int(x) for x in start_s.split(":", 1)]
        eh, em = [int(x) for x in end_s.split(":", 1)]
        dt = now or datetime.now()
        cur = dt.hour * 60 + dt.minute
        start = sh * 60 + sm
        end = eh * 60 + em
        if start == end:
            return False
        if start < end:
            return start <= cur < end
        return cur >= start or cur < end
    except Exception:
        return False


def match_filters(
    filters: Dict[str, Any],
    sender_display: str,
    sender_addr: str,
    subject: str,
    body: str,
    attachments: Optional[List[str]] = None,
) -> Tuple[bool, str]:
    """返回 (是否允许转发, 跳过原因)。支持子串、通配符与 /regex/。"""
    if not filters:
        return True, ""

    sender_hay = f"{sender_display} {sender_addr}"
    att_text = " ".join(attachments or [])
    text_hay = f"{subject}\n{body}\n{att_text}"

    include_senders = [str(s).strip() for s in filters.get("include_senders", []) if str(s).strip()]
    exclude_senders = [str(s).strip() for s in filters.get("exclude_senders", []) if str(s).strip()]
    include_keywords = [str(k).strip() for k in filters.get("include_keywords", []) if str(k).strip()]
    exclude_keywords = [str(k).strip() for k in filters.get("exclude_keywords", []) if str(k).strip()]

    if include_senders and not any(_pattern_matches(s, sender_hay) for s in include_senders):
        return False, "未命中发件人白名单"
    for s in exclude_senders:
        if _pattern_matches(s, sender_hay):
            return False, f"命中发件人黑名单 ({s})"
    if include_keywords and not any(_pattern_matches(k, text_hay) for k in include_keywords):
        return False, "未命中关键词白名单"
    for k in exclude_keywords:
        if _pattern_matches(k, text_hay):
            return False, f"命中关键词屏蔽 ({k})"
    return True, ""


def resolve_target_channels(account: Dict[str, Any], global_cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    """解析邮箱的基础目标发送通道（单邮箱独立分流 > 全局默认单选出口）。"""
    all_channels = ensure_channels_in_config(global_cfg)
    enabled_channels = [ch for ch in all_channels if ch.get("enabled", True)]

    chosen_ids = account.get("channel_ids")
    if isinstance(chosen_ids, list) and len(chosen_ids) > 0:
        id_set = {str(cid) for cid in chosen_ids}
        targets = [ch for ch in enabled_channels if str(ch.get("id")) in id_set]
    else:
        def_id = str(global_cfg.get("default_channel_id") or "").strip()
        if def_id == "__ALL__":
            targets = list(enabled_channels)
        else:
            def_ch = next((ch for ch in enabled_channels if str(ch.get("id")) == def_id), None)
            if def_ch is not None:
                targets = [def_ch]
            elif not def_id and enabled_channels:
                targets = [enabled_channels[0]]
            else:
                targets = []

    override_bark = (account.get("bark_url") or "").strip()
    if override_bark and "你的专属Key" not in override_bark:
        has_same = any(ch.get("type") == "bark" and (ch.get("url") or "").strip() == override_bark for ch in targets)
        if not has_same:
            targets.append(
                {
                    "id": "ch_acc_bark_override",
                    "name": "独立Bark",
                    "type": "bark",
                    "enabled": True,
                    "url": override_bark,
                    "level": account.get("bark_level") or "active",
                    "sound": account.get("bark_sound") or "",
                    "proxy": account.get("bark_proxy") or "",
                }
            )
    return targets


def sanitize_routing_rule(raw: Dict[str, Any], idx: int = 0) -> Dict[str, Any]:
    """规范化单条智能内容路由规则。"""
    rid = str(raw.get("id") or f"rule_{idx}_{int(datetime.now().timestamp() * 1000)}").strip()
    match_type = str(raw.get("match_type") or "keyword").strip().lower()
    if match_type not in ("has_code", "sender", "subject", "keyword", "has_attachment"):
        match_type = "keyword"
    action = str(raw.get("action") or "route").strip().lower()
    if action not in ("route", "drop"):
        action = "route"
    cids = [str(x).strip() for x in (raw.get("channel_ids") or []) if str(x).strip()]
    return {
        "id": rid,
        "name": str(raw.get("name") or "").strip() or f"规则 {idx + 1}",
        "enabled": bool(raw.get("enabled", True)),
        "account_email": str(raw.get("account_email") or "").strip(),  # 空表示所有邮箱生效
        "match_type": match_type,
        "pattern": str(raw.get("pattern") or "").strip(),
        "action": action,
        "channel_ids": cids,
        "bark_level": str(raw.get("bark_level") or "").strip(),
    }


def evaluate_content_routing_rules(
    rules: List[Dict[str, Any]],
    global_cfg: Dict[str, Any],
    *,
    account_email: str,
    sender_display: str,
    sender_addr: str,
    subject: str,
    body: str,
    code: str,
    attachments: List[str],
) -> Tuple[Optional[str], Optional[List[Dict[str, Any]]], str, str]:
    """按顺序评估内容路由规则，命中第一条后返回：
    (action: 'route'|'drop'|None, target_channels|None, rule_name, bark_level_override)
    """
    if not rules:
        return None, None, "", ""

    all_channels = ensure_channels_in_config(global_cfg)
    enabled_by_id = {str(c.get("id")): c for c in all_channels if c.get("enabled", True)}
    enabled_list = list(enabled_by_id.values())

    sender_hay = f"{sender_display} {sender_addr}"
    full_hay = f"{subject}\n{body}"

    for raw_rule in rules:
        if not isinstance(raw_rule, dict) or not raw_rule.get("enabled", True):
            continue
        scope_email = (raw_rule.get("account_email") or "").strip().lower()
        if scope_email and scope_email != (account_email or "").strip().lower():
            continue

        mtype = (raw_rule.get("match_type") or "keyword").strip().lower()
        pat = (raw_rule.get("pattern") or "").strip()
        matched = False
        if mtype == "has_code":
            matched = bool(code)
        elif mtype == "has_attachment":
            matched = len(attachments) > 0
        elif mtype == "sender":
            matched = bool(pat) and _pattern_matches(pat, sender_hay)
        elif mtype == "subject":
            matched = bool(pat) and _pattern_matches(pat, subject)
        elif mtype == "keyword":
            matched = bool(pat) and _pattern_matches(pat, full_hay)

        if not matched:
            continue

        rname = str(raw_rule.get("name") or "内容规则").strip()
        action = (raw_rule.get("action") or "route").strip().lower()
        if action == "drop":
            return "drop", [], rname, ""

        cids = [str(c) for c in (raw_rule.get("channel_ids") or []) if str(c)]
        if "__ALL__" in cids:
            targets = list(enabled_list)
        else:
            targets = [enabled_by_id[cid] for cid in dict.fromkeys(cids) if cid in enabled_by_id]
        if targets:
            return "route", targets, rname, str(raw_rule.get("bark_level") or "").strip()
        # A matched, unavailable private route must never fall through to another recipient.
        return "drop", [], rname + "（指定通道不可用）", ""
    return None, None, "", ""


def dry_run_routing(
    global_cfg: Dict[str, Any],
    *,
    account_index: Optional[int],
    sender: str,
    subject: str,
    body: str,
    attachments: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """路由与过滤沙盒模拟：不发任何网络请求，精确返回命中的规则、验证码、标签与目标通道。"""
    accounts = global_cfg.get("accounts") or []
    raw_acc: Dict[str, Any] = {}
    if account_index is not None and 0 <= account_index < len(accounts):
        raw_acc = accounts[account_index]
    elif accounts:
        raw_acc = next((a for a in accounts if a.get("enabled")), accounts[0])

    att_list = [a.strip() for a in (attachments or []) if a.strip()]
    code = extract_verification_code(subject, body) if raw_acc.get("extract_code", True) else ""
    tags = classify_email_tags(subject, body, code=code, attachments=att_list)

    g_filters = global_cfg.get("global_filters") or {}
    a_filters = raw_acc.get("filters") or {}
    merged_filters = {
        "include_senders": a_filters.get("include_senders", []),
        "exclude_senders": list(g_filters.get("exclude_senders", [])) + list(a_filters.get("exclude_senders", [])),
        "include_keywords": a_filters.get("include_keywords", []),
        "exclude_keywords": list(g_filters.get("exclude_keywords", [])) + list(a_filters.get("exclude_keywords", [])),
    }

    ok, filter_reason = match_filters(merged_filters, sender, sender.lower(), subject, body, att_list)
    if not ok:
        return {
            "would_push": False,
            "decision": "filtered",
            "reason": filter_reason,
            "code": code,
            "tags": tags,
            "target_channels": [],
            "account_name": raw_acc.get("name") or raw_acc.get("email") or "默认邮箱",
        }

    quiet_spec = raw_acc.get("quiet_hours") if "quiet_hours" in raw_acc else global_cfg.get("quiet_hours", "")
    bypass_code = bool(raw_acc.get("bypass_quiet_on_code", global_cfg.get("bypass_quiet_on_code", True)))
    if is_in_quiet_hours(str(quiet_spec or "")) and not (code and bypass_code):
        return {
            "would_push": False,
            "decision": "quiet_hours",
            "reason": f"当前处于免打扰时段 ({quiet_spec})",
            "code": code,
            "tags": tags,
            "target_channels": [],
            "account_name": raw_acc.get("name") or raw_acc.get("email") or "默认邮箱",
        }

    rule_action, rule_targets, rule_name, bark_lv = evaluate_content_routing_rules(
        global_cfg.get("routing_rules") or [],
        global_cfg,
        account_email=str(raw_acc.get("email") or ""),
        sender_display=sender,
        sender_addr=sender.lower(),
        subject=subject,
        body=body,
        code=code,
        attachments=att_list,
    )
    if rule_action == "drop":
        return {
            "would_push": False,
            "decision": "rule_drop",
            "reason": f"命中内容规则「{rule_name}」（拦截不转发）",
            "code": code,
            "tags": tags,
            "target_channels": [],
            "account_name": raw_acc.get("name") or raw_acc.get("email") or "默认邮箱",
        }

    if rule_action == "route" and rule_targets:
        targets = rule_targets
        route_reason = f"命中智能内容规则「{rule_name}」"
    else:
        targets = resolve_target_channels(raw_acc, global_cfg)
        if raw_acc.get("channel_ids"):
            route_reason = "命中该邮箱的独立分流配置"
        elif str(global_cfg.get("default_channel_id") or "") == "__ALL__":
            route_reason = "跟随全局默认（全部已启用通道群发）"
        else:
            route_reason = "跟随全局默认发送出口"

    return {
        "would_push": len(targets) > 0,
        "decision": "push" if targets else "no_channel",
        "reason": route_reason if targets else "没有可用的已启用发送通道",
        "code": code,
        "tags": tags,
        "bark_level_override": bark_lv,
        "target_channels": [{"id": c.get("id"), "name": c.get("name"), "type": c.get("type")} for c in targets],
        "account_name": raw_acc.get("name") or raw_acc.get("email") or "默认邮箱",
    }
