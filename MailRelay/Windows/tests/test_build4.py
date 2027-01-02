import json
import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from core.engine import MonitorManager
from core.channels import DeliveryResult
from core.storage import RelayStorage


class BuildFour(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / 'test.db'

    def test_tls_defaults_and_expiry(self):
        import ssl
        from core import net
        with patch.object(net, '_client_context', None), patch.object(net, '_refresh_at', 0):
            first = net.client_tls_context()
            self.assertTrue(first.check_hostname)
            self.assertEqual(first.verify_mode, ssl.CERT_REQUIRED)
            self.assertIs(net.client_tls_context(), first)
            net._refresh_at = 0
            self.assertIsNot(net.client_tls_context(), first)

    def test_short_pages_are_current_and_bounded(self):
        db = RelayStorage(self.path)
        self.addCleanup(db.close)
        other = RelayStorage(self.path)
        self.addCleanup(other.close)
        def page(offset=0, **kw):
            info = {}
            rows = db.list_events(keyword='订单', limit=1, offset=offset, page_info=info, **kw)
            return info['total'], [r['id'] for r in rows]
        self.assertEqual(page(), (0, []))
        a = db.insert_event(dict(subject='订单'))
        self.assertEqual(page(), (1, [a]))
        b = other.insert_event(dict(full_body='订单', account='b'))
        self.assertEqual(page(), (2, [b]))
        self.assertEqual(page(100), (2, [a]))
        self.assertEqual(page(account='b'), (1, [b]))
        with self.assertRaises(ValueError):
            with db._write():
                db.clear_history()
                self.assertEqual(page(), (0, []))
                raise ValueError()
        self.assertEqual(page(), (2, [b]))
        other.clear_history()
        other.insert_event(dict(subject='unrelated'))
        self.assertEqual(page(), (0, []))
        for k in range(12):
            db.list_events(keyword=str(k), page_info={})
        self.assertLessEqual(len(db._short_pages), 8)

    def test_independent_channels_serial_per_channel(self):
        lanes = [dict(id=i, enabled=True, type='webhook', url='https://example.invalid/'+i)
                 for i in ('slow', 'fast')]
        config = self.root/'config.json'
        config.write_text(json.dumps(dict(channels=lanes,accounts=[])), encoding='utf8')
        release, started, fast_done = (threading.Event() for _ in range(3))
        calls = {'slow': [], 'fast': []}
        notices = []
        def send(channel, event, **kwargs):
            cid = channel['id']
            calls[cid].append(event['id'])
            if cid == 'slow':
                started.set()
                release.wait(5)
            elif len(calls[cid]) == 3:
                fast_done.set()
            return DeliveryResult(True, http_status=200, latency_ms=1)
        with patch('core.engine.deliver_to_channel_once', side_effect=send):
            manager = MonitorManager(config, self.root/'state.json', db_path=self.path)
            manager._on_new_mail = lambda ev: notices.append(ev['id'])
            db = manager.storage
            try:
                with db._write():
                    ids = [db.insert_event(dict(subject=str(i))) for i in range(3)]
                    for eid in ids:
                        db.enqueue_deliveries(eid, lanes)
                manager._delivery_wake.set()
                self.assertTrue(started.wait(2))
                self.assertTrue(fast_done.wait(2))
                self.assertEqual(calls['slow'], ids[:1])
                release.set()
                deadline = time.monotonic()+3
                while db.get_delivery_queue_counts()['sent'] < 6 and time.monotonic() < deadline:
                    time.sleep(.01)
                self.assertEqual(db.get_delivery_queue_counts()['sent'], 6)
            finally:
                release.set()
                manager.shutdown()
        self.assertEqual(calls, {'fast': ids, 'slow': ids})
        self.assertCountEqual(notices, ids)
