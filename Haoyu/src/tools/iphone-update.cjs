// Exercise the iPhone local update using only an isolated browser and loopback.
const assert=require('node:assert/strict')
const fs=require('node:fs')
const http=require('node:http')
const {chromium,webkit}=require(process.env.PW_PATH||'playwright-core')
const url='http://127.0.0.1:49371/'
const site='Bindly-Local/'
const html=fs.readFileSync(site+'index.html','utf8')
const js=fs.readFileSync(site+'sw.js','utf8')
const build=html.match(/const build='([a-f0-9]{16})'/)[1]
const previous=process.argv[2]
const priorHTML=previous?fs.readFileSync(previous+'/index.html','utf8'):html.replace(build,'0123456789abcdef')
const prior=priorHTML.match(/const build='([a-f0-9]{16})'/)[1]
assert.notEqual(prior,build)
console.log('Update from',prior,'to',build)
const b64=text=>Buffer.from(text).toString('base64')
const priorJS=previous?fs.readFileSync(previous+'/sw.js','utf8'):js.replaceAll(build,prior).replace(b64(html),b64(priorHTML)).replace(/"stamp":\d+/,'"stamp":1')
assert(priorJS.includes(b64(priorHTML)))
const assets=new Map(fs.readdirSync(site).map(name=>[name,fs.readFileSync(site+name)]))
const types={js:'text/javascript',html:'text/html; charset=utf-8',png:'image/png',webmanifest:'application/manifest+json'}
async function run(engine,fileUpdate){
  const tag=engine.name()
  let stage='initial'
  const server=http.createServer((req,res)=>{
    const name=new URL(req.url,url).pathname.slice(1)||'index.html'
    if(!assets.has(name)||req.method!=='GET'){res.writeHead(404);res.end();return}
    if(stage==='unavailable'){res.writeHead(503);res.end();return}
    res.setHeader('Content-Type',types[name.split('.').pop()])
    res.setHeader('Cache-Control','no-store')
    if(stage==='initial'&&name==='index.html')res.end(priorHTML)
    else if(stage==='initial'&&name==='sw.js')res.end(priorJS)
    else res.end(assets.get(name))
  })
  const browser=await engine.launch({executablePath:engine===webkit?undefined:process.env.CHROME_PATH||'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe'})
  try{
    await new Promise((ok,no)=>server.once('error',no).listen(49371,'127.0.0.1',ok))
    const p=await browser.newPage({viewport:{width:390,height:844},hasTouch:true,isMobile:true,locale:'zh-CN'})
    await p.addInitScript(()=>Object.defineProperty(navigator,'standalone',{value:true}))
    const errors=[]
    p.on('pageerror',e=>errors.push(e.message))
    p.on('request',req=>{if(!/^(http:\/\/127\.0\.0\.1:49371\/|data:|blob:)/.test(req.url()))errors.push('External request')})
    p.setDefaultTimeout(15000)
    const update=p.locator('#local-update')
    const status=p.locator('#update-status')
    const check=async match=>{
      await update.tap()
      await status.filter({hasText:match}).waitFor()
    }
    const guide=async()=>{
      await p.tap('#phone-tabs [data-action=settings]')
      await p.tap(':is(#editor,#settings-page) [data-action=iphone-help]')
      await p.locator('#editor .save-status').filter({hasText:'已可离线使用'}).waitFor()
    }
    await p.goto(url)
    await p.locator('.save-status').filter({hasText:'已可离线使用'}).waitFor()
    await p.tap('.get-started [data-action=sample]')
    await p.tap('#editor button[type=submit]')
    await p.tap('[data-action=fold-bindings]')
    await p.tap('#phone-tabs [data-action=settings]')
    await p.check('input[name=styleMode][value=neon]')
    await p.check('input[name=palette][value=ocean]')
    await p.check('#glass input[value=tinted]')
    if(await p.locator('dialog[open]').count())await p.tap('.dialog-head [data-action=close]')
    else await p.tap('#phone-tabs [data-action=page][data-arg="0"]')
    const styleState=()=>p.evaluate(()=>[
      document.documentElement.dataset.style,document.documentElement.dataset.glass,
      document.documentElement.style.getPropertyValue('--neon-1'),localStorage.getItem('bindly-style')
    ])
    const selected=await styleState()
    assert.deepEqual(selected.slice(0,3),['neon','tinted','#06b9fc'])
    const before=await p.evaluate(()=>{
      data.accounts.reverse()
      data.accounts[0].note='本机测试 · 多行\n下次去官网续费'
      data.accounts[0].accountId='000251'
      if(!save())throw new Error('fixture save failed')
      draw()
      return localStorage.getItem(KEY)
    })
    await guide()
    assert((await p.innerText('.local-release span')).includes(prior.slice(0,8)))
    await check('版本一致')
    stage='unavailable'
    await check('未能检查更新')
    assert.equal(await p.innerText('.save-status'),'已可离线使用')
    if(!fileUpdate){
      stage='latest'
      await check(build.slice(0,8))
      assert.equal(await update.innerText(),'打开已保存的版本')
      if(engine===webkit)await p.screenshot({path:'previews/iphone-local-update-ready.png'})
    }
    server.close()
    server.closeAllConnections()
    if(fileUpdate){
      const patch=p.locator('#patch-file')
      const expectStatus=msg=>p.locator('#file-status').filter({hasText:msg}).waitFor()
      await patch.setInputFiles({name:'backup.json',mimeType:'application/json',buffer:Buffer.from(before)})
      await expectStatus('请选择')
      const damaged=fs.readFileSync('Haoyu-iPhone.hyu')
      damaged[damaged.length-1]^=1
      await patch.setInputFiles({name:'not-valid.hyu',mimeType:'application/octet-stream',buffer:damaged})
      await expectStatus('未通过验证')
      assert(await p.locator('#apply-patch').isHidden())
      await patch.setInputFiles('Haoyu-iPhone.hyu')
      await expectStatus('验证通过')
      if(engine===webkit)await p.screenshot({path:'previews/iphone-update-file.png'})
    }
    assert.equal(await p.evaluate(()=>localStorage.getItem(KEY)),before)
    await Promise.all([p.waitForEvent('load'),fileUpdate?p.tap('#apply-patch'):update.tap()])
    await p.locator('.account .note-preview').first().waitFor()
    assert.equal(await p.evaluate(()=>localStorage.getItem(KEY)),before)
    assert.equal(await p.locator('.fold-bindings').getAttribute('aria-expanded'),'false')
    assert.deepEqual(await styleState(),selected)
    await guide()
    assert((await p.innerText('.local-release span')).includes(build.slice(0,8)))
    await p.waitForFunction(()=>!document.querySelector('#local-update').disabled)
    if(engine===webkit)await p.screenshot({path:'previews/iphone-local-version.png'})
    if(fileUpdate){
      await p.locator('#patch-file').setInputFiles('Haoyu-iPhone.hyu')
      await p.locator('#file-status').filter({hasText:'已经是这个版本'}).waitFor()
      await p.reload()
      assert.equal(await p.evaluate(()=>localStorage.getItem(KEY)),before)
      assert.deepEqual(await styleState(),selected)
      // Test the new UI from the old worker's file update, with the server stopped.
      await p.tap('.phone-tools [data-action=select-records]')
      for(const i of [0,1,4])await p.locator('.selection-row').nth(i).tap()
      await p.tap('#editor [data-action=remove]')
      await p.tap('#editor [type=submit]')
      assert.equal(await p.locator('.account').count(),29)
      await p.reload()
      await p.tap('#phone-tabs [data-action=settings]')
      await p.locator('.save-status').filter({hasText:'已可离线使用'}).waitFor()
      await p.tap('#settings-page [data-action=recent]')
      assert.equal(await p.locator('.selection-row').count(),3)
      await p.tap('#selection-all')
      if(engine===webkit)await p.screenshot({path:'previews/iphone-recent-offline.png',animations:'disabled'})
      await p.tap('#editor [data-action=recover]')
      await p.tap('#editor [type=submit]')
      assert.deepEqual(await p.evaluate(()=>JSON.parse(localStorage.getItem(KEY))),JSON.parse(before))
      console.log(tag,'PASS offline multi-delete and restoration after signed upgrade and restart')
    }
    assert.deepEqual(errors,[])
    console.log(tag,fileUpdate?'signed file':'local service','PASS offline restart, unchanged account data, order and preferences')
  }finally{
    server.close()
    server.closeAllConnections()
    await browser.close()
  }
}
;(async()=>{
  for(const browser of [webkit,chromium]){
    await run(browser,true)
    await run(browser,false)
  }
})()
