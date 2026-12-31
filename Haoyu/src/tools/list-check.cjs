// Exercise the shared UI with disposable sample data only.
const open=require('./preview.cjs')
const assert=require('node:assert/strict')

open(async p=>{
  const rows=p.locator('#content .account')
  const ids=()=>rows.evaluateAll(items=>items.map(el=>el.dataset.id))
  const order=()=>p.evaluate(()=>data.accounts.map(a=>a.id))
  const click=selector=>p.locator(selector).first().click()
  await p.evaluate(()=>{
    const samples=[
      ['wx_linz_01','日常联系'],
      ['003289761','收藏纪录片和电影'],
      ['89561723','家庭歌单'],
      ['linzhou_07',''],
      ['100386291','旅行笔记'],
      ['','周末看剧'],
      ['linzhou-dev','个人项目']
    ]
    samples.forEach(([accountId,note],i)=>Object.assign(data.accounts[i],{accountId,note}))
    data.accounts[7].note='<长备注>\n'+'内容'.repeat(140)
    save()
    draw()
  })
  const preview=async(name,count)=>{
    const box=await p.locator('.records').boundingBox()
    const last=await rows.nth(count-1).boundingBox()
    await p.screenshot({path:'previews/'+name+'.png',clip:{...box,height:last.y+last.height-box.y}})
  }
  await p.setViewportSize({width:1440,height:1200})
  await p.mouse.move(0,0)
  await preview('account-list',7)
  for(const width of [1440,1220,1024,932,741,740,390,320]){
    await p.setViewportSize({width,height:1200})
    const valid=await rows.evaluateAll((items)=>items.slice(0,8).every(el=>{
      const rect=s=>el.querySelector(s).getBoundingClientRect()
      const note=rect('.row-note'),menu=rect('[data-action=account-menu]')
      return note.right<=menu.left+1&&menu.right<=innerWidth&&el.scrollWidth<=el.clientWidth+1
         &&(innerWidth<=740||rect('.account-code').right<=rect('.expiry').left)
    }))
    assert(valid,'layout at '+width)
    if(width===390)await preview('account-list-mobile',6)
  }
  await p.setViewportSize({width:1440,height:1050})
  const drag=async(selector,from,to,cancel=false)=>{
    const a=await rows.nth(from).locator(selector).boundingBox()
    const b=await rows.nth(from).boundingBox()
    const c=await rows.nth(to).boundingBox()
    const x=a.x+a.width/2,y=a.y+a.height/2
    await p.mouse.move(x,y)
    await p.mouse.down()
    await p.waitForSelector('.floating-row')
    await p.mouse.move(x+c.x-b.x,y+c.y-b.y,{steps:8})
    if(cancel)await p.keyboard.press('Escape')
    await p.mouse.up()
    assert.equal(await p.locator('.floating-row,dialog[open]').count(),0)
  }
  const before=await order()
  await drag('.row-note',0,2,true)
  assert.deepEqual(await ids(),before)
  await drag('.account-code',2,0)
  assert.equal((await ids())[0],before[2])
  await click('[data-action=undo]')
  assert.deepEqual(await order(),before)
  await click('[data-action=bind][data-arg=main]')
  const filtered=await ids()
  assert(filtered.length<before.length)
  await drag('.row-note',0,1)
  const after=before.slice()
  after[before.indexOf(filtered[0])]=filtered[1]
  after[before.indexOf(filtered[1])]=filtered[0]
  assert.deepEqual(await order(),after)
  await click('[data-action=undo]')
  assert.deepEqual(await order(),before)
  await click('[data-action=view][data-arg="1"]')
  await drag('.appname .art',0,1)
  assert.equal((await order())[0],before[1])
  await click('[data-action=undo]')
  await click('[data-action=view][data-arg="0"]')
  await click('[data-action=sort]')
  await click('[data-action=set-sort][data-arg="3"]')
  const sorted=await ids()
  await drag('.username',0,1)
  assert.equal(await p.evaluate(()=>state.sort),0)
  await p.reload()
  assert.deepEqual(await ids(),[sorted[1],sorted[0],...sorted.slice(2)])
  const menu=await rows.first().locator('[data-action=account-menu]').boundingBox()
  await p.mouse.move(menu.x+menu.width/2,menu.y+menu.height/2)
  await p.mouse.down()
  await p.waitForTimeout(440)
  assert.equal(await p.locator('.floating-row').count(),0)
  await p.mouse.up()
  await p.waitForSelector('#menu [data-action=star]')
  await p.keyboard.press('Escape')
  const edge=await rows.first().locator('.appname').boundingBox()
  await p.mouse.move(edge.x+10,edge.y+12)
  await p.mouse.down()
  await p.waitForSelector('.floating-row')
  await p.mouse.move(edge.x+10,1046,{steps:12})
  await p.waitForFunction(()=>scrollY>0&&scrollY+innerHeight>=document.documentElement.scrollHeight-1,null,{timeout:10000})
  await p.mouse.up()
  assert.equal((await ids()).at(-1),sorted[1])
  await click('[data-action=undo]')
  assert.equal((await ids())[0],sorted[1])
  console.log('OK: note position, long text, drag from ID, note, icon and nickname, cancel, undo, filters, cards, sorted lists, restart')
  console.log('OK: menu excluded from drag, edge scroll to last row and undo')
})
