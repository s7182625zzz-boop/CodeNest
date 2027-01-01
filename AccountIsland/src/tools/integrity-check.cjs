// Isolated browser profiles, deterministic examples, no real account data.
const {chromium,webkit}=require(process.env.PW_PATH||'playwright-core')
const assert=require('node:assert/strict')
const fs=require('node:fs')
async function check(engine){
  const b=await engine.launch(engine===chromium?{executablePath:process.env.CHROME_PATH||'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe'}:{})
  try{
    const p=await b.newPage({viewport:{width:390,height:844},isMobile:true,hasTouch:true})
    const errors=[]
    p.on('pageerror',e=>errors.push(e.message))
    await p.route('**/*',r=>r.request().url()==='https://review.invalid/'?r.fulfill({body:fs.readFileSync('index.html'),contentType:'text/html'}):r.abort())
    await p.goto('https://review.invalid/')
    const report=await p.evaluate(async()=>{
      const template=sample(),t=template.accounts[0],f=template.bindings[0],g=template.bindings[2]
      const a={...t,id:'t1',links:[f.id],note:'A'},b={...t,id:'t2',links:[g.id],note:'B'}
      const legacy={...blankData(),bindings:[g],accounts:[{...a,links:[g.id]},b]}
      const existing={...blankData(),accounts:[{...template.accounts[1],links:[]}]}
      const first=mergeTransfer(existing,legacy)
      const repeat=mergeTransfer(first.merged,legacy)
      const verify={imported:first.merged.accounts.length,repeated:repeat.counts.same,conflicts:repeat.counts.conflicts}
      const wait=()=>new Promise(r=>setTimeout(r,30))
      data={...blankData(),accounts:[a,b],bindings:[f,g]}
      save();draw()
      removeBinding(f)
      document.querySelector('#editor select[name=dest]').value=g.id
      document.querySelector('#editor').requestSubmit()
      await wait()
      verify.refusedCollision=JSON.parse(localStorage.getItem(KEY)).bindings.length===2
      dismiss()
      edit(data.accounts[0])
      const old=Storage.prototype.setItem
      Storage.prototype.setItem=function(k,v){if(k===KEY)throw new DOMException('Full','QuotaExceededError');old.call(this,k,v)}
      document.querySelector('#editor [name=note]').value='unsaved'
      document.querySelector('#editor').requestSubmit()
      await wait()
      verify.failedDraft=dialog.open&&document.querySelector('#editor [name=note]').value==='unsaved'
      verify.current=data.accounts[0].note
      verify.exported=JSON.parse(backup(data)).accounts[0].note
      Storage.prototype.setItem=old
      if(verify.failedDraft){
        document.querySelector('#editor').requestSubmit()
        await wait()
        verify.retried=JSON.parse(localStorage.getItem(KEY)).accounts[0].note
      }
      return verify
    })
    assert.deepEqual(report,{imported:3,repeated:2,conflicts:0,refusedCollision:true,failedDraft:true,current:'A',exported:'A',retried:'unsaved'})
    assert.deepEqual(errors,[])
    console.log(engine.name(),'PASS duplicate preservation, one-to-one reimport, binding conflict, failed edit, export and retry')
  }finally{await b.close()}
}
;(async()=>{for(const engine of [chromium,webkit])await check(engine)})().catch(e=>{console.error(e);process.exitCode=1})
