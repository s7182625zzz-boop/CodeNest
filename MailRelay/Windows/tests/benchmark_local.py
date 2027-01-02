"""Bark CPU/wall time on the local path only. No network, queue or pacing."""
import http.client
import json
import statistics
import sys
import time
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(sys.argv[1] if len(sys.argv)>1 else Path(__file__).resolve().parents[1]).resolve()))
from core.channels import deliver_to_channel_once


class Response:
    status = 200
    def read(self):
        return b'{"code":200}'
    def getheaders(self):
        return []


channel = dict(type='bark', url='https://example.invalid/demo/', proxy='direct')
values = []
with patch.object(http.client.HTTPSConnection, 'request', lambda *a, **kw: None), \
        patch.object(http.client.HTTPSConnection, 'getresponse', lambda self: Response()):
    for n in range(32):
        start = time.perf_counter_ns()
        res = deliver_to_channel_once(channel, dict(subject=str(n), summary="Test"), guard=None)
        values.append((time.perf_counter_ns()-start)/1e6)
        assert res.ok, res.error
print(json.dumps(dict(first_ms=round(values[0],4),warm_ms=round(statistics.median(values[1:]),4))))
