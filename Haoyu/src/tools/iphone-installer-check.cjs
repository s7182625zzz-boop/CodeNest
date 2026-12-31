// Use the actual transfer handler on loopback only. Never dispatch a device URL on Windows.
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const {spawn}=require('node:child_process')
const {webkit}=require(process.env.PW_PATH||'playwright-core')
const {start,autoCommand}=require('./phone-command.cjs')
const http=require('node:http')
async function testRecovery(browser,zip,bytes){
  const address='http://127.0.0.1:49371/'
  const app=await browser.newPage({viewport:{width:390,height:844},hasTouch:true,isMobile:true})
  app.setDefaultTimeout(15000)
  const errors=[]
  app.on('pageerror',e=>errors.push(e.message))
  await app.addInitScript(()=>Object.defineProperty(navigator,'standalone',{value:true}))
  // Start with an isolated Home Screen store. Interrupt the worker request once.
  const failed=http.createServer((req,res)=>{
    if(req.url==='/')res.writeHead(200,{'Content-Type':'text/html; charset=utf-8'}).end(fs.readFileSync('source/iphone/recover.html'))
    else res.writeHead(503).end()
  })
  await new Promise((ok,no)=>{failed.once('error',no);failed.listen(49371,'127.0.0.1',ok)})
  try{
    await app.goto(address)
    await app.getByText('离线文件尚未就绪').waitFor()
    await app.evaluate(()=>localStorage.setItem('bindly-appearance','dark'))
  }finally{
    await new Promise(done=>{failed.close(done);failed.closeAllConnections()})
  }
  let phone=await start('direct',zip,bytes)
  try{
    await app.getByText('重试',{exact:true}).tap()
    await app.locator('.save-status').filter({hasText:'已可离线使用'}).first().waitFor()
    assert.equal(await app.evaluate(()=>localStorage.getItem('bindly-appearance')),'dark')
    await app.tap('.get-started [data-action=sample]')
    await app.tap('#editor button[type=submit]')
    await app.locator('.account').first().waitFor()
    const before=await app.evaluate(()=>localStorage.getItem(KEY))
    await phone.stop()
    phone=null
    await assert.rejects(fetch(address))
    await app.goto(address)
    assert.equal(await app.locator('.account').count(),32)
    assert.equal(await app.evaluate(()=>localStorage.getItem(KEY)),before)
    assert.deepEqual(errors,[])
  }finally{if(phone)await phone.stop();await app.close()}
  console.log('PASS interrupted first launch, retry, saved preferences, offline launch with 32 records')
}
const server=spawn(path.resolve('Bindly/runtime/python.exe'),['-u','-c',`
import sys,ipaddress
sys.path.insert(0,'tools')
import phone_preview as app
s=app.PreviewServer(('127.0.0.1',0),app.Viewer)
s.network=ipaddress.ip_network('127.0.0.1/32')
s.hostport='127.0.0.1:'+str(s.server_port)
s.route='/test_Test_123456/'
print('http://'+s.hostport+s.route+'install/',flush=True)
s.serve_forever()`],{windowsHide:true})
server.stderr.on('data',buf=>console.error(buf.toString()))
async function run(){
  const base=await new Promise((ok,no)=>{
    server.stdout.once('data',buf=>ok(buf.toString().trim()))
    server.once('error',no)
    server.once('exit',()=>no(Error('transfer service exited')))
  })
  const browser=await webkit.launch()
  try{
    const p=await browser.newPage({viewport:{width:390,height:844},hasTouch:true,isMobile:true})
    p.setDefaultTimeout(6000)
    await p.goto(base)
    const zip=new URL('Bindly.zip',base)
    const cmd=autoCommand(zip)
    const link=await p.locator('#launch').getAttribute('href')
    assert(link.startsWith('ashellmini:'))
    assert.equal(decodeURIComponent(link.substring('ashellmini:'.length)),cmd)
    assert.equal(await p.locator('#auto-command').inputValue(),cmd)
    assert(await p.locator('#auto-command').isHidden())
    for(const width of [320,375,430,390]){
      await p.setViewportSize({width,height:844})
      assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
    }
    await p.screenshot({path:'previews/iphone-one-tap.png'})
    const recoveryURL=new URL('Haoyu-Start.zip',base)
    const recovery=Buffer.from(await (await fetch(recoveryURL)).arrayBuffer())
    await p.tap('#recover-mode')
    assert.equal(await p.inputValue('#auto-command'),autoCommand(recoveryURL,recovery))
    assert.equal(decodeURIComponent((await p.getAttribute('#launch','href')).slice('ashellmini:'.length)),autoCommand(recoveryURL,recovery))
    assert(await p.isVisible('#recover-steps'))
    assert(await p.isHidden('#install-steps'))
    await p.screenshot({path:'previews/iphone-recovery.png',fullPage:true})
    await p.tap('#new-mode')
    assert.equal(await p.inputValue('#auto-command'),cmd)
    await p.tap('#update-mode')
    await p.screenshot({path:'previews/iphone-file-guide.png'})
    const download=p.waitForEvent('download')
    await p.tap('#patch')
    const delivered=await download
    assert(fs.readFileSync(await delivered.path()).equals(fs.readFileSync('Haoyu-iPhone.hyu')))
    assert(await p.locator('#legacy').isVisible())
    await p.tap('#legacy')
    assert(await p.isVisible('#launch'))
    assert(await p.isVisible('#upgrade-steps'))
    await p.tap('.retry-link')
    await p.waitForSelector('#copy-auto')
    console.log('PASS installed scheme encoding, 4 widths, update file and legacy fallback')
    const demo=new URL('../',base)
    const errors=[]
    p.on('pageerror',e=>errors.push(e.message))
    p.on('request',req=>{if(/^https?:/.test(req.url())&&req.url()!==demo.href)errors.push(req.url())})
    await p.goto(demo.href)
    await p.waitForSelector('.preview-note')
    assert.equal(await p.locator('.account').count(),32)
    await p.tap('.category-title')
    await p.tap('.group-row[data-arg="3"]')
    assert.equal(await p.locator('.category-title span').textContent(),'社交')
    await p.tap('.list-actions [data-action=view]')
    assert(await p.locator('.records.grid').isVisible())
    await p.tap('#phone-tabs [data-action=settings]')
    assert(await p.locator('#settings-title').isVisible())
    assert.equal(await p.locator('#settings-page [data-action=iphone-help]').count(),0)
    assert.equal(await p.evaluate(async()=>(await navigator.serviceWorker.getRegistrations()).length),0)
    assert.deepEqual(errors,[])
    console.log('PASS preview-only controls, no network assets or offline registration')
    // Run only the local, validated Python template in temporary test directories.
    for(const layout of ['direct','saved']){
      const phone=await start(layout,zip)
      await phone.stop()
    }
    await testRecovery(browser,recoveryURL,recovery)
  }finally{await browser.close()}
}
run().finally(()=>server.kill())
