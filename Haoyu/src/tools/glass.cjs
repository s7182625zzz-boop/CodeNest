const open=require('./preview.cjs')
const assert=require('node:assert/strict')
open(async p=>{
  const $=s=>p.locator(s).first()
  const click=key=>$(`[data-action="${key}"]`).click()
  const settings=async()=>{
    if(await $('.mobile-nav').isVisible())await $('.mobile-nav').click()
    await click('settings')
  }
  const exit=async()=>{
    await p.keyboard.press('Escape')
    await p.mouse.move(1,1)
  }
  const data=()=>p.evaluate(()=>localStorage.getItem('bindly-demo-v1'))
  const size=(width,height=844)=>p.setViewportSize({width,height})
  const screenshot=name=>p.screenshot({path:`previews/preview-glass-${name}.png`,animations:'disabled'})
  const choose=async mode=>{
    await $(`#glass input[value="${mode}"]`).check()
    assert.equal(await p.evaluate(()=>localStorage.getItem('bindly-glass')),mode)
  }
  const active=()=>p.evaluate(()=>document.documentElement.dataset.glass||'off')
  const blur=()=>p.evaluate(()=>getComputedStyle(document.querySelector('#header')).backdropFilter)
  const layout=async width=>{
    const over=await p.evaluate(()=>['html','#header','#rail','#glass','.glass-options','#settings-page'].filter(s=>{
      const el=document.querySelector(s)
      return el&&el.scrollWidth>el.clientWidth+1
    }))
    assert.deepEqual(over,[],`overflow at ${width}: ${over}`)
  }
  // Account art or list rows can scroll under the glass. Test the most adverse
  // possible backdrop per theme (pure black on light, pure white on dark).
  async function contrast(){
    await p.evaluate(()=>Promise.all(document.getAnimations().map(a=>a.finished)))
    const values=await p.evaluate(()=>{
      const style=s=>getComputedStyle(document.querySelector(s))
      const channels=color=>{
        const rgba=color.match(/[\d.]+/g).map(Number)
        return color.startsWith('color(srgb')?rgba.map((v,i)=>i<3?v*255:v):rgba
      }
      const lum=rgb=>rgb.reduce((sum,v,i)=>{
        const c=v/255
        return sum+[.2126,.7152,.0722][i]*(c<=.04045?c/12.92:((c+.055)/1.055)**2.4)
      },.05)
      const theme=document.documentElement.dataset.theme
      const ratio=(label,bg)=>{
        const [r,g,b,a=1]=channels(style(bg).backgroundColor)
        const back=lum([r,g,b].map(v=>a*v+(1-a)*(theme==='light'?0:255)))
        const fore=lum(channels(style(label).color).slice(0,3))
        return +(Math.max(fore/back,back/fore)).toFixed(2)
      }
      return {
        theme,glass:document.documentElement.dataset.glass,
        title:ratio('h1','#header'),preview:ratio('.sample-bar b','.sample-bar'),
        sidebar:ratio('#rail h4','#rail'),
        selected:ratio('#glass :checked+span','#glass :checked+span'),
        options:ratio('#glass input:not(:checked)+span','.glass-options'),
        hint:ratio('.settings-links .pref small','.settings-links .settings-group')
      }
    })
    console.log(Object.values(values).join('  '))
    for(const [name,value] of Object.entries(values)){
      if(typeof value==='number')assert(value>=4.5,`${name} contrast: ${value}`)
    }
  }
  const saved=await data()
  await p.emulateMedia({colorScheme:'light'})
  assert.equal(await active(),'off')
  assert.equal(await blur(),'none')
  await settings()
  await $('#glass input:checked').focus()
  await p.keyboard.press('ArrowRight')
  assert.equal(await active(),'light')
  assert.match(await blur(),/blur\(9px\)/)
  await choose('frost')
  await contrast()
  await choose('light')
  await contrast()
  await p.mouse.move(1,1)
  await screenshot('settings')
  await exit()
  await screenshot('light')
  await p.evaluate(()=>scrollTo(0,425))
  assert((await $('#header').boundingBox()).y>=0)
  await screenshot('scroll')
  await p.reload()
  await p.evaluate(()=>scrollTo(0,0))
  assert.equal(await active(),'light')
  await settings()
  await choose('frost')
  assert.match(await blur(),/blur\(30px\)/)
  await exit()
  await screenshot('frost')
  await settings()
  await choose('tinted')
  await contrast()
  await exit()
  await screenshot('tinted')
  await p.emulateMedia({colorScheme:'dark'})
  await p.waitForFunction(()=>document.documentElement.dataset.theme==='dark')
  assert.match(await blur(),/blur\(20px\)/)
  await screenshot('dark')
  await settings()
  await screenshot('dark-settings')
  for(const mode of ['light','frost','tinted']){
    await choose(mode)
    await contrast()
  }
  for(const w of [1440,1220,1060,931,930,768,741,740,430,390,375,360,320]){
    await size(w)
    await layout(w)
    if(w<=930){
      const region=await $('#glass input').boundingBox()
      assert(region.height>=44 && region.width>=44)
    }
  }
  await p.evaluate(()=>document.documentElement.style.fontSize='28px')
  await layout('320px with doubled text')
  await p.evaluate(()=>document.documentElement.style.fontSize='')
  await exit()
  await size(390)
  await screenshot('mobile')
  await settings()
  await p.mouse.move(1,1)
  await screenshot('mobile-settings')
  const session=await p.context().newCDPSession(p)
  const media=features=>session.send('Emulation.setEmulatedMedia',{features})
  for (const [name,value] of [['prefers-reduced-transparency','reduce'],['prefers-contrast','more'],['forced-colors','active']]){
    await media([{name,value}])
    assert.equal(await blur(),'none',name)
    assert(await $('.glass-fallback').isVisible())
    assert.equal(await active(),'tinted')
  }
  await media([])
  await choose('off')
  assert.equal(await blur(),'none')
  await p.reload()
  assert.equal(await active(),'off')
  await settings()
  await choose('light')
  await exit()
  await p.reload()
  await p.evaluate(()=>scrollTo(0,0))
  assert.equal(saved,await data())
  await session.send('Emulation.setTouchEmulationEnabled',{enabled:true,maxTouchPoints:2})
  const fire=(type,y)=>session.send('Input.dispatchTouchEvent',{type:'touch'+type,touchPoints:y?[{x:112,y}]:[]})
  const first=()=>$('.account').getAttribute('data-id')
  const id=await first()
  const r=await $('.account').boundingBox()
  await fire('Start',r.y+34)
  await $('.floating-row').waitFor({state:'visible'})
  await fire('Move',r.y+r.height+34)
  await fire('End')
  assert.notEqual(await first(),id)
  console.log('OK: glass modes, keyboard, theme, reload, 13 widths, accessibility, untouched account storage and mobile drag')
})

