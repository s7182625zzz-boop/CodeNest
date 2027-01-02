"""Reproducible offline comparison. Run with an optional path to another Windows build."""
import json
import sys
import time
import statistics
import logging
from pathlib import Path
from datetime import datetime, timedelta
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(sys.argv[1] if len(sys.argv)>1 else Path(__file__).resolve().parents[1]).resolve()))
from core.engine import MonitorManager
logging.disable(logging.CRITICAL)
N=int(sys.argv[2]) if len(sys.argv)>2 else 10000
if N<20: raise ValueError("use at least 20 events")
result={}

def measure(label, callback, count=11, warmup=True):
    if warmup:
        callback()
    values=[]
    for _ in range(count):
        start=time.perf_counter()
        callback()
        values.append((time.perf_counter()-start)*1000)
    result[label]=round(statistics.median(values),3)

class Mailbox:
    def __init__(self):
        self.last=0
        self.calls=0
    def ensure_connected(self):
        return self
    def wait(self):
        self.calls+=1
        time.sleep(.015)
    def select(self,*args,**kw):
        self.wait()
        return 'OK',[str(self.last).encode()]
    def response(self,name):
        return name,[str(8 if name=='UIDVALIDITY' else self.last+1).encode()]
    def uid(self,op,*args):
        self.wait()
        if op=='SEARCH':
            low=int(args[-1].split()[1].split(':')[0])
            return 'OK',[' '.join(map(str,range(low,self.last+1))).encode()]
        assert op=='FETCH',op
        ids=[int(x) for x in args[0].split(',')]
        rows=[]
        for i in reversed(ids):
            raw=f"Message-ID: <{i}@example.org>\r\nFrom: sender@example.org\r\nSubject: Example {i}\r\n\r\nMessage {i}".encode()
            if 'BODY.PEEK[]<0.' in args[1]:
                rows.extend([(f'{i} (UID {i} RFC822.SIZE {len(raw)} BODY[]<0> {{{len(raw)}}}'.encode(),raw),b')'])
            elif 'RFC822.SIZE' in args[1]:
                rows.append(f'{i} (UID {i} RFC822.SIZE {len(raw)})'.encode())
            else:
                rows.extend([(f'{i} (UID {i} BODY[] {{{len(raw)}}}'.encode(),raw),b')'])
        return 'OK',rows

