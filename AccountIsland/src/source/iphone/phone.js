phoneApp=(()=>{
  const localInstall=false
  const build='__PHONE_BUILD__'
  const standalone=matchMedia('(display-mode: standalone)').matches||navigator.standalone===true
  const localUpdates=standalone&&localInstall&&location.origin==='http://127.0.0.1:49371'&&!!navigator.serviceWorker
  const onPhone=/iPhone|iPad|iPod/.test(navigator.userAgent)||navigator.platform==='MacIntel'&&navigator.maxTouchPoints>1
  function decorateHeader(title){
    if(state.page===0){
      head.querySelector('h1').innerHTML=`<span class="regular-title">${esc(title)}</span>
        <button type="button" class="category-title" ${act('phone-categories')} aria-haspopup="dialog" aria-label="${esc(title)}，切换账号分类">
          <span>${esc(title)}</span>${icon('chevron-down',17)}
        </button>`
    }
    const add=head.querySelector('[data-action=add]')
    add.setAttribute('aria-label','添加账号')
    if(state.page!==3)$('#query').placeholder='搜索应用、昵称、ID 或备注'
  }
  function categories(){
    const counts=Array(groups.length).fill(0)
    data.accounts.forEach(a=>counts[a.c]++)
    const option=(i,name,count,artwork)=>`<button type="button" class="group-row" ${act('pick-group',i)} aria-pressed="${state.category===i}">
      <span class="group-art">${artwork}</span><b>${esc(name)}</b><span>${count}</span>${state.category===i?icon('check',20):''}
    </button>`
    show('账号分类',`<div class="group-list">
      ${option(-1,'全部账号',data.accounts.length,icon('layout-grid',19))}
      ${groups.map(([name],i)=>i===uncategorized&&!counts[i]&&state.category!==i?'':option(i,name,counts[i],groupIcon(i))).join('')}
      </div>`,btn('categories','添加或管理分类','plus','','link-btn'))
    dialog.classList.add('groups-sheet')
  }
  function bindingApps(rows){
    const seen=new Set(),tiles=[]
    for(const a of rows){
      if(seen.has(a.name))continue
      seen.add(a.name)
      tiles.push(art(a,22))
      if(tiles.length===3)break
    }
    return tiles.length?`<span class="binding-art" aria-hidden="true">${tiles.join('')}</span>`:''
  }
  function toolbar(count,filtered){
    return `<div class="phone-tools">
      <button class="list-heading" type="button" ${act('phone-tabs')} aria-haspopup="true">
        <b>${tabTitle(state.tab)}</b><span>${count}</span>${icon('chevron-down',16)}
      </button>
      ${idEye()}
      <div class="list-actions">
        ${count?ib('select-records','多选账号','circle-check','','multi-start'):''}
        ${ib('filters',filtered?'筛选账号，已启用':'筛选账号','sliders-horizontal','',filtered?'on':'')}
        ${ib('sort',innerWidth<375?'排序与视图':'排序，'+sorts[state.sort],'arrow-up-down','',state.sort?'on':'')}
        ${ib('view',state.view?'切换到列表视图':'切换到网格视图',state.view?'list':'grid-2x2',state.view?0:1)}
      </div>
    </div>`
  }
  function showTabs(el){
    const all=results()
    const tabs=state.page===1?[1,2,3]:[0,1,2]
    menu(el,tabs.map(j=>`<button type="button" ${act('tab',j)} aria-pressed="${j===state.tab}" class="date-choice">
      ${tabTitle(j)}<span>${pick(all,j).length}</span>${j===state.tab?icon('check',16):''}
    </button>`).join(''))
  }
  let folded=prefValue('bindings-folded','0')==='1'
  function cardsHidden(){return folded&&data.bindings.length>0}
  function bindingTitle(){
    if(!data.bindings.length)return ''
    return `<button type="button" class="fold-bindings" ${act('fold-bindings')}
      aria-expanded="${!folded}" aria-controls="binding-cards">我的绑定
      <span>${data.bindings.length}</span>${icon('chevron-down',16)}</button>`
  }
  function toggleBindings(button){
    folded=!folded
    setPref('bindings-folded',folded?'1':'0')
    button.setAttribute('aria-expanded',String(!folded))
    const strip=$('#binding-cards')
    strip.hidden=folded
    if(!folded)strip.querySelector('.selected')?.scrollIntoView({block:'nearest',inline:'start'})
  }
  function notePreview(a){
    return `<button type="button" class="row-note note-preview" ${act('quick-note',a.id)}
      aria-label="${esc(a.name)}的备注，${esc(a.note)}" aria-haspopup="dialog">
      <svg class="ic" aria-hidden="true" viewBox="0 0 20 20" width="16" height="16" fill="none" stroke="currentColor" stroke-linejoin="round" stroke-linecap="round" stroke-width="1.55">
        <path d="M3 5q0-2 2-2h10q2 0 2 2v7l-5 5H5q-2 0-2-2Z M12 17v-4q0-1 1-1h4 M6.5 7h7 M6.5 10h4"/>
      </svg><span>${esc(a.note.split('\n',1)[0])}</span></button>`
  }
  function fitNoteSheet(){
    const view=window.visualViewport
    if(!view||!dialog.open||!dialog.classList.contains('quick-note'))return
    const keyboard=Math.max(0,innerHeight-view.height-view.offsetTop)
    dialog.style.setProperty('--note-lift',keyboard+'px')
    dialog.style.setProperty('--note-height',Math.floor(view.height)+'px')
  }
  window.visualViewport?.addEventListener('resize',fitNoteSheet)
  window.visualViewport?.addEventListener('scroll',fitNoteSheet)
  function editNote(a){
    const previous=a.note||''
    const details=[a.user,a.accountId?'ID '+a.accountId:''].filter(Boolean).join(' · ')
    show('备注',`<div class="note-context">${art(a,42)}<div><strong>${esc(a.name)}</strong>
      ${details?`<p>${esc(details)}</p>`:''}</div></div>
      <label class="note-pad">${noteInput('note',previous)}<span id="note-count"></span></label>`)
    dialog.classList.add('quick-note')
    fitNoteSheet()
    const bar=dialog.querySelector('.dialog-head')
    bar.querySelector('.iconbtn').remove()
    bar.insertAdjacentHTML('afterbegin',btn('close','取消','','','link-btn'))
    bar.insertAdjacentHTML('beforeend',submit('保存'))
    const input=dialog.querySelector('textarea'),saveButton=bar.querySelector('[type=submit]')
    input.setAttribute('aria-label','账号备注')
    input.oninput=()=>{
      $('#note-count').textContent=input.value.length+' / '+noteLimit
      saveButton.disabled=input.value.trim()===previous
    }
    input.oninput()
    formSubmit(()=>{
      const value=input.value.trim()
      if(value===previous){dismiss();return}
      if(value.length>noteLimit||/[\x00-\x08\x0b-\x1f]/.test(value))return alertField('note','请检查备注中的特殊字符或长度')
      changeAccount(a,{note:value},value?'备注已保存':'备注已清除')
    })
    if(!previous)input.focus()
  }
  // Both anchored menus and drag previews stay inside the visible phone workspace.
  function bounds(){
    const view=window.visualViewport
    const css=getComputedStyle(document.documentElement)
    const safe=side=>parseFloat(css.getPropertyValue('--safe-'+side))||0
    const x=view?.offsetLeft||0,y=view?.offsetTop||0
    const tabs=$('#phone-tabs')
    const dock=tabs.getBoundingClientRect()
    const limit=dock.height&&getComputedStyle(tabs).visibility!=='hidden'?dock.top:innerHeight-safe('bottom')
    return {top:Math.max(y,safe('top')),bottom:Math.min(limit,y+(view?.height||innerHeight)),
      left:Math.max(x,safe('left')),right:Math.min(innerWidth-safe('right'),x+(view?.width||innerWidth))}
  }
  function placeMenu(anchor){
    const b=bounds(),r=anchor.getBoundingClientRect()
    const space=8
    pop.style.maxHeight=Math.max(44,b.bottom-b.top-2*space)+'px'
    pop.style.maxWidth=Math.max(44,b.right-b.left-2*space)+'px'
    const w=pop.offsetWidth,h=pop.offsetHeight
    const below=r.bottom+5,above=r.top-h-5
    let top=below,left=r.right-w
    if(below+h>b.bottom-space){
      if(above>=b.top+space)top=above
      else{
        top=r.top+(r.height-h)/2
        left=r.left-w-5
      }
    }
    pop.style.top=Math.max(b.top+space,Math.min(top,b.bottom-h-space))+'px'
    pop.style.left=Math.max(b.left+space,Math.min(left,b.right-w-space))+'px'
  }
  const shareIcon='<svg class="ic" aria-hidden="true" width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.8"><path d="M12 15V2m-4 4 4-4 4 4M7 9H5a1 1 0 0 0-1 1v11a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1V10a1 1 0 0 0-1-1h-2"/></svg>'
  const messages={pending:'正在保存离线页面…',ready:'已可离线使用',failed:'离线页面未保存，请联网重试',unsupported:'请用 Safari 打开 HTTPS 网址'}
  if(localInstall){
    messages.failed='离线文件不完整，点此检查或重新保存'
    messages.unsupported='请在 Safari 中打开手机本机地址 127.0.0.1'
  }
  let status='pending',attempt=0
  function indicator(){
    return '<span class="save-status" role="status">'+messages[status]+'</span>'
  }
  function update(value){
    status=value
    document.querySelectorAll('.save-status').forEach(el=>{el.textContent=messages[status]})
    const retry=$('[data-action=iphone-retry]')
    if(retry){
      retry.hidden=status==='unsupported'
      retry.disabled=status==='pending'
      retry.textContent=actionText()
    }
  }
  const actionText=()=>status==='pending'?'正在检查…':status==='failed'?'重新保存离线页面':'检查离线文件'
  function readyWorker(worker){
    return new Promise((resolve,reject)=>{
      const watch=()=>{
        if(worker.state!=='activated'&&worker.state!=='redundant')return
        worker.removeEventListener('statechange',watch)
        if(worker.state==='activated')resolve()
        else reject(new Error('Cache failed'))
      }
      worker.addEventListener('statechange',watch)
      watch()
    })
  }
  // Asking the active worker for its revision doesn't require the local server.
  function installedVersion(worker){
    return new Promise((resolve,reject)=>{
      const channel=new MessageChannel()
      const timer=setTimeout(()=>{channel.port1.close();reject(new Error('No version'))},5000)
      channel.port1.onmessage=event=>{
        clearTimeout(timer)
        channel.port1.close()
        if(typeof event.data==='string'&&/^[a-f0-9]{16}$/.test(event.data))resolve(event.data)
        else reject(new Error('Incomplete files'))
      }
      worker.postMessage('installed-version',[channel.port2])
    })
  }
  async function checkBuild(manual=false){
    const button=$('#local-update'),message=$('#update-status')
    if(!localUpdates||!button||button.disabled)return
    const sw=navigator.serviceWorker
    if(!manual&&!sw.controller)return
    button.disabled=true
    if(manual)message.textContent='正在检查手机上的安装包…'
    let timer
    try{
      const inspectVersion=async()=>{
        let worker=sw.controller
        if(manual){
          const reg=await sw.getRegistration('./')
          if(!reg)throw new Error('No registration')
          await reg.update()
          worker=reg.installing||reg.waiting||reg.active
          await readyWorker(worker)
        }
        return installedVersion(worker)
      }
      const version=await Promise.race([inspectVersion(),new Promise((_,reject)=>{
        timer=setTimeout(()=>reject(new Error('Timeout')),12000)
      })])
      if(version!==build){
        message.textContent='版本 '+version.slice(0,8)+' 已保存到本机。重新打开即可使用，账号会保留。'
        button.textContent='打开已保存的版本'
        button.onclick=()=>location.reload()
      }else if(manual)message.textContent='当前页面和本机安装包版本一致。'
    }catch{
      if(manual)message.textContent='未能检查更新。请在 a-Shell mini 里运行新版安装命令，看到启动成功后立即返回重试。'
    }finally{
      clearTimeout(timer)
      button.disabled=false
    }
  }
  const fileMessages={
    same:'已经是这个版本，无需更新。',
    older:'这个版本更早，已保留当前版本。',
    bootstrap:'这次升级需要更新离线组件。请备份后，在扫码页选择用 a-Shell mini 升级。',
    invalid:'文件未通过验证。请从自己的安装页重新下载 Haoyu-iPhone.hyu。',
    failed:'更新未完成。请确认离线文件完整，且手机有可用空间。'
  }
  function verifyFile(bytes,install){
    return new Promise((resolve,reject)=>{
      const worker=navigator.serviceWorker.controller
      if(!worker){reject();return}
      const channel=new MessageChannel()
      const timer=setTimeout(()=>{channel.port1.close();reject()},15000)
      channel.port1.onmessage=e=>{
        clearTimeout(timer)
        channel.port1.close()
        resolve(e.data)
      }
      worker.postMessage({type:'iphone-update',bytes,install},[channel.port2])
    })
  }
  function wireUpdate(){
    const input=$('#patch-file'),choose=$('#choose-patch'),apply=$('#apply-patch')
    const notice=$('#file-status'),live=$('#local-update')
    let bytes
    choose.onclick=()=>{input.value='';input.click()}
    async function process(install){
      if(choose.disabled)return
      choose.disabled=apply.disabled=true
      apply.hidden=true
      notice.textContent=install?'正在保存新版本…':'正在验证文件…'
      try{
        if(!$('#warning').hidden){notice.textContent='请先处理保存提示并导出备份，再更新。';return}
        if(!install){
          const file=input.files[0]
          bytes=null
          if(!file||file.size<=64||file.size>8000000||!file.name.toLowerCase().endsWith('.hyu')){
            notice.textContent='请选择 .hyu 更新文件。账号备份请在「数据管理」导入。'
            return
          }
          bytes=await file.arrayBuffer()
        }
        const result=await verifyFile(bytes,install)
        if(!notice.isConnected||!dialog.open)return
        if(result.status==='ready'){
          notice.textContent='验证通过 · '+build.slice(0,8)+' → '+result.version.slice(0,8)+'。将保留本机账号和设置。'
          apply.hidden=false
        }else if(result.status==='installed'){
          notice.textContent='更新已保存，正在重开…'
          location.reload()
        }else notice.textContent=fileMessages[result.status]||fileMessages.failed
      }catch{notice.textContent=fileMessages.failed}
      finally{
        if(apply.hidden)bytes=null
        choose.disabled=apply.disabled=false
      }
    }
    input.onchange=()=>{if(input.files.length)process(false)}
    apply.onclick=()=>process(true)
    live.onclick=()=>checkBuild(true)
    checkBuild()
  }
  function inspect(worker,repair,n,timeout){
    const channel=new MessageChannel()
    channel.port1.onmessage=event=>{
      clearTimeout(timeout)
      channel.port1.close()
      if(n!==attempt)return
      update(event.data===true?'ready':'failed')
      if(status==='ready'&&dialog.open&&$('#offline-checked')){
        $('#offline-checked').textContent='刚刚检查过，启动页面、应用清单和图标均已保存在本机。'
      }
    }
    worker.postMessage(repair?'repair-offline':'check-offline',[channel.port2])
  }
  async function check(repair=false){
    const n=++attempt
    if(!isSecureContext||!navigator.serviceWorker||!/^https?:$/.test(location.protocol)){
      update('unsupported')
      return
    }
    if(repair||$('#offline-checked'))update('pending')
    const report=$('#offline-checked')
    if(report)report.textContent=''
    const timeout=setTimeout(()=>{if(n===attempt)update('failed')},15000)
    try{
      const sw=navigator.serviceWorker
      // A cached start must not wait on DNS, Internet access or an online update.
      const controller=sw.controller
      if(!repair&&controller?.scriptURL===new URL('./sw.js',location.href).href){
        inspect(controller,false,n,timeout)
        return
      }
      const reg=await sw.register('./sw.js',{scope:'./',updateViaCache:'none'})
      if(repair&&!localInstall)await reg.update().catch(()=>{})
      const worker=reg.installing
      if(!reg.active&&worker)await readyWorker(worker)
      await sw.ready
      if(!sw.controller)await new Promise(resolve=>sw.addEventListener('controllerchange',resolve,{once:true}))
      if(n!==attempt)return
      inspect(sw.controller,repair,n,timeout)
    }catch{
      clearTimeout(timeout)
      if(n===attempt)update('failed')
    }
  }
  function welcome(){
    if(standalone){
      hero.insertAdjacentHTML('afterbegin',`<div class="intro-brand">
        <img src="./icon-180.png?v=haoyu" width="40" height="40" alt=""><b>号屿</b>
        <button type="button" class="saved-note" ${act('iphone-help')}>${icon('hard-drive',17)}${indicator()}${icon('chevron-right',15)}</button>
      </div>`)
      $('.get-started h2').textContent='常用操作'
    }else if(onPhone||matchMedia('(max-width:740px)').matches){
      hero.innerHTML=`<div class="welcome scene0 install-welcome">
        <h2><img src="./icon-180.png?v=haoyu" width="36" height="36" alt="">把号屿放到主屏幕</h2>
        <p>先添加，再从主屏幕打开并录入。<br>账号保存在这台设备上。</p>
        <button type="button" class="secondary" ${act('iphone-help')}>${shareIcon}查看添加步骤</button>
      </div>`
      $('.get-started h2').insertAdjacentHTML('afterend',pref('smartphone','new-bind','添加手机号或邮箱','一个账号可绑定多个号码或邮箱'))
    }else{
      $('.get-started').insertAdjacentHTML('beforeend',setting())
    }
  }
  function setting(){
    return pref('smartphone','iphone-help',standalone?(localUpdates?'更新与备份':'离线使用与备份'):'添加到 iPhone 主屏幕',indicator())
  }
  function guide(){
    const hasData=data.accounts.length||data.bindings.length||data.categories.length
    const title=standalone?(localUpdates?'更新与备份':'离线使用与备份'):'添加到主屏幕'
    show(title,`<section class="iphone-guide">
      <div class="guide-brand"><img src="./icon-180.png?v=haoyu" width="58" height="58" alt=""><div><b>号屿</b>${indicator()}</div></div>
      ${standalone?`${pref('database','backup','数据管理',`${data.accounts.length} 个账号 · ${data.bindings.length} 个绑定方式 · 导入或导出`)}
        <p class="guide-warning">更新、清理网站数据或删除图标前，请先导出 JSON 备份。</p>
        <p class="offline-help">${localInstall?'首次安装后，关闭 a-Shell mini，断网再从主屏幕重开一次。':'开启飞行模式后，退出号屿，再从主屏幕打开一次。能进入账号总览，就可以离线使用。'}</p>`:
        `<ol>
          <li><b>在 Safari 打开此页</b><p>轻点工具栏的 ${shareIcon} 共享，或先点页面菜单，再选“共享”。</p></li>
          <li><b>选择“添加到主屏幕”</b><p>看到“作为网页 App 打开”时请开启，然后点“添加”。</p></li>
          <li><b>${localInstall?'回到 a-Shell mini，再点主屏幕上的“号屿”':'联网打开主屏幕上的“号屿”'}</b><p>显示“已可离线使用”后，${localInstall?'关闭 a-Shell mini，确认能重开再录入。':'再开始录入。'}</p></li>
        </ol>
        <p class="guide-warning">Safari 和主屏幕版各自保存记录。${hasData?'本页已有记录，请先导出，再到主屏幕版导入。':'请在主屏幕版里添加账号。'}</p>`}
      <button type="button" class="secondary retry-save" ${act('iphone-retry')} ${status==='unsupported'?'hidden':''} ${status==='pending'?'disabled':''}>${actionText()}</button>
      <p class="hint" id="offline-checked" role="status"></p>
      ${localUpdates?`<div class="local-release">
        <div><span>本机版 · ${build.slice(0,8)}</span><button type="button" id="local-update" class="link-btn">检查本机服务</button></div>
        <p id="update-status" role="status"></p>
        <input id="patch-file" type="file" hidden>
        <button class="primary" type="button" id="choose-patch">${icon('download')}选择更新文件</button>
        <p id="file-status" role="status">选择自己电脑生成的 .hyu 文件，无需解压或启动 a-Shell mini。</p>
        <button class="primary" type="button" id="apply-patch" hidden>更新并重开</button>
      </div>`:''}
      ${hasData&&!standalone?pref('database','backup','数据管理','导出或导入 JSON 备份'):''}
    </section>`)
    if(localUpdates){
      $('.guide-brand').after($('.local-release'))
      wireUpdate()
    }
  }
  function asFile(text){
    return new File([text],'号屿-'+deltaDate(0)+'.json',{type:'application/json'})
  }
  function fileOption(){
    try{
      if(navigator.share&&navigator.canShare?.({files:[asFile('{}')]})){
        return pref('hard-drive','iphone-save','存到“文件”','在共享菜单中选择“存储到文件”，再选“我的 iPhone”')
      }
    }catch{}
    return ''
  }
  async function saveFile(){
    try{
      const text=exportable()
      if(text){await navigator.share({files:[asFile(text)]});backupMarked(text)}
    }catch(error){
      if(error.name!=='AbortError')feedback('无法打开共享菜单，请改用“导出 JSON 备份”。')
    }
  }
  const controls={cardsHidden,bindingTitle,toggleBindings,notePreview,editNote,bounds,placeMenu,
    decorateHeader,categories,bindingApps,toolbar,showTabs}
  // The LAN demo shares touch controls only. No offline registration or device file actions.
  if(document.querySelector('.preview-note'))return {...controls,welcome(){},setting(){},fileOption(){}}
  window.addEventListener('online',()=>{if(status==='failed')check(true)})
  window.addEventListener('pageshow',e=>{if(e.persisted)check()})
  if(navigator.serviceWorker)navigator.serviceWorker.addEventListener('controllerchange',()=>{check();checkBuild()})
  if(standalone&&navigator.storage?.persist)navigator.storage.persist().catch(()=>{})
  check()
  return {...controls,welcome,guide,setting,check:()=>check(status==='failed'),offlineStatus:()=>messages[status],fileOption,saveFile}
})()

