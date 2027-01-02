#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
实时可观测性、延迟百分位统计与一键系统健康体检（纯 Python 标准库）
"""

from __future__ import annotations

from collections import deque
from datetime import datetime
import math
import platform
import sys
import threading
import time
from typing import Any, Deque, Dict, List, Optional

from core import __version__
from core.channels import default_guard_registry
from core.crypto import inspect_disk_encryption_status
from core.net import detect_system_proxy


class LatencyTracker:
    """按账号维护固定窗口延迟环形缓冲，输出 p50 / p95 / avg 延迟指标。"""

    def __init__(self, window: int = 60) -> None:
        self._window = max(10, window)
        self._lock = threading.Lock()
        self._samples: Dict[str, Deque[int]] = {}
        self._started_mono = time.monotonic()

    def record(self, key: str, latency_ms: int) -> None:
        if latency_ms <= 0:
            return
        with self._lock:
            buf = self._samples.get(key)
            if buf is None:
                buf = deque(maxlen=self._window)
                self._samples[key] = buf
            buf.append(int(latency_ms))

    @staticmethod
    def _percentile(sorted_vals: List[int], q: float) -> int:
        n = len(sorted_vals)
        idx = min(n - 1, max(0, math.ceil(q * n) - 1))
        return sorted_vals[idx]

    def stats_for(self, key: str) -> Dict[str, Optional[int]]:
        with self._lock:
            vals = sorted(self._samples.get(key, ()))
            latest = self._samples[key][-1] if vals else None
        if not vals:
            return {"latest_ms": None, "p50_ms": None, "p95_ms": None, "avg_ms": None}
        return {
            "latest_ms": latest,
            "p50_ms": self._percentile(vals, 0.50),
            "p95_ms": self._percentile(vals, 0.95),
            "avg_ms": int(round(sum(vals) / len(vals))),
        }

    def global_summary(self) -> Dict[str, Any]:
        with self._lock:
            all_vals = sorted(v for buf in self._samples.values() for v in buf)
        uptime_sec = int(time.monotonic() - self._started_mono)
        if not all_vals:
            return {"uptime_seconds": uptime_sec, "p50_ms": None, "p95_ms": None, "avg_ms": None}
        return {
            "uptime_seconds": uptime_sec,
            "p50_ms": self._percentile(all_vals, 0.50),
            "p95_ms": self._percentile(all_vals, 0.95),
            "avg_ms": int(round(sum(all_vals) / len(all_vals))),
        }


def run_system_diagnostics(
    *,
    raw_disk_cfg: Dict[str, Any],
    runtime_cfg: Dict[str, Any],
    storage_stats: Dict[str, Any],
    account_statuses: Dict[str, Dict[str, Any]],
    running: bool,
    latency_summary: Dict[str, Any],
    sse_clients: int = 0,
) -> Dict[str, Any]:
    """生成不含任何明文凭据的系统全链路健康体检报告。"""
    enc = inspect_disk_encryption_status(raw_disk_cfg)
    sys_proxy = detect_system_proxy()
    breakers = default_guard_registry.snapshot()
    open_breakers = [cid for cid, st in breakers.items() if st.get("circuit_open")]

    accounts = runtime_cfg.get("accounts") or []
    channels = runtime_cfg.get("channels") or []
    enabled_acc = sum(1 for a in accounts if a.get("enabled"))
    enabled_ch = sum(1 for c in channels if c.get("enabled", True))
    ok_acc = sum(1 for s in account_statuses.values() if s.get("status") == "ok")
    idle_acc = sum(1 for s in account_statuses.values() if s.get("status") == "ok" and s.get("mode") == "idle")
    err_acc = sum(1 for s in account_statuses.values() if s.get("status") == "error")

    checks: List[Dict[str, str]] = [
        {
            "id": "runtime",
            "name": "Python 运行环境",
            "status": "ok",
            "detail": f"Python {sys.version.split()[0]} ({platform.system()} {platform.release()}) · 零第三方依赖",
        },
        {
            "id": "sqlite",
            "name": "SQLite WAL 持久化存储",
            "status": "ok" if storage_stats.get("integrity") == "ok" and storage_stats.get("journal_mode") == "WAL" else "warn",
            "detail": (
                f"模式 {storage_stats.get('journal_mode')} · 完整性 {storage_stats.get('integrity')} · "
                f"历史 {storage_stats.get('events_count', 0)} 条 · 体积 {storage_stats.get('size_bytes', 0) / 1024:.1f} KB"
            ),
        },
        {
            "id": "security",
            "name": "本地凭据安全 (Windows DPAPI)",
            "status": "ok" if enc["fully_encrypted"] or enc["total_secrets"] == 0 else "warn",
            "detail": (
                f"已加密 {enc['encrypted_secrets']}/{enc['total_secrets']} 项敏感凭据"
                + ("" if enc["fully_encrypted"] or enc["total_secrets"] == 0 else "（建议在全局设置一键启用 DPAPI 静态加密）")
            ),
        },
        {
            "id": "imap",
            "name": "IMAP 实时监控引擎",
            "status": "ok" if (running and err_acc == 0) else ("error" if err_acc > 0 else "warn"),
            "detail": (
                f"运行中：{ok_acc}/{enabled_acc} 邮箱在线（{idle_acc} 个 IMAP IDLE 实时推送"
                + (f"，{err_acc} 个异常" if err_acc else "")
                + "）"
                if running
                else f"当前已暂停（已配置 {enabled_acc} 个启用邮箱）"
            ),
        },
        {
            "id": "delivery",
            "name": "通道投递与死信队列",
            "status": "error" if (storage_stats.get("deliveries_dead_letter", 0) > 0 or open_breakers) else "ok",
            "detail": (
                f"已启用 {enabled_ch} 个通道 · 送达率 {storage_stats.get('delivery_success_rate', 100)}% · "
                f"重试中 {storage_stats.get('deliveries_queued', 0)} · 死信 {storage_stats.get('deliveries_dead_letter', 0)}"
                + (f" · {len(open_breakers)} 个通道熔断冷却中" if open_breakers else "")
            ),
        },
        {
            "id": "proxy",
            "name": "系统网络代理",
            "status": "ok",
            "detail": f"检测到系统代理 {sys_proxy}" if sys_proxy else "直连（未检测到 Windows 系统代理或已使用 TUN）",
        },
    ]

    overall = "ok"
    if any(c["status"] == "error" for c in checks):
        overall = "error"
    elif any(c["status"] == "warn" for c in checks):
        overall = "warn"

    return {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "app_version": __version__,
        "overall": overall,
        "checks": checks,
        "encryption": enc,
        "storage": storage_stats,
        "latency": latency_summary,
        "sse_clients": sse_clients,
        "channel_breakers": breakers,
    }