def run(root):
    manager=MonitorManager(root/'config.json',root/'state.json',db_path=root/'mail.db')
    manager._delivery_stop.set()
    manager._delivery_wake.set()
    manager._delivery_thread.join()
    db=manager.storage
    try:
        now=datetime.now()
        with db._write():
            for n in range(N):
                db.insert_event(dict(id=f'e{n}',account='demo'+str(n%6),email='demo@example.org',
                   time=(now-timedelta(seconds=n*min(13, 500000/N))).strftime('%Y-%m-%d %H:%M:%S'),
                   sender='Alerts <demo@example.org>',subject=f'订单确认 通知 {n:06d}',summary='日常测试内容'*20,
                   full_body='业务配送记录：每笔订单均有回执。'*48+f'参考编号{n:06d}',pushed=True))
            db._conn.execute("""INSERT INTO deliveries(event_id,channel_id,channel_name,channel_type,status,created_at,updated_at)
                    SELECT id,'test','sample','webhook','sent',created_at,created_at FROM events""")
        def state():
            snap=manager.get_state_snapshot()
            assert snap['history_count']>=N and snap['channel_health']['test']['sent']==N
            json.dumps(snap,ensure_ascii=False)
        measure("state_warm_ms",state)
        def fresh():
            db.insert_event({'subject':'delta','filter_reason':'muted'})
            state()
        measure("write_and_state_ms",fresh)
        def delivery():
            event=db.insert_event({'subject':'status'})
            did=db.enqueue_deliveries(event,[dict(id="second")])[0]
            db.mark_delivery_sent(did, latency_ms=2, http_status=200)
            state()
        measure("delivery_and_state_ms",delivery)
        fresh = iter(["确认","通知","订单","单确"])
        measure("short_first_ms",lambda: db.list_events(limit=40,keyword=next(fresh),page_info={}),4,warmup=False)
        measure("short_search_ms",lambda: db.list_events(limit=40,keyword="订单",page_info={}),5)
        if N >= 240:
            offsets = iter(range(40,240,40))
            def next_page():
                pos = next(offsets)
                info = {}
                rows = db.list_events(limit=40,offset=pos,keyword="订单",page_info=info)
                assert info["total"] == N and rows[0]["id"] == f"e{pos}" and len(rows) == 40
            measure("short_page_ms",next_page,5,warmup=False)
        k=0
        def search():
            nonlocal k
            k+=1
            q=f'参考编号{N-k:06d}'
            info={}
            rows=db.list_events(limit=40,keyword=q,page_info=info)
            assert info['total']==1 and rows[0]['id']==f'e{N-k}'
        measure("search_ms",search)
        measure("list_40_ms",lambda: db.list_events(limit=40,page_info={}))
        result['db_mib']=round(db._conn.execute('pragma page_count').fetchone()[0]*db._conn.execute('pragma page_size').fetchone()[0]/1048576,2)
        manager._config.update(accounts=[dict(email="demo@example.org",enabled=True,imap_host="local",name="test",folders=['INBOX'],max_push_per_poll=40)],
            channels=[dict(id='dest',type='webhook',enabled=True,name='mock',url='https://example.invalid')],
            default_channel_id='dest')
        box=Mailbox()
        db.set_folder_state('demo@example.org::INBOX','8',0)
        def burst(n=40):
            box.last+=n
            before=box.calls
            count=manager._poll_account_once_queued("0:demo@example.org",0,box)
            assert count==n,count
            result['imap_calls_'+str(n)]=box.calls-before
        measure('collect40_ms',burst,3,False)
        measure('collect10_ms',lambda:burst(10),3,False)
        measure('collect1_ms',lambda:burst(1),3,False)
        queue=db.fetch_due_deliveries(limit=200)
        assert [x['event']['subject'] for x in queue]==[f'Example {i}' for i in range(1,154)]
    finally:
        manager.shutdown()
def stress(root):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    manager=MonitorManager(root/'config.json',root/'state.json',db_path=root/'mail.db')
    manager._delivery_stop.set()
    manager._delivery_wake.set()
    manager._delivery_thread.join()
    try:
        db=manager.storage
        accounts=[dict(email=f'box{i}@example.org',name=f'test{i}',enabled=True,imap_host='local',folders=['INBOX']) for i in range(100)]
        manager._config.update(accounts=accounts,channels=[dict(id='dest',type='webhook',enabled=True,name='mock',url='https://example.invalid')],default_channel_id='dest')
        for a in accounts:
            db.set_folder_state(a["email"]+'::INBOX','8',0)
        gate=Barrier(100,timeout=15)
        def worker(i):
            box=Mailbox()
            box.last=10
            gate.wait()
            key=str(i)+":"+accounts[i]["email"]
            assert manager._poll_account_once_queued(key,i,box)==10
            assert manager._poll_account_once_queued(key,i,box)==0
        start=time.perf_counter()
        with ThreadPoolExecutor(max_workers=100) as pool:
            list(pool.map(worker,range(100)))
        result["wall_ms"]=round((time.perf_counter()-start)*1000,2)
        jobs=db.fetch_due_deliveries(limit=2000)
        assert len(jobs)==1000
        assert len({(j["event"]["email"],j["event"]["subject"]) for j in jobs})==1000
        assert db.get_storage_stats(verify=True)["integrity"]=="ok"
        result.update(accounts=100,unique_jobs=len(jobs),duplicates=0)
    finally:
        manager.shutdown()

if __name__=="__main__":
    with TemporaryDirectory() as tmp:
        (stress if "--stress" in sys.argv else run)(Path(tmp))
    print(json.dumps(result,ensure_ascii=False))
