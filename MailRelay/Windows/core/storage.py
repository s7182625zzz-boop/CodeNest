#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SQLite WAL 持久化引擎、投递审计账本与死信重试队列（纯 Python 标准库 sqlite3）
- 自动开启 WAL 模式、外键约束与 busy_timeout，支持高并发安全读写
- 首次运行自动无损迁移旧版 state.json 与 history.json（不删除旧文件）
- 持久化保存：邮箱 UID 基线、Message-ID 去重、转发历史（支持万级检索）、每通道投递回执与死信队列
- 提供通道送达率健康统计、24 小时每小时吞吐趋势与 CSV/JSON 历史导出
"""

from __future__ import annotations

import csv
import hashlib
from core.crypto import dpapi_protect, dpapi_unprotect, is_encrypted_value
from array import array
from collections import OrderedDict
import copy
from contextlib import contextmanager
import uuid
from datetime import datetime, timedelta
import io
import json
import logging
from pathlib import Path
import sqlite3
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("mail_forwarder")

SCHEMA_VERSION = 1
SEARCH_FIELDS = ("subject", "sender", "summary", "account_name", "code", "filter_reason",
                 "bark_group", "full_body", "route_reason", "account_email")


def route_digest(channel):
    # Bind to destination and routing credentials, not display name or enabled state.
    fields = ("type", "url", "webhook_url", "bot_token", "chat_id", "api_base",
              "token", "topic", "sendkey", "headers", "secret")
    route = [str(channel.get(k) or "") for k in fields]
    return hashlib.sha256(json.dumps(route, ensure_ascii=False).encode()).hexdigest()


def queued_options(channel, overrides):
    return json.dumps(dict(overrides or {}, _target_v1=route_digest(channel)), ensure_ascii=False)


PRIVATE_FIELDS = ("sender", "subject", "code", "summary", "full_body", "detail", "attachments", "tags")


def reveal(payload):
    if not payload:
        return {}
    if not is_encrypted_value(payload):
        raise ValueError("无法识别受保护的邮件内容")
    data = json.loads(dpapi_unprotect(payload))
    return {key: data[key] for key in PRIVATE_FIELDS}


class RelayStorage:
    """线程安全的 SQLite WAL 存储与持久化投递队列。"""

    def __init__(
        self,
        db_path: Path,
        *,
        legacy_state_path: Optional[Path] = None,
        legacy_history_path: Optional[Path] = None,
    ) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._in_write = False
        self._conn = sqlite3.connect(
            str(self.db_path),
            timeout=15.0,
            check_same_thread=False,
        )
        self._conn.row_factory = sqlite3.Row
        self._init_schema()
        self._migrate_legacy_if_needed(legacy_state_path, legacy_history_path)
        self._short_pages = OrderedDict()
        self._short_revision = None
        self._dashboard_cache = None
        self._health_cache = None
        self._setup_search()
        # Temporary triggers track only local delivery commits, including cascading deletes.
        # Rollback undoes the revision as well. Other connections use PRAGMA data_version.
        self._conn.executescript("""
            CREATE TEMP TABLE relay_revision(n INTEGER NOT NULL);
            INSERT INTO relay_revision VALUES (0);
            CREATE TEMP TRIGGER rev_add AFTER INSERT ON main.deliveries
            BEGIN UPDATE relay_revision SET n=n+1; END;
            CREATE TEMP TRIGGER rev_edit AFTER UPDATE ON main.deliveries
            BEGIN UPDATE relay_revision SET n=n+1; END;
            CREATE TEMP TRIGGER rev_drop AFTER DELETE ON main.deliveries
            BEGIN UPDATE relay_revision SET n=n+1; END;
        """)

    def _init_schema(self) -> None:
        with self._lock:
            cur = self._conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL;")
            cur.execute("PRAGMA synchronous=NORMAL;")
            cur.execute("PRAGMA foreign_keys=ON;")
            cur.execute("PRAGMA busy_timeout=5000;")
            cur.execute("PRAGMA temp_store=MEMORY;")
            cur.execute("PRAGMA cache_size=-49152;")  # On-demand page cache, target 48 MiB.

            cur.executescript(
                """
                CREATE TABLE IF NOT EXISTS meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS folder_state (
                    state_key TEXT PRIMARY KEY,
                    uidvalidity TEXT NOT NULL DEFAULT '',
                    last_uid INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS seen_messages (
                    dedup_key TEXT PRIMARY KEY,
                    seen_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_seen_at ON seen_messages(seen_at);

                CREATE TABLE IF NOT EXISTS events (
                    id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    created_ts REAL NOT NULL,
                    account_name TEXT NOT NULL DEFAULT '',
                    account_email TEXT NOT NULL DEFAULT '',
                    bark_group TEXT NOT NULL DEFAULT '',
                    sender TEXT NOT NULL DEFAULT '',
                    subject TEXT NOT NULL DEFAULT '',
                    code TEXT NOT NULL DEFAULT '',
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    attachments_json TEXT NOT NULL DEFAULT '[]',
                    summary TEXT NOT NULL DEFAULT '',
                    full_body TEXT NOT NULL DEFAULT '',
                    pushed INTEGER NOT NULL DEFAULT 0,
                    filter_reason TEXT NOT NULL DEFAULT '',
                    route_reason TEXT NOT NULL DEFAULT '',
                    sent_channels_json TEXT NOT NULL DEFAULT '[]',
                    failed_channels_json TEXT NOT NULL DEFAULT '[]',
                    detail TEXT NOT NULL DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS idx_events_ts ON events(created_ts DESC);
                CREATE INDEX IF NOT EXISTS idx_mail_day ON events(pushed, created_at);
                CREATE INDEX IF NOT EXISTS idx_mail_hours ON events(substr(created_at,1,13), pushed, filter_reason != '');
                CREATE INDEX IF NOT EXISTS idx_events_account ON events(account_name, created_ts DESC);
                CREATE INDEX IF NOT EXISTS idx_events_code ON events(code);
                CREATE INDEX IF NOT EXISTS idx_events_pushed ON events(pushed, created_ts DESC);

                CREATE TABLE IF NOT EXISTS deliveries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id TEXT NOT NULL,
                    channel_id TEXT NOT NULL,
                    channel_name TEXT NOT NULL,
                    channel_type TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    max_attempts INTEGER NOT NULL DEFAULT 5,
                    next_retry_at REAL NOT NULL DEFAULT 0,
                    latency_ms INTEGER NOT NULL DEFAULT 0,
                    http_status INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT NOT NULL DEFAULT '',
                    acc_overrides_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    sent_at TEXT NOT NULL DEFAULT '',
                    FOREIGN KEY (event_id) REFERENCES events(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_deliveries_due ON deliveries(status, next_retry_at);
                CREATE INDEX IF NOT EXISTS idx_deliveries_event ON deliveries(event_id);
                CREATE INDEX IF NOT EXISTS idx_ready_lane ON deliveries(channel_id,next_retry_at,id)
                    WHERE status IN ('pending','retrying');
                CREATE INDEX IF NOT EXISTS idx_deliveries_channel ON deliveries(channel_id, created_at DESC);
                """
            )
            if "protected_payload" not in {r[1] for r in cur.execute("PRAGMA table_info(events)")}:
                cur.execute("ALTER TABLE events ADD COLUMN protected_payload TEXT NOT NULL DEFAULT ''")
            cur.execute(f"PRAGMA user_version = {SCHEMA_VERSION};")
            self._conn.commit()

    def _setup_search(self):
        """An external-content trigram index avoids storing a second copy of the bodies."""
        self._indexed = False
        if not self._conn.execute("SELECT sqlite_compileoption_used('ENABLE_FTS5')").fetchone()[0]:
            return
        cols = ", ".join(SEARCH_FIELDS)
        values = ", ".join("new."+f for f in SEARCH_FIELDS)
        old = ", ".join("old."+f for f in SEARCH_FIELDS)
        add = f"INSERT INTO mail_fts(rowid,{cols}) VALUES(new.rowid,{values});"
        remove = f"INSERT INTO mail_fts(mail_fts,rowid,{cols}) VALUES('delete',old.rowid,{old});"
        try:
            with self._write():
                exists = self._conn.execute("SELECT 1 FROM sqlite_master WHERE name='mail_fts'").fetchone()
                if not exists:
                    self._conn.execute(f"CREATE VIRTUAL TABLE mail_fts USING fts5({cols},content='events',tokenize='trigram')")
                    self._conn.execute("INSERT INTO mail_fts(mail_fts) VALUES('rebuild')")
                for suffix, action, sql in (
                    ("add","INSERT",add), ("remove","DELETE",remove),
                    ("change","UPDATE OF "+cols,remove+add)
                ):
                    self._conn.execute(f"CREATE TRIGGER IF NOT EXISTS mail_fts_{suffix} AFTER {action} ON events BEGIN {sql} END")
            self._indexed = True
        except sqlite3.OperationalError as exc:
            logger.warning("历史索引未启用，改用直接搜索: %s", exc)

    def dashboard(self):
        """Never cache credentials, mail bodies, live connection state or proxy information."""
        with self._lock:
            now = time.monotonic()
            external = self._conn.execute("PRAGMA data_version").fetchone()[0]
            key = (external, self._conn.total_changes, datetime.now().strftime("%Y%m%d%H"))
            cached = self._dashboard_cache
            if cached and key == cached[0] and now < cached[1] and now < self._next_validation:
                return copy.deepcopy(cached[2])
            revision = (external, self._conn.execute("SELECT n FROM relay_revision").fetchone()[0])
            health = self._health_cache
            if not health or revision != health[0] or now >= health[1]:
                health = (revision, now + 5, self.get_channel_health_stats())
                if not self._conn.in_transaction:
                    self._health_cache = health
            data = {
                "storage": self.get_storage_stats(),
                "today_forwarded": self.count_today_pushed(),
                "hourly_24h": self.get_hourly_throughput(),
                "history_accounts": self.history_accounts(),
                "channel_health": health[2],
            }
            if not self._conn.in_transaction:
                self._dashboard_cache = (key, health[1], data)
            return copy.deepcopy(data)

    def _get_meta(self, key: str) -> str:
        row = self._conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return str(row["value"]) if row else ""

    def _set_meta(self, key: str, value: str) -> None:
        self._conn.execute(
            "INSERT INTO meta(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )

    @staticmethod
    def _parse_ts(time_str: str) -> float:
        s = (time_str or "").strip()
        if s:
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
                try:
                    return datetime.strptime(s[:19], fmt).timestamp()
                except ValueError:
                    continue
        return time.time()

    def _migrate_legacy_if_needed(
        self,
        legacy_state_path: Optional[Path],
        legacy_history_path: Optional[Path],
    ) -> None:
        """首次启动自动从旧版 state.json / history.json 无损导入数据（保留原文件不删除）。"""
        with self._lock:
            if legacy_state_path and legacy_state_path.exists() and not self._get_meta("migrated_state_json"):
                try:
                    raw = json.loads(legacy_state_path.read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        folders = raw.get("folders") or {}
                        for k, st in folders.items():
                            if isinstance(st, dict):
                                self._conn.execute(
                                    """
                                    INSERT OR IGNORE INTO folder_state(state_key, uidvalidity, last_uid, updated_at)
                                    VALUES (?, ?, ?, ?)
                                    """,
                                    (
                                        str(k),
                                        str(st.get("uidvalidity") or ""),
                                        int(st.get("last_uid") or 0),
                                        str(st.get("updated_at") or datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
                                    ),
                                )
                        now_ts = time.time()
                        for mid in raw.get("seen_message_ids") or []:
                            if mid:
                                self._conn.execute(
                                    "INSERT OR IGNORE INTO seen_messages(dedup_key, seen_at) VALUES (?, ?)",
                                    (str(mid), now_ts),
                                )
                    self._set_meta("migrated_state_json", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
                    self._conn.commit()
                    logger.info("已无损迁移旧版 state.json 基线到 SQLite WAL 数据库。")
                except Exception as exc:
                    logger.warning("迁移旧版 state.json 跳过: %s", exc)

            if legacy_history_path and legacy_history_path.exists() and not self._get_meta("migrated_history_json"):
                try:
                    items = json.loads(legacy_history_path.read_text(encoding="utf-8"))
                    imported = 0
                    if isinstance(items, list):
                        for idx, item in enumerate(items):
                            if not isinstance(item, dict):
                                continue
                            ev_id = str(item.get("id") or f"ev_legacy_{idx}_{int(time.time() * 1000)}")
                            t_str = str(item.get("time") or datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
                            self._conn.execute(
                                """
                                INSERT OR IGNORE INTO events(
                                    id, created_at, created_ts, account_name, account_email, bark_group,
                                    sender, subject, code, tags_json, attachments_json, summary, full_body,
                                    pushed, filter_reason, route_reason, sent_channels_json, failed_channels_json, detail
                                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                                """,
                                (
                                    ev_id,
                                    t_str,
                                    self._parse_ts(t_str),
                                    str(item.get("account") or ""),
                                    str(item.get("email") or ""),
                                    str(item.get("group") or ""),
                                    str(item.get("sender") or ""),
                                    str(item.get("subject") or ""),
                                    str(item.get("code") or ""),
                                    json.dumps(item.get("tags") or [], ensure_ascii=False),
                                    json.dumps(item.get("attachments") or [], ensure_ascii=False),
                                    str(item.get("summary") or ""),
                                    str(item.get("full_body") or ""),
                                    1 if item.get("pushed") else 0,
                                    str(item.get("filter_reason") or ""),
                                    str(item.get("route_reason") or ""),
                                    json.dumps(item.get("sent_channels") or [], ensure_ascii=False),
                                    json.dumps(item.get("failed_channels") or [], ensure_ascii=False),
                                    str(item.get("detail") or ""),
                                ),
                            )
                            imported += 1
                    self._set_meta("migrated_history_json", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
                    self._conn.commit()
                    if imported:
                        logger.info("已无损迁移 %d 条历史记录到 SQLite WAL 数据库。", imported)
                except Exception as exc:
                    logger.warning("迁移旧版 history.json 跳过: %s", exc)

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except Exception:
                pass

    # =========================
    # 兼容 StateStore 接口（文件夹基线与去重）
    # =========================

    def get_folder_state(self, key: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT uidvalidity, last_uid, updated_at FROM folder_state WHERE state_key = ?",
                (key,),
            ).fetchone()
            if not row:
                return None
            return {
                "uidvalidity": row["uidvalidity"],
                "last_uid": int(row["last_uid"]),
                "updated_at": row["updated_at"],
            }

    @contextmanager
    def _write(self):
        """Nested writes participate in the outer transaction under the same RLock."""
        with self._lock:
            if self._in_write:
                yield
                return
            self._in_write = True
            try:
                with self._conn:
                    self._conn.execute("BEGIN IMMEDIATE")
                    yield
            finally:
                self._in_write = False

    def ingest(self, state_key, validity, uid, dedup_key, meta, targets, overrides):
        accepted = self.ingest_many(state_key, validity, [(uid,dedup_key,meta,targets,overrides)])
        return bool(accepted)

    def ingest_many(self, state_key, validity, prepared):
        """Commit a bounded ordered group, without doing any network I/O in the transaction."""
        if any(a[0] >= b[0] for a,b in zip(prepared, prepared[1:])):
            raise ValueError("邮件 UID 必须严格递增")
        accepted = []
        with self._write():
            prev = self.get_folder_state(state_key)
            if prev and validity and prev["uidvalidity"] and str(prev["uidvalidity"]) != str(validity):
                raise RuntimeError("邮箱 UID 有效期已变化，请重新同步")
            cursor = prev["last_uid"] if prev else 0
            for uid, dedup_key, meta, targets, overrides in prepared:
                if uid <= cursor:
                    continue
                cursor = uid
                if self.is_seen_message(dedup_key):
                    continue
                event_id = self.insert_event(meta)
                if targets:
                    self.enqueue_deliveries(event_id, targets, acc_overrides=overrides)
                self.mark_seen_message(dedup_key)
                accepted.append((event_id, bool(targets)))
            if prepared and (not prev or cursor > prev["last_uid"]):
                self.set_folder_state(state_key, validity or (prev or {}).get("uidvalidity", ""), cursor)
        return accepted

    def set_folder_state(self, key: str, uidvalidity: str, last_uid: int) -> None:
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._write():
            self._conn.execute(
                """
                INSERT INTO folder_state(state_key, uidvalidity, last_uid, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(state_key) DO UPDATE SET
                    uidvalidity=excluded.uidvalidity,
                    last_uid=CASE WHEN folder_state.uidvalidity=excluded.uidvalidity
                        THEN MAX(folder_state.last_uid, excluded.last_uid) ELSE excluded.last_uid END,
                    updated_at=excluded.updated_at
                """,
                (key, str(uidvalidity), int(last_uid), now_str),
            )

    def is_seen_message(self, msg_key: str) -> bool:
        if not msg_key:
            return False
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM seen_messages WHERE dedup_key = ?",
                (msg_key,),
            ).fetchone()
            return row is not None

    def mark_seen_message(self, msg_key: str) -> None:
        if not msg_key:
            return
        with self._write():
            self._conn.execute(
                "INSERT OR REPLACE INTO seen_messages(dedup_key, seen_at) VALUES (?, ?)",
                (msg_key, time.time()),
            )
            # Purge in small batches instead of walking the newest 5000 keys for every message.
            if self._conn.execute("SELECT COUNT(*) FROM seen_messages").fetchone()[0] < 5128:
                return
            self._conn.execute(
                """
                DELETE FROM seen_messages WHERE dedup_key IN (
                    SELECT dedup_key FROM seen_messages ORDER BY seen_at DESC LIMIT -1 OFFSET 5000
                )
                """
            )

    # =========================
    # 事件写入与查询
    # =========================

    @staticmethod
    def _row_to_event(row: sqlite3.Row, extra_delivery_stats: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        ev = {
            "id": row["id"],
            "time": row["created_at"],
            "account": row["account_name"],
            "email": row["account_email"],
            "group": row["bark_group"],
            "sender": row["sender"],
            "subject": row["subject"],
            "code": row["code"],
            "tags": json.loads(row["tags_json"] or "[]"),
            "attachments": json.loads(row["attachments_json"] or "[]"),
            "summary": row["summary"],
            "full_body": row["full_body"],
            "pushed": bool(row["pushed"]),
            "filter_reason": row["filter_reason"],
            "route_reason": row["route_reason"],
            "sent_channels": json.loads(row["sent_channels_json"] or "[]"),
            "failed_channels": json.loads(row["failed_channels_json"] or "[]"),
            "detail": row["detail"],
        }
        if row["protected_payload"]:
            try:
                ev.update(reveal(row["protected_payload"]))
            except Exception:
                ev.update(subject="内容已锁定，请使用原 Windows 用户解锁", code="", locked=True)
        if extra_delivery_stats:
            ev["delivery_summary"] = extra_delivery_stats
        return ev

    def insert_event(self, meta: Dict[str, Any]) -> str:
        ev_id = str(meta.get("id") or f"ev_{uuid.uuid4().hex}")
        meta["id"] = ev_id
        t_str = str(meta.get("time") or datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        meta["time"] = t_str
        protected = ""
        if meta.get("_protect_content"):
            private = {k: meta.get(k) or ([] if k in ("attachments","tags") else "") for k in PRIVATE_FIELDS}
            protected = dpapi_protect(json.dumps(private, ensure_ascii=False))
            if not is_encrypted_value(protected):
                raise RuntimeError("Windows 邮件内容加密不可用，未推进收信进度")
            meta = {k:v for k,v in meta.items() if k not in PRIVATE_FIELDS}
            if private["code"]:
                meta["code"] = "•"
        with self._write():
            self._conn.execute(
                """
                INSERT INTO events(
                    id, created_at, created_ts, account_name, account_email, bark_group,
                    sender, subject, code, tags_json, attachments_json, summary, full_body,
                    pushed, filter_reason, route_reason, sent_channels_json, failed_channels_json, detail, protected_payload
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ev_id,
                    t_str,
                    self._parse_ts(t_str),
                    str(meta.get("account") or ""),
                    str(meta.get("email") or ""),
                    str(meta.get("group") or ""),
                    str(meta.get("sender") or ""),
                    str(meta.get("subject") or ""),
                    str(meta.get("code") or ""),
                    json.dumps(meta.get("tags") or [], ensure_ascii=False),
                    json.dumps(meta.get("attachments") or [], ensure_ascii=False),
                    str(meta.get("summary") or ""),
                    str(meta.get("full_body") or ""),
                    1 if meta.get("pushed") else 0,
                    str(meta.get("filter_reason") or ""),
                    str(meta.get("route_reason") or ""),
                    json.dumps(meta.get("sent_channels") or [], ensure_ascii=False),
                    json.dumps(meta.get("failed_channels") or [], ensure_ascii=False),
                    str(meta.get("detail") or ""),
                    protected,
                ),
            )
        return ev_id

    def get_event(self, event_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
            if not row:
                return None
            ev = self._row_to_event(row)
            ev["deliveries"] = self.get_deliveries_for_event(event_id)
            return ev

    def get_latest_otp(self) -> Optional[Dict[str, str]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT code, account_name, subject, protected_payload FROM events WHERE code != '' ORDER BY created_ts DESC LIMIT 1"
            ).fetchone()
            if not row:
                return None
            try:
                private = reveal(row["protected_payload"])
            except Exception:
                return None
            return {
                "code": private.get("code",row["code"]),
                "account": row["account_name"],
                "subject": private.get("subject",row["subject"]),
            }

    def _short_page(self, keyword, where_sql, params, limit, offset, page_info):
        # Pin one snapshot across version check, rowid selection and page fetch.
        # At most 400000 rowids across eight arrays. Never retain bodies or receipts.
        conn = self._conn
        conn.execute("BEGIN")
        try:
            revision = (conn.total_changes, conn.execute("PRAGMA data_version").fetchone()[0])
            if revision != self._short_revision:
                self._short_pages.clear()
                self._short_revision = revision
            if keyword not in self._short_pages:
                packed = conn.execute(
                    "SELECT group_concat(rid) FROM ("
                    f"SELECT e.rowid AS rid FROM events e {where_sql} "
                    "ORDER BY e.created_ts DESC, e.rowid DESC LIMIT 125001)", params).fetchone()[0]
                ids = array("q", json.loads('[' + packed + ']') if packed else ())
                self._short_pages[keyword] = ids if len(ids) <= 125000 else None
                while len(self._short_pages) > 8 or sum(len(a) for a in self._short_pages.values() if a is not None) > 400000:
                    self._short_pages.popitem(last=False)
            self._short_pages.move_to_end(keyword)
            ids = self._short_pages[keyword]
            if ids is None:
                return None
            offset = min(offset, max(0, (len(ids)-1)//limit)*limit)
            page_info.update(total=len(ids), offset=offset, limit=limit)
            page = ids[offset:offset+limit]
            if not page:
                return []
            marks = ",".join("?" for _ in page)
            return conn.execute(
                f"SELECT * FROM events WHERE rowid IN ({marks}) "
                "ORDER BY created_ts DESC, rowid DESC", tuple(page)).fetchall()
        finally:
            conn.rollback()  # Read-only transaction owned entirely by this method.

    def list_events(
        self,
        *,
        limit: int = 200,
        offset: int = 0,
        keyword: str = "",
        account: str = "ALL",
        status: str = "ALL",
        code_only: bool = False,
        page_info: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        clauses: List[str] = []
        params: List[Any] = []

        if account and account != "ALL":
            clauses.append("e.account_name = ?")
            params.append(account)
        if code_only:
            clauses.append("e.code != ''")
        st = (status or "ALL").upper()
        if st == "PUSHED":
            clauses.append("e.pushed = 1")
        elif st == "FILTERED":
            clauses.append("e.pushed = 0 AND e.filter_reason != ''")
        elif st in ("QUEUE", "DEAD"):
            condition = "d.status = 'dead_letter'" if st == "DEAD" else "d.status IN ('pending','retrying')"
            clauses.append(f"EXISTS (SELECT 1 FROM deliveries d WHERE d.event_id=e.id AND {condition})")
        elif st == "FAILED":
            clauses.append(
                "EXISTS (SELECT 1 FROM deliveries d WHERE d.event_id = e.id AND d.status IN ('retrying', 'dead_letter'))"
            )
        kw = (keyword or "").strip().lower()
        if kw:
            fields = SEARCH_FIELDS
            # MATCH only narrows candidates. Keep literal validation for identical semantics.
            if self._indexed and 3 <= len(kw) <= 512 and "\x00" not in kw:
                clauses.append("e.rowid IN (SELECT rowid FROM mail_fts WHERE mail_fts MATCH ?)")
                params.append('"' + kw.replace('"', '""') + '"')
            # SQLite lower() only folds ASCII. Avoid copying every body for Chinese keywords.
            expr = "lower(e.{})" if any("a" <= c <= "z" for c in kw) else "e.{}"
            clauses.append("(" + " OR ".join(f"instr({expr.format(f)}, ?) > 0" for f in fields) + ")")
            params.extend([kw] * len(fields))

        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        sql = f"SELECT e.* FROM events e {where_sql} ORDER BY e.created_ts DESC, e.rowid DESC LIMIT ? OFFSET ?"
        limit = max(1, min(limit, 1000))
        offset = max(0, offset)
        with self._lock:
            rows = None
            if (page_info is not None and 0 < len(kw) < 3 and len(clauses) == 1
                    and not self._conn.in_transaction):
                rows = self._short_page(kw, where_sql, params, limit, offset, page_info)
            if rows is None:
                if page_info is not None:
                    total = self._conn.execute(f"SELECT COUNT(*) FROM events e {where_sql}", params).fetchone()[0]
                    offset = min(offset, max(0, (total-1)//limit)*limit)
                    page_info.update(total=total, offset=offset, limit=limit)
                params.extend([limit, offset])
                rows = self._conn.execute(sql, params).fetchall()
            event_ids = [r["id"] for r in rows]
            deliv_map: Dict[str, Dict[str, int]] = {}
            if event_ids:
                placeholders = ",".join("?" for _ in event_ids)
                drows = self._conn.execute(
                    f"""
                    SELECT event_id, status, COUNT(*) AS cnt
                    FROM deliveries
                    WHERE event_id IN ({placeholders})
                    GROUP BY event_id, status
                    """,
                    event_ids,
                ).fetchall()
                for dr in drows:
                    bucket = deliv_map.setdefault(dr["event_id"], {"sent": 0, "pending": 0, "retrying": 0, "dead_letter": 0})
                    bucket[dr["status"]] = int(dr["cnt"])
            return [self._row_to_event(r, deliv_map.get(r["id"])) for r in rows]

    def count_events(self) -> int:
        with self._lock:
            row = self._conn.execute("SELECT COUNT(*) AS c FROM events").fetchone()
            return int(row["c"]) if row else 0

    def count_today_pushed(self) -> int:
        today = datetime.now().date()
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS c FROM events WHERE pushed = 1 AND created_at >= ? AND created_at < ?",
                (today.isoformat(), (today+timedelta(days=1)).isoformat()),
            ).fetchone()
            return int(row["c"]) if row else 0

    def clear_history(self) -> None:
        # An unfinished delivery owns the parent event, including its retry payload.
        with self._write():
            self._conn.execute("""
                DELETE FROM events WHERE NOT EXISTS (
                    SELECT 1 FROM deliveries d
                    WHERE d.event_id = events.id AND d.status != 'sent'
                )
            """)

    def prune_old_events(self, max_rows: int = 5000) -> int:
        with self._write():
            cur = self._conn.execute(
                """
                DELETE FROM events WHERE NOT EXISTS (
                    SELECT 1 FROM deliveries d
                    WHERE d.event_id = events.id AND d.status != 'sent'
                ) AND id IN (
                    SELECT id FROM events ORDER BY created_ts DESC, rowid DESC LIMIT -1 OFFSET ?
                )
                """, (max(200, int(max_rows)),),
            )
            return cur.rowcount

    # =========================
    # 持久化投递队列与死信恢复
    # =========================

    def enqueue_deliveries(
        self,
        event_id: str,
        targets: List[Dict[str, Any]],
        *,
        acc_overrides: Optional[Dict[str, Any]] = None,
        max_attempts: int = 5,
    ) -> List[int]:
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        now_ts = time.time()
        ids: List[int] = []
        with self._write():
            for ch in targets:
                cur = self._conn.execute(
                    """
                    INSERT INTO deliveries(
                        event_id, channel_id, channel_name, channel_type,
                        status, attempts, max_attempts, next_retry_at,
                        acc_overrides_json, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, 'pending', 0, ?, ?, ?, ?, ?)
                    """,
                    (
                        event_id,
                        str(ch.get("id") or ""),
                        str(ch.get("name") or ch.get("type") or "通道"),
                        str(ch.get("type") or "webhook"),
                        max(1, int(max_attempts)),
                        now_ts,
                        queued_options(ch, acc_overrides),
                        now_str,
                        now_str,
                    ),
                )
                ids.append(int(cur.lastrowid))
        return ids

    def record_direct_delivery(
        self,
        event_id: str,
        ch: Dict[str, Any],
        *,
        ok: bool,
        latency_ms: int = 0,
        http_status: int = 0,
        error: str = "",
        acc_overrides: Optional[Dict[str, Any]] = None,
    ) -> int:
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        status = "sent" if ok else "dead_letter"
        with self._write():
            cur = self._conn.execute(
                """
                INSERT INTO deliveries(
                    event_id, channel_id, channel_name, channel_type,
                    status, attempts, max_attempts, next_retry_at,
                    latency_ms, http_status, last_error, acc_overrides_json,
                    created_at, updated_at, sent_at
                ) VALUES (?, ?, ?, ?, ?, 1, 1, 0, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    str(ch.get("id") or ""),
                    str(ch.get("name") or ch.get("type") or "通道"),
                    str(ch.get("type") or "webhook"),
                    status,
                    int(latency_ms),
                    int(http_status),
                    str(error or "")[:500],
                    queued_options(ch, acc_overrides),
                    now_str,
                    now_str,
                    now_str if ok else "",
                ),
            )
            self._sync_event_delivery_summary_locked(event_id)
            return int(cur.lastrowid)

    def fetch_due_deliveries(self, now_ts: Optional[float] = None, limit: int = 20, *, busy_channels=None) -> List[Dict[str, Any]]:
        ts = now_ts if now_ts is not None else time.time()
        args = [ts]
        lane = ""
        if busy_channels is not None:
            if busy_channels:
                lane = " AND d.channel_id NOT IN (" + ",".join("?" for _ in busy_channels) + ")"
                args.extend(busy_channels)
            # Choose only the earliest due task per channel before joining message content.
            lane += """ AND NOT EXISTS (
                SELECT 1 FROM deliveries prev
                WHERE prev.channel_id=d.channel_id AND prev.status IN ('pending','retrying')
                AND (prev.next_retry_at,prev.id) < (d.next_retry_at,d.id)
            )"""
        args.append(max(1,int(limit)))
        with self._lock:
            rows = self._conn.execute(
                f"""
                SELECT d.*, e.account_name, e.account_email, e.bark_group, e.sender, e.subject,
                       e.code, e.tags_json, e.attachments_json, e.summary, e.full_body, e.protected_payload, e.created_at AS ev_time
                FROM deliveries d
                JOIN events e ON e.id = d.event_id
                WHERE d.status IN ('pending', 'retrying') AND d.next_retry_at <= ? {lane}
                ORDER BY d.next_retry_at ASC, d.id ASC
                LIMIT ?
                """,
                args,
            ).fetchall()
            out: List[Dict[str, Any]] = []
            for r in rows:
                out.append(
                    {
                        "delivery_id": int(r["id"]),
                        "event_id": r["event_id"],
                        "channel_id": r["channel_id"],
                        "channel_name": r["channel_name"],
                        "channel_type": r["channel_type"],
                        "status": r["status"],
                        "attempts": int(r["attempts"]),
                        "max_attempts": int(r["max_attempts"]),
                        "acc_overrides": json.loads(r["acc_overrides_json"] or "{}"),
                        "event": {
                            "id": r["event_id"],
                            "account": r["account_name"],
                            "email": r["account_email"],
                            "group": r["bark_group"],
                            "sender": r["sender"],
                            "subject": r["subject"],
                            "code": r["code"],
                            "tags": json.loads(r["tags_json"] or "[]"),
                            "attachments": json.loads(r["attachments_json"] or "[]"),
                            "summary": r["summary"],
                            "full_body": r["full_body"],
                            "time": r["ev_time"],
                        },
                    }
                )
                if r["protected_payload"]:
                    try:
                        out[-1]["event"].update(reveal(r["protected_payload"]))
                    except Exception:
                        out[-1]["locked"] = True
            return out

    def defer_delivery(self, delivery_id, seconds, error):
        """Circuit breaker skipped network I/O. Do not consume a delivery attempt."""
        with self._write():
            self._conn.execute("""
                UPDATE deliveries SET status='retrying', next_retry_at=?, last_error=?, updated_at=?
                WHERE id=? AND status IN ('pending','retrying')
            """, (time.time() + max(1.0, float(seconds or 1)), str(error)[:500],
                   datetime.now().strftime("%Y-%m-%d %H:%M:%S"), delivery_id))

    def mark_delivery_sent(self, delivery_id: int, *, latency_ms: int, http_status: int) -> str:
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._write():
            row = self._conn.execute("SELECT event_id FROM deliveries WHERE id = ?", (delivery_id,)).fetchone()
            if not row:
                return ""
            event_id = row["event_id"]
            self._conn.execute(
                """
                UPDATE deliveries
                SET status = 'sent', attempts = attempts + 1, latency_ms = ?, http_status = ?,
                    last_error = '', updated_at = ?, sent_at = ?
                WHERE id = ?
                """,
                (int(latency_ms), int(http_status), now_str, now_str, delivery_id),
            )
            self._sync_event_delivery_summary_locked(event_id)
            return event_id

    def mark_delivery_failed(
        self,
        delivery_id: int,
        *,
        error: str,
        latency_ms: int = 0,
        http_status: int = 0,
        retry_after: Optional[float] = None,
        permanent: bool = False,
    ) -> Tuple[str, str]:
        """更新投递失败状态；返回 (event_id, new_status['retrying'|'dead_letter'])。"""
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._write():
            row = self._conn.execute(
                "SELECT event_id, attempts, max_attempts FROM deliveries WHERE id = ?",
                (delivery_id,),
            ).fetchone()
            if not row:
                return "", "dead_letter"
            event_id = row["event_id"]
            new_attempts = int(row["attempts"]) + 1
            max_attempts = int(row["max_attempts"])
            if permanent or new_attempts >= max_attempts:
                new_status = "dead_letter"
                next_ts = 0.0
            else:
                new_status = "retrying"
                # 指数退避：5s, 15s, 45s, 120s, 300s
                backoff_table = (5.0, 15.0, 45.0, 120.0, 300.0)
                base = backoff_table[min(new_attempts - 1, len(backoff_table) - 1)]
                delay = max(base, float(retry_after or 0.0))
                next_ts = time.time() + delay

            self._conn.execute(
                """
                UPDATE deliveries
                SET status = ?, attempts = ?, next_retry_at = ?, latency_ms = ?,
                    http_status = ?, last_error = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    new_status,
                    new_attempts,
                    next_ts,
                    int(latency_ms),
                    int(http_status),
                    str(error or "")[:500],
                    now_str,
                    delivery_id,
                ),
            )
            self._sync_event_delivery_summary_locked(event_id)
            return event_id, new_status

    def _sync_event_delivery_summary_locked(self, event_id: str) -> None:
        rows = self._conn.execute(
            "SELECT channel_name, status, last_error FROM deliveries WHERE event_id = ? ORDER BY id ASC",
            (event_id,),
        ).fetchall()
        sent: List[str] = []
        failed: List[str] = []
        for r in rows:
            if r["status"] == "sent":
                if r["channel_name"] not in sent:
                    sent.append(r["channel_name"])
            elif r["status"] in ("retrying", "dead_letter"):
                desc = f"{r['channel_name']}({r['last_error'][:60]})" if r["last_error"] else r["channel_name"]
                failed.append(desc)

        pushed_val = 1 if sent else 0
        self._conn.execute(
            """
            UPDATE events
            SET sent_channels_json = ?, failed_channels_json = ?,
                pushed = CASE WHEN ? = 1 THEN 1 ELSE pushed END
            WHERE id = ?
            """,
            (
                json.dumps(sent, ensure_ascii=False),
                json.dumps(failed, ensure_ascii=False),
                pushed_val,
                event_id,
            ),
        )

    def get_deliveries_for_event(self, event_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM deliveries WHERE event_id = ? ORDER BY id ASC",
                (event_id,),
            ).fetchall()
            return [
                {
                    "id": int(r["id"]),
                    "event_id": r["event_id"],
                    "channel_id": r["channel_id"],
                    "channel_name": r["channel_name"],
                    "channel_type": r["channel_type"],
                    "status": r["status"],
                    "attempts": int(r["attempts"]),
                    "max_attempts": int(r["max_attempts"]),
                    "latency_ms": int(r["latency_ms"]),
                    "http_status": int(r["http_status"]),
                    "last_error": r["last_error"],
                    "created_at": r["created_at"],
                    "updated_at": r["updated_at"],
                    "sent_at": r["sent_at"],
                }
                for r in rows
            ]

    def retry_delivery(self, delivery_id: int) -> bool:
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._write():
            cur = self._conn.execute(
                """
                UPDATE deliveries
                SET status = 'pending', attempts = 0, next_retry_at = ?, last_error = '', updated_at = ?
                WHERE id = ? AND status IN ('retrying', 'dead_letter')
                """,
                (time.time(), now_str, int(delivery_id)),
            )
            return cur.rowcount > 0

    def retry_all_failed_deliveries(self) -> int:
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._write():
            cur = self._conn.execute(
                """
                UPDATE deliveries
                SET status = 'pending', attempts = 0, next_retry_at = ?, last_error = '', updated_at = ?
                WHERE status IN ('retrying', 'dead_letter')
                """,
                (time.time(), now_str),
            )
            return cur.rowcount

    def next_pending_wait_seconds(self, max_wait: float = 5.0, busy_channels=()) -> float:
        with self._lock:
            row = self._conn.execute(
                "SELECT MIN(next_retry_at) AS next_at FROM deliveries WHERE status IN ('pending', 'retrying')"
                + (" AND channel_id NOT IN (" + ",".join("?" for _ in busy_channels) + ")" if busy_channels else ""),
                tuple(busy_channels)
            ).fetchone()
            if not row or row["next_at"] is None:
                return max_wait
            rem = float(row["next_at"]) - time.time()
            return max(0.05, min(rem, max_wait))

    # =========================
    # 健康指标、趋势分析与历史导出
    # =========================

    def get_delivery_queue_counts(self) -> Dict[str, int]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT status, COUNT(*) AS cnt FROM deliveries GROUP BY status"
            ).fetchall()
            counts = {"pending": 0, "retrying": 0, "sent": 0, "dead_letter": 0}
            for r in rows:
                counts[str(r["status"])] = int(r["cnt"])
            return counts

    def get_channel_health_stats(self, days: int = 7) -> Dict[str, Dict[str, Any]]:
        cutoff = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT channel_id,
                       COUNT(*) AS total,
                       SUM(CASE WHEN status = 'sent' THEN 1 ELSE 0 END) AS ok_cnt,
                       SUM(CASE WHEN status = 'dead_letter' THEN 1 ELSE 0 END) AS dead_cnt,
                       SUM(CASE WHEN status IN ('pending', 'retrying') THEN 1 ELSE 0 END) AS queued_cnt,
                       AVG(CASE WHEN status = 'sent' AND latency_ms > 0 THEN latency_ms END) AS avg_ms,
                       MAX(updated_at) AS last_at
                FROM deliveries
                WHERE created_at >= ?
                GROUP BY channel_id
                """,
                (cutoff,),
            ).fetchall()
            out: Dict[str, Dict[str, Any]] = {}
            for r in rows:
                total = int(r["total"] or 0)
                ok_cnt = int(r["ok_cnt"] or 0)
                dead_cnt = int(r["dead_cnt"] or 0)
                denom = ok_cnt + dead_cnt
                rate = round((ok_cnt / denom) * 100.0, 1) if denom > 0 else 100.0
                out[str(r["channel_id"])] = {
                    "total": total,
                    "sent": ok_cnt,
                    "dead_letter": dead_cnt,
                    "queued": int(r["queued_cnt"] or 0),
                    "success_rate": rate,
                    "avg_latency_ms": int(round(r["avg_ms"])) if r["avg_ms"] is not None else None,
                    "last_activity": r["last_at"] or "",
                }
            return out

    def get_hourly_throughput(self, hours: int = 24) -> List[Dict[str, Any]]:
        now = datetime.now().replace(minute=0, second=0, microsecond=0)
        start = now - timedelta(hours=hours - 1)
        start_key = start.strftime("%Y-%m-%d %H")
        buckets: Dict[str, Dict[str, Any]] = {}
        order: List[str] = []
        for i in range(hours):
            dt = start + timedelta(hours=i)
            key = dt.strftime("%Y-%m-%d %H")
            order.append(key)
            buckets[key] = {"hour": dt.strftime("%H:00"), "key": key, "pushed": 0, "filtered": 0, "waiting": 0}

        with self._lock:
            rows = self._conn.execute(
                "SELECT substr(created_at, 1, 13) AS hkey, pushed, filter_reason != '' AS blocked, COUNT(*) AS cnt "
                "FROM events WHERE substr(created_at,1,13) >= ? GROUP BY hkey, pushed, blocked",
                (start_key,),
            ).fetchall()
            for r in rows:
                b = buckets.get(str(r["hkey"]))
                if b is None:
                    continue
                if int(r["pushed"]):
                    b["pushed"] += int(r["cnt"])
                elif r["blocked"]:
                    b["filtered"] += int(r["cnt"])
                else:
                    b["waiting"] += int(r["cnt"])
        return [buckets[k] for k in order]

    def history_accounts(self):
        with self._lock:
            return [row[0] for row in self._conn.execute(
                "SELECT DISTINCT account_name FROM events WHERE account_name != '' ORDER BY account_name"
            )]

    def get_storage_stats(self, *, verify=False) -> Dict[str, Any]:
        with self._lock:
            journal = str(self._conn.execute("PRAGMA journal_mode;").fetchone()[0])
            now = time.monotonic()
            if verify:
                self._dashboard_cache = None
            if verify or now >= getattr(self, "_next_validation", 0):
                self._integrity = str(self._conn.execute("PRAGMA quick_check;").fetchone()[0])
                self._next_validation = now + 300
            integrity = self._integrity
            ev_cnt = int(self._conn.execute("SELECT COUNT(*) FROM events").fetchone()[0])
            dl_cnt = int(self._conn.execute("SELECT COUNT(*) FROM deliveries WHERE status = 'dead_letter'").fetchone()[0])
            ret_cnt = int(self._conn.execute("SELECT COUNT(*) FROM deliveries WHERE status IN ('pending', 'retrying')").fetchone()[0])
            sent_cnt = int(self._conn.execute("SELECT COUNT(*) FROM deliveries WHERE status = 'sent'").fetchone()[0])
            size_bytes = self.db_path.stat().st_size if self.db_path.exists() else 0
            denom = sent_cnt + dl_cnt
            overall_rate = round((sent_cnt / denom) * 100.0, 1) if denom > 0 else 100.0
            return {
                "db_path": str(self.db_path),
                "journal_mode": journal.upper(),
                "integrity": integrity,
                "size_bytes": size_bytes,
                "events_count": ev_cnt,
                "deliveries_sent": sent_cnt,
                "deliveries_queued": ret_cnt,
                "deliveries_dead_letter": dl_cnt,
                "delivery_success_rate": overall_rate,
            }

    def export_events_csv(self, limit: int = 2000) -> bytes:
        def safe_cell(value):
            text = str(value or "")
            if text.lstrip().startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠")) or text.startswith(("\t", "\r", "\n")):
                return "'" + text
            return text

        events = self.export_events(limit)
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["时间", "来源邮箱", "分组", "发件人", "主题", "验证码", "标签", "状态", "送达通道", "过滤/路由说明", "摘要"])
        for ev in events:
            stats = ev.get("delivery_summary") or {}
            status = ("部分失败" if ev["pushed"] else "待处理") if stats.get("dead_letter") else (
                "重试中" if stats.get("retrying") else "待发送" if stats.get("pending") else
                "已推送" if ev["pushed"] else "已过滤")
            writer.writerow(map(safe_cell, [
                ev["time"],
                ev["account"],
                ev["group"],
                ev["sender"],
                ev["subject"],
                ev["code"],
                "/".join(ev.get("tags") or []),
                status,
                "、".join(ev.get("sent_channels") or []),
                ev.get("filter_reason") or ev.get("route_reason") or "",
                ev["summary"],
            ]))
        return ("\ufeff" + buf.getvalue()).encode("utf-8")

    def export_events(self, limit=2000):
        events = []
        with self._lock:
            for start in range(0, max(0, limit), 1000):
                page = self.list_events(limit=min(1000, limit-start), offset=start)
                events.extend(page)
                if len(page) < 1000:
                    break
        return events
