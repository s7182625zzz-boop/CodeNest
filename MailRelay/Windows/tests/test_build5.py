import json
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from core.channels import validate_receipt, deliver_to_channel_once
from core.engine import mail_identity, MonitorManager
from core.storage import RelayStorage, route_digest


class DeliverySafety(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.db = RelayStorage(Path(work.name) / "test.db")
        self.addCleanup(self.db.close)

    def test_provider_contracts(self):
        for provider, good in [("Bark", {"code":200}), ("PushPlus", {"code":200}),
                               ("飞书", {"StatusCode":0}), ("飞书", {"code":0}),
                               ("企业微信", {"errcode":0}), ("钉钉", {"errcode":0}),
                               ("Server酱", {"code":0}), ("Telegram", {"ok":True})]:
            self.assertFalse(validate_receipt(provider, json.dumps(good)))
            for bad in ("", "[]", "{}", "null", "<html>maintenance</html>", '{"ok":"false"}',
                        '{"code":false,"errcode":false}', '{"code":500,"errcode":400}'):
                self.assertTrue(validate_receipt(provider, bad), (provider,bad))
        self.assertTrue(validate_receipt("飞书", '{"code":0,"StatusCode":1}'))

    def test_bark_no_false_positive(self):
        for body in ("", "<html>", '{"code":500}', '{"code":200}'):
            reply = SimpleNamespace(status=200, text=body, latency_ms=1)
            with patch("core.channels.http_request_detailed", return_value=reply):
                ch = dict(type="bark", url="https://example.invalid/test/")
                self.assertEqual(deliver_to_channel_once(ch, {}, guard=None).ok, body=='{"code":200}')
                ch["type"] = "webhook"
                self.assertTrue(deliver_to_channel_once(ch, {}, guard=None).ok)

    def test_changed_or_unverifiable_destination(self):
        m = MonitorManager.__new__(MonitorManager)
        m._lock = threading.RLock()
        m.storage = self.db
        m._delivery_stop = threading.Event()
        m._notify_change = lambda *args: None
        original = dict(id="ch", type="bark", url="https://example.invalid/old/", enabled=True)
        updated = m._sanitize_channel(dict(type="bark",url="https://example.invalid/new/"),original)
        m._config = dict(channels=[updated], default_channel_id="ch")
        for legacy in (False,True):
            ev = self.db.insert_event({})
            did = self.db.enqueue_deliveries(ev,[original])[0]
            if legacy:
                with self.db._write():
                    self.db._conn.execute("UPDATE deliveries SET acc_overrides_json='{}' WHERE id=?", (did,))
            with patch("core.engine.deliver_to_channel_once") as send:
                m._deliver_one(self.db.fetch_due_deliveries()[0], {})
                send.assert_not_called()
            self.assertEqual(self.db.get_deliveries_for_event(ev)[0]["status"],"dead_letter")
        self.assertEqual(route_digest(original), route_digest(dict(original,name="renamed")))
        for key in ("chat_id","headers","webhook_url","topic","type","api_base","token","bot_token","sendkey"):
            self.assertNotEqual(route_digest(original),route_digest(dict(original,**{key:"changed"})))

    def test_reused_message_id_and_duplicate(self):
        for uid,raw in enumerate((b"Subject: A\r\n\r\n1", b"Subject: B\r\n\r\n2",
                                  b"Subject: B\r\n\r\n2", b"Subject: B\r\n\r\n3"),1):
            key = mail_identity("user","box","1",uid,"<same>",raw)
            self.db.ingest("box","1",uid,key,{},[dict(id="test")],{})
        self.assertEqual(len(self.db.fetch_due_deliveries()),3)
        self.assertEqual(self.db.get_folder_state("box")["last_uid"],4)


    def test_private_mail_never_indexed_or_sent_locked(self):
        ev = self.db.insert_event(dict(subject="私密主题", code="763118", full_body="敏感正文",
                                       _protect_content=True, tags=["私密标签"], attachments=["私密.txt"]))
        self.db.enqueue_deliveries(ev,[dict(id="ch",type="bark",url="https://example.invalid")])
        row = self.db._conn.execute("SELECT * FROM events").fetchone()
        self.assertNotIn("私密",str(tuple(row)))
        self.assertNotIn("763118",str(tuple(row)))
        self.assertEqual(self.db.get_event(ev)["subject"],"私密主题")
        self.assertEqual(self.db.get_latest_otp()["code"],"763118")
        self.assertEqual(self.db.fetch_due_deliveries()[0]["event"]["full_body"],"敏感正文")
        self.assertFalse(self.db.list_events(keyword="敏感正文"))
        self.assertEqual(len(self.db.list_events(code_only=True)),1)
        with patch("core.storage.dpapi_unprotect",side_effect=RuntimeError):
            self.assertTrue(self.db.get_event(ev)["locked"])
            self.assertIsNone(self.db.get_latest_otp())
            self.assertTrue(self.db.fetch_due_deliveries()[0]["locked"])

    def test_protection_unavailable_does_not_store_plaintext(self):
        with patch("core.storage.dpapi_protect",side_effect=lambda x:x):
            with self.assertRaises(RuntimeError):
                self.db.ingest("box","1",7,"id",dict(_protect_content=True,subject="secret"),[],{})
        self.assertIsNone(self.db.get_folder_state("box"))
        self.assertFalse(self.db.list_events())

    def test_uid_reset_leaves_review_notice(self):
        from unittest.mock import Mock
        m = MonitorManager.__new__(MonitorManager)
        m.storage = self.db
        m._notify_change = Mock()
        acc = dict(email="a@example.org", folders=["INBOX"], mark_as_read=False, name="sample")
        m._current_acc_snapshot = lambda n: (acc,{})
        self.db.set_folder_state("a@example.org::INBOX","1",100)
        with patch("core.engine.select_folder",return_value=("2",10,9)):
            self.assertEqual(m._poll_account_once_queued("0:a@example.org",0,Mock()),0)
        self.assertEqual(self.db.get_folder_state("a@example.org::INBOX")["last_uid"],9)
        self.assertEqual(self.db.list_events()[0]["filter_reason"],"系统提醒")
        self.assertFalse(self.db.fetch_due_deliveries())
