#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
多邮箱实时监控 -> 多通道智能转发工具（CLI 入口 + 兼容门面）
- 纯 Python 3 标准库实现（零第三方依赖），核心能力拆分至 core/ 子包
- 支持 Windows DPAPI 凭据保护、SQLite WAL 持久化、RFC 2177 IMAP IDLE、RFC 3501 中文文件夹与大邮件优化拉取
- 支持 8 种通知通道（Bark / 飞书 / 企业微信 / 钉钉 / Telegram / PushPlus / Server酱 / Webhook）
"""

from __future__ import annotations

import argparse
import ctypes
import email
import json
import logging
import logging.handlers
import os
from pathlib import Path
import signal
import sys
import threading
from typing import Any, Callable, Dict, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from core import __version__
from core.channels import (
    CHANNEL_META,
    default_guard_registry,
    deliver_to_channel_once,
    dispatch_event_to_channels,
    ensure_channels_in_config,
    format_event_plain_body,
    normalize_bark_endpoint,
    send_bark,
    send_to_channel,
)
from core.crypto import (
    decrypt_config_in_memory,
    dpapi_protect,
    dpapi_unprotect,
    encrypt_config_for_disk,
    inspect_disk_encryption_status,
)
from core.engine import (
    MonitorManager,
    load_config_file,
    prepare_email_event,
    resolve_account_settings,
)
from core.imap_client import (
    DOMAIN_TO_PROVIDER,
    PROVIDER_PRESETS,
    PersistentIMAPSession,
    ProxyIMAP4,
    ProxyIMAP4_SSL,
    connect_imap as _core_connect_imap,
    decode_imap_utf7,
    encode_imap_utf7,
    fetch_raw_email,
    friendly_hint,
    get_baseline_uid_o1,
    get_latest_uid_o1,
    get_microsoft_access_token as _core_get_ms_token,
    list_folders,
    microsoft_device_code_auth as _core_ms_device_auth,
    search_uids,
    select_folder as _core_select_folder,
    token_path_for,
)
from core.mime_parser import (
    classify_email_tags,
    decode_mime_header,
    decode_payload,
    extract_attachments,
    extract_body_text,
    extract_verification_code,
    html_to_text,
    parse_sender,
)
from core.net import (
    create_proxied_socket,
    detect_system_proxy,
    enable_tcp_keepalive,
    http_request_detailed,
    http_request_json,
    resolve_effective_proxy,
)
from core.rules import (
    dry_run_routing,
    evaluate_content_routing_rules,
    is_in_quiet_hours,
    match_filters,
    resolve_target_channels,
)
from core.storage import RelayStorage

DEFAULT_CONFIG_PATH = BASE_DIR / "config.json"
DEFAULT_STATE_PATH = BASE_DIR / "state.json"
DEFAULT_DB_PATH = BASE_DIR / "data.db"
LOG_DIR = BASE_DIR / "logs"
TOKEN_DIR = BASE_DIR / "tokens"
PID_FILE = BASE_DIR / "forwarder.pid"
STOP_FILE = BASE_DIR / "forwarder.stop"


def setup_console_utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def setup_logging(level_name: str = "INFO") -> logging.Logger:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log = logging.getLogger("mail_forwarder")
    log.setLevel(getattr(logging, level_name.upper(), logging.INFO))
    log.handlers.clear()

    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] [%(threadName)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    file_handler = logging.handlers.RotatingFileHandler(
        LOG_DIR / "forwarder.log",
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setFormatter(fmt)
    log.addHandler(file_handler)

    if sys.stdout is not None:
        stream_handler = logging.StreamHandler(sys.stdout)
        stream_handler.setFormatter(fmt)
        log.addHandler(stream_handler)

    return log


logger = logging.getLogger("mail_forwarder")


# =========================
# 向后兼容包装函数（保持旧脚本/测试调用签名不变）
# =========================

def load_config(path: Path) -> Dict[str, Any]:
    _, plain_cfg = load_config_file(path)
    return plain_cfg


def connect_imap(acc: Dict[str, Any], timeout: float = 30.0):
    return _core_connect_imap(acc, TOKEN_DIR, timeout=timeout)


def select_folder(conn, folder: str, readonly: bool = True) -> str:
    uidvalidity, _, _ = _core_select_folder(conn, folder, readonly=readonly)
    return uidvalidity


def microsoft_device_code_auth(account: Dict[str, Any], proxy: str = "") -> Dict[str, Any]:
    return _core_ms_device_auth(account, TOKEN_DIR, proxy=proxy)


def get_microsoft_access_token(account: Dict[str, Any], proxy: str = "") -> str:
    return _core_get_ms_token(account, TOKEN_DIR, proxy=proxy)


def _token_path_for(account_key: str) -> Path:
    return token_path_for(TOKEN_DIR, account_key)


def format_and_push_email(
    acc: Dict[str, Any],
    raw_bytes: bytes,
    *,
    force_push: bool = False,
    meta_out: Optional[Dict[str, Any]] = None,
    global_cfg: Optional[Dict[str, Any]] = None,
) -> Tuple[bool, str]:
    cfg = global_cfg or {"channels": acc.get("target_channels") or [], "routing_rules": []}
    should_push, meta, targets, acc_overrides = prepare_email_event(acc, cfg, raw_bytes, force_push=force_push)
    if meta_out is not None:
        meta_out.update(meta)
    if not should_push:
        return False, meta["detail"]

    if not targets:
        targets = acc.get("target_channels") or []

    sent, failed = dispatch_event_to_channels(targets, meta, acc_overrides=acc_overrides)
    if meta_out is not None:
        meta_out["pushed"] = True
        meta_out["sent_channels"] = sent
        meta_out["failed_channels"] = failed

    ch_desc = "、".join(sent)
    warn_desc = f"（部分失败: {', '.join(failed)}）" if failed else ""
    return True, f"已推送到 [{ch_desc}]: {meta['subject']}{warn_desc}"


def poll_account_once(
    acc: Dict[str, Any],
    state: RelayStorage,
    on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
    session: Optional[PersistentIMAPSession] = None,
    global_cfg: Optional[Dict[str, Any]] = None,
) -> None:
    own_conn = session is None
    conn = connect_imap(acc) if own_conn else session.ensure_connected()
    try:
        for folder in acc["folders"]:
            state_key = f"{acc['email'].lower()}::{folder}"
            uidvalidity, uidnext, exists_count = _core_select_folder(conn, folder, readonly=not acc["mark_as_read"])
            prev = state.get_folder_state(state_key)

            if prev is None or (uidvalidity and prev.get("uidvalidity") and prev["uidvalidity"] != uidvalidity):
                baseline_uid = get_baseline_uid_o1(conn, uidnext, exists_count)
                state.set_folder_state(state_key, uidvalidity, baseline_uid)
                reason = "首次 O(1) 初始化基线" if prev is None else "邮箱 UIDVALIDITY 重置"
                logger.info("[%s/%s] %s，当前最新 UID=%d", acc["name"], folder, reason, baseline_uid)
                continue

            last_uid = int(prev.get("last_uid", 0))
            candidates = search_uids(conn, f"UID {last_uid + 1}:*")
            new_uids = sorted({u for u in candidates if u > last_uid})
            if not new_uids:
                continue

            max_batch = max(1, acc["max_push_per_poll"])
            if len(new_uids) > max_batch:
                new_uids = new_uids[:max_batch]

            for uid in new_uids:
                raw = fetch_raw_email(conn, uid, mark_as_read=acc["mark_as_read"])
                if not raw:
                    raise IOError(f"邮件 UID={uid} 拉取失败，保留进度并重试")

                msg_probe = email.message_from_bytes(raw)
                mid = (msg_probe.get("Message-ID") or "").strip()
                dedup_key = f"{acc['email'].lower()}::{mid}" if mid else f"{state_key}::{uidvalidity}::{uid}"
                if state.is_seen_message(dedup_key):
                    state.set_folder_state(state_key, uidvalidity, uid)
                    continue

                meta: Dict[str, Any] = {}
                pushed, detail = format_and_push_email(acc, raw, meta_out=meta, global_cfg=global_cfg)
                logger.info("[%s/%s] %s", acc["name"], folder, detail)
                if on_event is not None:
                    meta["pushed"] = pushed
                    meta["detail"] = detail
                    try:
                        on_event(meta)
                    except Exception:
                        pass
                state.mark_seen_message(dedup_key)
                state.set_folder_state(state_key, uidvalidity, uid)
    except Exception:
        if session is not None:
            session.close()
        raise
    finally:
        if own_conn:
            try:
                conn.logout()
            except Exception:
                pass


# =========================
# CLI 诊断、最新测试与守护进程模式
# =========================

def run_check(cfg: Dict[str, Any]) -> int:
    print(f"========== 多邮箱转发引擎 v{__version__} · 全链路自检 ==========")
    channels = [ch for ch in ensure_channels_in_config(cfg) if ch.get("enabled", True)]
    if not channels:
        print("[失败] 请先配置并启用至少 1 个发送通道（如 Bark、飞书、企业微信、钉钉等）！")
        return 1
    test_event = {
        "account": "多邮箱监控",
        "email": "system@local",
        "group": "邮件-系统通知",
        "sender": "本地转发助手",
        "subject": "配置检查成功",
        "code": "",
        "tags": [],
        "attachments": [],
        "summary": "电脑端 Python 多邮箱转发工具已连通该发送通道！",
    }
    ch_failed = 0
    for ch in channels:
        try:
            res = send_to_channel(ch, test_event, retries=2, bypass_breaker=True)
            print(f"[成功] 通道 [{ch.get('name')}] ({ch.get('type')}) 送达 ({res.latency_ms}ms)")
        except Exception as exc:
            ch_failed += 1
            print(f"[失败] 通道 [{ch.get('name')}] ({ch.get('type')}): {exc}")
    if ch_failed == len(channels):
        return 1

    print("\n========== 检查已启用的邮箱 ==========")
    enabled = [a for a in cfg.get("accounts", []) if a.get("enabled")]
    if not enabled:
        print("[提示] 当前没有任何 enabled=true 的邮箱。")
        return 1

    failed = 0
    for raw_acc in enabled:
        acc = resolve_account_settings(raw_acc, cfg)
        print(f"\n-> 测试 [{acc['name']}] ({acc['email']}) | {acc['imap_host']}:{acc['imap_port']} | 代理={acc['proxy'] or '直连'}")
        try:
            conn = connect_imap(acc, timeout=20.0)
            try:
                _, _, exists_count = _core_select_folder(conn, acc["folders"][0], readonly=True)
                print(f"   [成功] 登录正常，{acc['folders'][0]} 共有 {exists_count} 封邮件 | 分组: {acc['bark_group']}")
            finally:
                conn.logout()
        except Exception as exc:
            failed += 1
            print(f"   [失败] {exc}")
            hint = friendly_hint(acc, exc)
            if hint:
                print(f"   {hint}")

    print("\n========== 检查完成 ==========")
    return 0 if failed == 0 else 1


def run_test_latest(cfg: Dict[str, Any]) -> int:
    enabled = [a for a in cfg.get("accounts", []) if a.get("enabled")]
    if not enabled:
        print("[提示] config.json 中没有已启用的邮箱（enabled: true）。")
        return 1

    failed = 0
    for raw_acc in enabled:
        acc = resolve_account_settings(raw_acc, cfg)
        print(f"\n-> 正在从 [{acc['name']}] 拉取最新 1 封邮件并推送...")
        try:
            conn = connect_imap(acc, timeout=20.0)
            try:
                _, _, exists_count = _core_select_folder(conn, acc["folders"][0], readonly=True)
                latest_uid = get_latest_uid_o1(conn, exists_count)
                if not latest_uid:
                    print(f"   [跳过] {acc['folders'][0]} 为空。")
                    continue
                raw = fetch_raw_email(conn, latest_uid, mark_as_read=False)
                if not raw:
                    print("   [失败] 未能读取到邮件内容。")
                    failed += 1
                    continue
                _, detail = format_and_push_email(acc, raw, force_push=True, global_cfg=cfg)
                print(f"   [成功] {detail}")
            finally:
                conn.logout()
        except Exception as exc:
            failed += 1
            print(f"   [失败] {exc}")
            hint = friendly_hint(acc, exc)
            if hint:
                print(f"   {hint}")
    return 0 if failed == 0 else 1


def is_pid_running(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong()
            if ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return exit_code.value == 259
            return False
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def acquire_pid_lock() -> bool:
    if PID_FILE.exists():
        try:
            old_pid = int(PID_FILE.read_text(encoding="utf-8").strip())
            if old_pid != os.getpid() and is_pid_running(old_pid):
                logger.warning("检测到程序已在运行中 (PID=%d)，避免重复启动。", old_pid)
                return False
        except Exception:
            pass
    PID_FILE.write_text(str(os.getpid()), encoding="utf-8")
    return True


def release_pid_lock() -> None:
    try:
        if PID_FILE.exists() and PID_FILE.read_text(encoding="utf-8").strip() == str(os.getpid()):
            PID_FILE.unlink()
    except Exception:
        pass


def acquire_single_instance_mutex() -> Tuple[bool, Any]:
    """Windows 命名互斥锁，杜绝连续双击导致的双实例竞态。"""
    if os.name != "nt":
        return True, None
    try:
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        kernel32.GetLastError.restype = wintypes.DWORD
        handle = kernel32.CreateMutexW(None, False, "Local\\MailForwarderDesktopRelayV3Mutex")
        ERROR_ALREADY_EXISTS = 183
        if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
            if handle:
                kernel32.CloseHandle(handle)
            return False, None
        if not handle:
            raise ctypes.WinError()
        return True, handle
    except OSError as exc:
        raise RuntimeError("无法建立单实例保护") from exc


def run_daemon(cfg: Dict[str, Any], state_path: Path, config_path: Path = DEFAULT_CONFIG_PATH) -> int:
    enabled = [a for a in cfg.get("accounts", []) if a.get("enabled")]
    if not enabled:
        logger.error("config.json 中没有已启用的邮箱（enabled: true），程序退出。")
        return 1
    active_channels = [ch for ch in ensure_channels_in_config(cfg) if ch.get("enabled", True)]
    if not active_channels:
        logger.error("config.json 中没有已启用的发送通道，程序退出。")
        return 1
    got_lock, handle = acquire_single_instance_mutex()
    if not got_lock:
        logger.warning("已有桌面版或后台监控在运行，本次不重复启动。")
        return 0
    if not acquire_pid_lock():
        return 0

    manager = None
    stop_event = threading.Event()

    def _handle_stop(signum: int, _frame: Any) -> None:
        logger.info("收到退出信号 (%s)，正在安全停止...", signum)
        stop_event.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _handle_stop)
        except Exception:
            pass

    try:
        manager = MonitorManager(config_path, state_path, db_path=DEFAULT_DB_PATH,
                                 history_path=BASE_DIR / "history.json", token_dir=TOKEN_DIR)
        ok, msg = manager.start()
        if not ok:
            logger.error("%s", msg)
            return 1
        logger.info("多邮箱转发 CLI v%s 已启动，使用持久化投递队列", __version__)
        while not stop_event.wait(1):
            if STOP_FILE.exists() and STOP_FILE.read_text(encoding="utf-8").strip() == str(os.getpid()):
                STOP_FILE.unlink(missing_ok=True)
                break
    finally:
        if manager is not None:
            manager.shutdown()
        release_pid_lock()
        if handle:
            import ctypes
            ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(handle))
    return 0


def request_stop() -> int:
    """Only the matching daemon consumes this request. Never terminate by process name."""
    if PID_FILE.is_file():
        pid = PID_FILE.read_text(encoding="utf-8").strip()
        if pid.isdecimal() and is_pid_running(int(pid)):
            STOP_FILE.write_text(pid, encoding="utf-8")
            for _ in range(150):
                if not PID_FILE.exists():
                    print("后台监控已安全停止。")
                    return 0
                threading.Event().wait(0.1)
            print("等待后台退出超时，请查看日志。")
            return 1
    print("未发现独立后台监控。如需退出桌面版，请使用托盘菜单。")
    return 0


def main() -> int:
    setup_console_utf8()
    parser = argparse.ArgumentParser(description="多邮箱实时监控 -> 多通道智能转发")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="配置文件路径")
    parser.add_argument("--state", default=str(DEFAULT_STATE_PATH), help="旧版状态文件路径（自动迁移至 SQLite）")
    parser.add_argument("--check", action="store_true", help="检测发送通道和所有已启用邮箱连通性")
    parser.add_argument("--test-latest", action="store_true", help="立即推送每个已启用邮箱的最新 1 封邮件测试效果")
    parser.add_argument("--auth-outlook", metavar="账号别名", help="为指定 Outlook/Hotmail 账号执行 OAuth2 登录授权")
    parser.add_argument("--stop", action="store_true", help="安全停止命令行后台监控")
    args = parser.parse_args()
    if args.stop:
        return request_stop()

    cfg = load_config(Path(args.config))
    setup_logging(cfg.get("log_level", "INFO"))

    if args.auth_outlook:
        target = args.auth_outlook.strip()
        for raw_acc in cfg.get("accounts", []):
            if raw_acc.get("name") == target or raw_acc.get("email") == target:
                acc = resolve_account_settings(raw_acc, cfg)
                microsoft_device_code_auth(acc, proxy=acc["proxy"])
                return 0
        print(f"[失败] 在 config.json 中找不到名称或邮箱为 '{target}' 的账号。")
        return 1

    if args.check:
        return run_check(cfg)
    if args.test_latest:
        return run_test_latest(cfg)
    return run_daemon(cfg, Path(args.state), Path(args.config))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
    except Exception as e:
        print(f"[错误] {e}")
        sys.exit(1)
