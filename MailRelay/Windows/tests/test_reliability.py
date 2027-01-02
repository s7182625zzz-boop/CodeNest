"""No external accounts, credentials, sockets or notifications."""
import csv
import io
import sqlite3
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import engine
from core.storage import RelayStorage

CHANNEL = {"id": "demo", "type": "webhook"}
KEY = "demo@example.org::INBOX"


class Reliability(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "relay.db"
        self.db = RelayStorage(self.path)
        self.addCleanup(lambda: self.db.close())
        self.db.set_folder_state(KEY, "7", 10)

    def put(self, uid, key=None):
        return self.db.ingest(KEY, "7", uid, key or str(uid), {"subject": str(uid)}, [CHANNEL], {})

    def test_atomic_failure_at_every_stage(self):
        for name in ["insert_event", "enqueue_deliveries", "mark_seen_message", "set_folder_state"]:
            original = getattr(self.db, name)
            def crash(*args, **kwargs):
                original(*args, **kwargs)
                raise sqlite3.OperationalError("simulated full disk")
            with self.subTest(name=name), patch.object(self.db, name, crash):
                with self.assertRaises(sqlite3.OperationalError):
                    self.put(11)
            self.db.close()
            self.db = RelayStorage(self.path)
            self.assertEqual(self.db.get_folder_state(KEY)["last_uid"], 10)
            self.assertEqual(self.db.count_events(), 0)
            self.assertEqual(self.db.fetch_due_deliveries(), [])
            self.assertFalse(self.db.is_seen_message("11"))
        self.assertTrue(self.put(11))
        self.db.close()
        self.db = RelayStorage(self.path)
        self.assertFalse(self.put(11))
        self.assertEqual(len(self.db.fetch_due_deliveries()), 1)

    def test_concurrent_duplicate(self):
        other = RelayStorage(self.path)
        self.addCleanup(other.close)
        with ThreadPoolExecutor(max_workers=6) as pool:
            flags = list(pool.map(lambda i: (other if i % 2 else self.db).ingest(
                KEY, "7", 11, "unique", {}, [CHANNEL], {}), range(50)))
        self.assertEqual(sum(flags), 1)
        self.assertFalse(self.put(12, "unique"))
        self.assertEqual(self.db.get_folder_state(KEY)["last_uid"], 12)
        self.assertEqual(len(self.db.fetch_due_deliveries()), 1)

    def test_history_retention(self):
        for i in range(11, 15):
            self.put(i)
        pending, retry, dead, sent = self.db.fetch_due_deliveries()
        self.db.mark_delivery_failed(retry["delivery_id"], error="offline")
        for _ in range(5):
            self.db.mark_delivery_failed(dead["delivery_id"], error="offline")
        self.db.mark_delivery_sent(sent["delivery_id"], latency_ms=1, http_status=200)
        for i in range(205):
            self.db.insert_event({"subject":str(i)})
        self.db.prune_old_events(200)
        self.db.clear_history()
        self.assertEqual({e["id"] for e in self.db.list_events()},
                         {x["event_id"] for x in (pending, retry, dead)})

    def test_colliding_id_cannot_delete_work(self):
        self.put(11)
        event_id = self.db.fetch_due_deliveries()[0]["event_id"]
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.insert_event({"id": event_id})
        self.assertEqual(len(self.db.fetch_due_deliveries()), 1)

    def test_csv_literals_and_paging(self):
        for i in range(1001):
            self.db.insert_event({"subject": "  =2+3", "sender": "@test", "summary": "hello,\nworld"})
        rows = list(csv.reader(io.StringIO(self.db.export_events_csv().decode("utf-8-sig"))))
        self.assertEqual(len(rows), 1002)
        self.assertEqual(rows[1][3:5], ["'@test", "'  =2+3"])
        self.assertEqual(rows[1][-1], "hello,\nworld")

    def test_out_of_order_burst_and_failed_fetch(self):
        mgr = object.__new__(engine.MonitorManager)
        mgr.storage = self.db
        mgr._delivery_wake = threading.Event()
        acc = {"email": "demo@example.org", "name":"Demo", "folders":["INBOX"],
               "mark_as_read":False, "max_push_per_poll":3}
        mgr._current_acc_snapshot = lambda idx: (acc, {})
        wake = threading.Event()
        def poll():
            wake.clear()
            session = Mock()
            session.ensure_connected.return_value.uid.return_value = ("NO", [])
            return mgr._poll_account_once_queued("0:demo@example.org", 0, session, wake)
        def prepare(a, c, raw, **kwargs):
            return True, {"subject": raw.decode(), "id": "demo_"+raw.decode()}, [CHANNEL], {}
        with patch.object(engine, "select_folder", return_value=("7", 34, 33)), \
             patch.object(engine, "search_uids", return_value=list(range(33, 9, -1))+[12]), \
             patch.object(engine, "prepare_email_event", side_effect=prepare), \
             patch.object(engine, "fetch_raw_email", return_value=None) as fetch:
            with self.assertRaises(IOError):
                poll()
            self.assertEqual(self.db.get_folder_state(KEY)["last_uid"], 10)
            fetch.side_effect = lambda c, uid, **kw: str(uid).encode()
            for index in range(8):
                self.assertEqual(poll(), 2 if index == 7 else 3)
                self.assertEqual(wake.is_set(), index != 7)
            self.assertEqual(poll(), 0)
        self.assertEqual([int(x["event"]["subject"]) for x in self.db.fetch_due_deliveries(limit=50)],
                         list(range(11,34)))


    def test_archive_filters_and_stable_page(self):
        self.put(11)
        self.db.insert_event({"subject":"普通邮件","account":"Alpha","filter_reason":"静音"})
        self.db.insert_event({"subject":"含通配符","full_body":"完成 100%_","account":"Beta"})
        self.assertEqual(len(self.db.list_events(keyword="100%_")),1)
        self.assertEqual(len(self.db.list_events(keyword="100%_X")),0)
        self.assertEqual(len(self.db.list_events(status="FILTERED")),1)
        self.assertEqual(len(self.db.list_events(status="QUEUE")),1)
        page = {}
        self.db.list_events(limit=2,offset=400,page_info=page)
        self.assertEqual(page,dict(total=3,limit=2,offset=2))
        self.assertEqual(self.db.history_accounts(),["Alpha","Beta"])

    def test_cursor_never_regresses_or_crosses_validity(self):
        self.put(11)
        self.db.set_folder_state(KEY, "7", 8)
        self.assertEqual(self.db.get_folder_state(KEY)["last_uid"],11)
        self.db.set_folder_state(KEY, "8", 1)
        with self.assertRaises(RuntimeError):
            self.put(12)
        self.assertEqual(self.db.get_folder_state(KEY)["last_uid"],1)

    def test_real_process_interruption(self):
        import subprocess
        # A child exits without closing SQLite, while writing an uncommitted queue item.
        code = """
from pathlib import Path
from core.storage import RelayStorage
import os,sys
s=RelayStorage(Path(sys.argv[1]))
with s._write():
    s.insert_event({'id':'orphan'})
    s.enqueue_deliveries('orphan',[{'id':'sink'}])
    s.mark_seen_message('interrupted')
    s.set_folder_state('demo@example.org::INBOX','7',11)
    os._exit(72)
"""
        self.db.close()
        result = subprocess.run([sys.executable,"-B","-c",code,str(self.path)],
            cwd=Path(__file__).resolve().parents[1],timeout=15)
        self.assertEqual(result.returncode,72)
        self.db = RelayStorage(self.path)
        self.assertEqual(self.db.count_events(),0)
        self.assertFalse(self.db.is_seen_message("interrupted"))
        self.assertEqual(self.db.get_folder_state(KEY)["last_uid"],10)
        self.assertEqual(self.db.fetch_due_deliveries(),[])
        self.assertEqual(self.db.get_storage_stats(verify=True)["integrity"],"ok")
