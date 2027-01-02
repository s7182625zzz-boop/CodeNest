#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
多邮箱转发助手 Windows v1.0 — 自动化全栈测试与合规验证套件（纯 Python 标准库 unittest）
覆盖：DPAPI 加密与脱敏、IMAP RFC 3501/2177、MIME/OTP/标签、规则引擎与沙盒、
      8 通道分发与熔断、SQLite WAL 迁移与死信重试、HTTP/CSRF/CSP/路径穿越安全、
      Apple HIG 静态约束与 WCAG 2.1 AA 对比度全量数学验算。
"""

from __future__ import annotations

import base64
from datetime import datetime
import email.message
import hashlib
import hmac
import http.client
import http.server
import json
import os
from pathlib import Path
import re
import socket
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app_gui
import mail_forwarder as mf
from core.channels import ChannelGuardRegistry, deliver_to_channel_once
from core.crypto import (
    ACCOUNT_SECRET_FIELDS,
    decrypt_config_in_memory,
    dpapi_protect,
    dpapi_unprotect,
    encrypt_config_for_disk,
    inspect_disk_encryption_status,
    is_dpapi_available,
    is_encrypted_value,
    merge_preserved_secrets,
    redact_config_for_ui,
)
from core.engine import MonitorManager, prepare_email_event, resolve_account_settings
from core.imap_client import PersistentIMAPSession, decode_imap_utf7, encode_imap_utf7
from core.metrics import LatencyTracker
from core.mime_parser import (
    classify_email_tags,
    decode_mime_header,
    extract_attachments,
    extract_body_text,
    extract_verification_code,
    html_to_text,
)
from core.rules import dry_run_routing, is_in_quiet_hours, match_filters
from core.storage import RelayStorage


class TestCryptoAndRedaction(unittest.TestCase):
    def test_latency_tracker_nearest_rank_percentiles(self) -> None:
        lt = LatencyTracker(window=20)
        lt.record("a", 778)
        lt.record("b", 803)
        g = lt.global_summary()
        self.assertEqual(g["p50_ms"], 778)
        self.assertEqual(g["p95_ms"], 803)
        self.assertEqual(g["avg_ms"], 790)

    def test_dpapi_roundtrip_and_plaintext_compat(self) -> None:
        sample = "s3cr3t_授权码_!@#$%^&*()_中文"
        if is_dpapi_available():
            enc = dpapi_protect(sample)
            self.assertTrue(is_encrypted_value(enc))
            self.assertNotIn(sample, enc)
            self.assertEqual(dpapi_unprotect(enc), sample)
            # 重复加密幂等
            self.assertEqual(dpapi_protect(enc), enc)
        # 明文透传兼容
        self.assertEqual(dpapi_unprotect("plain_password_123"), "plain_password_123")

    def test_ui_redaction_and_secret_preservation(self) -> None:
        plain_cfg = {
            "bark": {"url": "https://api.day.app/REAL_BARK_KEY_XYZ/"},
            "accounts": [
                {
                    "enabled": True,
                    "name": "主邮箱",
                    "email": "me@qq.com",
                    "password": "REAL_IMAP_AUTH_CODE",
                    "bark_url": "https://api.day.app/OVERRIDE_KEY/",
                }
            ],
            "channels": [
                {
                    "id": "ch_fs",
                    "name": "飞书",
                    "type": "feishu",
                    "enabled": True,
                    "webhook_url": "https://open.feishu.cn/open-apis/bot/v2/hook/REAL_HOOK_999",
                    "secret": "REAL_FEISHU_SECRET",
                }
            ],
        }
        redacted = redact_config_for_ui(plain_cfg)
        blob = json.dumps(redacted, ensure_ascii=False)
        for secret in ("REAL_BARK_KEY_XYZ", "REAL_IMAP_AUTH_CODE", "OVERRIDE_KEY", "REAL_HOOK_999", "REAL_FEISHU_SECRET"):
            self.assertNotIn(secret, blob)
        self.assertTrue(redacted["accounts"][0]["has_password"])
        self.assertEqual(redacted["accounts"][0]["password"], "")
        self.assertTrue(redacted["channels"][0]["has_webhook_url"])
        self.assertTrue(redacted["channels"][0]["has_secret"])

        # 保存编辑时留空保持原密码
        merged_keep = merge_preserved_secrets({"password": "", "bark_url": ""}, plain_cfg["accounts"][0], ACCOUNT_SECRET_FIELDS)
        self.assertEqual(merged_keep["password"], "REAL_IMAP_AUTH_CODE")
        self.assertEqual(merged_keep["bark_url"], "https://api.day.app/OVERRIDE_KEY/")

        # 显式传入新密码则更新
        merged_new = merge_preserved_secrets({"password": "NEW_PASSWORD_888", "bark_url": ""}, plain_cfg["accounts"][0], ACCOUNT_SECRET_FIELDS)
        self.assertEqual(merged_new["password"], "NEW_PASSWORD_888")

        # 磁盘加密状态检查
        if is_dpapi_available():
            disk_enc = encrypt_config_for_disk(plain_cfg, enable_dpapi=True)
            st = inspect_disk_encryption_status(disk_enc)
            self.assertTrue(st["fully_encrypted"])
            self.assertEqual(st["plaintext_secrets"], 0)
            dec = decrypt_config_in_memory(disk_enc)
            self.assertEqual(dec["accounts"][0]["password"], "REAL_IMAP_AUTH_CODE")
            self.assertEqual(dec["channels"][0]["secret"], "REAL_FEISHU_SECRET")


class TestIMAPProtocol(unittest.TestCase):
    def test_modified_utf7_roundtrip(self) -> None:
        samples = [
            "INBOX",
            "已发送",
            "重要邮件",
            "财务&账单",
            "[Gmail]/所有邮件",
            "Work/2026 & Q1",
            "Sent Messages",
        ]
        for name in samples:
            enc = encode_imap_utf7(name)
            self.assertTrue(all(0x20 <= ord(c) <= 0x7E for c in enc), f"Non-ASCII in encoded: {enc}")
            self.assertEqual(decode_imap_utf7(enc), name)
        self.assertEqual(encode_imap_utf7("A&B"), "A&-B")

    def test_imap_idle_with_untagged_before_continuation(self) -> None:
        """模拟 RFC 2177 服务器：在 '+' 前先发一条 untagged '* OK'，随后推送 '* 42 EXISTS'。"""
        done_received = threading.Event()
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]

        def _server() -> None:
            conn, _ = srv.accept()
            with conn:
                conn.sendall(b"* OK [CAPABILITY IMAP4rev1 IDLE] Mock IMAP Ready\r\n")
                buf = b""
                while True:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    buf += chunk
                    while b"\r\n" in buf:
                        line, buf = buf.split(b"\r\n", 1)
                        parts = line.decode("ascii", errors="ignore").split(" ", 2)
                        if not parts:
                            continue
                        if parts[0].upper() == "DONE":
                            done_received.set()
                            conn.sendall(idle_tag + b" OK IDLE terminated\r\n")
                            continue
                        tag = parts[0].encode("ascii")
                        cmd = parts[1].upper() if len(parts) > 1 else ""
                        if cmd == "CAPABILITY":
                            conn.sendall(b"* CAPABILITY IMAP4rev1 IDLE\r\n" + tag + b" OK CAPABILITY completed\r\n")
                        elif cmd == "LOGIN":
                            conn.sendall(tag + b" OK LOGIN completed\r\n")
                        elif cmd in ("SELECT", "EXAMINE"):
                            conn.sendall(b"* 41 EXISTS\r\n* OK [UIDVALIDITY 1001] ok\r\n* OK [UIDNEXT 500] ok\r\n" + tag + b" OK SELECT completed\r\n")
                        elif cmd == "IDLE":
                            idle_tag = tag
                            # 故意在 + idling 前发送 untagged 行，验证不会误判 unsupported
                            conn.sendall(b"* OK Still here\r\n+ idling\r\n")
                            time.sleep(0.08)
                            conn.sendall(b"* 42 EXISTS\r\n")
                        elif cmd == "LOGOUT":
                            conn.sendall(b"* BYE Logging out\r\n" + tag + b" OK LOGOUT completed\r\n")
                            return

        t = threading.Thread(target=_server, daemon=True)
        t.start()
        try:
            acc = {
                "name": "MockIMAP",
                "email": "mock@local",
                "username": "mock@local",
                "password": "pwd",
                "provider": "custom",
                "auth_type": "password",
                "imap_host": "127.0.0.1",
                "imap_port": port,
                "use_ssl": False,
                "send_imap_id": False,
                "proxy": "",
                "folders": ["INBOX"],
            }
            with tempfile.TemporaryDirectory() as td:
                sess = PersistentIMAPSession(acc, Path(td))
                c = sess.ensure_connected()
                self.assertTrue(sess.supports_idle())
                c.select("INBOX", readonly=True)
                t0 = time.perf_counter()
                reason = sess.idle_wait(threading.Event(), threading.Event(), max_seconds=25)
                elapsed_ms = (time.perf_counter() - t0) * 1000
                self.assertEqual(reason, "exists")
                self.assertLess(elapsed_ms, 2000)
                self.assertTrue(done_received.wait(2.0))
                sess.close()
        finally:
            srv.close()


class TestMimeAndOTP(unittest.TestCase):
    def test_otp_extraction_suite(self) -> None:
        cases = [
            ("【阿里云】登录验证码", "您的验证码是 839201，5分钟内有效。", "839201"),
            ("GitHub verification", "Please enter this verification code:\n\n482-910\n\nValid for 10 min", "482910"),
            ("Apple ID", "Your Apple ID security code is 519 204.", "519204"),
            ("OpenAI Login", "Enter your one-time passcode below:\n\n774128", "774128"),
            ("Steam Guard", "Here is the Steam Guard code you need to login: K8P9X", "K8P9X"),
            ("AWS 2FA", "Your 2FA code: 918273", "918273"),
            ("验证码提醒", "660182 是您的验证码，切勿泄露。", "660182"),
            ("年度账单 2026", "感谢您在 2026 年的支持，订单金额 ¥1999，订单号 884210。", ""),
            ("Security code notice", "Copyright 2026 Example Inc. No code in this email.", ""),
            ("Payment Receipt", "Your verification code for invoice: ¥2026", ""),
            ("Cloudflare", "Your authentication code is:\n904512", "904512"),
            ("Confirm code", "Confirmation code: AB49X7", "AB49X7"),
            ("Encoding info", "Your code format is utf8 or base64 only.", ""),
        ]
        for subj, body, expected in cases:
            got = extract_verification_code(subj, body)
            self.assertEqual(got, expected, f"Failed for ({subj!r}, {body!r}): got {got!r}")

    def test_html_hidden_preheader_and_tags(self) -> None:
        raw_html = (
            '<html><body>'
            '<div style="display:none;font-size:0px;">HIDDEN TRACKING PREHEADER 999999</div>'
            '<script>var x=1;</script>'
            '<p>您好，检测到您的账号有异地登录。</p>'
            '<p>验证码：<strong>552819</strong></p>'
            '</body></html>'
        )
        txt = html_to_text(raw_html)
        self.assertNotIn("HIDDEN TRACKING", txt)
        self.assertNotIn("var x=1", txt)
        self.assertIn("552819", txt)
        tags = classify_email_tags("异地登录安全提醒", txt, code="552819", attachments=["report.pdf (10 KB)"])
        self.assertIn("验证码", tags)
        self.assertIn("安全提醒", tags)
        self.assertIn("含附件", tags)

    def test_rfc2231_attachment_and_gb18030_mime(self) -> None:
        msg = email.message.EmailMessage()
        msg["Subject"] = "=?utf-8?B?5rWL6K+V6YKu5Lu2?="
        msg["From"] = "=?utf-8?B?5rWL6K+V5Y+R5Lu25Lq6?= <sender@example.com>"
        msg.set_content("正文测试内容", subtype="plain", charset="utf-8")
        msg.add_attachment(b"PDFDATA1234567890", maintype="application", subtype="pdf", filename="月度账单.pdf")
        self.assertEqual(decode_mime_header(msg["Subject"]), "测试邮件")
        atts = extract_attachments(msg)
        self.assertEqual(len(atts), 1)
        self.assertIn("月度账单.pdf", atts[0])
        self.assertIn("B", atts[0])
        self.assertIn("正文测试内容", extract_body_text(msg))


class TestRulesAndDryRun(unittest.TestCase):
    def test_regex_wildcard_filters_and_quiet_hours(self) -> None:
        filters = {
            "include_senders": [],
            "exclude_senders": ["*@marketing.example.com"],
            "include_keywords": [],
            "exclude_keywords": ["/促销|限时特惠/i"],
        }
        ok1, _ = match_filters(filters, "Promo", "news@marketing.example.com", "Hi", "Body")
        self.assertFalse(ok1)
        ok2, _ = match_filters(filters, "Shop", "hi@shop.com", "双十一限时特惠", "详情")
        self.assertFalse(ok2)
        ok3, _ = match_filters(filters, "GitHub", "noreply@github.com", "PR merged", "Good job")
        self.assertTrue(ok3)

        self.assertTrue(is_in_quiet_hours("23:30-07:30", now=datetime(2026, 12, 31, 1, 15)))
        self.assertFalse(is_in_quiet_hours("23:30-07:30", now=datetime(2026, 12, 31, 14, 0)))

    def test_content_routing_rules_and_dry_run(self) -> None:
        cfg = {
            "default_channel_id": "ch_fs",
            "channels": [
                {"id": "ch_bark", "name": "iPhone Bark", "type": "bark", "enabled": True, "url": "https://api.day.app/k/"},
                {"id": "ch_fs", "name": "飞书群", "type": "feishu", "enabled": True, "webhook_url": "https://open.feishu.cn/h"},
            ],
            "routing_rules": [
                {
                    "id": "r_otp",
                    "name": "验证码走Bark",
                    "enabled": True,
                    "account_email": "",
                    "match_type": "has_code",
                    "pattern": "",
                    "action": "route",
                    "channel_ids": ["ch_bark"],
                    "bark_level": "timeSensitive",
                },
                {
                    "id": "r_drop",
                    "name": "屏蔽周报",
                    "enabled": True,
                    "account_email": "",
                    "match_type": "subject",
                    "pattern": "/weekly\\s+digest/i",
                    "action": "drop",
                    "channel_ids": [],
                },
            ],
            "accounts": [{"enabled": True, "name": "QQ", "email": "u@qq.com", "channel_ids": []}],
        }
        # 1) 验证码命中内容规则 -> iPhone Bark (忽略默认飞书)
        r1 = dry_run_routing(cfg, account_index=0, sender="Auth <a@b.com>", subject="Login", body="Your verification code is 492011")
        self.assertTrue(r1["would_push"])
        self.assertEqual(r1["code"], "492011")
        self.assertEqual([c["id"] for c in r1["target_channels"]], ["ch_bark"])
        self.assertEqual(r1["bark_level_override"], "timeSensitive")

        # 2) 周报命中 drop 规则 -> 不推送
        r2 = dry_run_routing(cfg, account_index=0, sender="News <n@b.com>", subject="Weekly Digest #42", body="Summary")
        self.assertFalse(r2["would_push"])
        self.assertEqual(r2["decision"], "rule_drop")

        # 3) 普通邮件 -> 跟随默认飞书
        r3 = dry_run_routing(cfg, account_index=0, sender="Boss <boss@co.com>", subject="会议纪要", body="请查收附件")
        self.assertTrue(r3["would_push"])
        self.assertEqual([c["id"] for c in r3["target_channels"]], ["ch_fs"])


class TestChannelsAndBreaker(unittest.TestCase):
    def test_mock_channels_signatures_429_and_breaker(self) -> None:
        received: list[tuple[str, dict]] = []
        fail_mode = {"mode": "ok"}

        class MockHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args) -> None:
                pass

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length") or "0")
                raw = self.rfile.read(length).decode("utf-8") if length else "{}"
                data = json.loads(raw)
                received.append((self.path, data))
                if fail_mode["mode"] == "429":
                    self.send_response(429)
                    self.send_header("Retry-After", "2")
                    self.end_headers()
                    self.wfile.write(b"rate limited")
                    return
                if fail_mode["mode"] == "500":
                    self.send_response(500)
                    self.end_headers()
                    self.wfile.write(b"server err")
                    return
                if self.path.startswith("/barkkey"):
                    resp = {"code": 200, "message": "success"}
                elif self.path.startswith("/feishu"):
                    resp = {"code": 0, "msg": "ok"}
                elif self.path.startswith("/dingtalk"):
                    resp = {"errcode": 0, "errmsg": "ok"}
                else:
                    resp = {"ok": True}
                body = json.dumps(resp).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), MockHandler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            guard = ChannelGuardRegistry(failure_threshold=2, open_seconds=30.0)
            ev = {
                "account": "测试邮箱",
                "email": "t@qq.com",
                "group": "邮件-测试",
                "sender": "Alice <a@b.com>",
                "subject": "验证码通知",
                "code": "112233",
                "tags": ["验证码"],
                "attachments": [],
                "summary": "您的验证码 112233",
                "time": "2026-12-31 12:00:00",
            }
            # Bark
            r_bark = deliver_to_channel_once(
                {"id": "c1", "type": "bark", "url": f"http://127.0.0.1:{port}/barkkey/"},
                ev,
                guard=guard,
            )
            self.assertTrue(r_bark.ok)
            self.assertEqual(r_bark.http_status, 200)

            # Feishu + HMAC-SHA256 签名验证
            feishu_secret = "FEISHU_SEC_TEST"
            r_fs = deliver_to_channel_once(
                {"id": "c2", "type": "feishu", "webhook_url": f"http://127.0.0.1:{port}/feishu", "secret": feishu_secret},
                ev,
                guard=guard,
            )
            self.assertTrue(r_fs.ok)
            fs_payload = received[-1][1]
            expected_sign = base64.b64encode(
                hmac.new(f"{fs_payload['timestamp']}\n{feishu_secret}".encode("utf-8"), digestmod=hashlib.sha256).digest()
            ).decode("utf-8")
            self.assertEqual(fs_payload["sign"], expected_sign)

            # DingTalk + URL 加签验证
            r_dd = deliver_to_channel_once(
                {"id": "c3", "type": "dingtalk", "webhook_url": f"http://127.0.0.1:{port}/dingtalk?access_token=abc", "secret": "SEC_DD"},
                ev,
                guard=guard,
            )
            self.assertTrue(r_dd.ok)
            self.assertIn("sign=", received[-1][0])

            # 429 Retry-After 解析 + 触发冷却
            fail_mode["mode"] = "429"
            r_429 = deliver_to_channel_once(
                {"id": "c4", "type": "webhook", "url": f"http://127.0.0.1:{port}/hook"},
                ev,
                guard=guard,
            )
            self.assertFalse(r_429.ok)
            self.assertEqual(r_429.http_status, 429)
            self.assertEqual(r_429.retry_after, 2.0)

            # 立即再调用应触发熔断保护
            r_brk = deliver_to_channel_once(
                {"id": "c4", "type": "webhook", "url": f"http://127.0.0.1:{port}/hook"},
                ev,
                guard=guard,
            )
            self.assertFalse(r_brk.ok)
            self.assertTrue(r_brk.circuit_open)
        finally:
            srv.shutdown()
            srv.server_close()


class TestSQLiteAndDeliveryQueue(unittest.TestCase):
    def test_wal_migration_and_delivery_dead_letter_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            state_json = root / "state.json"
            history_json = root / "history.json"
            state_json.write_text(json.dumps({
                "folders": {"u@qq.com::INBOX": {"uidvalidity": "99", "last_uid": 1234, "updated_at": "2026-12-30 10:00:00"}},
                "seen_message_ids": ["u@qq.com::<mid1@test>"],
            }), encoding="utf-8")
            history_json.write_text(json.dumps([
                {
                    "id": "ev_old_1",
                    "account": "QQ",
                    "email": "u@qq.com",
                    "group": "邮件-QQ",
                    "sender": "Alice <a@b.com>",
                    "subject": "历史测试邮件",
                    "code": "445566",
                    "summary": "摘要内容",
                    "pushed": True,
                    "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                }
            ], ensure_ascii=False), encoding="utf-8")

            stg = RelayStorage(root / "data.db", legacy_state_path=state_json, legacy_history_path=history_json)
            try:
                stats = stg.get_storage_stats()
                self.assertEqual(stats["journal_mode"], "WAL")
                self.assertEqual(stats["integrity"], "ok")
                self.assertEqual(stats["events_count"], 1)
                # 旧文件原封不动保留
                self.assertTrue(state_json.exists())
                self.assertTrue(history_json.exists())
                self.assertEqual(stg.get_folder_state("u@qq.com::INBOX")["last_uid"], 1234)
                self.assertTrue(stg.is_seen_message("u@qq.com::<mid1@test>"))

                # 新事件入队并测试失败 -> 重试 -> 死信 -> 手动恢复 -> 送达
                ev_id = stg.insert_event({
                    "id": "ev_new_1",
                    "account": "QQ",
                    "email": "u@qq.com",
                    "group": "邮件-QQ",
                    "sender": "Bob <b@c.com>",
                    "subject": "关键告警",
                    "code": "",
                    "summary": "磁盘 95%",
                    "pushed": False,
                })
                dids = stg.enqueue_deliveries(
                    ev_id,
                    [{"id": "ch1", "name": "飞书", "type": "feishu"}],
                    max_attempts=2,
                )
                self.assertEqual(len(dids), 1)
                due = stg.fetch_due_deliveries()
                self.assertEqual(len(due), 1)

                _, st1 = stg.mark_delivery_failed(dids[0], error="timeout #1", retry_after=0.01)
                self.assertEqual(st1, "retrying")
                _, st2 = stg.mark_delivery_failed(dids[0], error="timeout #2")
                self.assertEqual(st2, "dead_letter")
                self.assertEqual(stg.get_delivery_queue_counts()["dead_letter"], 1)

                # 一键恢复死信并送达成功
                recovered = stg.retry_all_failed_deliveries()
                self.assertEqual(recovered, 1)
                stg.mark_delivery_sent(dids[0], latency_ms=128, http_status=200)
                ev_detail = stg.get_event(ev_id)
                self.assertTrue(ev_detail["pushed"])
                self.assertEqual(ev_detail["sent_channels"], ["飞书"])
                self.assertEqual(ev_detail["deliveries"][0]["latency_ms"], 128)

                # 健康统计、24h 趋势与 CSV 导出
                health = stg.get_channel_health_stats()
                self.assertEqual(health["ch1"]["success_rate"], 100.0)
                self.assertEqual(len(stg.get_hourly_throughput(24)), 24)
                csv_bytes = stg.export_events_csv()
                self.assertIn("关键告警", csv_bytes.decode("utf-8"))
            finally:
                stg.close()

    def test_async_delivery_worker_end_to_end(self) -> None:
        """端到端验证异步 DeliveryWorker 监听 SQLite 队列、实际推送到 HTTP 通道并写回送达回执。"""
        hit = threading.Event()

        class OKHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args) -> None:
                pass

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length") or "0")
                if length:
                    self.rfile.read(length)
                hit.set()
                body = b'{"ok": true}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), OKHandler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            with tempfile.TemporaryDirectory() as td:
                root = Path(td)
                cfg_path = root / "config.json"
                cfg_path.write_text(json.dumps({
                    "channels": [
                        {"id": "ch_wh", "name": "本地Webhook", "type": "webhook", "enabled": True, "url": f"http://127.0.0.1:{port}/hook"}
                    ],
                    "default_channel_id": "ch_wh",
                    "accounts": [],
                }, ensure_ascii=False), encoding="utf-8")
                mgr = MonitorManager(
                    cfg_path,
                    root / "state.json",
                    db_path=root / "data.db",
                    history_path=root / "history.json",
                    token_dir=root / "tokens",
                )
                try:
                    ev_id = mgr.storage.insert_event({
                        "id": "ev_async_1",
                        "account": "测试",
                        "email": "a@b.com",
                        "group": "邮件-测试",
                        "sender": "Sys <sys@b.com>",
                        "subject": "异步投递验证",
                        "code": "778899",
                        "summary": "测试持久化队列送达",
                        "pushed": False,
                    })
                    mgr.storage.enqueue_deliveries(ev_id, mgr.get_config()["channels"])
                    mgr._delivery_wake.set()
                    self.assertTrue(hit.wait(4.0), "DeliveryWorker did not deliver within 4s")
                    time.sleep(0.15)
                    detail = mgr.get_event_detail(ev_id)
                    self.assertTrue(detail["pushed"])
                    self.assertEqual(detail["deliveries"][0]["status"], "sent")
                    self.assertGreater(detail["deliveries"][0]["latency_ms"], 0)
                finally:
                    mgr.shutdown()
        finally:
            srv.shutdown()
            srv.server_close()


class TestServerSecurityAndAPI(unittest.TestCase):
    def test_auth_csrf_csp_path_traversal_and_secret_redaction(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cfg_path = root / "config.json"
            cfg_path.write_text(json.dumps({
                "bark": {"url": "https://api.day.app/TOP_SECRET_BARK/"},
                "channels": [
                    {"id": "ch1", "name": "iPhone Bark", "type": "bark", "enabled": True, "url": "https://api.day.app/TOP_SECRET_BARK/"}
                ],
                "default_channel_id": "ch1",
                "accounts": [
                    {"enabled": False, "name": "QQ", "provider": "qq", "email": "u@qq.com", "password": "TOP_SECRET_IMAP_PASSWORD"}
                ],
            }, ensure_ascii=False), encoding="utf-8")

            log_h = app_gui.MemoryLogHandler(maxlen=50)
            mgr = MonitorManager(
                cfg_path,
                root / "state.json",
                db_path=root / "data.db",
                history_path=root / "history.json",
                token_dir=root / "tokens",
                providers_meta=app_gui.PROVIDER_META,
            )
            token = "test_session_tok_1234567890"
            srv = app_gui.AppHTTPServer(
                ("127.0.0.1", 0),
                mgr,
                log_h,
                lambda: None,
                lambda: None,
                session_token=token,
                ui_dir=ROOT / "ui",
            )
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                def req(method: str, path: str, headers: dict | None = None, body: dict | None = None):
                    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5.0)
                    hdrs = dict(headers or {})
                    data = None
                    if body is not None:
                        data = json.dumps(body).encode("utf-8")
                        hdrs["Content-Type"] = "application/json"
                    c.request(method, path, body=data, headers=hdrs)
                    r = c.getresponse()
                    raw = r.read().decode("utf-8", errors="replace")
                    rh = {k.lower(): v for k, v in r.getheaders()}
                    c.close()
                    return r.status, rh, raw

                # 1) 首页必须注入严格 CSP（无 unsafe-inline）与 HttpOnly SameSite=Strict Cookie
                st, hdrs, html_body = req("GET", "/")
                self.assertEqual(st, 200)
                csp = hdrs.get("content-security-policy", "")
                self.assertIn("script-src 'self'", csp)
                self.assertIn("style-src 'self'", csp)
                self.assertNotIn("unsafe-inline", csp)
                self.assertEqual(hdrs.get("x-frame-options"), "DENY")
                self.assertEqual(hdrs.get("x-content-type-options"), "nosniff")
                self.assertIn("HttpOnly", hdrs.get("set-cookie", ""))
                self.assertIn("SameSite=Strict", hdrs.get("set-cookie", ""))
                self.assertIn(token, html_body)

                # 2) 无令牌访问 /api/state -> 403
                st, _, _ = req("GET", "/api/state")
                self.assertEqual(st, 403)

                # 3) 仅带 Cookie 不带 X-MF-Token 发 POST -> 403（免疫 CSRF）
                st, _, _ = req("POST", "/api/accounts/delete", headers={"Cookie": f"mf_session={token}"}, body={"index": 0})
                self.assertEqual(st, 403)

                # 4) 恶意 Origin -> 403
                st, _, _ = req("GET", "/api/state", headers={"X-MF-Token": token, "Origin": "https://evil.example"})
                self.assertEqual(st, 403)

                # 5) 路径穿越 -> 403
                st, _, _ = req("GET", "/styles/../../config.json")
                self.assertEqual(st, 403)

                # 6) 合法令牌获取 /api/state：绝不能泄露任何明文密钥！
                st, _, raw = req("GET", "/api/state", headers={"X-MF-Token": token})
                self.assertEqual(st, 200)
                self.assertNotIn("TOP_SECRET_BARK", raw)
                self.assertNotIn("TOP_SECRET_IMAP_PASSWORD", raw)

                # 7) 编辑账号但留空密码 -> 后端必须保留原密码
                st, _, _ = req(
                    "POST",
                    "/api/accounts/save",
                    headers={"X-MF-Token": token},
                    body={"index": 0, "account": {"enabled": False, "name": "QQ改名", "provider": "qq", "email": "u@qq.com", "password": ""}},
                )
                self.assertEqual(st, 200)
                self.assertEqual(mgr.get_config()["accounts"][0]["password"], "TOP_SECRET_IMAP_PASSWORD")

                # 8) 一键启用 DPAPI 静态加密并验证磁盘密文
                if is_dpapi_available():
                    st, _, _ = req("POST", "/api/security/dpapi", headers={"X-MF-Token": token}, body={"enable": True})
                    self.assertEqual(st, 200)
                    disk_txt = cfg_path.read_text(encoding="utf-8")
                    self.assertNotIn("TOP_SECRET_IMAP_PASSWORD", disk_txt)
                    self.assertNotIn("TOP_SECRET_BARK", disk_txt)
                    self.assertIn("dpapi:v1:", disk_txt)

                # 9) 体检、指标与沙盒模拟接口正常
                for ep in ("/api/diagnostics", "/api/metrics", "/api/history/export?format=csv"):
                    st, _, _ = req("GET", ep, headers={"X-MF-Token": token})
                    self.assertEqual(st, 200, f"GET {ep} failed with {st}")
                st, _, dr_raw = req(
                    "POST",
                    "/api/rules/dry-run",
                    headers={"X-MF-Token": token},
                    body={"account_index": 0, "sender": "s@b.com", "subject": "OTP", "body": "验证码：987654"},
                )
                self.assertEqual(st, 200)
                self.assertEqual(json.loads(dr_raw)["data"]["code"], "987654")
            finally:
                srv.shutdown()
                srv.server_close()
                mgr.shutdown()


class TestAppleHIGAndContrast(unittest.TestCase):
    def test_zero_inline_handlers_zero_inline_styles_zero_cdn(self) -> None:
        html_src = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
        js_files = list((ROOT / "ui" / "js").glob("*.js"))
        css_files = list((ROOT / "ui" / "styles").glob("*.css"))

        # Strict CSP: HTML 与 JS 模板中禁止任何内联事件处理器和内联 style 属性
        inline_event_re = re.compile(r"\bon(?:click|change|input|keydown|keyup|toggle|submit|focus|blur)\s*=", re.IGNORECASE)
        inline_style_re = re.compile(r"\sstyle\s*=\s*['\"]", re.IGNORECASE)
        self.assertIsNone(inline_event_re.search(html_src), "Found inline event handler in index.html")
        self.assertIsNone(inline_style_re.search(html_src), "Found inline style attribute in index.html")
        self.assertNotIn("<style", html_src.lower())

        for jf in js_files:
            txt = jf.read_text(encoding="utf-8")
            self.assertIsNone(inline_event_re.search(txt), f"Found inline event handler in {jf.name}")
            self.assertIsNone(inline_style_re.search(txt), f"Found inline style attribute in {jf.name}")

        # 零外部 CDN 资源
        for f in [ROOT / "ui" / "index.html", *css_files]:
            txt = f.read_text(encoding="utf-8")
            self.assertIsNone(re.search(r'(?:src|href|url)\s*=\s*["\']https?://', txt, re.IGNORECASE), f"External CDN URL in {f.name}")

        # 严守用户偏好：主页不得包含转发记录或具体邮箱地址容器，侧边栏底部保持干净无退出按钮
        home_sec = html_src.split('id="view-home"')[1].split("</section>")[0]
        self.assertNotIn("homeRecent", home_sec)
        self.assertNotIn("homeLiveChips", home_sec)
        sidebar_sec = html_src.split("<aside")[1].split("</aside>")[0]
        self.assertNotIn("quit-app", sidebar_sec)

        # DOM ID 完整性检查
        defined_ids = set(re.findall(r'\bid="([^"]+)"', html_src))
        for jf in js_files:
            defined_ids |= set(re.findall(r'\bid="([^"]+)"', jf.read_text(encoding="utf-8")))
        referenced_ids: set[str] = set()
        for jf in js_files:
            referenced_ids |= set(re.findall(r'getElementById\([\'"]([^\'"]+)[\'"]\)', jf.read_text(encoding="utf-8")))
        missing = referenced_ids - defined_ids
        self.assertEqual(missing, set(), f"Orphan getElementById references: {missing}")

    def test_wcag_aa_contrast_all_light_and_dark_pairs(self) -> None:
        """精确按 W3C WCAG 2.1 相对亮度与 Alpha 混合公式验算 Light & Dark 全量配色对 >= 4.5:1。"""
        tokens_css = (ROOT / "ui" / "styles" / "tokens.css").read_text(encoding="utf-8")

        def parse_vars(block: str) -> dict[str, str]:
            return dict(re.findall(r"(--[a-z0-9-]+)\s*:\s*([^;]+);", block))

        light_block = tokens_css.split("@media (prefers-color-scheme: dark)")[0]
        dark_block = tokens_css.split(':root[data-theme="dark"] {')[1].split("}")[0]
        light_vars = parse_vars(light_block)
        dark_vars = dict(light_vars)
        dark_vars.update(parse_vars(dark_block))

        def parse_color(val: str) -> tuple[float, float, float, float]:
            v = val.strip()
            if v.startswith("#"):
                h = v[1:]
                return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 1.0
            m = re.match(r"rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)(?:\s*,\s*([\d.]+))?\s*\)", v)
            if m:
                return float(m.group(1)), float(m.group(2)), float(m.group(3)), float(m.group(4) if m.group(4) else 1.0)
            raise ValueError(f"Unparsed color: {val}")

        def blend(fg: tuple[float, float, float, float], bg: tuple[float, float, float]) -> tuple[float, float, float]:
            a = fg[3]
            return (a * fg[0] + (1 - a) * bg[0], a * fg[1] + (1 - a) * bg[1], a * fg[2] + (1 - a) * bg[2])

        def rel_lum(rgb: tuple[float, float, float]) -> float:
            def lin(ch: float) -> float:
                c = ch / 255.0
                return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
            return 0.2126 * lin(rgb[0]) + 0.7152 * lin(rgb[1]) + 0.0722 * lin(rgb[2])

        def contrast(c1: tuple[float, float, float], c2: tuple[float, float, float]) -> float:
            l1, l2 = rel_lum(c1), rel_lum(c2)
            hi, lo = max(l1, l2), min(l1, l2)
            return (hi + 0.05) / (lo + 0.05)

        failures = []
        for mode_name, vmap in (("light", light_vars), ("dark", dark_vars)):
            bg_cell = parse_color(vmap["--bg-cell"])[:3]
            bg_grouped = parse_color(vmap["--bg-grouped"])[:3]
            bg_inset = parse_color(vmap["--bg-inset"])[:3]
            fill2_on_cell = blend(parse_color(vmap["--fill-2"]), bg_cell)
            fill_on_cell = blend(parse_color(vmap["--fill"]), bg_cell)
            console_bg = parse_color(vmap["--console-bg"])[:3]

            pairs = [
                ("label on cell", vmap["--label"], bg_cell),
                ("label-2 on cell", vmap["--label-2"], bg_cell),
                ("label on grouped", vmap["--label"], bg_grouped),
                ("label-2 on grouped", vmap["--label-2"], bg_grouped),
                ("label on inset", vmap["--label"], bg_inset),
                ("label-2 on inset", vmap["--label-2"], bg_inset),
                ("placeholder on fill-2", vmap["--placeholder"], fill2_on_cell),
                ("accent-text on cell", vmap["--accent-text"], bg_cell),
                ("accent-text on fill-2", vmap["--accent-text"], fill2_on_cell),
                ("accent-text on fill", vmap["--accent-text"], fill_on_cell),
                ("accent-text on tint-accent", vmap["--accent-text"], blend(parse_color(vmap["--tint-accent"]), bg_cell)),
                ("white on accent-fill", "#ffffff", parse_color(vmap["--accent-fill"])[:3]),
                ("white on red-fill", "#ffffff", parse_color(vmap["--red-fill"])[:3]),
                ("red-text on tint-red", vmap["--red-text"], blend(parse_color(vmap["--tint-red"]), bg_cell)),
                ("red-text on tint-red-hover", vmap["--red-text"], blend(parse_color(vmap["--tint-red-hover"]), bg_cell)),
                ("green-text on tint-green", vmap["--green-text"], blend(parse_color(vmap["--tint-green"]), bg_cell)),
                ("orange-text on tint-orange", vmap["--orange-text"], blend(parse_color(vmap["--tint-orange"]), bg_cell)),
                ("purple-text on tint-purple", vmap["--purple-text"], blend(parse_color(vmap["--tint-purple"]), bg_cell)),
                ("console-text on console", vmap["--console-text"], console_bg),
                ("console-muted on console", vmap["--console-muted"], console_bg),
                ("console-warn on console", vmap["--console-warn"], console_bg),
                ("console-err on console", vmap["--console-err"], console_bg),
            ]
            for pname, fg_str, bg_rgb in pairs:
                fg_rgb = blend(parse_color(fg_str), bg_rgb)
                ratio = contrast(fg_rgb, bg_rgb)
                if ratio < 4.5:
                    failures.append(f"{mode_name} | {pname}: {ratio:.2f}:1 (< 4.5:1)")

        self.assertEqual(failures, [], "WCAG AA contrast failures:\n" + "\n".join(failures))


if __name__ == "__main__":
    unittest.main(verbosity=2)
