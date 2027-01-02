"""Offline queue and search benchmarks. Optional argument: another Windows build."""
import json, logging, statistics, sys, tempfile, threading, time
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(sys.argv[1] if len(sys.argv)>1 else Path(__file__).resolve().parents[1]).resolve()))
from core.engine import MonitorManager
from core.channels import DeliveryResult
logging.disable(logging.CRITICAL)
result={}
def delivery(root,count):
    channels=[dict(id=f"ch{x}",type="webhook",enabled=True,url=f"https://example.invalid/{x}") for x in range(count)]
    (root/'config.json').write_text(json.dumps(dict(channels=channels,accounts=[])),encoding='utf8')
    receipts=[]
    def provider(ch,event,**kw):
        time.sleep(.080)
        receipts.append((ch["id"],event["id"]))
        return DeliveryResult(True,http_status=200,latency_ms=80)
    with patch('core.engine.deliver_to_channel_once',side_effect=provider):
        manager=MonitorManager(root/'config.json',root/'state.json',db_path=root/f'mail{count}.db')
        try:
            db=manager.storage
            results=[]
            for n in range(3):
                with db._write():
                    ev=db.insert_event({'subject':'synthetic'})
                    db.enqueue_deliveries(ev,channels)
                    start=time.perf_counter()
                manager._delivery_wake.set()
                while db.get_delivery_queue_counts()['sent'] < (n+1)*count:
                    assert time.perf_counter()-start < 12
                    time.sleep(.002)
                results.append((time.perf_counter()-start)*1000)
                assert sorted(receipts[-count:])==sorted((x["id"],ev) for x in channels)
            assert len(receipts)==count*3
            result[f"channels_{count}"]=round(statistics.median(results),3)
        finally:
            manager.shutdown()
with tempfile.TemporaryDirectory() as folder:
    for count in (1,4,16):
        delivery(Path(folder),count)
print(json.dumps(result))
