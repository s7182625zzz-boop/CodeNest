#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
多邮箱实时监控协调器与异步持久化投递工作器（纯 Python 标准库）
- 差异化热重载 (Diff-Based Hot-Reload)：仅重建连接参数发生变化的邮箱 Worker，切默认通道/改规则零断线
- 采集与投递解耦：IMAP Worker 原子写入 SQLite + 投递队列，DeliveryWorker 异步送达并按指数退避重试
- 休眠唤醒快速恢复：支持 Windows WM_POWERBROADCAST 通知立即重建半开 TCP 连接
- 完整安全闭环：支持 Windows DPAPI 静态加密、编辑时无感保留未改动密钥、前端零明文暴露
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import copy
from datetime import datetime
import email
import hashlib
import json
import logging
import os
import uuid
from pathlib import Path
import shutil
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from core import __version__
from core.channels import (
    CHANNEL_META,
    default_guard_registry,
    deliver_to_channel_once,
    dispatch_event_to_channels,
    ensure_channels_in_config,
    send_to_channel,
)
from core.crypto import (
    ACCOUNT_SECRET_FIELDS,
    CHANNEL_SECRET_FIELDS,
    decrypt_config_in_memory,
    encrypt_config_for_disk,
    inspect_disk_encryption_status,
    is_dpapi_available,
    merge_preserved_secrets,
    redact_config_for_ui,
)
from core.imap_client import (
    DOMAIN_TO_PROVIDER,
    PROVIDER_PRESETS,
    PersistentIMAPSession,
    connect_imap,
    fetch_raw_email,
    prefetch_small_messages,
    fetch_recent_window,
    friendly_hint,
    get_baseline_uid_o1,
    get_latest_uid_o1,
    list_folders,
    save_oauth_token_file,
    search_uids,
    select_folder,
    token_path_for,
)
from core.metrics import LatencyTracker, run_system_diagnostics
from core.mime_parser import (
    classify_email_tags,
    decode_mime_header,
    extract_attachments,
    extract_body_text,
    extract_verification_code,
    parse_sender,
)
from core.net import detect_system_proxy, http_request_json, resolve_effective_proxy
from core.rules import (
    dry_run_routing,
    evaluate_content_routing_rules,
    is_in_quiet_hours,
    match_filters,
    resolve_target_channels,
    sanitize_routing_rule,
)
from core.storage import RelayStorage, route_digest

logger = logging.getLogger("mail_forwarder")


def resolve_account_settings(account: Dict[str, Any], global_cfg: Dict[str, Any]) -> Dict[str, Any]:
    addr = (account.get("email") or "").strip()
    provider = (account.get("provider") or "auto").strip().lower()
    if provider == "auto" and "@" in addr:
        domain = addr.rsplit("@", 1)[1].lower()
        provider = DOMAIN_TO_PROVIDER.get(domain, "custom")

    preset = PROVIDER_PRESETS.get(provider, PROVIDER_PRESETS["custom"])
    imap_host = (account.get("imap_host") or preset.get("imap_host") or "").strip()
    imap_port = int(account.get("imap_port") or preset.get("imap_port") or 993)
    use_ssl = bool(account.get("use_ssl", preset.get("use_ssl", True)))
    send_imap_id = bool(
        account.get(
            "send_imap_id",
            preset.get("send_imap_id", False)
            or imap_host.lower().endswith(("163.com", "126.com", "yeah.net")),
        )
    )
    auth_type = (account.get("auth_type") or preset.get("default_auth_type") or "password").strip().lower()

    acc_proxy = (account.get("proxy") or "").strip()
    if acc_proxy.lower() in ("direct", "none"):
        proxy = "direct"
    elif acc_proxy and acc_proxy.lower() != "inherit":
        proxy = acc_proxy
    else:
        proxy = (global_cfg.get("proxy") or "").strip()

    bark_cfg = global_cfg.get("bark", {})
    # Legacy global Bark is migrated to a normal channel. Only a per-account
    # URL is an explicit extra destination.
    bark_url = (account.get("bark_url") or "").strip()
    bark_proxy = (account.get("bark_proxy") if "bark_proxy" in account else bark_cfg.get("proxy", "")) or ""

    name = (account.get("name") or addr or "未命名邮箱").strip()
    bark_group = (account.get("bark_group") or f"邮件-{name}").strip()
    bark_level = (account.get("bark_level") or bark_cfg.get("level") or "active").strip()
    bark_sound = (account.get("bark_sound") or bark_cfg.get("sound") or "").strip()
    bark_icon = (account.get("bark_icon") or bark_cfg.get("icon") or "").strip()
    poll_interval = max(5, int(account.get("poll_interval") or global_cfg.get("poll_interval_seconds") or 15))
    folders = account.get("folders") or ["INBOX"]
    if isinstance(folders, str):
        folders = [folders]

    g_filters = global_cfg.get("global_filters") or {}
    a_filters = account.get("filters") or {}
    merged_filters = {
        "include_senders": a_filters.get("include_senders", []),
        "exclude_senders": list(g_filters.get("exclude_senders", [])) + list(a_filters.get("exclude_senders", [])),
        "include_keywords": a_filters.get("include_keywords", []),
        "exclude_keywords": list(g_filters.get("exclude_keywords", [])) + list(a_filters.get("exclude_keywords", [])),
    }

    target_channels = resolve_target_channels(account, global_cfg)

    return {
        "name": name,
        "email": addr,
        "username": (account.get("username") or addr).strip(),
        "password": (account.get("password") or "").strip(),
        "provider": provider,
        "auth_type": auth_type,
        "oauth2_client_id": (account.get("oauth2_client_id") or "").strip(),
        "oauth2_tenant": (account.get("oauth2_tenant") or "consumers").strip(),
        "imap_host": imap_host,
        "imap_port": imap_port,
        "use_ssl": use_ssl,
        "send_imap_id": send_imap_id,
        "proxy": proxy,
        "bark_url": bark_url,
        "bark_proxy": bark_proxy.strip(),
        "bark_group": bark_group,
        "bark_level": bark_level,
        "bark_sound": bark_sound,
        "bark_icon": bark_icon,
        "channel_ids": list(account.get("channel_ids") or []),
        "target_channels": target_channels,
        "poll_interval": poll_interval,
        "folders": folders,
        "mark_as_read": bool(account.get("mark_as_read", False)),
        "extract_code": bool(account.get("extract_code", True)),
        "body_max_chars": int(account.get("body_max_chars") or global_cfg.get("body_max_chars") or 240),
        "max_push_per_poll": int(account.get("max_push_per_poll") or global_cfg.get("max_push_per_poll") or 10),
        "quiet_hours": (account.get("quiet_hours") if "quiet_hours" in account else global_cfg.get("quiet_hours", "")) or "",
        "bypass_quiet_on_code": bool(account.get("bypass_quiet_on_code", global_cfg.get("bypass_quiet_on_code", True))),
        "filters": merged_filters,
    }


def mail_identity(address, state_key, validity, uid, mid, raw):
    if not mid:
        return f"{state_key}::{validity}::{uid}"
    # Some systems reuse Message-ID for unrelated notifications.
    digest = hashlib.sha256(raw).hexdigest()
    return f"{address.lower()}::{mid}::{digest}"


def prepare_email_event(
    acc: Dict[str, Any],
    global_cfg: Dict[str, Any],
    raw_bytes: bytes,
    *,
    parsed_message=None,
    force_push: bool = False,
) -> Tuple[bool, Dict[str, Any], List[Dict[str, Any]], Dict[str, Any]]:
    """解析邮件并评估过滤、免打扰与内容路由规则。
    返回 (should_push, event_meta, target_channels, acc_overrides)。
    """
    msg = parsed_message if parsed_message is not None else email.message_from_bytes(raw_bytes)
    sender_display, sender_addr = parse_sender(msg)
    subject = decode_mime_header(msg.get("Subject")) or "(无主题)"
    body_text = extract_body_text(msg)
    attachments = extract_attachments(msg)

    # 超大邮件轻量拉取模式下，保留从 BODYSTRUCTURE 提取的附件清单
    large_att_hdr = (msg.get("X-MF-Large-Attachments") or "").strip()
    if large_att_hdr and not attachments:
        attachments = [decode_mime_header(x.strip()) for x in large_att_hdr.split(",") if x.strip()]

    code = extract_verification_code(subject, body_text) if acc["extract_code"] else ""
    tags = classify_email_tags(subject, body_text, code=code, attachments=attachments)

    max_chars = acc["body_max_chars"]
    summary = body_text[:max_chars] + ("…" if len(body_text) > max_chars else "")
    full_body = body_text[:4000] + ("\n…（正文过长，已截断）" if len(body_text) > 4000 else "")

    ev_id = f"ev_{uuid.uuid4().hex}"
    meta: Dict[str, Any] = {
        "id": ev_id,
        "_protect_content": bool(global_cfg.get("protect_content")),
        "account": acc["name"],
        "email": acc["email"],
        "group": acc["bark_group"],
        "sender": sender_display,
        "subject": subject,
        "code": code,
        "tags": tags,
        "attachments": attachments,
        "summary": summary,
        "full_body": full_body,
        "pushed": False,
        "filter_reason": "",
        "route_reason": "",
        "sent_channels": [],
        "failed_channels": [],
        "detail": "",
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }

    acc_overrides = {
        "bark_group": acc["bark_group"],
        "bark_level": acc["bark_level"],
        "bark_sound": acc["bark_sound"],
        "bark_icon": acc["bark_icon"],
    }

    if not force_push:
        ok, reason = match_filters(acc["filters"], sender_display, sender_addr, subject, body_text, attachments)
        if not ok:
            meta["filter_reason"] = reason
            meta["detail"] = f"已过滤({reason}): {subject}"
            return False, meta, [], acc_overrides

        if is_in_quiet_hours(acc["quiet_hours"]) and not (code and acc["bypass_quiet_on_code"]):
            meta["filter_reason"] = "免打扰时段"
            meta["detail"] = f"免打扰时段跳过: {subject}"
            return False, meta, [], acc_overrides

    # 评估智能内容路由规则（即使在单邮箱未单独指定时也能按验证码/发件人/关键词精准分流）
    rule_action, rule_targets, rule_name, bark_lv = evaluate_content_routing_rules(
        global_cfg.get("routing_rules") or [],
        global_cfg,
        account_email=acc["email"],
        sender_display=sender_display,
        sender_addr=sender_addr,
        subject=subject,
        body=body_text,
        code=code,
        attachments=attachments,
    )
    if not force_push and rule_action == "drop":
        meta["filter_reason"] = f"规则拦截({rule_name})"
        meta["detail"] = f"已由内容规则「{rule_name}」拦截: {subject}"
        return False, meta, [], acc_overrides

    if rule_action == "route" and rule_targets:
        targets = rule_targets
        meta["route_reason"] = f"智能规则：{rule_name}"
        if bark_lv:
            acc_overrides["bark_level"] = bark_lv
    else:
        targets = resolve_target_channels(acc, global_cfg)
        if acc.get("channel_ids"):
            meta["route_reason"] = "单邮箱独立分流"
        else:
            meta["route_reason"] = "全局默认出口"

    return True, meta, targets, acc_overrides


