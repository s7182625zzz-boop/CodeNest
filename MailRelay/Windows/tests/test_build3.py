"""Regression checks for mail routing, batching, search and aggregate invalidation."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import engine, imap_client as imap
from core.storage import RelayStorage

class BatchTests(unittest.TestCase):
    def test_standard_imaplib_literal_parser(self):
        import imaplib, socketserver, threading
        class Local(socketserver.StreamRequestHandler):
            def handle(self):
                self.wfile.write(b"* OK synthetic mailbox\r\n")
                while line := self.rfile.readline():
                    tag, op, *_ = line.split()
                    if op==b"CAPABILITY":
                        self.wfile.write(b"* CAPABILITY IMAP4rev1\r\n")
                    if op==b"EXAMINE":
                        self.wfile.write(b"* 2 EXISTS\r\n")
                    if op==b"UID":
                        self.wfile.write(b"* 2 FETCH (RFC822.SIZE 3 BODY[]<0> {3}\r\ntwo UID 12)\r\n"
                                         b"* 1 FETCH (UID 11 RFC822.SIZE 3 BODY[]<0> {3}\r\none)\r\n")
                    if op==b"LOGOUT":
                        self.wfile.write(b"* BYE done\r\n")
                        return
                    self.wfile.write(tag+b" OK done\r\n")
        with socketserver.TCPServer(("127.0.0.1",0),Local) as server:
            thread=threading.Thread(target=server.handle_request,daemon=True)
            thread.start()
            with imaplib.IMAP4(*server.server_address,timeout=3) as client:
                client.login("demo","dummy")
                client.select(readonly=True)
                self.assertEqual(imap.fetch_recent_window(client,10,13,10),{11:b"one",12:b"two"})
            thread.join(4)
            self.assertFalse(thread.is_alive())

    def test_contiguous_window_rejects_holes_truncation_and_unexpected_uids(self):
        conn=Mock()
        first=(b"1 (UID 1 RFC822.SIZE 3 BODY[]<0> {3}",b"one")
        second=(b"2 (BODY[]<0> {3}",b"two")
        conn.uid.return_value="OK",[second,b" UID 2 RFC822.SIZE 3)", first,b")"]
        self.assertEqual(imap.fetch_recent_window(conn,0,3,10),{1:b"one",2:b"two"})
        for tail in (b" UID 5 RFC822.SIZE 3)",b" UID 2 RFC822.SIZE 7)", b" UID 2)",b" UID 2 RFC822.SIZE 3 UID 1)"):
            conn.uid.return_value="OK",[first,b")",second,tail]
            self.assertEqual(imap.fetch_recent_window(conn,0,3,10),{})
        conn.uid.reset_mock()
        self.assertEqual(imap.fetch_recent_window(conn,0,300000000,10),{})
        self.assertEqual(imap.fetch_recent_window(conn,0,None,10),{})
        conn.uid.assert_not_called()

    def test_reversed_literals_with_trailing_uid(self):
        conn = Mock()
        conn.uid.side_effect = [
            ("OK",[b"1 (UID 42 RFC822.SIZE 3)",b"2 (RFC822.SIZE 3 UID 43)"]),
            ("OK",[(b"2 (BODY[] {3}",b"two"),b" UID 43)",
                   (b"1 (UID 42 BODY[] {3}",b"one"),b")"])]
        self.assertEqual(imap.prefetch_small_messages(conn,[42,43]),{42:b"one",43:b"two"})
        self.assertIn("PEEK",conn.uid.call_args.args[-1])

    def test_large_and_partial_or_unrelated_responses(self):
        conn=Mock()
        conn.uid.side_effect=[
            ("OK",[b"1 (UID 1 RFC822.SIZE 99999999)",b"2 (UID 2 RFC822.SIZE 4)",
                   b"3 (UID 3 RFC822.SIZE 3)",b"4 (UID 4 RFC822.SIZE 4)"]),
            ("OK",[(b"2 (UID 2 BODY[] {3}",b"bad"),b")",
                   (b"3 (BODY[] {3}",b"bad"),b")",
                   (b"9 (UID 99 BODY[] {4}",b"oops"),b")",
                   (b"4 (UID 4 BODY[] {4}",b"good"),b")"])]
        self.assertEqual(imap.prefetch_small_messages(conn,[1,2,3,4]),{4:b"good"})
        self.assertEqual(conn.uid.call_args.args[1],"2,3,4")

    def test_failed_size_fetch_and_abort(self):
        conn=Mock()
        conn.uid.return_value="NO",[]
        self.assertEqual(imap.prefetch_small_messages(conn,[1,2]),{})
        conn.uid.side_effect=imap.imaplib.IMAP4.abort("lost connection")
        with self.assertRaises(imap.imaplib.IMAP4.abort):
            imap.prefetch_small_messages(conn,[1,2])

    def test_search_failure_is_not_a_successful_empty_poll(self):
        conn=Mock()
        for response in (("NO",[]),("BAD",[b"invalid"]),("OK",[b"1 bad 2"])):
            conn.uid.return_value=response
            with self.assertRaises(IOError):
                imap.search_uids(conn,"ALL")
        conn.uid.return_value=("OK",[b""])
        self.assertEqual(imap.search_uids(conn,"ALL"),[])

    def test_large_mail_failure_does_not_download_attachment(self):
        conn=Mock()
        conn.uid.side_effect=[("OK",[b"2 (UID 7 RFC822.SIZE 20000000)"]),("NO",[])]
        with self.assertRaises(IOError):
            imap.fetch_raw_email(conn,7)
        self.assertEqual(conn.uid.call_count,2)


class RouteTests(unittest.TestCase):
    def setUp(self):
        self.raw=b"Subject: Payroll\r\nFrom: person@example.org\r\n\r\nprivate"
        self.config={"channels":[{"id":"private","type":"webhook","enabled":True},
                                 {"id":"shared","type":"bark","enabled":True,"url":"https://bark.invalid/shared"}],
                     "bark":{"url":"https://bark.invalid/shared"},"default_channel_id":"private"}
    def targets(self,**kwargs):
        a=engine.resolve_account_settings({"email":"demo@example.org",**kwargs},self.config)
        ok,meta,channels,_=engine.prepare_email_event(a,self.config,self.raw)
        return [c["id"] for c in channels]
    def test_inherited_bark_not_added_to_private_route(self):
        self.assertEqual(self.targets(),["private"])
        self.assertEqual(self.targets(bark_url="https://bark.invalid/personal"),["private","ch_acc_bark_override"])
    def test_legacy_global_bark_migration(self):
        del self.config["channels"]
        self.assertEqual(self.targets(),["ch_bark_default"])
    def test_disabled_target_is_not_replaced(self):
        self.config["channels"][0]["enabled"]=False
        self.assertEqual(self.targets(),[])
        self.assertEqual(self.targets(channel_ids=["private"]),[])
        self.config["default_channel_id"]="shared"
        self.config["routing_rules"]=[dict(match_type="subject",pattern="Payroll",action="route",channel_ids=["private"])]
        self.assertEqual(self.targets(),[])
    def test_repeat_channel_in_rule_sends_once(self):
        self.config["routing_rules"]=[dict(match_type="subject",pattern="Payroll",action="route",channel_ids=["private","private"])]
        self.assertEqual(self.targets(),["private"])


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"test.db"
        self.db=RelayStorage(self.path)
        self.addCleanup(self.db.close)

    def test_index_and_scan_agree_and_deleted_records_disappear(self):
        subjects=['alpha 中文检索','Alpha 100%_ literal','a "quoted" value','x AND y','合同通知','foo+bar','hello.world']
        for title in subjects:
            self.db.insert_event({"subject":title})
        for term in ('合同','中文检索','ALPHA','100%_', 'a "quoted"', 'x AND y', 'foo+bar', 'hello.world','%_'):
            indexed=self.db.list_events(keyword=term)
            with patch.object(self.db,"_indexed",False):
                self.assertEqual(indexed,self.db.list_events(keyword=term))
            self.assertTrue(indexed)
        self.db.clear_history()
        self.assertFalse(self.db.list_events(keyword="中文检索"))
        self.db.insert_event({"subject":"different"})
        self.assertFalse(self.db.list_events(keyword="中文检索"))

    def test_cache_external_write_and_mutable_caller(self):
        snap=self.db.dashboard()
        snap["storage"]["events_count"]=42
        self.assertEqual(self.db.dashboard()["storage"]["events_count"],0)
        other=RelayStorage(self.path)
        try:
            other.ingest("A","1",3,"m",{},[dict(id="x")],{})
            self.assertEqual(self.db.dashboard()["channel_health"]["x"]["queued"],1)
        finally:
            other.close()
        task=self.db.fetch_due_deliveries()[0]
        self.db.mark_delivery_sent(task["delivery_id"],latency_ms=9,http_status=200)
        fresh=self.db.dashboard()
        self.assertEqual(fresh["channel_health"]["x"]["sent"],1)
        self.assertEqual(fresh["today_forwarded"],1)
        self.db.clear_history()
        self.assertEqual(self.db.dashboard()["channel_health"],{})

    def test_breaker_does_not_consume_attempts(self):
        event=self.db.insert_event({})
        did=self.db.enqueue_deliveries(event,[dict(id="one")])[0]
        for _ in range(6):
            self.db.defer_delivery(did,15,"cooldown")
        self.assertEqual(self.db.fetch_due_deliveries(),[])
        row=self.db.get_deliveries_for_event(event)[0]
        self.assertEqual((row["status"],row["attempts"]),("retrying",0))

    def test_failed_commit_cannot_cache_uncommitted_results(self):
        self.db.dashboard()
        with self.assertRaises(RuntimeError):
            with self.db._write():
                self.db.insert_event({})
                self.assertEqual(self.db.dashboard()["storage"]["events_count"],1)
                raise RuntimeError()
        self.assertEqual(self.db.dashboard()["storage"]["events_count"],0)


    def test_batch_middle_failure_rolls_back_cursor_index_and_queue(self):
        tasks=[(i,str(i),{"id":"same","subject":"batch match"},[dict(id="x")],{}) for i in (1,2)]
        import sqlite3
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.ingest_many("A","1",tasks)
        self.assertIsNone(self.db.get_folder_state("A"))
        self.assertFalse(self.db.is_seen_message("1"))
        self.assertEqual(self.db.list_events(keyword="batch"),[])
        self.assertEqual(self.db.fetch_due_deliveries(),[])
        with self.assertRaises(ValueError):
            self.db.ingest_many("A","1",tasks[::-1])
        tasks[1][2]["id"]="other"
        self.assertEqual(len(self.db.ingest_many("A","1",tasks)),2)
        self.assertFalse(self.db.ingest_many("A","1",tasks))
        self.assertEqual(len(self.db.fetch_due_deliveries()),2)
        self.assertEqual(self.db.get_folder_state("A")["last_uid"],2)

    def test_upgrade_preexisting_database_without_index(self):
        path = self.path.with_name("legacy.db")
        with patch.object(RelayStorage, "_setup_search",lambda s:setattr(s,"_indexed",False)):
            original = RelayStorage(path)
            original.ingest("A","1",1,"legacy",{"subject":"历史记录测试"},[dict(id="offline")],{})
            original.close()
        upgraded = RelayStorage(path)
        try:
            found = upgraded.list_events(keyword="记录测试")
            self.assertEqual(len(found),1)
            self.assertEqual(upgraded.fetch_due_deliveries()[0]["event_id"],found[0]["id"])
            self.assertEqual(upgraded.get_folder_state("A")["last_uid"],1)
            self.assertEqual(upgraded.get_storage_stats(verify=True)["integrity"],"ok")
        finally:
            upgraded.close()