def load_config_file(path: Path) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """读取磁盘配置文件，返回 (raw_disk_cfg, decrypted_runtime_cfg)。"""
    if not path.exists():
        raise FileNotFoundError(f"找不到配置文件: {path}")
    try:
        raw_cfg = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"配置文件 JSON 格式有误（第 {exc.lineno} 行第 {exc.colno} 列）: {exc.msg}"
        ) from exc
    plain_cfg = decrypt_config_in_memory(raw_cfg)
    return raw_cfg, plain_cfg


class _AccountWorkerHandle:
    def __init__(
        self,
        key: str,
        index: int,
        fingerprint: str,
        stop_ev: threading.Event,
        wake_ev: threading.Event,
        thread: threading.Thread,
    ) -> None:
        self.key = key
        self.index = index
        self.fingerprint = fingerprint
        self.stop_ev = stop_ev
        self.wake_ev = wake_ev
        self.thread = thread


class MonitorManager:
    """生产级多邮箱监控与异步投递管理器。"""

    def __init__(
        self,
        config_path: Path,
        state_path: Path,
        *,
        db_path: Optional[Path] = None,
        history_path: Optional[Path] = None,
        token_dir: Optional[Path] = None,
        providers_meta: Optional[List[Dict[str, Any]]] = None,
        on_status_change: Optional[Callable[[], None]] = None,
        on_new_mail: Optional[Callable[[Dict[str, Any]], None]] = None,
        autostart_checker: Optional[Callable[[], bool]] = None,
    ) -> None:
        self.config_path = Path(config_path)
        self.state_path = Path(state_path)
        self.base_dir = self.config_path.resolve().parent
        self.token_dir = Path(token_dir) if token_dir else (self.base_dir / "tokens")
        self.db_path = Path(db_path) if db_path else (self.base_dir / "data.db")
        self.history_path = Path(history_path) if history_path else (self.base_dir / "history.json")
        self.providers_meta = providers_meta or []
        self._on_status_change = on_status_change
        self._on_new_mail = on_new_mail
        self._autostart_checker = autostart_checker or (lambda: False)

        self._lock = threading.RLock()
        self._state_cond = threading.Condition(self._lock)
        self._state_version = 1
        self._last_event_kind = "init"
        self._streams_closed = False
        self._sse_clients = 0

        self.storage = RelayStorage(
            self.db_path,
            legacy_state_path=self.state_path,
            legacy_history_path=self.history_path,
        )
        self.latency = LatencyTracker(window=60)

        self._raw_disk_config: Dict[str, Any] = {}
        self._config: Dict[str, Any] = self._load_or_init_config()
        self._running = False
        self._workers: Dict[str, _AccountWorkerHandle] = {}
        self._account_statuses: Dict[str, Dict[str, Any]] = {}
        self._total_forwarded = 0
        self._started_at = ""
        self._outlook_flows: Dict[str, Dict[str, Any]] = {}

        # 异步持久化投递工作器（常驻：即使监控暂停，手动重推/死信重试仍可立即执行）
        self._delivery_stop = threading.Event()
        self._delivery_wake = threading.Event()
        self._delivery_thread = threading.Thread(
            target=self._delivery_worker_loop,
            name="DeliveryWorker",
            daemon=True,
        )
        self._delivery_thread.start()

    # =========================
    # SSE 状态广播与生命周期
    # =========================

    def _notify_change(self, kind: str = "state", refresh_tray: bool = True) -> None:
        with self._state_cond:
            self._state_version += 1
            self._last_event_kind = kind
            self._state_cond.notify_all()
        if refresh_tray and self._on_status_change:
            try:
                self._on_status_change()
            except Exception:
                pass

    def register_sse_client(self, delta: int) -> None:
        with self._lock:
            self._sse_clients = max(0, self._sse_clients + delta)

    def close_streams(self) -> None:
        with self._state_cond:
            self._streams_closed = True
            self._state_cond.notify_all()

    def wait_for_update(self, last_ver: int, timeout: float = 18.0) -> Tuple[int, str, bool]:
        with self._state_cond:
            if not self._streams_closed and self._state_version == last_ver:
                self._state_cond.wait(timeout=timeout)
            return self._state_version, self._last_event_kind, self._streams_closed

    def shutdown(self) -> None:
        self.close_streams()
        self.stop()
        self._delivery_stop.set()
        self._delivery_wake.set()
        # Do not close SQLite while a successful delivery is committing its receipt.
        self._delivery_thread.join()
        self.storage.close()

    # =========================
    # 配置加载、保存与 DPAPI 静态加密
    # =========================

    def _load_or_init_config(self) -> Dict[str, Any]:
        if self.config_path.exists():
            raw_cfg, plain_cfg = load_config_file(self.config_path)
            ensure_channels_in_config(plain_cfg)
            if not isinstance(plain_cfg.get("routing_rules"), list):
                plain_cfg["routing_rules"] = []
            self._raw_disk_config = raw_cfg
            return plain_cfg

        default_cfg: Dict[str, Any] = {
            "bark": {"url": "", "level": "active", "sound": "", "icon": "", "proxy": ""},
            "channels": [],
            "default_channel_id": "",
            "routing_rules": [],
            "poll_interval_seconds": 15,
            "body_max_chars": 240,
            "max_push_per_poll": 10,
            "quiet_hours": "",
            "bypass_quiet_on_code": True,
            "use_imap_idle": True,
            "desktop_notify": "code",
            "auto_copy_code": False,
            "encrypt_secrets": is_dpapi_available(),
            "proxy": "",
            "log_level": "INFO",
            "global_filters": {"exclude_senders": [], "exclude_keywords": []},
            "accounts": [],
        }
        self._save_config_raw(default_cfg)
        return default_cfg

    def _save_config_raw(self, plain_cfg: Dict[str, Any]) -> None:
        # 若配置显式开启了 encrypt_secrets 或磁盘原本已加密，则写入 DPAPI 密文
        disk_status = inspect_disk_encryption_status(self._raw_disk_config)
        should_encrypt = bool(plain_cfg.get("encrypt_secrets", False)) or disk_status["encrypted_secrets"] > 0
        to_disk = encrypt_config_for_disk(plain_cfg, enable_dpapi=should_encrypt)
        tmp = self.config_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(to_disk, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.config_path)
        self._raw_disk_config = to_disk

    def encrypt_secrets_now(self, enable: bool = True) -> Dict[str, Any]:
        """一键开启/关闭 Windows DPAPI 静态加密并原子重写 config.json。"""
        if enable and not is_dpapi_available():
            raise RuntimeError("当前操作系统不支持 Windows DPAPI 加密")
        with self._lock:
            self._config["encrypt_secrets"] = bool(enable)
            to_disk = encrypt_config_for_disk(self._config, enable_dpapi=bool(enable))
            tmp = self.config_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(to_disk, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, self.config_path)
            self._raw_disk_config = to_disk
        self._notify_change("config", refresh_tray=False)
        return self.get_state_snapshot()

    def get_config(self) -> Dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._config)

    @staticmethod
    def _account_key(raw_acc: Dict[str, Any], idx: int) -> str:
        em = (raw_acc.get("email") or "").strip().lower()
        return f"{idx}:{em}"

    def _conn_fingerprint(self, raw_acc: Dict[str, Any]) -> str:
        acc = resolve_account_settings(raw_acc, self._config)
        sig = {
            "enabled": bool(raw_acc.get("enabled")),
            "email": acc["email"],
            "username": acc["username"],
            "password": acc["password"],
            "provider": acc["provider"],
            "auth_type": acc["auth_type"],
            "oauth2_client_id": acc["oauth2_client_id"],
            "oauth2_tenant": acc["oauth2_tenant"],
            "imap_host": acc["imap_host"],
            "imap_port": acc["imap_port"],
            "use_ssl": acc["use_ssl"],
            "send_imap_id": acc["send_imap_id"],
            "proxy": acc["proxy"],
            "folders": acc["folders"],
            "mark_as_read": acc["mark_as_read"],
            "poll_interval": acc["poll_interval"],
            "use_imap_idle": bool(self._config.get("use_imap_idle", True)),
        }
        return json.dumps(sig, sort_keys=True, ensure_ascii=False)

    def is_running(self) -> bool:
        with self._lock:
            return self._running

    # =========================
    # 差异化热重载与监控启停
    # =========================

    def _spawn_worker_locked(self, idx: int, raw_acc: Dict[str, Any]) -> None:
        key = self._account_key(raw_acc, idx)
        fp = self._conn_fingerprint(raw_acc)
        stop_ev = threading.Event()
        wake_ev = threading.Event()
        acc_name = (raw_acc.get("name") or raw_acc.get("email") or f"acc-{idx}")[:18]
        prev_fwd = int(self._account_statuses.get(key, {}).get("forwarded_count", 0))
        self._account_statuses[key] = {
            "status": "connecting",
            "mode": "poll",
            "last_poll_at": "",
            "last_error": "",
            "latency_ms": None,
            "forwarded_count": prev_fwd,
        }
        t = threading.Thread(
            target=self._worker_loop,
            args=(key, idx, stop_ev, wake_ev),
            name=acc_name,
            daemon=True,
        )
        handle = _AccountWorkerHandle(key, idx, fp, stop_ev, wake_ev, t)
        self._workers[key] = handle
        t.start()

    def start(self) -> Tuple[bool, str]:
        with self._lock:
            if self._running:
                return True, "监控已在运行中"

            active_channels = [ch for ch in ensure_channels_in_config(self._config) if ch.get("enabled", True)]
            if not active_channels:
                return False, "请先在「发送通道」中添加并启用至少 1 个通道（如 Bark / 飞书 / 企业微信等）"

            enabled_pairs = [
                (idx, acc) for idx, acc in enumerate(self._config.get("accounts", [])) if acc.get("enabled")
            ]
            if not enabled_pairs:
                return False, "请至少启用 1 个邮箱后再启动监控"

            self._workers = {}
            self._account_statuses = {}
            self._running = True
            self._started_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

            logger.info("========== 生产级长连接监控已启动（共 %d 个启用邮箱）==========", len(enabled_pairs))
            for idx, raw_acc in enabled_pairs:
                self._spawn_worker_locked(idx, raw_acc)

        self._notify_change("state")
        return True, f"监控已启动（{len(enabled_pairs)} 个邮箱）"

    def stop(self) -> Tuple[bool, str]:
        with self._lock:
            if not self._running:
                return True, "监控当前已停止"
            handles = list(self._workers.values())
            self._workers.clear()
            self._running = False
            for h in handles:
                h.stop_ev.set()
                h.wake_ev.set()
            for st in self._account_statuses.values():
                st["status"] = "stopped"

        for h in handles:
            h.thread.join(timeout=3.0)
        logger.info("监控已停止。")
        self._notify_change("state")
        return True, "监控已停止"

    def reconcile_workers_if_running(self) -> None:
        """差异化热重载：仅重启连接指纹变化的邮箱，切换默认通道/过滤规则/路由规则零断线！"""
        to_join: List[threading.Thread] = []
        with self._lock:
            if not self._running:
                return
            active_channels = [ch for ch in ensure_channels_in_config(self._config) if ch.get("enabled", True)]
            desired_pairs = [
                (idx, acc) for idx, acc in enumerate(self._config.get("accounts", [])) if acc.get("enabled")
            ]
            if not active_channels or not desired_pairs:
                pass  # 下方停掉监控
            else:
                desired_map: Dict[str, Tuple[int, Dict[str, Any], str]] = {}
                for idx, raw_acc in desired_pairs:
                    key = self._account_key(raw_acc, idx)
                    desired_map[key] = (idx, raw_acc, self._conn_fingerprint(raw_acc))

                # 停止已移除或连接配置发生变化的旧 Worker
                for key in list(self._workers.keys()):
                    handle = self._workers[key]
                    desired = desired_map.get(key)
                    if desired is None or desired[2] != handle.fingerprint:
                        handle.stop_ev.set()
                        handle.wake_ev.set()
                        to_join.append(handle.thread)
                        del self._workers[key]
                        if desired is None:
                            self._account_statuses.pop(key, None)

                # 启动新增或刚重启的 Worker
                restarted = 0
                for key, (idx, raw_acc, _) in desired_map.items():
                    if key not in self._workers:
                        self._spawn_worker_locked(idx, raw_acc)
                        restarted += 1

                if restarted or to_join:
                    logger.info("差异化热重载完成：更新 %d 个邮箱连接，其余健康长连接保持不断线。", max(restarted, len(to_join)))
                return

        # 没有可用通道或邮箱时自动停止
        self.stop()
        for t in to_join:
            t.join(timeout=2.0)

    def notify_power_resume(self) -> None:
        """Windows 休眠唤醒时立即唤醒全部 IMAP Worker 探活/重建连接。"""
        with self._lock:
            if not self._running:
                return
            handles = list(self._workers.values())
        logger.info("收到系统唤醒通知，正在校验 %d 个邮箱的 IMAP 长连接...", len(handles))
        for h in handles:
            h.wake_ev.set()
        self._delivery_wake.set()

    def trigger_poll_now(self, account_index: Optional[int] = None) -> Tuple[bool, str]:
        with self._lock:
            if not self._running:
                return False, "当前未启动监控，请先点击「启动监控」"
            if account_index is not None:
                idx = int(account_index)
                target = next((h for h in self._workers.values() if h.index == idx), None)
                if target is None:
                    return False, "该邮箱当前未在监控中"
                target.wake_ev.set()
                accs = self._config.get("accounts", [])
                aname = (accs[idx].get("name") or accs[idx].get("email")) if 0 <= idx < len(accs) else f"#{idx}"
                logger.info("收到单邮箱刷新指令，立即重连检查 [%s]。", aname)
                return True, f"已立即唤醒「{aname}」检查新邮件"
            handles = list(self._workers.values())
            for h in handles:
                h.wake_ev.set()
        logger.info("收到手动刷新指令，已立即唤醒 %d 个邮箱检查新邮件。", len(handles))
        return True, f"已触发 {len(handles)} 个邮箱立即检查新邮件！"

    # =========================
    # IMAP 采集 Worker（与投递解耦）
    # =========================

    def _current_acc_snapshot(self, idx: int) -> Optional[Tuple[Dict[str, Any], Dict[str, Any]]]:
        with self._lock:
            accs = self._config.get("accounts", [])
            if not (0 <= idx < len(accs)):
                return None
            cfg_copy = copy.deepcopy(self._config)
            return resolve_account_settings(accs[idx], cfg_copy), cfg_copy

    def _poll_account_once_queued(
        self,
        key: str,
        idx: int,
        session: PersistentIMAPSession,
        wake_ev=None, stop_ev=None,
    ) -> int:
        """采集指定邮箱的新邮件，原子写入 SQLite 与投递队列，返回入队邮件数。"""
        snap = self._current_acc_snapshot(idx)
        if snap is None:
            return 0
        acc, cfg_now = snap
        if self._account_key(acc, idx) != key or (stop_ev and stop_ev.is_set()):
            return 0
        session.acc = acc
        conn = session.ensure_connected()
        ingested = 0
        backlog = False

        for folder in acc["folders"]:
            state_key = f"{acc['email'].lower()}::{folder}"
            uidvalidity, uidnext, exists_count = select_folder(conn, folder, readonly=not acc["mark_as_read"])
            if stop_ev is not None and stop_ev.is_set():
                return ingested
            prev = self.storage.get_folder_state(state_key)

            if prev is None or (uidvalidity and prev.get("uidvalidity") and prev["uidvalidity"] != uidvalidity):
                baseline_uid = get_baseline_uid_o1(conn, uidnext, exists_count)
                with self.storage._write():
                    self.storage.set_folder_state(state_key, uidvalidity, baseline_uid)
                    if prev is not None:
                        self.storage.insert_event(dict(account=acc["name"], email=acc["email"],
                            subject="邮箱序号已重置，请核对收件箱", filter_reason="系统提醒",
                            summary=f"{folder} 已重新建立监控起点，重置前后的邮件请手动核对。"))
                if prev is not None:
                    logger.warning("[%s/%s] UIDVALIDITY 已变化，请核对收件箱", acc["name"], folder)
                    self._notify_change("event", refresh_tray=False)
                reason = "首次 O(1) 初始化基线" if prev is None else "邮箱 UIDVALIDITY 重置"
                logger.info(
                    "[%s/%s] %s，当前最新 UID=%d（不推送历史旧邮件，只监控此后新邮件）",
                    acc["name"],
                    folder,
                    reason,
                    baseline_uid,
                )
                continue

            last_uid = int(prev.get("last_uid", 0))
            limit = max(1, acc["max_push_per_poll"])
            window = {} if acc["mark_as_read"] else fetch_recent_window(conn, last_uid, uidnext, limit)
            candidates = window or search_uids(conn, f"UID {last_uid + 1}:*")
            new_uids = sorted({u for u in candidates if u > last_uid})
            if not new_uids:
                continue

            logger.info("[%s/%s] 发现 %d 封新邮件: UIDs=%s", acc["name"], folder, len(new_uids), new_uids)

            if len(new_uids) > limit:
                backlog = True
                skipped = len(new_uids) - limit
                logger.warning("[%s/%s] 积压 %d 封留待下一轮，本轮按顺序处理 %d 封", acc["name"], folder, skipped, limit)
                new_uids = new_uids[:limit]

            prefetched = window
            prepared = []
            for pos, uid in enumerate(new_uids):
                if stop_ev is not None and stop_ev.is_set():
                    return ingested
                if pos % 48 == 0 and not prefetched and not acc["mark_as_read"]:
                    prefetched = prefetch_small_messages(conn, new_uids[pos:pos+48])
                raw = prefetched.pop(uid, None)
                if raw is None:
                    raw = fetch_raw_email(conn, uid, mark_as_read=acc["mark_as_read"])
                if not raw:
                    raise IOError(f"邮件 UID={uid} 拉取失败，保留进度并重试")

                msg_probe = email.message_from_bytes(raw)
                mid = str(msg_probe.get("Message-ID") or "").strip()
                dedup_key = mail_identity(acc["email"], state_key, uidvalidity, uid, mid, raw)
                latest_snap = self._current_acc_snapshot(idx)
                if (latest_snap is None or self._account_key(latest_snap[0], idx) != key
                        or (stop_ev is not None and stop_ev.is_set())):
                    return ingested
                acc, cfg_now = latest_snap

                should_push, meta, targets, acc_overrides = prepare_email_event(acc, cfg_now, raw, parsed_message=msg_probe)
                if should_push and not targets:
                    meta["filter_reason"] = "无可用发送通道"
                    meta["detail"] = f"无可用发送通道，暂未推送: {meta['subject']}"
                    should_push = False

                prepared.append((uid, dedup_key, meta, targets if should_push else [], acc_overrides))
                if len(prepared) < 16 and pos+1 < len(new_uids) and new_uids[pos+1] in prefetched:
                    continue
                if stop_ev is not None and stop_ev.is_set():
                    return ingested
                accepted = self.storage.ingest_many(state_key, uidvalidity, prepared)
                prepared.clear()
                queued = sum(1 for _, send in accepted if send)
                if queued:
                    self._delivery_wake.set()
                    ingested += queued
                if accepted:
                    logger.info("[%s/%s] 已入队 %d 封，已过滤 %d 封", acc["name"], folder,
                                queued, len(accepted)-queued)
                    if not queued:
                        self._notify_change("event", refresh_tray=False)

        if backlog and wake_ev is not None:
            wake_ev.set()

        return ingested

    def _worker_loop(
        self,
        key: str,
        idx: int,
        stop_ev: threading.Event,
        wake_ev: threading.Event,
    ) -> None:
        snap = self._current_acc_snapshot(idx)
        if snap is None:
            return
        acc, _ = snap
        backoff = acc["poll_interval"]
        session = PersistentIMAPSession(acc, self.token_dir)
        eff_proxy = resolve_effective_proxy(acc["proxy"])
        proxy_desc = (
            f"跟随系统({eff_proxy or '直连'})"
            if acc["proxy"].lower() in ("system", "auto")
            else (eff_proxy or "直连")
        )
        logger.info(
            "[%s] 开始长连接监控 | 邮箱=%s | 服务器=%s:%d | 代理=%s",
            acc["name"],
            acc["email"],
            acc["imap_host"],
            acc["imap_port"],
            proxy_desc,
        )

        try:
            while not stop_ev.is_set():
                wake_ev.clear()
                t0 = time.perf_counter()
                poll_ok = False
                try:
                    self._poll_account_once_queued(key, idx, session, wake_ev, stop_ev)
                    elapsed_ms = max(1, int((time.perf_counter() - t0) * 1000))
                    self.latency.record(key, elapsed_ms)
                    poll_ok = True
                    latest = self._current_acc_snapshot(idx)
                    if latest:
                        acc, cfg_now = latest
                    else:
                        break
                    use_idle = (
                        bool(cfg_now.get("use_imap_idle", True))
                        and len(acc["folders"]) == 1
                        and session.supports_idle()
                    )
                    mode = "idle" if use_idle else "poll"
                    prev_status = ""
                    with self._lock:
                        st = self._account_statuses.get(key)
                        if st is not None:
                            prev_status = str(st.get("status") or "")
                            st["status"] = "ok"
                            st["mode"] = mode
                            st["last_poll_at"] = datetime.now().strftime("%H:%M:%S")
                            st["last_error"] = ""
                            st["latency_ms"] = elapsed_ms
                    self._notify_change("poll", refresh_tray=(prev_status != "ok"))
                    backoff = acc["poll_interval"]
                    wait_sec = acc["poll_interval"]
                except Exception as exc:
                    session.close()
                    hint = friendly_hint(acc, exc)
                    err_text = f"{exc}" + (f"（{hint}）" if hint else "")
                    logger.error("[%s] 拉取异常: %s（%d 秒后重试）", acc["name"], exc, backoff)
                    prev_status = ""
                    with self._lock:
                        st = self._account_statuses.get(key)
                        if st is not None:
                            prev_status = str(st.get("status") or "")
                            st["status"] = "error"
                            st["mode"] = "poll"
                            st["last_poll_at"] = datetime.now().strftime("%H:%M:%S")
                            st["last_error"] = err_text
                            st["latency_ms"] = None
                    self._notify_change("error", refresh_tray=(prev_status != "error"))
                    wait_sec = backoff
                    backoff = min(backoff * 2, 300)

                if stop_ev.is_set() or wake_ev.is_set():
                    continue

                if poll_ok and bool(self._config.get("use_imap_idle", True)) and len(acc["folders"]) == 1 and session.supports_idle():
                    idle_sec = min(max(acc["poll_interval"] * 6, 90), 180)
                    try:
                        reason = session.idle_wait(stop_ev, wake_ev, max_seconds=idle_sec)
                        if reason == "exists":
                            logger.info("[%s] IMAP IDLE 检测到新邮件到达，立即拉取！", acc["name"])
                            continue
                        if reason in ("stop", "wake", "timeout", "sleep_resume"):
                            continue
                        with self._lock:
                            st = self._account_statuses.get(key)
                            if st is not None:
                                st["mode"] = "poll"
                    except Exception as idle_exc:
                        logger.debug("[%s] IMAP IDLE 中断，将自动重连: %s", acc["name"], idle_exc)
                        session.close()
                        continue

                deadline = time.monotonic() + wait_sec
                while not stop_ev.is_set() and not wake_ev.is_set():
                    rem = deadline - time.monotonic()
                    if rem <= 0:
                        break
                    wake_ev.wait(min(rem, 0.5))
        finally:
            session.close()

    # =========================
    # 异步持久化投递 Worker（At-Least-Once + 指数退避 + 死信）
    # =========================

    def _find_channel_for_delivery(self, channel_id: str, event: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        cfg = self.get_config()
        channels = ensure_channels_in_config(cfg)
        found = next((c for c in channels if str(c.get("id")) == channel_id), None)
        if found is not None:
            return found if found.get("enabled", True) else None
        if channel_id in ("ch_acc_bark_override", "ch_bark_fallback"):
            acc = next(
                (a for a in cfg.get("accounts", []) if (a.get("email") or "").lower() == (event.get("email") or "").lower()),
                {},
            )
            burl = (acc.get("bark_url") or "").strip()
            if burl:
                return {"id": channel_id, "name": "Bark", "type": "bark", "enabled": True, "url": burl}
        return None

    def _delivery_worker_loop(self) -> None:
        # Only this dispatcher mutates active. A channel stays reserved through
        # the receipt commit, including while its network request is running.
        active = {}
        notified_events = {}
        workers = 16
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="RelaySend") as pool:
            while not self._delivery_stop.is_set():
                self._delivery_wake.clear()
                try:
                    for cid, future in list(active.items()):
                        if future.done():
                            del active[cid]
                            future.result()
                    if len(active) < workers:
                        ready = self.storage.fetch_due_deliveries(
                            limit=workers-len(active), busy_channels=tuple(active))
                        for item in ready:
                            if self._delivery_stop.is_set():
                                break
                            cid = item["channel_id"]
                            job = pool.submit(self._deliver_one, item, notified_events)
                            active[cid] = job
                            job.add_done_callback(lambda _: self._delivery_wake.set())
                    delay = (4.0 if len(active) >= workers else
                             self.storage.next_pending_wait_seconds(4.0, tuple(active)))
                except Exception:
                    logger.exception("投递调度异常，稍后重试")
                    delay = 1.0
                if not self._delivery_stop.is_set():
                    self._delivery_wake.wait(delay)

    def _deliver_one(self, item, notified_events):
        if self._delivery_stop.is_set():
            return
        did = item["delivery_id"]
        ev_id = item["event_id"]
        cid = item["channel_id"]
        if item.get("locked"):
            self.storage.mark_delivery_failed(did, error="邮件内容已锁定，请切回原 Windows 用户重试", permanent=True)
            self._notify_change("delivery")
            return
        ch = self._find_channel_for_delivery(cid, item["event"])
        if ch is None:
            self.storage.mark_delivery_failed(did, error="目标通道已停用、删除或不存在", retry_after=None)
            self._notify_change("delivery")
            return

        if (item.get("acc_overrides") or {}).get("_target_v1") != route_digest(ch):
            self.storage.mark_delivery_failed(
                did, error="收件目标已变更或旧任务缺少目标记录，已隔离。核对后请从邮件历史手动重推。",
                permanent=True)
            self._notify_change("delivery")
            return

        res = deliver_to_channel_once(
            ch,
            item["event"],
            acc_overrides=item.get("acc_overrides"),
            guard=default_guard_registry,
        )
        if res.circuit_open:
            self.storage.defer_delivery(did, res.retry_after, res.error)
            self._notify_change("delivery")
            return
        if res.ok:
            self.storage.mark_delivery_sent(did, latency_ms=res.latency_ms, http_status=res.http_status)
            with self._lock:
                self._total_forwarded += 1
                em = (item["event"].get("email") or "").lower()
                for k, st in self._account_statuses.items():
                    if k.endswith(":" + em):
                        st["forwarded_count"] = int(st.get("forwarded_count", 0)) + 1
            logger.info(
                "通道 [%s] 送达成功 (%dms): %s",
                ch.get("name") or ch.get("type"),
                res.latency_ms,
                ev_id,
            )
            self._notify_change("mail")
            with self._lock:
                notify = self._on_new_mail and ev_id not in notified_events
                if notify:
                    notified_events[ev_id] = None
                    if len(notified_events) > 1024:
                        notified_events.pop(next(iter(notified_events)))
            if notify:
                try:
                    self._on_new_mail(dict(item["event"]))
                except Exception:
                    pass
        else:
            _, new_status = self.storage.mark_delivery_failed(
                did,
                error=res.error,
                latency_ms=res.latency_ms,
                http_status=res.http_status,
                retry_after=res.retry_after,
            )
            if new_status == "dead_letter":
                logger.error(
                    "通道 [%s] 达到最大重试次数，已转入死信队列: %s (%s)",
                    item["channel_name"],
                    ev_id,
                    res.error,
                )
            else:
                logger.warning(
                    "通道 [%s] 投递失败将自动退避重试 (第 %d/%d 次): %s",
                    item["channel_name"],
                    item["attempts"] + 1,
                    item["max_attempts"],
                    res.error,
                )
            self._notify_change("delivery")

    # =========================
    # 历史、投递回执与死信操作
    # =========================

    def get_latest_otp(self) -> Optional[Dict[str, str]]:
        return self.storage.get_latest_otp()

    def clear_history(self) -> None:
        self.storage.clear_history()
        self._notify_change("history", refresh_tray=False)

    def get_event_detail(self, event_id: str) -> Optional[Dict[str, Any]]:
        return self.storage.get_event(event_id)

    def retry_delivery(self, delivery_id: int) -> Dict[str, Any]:
        ok = self.storage.retry_delivery(delivery_id)
        if ok:
            self._delivery_wake.set()
            self._notify_change("delivery")
            return {"ok": True, "message": "已重新加入投递队列，正在立即重试"}
        return {"ok": False, "message": "该投递记录当前无需重试或不存在"}

    def retry_all_dead_letters(self) -> Dict[str, Any]:
        default_guard_registry.reset()
        cnt = self.storage.retry_all_failed_deliveries()
        if cnt > 0:
            self._delivery_wake.set()
            self._notify_change("delivery")
            return {"ok": True, "message": f"已唤醒 {cnt} 条失败/死信任务重新投递", "count": cnt}
        return {"ok": True, "message": "当前没有需要重试的失败或死信记录", "count": 0}

    def resend_history_item(self, event_id: str, channel_id: Optional[str] = None) -> Dict[str, Any]:
        cfg = self.get_config()
        target = self.storage.get_event(event_id)
        if not target:
            return {"ok": False, "message": "找不到该历史记录"}
        if target.get("locked"):
            return {"ok": False, "message": "请使用原 Windows 用户解锁邮件后再重推"}

        matched_acc = next(
            (a for a in cfg.get("accounts", []) if (a.get("email") or "").lower() == (target.get("email") or "").lower()),
            {},
        )
        cid = str(channel_id or "").strip()
        all_channels = ensure_channels_in_config(cfg)
        if cid and cid != "__DEFAULT__":
            if cid == "__ALL__":
                targets = [c for c in all_channels if c.get("enabled", True)]
            else:
                picked = next((c for c in all_channels if str(c.get("id")) == cid), None)
                targets = [picked] if picked and picked.get("enabled", True) else []
        else:
            targets = resolve_target_channels(matched_acc, cfg)

        if not targets:
            return {"ok": False, "message": "请先在「发送通道」中启用至少 1 个推送通道"}

        acc_overrides = {
            "bark_group": target.get("group") or matched_acc.get("bark_group") or "",
            "bark_level": matched_acc.get("bark_level") or "active",
            "bark_sound": matched_acc.get("bark_sound") or "",
            "bark_icon": matched_acc.get("bark_icon") or "",
        }
        sent: List[str] = []
        failed: List[str] = []
        for ch in targets:
            ch_name = ch.get("name") or ch.get("type") or "通道"
            res = deliver_to_channel_once(ch, target, acc_overrides=acc_overrides, bypass_breaker=True)
            self.storage.record_direct_delivery(
                event_id,
                ch,
                ok=res.ok,
                latency_ms=res.latency_ms,
                http_status=res.http_status,
                error=res.error,
                acc_overrides=acc_overrides,
            )
            if res.ok:
                sent.append(ch_name)
            else:
                failed.append(f"{ch_name}({res.error})")

        self._notify_change("delivery", refresh_tray=False)
        if sent:
            warn = f"（失败: {', '.join(failed)}）" if failed else ""
            return {"ok": True, "message": f"已重新推送到 [{'、'.join(sent)}]：{target.get('subject')}{warn}"}
        return {"ok": False, "message": f"重推失败：{'; '.join(failed)}"}

    # =========================
    # 通道 CRUD（自动保留未改动的既有密钥）
    # =========================

    def _sync_default_bark_field_locked(self) -> None:
        channels = ensure_channels_in_config(self._config)
        first_bark = next((c for c in channels if c.get("type") == "bark" and c.get("url")), None)
        if first_bark:
            self._config["bark"] = {
                "url": first_bark.get("url") or "",
                "level": first_bark.get("level") or "active",
                "sound": first_bark.get("sound") or "",
                "icon": first_bark.get("icon") or "",
                "proxy": first_bark.get("proxy") or "",
            }

    def _sanitize_channel(
        self,
        data: Dict[str, Any],
        existing: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        merged = merge_preserved_secrets(data, existing or {}, CHANNEL_SECRET_FIELDS)
        ctype = str(merged.get("type") or "bark").strip().lower()
        cid = str(merged.get("id") or (existing or {}).get("id") or f"ch_{ctype}_{int(time.time() * 1000)}").strip()
        default_name = next((m["label"] for m in CHANNEL_META if m["id"] == ctype), ctype)
        ch: Dict[str, Any] = {
            "id": cid,
            "name": str(merged.get("name") or "").strip() or default_name,
            "type": ctype,
            "enabled": bool(merged.get("enabled", True)),
            "proxy": str(merged.get("proxy") or "").strip(),
            "message_template": str(merged.get("message_template") or "").strip(),
        }
        if ctype == "bark":
            ch["url"] = str(merged.get("url") or "").strip()
            ch["level"] = str(merged.get("level") or "active").strip()
            ch["sound"] = str(merged.get("sound") or "").strip()
            ch["icon"] = str(merged.get("icon") or "").strip()
        elif ctype in ("feishu", "dingtalk"):
            ch["webhook_url"] = str(merged.get("webhook_url") or merged.get("url") or "").strip()
            ch["secret"] = str(merged.get("secret") or "").strip()
        elif ctype == "wecom":
            ch["webhook_url"] = str(merged.get("webhook_url") or merged.get("url") or "").strip()
        elif ctype == "telegram":
            ch["bot_token"] = str(merged.get("bot_token") or "").strip()
            ch["chat_id"] = str(merged.get("chat_id") or "").strip()
            ch["api_base"] = str(merged.get("api_base") or "https://api.telegram.org").strip()
        elif ctype == "pushplus":
            ch["token"] = str(merged.get("token") or "").strip()
            ch["topic"] = str(merged.get("topic") or "").strip()
        elif ctype == "serverchan":
            ch["sendkey"] = str(merged.get("sendkey") or merged.get("url") or "").strip()
        elif ctype == "webhook":
            ch["url"] = str(merged.get("url") or merged.get("webhook_url") or "").strip()
            ch["headers"] = str(merged.get("headers") or "").strip()
        return ch

    def save_channel(self, index: Optional[int], channel_data: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            channels = ensure_channels_in_config(self._config)
            if index is not None and 0 <= index < len(channels):
                cleaned = self._sanitize_channel(channel_data, existing=channels[index])
                channels[index] = cleaned
                default_guard_registry.reset(cleaned["id"])
            else:
                cleaned = self._sanitize_channel(channel_data)
                channels.append(cleaned)
                if not self._config.get("default_channel_id"):
                    self._config["default_channel_id"] = cleaned["id"]
            ensure_channels_in_config(self._config)
            self._sync_default_bark_field_locked()
            self._save_config_raw(self._config)
        # 通道变更不需要断开任何 IMAP 连接！
        self._notify_change("config", refresh_tray=False)
        return self.get_state_snapshot()

    def set_default_channel(self, channel_id: str) -> Dict[str, Any]:
        cid = str(channel_id or "").strip()
        with self._lock:
            channels = ensure_channels_in_config(self._config)
            if cid != "__ALL__":
                target = next((c for c in channels if str(c.get("id")) == cid), None)
                if target is None:
                    raise ValueError("指定的默认通道不存在")
                target["enabled"] = True
            self._config["default_channel_id"] = cid
            self._save_config_raw(self._config)
        # 零断线生效！
        self._notify_change("config", refresh_tray=False)
        return self.get_state_snapshot()

    def toggle_channel(self, index: int, enabled: bool) -> Dict[str, Any]:
        with self._lock:
            channels = ensure_channels_in_config(self._config)
            if not (0 <= index < len(channels)):
                raise IndexError("通道序号不存在")
            channels[index]["enabled"] = bool(enabled)
            self._save_config_raw(self._config)
        self.reconcile_workers_if_running()
        self._notify_change("config", refresh_tray=False)
        return self.get_state_snapshot()

    def delete_channel(self, index: int) -> Dict[str, Any]:
        with self._lock:
            channels = ensure_channels_in_config(self._config)
            if not (0 <= index < len(channels)):
                raise IndexError("通道序号不存在")
            removed_id = str(channels[index].get("id") or "")
            channels.pop(index)
            if removed_id:
                default_guard_registry.reset(removed_id)
                for acc in self._config.get("accounts", []):
                    cids = acc.get("channel_ids")
                    if isinstance(cids, list) and removed_id in cids:
                        acc["channel_ids"] = [c for c in cids if c != removed_id]
                for rule in self._config.get("routing_rules", []):
                    cids = rule.get("channel_ids")
                    if isinstance(cids, list) and removed_id in cids:
                        rule["channel_ids"] = [c for c in cids if c != removed_id]
                if self._config.get("default_channel_id") == removed_id:
                    self._config["default_channel_id"] = ""
            ensure_channels_in_config(self._config)
            self._sync_default_bark_field_locked()
            self._save_config_raw(self._config)
        self.reconcile_workers_if_running()
        self._notify_change("config", refresh_tray=False)
        return self.get_state_snapshot()

    def test_channel(self, channel_data: Dict[str, Any], index: Optional[int] = None) -> Dict[str, Any]:
        existing = None
        with self._lock:
            channels = ensure_channels_in_config(self._config)
            if index is not None and 0 <= index < len(channels):
                existing = copy.deepcopy(channels[index])
            elif channel_data.get("id"):
                existing = next((copy.deepcopy(c) for c in channels if c.get("id") == channel_data.get("id")), None)
        ch = self._sanitize_channel(channel_data, existing=existing)
        test_event = {
            "account": "多邮箱转发助手",
            "email": "test@local",
            "group": "邮件-通道测试",
            "sender": "测试通知 <noreply@local>",
            "subject": f"「{ch['name']}」通道连通测试成功",
            "code": "668899",
            "tags": ["验证码"],
            "attachments": ["示例账单.pdf (128.0 KB)"],
            "summary": "恭喜！此消息证明电脑端多邮箱转发助手已成功连通该发送通道，以后收到新邮件会按此格式实时送达。",
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        try:
            res = send_to_channel(ch, test_event, retries=2, bypass_breaker=True)
            return {
                "ok": True,
                "latency_ms": res.latency_ms,
                "message": f"通道「{ch['name']}」测试消息已送达（{res.latency_ms}ms），请检查对应客户端！",
            }
        except Exception as exc:
            return {"ok": False, "message": f"测试失败：{exc}"}

    def test_all_channels(self) -> Dict[str, Any]:
        cfg = self.get_config()
        enabled_chs = [c for c in ensure_channels_in_config(cfg) if c.get("enabled", True)]
        if not enabled_chs:
            return {"ok": False, "message": "当前没有已启用的发送通道", "results": []}

        def _one(ch: Dict[str, Any]) -> Dict[str, Any]:
            res = self.test_channel(ch)
            return {"id": ch.get("id"), "name": ch.get("name"), "type": ch.get("type"), **res}

        with ThreadPoolExecutor(max_workers=min(6, len(enabled_chs))) as pool:
            results = list(pool.map(_one, enabled_chs))

        ok_cnt = sum(1 for r in results if r["ok"])
        return {
            "ok": ok_cnt == len(results),
            "message": f"批量测试完成：{ok_cnt}/{len(results)} 个通道送达成功",
            "results": results,
        }

    # =========================
    # 智能内容路由规则 CRUD 与沙盒模拟
    # =========================

    def save_routing_rules(self, rules: List[Dict[str, Any]]) -> Dict[str, Any]:
        cleaned = [sanitize_routing_rule(r, i) for i, r in enumerate(rules or []) if isinstance(r, dict)]
        with self._lock:
            self._config["routing_rules"] = cleaned
            self._save_config_raw(self._config)
        self._notify_change("config", refresh_tray=False)
        return self.get_state_snapshot()

    def dry_run_rules(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        cfg = self.get_config()
        acc_idx = payload.get("account_index")
        return dry_run_routing(
            cfg,
            account_index=int(acc_idx) if acc_idx not in (None, "") else None,
            sender=str(payload.get("sender") or "security@github.com"),
            subject=str(payload.get("subject") or ""),
            body=str(payload.get("body") or ""),
            attachments=payload.get("attachments") or [],
        )

    # =========================
    # 全局设置与备份恢复
    # =========================

    def export_config(self, masked: bool = False) -> Dict[str, Any]:
        cfg = self.get_config()
        if masked:
            for acc in cfg.get("accounts", []):
                if acc.get("password"):
                    acc["password"] = "***"
                if acc.get("bark_url"):
                    acc["bark_url"] = "***"
            for ch in cfg.get("channels", []):
                for k in CHANNEL_SECRET_FIELDS:
                    if ch.get(k):
                        ch[k] = "***"
            bark = cfg.get("bark")
            if isinstance(bark, dict) and bark.get("url"):
                bark["url"] = "***"
        return cfg

    def import_config(self, raw_cfg: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(raw_cfg, dict):
            raise ValueError("备份文件格式无效：根节点必须是 JSON 对象")
        if not isinstance(raw_cfg.get("accounts"), list):
            raise ValueError("备份文件缺少有效的 accounts 邮箱列表")
        plain = decrypt_config_in_memory(raw_cfg)
        ensure_channels_in_config(plain)
        if not isinstance(plain.get("routing_rules"), list):
            plain["routing_rules"] = []
        with self._lock:
            if self.config_path.exists():
                bak = self.config_path.with_suffix(".json.bak")
                try:
                    shutil.copy2(self.config_path, bak)
                except Exception:
                    pass
            self._config = plain
            self._sync_default_bark_field_locked()
            self._save_config_raw(self._config)
        self.reconcile_workers_if_running()
        self._notify_change("config")
        return self.get_state_snapshot()

    def update_global(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            for k, cast in (
                ("poll_interval_seconds", int),
                ("body_max_chars", int),
                ("max_push_per_poll", int),
            ):
                if k in payload and payload[k] not in ("", None):
                    self._config[k] = max(1, cast(payload[k]))

            if "quiet_hours" in payload:
                self._config["quiet_hours"] = str(payload["quiet_hours"]).strip()
            if "bypass_quiet_on_code" in payload:
                self._config["bypass_quiet_on_code"] = bool(payload["bypass_quiet_on_code"])
            if "desktop_notify" in payload:
                dn = str(payload["desktop_notify"]).strip().lower()
                if dn in ("off", "code", "all"):
                    self._config["desktop_notify"] = dn
            if "auto_copy_code" in payload:
                self._config["auto_copy_code"] = bool(payload["auto_copy_code"])
            if "protect_content" in payload:
                self._config["protect_content"] = bool(payload["protect_content"])
            if "use_imap_idle" in payload:
                self._config["use_imap_idle"] = bool(payload["use_imap_idle"])
            if "proxy" in payload:
                self._config["proxy"] = str(payload["proxy"]).strip()
            if "global_filters" in payload and isinstance(payload["global_filters"], dict):
                self._config["global_filters"] = {
                    "exclude_senders": [str(x).strip() for x in payload["global_filters"].get("exclude_senders", []) if str(x).strip()],
                    "exclude_keywords": [str(x).strip() for x in payload["global_filters"].get("exclude_keywords", []) if str(x).strip()],
                }
            self._save_config_raw(self._config)
        self.reconcile_workers_if_running()
        self._notify_change("config", refresh_tray=False)
        return self.get_state_snapshot()

    # =========================
    # 邮箱账号 CRUD 与诊断
    # =========================

    def _sanitize_account(
        self,
        data: Dict[str, Any],
        existing: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        merged = merge_preserved_secrets(data, existing or {}, ACCOUNT_SECRET_FIELDS)

        def _str_list(v: Any) -> List[str]:
            if isinstance(v, list):
                return [str(x).strip() for x in v if str(x).strip()]
            if isinstance(v, str):
                return [x.strip() for x in v.replace("，", ",").replace("\n", ",").split(",") if x.strip()]
            return []

        folders = _str_list(merged.get("folders")) or ["INBOX"]
        f_raw = merged.get("filters") if isinstance(merged.get("filters"), dict) else {}
        acc: Dict[str, Any] = {
            "enabled": bool(merged.get("enabled", True)),
            "name": str(merged.get("name") or "").strip() or str(merged.get("email") or "新邮箱").strip(),
            "provider": str(merged.get("provider") or "auto").strip().lower(),
            "email": str(merged.get("email") or "").strip(),
            "password": str(merged.get("password") or "").strip(),
            "auth_type": str(merged.get("auth_type") or "password").strip().lower(),
            "oauth2_client_id": str(merged.get("oauth2_client_id") or "").strip(),
            "oauth2_tenant": str(merged.get("oauth2_tenant") or "consumers").strip(),
            "imap_host": str(merged.get("imap_host") or "").strip(),
            "imap_port": int(merged.get("imap_port") or 993),
            "use_ssl": bool(merged.get("use_ssl", True)),
            "bark_url": str(merged.get("bark_url") or "").strip(),
            "bark_group": str(merged.get("bark_group") or "").strip(),
            "bark_level": str(merged.get("bark_level") or "active").strip(),
            "bark_sound": str(merged.get("bark_sound") or "").strip(),
            "channel_ids": [str(x).strip() for x in (merged.get("channel_ids") or []) if str(x).strip()],
            "proxy": str(merged.get("proxy") or "").strip(),
            "poll_interval": int(merged.get("poll_interval") or 0) or None,
            "folders": folders,
            "mark_as_read": bool(merged.get("mark_as_read", False)),
            "extract_code": bool(merged.get("extract_code", True)),
            "filters": {
                "include_senders": _str_list(f_raw.get("include_senders")),
                "exclude_senders": _str_list(f_raw.get("exclude_senders")),
                "include_keywords": _str_list(f_raw.get("include_keywords")),
                "exclude_keywords": _str_list(f_raw.get("exclude_keywords")),
            },
        }
        if acc["poll_interval"] is None:
            acc.pop("poll_interval")
        if not acc["bark_group"]:
            acc["bark_group"] = f"邮件-{acc['name']}"
        return acc

    def save_account(self, index: Optional[int], account_data: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            accounts = self._config.setdefault("accounts", [])
            existing = accounts[index] if (index is not None and 0 <= index < len(accounts)) else None
            cleaned = self._sanitize_account(account_data, existing=existing)
            if existing is not None and index is not None:
                accounts[index] = cleaned
            else:
                accounts.append(cleaned)
            self._save_config_raw(self._config)
        self.reconcile_workers_if_running()
        self._notify_change("config")
        return self.get_state_snapshot()

    def set_account_route(self, index: int, channel_ids: List[str]) -> Dict[str, Any]:
        with self._lock:
            accounts = self._config.setdefault("accounts", [])
            if not (0 <= index < len(accounts)):
                raise IndexError("邮箱序号不存在")
            accounts[index]["channel_ids"] = [str(x).strip() for x in (channel_ids or []) if str(x).strip()]
            self._save_config_raw(self._config)
        # 纯路由改动，无需重启任何 IMAP 长连接！
        self._notify_change("config", refresh_tray=False)
        return self.get_state_snapshot()

    def toggle_account(self, index: int, enabled: bool) -> Dict[str, Any]:
        with self._lock:
            accounts = self._config.setdefault("accounts", [])
            if not (0 <= index < len(accounts)):
                raise IndexError("邮箱序号不存在")
            accounts[index]["enabled"] = bool(enabled)
            self._save_config_raw(self._config)
        self.reconcile_workers_if_running()
        self._notify_change("config")
        return self.get_state_snapshot()

    def delete_account(self, index: int) -> Dict[str, Any]:
        with self._lock:
            accounts = self._config.setdefault("accounts", [])
            if not (0 <= index < len(accounts)):
                raise IndexError("邮箱序号不存在")
            accounts.pop(index)
            self._save_config_raw(self._config)
        # 删除导致后续 index 左移，安全重建映射
        if self.is_running():
            self.stop()
            self.start()
        self._notify_change("config")
        return self.get_state_snapshot()

    def test_account(self, account_data: Dict[str, Any], index: Optional[int] = None) -> Dict[str, Any]:
        cfg = self.get_config()
        existing = None
        if index is not None and 0 <= index < len(cfg.get("accounts", [])):
            existing = cfg["accounts"][index]
        cleaned = self._sanitize_account(account_data, existing=existing)
        acc = resolve_account_settings(cleaned, cfg)
        t0 = time.perf_counter()
        try:
            conn = connect_imap(acc, self.token_dir, timeout=20.0)
            try:
                _, _, exists_count = select_folder(conn, acc["folders"][0], readonly=True)
                ms = max(1, int((time.perf_counter() - t0) * 1000))
                caps = getattr(conn, "capabilities", ()) or ()
                idle_ok = any(
                    (c.decode("ascii", errors="ignore") if isinstance(c, bytes) else str(c)).upper() == "IDLE"
                    for c in caps
                )
                eff_proxy = resolve_effective_proxy(acc["proxy"])
                p_info = f" | 代理:{eff_proxy}" if eff_proxy else " | 直连"
                idle_info = " | 支持 IDLE 实时推送" if idle_ok else " | 轮询模式"
                return {
                    "ok": True,
                    "latency_ms": ms,
                    "idle_supported": idle_ok,
                    "message": f"连接成功 ({ms}ms)！{acc['folders'][0]} 共 {exists_count} 封邮件（{acc['bark_group']}{idle_info}{p_info}）",
                }
            finally:
                conn.logout()
        except Exception as exc:
            hint = friendly_hint(acc, exc)
            return {"ok": False, "message": f"连接失败：{exc}", "hint": hint}

    def list_account_folders(self, account_data: Dict[str, Any], index: Optional[int] = None) -> Dict[str, Any]:
        cfg = self.get_config()
        existing = None
        if index is not None and 0 <= index < len(cfg.get("accounts", [])):
            existing = cfg["accounts"][index]
        cleaned = self._sanitize_account(account_data, existing=existing)
        acc = resolve_account_settings(cleaned, cfg)
        try:
            conn = connect_imap(acc, self.token_dir, timeout=20.0)
            try:
                folders = list_folders(conn)
                return {"ok": True, "folders": folders, "message": f"获取到 {len(folders)} 个可用文件夹"}
            finally:
                conn.logout()
        except Exception as exc:
            return {"ok": False, "folders": [], "message": f"获取文件夹失败：{exc}", "hint": friendly_hint(acc, exc)}

    def test_all_enabled(self) -> Dict[str, Any]:
        cfg = self.get_config()
        enabled_pairs = [
            (idx, raw_acc) for idx, raw_acc in enumerate(cfg.get("accounts", [])) if raw_acc.get("enabled")
        ]
        if not enabled_pairs:
            return {"ok": False, "message": "当前没有已启用的邮箱", "results": []}

        def _one(pair: Tuple[int, Dict[str, Any]]) -> Dict[str, Any]:
            idx, raw_acc = pair
            res = self.test_account(raw_acc, index=idx)
            return {"index": idx, "name": raw_acc.get("name") or raw_acc.get("email"), **res}

        with ThreadPoolExecutor(max_workers=min(6, len(enabled_pairs))) as pool:
            results = list(pool.map(_one, enabled_pairs))

        ok_cnt = sum(1 for r in results if r["ok"])
        return {
            "ok": ok_cnt == len(results),
            "message": f"批量检测完成：{ok_cnt}/{len(results)} 个邮箱连通正常",
            "results": results,
        }

    def test_latest_for_account(self, index: int) -> Dict[str, Any]:
        cfg = self.get_config()
        accounts = cfg.get("accounts", [])
        if not (0 <= index < len(accounts)):
            return {"ok": False, "message": "邮箱序号不存在"}
        acc = resolve_account_settings(accounts[index], cfg)
        if not acc.get("target_channels"):
            return {"ok": False, "message": "该邮箱当前没有可用的发送通道，请先在「发送通道」启用至少 1 个通道"}
        try:
            conn = connect_imap(acc, self.token_dir, timeout=20.0)
            try:
                _, _, exists_count = select_folder(conn, acc["folders"][0], readonly=True)
                latest_uid = get_latest_uid_o1(conn, exists_count)
                if not latest_uid:
                    return {"ok": False, "message": f"{acc['folders'][0]} 里目前没有邮件可测试"}
                raw = fetch_raw_email(conn, latest_uid, mark_as_read=False)
                if not raw:
                    return {"ok": False, "message": "未能读取到最新邮件内容"}
                _, meta, targets, acc_overrides = prepare_email_event(acc, cfg, raw, force_push=True)
                meta["detail"] = "手动测试最新 1 封"
                event_id = self.storage.insert_event(meta)
                sent: List[str] = []
                failed: List[str] = []
                for ch in targets:
                    ch_name = ch.get("name") or ch.get("type") or "通道"
                    res = deliver_to_channel_once(ch, meta, acc_overrides=acc_overrides, bypass_breaker=True)
                    self.storage.record_direct_delivery(
                        event_id,
                        ch,
                        ok=res.ok,
                        latency_ms=res.latency_ms,
                        http_status=res.http_status,
                        error=res.error,
                        acc_overrides=acc_overrides,
                    )
                    if res.ok:
                        sent.append(ch_name)
                    else:
                        failed.append(f"{ch_name}({res.error})")
                self._notify_change("mail")
                if sent:
                    warn = f"（失败: {', '.join(failed)}）" if failed else ""
                    return {"ok": True, "message": f"最新 1 封邮件测试成功！已推送到 [{'、'.join(sent)}]：{meta['subject']}{warn}"}
                return {"ok": False, "message": f"推送失败：{'; '.join(failed)}"}
            finally:
                conn.logout()
        except Exception as exc:
            hint = friendly_hint(acc, exc)
            return {"ok": False, "message": f"推送失败：{exc}", "hint": hint}

    # =========================
    # Outlook OAuth2 浏览器设备码流
    # =========================

    def start_outlook_auth(self, account_data: Dict[str, Any], index: Optional[int] = None) -> Dict[str, Any]:
        cfg = self.get_config()
        existing = cfg["accounts"][index] if (index is not None and 0 <= index < len(cfg.get("accounts", []))) else None
        cleaned = self._sanitize_account(account_data, existing=existing)
        acc = resolve_account_settings(cleaned, cfg)
        client_id = acc["oauth2_client_id"]
        if not client_id:
            return {
                "ok": False,
                "message": "请先填写 Azure 应用程序客户端 ID（oauth2_client_id）。如果不想注册 Azure 应用，更简单的方式是在 Outlook 网页端开启自动转发到你的 QQ 或 163 邮箱。",
            }
        tenant = acc["oauth2_tenant"] or "consumers"
        scope = "offline_access https://outlook.office.com/IMAP.AccessAsUser.All"
        dc_url = f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/devicecode"
        try:
            status, text = http_request_json(
                "POST",
                dc_url,
                form_body={"client_id": client_id, "scope": scope},
                proxy=acc["proxy"],
                timeout=20.0,
            )
            if status != 200:
                return {"ok": False, "message": f"获取微软设备登录码失败 (HTTP {status}): {text[:240]}"}
            dc = json.loads(text)
            flow_id = f"flow_{int(time.time() * 1000)}"
            flow = {
                "status": "pending",
                "message": dc.get("message") or "",
                "verification_uri": dc.get("verification_uri") or "https://microsoft.com/devicelogin",
                "user_code": dc.get("user_code") or "",
                "error": "",
            }
            with self._lock:
                self._outlook_flows[flow_id] = flow

            threading.Thread(
                target=self._poll_outlook_device_flow,
                args=(flow_id, acc, tenant, dc),
                daemon=True,
            ).start()
            return {"ok": True, "flow_id": flow_id, **flow}
        except Exception as exc:
            return {"ok": False, "message": f"请求微软授权接口失败：{exc}"}

    def _poll_outlook_device_flow(
        self, flow_id: str, acc: Dict[str, Any], tenant: str, dc: Dict[str, Any]
    ) -> None:
        token_url = f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"
        interval = int(dc.get("interval", 5))
        expires_at = time.time() + int(dc.get("expires_in", 900))
        device_code = dc["device_code"]

        while time.time() < expires_at:
            time.sleep(interval)
            try:
                st, body = http_request_json(
                    "POST",
                    token_url,
                    form_body={
                        "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                        "client_id": acc["oauth2_client_id"],
                        "device_code": device_code,
                    },
                    proxy=acc["proxy"],
                    timeout=20.0,
                )
                data = json.loads(body) if body else {}
                if st == 200 and "access_token" in data:
                    data["expires_at"] = time.time() + int(data.get("expires_in", 3600)) - 120
                    tpath = token_path_for(self.token_dir, acc["email"])
                    save_oauth_token_file(tpath, data)
                    with self._lock:
                        self._outlook_flows[flow_id]["status"] = "success"
                        self._outlook_flows[flow_id]["message"] = "Outlook OAuth2 授权成功！令牌已安全加密保存在本地。"
                    return
                err = data.get("error")
                if err == "authorization_pending":
                    continue
                if err == "slow_down":
                    interval += 5
                    continue
                with self._lock:
                    self._outlook_flows[flow_id]["status"] = "error"
                    self._outlook_flows[flow_id]["error"] = data.get("error_description") or body[:200]
                return
            except Exception as exc:
                with self._lock:
                    self._outlook_flows[flow_id]["status"] = "error"
                    self._outlook_flows[flow_id]["error"] = str(exc)
                return

        with self._lock:
            self._outlook_flows[flow_id]["status"] = "error"
            self._outlook_flows[flow_id]["error"] = "授权已超时，请重新点击获取代码。"

    def get_outlook_flow_status(self, flow_id: str) -> Dict[str, Any]:
        with self._lock:
            flow = self._outlook_flows.get(flow_id)
            if not flow:
                return {"ok": False, "status": "not_found"}
            return {"ok": True, **flow}

    # =========================
    # 状态快照、健康指标与系统诊断（全程脱敏，零明文凭据）
    # =========================

    def get_tray_tooltip(self) -> str:
        with self._lock:
            enabled_cnt = sum(1 for a in self._config.get("accounts", []) if a.get("enabled"))
            err_cnt = sum(1 for st in self._account_statuses.values() if st.get("status") == "error")
            if self._running:
                err_part = f" · {err_cnt}异常" if err_cnt else ""
                return f"多邮箱转发助手 - 运行中({enabled_cnt}邮箱{err_part}) | 已转 {self._total_forwarded} 封"
            return "多邮箱转发助手 - 已暂停（点击打开界面）"

    def get_metrics_snapshot(self) -> Dict[str, Any]:
        return {
            "storage": self.storage.get_storage_stats(),
            "queue": self.storage.get_delivery_queue_counts(),
            "channel_health": self.storage.get_channel_health_stats(days=7),
            "channel_breakers": default_guard_registry.snapshot(),
            "hourly_24h": self.storage.get_hourly_throughput(hours=24),
            "latency": self.latency.global_summary(),
        }

    def get_diagnostics_report(self) -> Dict[str, Any]:
        with self._lock:
            raw_disk = copy.deepcopy(self._raw_disk_config)
            runtime_cfg = redact_config_for_ui(self._config)
            statuses = copy.deepcopy(self._account_statuses)
            running = self._running
            sse_clients = self._sse_clients
        return run_system_diagnostics(
            raw_disk_cfg=raw_disk,
            runtime_cfg=runtime_cfg,
            storage_stats=self.storage.get_storage_stats(verify=True),
            account_statuses=statuses,
            running=running,
            latency_summary=self.latency.global_summary(),
            sse_clients=sse_clients,
        )

    def get_state_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            accounts = self._config.get("accounts", [])
            statuses_by_index: Dict[str, Dict[str, Any]] = {}
            error_count = 0
            for idx, raw_acc in enumerate(accounts):
                key = self._account_key(raw_acc, idx)
                lat = self.latency.stats_for(key)
                if key in self._account_statuses:
                    st = dict(self._account_statuses[key])
                    st.update(lat)
                    statuses_by_index[str(idx)] = st
                    if st.get("status") == "error":
                        error_count += 1
                else:
                    statuses_by_index[str(idx)] = {
                        "status": "disabled" if not raw_acc.get("enabled") else "stopped",
                        "mode": "poll",
                        "last_poll_at": "",
                        "last_error": "",
                        "latency_ms": None,
                        "p50_ms": lat["p50_ms"],
                        "p95_ms": lat["p95_ms"],
                        "forwarded_count": 0,
                    }

            channels = ensure_channels_in_config(self._config)
            redacted_cfg = redact_config_for_ui(self._config)
            security_status = inspect_disk_encryption_status(self._raw_disk_config)
            ver = self._state_version
            running = self._running
            started_at = self._started_at
            total_fwd = self._total_forwarded
            def_ch_id = str(self._config.get("default_channel_id") or "")
            en_acc_cnt = sum(1 for a in accounts if a.get("enabled"))
            tot_acc_cnt = len(accounts)
            en_ch_cnt = sum(1 for c in channels if c.get("enabled", True))
            tot_ch_cnt = len(channels)

        dashboard = self.storage.dashboard()
        storage_stats = dashboard["storage"]
        return {
            "version": ver,
            "app_version": __version__,
            "running": running,
            "started_at": started_at,
            "total_forwarded": total_fwd,
            "today_forwarded": dashboard["today_forwarded"],
            "error_count": error_count,
            "history_count": storage_stats["events_count"],
            "dead_letter_count": storage_stats["deliveries_dead_letter"],
            "queued_deliveries": storage_stats["deliveries_queued"],
            "delivery_success_rate": storage_stats["delivery_success_rate"],
            "enabled_count": en_acc_cnt,
            "total_accounts": tot_acc_cnt,
            "enabled_channels_count": en_ch_cnt,
            "total_channels": tot_ch_cnt,
            "default_channel_id": def_ch_id,
            "autostart": bool(self._autostart_checker()),
            "system_proxy": detect_system_proxy(),
            "security": security_status,
            "storage": storage_stats,
            "channel_health": dashboard["channel_health"],
            "channel_breakers": default_guard_registry.snapshot(),
            "hourly_24h": dashboard["hourly_24h"],
            "latency": self.latency.global_summary(),
            "config": redacted_cfg,
            "account_statuses": statuses_by_index,
            "history_accounts": dashboard["history_accounts"],
            "providers": self.providers_meta,
            "channel_meta": CHANNEL_META,
            "config_dir": str(self.base_dir),
        }
