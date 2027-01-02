const $ = s=>document.querySelector(s)
const rail=$('#rail'), head=$('#header'), hero=$('#hero'), panel=$('#content'), pop=$('#menu'), dialog=$('#dialog'), notice=$('#notice')
const workspace=$('#workspace'),settingsPage=$('#settings-page')
let workspaceScroll=0,settingsScroll=0
let phoneApp=null
// Safari before 17 has dialog support but lacks the popover methods.
if(!pop.showPopover){
  pop.hidden=true
  pop.style.zIndex='20'
  pop.showPopover=()=>{pop.hidden=false}
  pop.hidePopover=()=>{pop.hidden=true}
  document.addEventListener('pointerdown',e=>{if(!pop.contains(e.target))pop.hidePopover()})
  document.addEventListener('keydown',e=>{if(e.key==='Escape')pop.hidePopover()})
}
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c])
const icon=(s,n=18)=>`<svg width="${n}" height="${n}" class="ic ic-${s}" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round">${bundle.icons[s]||''}</svg>`
const act=(key,arg='')=>`data-action="${key}" data-arg="${esc(arg)}"`
const btn=(key,label,i='',arg='',cl='',title='')=>`<button type="button" ${act(key,arg)} class="${cl}" ${title?`aria-label="${esc(title)}" title="${esc(title)}"`:''}>${i?icon(i):''}${esc(label)}</button>`
const ib=(key,title,i,arg='',cl='')=>btn(key,'',i,arg,'iconbtn '+cl,title)
function picture(key,size){
  const dim=`width:${size}px;height:${size}px`
  if(Object.hasOwn(presets,key)){
    const [,glyph,fg,bg]=presets[key]
    return `<span class="art preset" style="${dim};--glyph:${fg};--tile:${bg}">${icon(glyph,Math.round(size*.59))}</span>`
  }
  return `<img class="art" width="${size}" height="${size}" alt="" src="${esc(key)}">`
}
function groupIcon(i){
  const [,glyph,color]=groups[i]
  if(i>=defaultGroups.length&&glyph)return picture(glyph,21)
  return `<span class="group-icon" style="--glyph:${color}">${icon(glyph||'tags',19)}</span>`
}
const art=(a,size=38)=>{
  if(a.avatar)return picture(a.avatar,size)
  const base=byName.get(a.name.toLowerCase())
  return base?`<img class="art" width="${size}" height="${size}" src="${base.img}" alt="">`:`<span class="art alt" style="width:${size}px;height:${size}px;--glyph:${groups[a.c][2]}">${esc(Array.from(a.name)[0]||'') }</span>`
}
const dueWhen=a=>days(a.date)===0?'今日到期':days(a.date)+' 天后到期'
const phone=b=>isEmail(b.value)?'mail':'smartphone'
const navs=[['账号总览','layout-grid'],['会员到期','calendar-days'],['我的收藏','star'],['应用库','blocks']]
const sorts=['手动排序','最近添加','到期时间','应用名称','近期优先']
const tabNames=['全部账号','已填日期','7 天内到期','历史日期']
const tabTitle=j=>j===1&&state.page===1?(agenda.period?(agenda.period.length===7?'月内到期':'当天到期'):'全部日期'):tabNames[j]
const brand=`/*BRAND_SVG*/`
let data=blankData(),readOnly=false,lastSaved=null,writing=Promise.resolve(),writeCount=0,saveProblem=''
const state={
  page:0,category:-1,bind:'',q:'',mask:true,listSort:0,view:0,tab:0,filter:-1,alertsOnly:false,
  idHidden:onDevice||prefValue('hide-id','0')==='1',flags:[],library:'mine',
  get sort(){return this.page===1?agenda.sort:this.listSort},
  set sort(value){if(this.page===1)agenda.sort=value;else this.listSort=value}
}
state.view=prefValue('view','0')==='1'?1:0
let pendingUndo=null,noticeTimeout,bulk,bindReturn
const lookup=bid=>data.bindings.find(x=>x.id===bid)
const get=aid=>data.accounts.find(a=>a.id===aid)
const visible=b=>visibleBinding(b.value,state.mask)
const appSource=s=>apps.find(a=>a.id===s)
function storageFailure(text){
  const warning=$('#warning')
  warning.textContent=text
  warning.hidden=false
}
const save=(records=data,checkCopy=false)=>{
  saveProblem=''
  if(readOnly)return false
  const staged=records!==data
  try{
    const serialized=localText(records)
    if(new Blob([serialized]).size>16000000){
      saveProblem='记录超过 16 MB。请减少图片后重试，本机原记录已保留。'
      return false
    }
    if(onDevice){
      writeCount++
      writing=writing.then(async()=>{
        await nativeCall('write',serialized)
        if(checkCopy){
          try{if(await nativeCall('load')!==serialized)throw Error()}
          catch{storageFailure('写入后无法核对本机副本。已暂停写入，请保留原文件和备份，重新打开核对。');return false}
        }
        lastSaved=serialized
        $('#warning').hidden=true
        transmitReminders()
        return true
      }).catch(()=>{
        if(!staged)storageFailure('保存失败，请检查本机空间。离开前请导出 JSON 备份。')
        return false
      }).finally(()=>writeCount--)
      return writing
    }else{
      if(localStorage.getItem(KEY)!==lastSaved){
        storageFailure('另一个窗口已更改记录。本窗口未覆盖它，请先导出需要保留的改动，再刷新。')
        return false
      }
      localStorage.setItem(KEY,serialized)
      if(checkCopy&&localStorage.getItem(KEY)!==serialized){
        storageFailure('写入后记录发生变化。请保留备份，刷新并重新核对。')
        return false
      }
      lastSaved=serialized
      $('#warning').hidden=true
    }
    return true
  }catch(error){
    saveProblem=error.name==='QuotaExceededError'?'本机存储空间不足。请释放空间后重试，原记录已保留。':'记录未写入，请检查输入内容、图片大小和可用空间。'
    if(!staged)storageFailure('本次改动未能写入本机，请检查可用空间或图片大小。关闭前请导出 JSON 备份。')
    return false
  }
}
window.addEventListener('beforeunload',e=>{
  if(writeCount||(!readOnly&&!$('#warning').hidden)){e.preventDefault();e.returnValue=true}
})
window.addEventListener('storage',e=>{
  if(onDevice||e.key!==KEY||e.newValue===lastSaved||readOnly)return
  if(dialog.open||!$('#warning').hidden||drag){
    storageFailure('另一个窗口已更改记录。请先导出需要保留的内容，再刷新。')
    return
  }
  try{
    data=e.newValue?readLocal(e.newValue):blankData()
    recoveryPoint=null
    lastSaved=e.newValue
    pendingUndo=null
    navigate(0)
    toast('已同步其他窗口的改动')
  }catch{storageFailure('另一个窗口的记录无法读取，已停止自动同步。')}
})
function toast(msg,undo=null){
  clearTimeout(noticeTimeout)
  pendingUndo=undo
  notice.innerHTML=icon('circle-check')+esc(msg)+(undo?btn('undo','撤销','undo-2'):'')
  notice.classList.add('show')
  noticeTimeout=setTimeout(()=>{notice.classList.remove('show');pendingUndo=null},undo?9500:3000)
}
function dismiss(){
  if(committingBatch||onDevice&&committingTransfer)return
  appearance.endPreview()
  pop.hidePopover()
  dialog.close()
}
function nav(){
  const chosen=state.category
  const phoneNames=['总览','到期','收藏','应用库']
  $('#phone-tabs').innerHTML=navs.map(([title,glyph],i)=>
    `<button type="button" ${act('page',i)} aria-label="${title}">${icon(glyph,21)}${phoneNames[i]}</button>`
  ).join('')+`<button type="button" ${act('settings')}>${icon('settings',21)}设置</button>`
  rail.innerHTML=`<div class="brand">${brand}<strong>号屿</strong>${ib('nav','切换导航栏','panel-left')}</div>
  <nav>${navs.map(([name,i],j)=>btn('page',name,i,j,'navlink',name)).join('')}</nav>
  <div class="divider"></div><h4>账号分类${ib('categories','添加或管理分类','plus')}</h4>
  <nav class="categories">${groups.map(([name],j)=>j===uncategorized&&!data.accounts.some(a=>a.c===j)&&chosen!==j?'':`<button type="button" title="${esc(name)}" ${act('category',j)} class="navlink">${groupIcon(j)}<span class="category-label">${esc(name)}</span><small>${data.accounts.filter(a=>a.c===j).length}</small></button>`).join('')}</nav>
  <div class="lower">${onDevice?btn('transfer','换机迁移','repeat-2','','navlink','换机迁移'):''}${btn('backup','数据管理','database','','navlink','数据管理')}${btn('settings','设置','settings','','navlink','设置')}</div>
  <button class="offline" ${act('settings')} title="本地模式"><span>${icon('shield-check',22)}</span><div><b>本地模式</b><p>数据仅保存在本机</p></div></button>`
  markNavigation()
}
function markNavigation(){
  const active=settingsPage.hidden?'page':'settings'
  for(const item of document.querySelectorAll('#phone-tabs button,#rail .navlink')){
    const {action,arg}=item.dataset
    const category=active==='page'&&state.category!==-1&&rail.contains(item)
    const current=category?action==='category'&&+arg===state.category:
      action===active&&(active==='settings'||+arg===state.page)
    if(current)item.setAttribute('aria-current','page')
    else item.removeAttribute('aria-current')
    if(rail.contains(item))item.classList.toggle('active',current)
  }
}
function displaySettings(open){
  workspace.hidden=open
  settingsPage.hidden=!open
  document.body.classList.remove('expanded')
  markNavigation()
}
function leaveSettings(){
  if(settingsPage.hidden)return
  displaySettings(false)
  settingsPage.replaceChildren()
  window.scrollTo(0,workspaceScroll)
  $('#phone-tabs [data-action=settings]').focus({preventScroll:true})
  if(document.activeElement===document.body)$('#rail .navlink[data-action=settings]').focus({preventScroll:true})
}
function header(){
  const title=state.category===-1?navs[state.page][0]:groups[state.category][0]
  const n=data.accounts.filter(needsReminder).length
  head.innerHTML=`${ib('nav','展开导航','menu','','mobile-nav')}<h1>${esc(title)}</h1>
  <div class="headtools"><label class="search">${icon('search',18)}<input id="query" type="search" autocomplete="off" aria-label="搜索" placeholder="${state.page===3?'搜索应用库':'搜索应用、昵称、ID、手机号…'}" value="${esc(state.q)}"><kbd>Ctrl K</kbd></label>
  <button ${act('alerts')} class="bell iconbtn ${n?'ring':''}" aria-label="续费提醒，${n} 项" title="续费提醒">${icon(n?'bell-ring':'bell')}${n?'<span>续费提醒</span><b>'+n+'</b>':''}</button>
  <button class="primary" ${act('add')}>${icon('plus',20)}添加账号</button></div>`
  phoneApp?.decorateHeader(title)
}
function identities(){
  const maskLabel=onDevice?(state.mask?'显示昵称、备注和绑定信息':'隐藏昵称、备注和绑定信息'):(state.mask?'显示绑定信息':'隐藏绑定信息')
  const scrolled=hero.querySelector('.identities')?.scrollLeft||0
  hero.hidden=state.page===3
  if(hero.hidden)return
  if(state.page===1)return // The calendar is rendered alongside the filtered results.
  const showCards=state.page===0 && state.category===-1
  if(!showCards){
    const rows=results(false)
    hero.innerHTML=`<div class="summary">共 ${rows.length} 个账号，${rows.filter(soon).length} 个将在 7 天内到期${ib('mask',maskLabel,state.mask?'eye-off':'eye')}</div>`
    return
  }
  const linked=new Map(data.bindings.map(b=>[b.id,[]]))
  for(const a of data.accounts)for(const key of effectiveAccount(a).links)linked.get(key).push(a)
  hero.innerHTML=`<div class="subhead"><h2>${phoneApp?.bindingTitle()||'我的绑定'}</h2>${ib('mask',maskLabel,state.mask?'eye-off':'eye')}${state.bind?btn('bind','取消筛选','x','','clear-bind'):''}
    ${data.accounts.length&&data.bindings.length?btn('binding-hub','整理','','','binding-hub','整理绑定'):''}
    ${btn('new-bind','添加绑定','plus','','link-btn')}</div>
    <div id="binding-cards" class="identities" ${phoneApp?.cardsHidden()?'hidden':''}>${data.bindings.map(b=>{
      const rows=linked.get(b.id)
      return `<article class="identity theme${b.style} ${b.cover?'custom-cover':'scene'+b.style} ${state.bind===b.id?'selected':''}" ${b.cover?`style="--photo:url(${b.cover})"`:''}>
      <button class="identity-hit" ${act('bind',b.id)} aria-pressed="${state.bind===b.id}">
      <span class="cap"><i>${b.avatar?picture(b.avatar,31):icon(phone(b),19)}</i><span>${esc(b.label)}</span></span>
      <strong class="${Array.from(visible(b)).length>14?'long-value':''}" title="${esc(visible(b))}">${esc(visible(b))}</strong>
      <span class="totals">${phoneApp?.bindingApps(rows)||''}<b>${rows.length}</b> 个账号 <i></i> <b>${rows.filter(soon).length}</b> 个近期到期</span></button>
      ${ib('identity-menu','管理'+b.label,'ellipsis',b.id,'dots')}</article>`
    }).join('')||`<button ${act('new-bind')} class="placeholder">${icon('plus')}添加手机号或邮箱</button>`}</div>`
  const strip=hero.querySelector('.identities')
  const selected=strip.querySelector('.selected')
  strip.scrollLeft=selected?selected.offsetLeft-parseFloat(getComputedStyle(strip).paddingLeft):scrolled
}
const alias={'哔哩哔哩':'bilibili b站 blbl','小红书':'xhs rednote','抖音':'douyin dy','微信':'weixin wx wechat','淘宝':'tb taobao','网易云音乐':'wyy netease','京东':'jd jingdong','微博':'weibo','支付宝':'alipay zfb','爱奇艺':'iqiyi','拼多多':'pdd','腾讯视频':'txsp','美团':'meituan','飞书':'lark','知乎':'zhihu','百度':'baidu','闲鱼':'xianyu','网易新闻':'netease'}
function searchText(value){return value.normalize('NFKC').toLowerCase()}
function matches(q,a,...rest){
  if(!q.trim())return true
  const haystack=searchText([a.name,groups[a.c][0],alias[a.name],...rest].join('\n'))
  const compact=v=>v.replace(/(\d)[-() ]+(?=\d)/g,'$1')
  const terms=compact(searchText(q).trim())
  let digits
  return terms.split(/\s+/).every(k=>haystack.includes(k)||(/\d/.test(k)&&(digits??=compact(haystack)).includes(k)))
}
function accountSearch(q){
  if(!q.trim())return ()=>true
  const contacts=new Map()
  for(const b of data.bindings){
    contacts.set(b.id,onDevice&&state.mask?[b.label,visible(b)]:[b.label,visible(b),b.value,normalized(b.value)])
  }
  return a=>{
    const current=effectiveAccount(a)
    return matches(q,a,userLabel(current),userLabel(current,'accountId'),onDevice&&state.mask?'':a.note,
      ...current.links.flatMap(key=>contacts.get(key)),current.date,a.url,relations().byId.get(a.parentId)?.name)
  }
}
function results(filters=true,includePeriod=true,options=state){
  const {page,bind,category,filter,alertsOnly,sort,q,flags}=options
  const search=accountSearch(filters?q:'')
  const services=filters&&flags?.includes('multiple')?groupServices():null
  let items=data.accounts.filter(a=>{
    if(page===1&&!a.date||page===2&&!a.star||category>=0&&a.c!==category)return false
    if(!filters)return true
    if(!matchesBinding(a,bind))return false
    if(includePeriod&&page===1&&agenda.period&&!a.date.startsWith(agenda.period))return false
    if(filter>=0&&a.c!==filter||alertsOnly&&!needsReminder(a))return false
    return (!flags||flags.every(key=>recordFilters[key].test(a,services)))&&search(a)
  })
  if(sort===1)items.sort((a,b)=>b.created-a.created)
  if(sort===2)items.sort((a,b)=>days(a.date)-days(b.date))
  if(sort===3)items.sort((a,b)=>a.name.localeCompare(b.name,'zh-CN'))
  if(sort===4){
    const today=deltaDate(0)
    items.sort((a,b)=>{
      const past=a.date<today
      return past!==(b.date<today)?(past?1:-1):past?b.date.localeCompare(a.date):a.date.localeCompare(b.date)
    })
  }
  return items
}
const pick=(items,t)=>t===0?items:items.filter([null,hasDate,soon,a=>days(a.date)<0][t])
function expiry(a){
  if(a.relation==='shared'&&!a.date&&effectiveAccount(a).date){
    const date=effectiveAccount(a).date
    return `<button class="date shared-date" ${act('date',a.id)} title="沿用主账号，点击设置独立到期日" aria-label="共用到期日 ${date}">${icon('link-2',13)}${date.replaceAll('-','.')}</button>`
  }
  const label=a.date?a.date.replaceAll('-','.'):'—'
  return `<button class="date ${a.date?'':'dash'} ${needsReminder(a)?'due':''}" ${act('date',a.id)} title="设置会员到期日和续费提醒" aria-label="${esc(a.name)}的会员到期日，${a.date||'点击添加'}">${label}</button>`
}
function noteCell(a){
  if(!a.note)return '<span class="row-note blank">—</span>'
  if(phoneApp)return phoneApp.notePreview(a)
  if(onDevice&&state.mask)return btn('show-note','查看备注','lock-keyhole',a.id,'row-note locked')
  return `<span class="row-note" title="${esc(a.note)}">${esc(a.note)}</span>`
}
let hideRowNote=null
function revealRowNote(a,el){
  if(!el.classList.contains('locked')){hideRowNote?.();return}
  verifyFor('查看这条账号的备注',()=>{
    if(!el.isConnected||document.hidden)return
    hideRowNote?.()
    // Keep the pressed element attached when a drag re-locks the preview.
    const label=[...el.childNodes]
    el.classList.remove('locked')
    el.title=el.textContent=a.note
    hideRowNote=()=>{
      clearTimeout(timer)
      el.removeAttribute('title')
      el.classList.add('locked')
      el.replaceChildren(...label)
      hideRowNote=null
    }
    const timer=setTimeout(hideRowNote,30000)
  })
}
function account(a,grouped=false){
  const display=effectiveAccount(a),info=familyRowInfo(a,grouped)
  const nickname=userLabel(display),code=userLabel(display,'accountId')
  const closed=foldedFamilies.has(a.id)
  const expand=info.foldable?`<button type="button" class="family-toggle" ${act('fold-family',a.id)} aria-expanded="${!closed}" aria-label="${closed?'展开':'收起'}${esc(a.name)}">${icon(closed?'chevron-right':'chevron-down',16)}</button>`:''
  return `<article class="account${info.child?' family-child':''}${info.foldable?' family-parent':''}" data-id="${a.id}" style="--level:${info.depth}">
    ${state.sort===0&&!state.view?`<button class="handle" aria-label="拖动排序" title="拖动排序" ${act('move',a.id)}>${icon('grip-vertical',16)}</button>`:''}
    <div class="appname${a.parentId||info.foldable?' relation-name':''}">${expand}<button class="row-app" title="点击编辑，长按拖动排序" ${act('edit',a.id)}>${art(a)}<span><b>${esc(a.name)}</b><small>${esc(info.prefix)}</small></span></button></div>
    <span class="username${nickname?'':' blank'}" title="${esc(nickname)}">${esc(nickname)||'—'}</span>
    <span class="account-code${code?'':' blank'}" title="${esc(code)}">${esc(code)||'—'}</span>
    <div class="expiry">${expiry(a)}</div>
    ${noteCell(a)}
    <div class="actions">${ib('account-menu','更多操作','ellipsis',a.id)}</div>
  </article>`
}
function empty(title,action='',label=''){
  return `<div class="empty">${icon('inbox',38)}<p>${title}</p>${action?btn(action,label,'','','secondary'):''}</div>`
}
function emptyResults(filtered){
  const q=state.q.trim()
  if(q&&state.page===0){
    const appsFound=choices(q,-1).slice(0,3)
    const constrained=state.bind||state.tab||state.alertsOnly||state.category>=0||state.filter>=0||state.flags.length
    return `<div class="empty search-empty">${icon('search',28)}<p>${constrained?'当前范围内没有匹配账号':'没有找到匹配的账号'}</p>
      ${constrained?btn('search-all','在全部账号中查找','','','secondary'):''}
      ${appsFound.length?`<div class="add-results"><small>从应用库添加</small>${appsFound.map(a=>`<button type="button" ${act('quick-add',a.id)}>
        ${art(a,34)}<span>${esc(a.name)}</span>${icon('plus',18)}</button>`).join('')}</div>`:
        btn('add','添加账号','plus','','secondary')}
      ${btn('reset','清除搜索条件','','','link-btn')}</div>`
  }
  if(filtered)return empty('没有符合条件的账号','reset','重置条件')
  if(state.page===2)return empty('收藏常用账号后会显示在这里','home','查看全部账号')
  if(state.page===1&&data.accounts.length)return empty('还没有填写到期日，点账号旁的日期即可设置','home','去账号总览')
  return empty('暂无账号记录','add','添加账号')
}
function content(){
  hideRowNote?.()
  if(!state.page&&state.category===-1&&!data.accounts.length&&!data.bindings.length&&!state.q&&state.filter<0&&!state.alertsOnly&&!state.tab){
    firstUse();return
  }
  if(hero.querySelector('.welcome'))identities()
  if(state.page===3){catalog();return}
  const period=state.page===1?agenda.period:''
  const found=results(true,false)
  if(state.page===1)renderAgenda(found)
  const all=period?found.filter(a=>a.date.startsWith(period)):found, rows=pick(all,state.tab)
  const tabs=state.page===1?[1,2,3]:[0,1,2]
  const tabButton=j=>`<button ${act('tab',j)} class="${state.tab===j?'active':''}">${tabTitle(j)}<span class="count t${j}">${pick(all,j).length}</span></button>`
  const filterOn=state.filter>=0||state.alertsOnly||state.bind||period||state.flags.length
  const filtered=filterOn||state.q||state.tab!==tabs[0]
  const grouped=groupedList()
  const displayed=grouped?familyRows(relations().roots,true):rows
  panel.innerHTML=`<div class="toolbar">
    ${phoneApp?.toolbar(rows.length,filterOn)||''}
    <div class="tabs"><div class="tab-main">${tabButton(tabs[0])}${idEye()}</div>${tabs.slice(1).map(tabButton).join('')}</div>
    <div class="tools">
    ${rows.length?btn('select-records','多选','circle-check','','tool multi-start','多选账号'):''}
    ${btn('filters','筛选','sliders-horizontal','','tool '+(filterOn?'on':''),'筛选账号')}
    ${btn('sort',state.sort?sorts[state.sort]:'排序','arrow-up-down','','tool '+(state.sort?'on':''),'选择排序方式')}
    <div class="views">${ib('view','列表视图','list',0,state.view===0?'active':'')}${ib('view','网格视图','grid-2x2',1,state.view===1?'active':'')}</div></div>
  </div>
  ${filterOn?activeFilters(period):''}
  ${relationToolbar()}
  ${rows.length?`<div class="records ${state.view?'grid':''}"><div class="columns"><span>应用</span><span>昵称</span><span>账号 ID</span><span>会员到期日</span><span>备注</span></div>${displayed.map(a=>account(a,grouped)).join('')}</div>`:emptyResults(filtered)}`
}
function draw(){
  cachedRelations=null
  for(const key of foldedFamilies)if(!relations().children.has(key))foldedFamilies.delete(key)
  groups=groupList(data.categories)
  nav();header();identities();content()
  updateRecentCount()
}
function reset(){
  agenda.period=''
  agenda.month=deltaDate(0).slice(0,7)
  Object.assign(state,{tab:state.page===1?1:0,filter:-1,bind:'',alertsOnly:false,flags:[],q:'',library:data.accounts.length?'mine':'all'})
}
function navigate(page,category=-1){
  if(!settingsPage.hidden)leaveSettings()
  state.page=page;state.category=category
  reset();draw()
  document.body.classList.remove('expanded')
  window.scrollTo(0,0)
}
function show(title,body,foot='',wide=false){
  appearance.endPreview()
  pop.hidePopover()
  dialog.className=wide?'wide':''
  dialog.innerHTML=`<form id="editor" autocomplete="off"><div class="dialog-head"><h2 id="dialog-title">${esc(title)}</h2>${ib('close','关闭','x')}</div><div class="dialog-body">${body}</div>${foot?`<div class="foot">${foot}</div>`:''}</form>`
  if(!dialog.open)dialog.showModal()
  dialog.querySelector('[autofocus]')?.focus()
}
function formSubmit(fn){
  $('#editor').onsubmit=e=>{e.preventDefault();fn(new FormData(e.currentTarget))}
}
const submit=label=>`<button type="submit" class="primary">${label}</button>`
const cancel=()=>btn('close','取消','','','secondary')
const row=(label,content)=>`<label class="field"><span>${label}</span>${content}</label>`
const option=(value,text,active)=>`<option value="${esc(value)}" ${active?'selected':''}>${esc(text)}</option>`
const bindSelect=value=>`<select name="binding" aria-label="绑定方式">${option('','全部绑定方式',!value)}${option(':none','未绑定',value===':none')}${option(':multi','多个绑定',value===':multi')}${data.bindings.map(b=>option(b.id,b.label+' · '+privateContact(b),b.id===value)).join('')}</select>`
const sameLinks=(left,right)=>left.length===right.length&&left.every(id=>right.includes(id))
function linkPicker(selected,back=''){
  return `<section class="link-picker">
    <div class="link-heading"><b>绑定方式</b><span class="link-count" role="status">选填 · 可多选</span><button type="button" id="unlink-all">暂不绑定</button>
    ${back?btn('add-bind-bulk','新增','plus',back,'link-btn'):''}</div>
    <div class="link-options">${data.bindings.map(b=>`<label title="${esc(b.label)} · ${esc(visible(b))}">
      <input type="checkbox" name="links" value="${b.id}" ${selected.includes(b.id)?'checked':''}>
       ${b.avatar?picture(b.avatar,24):''}<span><b>${esc(b.label)}</b><small>${esc(visible(b))}</small></span></label>`).join('')||'<p class="hint">可先保存账号，稍后再添加手机号或邮箱。</p>'}</div>
  </section>`
}
function wireLinks(isBulk){
  const fields=[...dialog.querySelectorAll('input[name=links]')],clear=$('#unlink-all')
  function refresh(){
    const selection=fields.filter(i=>i.checked).map(i=>i.value)
    if(isBulk)bulk.links=selection
    $('.link-count').textContent=selection.length?'已选 '+selection.length+' 个':'选填 · 可多选'
    clear.textContent=selection.length?'清除选择':'暂不绑定'
    clear.classList.toggle('active',!selection.length)
    clear.setAttribute('aria-pressed',String(!selection.length))
  }
  clear.onclick=()=>{fields.forEach(i=>i.checked=false);refresh()}
  fields.forEach(i=>i.onchange=refresh)
  refresh()
}
const catSelect=(value,all=false,key='category')=>`<select name="${key}" aria-label="账号分类">${all?option(-1,'全部分类',value<0):''}${groups.map(([name],c)=>option(c,name,value===c)).join('')}</select>`
const input=(name,value,placeholder,limit,attrs='')=>`<input name="${name}" maxlength="${limit}" value="${esc(value)}" placeholder="${esc(placeholder)}" ${attrs}>`
let menuViewport
function menu(anchor,buttons){
  pop.innerHTML=buttons
  pop.showPopover()
  pop.scrollTop=0
  menuViewport=[scrollX,scrollY,innerWidth,innerHeight]
  if(phoneApp){phoneApp.placeMenu(anchor);return}
  const r=anchor.getBoundingClientRect(),w=pop.offsetWidth,h=pop.offsetHeight
  pop.style.left=Math.max(8,Math.min(innerWidth-w-10,r.right-w))+'px'
  pop.style.top=Math.max(10,Math.min(innerHeight-h-10,r.bottom+h+14>innerHeight?r.top-h-5:r.bottom+5))+'px'
}
function ask(title,text,label,action,danger=false){
  show(title,`<p class="explain">${esc(text)}</p>`,cancel()+`<button type="submit" class="${danger?'danger':'primary'}">${label}</button>`)
  formSubmit(action)
}
function bindingForm(b,back=''){
  bindReturn=back
  const style=b?.style??data.bindings.length%3
  const covers=({minimal:['浅灰','纯色','深灰'],neon:['霓虹一','霓虹二','霓虹三']})[document.documentElement.dataset.style]||['雪山','帆船','风车']
  show(b?'编辑绑定':'添加绑定',`
    ${avatarField(b?.avatar||'',null,'绑定头像')}
    ${row('手机号或邮箱',input('value',onDevice?'':b?.value,'填入手机号或邮箱地址',120,'required autofocus'))}
    ${row('名称',input('label',b?.label,'例如  工作邮箱',16,'required'))}
    <div class="field"><span>卡片封面</span><div class="themes">${covers.map((name,i)=>`<label><input type="radio" name="style" aria-label="${name}" value="${i}" ${i===style&&!b?.cover?'checked':''}><span class="scene${i}"></span></label>`).join('')}
    <button type="button" id="choose-cover" aria-label="选择封面图片">${b?.cover?`<img src="${b.cover}" alt="自定义封面">`:icon('plus',20)+'图片'}</button></div>
    <input type="file" id="cover-file" accept="image/jpeg,image/png,image/webp" hidden>
    <input name="cover" type="hidden" value="${b?.cover||''}">
    <span class="cover-error" role="status"></span></div>`,
    (back?btn('return-bind','返回','arrow-left','','secondary'):cancel())+submit('保存绑定'))
  wireAvatar()
  wireCover()
  protectField('value',b?.value,'绑定信息')
  formSubmit(f=>{
    const label=f.get('label').trim(),value=fieldValue(f,'value',b?.value)
    const field=$('#editor [name=value]')
    const fail=s=>{field.setCustomValidity(s);field.reportValidity();field.oninput=()=>field.setCustomValidity('')}
    if(!validValue(value))return fail('请检查手机号或邮箱格式')
    if(data.bindings.some(x=>b?.id!==x.id&&normalized(x.value)===normalized(value)))return fail('这个绑定方式已经存在')
    if(!label)return alertField('label','请填写名称')
    const item={id:b?.id||id(),value,label,style:f.has('style')?+f.get('style'):style,avatar:f.get('avatar'),cover:f.get('cover')}
    const bindings=b?data.bindings.map(x=>x===b?item:x):[...data.bindings,item]
    commitBatch({...data,bindings},'绑定已保存',false,false,back?()=>{
      bulk.links.push(item.id)
      if(back==='bulk')picker()
      else confirmApps()
    }:null,!!back)
  })
}
function alertField(name,msg){
  const el=$('#editor [name='+name+']')
  if(el.readOnly){feedback(msg);return}
  el.setCustomValidity(msg);el.reportValidity()
  $('#editor').addEventListener('input',()=>el.setCustomValidity(''),{once:true})
}
function removeBinding(b){
  const n=data.accounts.filter(a=>effectiveAccount(a).links.includes(b.id)).length
  if(n){
    show('删除绑定',`<p class="explain">「${esc(b.label)}」关联了 ${n} 个账号。删除后，账号及其余绑定都会保留。</p>
      ${row('关联账号处理方式',`<select name="dest"><option value="">只解除这个绑定</option>${data.bindings.filter(x=>x!==b).map(x=>option(x.id,'转移到 '+x.label+' · '+visible(x))).join('')}</select>`)}`,
      btn('binding-view','查看关联账号','',b.id,'secondary')+submit('删除绑定'))
  }else show('删除绑定',`<p class="explain">确定删除「${esc(b.label)}」吗？</p>`,cancel()+submit('删除绑定'))
  formSubmit(f=>{
    const next=structuredClone(data),changedIds=new Set()
    for(const a of next.accounts)if(a.links.includes(b.id)){
      changedIds.add(a.id)
      a.links=a.links.filter(k=>k!==b.id)
      const dest=f.get('dest')
      if(dest&&!a.links.includes(dest))a.links.push(dest)
    }

    const keys=new Map()
    for(const a of next.accounts){
      const key=accountKey(a),other=keys.get(key)
      if(other&&(changedIds.has(other.id)||changedIds.has(a.id)))return feedback('「'+a.name+'」会出现无法区分的同名账号。请先补充账号 ID 或选择其他绑定。')
      keys.set(key,a)
    }
    for(const {account} of next.recent||[])account.links=account.links.filter(key=>key!==b.id)
    next.bindings=next.bindings.filter(x=>x.id!==b.id)
    commitBatch(next,'已移除绑定')
  })
}
async function localPicture(file,width,height){
  if(!['image/jpeg','image/png','image/webp'].includes(file.type)||file.size>12*1024*1024)throw Error()
  const bitmap=await createImageBitmap(file)
  try{
    const canvas=document.createElement('canvas')
    canvas.width=width;canvas.height=height
    const g=canvas.getContext('2d'),scale=Math.max(width/bitmap.width,height/bitmap.height)
    const w=bitmap.width*scale,h=bitmap.height*scale
    g.fillStyle='white';g.fillRect(0,0,width,height)
    g.drawImage(bitmap,(width-w)/2,(height-h)/2,w,h)
    return canvas.toDataURL('image/jpeg',width>128?.76:.84)
  }finally{bitmap.close()}
}
function wireCover(){
  const form=$('#editor'),file=$('#cover-file'),button=$('#choose-cover')
  const styles=form.querySelectorAll('[name=style]'),field=form.querySelector('[name=cover]')
  const error=form.querySelector('.cover-error')
  const submit=form.querySelector('[type=submit]')
  let token=0
  function reset(){
    token++
    field.value=''
    button.innerHTML=icon('plus',20)+'图片'
    button.classList.remove('chosen')
    error.textContent=''
  }
  button.classList.toggle('chosen',!!field.value)
  button.onclick=()=>file.click()
  styles.forEach(r=>r.onchange=reset)
  file.onchange=async()=>{
    const image=file.files[0]
    if(!image)return
    file.value=''
    const current=++token
    submit.disabled=true
    try{
      const src=await localPicture(image,600,270)
      if(current!==token||!form.isConnected)return
      if(!validCover(src))throw Error()
      field.value=src
      styles.forEach(r=>r.checked=false)
      button.innerHTML=`<img src="${src}" alt="自定义封面">`
      button.classList.add('chosen')
      error.textContent=''
    }catch{
      error.textContent='请选择 12 MB 以内的 JPG、PNG 或 WebP 图片。'
    }finally{submit.disabled=false}
  }
}
function avatarField(value='',app=null,label=''){
  const choices=Object.entries(presets).map(([key,[label]])=>
    `<button type="button" data-image="${key}">${picture(key,32)}${label}</button>`).join('')
  const preview=value?picture(value,46):app?art({...app,avatar:''},46):icon('circle-user-round',34)
  return `<div class="avatar-field">
    <div class="avatar-line"><button id="pick-image" type="button" aria-label="选择本机图片">${preview}</button>
    <div><b>${label||(app?'账号头像':'分类图标')}（选填）</b>
    <button type="button" class="link-btn" id="browse-image">${icon('upload',14)}从本机选择</button></div>
    <button type="button" id="expand-icons" aria-expanded="false">更多图标 ${icon('chevron-down',14)}</button>
    <input type="file" id="avatar-file" accept="image/jpeg,image/png,image/webp" hidden>
    <input type="hidden" name="avatar" value="${esc(value)}"></div>
    <div class="avatar-options"><button type="button" data-image=""><span class="art default-art">${icon('x',16)}</span>不选</button>${choices}</div>
    <p role="status" id="image-message"></p></div>`
}
function wireAvatar(app=null){
  const form=$('#editor'),file=$('#avatar-file'),preview=$('#pick-image')
  const field=form.querySelector('[name=avatar]'),status=$('#image-message')
  const buttons=form.querySelectorAll('[data-image]')
  const submit=form.querySelector('[type=submit]')
  let sequence=0
  function choose(key,fill=false){
    sequence++
    status.textContent=''
    field.value=key
    buttons.forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.image===key)))
    preview.innerHTML=key?picture(key,46):app?art({...app,avatar:''},46):icon('circle-user-round',34)
    const name=form.querySelector('[name=categoryName]')
    if(fill&&name&&Object.hasOwn(presets,key)&&(!name.value||name.value===name.dataset.suggestion)){
      name.value=name.dataset.suggestion=presets[key][0]
    }
    submit.disabled=false
  }
  const more=form.querySelector('#expand-icons')
  function expand(open){
    form.querySelector('.avatar-options').classList.toggle('expanded',open)
    more.setAttribute('aria-expanded',String(open))
    more.innerHTML=(open?'收起':'更多图标')+icon(open?'chevron-up':'chevron-down',14)
  }
  more.onclick=()=>expand(more.getAttribute('aria-expanded')!=='true')
  expand(Object.keys(presets).indexOf(field.value)>5)
  const categoryInput=form.querySelector('[name=categoryName]')
  form.querySelectorAll('[data-preset]').forEach(button=>{
    button.onclick=()=>{
      const key=button.dataset.preset
      categoryInput.value=categoryInput.dataset.suggestion=presets[key]?.[0]||''
      choose(key)
      if(Object.keys(presets).indexOf(key)>5)expand(true)
      if(!key)categoryInput.focus()
    }
  })
  choose(field.value)

  preview.onclick=$('#browse-image').onclick=()=>file.click()
  buttons.forEach(b=>b.onclick=()=>choose(b.dataset.image,true))
  file.onchange=async()=>{
    const image=file.files[0]
    file.value=''
    if(!image)return
    const current=++sequence
    submit.disabled=true
    status.textContent='正在本机处理图片…'
    try{
      const result=await localPicture(image,128,128)
      if(current!==sequence||!form.isConnected)return
      if(!validAvatar(result))throw Error()
      choose(result)
    }catch{
      if(current===sequence)status.textContent='请选择 12 MB 以内的 JPG、PNG 或 WebP 图片。'
    }finally{
      if(current===sequence)submit.disabled=false
    }
  }
}
function websiteField(url=''){
  return row('网址（选填）',input('url',url,'可留空，例如 example.com',1024,'inputmode="url"'))
}
function checkCategory(label,field,index=-1){
  if(!label){alertField(field,'请输入分类名称');return false}
  if(groups.some(([name],j)=>j!==index&&name.toLowerCase()===label.toLowerCase())){
    alertField(field,'此分类已存在，请换个名称');return false
  }
  return true
}
function categoryForm(index=-1){
  const editing=index>=defaultGroups.length
  const list=data.categories.map(({name},i)=>{
    const c=defaultGroups.length+i
    return `<div class="category-entry">${groupIcon(c)}<span>${esc(name)}</span>${ib('rename-category','编辑分类','pencil',c)}${ib('remove-category','删除分类','trash-2',c)}</div>`
  }).join('')
  const suggestions=['game','shop','money','study','transport','food','health','trip','sports','tools','home','ai','work','person']
    .filter(key=>!groups.some(([name])=>name===presets[key][0]))
    .map(key=>`<button type="button" data-preset="${key}">${icon(presets[key][1],15)}${presets[key][0]}</button>`).join('')
  show(editing?'编辑分类':'添加分类',
    (!editing?`<div class="group-suggestions"><b>常用分类</b><div>${suggestions}<button type="button" data-preset="">${icon('plus',14)}自定义</button></div></div>`:'')+
    avatarField(editing?groups[index][1]:'')+row('分类名称',input('categoryName',editing?groups[index][0]:'','例如 工作、个人、家庭',16,'required autofocus'))+
    (!editing&&list?`<div class="category-list">${list}</div>`:''),
    cancel()+submit(editing?'保存':'添加分类'))
  wireAvatar()
  formSubmit(f=>{
    const label=f.get('categoryName').trim()
    if(!checkCategory(label,'categoryName',index))return
    const entry={name:label,avatar:f.get('avatar')}
    const categories=data.categories.slice()
    if(editing)categories[index-defaultGroups.length]=entry
    else categories.push(entry)
    commitBatch({...data,categories},editing?'分类已更新':'分类已添加，可在账号详情中选择',false,false)
  })
}
function removeCategory(index){
  const used=data.accounts.some(a=>a.c===index)
  const label=groups[index][0]
  ask('删除分类',`确认删除「${label}」吗？${used?'该分类下的账号将回到应用默认分类，自定义应用将归入未分类。':''}`, '删除分类',()=>{
    const next=structuredClone(data)
    for(const a of [...next.accounts,...(next.recent||[]).map(item=>item.account)]){
      if(a.c===index)a.c=byName.get(a.name.toLowerCase())?.c??uncategorized
      else if(a.c>index)a.c--
    }
    next.categories.splice(index-defaultGroups.length,1)
    commitBatch(next,'已删除分类，账号已保留',true)
  },true)
}
const chips=(key,selected)=>`<div class="chips">${['全部',...defaultGroups.slice(0,uncategorized).map(g=>g[0])].map((g,i)=>btn(key,g,'',i-1,selected===i-1?'active':'')).join('')}</div>`
const buttonApp=(a,checked=false,library=false)=>`<button type="button" class="choice ${checked?'picked':''}" ${act(library?'from-catalog':'toggle-app',a.id)} aria-pressed="${checked}">${art(a,32)}<span>${esc(a.name)}</span>${library?icon('plus',16):`<i>${checked?icon('check',12):''}</i>`}</button>`
function choices(q,c){
  const list=apps.filter(a=>(c===-1||c===a.c)&&matches(q,a))
  if(!q && c===-1){
    const top=['微信','QQ','小红书','微博','哔哩哔哩','网易云音乐','腾讯视频','抖音','淘宝','京东','支付宝','美团','爱奇艺','百度网盘','知乎','ChatGPT','GitHub','Notion','飞书','拼多多']
    return [...top.map(x=>byName.get(x.toLowerCase())),...list.filter(a=>!top.includes(a.name))]
  }
  return list
}
function newBulk(a){
  bulk={q:'',cat:-1,apps:new Map(),links:lookup(state.bind)?[state.bind]:[],entries:new Map(),dates:new Map(),categories:new Map()}
  if(a)bulk.apps.set(a.id,a)
}
function picker(){
  show('添加账号',`
  ${linkPicker(bulk.links,'bulk')}
  <label class="search">${icon('search')}<input id="app-search" type="search" value="${esc(bulk.q)}" placeholder="搜索 ${apps.length} 个应用和网站，可多选" autofocus></label>
  <div id="bulk-chips">${chips('pick-category',bulk.cat)}</div>
  <div class="appgrid" id="bulk-list"></div>`,
  btn('pick-custom','自定义应用','plus','','link-btn')+`<span id="picked"></span><button type="button" class="primary" id="next" ${act('confirm-apps')}>下一步${icon('arrow-right',16)}</button>`,true)
  wireLinks(true)
  $('#app-search').oninput=e=>{bulk.q=e.target.value;pickList()}
  $('#editor').onsubmit=e=>{e.preventDefault();if(bulk.apps.size)confirmApps()}
  pickList()
}
function pickList(){
  const list=choices(bulk.q,bulk.cat)
  $('#bulk-list').innerHTML=list.map(a=>buttonApp(a,bulk.apps.has(a.id))).join('')||empty('没有匹配的应用','pick-custom','添加自定义应用')
  $('#bulk-list').scrollTop=0
  pickCount()
}
function pickCount(){
  $('#picked').textContent='已选 '+bulk.apps.size+' 个'
  $('#next').disabled=!bulk.apps.size
}
function customApp(){
  const c=state.category>=0?state.category:bulk.cat>=0?bulk.cat:uncategorized
  show('自定义应用',avatarField('',{name:'',c})+
    row('应用',input('name',bulk.q,'例如  我的游戏',40,'required autofocus'))+
    websiteField()+row('账号分类',catSelect(c)),btn('back','返回','arrow-left','','secondary')+submit('继续'))
  wireAvatar({name:'',c})
  formSubmit(f=>{
    const name=f.get('name').trim(),url=safeWebsite(f.get('url').trim())
    if(!name)return alertField('name','请填写应用名称')
    if(url===null)return alertField('url','请填写有效的网页地址，或留空')
    const base=byName.get(name.toLowerCase())
    const a={name:base?.name||name,c:+f.get('category'),id:base?.id||id(),avatar:f.get('avatar'),url}
    bulk.categories.set(a.id,a.c)
    bulk.apps.set(a.id,a)
    confirmApps()
  })
}
function dateField(name,value,attrs=''){
  return `<input type="date" name="${name}" min="1000-01-01" max="9999-12-31" value="${value||''}" ${attrs}>`
}
const platformIds=new Map(Object.entries({
  '微信':'微信号','QQ':'QQ 号','抖音':'抖音号','小红书':'小红书号','哔哩哔哩':'UID',
  '快手':'快手号','微博':'微博 UID','Steam':'Steam ID','网易云音乐':'用户 ID'
}))
const idHint=name=>platformIds.get(name)||'登录名或 UID'
const idAttrs='autocapitalize="off" autocorrect="off" spellcheck="false" autocomplete="off"'
const noteInput=(name,value)=>`<textarea class="account-note" name="${name}" data-key="note" rows="2" maxlength="${noteLimit}" placeholder="选填，例如账号用途" autocomplete="off" spellcheck="false">${esc(value)}</textarea>`
const emptyEntry=()=>({user:'',accountId:'',note:''})
function entryFields(app){
  const entries=bulk.entries.get(app.id)
  return entries.map(({user,accountId,note},i)=>`<div class="account-entry" data-entry="${i}">
    ${entries.length>1?`<div class="entry-heading">账号 ${i+1}<button type="button" data-drop="${i}" aria-label="移除第 ${i+1} 个账号">${icon('x',16)}移除</button></div>`:''}
    <label class="bulk-user">账号昵称${input('user-'+app.id+'-'+i,user,'选填',entries.length>1?64:350,'data-key="user"')}</label>
    <label class="bulk-id">账号 ID${input('accountId-'+app.id+'-'+i,accountId,idHint(app.name)+'（选填）',120,idAttrs+' data-key="accountId"')}</label>
    <label class="bulk-note">备注${noteInput('note-'+app.id+'-'+i,note)}</label>
  </div>`).join('')
}
function confirmApps(){
  const list=[...bulk.apps.values()]
  for(const app of list)if(!bulk.entries.has(app.id))bulk.entries.set(app.id,[emptyEntry()])
  show('确认关联',`${linkPicker(bulk.links,'confirm')}${bulkRelations()}
    <div class="confirm-list">${list.map(a=>`<section class="confirm-row" data-app="${a.id}">
      <div class="confirm-app">${art(a,32)}<strong>${esc(a.name)}</strong>
        <button type="button" class="link-btn" data-add-entry>${icon('plus',16)}再添一个账号</button>
      </div>
      <div class="account-entries">${entryFields(a)}</div>
      <div class="entry-options">
        <label class="bulk-category">分类${catSelect(bulk.categories.get(a.id)??(state.category>=0?state.category:a.c),false,'cat-'+a.id)}</label>
        <label class="bulk-date" ${bulk.dates.get(a.id)?'':'data-empty'}>会员到期日${dateField('date-'+a.id,bulk.dates.get(a.id))}</label>
      </div>
    </section>`).join('')}</div>
    <p class="hint">昵称和 ID 可以只填一项。请勿填写密码。<br>填写到期日后，默认提前 7 天提醒。</p>`,
    btn('back','返回选应用','arrow-left','','secondary')+submit('保存关联'),true)
  wireLinks(true)
  wireBulkRelations()
  // WebKit can expose a date picker as a text input, or commit its value on change.
  const trackEntry=({target})=>{
    if(target.name.startsWith('cat-'))bulk.categories.set(target.name.slice(4),+target.value)
    else if(target.name.startsWith('date-')){
      bulk.dates.set(target.name.slice(5),target.value)
      target.closest('.bulk-date').toggleAttribute('data-empty',!target.value)
    }else if(target.dataset.key){
      const rows=bulk.entries.get(target.closest('.confirm-row').dataset.app)
      rows[target.closest('.account-entry').dataset.entry][target.dataset.key]=target.value
    }
  }
  $('#editor').oninput=trackEntry
  $('#editor').onchange=trackEntry
  $('.confirm-list').onclick=e=>{
    const button=e.target.closest('[data-add-entry],[data-drop]')
    if(!button)return
    const section=button.closest('.confirm-row'),app=bulk.apps.get(section.dataset.app)
    const entries=bulk.entries.get(app.id)
    if(button.hasAttribute('data-drop'))entries.splice(+button.dataset.drop,1)
    else entries.push(emptyEntry())
    section.querySelector('.account-entries').innerHTML=entryFields(app)
    if(button.hasAttribute('data-drop'))section.querySelector('[data-add-entry]').focus()
    else section.querySelector('.account-entry:last-child input').focus()
  }
  formSubmit(f=>{
    const records=[],keys=new Set(data.accounts.map(accountKey))
    const mode=f.get('linkMode'),fresh=mode==='new',linked=mode!=='independent'
    const parent=fresh?newProvider(f):linked?get(f.get('provider')):null
    if(linked&&!parent)return feedback('请先选择主账号')
    if(fresh){
      if(!parent.name)return alertField('providerName','请填写主账号名称')
      if(keys.has(accountKey(parent)))return alertField('providerName','已有相同主账号，请改选「关联已有账号」')
      records.push(parent)
      keys.add(accountKey(parent))
    }
    for(const app of list){
      const entries=bulk.entries.get(app.id)
      const drafts=entries.map((_,i)=>({
        user:f.get('user-'+app.id+'-'+i).trim(),accountId:f.get('accountId-'+app.id+'-'+i).trim(),
        note:f.get('note-'+app.id+'-'+i).trim().replace(/\r\n?/g,'\n'),i
      }))
      const filled=drafts.some(p=>p.user||p.accountId||p.note)
      for(const {user:nickname,accountId,note,i} of drafts){
        if(!nickname&&!accountId&&!note&&(filled||i>0))continue
        // Keep the original comma shortcut only for a single nickname-only input.
        const names=accountId||drafts.length>1?[nickname]:[...new Set(nickname.split(/[,，、]/).map(v=>v.trim()).filter(Boolean))]
        if(!names.length)names.push('')
        for(const user of names){
          const nameField='user-'+app.id+'-'+i,idField='accountId-'+app.id+'-'+i
          if(user.length>64)return alertField(nameField,'每个昵称最多 64 个字符')
          const record={id:id(),name:app.name,url:app.url||'',avatar:app.avatar||'',c:+f.get('cat-'+app.id),user,accountId,note,links:[...bulk.links],date:f.get('date-'+app.id),remind:7,star:false,created:Date.now()}
          if(parent){
            record.parentId=parent.id
            record.relation=mode==='login'?'login':'shared'
            if(fresh||(mode==='shared'&&sameLinks(record.links,effectiveAccount(parent).links)))record.links=[]
          }
          const key=accountKey(record)
          if(keys.has(key))return alertField(accountId?idField:nameField,accountId?'这个应用已记录相同的账号 ID':'已有相同昵称和绑定方式，请填写账号 ID 区分')
          keys.add(key)
          records.push(record)
        }
      }
    }
    const empty=records.filter(a=>a!==parent&&needsIdentity(a))
    if(empty.length&&!confirmPlaceholder(empty.length))return
    commitBatch({...data,accounts:[...records,...data.accounts]},linked?'已关联 '+(records.length-Number(fresh))+' 个应用':'已关联 '+records.length+' 个账号',true,false,()=>{
      if(parent)foldedFamilies.delete(parent.id)
    })
  })
}
function edit(a,draft=a){
  show('账号详情',`<div class="detail-top">${avatarField(a.avatar,a)}${ib('star',a.star?'取消收藏':'收藏','star',a.id,a.star?'starred':'')}</div>
    ${row('应用',input('name',a.name,'请填写名称',40,'required'))}
    ${relationshipCard(a)}
    <div class="split identity-fields">
      ${row('账号昵称',input('user',onDevice?'':a.user,'选填',64))}
      ${row('账号 ID',input('accountId',onDevice?'':a.accountId,idHint(a.name)+'（选填）',120,idAttrs))}</div>
    ${row('备注（选填）',noteInput('note',onDevice?'':a.note))}
    ${websiteField(a.url)}
    ${linkPicker(a.links)}
    ${row('账号分类',catSelect(a.c).replace('</select>','<option value="new">＋ 新建分类</option></select>'))}
    <div id="inline-category" hidden>${row('新分类名称',input('newCategory','','例如 工作、家庭',16))}</div>
    ${row('会员到期日（选填）',dateField('date',draft.date))}
    <div class="remind-line">
      <label class="checkline"><input type="checkbox" name="remindOn" ${draft.date&&draft.remind>=0?'checked':''}>续费提醒</label>
      <select name="remind" aria-label="提前提醒时间">${reminderDays.filter(n=>n>=0).map(n=>option(n,n===0?'到期当天':`提前 ${n} 天`,n===(draft.remind<0?7:draft.remind))).join('')}</select>
      ${ib('calendar','导出日历提醒，下载后请导入系统日历','calendar-days',a.id,'calendar-save')}
    </div>`,
    btn('delete','删除记录','trash-2',a.id,'red')+cancel()+submit('保存'))
  wireAvatar(a)
  protectField('user',a.user,'账号昵称')
  protectField('accountId',a.accountId,'账号 ID')
  protectField('note',a.note,'备注')
  wireLinks(false)
  $('#editor').addEventListener('input',()=>$('#editor').dataset.modified='1',{once:true})
  const category=$('#editor [name=category]')
  category.onchange=()=>{
    $('#inline-category').hidden=category.value!=='new'
    if(category.value==='new')$('#editor [name=newCategory]').focus()
  }
  const date=$('#editor [name=date]'),remind=$('#editor [name=remind]')
  const toggle=$('#editor [name=remindOn]')
  let hasValue=!!date.value
  function refresh(){
    date.required=toggle.checked
    remind.hidden=!toggle.checked
    $('.calendar-save').hidden=!date.value||!toggle.checked||!date.validity.valid||days(date.value)<0
  }
  date.oninput=()=>{
    if(!date.value)toggle.checked=false
    else if(!hasValue)toggle.checked=true
    hasValue=!!date.value
    refresh()
  }
  toggle.onchange=refresh
  refresh()

  formSubmit(f=>{
    const user=fieldValue(f,'user',a.user),links=f.getAll('links')
    const accountId=fieldValue(f,'accountId',a.accountId||'')
    const note=fieldValue(f,'note',a.note||'').replace(/\r\n?/g,'\n')
    const entered=f.get('name').trim(),url=safeWebsite(f.get('url').trim())
    if(!entered)return alertField('name','请填写应用名称')
    if(url===null)return alertField('url','请填写有效的网页地址，或留空')
    const name=byName.get(entered.toLowerCase())?.name||entered
    const key=accountKey({name,user,accountId,links,parentId:a.parentId})
    if(data.accounts.some(x=>x.id!==a.id&&accountKey(x)===key)&&accountKey(a)!==key)return alertField('accountId',accountId?'这个应用已记录相同的账号 ID':'已有相同昵称和绑定方式，请填写账号 ID 区分')
    if(!childrenOf(a).length&&needsIdentity({user,accountId,links,note,date:date.value,parentId:a.parentId})&&!confirmPlaceholder(1))return
    const categories=data.categories.slice()
    let c=+category.value
    if(category.value==='new'){
      const label=f.get('newCategory').trim()
      if(!checkCategory(label,'newCategory'))return
      c=groups.length
      categories.push({name:label,avatar:''})
    }
    const accounts=data.accounts.map(item=>item.id===a.id?{...item,name,avatar:f.get('avatar'),url,user,accountId,note,links,c,date:date.value,remind:toggle.checked?+remind.value:-1}:item)
    commitBatch({...data,categories,accounts},'账号已保存',false,false)
  })
}
function reminders(){
  const list=data.accounts.filter(needsReminder).sort((a,b)=>days(a.date)-days(b.date))
  show('续费提醒',`<div class="tip">${icon('bell-ring',21)}<span>请前往对应的官方 App 或官网续费，完成后点选下方账号，手动更新到期日。</span></div>
    <div class="reminders">${list.map(a=>`<button type="button" ${act('date',a.id)}>${art(a)}<span><b>${esc(a.name)}</b><small>${esc([userLabel(a,'user',true),a.accountId?'ID '+userLabel(a,'accountId',true):''].filter(Boolean).join(' · ')||a.links.map(id=>lookup(id).label).join('、')||'未绑定')}</small></span><em>${dueWhen(a)}<small>${a.date}</small></em>${icon('chevron-right',16)}</button>`).join('')||empty('当前没有需要提醒的账号')}</div>
    <p class="hint">${mobileDevice?'请在设置中开启系统通知。系统设置可能影响提醒送达。':onDevice?'启用托盘提醒后，窗口关闭时仍可提醒。彻底退出后请使用日历提醒。':'导入日历后，关闭网页也可收到日历提醒。修改日期后请同步调整日历。'}</p>`,
    btn('calendar-all','导出全部日历提醒','calendar-days','','secondary')+btn('close','完成','','','primary'))
}
const pref=(i,k,name,desc,arg='')=>`<button type="button" class="pref" ${act(k,arg)}>${icon(i,21)}<span><b>${name}</b><small>${desc}</small></span>${icon('chevron-right',16)}</button>`
function backupPanel(){
  show('数据管理',`<div class="tip">${icon('database',22)}<span>${data.bindings.length} 个绑定方式，${data.accounts.length} 个账号<br>JSON 包含完整的绑定信息、昵称、账号 ID 和备注，请妥善保管。</span></div>
    ${phoneApp?.fileOption()||''}
    ${pref('repeat-2','transfer','加密备份与换机','导出 .haoyu 文件，或导入其他设备的记录')}
    ${pref('shield-check','health','数据安全',backupDue()?'建议导出一份新备份':'检查存储、恢复点与备份提醒')}
    ${pref('download','export','导出 JSON 备份','导出绑定、账号、备注、到期日和提醒设置')}
    ${pref('upload','import','导入 JSON 备份','对照差异，选择合并或完整替换')}
    ${recentEntry()}
    ${pref('calendar-days','calendar-all','导出日历提醒','为所有待提醒的日期生成一个日历文件')}
    ${!data.accounts.length&&!data.bindings.length?pref('archive-restore','sample','加载示例数据','使用 3 个绑定方式和 32 个示例账号'):''}
    ${pref('trash-2','clear','清空记录','同时清空最近删除，可在操作后立即撤销')}`)
}
function styleOptions(){
  const {styles,palettes}=appearance
  return `<fieldset id="style-options">
    <legend>${icon('layout-grid',21)}界面风格${btn('preview-style','实时预览','eye','','link-btn')}</legend>
    <div class="style-choices">${Object.entries(styles).map(([key,label])=>
      `<label><input type="radio" name="styleMode" value="${key}"><span>
        <i class="mini-style mini-${key} scene0" aria-hidden="true"><i></i></i>
        <b>${label}</b>${icon('circle-check',16)}
      </span></label>`).join('')}</div>
    <fieldset id="neon-options" hidden>
      <legend>渐变配色 <span class="palette-name"></span></legend>
      <div class="palette-list">${Object.entries(palettes).map(([key,[label,...colors]])=>
        `<label title="${label}"><input type="radio" name="palette" aria-label="${label}" value="${key}">
          <i style="background-image:linear-gradient(135deg,${colors.join(',')})"></i></label>`).join('')}</div>
      <button type="button" class="expand-stops" aria-expanded="false" aria-controls="custom-colors" ${act('toggle-stops')}>${icon('sliders-horizontal',17)}调色</button>
      <div id="custom-colors" class="custom-stops"><label class="custom-choice">
        <input type="radio" name="palette" value="custom"><i class="custom-swatch"></i>自选</label>
        ${['起点','中间','终点'].map((s,i)=>`<label class="color-stop"><input type="color" name="stop${i}" aria-label="渐变${s}颜色" spellcheck="false"><i></i>${s}</label>`).join('')}
      </div>
    </fieldset>
  </fieldset>`
}
function previewStyle(){
  // Temporarily put the same controls over the account view. Keep a single set of inputs.
  settingsScroll=window.scrollY
  displaySettings(false)
  window.scrollTo(0,workspaceScroll)
  show('实时预览','')
  appearance.beginPreview()
  dialog.classList.add('style-preview')
  const bar=dialog.querySelector('.dialog-head'),mode=$('#appearance')
  bar.innerHTML=btn('cancel-style','取消','','','link-btn')+
    '<h2 id="dialog-title">实时预览</h2>'+btn('apply-style','应用','','','primary')
  bar.insertBefore(mode,bar.lastElementChild)
  $('#editor .dialog-body').append($('#style-options'),$('#glass'))
  mode.focus({preventScroll:true})
}
function restoreSettings(){
  dialog.classList.remove('style-preview')
  const card=$('.settings-appearance')
  card.querySelector('.appearance').append($('#appearance'))
  card.append($('#style-options'),$('#glass'))
  displaySettings(true)
  window.scrollTo(0,settingsScroll)
  $('#style-options .link-btn').focus({preventScroll:true})
}
function notificationLabel(){
  return notificationsOn?(mobileDevice?'已开启，到期前发送通知':'已开启，关闭窗口后仍在托盘运行'):'已关闭，点击开启续费提醒'
}
function settings(){
  if(!settingsPage.hidden){
    document.body.classList.remove('expanded')
    window.scrollTo(0,0)
    return
  }
  workspaceScroll=window.scrollY
  const installation=phoneApp?.setting()
  settingsPage.innerHTML=`<header class="settings-header">
    <h1 id="settings-title" tabindex="-1">设置</h1>
  </header>
  <div class="settings-grid">
    ${installation?`<div class="settings-group settings-update">${installation}</div>`:''}
    <section class="settings-group settings-appearance" aria-label="外观与风格">
    <label class="appearance">${icon('monitor',21)}外观<select id="appearance" aria-label="外观">
      ${[['system','跟随系统'],['light','浅色'],['dark','深色']].map(([value,label])=>option(value,label,value===appearance.mode)).join('')}
    </select></label>
    <label class="appearance">${icon('list',21)}列表密度<select id="density" aria-label="列表密度">
      ${[['roomy','宽松'],['normal','标准'],['compact','紧凑']].map(([value,label])=>option(value,label,value===document.documentElement.dataset.density)).join('')}
    </select></label>
    ${styleOptions()}
    <fieldset id="glass">
      <legend>${icon('sparkles',21)}液态玻璃</legend>
      <div class="glass-preview scene1" aria-hidden="true">
        <div class="sample-bar">${icon('panel-left',18)}<b>账号总览</b>${icon('search',18)}${icon('plus',20)}</div>
      </div>
      <div class="glass-options">${Object.entries(appearance.materials).map(([key,label])=>
        `<label><input type="radio" name="glass" value="${key}" ${key===appearance.glass?'checked':''}><span>${icon('check',15)}${label}</span></label>`
      ).join('')}</div>
      <p class="glass-fallback hint" role="status">当前系统或浏览器使用不透明效果，所选样式已保留。</p>
    </fieldset>
    </section>
    <div class="settings-links">
      <section class="settings-group" aria-label="续费提醒">
        ${pref('bell','alerts','续费提醒','查看近期到期的账号，更新到期日')}
        ${onDevice?pref('bell-ring','tray',mobileDevice?'系统通知':'托盘提醒',notificationLabel())+timeSetting():''}
      </section>
      <section class="settings-group" aria-label="数据与隐私">
        ${pref('database','backup','数据管理','备份、导入、导出日历或清空记录')}
        ${recentEntry()}
        ${pref('repeat-2','transfer','换机迁移','加密备份、合并记录或完整换机')}
        ${pref('shield-check','health','数据安全',backupDue()?'建议备份 · 查看存储和迁移恢复点':'本机存储、备份提醒与迁移恢复点')}
        ${pref('link-2','switch-plan','绑定关系与换号','查看关联路径，逐个确认换绑进度')}
        ${pref('blocks','relation-map','账号关系图','管理共用账号和第三方登录')}
        ${pref('lock-keyhole','privacy-settings','隐私遮挡','一键遮挡、切到后台时自动遮挡')}
        ${pref('eye','setting-mask',onDevice?'昵称、备注和绑定信息':'绑定信息遮挡',state.mask?(onDevice?'验证身份后显示 30 秒':'显示完整号码和邮箱'):'重新遮挡')}
      </section>
      <div class="settings-privacy">${icon('shield-check',18)}<span>${onDevice?'账号记录在本机加密保存。查看、复制和导出需系统验证。'+(isAndroid?'复制 30 秒后尝试清除，后台受限时返回应用再清理。':'复制后 30 秒清除。'):'网页版在浏览器中明文保存记录。'}不读取、保存或导出密码。</span></div>
      <p class="product-version">号屿 1.3.0</p>
    </div>
  </div>`
  displaySettings(true)
  window.scrollTo(0,0)
  $('#settings-title').focus({preventScroll:true})
  if(onDevice)wireTimeSetting()
  $('#density').onchange=e=>{document.documentElement.dataset.density=e.target.value;setPref('density',e.target.value)}
  $('#appearance').onchange=e=>appearance.set(e.target.value,true)
  appearance.refreshStyle()
  if($('#neon-options input[type=color]').type!=='color'){
    $('.custom-stops').classList.add('hex-colors')
    for(const el of document.querySelectorAll('.color-stop input')){
      el.maxLength=7
      el.pattern='#[0-9A-Fa-f]{6}'
      el.onblur=()=>{if(!el.value||!el.validity.valid)appearance.refreshStyle()}
    }
  }
  $('#style-options').oninput=e=>{if(e.target.matches('[type=color]'))appearance.changeStyle(e.target)}
  $('#style-options').onchange=e=>appearance.changeStyle(e.target)
  $('#glass').onchange=e=>appearance.setGlass(e.target.value,true)
}
function replaceData(d){
  commitBatch(d,'数据已更新',true,true,()=>{
    if(!d.accounts.length&&!d.bindings.length){forgetCare();recoveryPoint=null}
  })
}
function exportJSON(){
  const text=exportable()
  if(text)download(text,'application/json','号屿-'+deltaDate(0)+'.json')
}
function exportCalendar(a){
  const date=$('#editor [name=date]'),remind=+$('#editor [name=remind]').value
  if(!date.value||!date.reportValidity()||days(date.value)<0||remind<0)return
  download(calendarEvent({...a,name:$('#editor [name=name]')?.value.trim()||a.name,date:date.value,remind}),'text/calendar;charset=utf-8','号屿-续费提醒-'+date.value+'.ics')
}
function download(text,type,filename){
  if(onDevice){
    nativeCall('export',JSON.stringify({filename,text})).then(ok=>{if(ok){if(type==='application/json')backupMarked(text);feedback('文件已导出')}}).catch(e=>feedback(e.message))
    return
  }
  const url=URL.createObjectURL(new Blob([text],{type}))
  const el=document.createElement('a')
  el.download=filename
  el.href=url;el.click()
  if(type==='application/json')backupMarked(text)
  setTimeout(()=>URL.revokeObjectURL(url),15000)
}
$('#import-file').onchange=async e=>{
  const file=e.target.files[0]
  e.target.value=''
  if(!file)return
  try{
    if(file.size>16000000)throw Error()
    const next=validate(JSON.parse((await file.text()).replace(/^\uFEFF/,'')))
    previewImport(next)
  }catch{
    show('无法导入','<p class="explain">请使用号屿导出的 JSON 文件，大小不超过 16 MB。无法导入带有额外字段或格式不完整的文件。原有数据已保留。</p>',btn('backup','返回数据管理','','','primary'))
  }
}
function reorder(src,dest){
  if(!src||!dest||src===dest)return
  if(groupedList())return familyMove(src,dest)
  const sort=state.sort,inAgenda=state.page===1
  const visible=pick(results(),state.tab)
  const ids=new Set(visible.map(a=>a.id))
  moveBeforeOrAfter(visible,src,dest)
  let i=0
  const accounts=data.accounts.map(a=>ids.has(a.id)?visible[i++]:a)
  commitBatch({...data,accounts},sort?'已保存为手动排序':'已调整顺序',false,()=>{
    if(inAgenda)agenda.sort=sort;else state.listSort=sort
  },()=>{state.sort=0})

}
function toggleNav(){
  document.body.classList.toggle(matchMedia('(max-width: 930px)').matches?'expanded':'collapsed')
}
function action(k,arg,el){
  if(committingBatch)return
  const a=get(arg),b=lookup(arg)
  if(!el.closest('#menu'))pop.hidePopover()
  switch(k){
    case 'preview-style':previewStyle();break
    case 'toggle-stops':{
      const expanded=el.getAttribute('aria-expanded')==='true'
      el.setAttribute('aria-expanded',String(!expanded))
      if(!expanded)$('#custom-colors').scrollIntoView({block:'nearest'})
      break
    }
    case 'cancel-style':dismiss();break
    case 'apply-style':appearance.endPreview(true);dismiss();break
    case 'nav':toggleNav();break
    case 'phone-categories':phoneApp?.categories();break
    case 'pick-group':dismiss();navigate(0,+arg);break
    case 'phone-tabs':phoneApp?.showTabs(el);break
    case 'home':navigate(0);break
    case 'page':navigate(+arg);break
    case 'category':navigate(0,+arg);break
    case 'categories':categoryForm();break
    case 'rename-category':categoryForm(+arg);break
    case 'remove-category':removeCategory(+arg);break
    case 'binding-view':
      dismiss();navigate(0);state.bind=arg;identities();content();break
    case 'bind':state.bind=arg===state.bind?'':arg;state.tab=0;identities();content();break
    case 'setting-mask':leaveSettings();reveal();break
    case 'mask':reveal();break
    case 'id-mask':toggleId();break
    case 'retry':start();break
    case 'tray':{
      const enabled=!notificationsOn
      nativeCall('tray',enabled?'1':'0').then(result=>{
        notificationsOn=enabled&&result===true
        if(notificationsOn)transmitReminders()
        const description=$('#settings-page [data-action=tray] small')
        if(description)description.textContent=notificationLabel()
        feedback(!enabled?'已关闭后台提醒':!notificationsOn?'请在系统设置中允许号屿发送通知':mobileDevice?'已开启系统通知':'已开启。可在托盘图标的菜单中彻底退出。')
      }).catch(e=>feedback(e.message))
      break
    }
    case 'filters':filterForm();break
    case 'unfilter':dismiss();agenda.period='';Object.assign(state,{bind:'',filter:-1,alertsOnly:false,flags:[]});identities();content();break
    case 'remove-filter':removeFilter(arg);break
    case 'sort':menu(el,(state.page===1?sorts:sorts.slice(0,4)).map((s,i)=>btn('set-sort',s,i===state.sort?'check':'',i,i===state.sort?'on':'')).join('')+
      (phoneApp&&innerWidth<375?btn('view',state.view?'列表视图':'网格视图',state.view?'list':'grid-2x2',state.view?0:1):''));break
    case 'set-sort':state.sort=+arg;content();break
    case 'reset':reset();draw();break
    case 'tab':case 'view':state[k]=+arg;if(k==='view')setPref('view',arg);content();break
    case 'close':dismiss();break
    case 'show-note':revealRowNote(a,el);break
    case 'quick-note':if(a)phoneApp?.editNote(a);break
    case 'fold-bindings':phoneApp?.toggleBindings(el);break
    case 'star':{
      const star=!a.star
      const inDetails=dialog.open
      const accounts=data.accounts.map(item=>item===a?{...a,star}:item)
      commitBatch({...data,accounts},inDetails?'':star?'已添加到我的收藏':'已取消收藏',false,false,()=>{
        if(!inDetails)return
        el.classList.toggle('starred',star)
        el.title=star?'取消收藏':'收藏'
        el.setAttribute('aria-label',el.title)
        pendingUndo=null
      },inDetails)
      break
    }
    case 'new-bind':bindingForm();break
    case 'binding-hub':bindingHub();break
    case 'organize-links':organizeLinks(arg);break
    case 'agenda-change':changeAgenda(arg);break
    case 'agenda-pick':pickPeriod(arg);break
    case 'agenda-fold':toggleAgenda();break
    case 'identity-menu':
      menu(el,btn('bind-add','关联应用','plus',arg)+(data.accounts.some(x=>x.links.includes(arg))?btn('organize-links','整理关联账号','repeat-2',arg):'')+(onDevice?btn('copy-bind','复制绑定信息','copy',arg):'')+btn('edit-bind','编辑绑定','pencil',arg)+btn('del-bind','删除绑定','trash-2',arg,'red'));break
    case 'edit-bind':bindingForm(b);break
    case 'del-bind':removeBinding(b);break
    case 'account-menu':case 'move':
      menu(el,btn('star',a.star?'取消收藏':'快捷收藏','star',arg,a.star?'starred':'')+
        btn('edit','账号详情','pencil',arg)+btn('relations','统一账号','link-2',arg)+btn('service','同应用账号','blocks',arg)+btn('select-records','多选账号','circle-check',arg)+
        (phoneApp?btn('quick-note',a.note?'编辑备注':'添加备注','book-open',arg):'')+
        (onDevice&&effectiveAccount(a).user?btn('copy-user','复制昵称','copy',arg):'')+
        (onDevice&&effectiveAccount(a).accountId?btn('copy-id','复制账号 ID','copy',arg):'')+
        (a.url?btn('open-url','打开已填网址','link',arg):'')+btn('same','添加同平台账号','plus',arg)+
        (state.sort===0?btn('up','上移一位','arrow-up',arg)+btn('down','下移一位','arrow-down',arg):'')+btn('delete','删除记录','trash-2',arg,'red'));break
    case 'up':case 'down':{
      if(groupedList()){familyMove(a.id,'',k==='up'?-1:1);break}
      const list=pick(results(),state.tab)
      const next=list[list.indexOf(a)+(k==='up'?-1:1)]
      if(next)reorder(a.id,next.id)
      else toast(k==='up'?'已是第一条':'已是最后一条')
      break
    }
    case 'date':editRenewal(a);break
    case 'calendar':exportCalendar(a);break
    case 'edit':{
      if(!dialog.classList.contains('renewal-editor')||!dialog.open){edit(a);break}
      const date=$('#editor [name=date]')
      if(date.reportValidity())edit(a,{date:date.value,remind:$('#editor [name=remindOn]').checked?+$('#editor [name=remind]').value:-1})
      break
    }
    case 'select-records':selectRecords(false,arg);break
    case 'recent':selectRecords(true);break
    case 'delete':if(a)moveToRecent([a]);break
    case 'undo':if(pendingUndo)pendingUndo();break
    case 'add':case 'bind-add':
      newBulk()
      if(b)bulk.links=[b.id]
      picker()
      break
    case 'same':
      newBulk({id:id(),name:a.name,c:a.c,url:a.url,avatar:a.avatar})
      bulk.links=[...a.links];confirmApps();break
    case 'from-catalog':newBulk(appSource(arg));picker();break
    case 'library-mode':state.library=arg;state.filter=-1;catalog();break
    case 'service':if(a)serviceDetails(a);break
    case 'service-add':if(a){
      newBulk({id:id(),name:a.name,c:a.c,url:a.url,avatar:a.avatar})
      bulk.links=[];confirmApps()
    }break
    case 'quick-add':newBulk(appSource(arg));confirmApps();break
    case 'search-all':{
      const query=state.q
      state.category=-1
      reset();state.q=query;draw()
      break
    }
    case 'custom':newBulk();customApp();break
    case 'pick-custom':customApp();break
    case 'library-category':state.filter=+arg;catalog();break
    case 'pick-category':
      bulk.cat=+arg
      $('#bulk-chips').querySelectorAll('button').forEach(button=>button.classList.toggle('active',button===el))
      pickList();break
    case 'toggle-app':{
      const x=appSource(arg)
      if(bulk.apps.has(arg))bulk.apps.delete(arg)
      else bulk.apps.set(arg,x)
      el.outerHTML=buttonApp(x,bulk.apps.has(arg))
      pickCount();break
    }
    case 'add-bind-bulk':bindingForm(null,arg);break
    case 'return-bind':if(bindReturn==='confirm')confirmApps();else picker();break
    case 'back':picker();break
    case 'confirm-apps':confirmApps();break
    case 'backup':backupPanel();break
    case 'health':healthPanel();break
    case 'switch-plan':bindingTree(arg);break
    case 'relation-map':relationMap();break
    case 'relation-contact':relationMap(arg);break
    case 'family-view':relationMap('',arg);break
    case 'relations':
      if(el.closest('#editor')?.dataset.modified)return feedback('请先保存当前修改，再管理账号关系。')
      if(a)manageRelations(a)
      break
    case 'relations-add':if(a){newBulk();bulk.mode='shared';bulk.provider=a.id;bulk.links=[];picker()}break
    case 'relations-attach':if(a)chooseRelations(a,true);break
    case 'relations-parent':if(a)chooseRelations(a,false);break
    case 'relations-leave':if(a)unlinkRelations(a,false);break
    case 'relations-split':if(a)unlinkRelations(a,true);break
    case 'group-list':setPref('group-relations',groupedList()?'0':'1');content();break
    case 'fold-family':
      if(foldedFamilies.has(arg))foldedFamilies.delete(arg);else foldedFamilies.add(arg)
      content();break
    case 'fold-all':
      if(foldedFamilies.size)foldedFamilies.clear()
      else for(const key of relations().children.keys())foldedFamilies.add(key)
      content();break
    case 'privacy-now':shieldScreen();break
    case 'privacy-settings':privacyPanel();break
    case 'restore-session':recoverSession();break
    case 'forget-session':recoveryPoint=null;healthPanel();break
    case 'audit-log':activityPanel();break
    case 'erase-log':setPref('events','[]');activityPanel();break
    case 'transfer':transferHome();break
    case 'settings':settings();break
    case 'iphone-help':phoneApp?.guide();break
    case 'iphone-retry':phoneApp?.check(true);break
    case 'iphone-save':phoneApp?.saveFile();break
    case 'copy-bind':copyRecord(b.value);break
    case 'copy-user':copyRecord(effectiveAccount(a).user);break
    case 'copy-id':copyRecord(effectiveAccount(a).accountId);break
    case 'open-url':openWebsite(a.url);break
    case 'calendar-all':exportAllReminders();break
    case 'alerts':reminders();break
    case 'export':exportJSON();break
    case 'import':$('#import-file').click();break
    case 'clear':ask('清空记录','将清空全部账号、绑定、自定义分类和最近删除。建议先导出备份。','确认清空',()=>verifyFor('清空全部记录',()=>replaceData(blankData())),true);break
    case 'sample':
      if(!data.accounts.length&&!data.bindings.length)ask('加载示例','添加 3 个虚构绑定和 32 个示例账号，已有分类会保留。可从数据管理清空记录。','加载示例',()=>replaceData({...data,...sample(),categories:data.categories}))
      break
  }
}
document.addEventListener('click',e=>{
  const el=e.target.closest('[data-action]')
  if(el){
    const inMenu=!!el.closest('#menu')
    if(inMenu)pop.hidePopover()
    action(el.dataset.action,el.dataset.arg,el)
    if(el.closest('#rail')&&el.dataset.action!=='nav')document.body.classList.remove('expanded')
  }else if(e.target===dialog){
    const r=dialog.getBoundingClientRect()
    if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)dismiss()
  }else if(e.target.closest('.account'))edit(get(e.target.closest('.account').dataset.id))
})
document.addEventListener('input',e=>{
  if(e.target.id==='query'){
    state.q=e.target.value
    content()
  }
})
document.addEventListener('keydown',e=>{
  if(dialog.open)return
  if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='k'){
    e.preventDefault();leaveSettings();$('#query').focus()
  }
  if(e.key==='Escape'){
    if(document.body.classList.contains('expanded'))document.body.classList.remove('expanded')
    else leaveSettings()
  }
})
// Let a short swipe scroll normally. Only claim a touch after the hold threshold.
let drag=null,skipClick=false
function prepareDrag(e,p,touch){
  if(drag)endDrag(false)
  skipClick=false
  const item=e.target.closest('.account')
  if(!item||e.target.closest('.actions,.family-toggle')||!p||dialog.open)return
  drag={item,touch,x:p.clientX,y:p.clientY,downX:p.clientX,downY:p.clientY,grip:!!e.target.closest('.handle')}
  drag.timer=setTimeout(beginDrag,touch?360:320)
}
function beginDrag(){
  const d=drag
  if(!d||d.ghost||!d.item.isConnected)return
  clearTimeout(d.timer)
  hideRowNote?.()
  pop.hidePopover()
  const box=d.item.getBoundingClientRect()
  d.offset=d.downY-box.top
  d.left=box.left;d.width=box.width;d.height=box.height
  d.bounds=phoneApp?.bounds()||{top:0,bottom:innerHeight}
  d.rows=panel.getElementsByClassName('account')
  d.ids=Array.from(d.rows,row=>row.dataset.id)
  d.index=d.ids.indexOf(d.item.dataset.id)
  d.ghost=document.createElement('div')
  d.ghost.className='records floating-row'+(state.view?' grid':'')
  d.ghost.setAttribute('aria-hidden','true')
  d.ghost.inert=true
  d.ghost.style.width=d.width+'px'
  d.ghost.append(d.item.cloneNode(true))
  document.body.append(d.ghost)
  d.item.classList.add('drop-slot')
  document.body.classList.add('dragging')
  skipClick=true
  positionDrag()
  d.frame=requestAnimationFrame(edgeScroll)
}
function positionDrag(){
  const d=drag
  const targetY=d.y-d.offset+d.height/2
  const top=Math.max(d.bounds.top,Math.min(d.bounds.bottom-d.height,d.y-d.offset))
  const left=state.view?d.left+d.x-d.downX:d.left
  d.ghost.style.transform=`translate3d(${left}px,${top}px,0)`
  const rows=d.rows
  if(!rows.length||!d.item.isConnected){endDrag(false);return}
  let best=Infinity,index=d.index
  // In a list only the two rows bracketing the dragged center can be closest.
  let low=0,high=rows.length-1
  if(!state.view){
    while(high-low>1){
      const mid=Math.floor((low+high)/2),r=rows[mid].getBoundingClientRect()
      if(r.top+r.height/2<targetY)low=mid
      else high=mid
    }
  }
  for(let i=low;i<=high;i++){
    const r=rows[i].getBoundingClientRect()
    const distance=Math.abs(targetY-r.top-r.height/2)+(state.view?Math.abs(left+d.width/2-r.left-r.width/2):0)
    if(distance<best){best=distance;index=i}
  }
  if(index!==d.index){
    if(index<d.index)rows[index].before(d.item)
    else rows[index].after(d.item)
    d.index=index
  }
}
function edgeScroll(time){
  const d=drag
  if(!d?.ghost)return
  const {top,bottom}=d.bounds
  const edge=Math.min(60,(bottom-top)/5)
  const move=d.y<top+edge?d.y-top-edge:d.y>bottom-edge?d.y-bottom+edge:0
  const elapsed=Math.min(32,time-(d.lastFrame??time))
  d.lastFrame=time
  if(move&&d.moved){
    const previous=scrollY
    window.scrollBy(0,Math.sign(move)*Math.max(1,Math.round(Math.min(1,Math.abs(move)/edge)*elapsed*.84)))
    if(scrollY!==previous)positionDrag()
  }
  if(d===drag)d.frame=requestAnimationFrame(edgeScroll)
}
function dragMove(e,p,touch){
  if(!drag||drag.touch!==touch||!p)return
  drag.x=p.clientX;drag.y=p.clientY
  const delta=Math.hypot(drag.x-drag.downX,drag.y-drag.downY)
  if(!drag.ghost&&delta>(touch?10:7)){
    if(!drag.grip){endDrag(false);return}
    beginDrag()
  }
  if(!drag?.ghost)return
  if(delta>4)drag.moved=true
  if(e.cancelable)e.preventDefault()
  positionDrag()
}
function endDrag(commit){
  const d=drag
  if(!d)return
  drag=null
  clearTimeout(d.timer)
  if(!d.ghost)return
  cancelAnimationFrame(d.frame)
  d.ghost.remove()
  document.body.classList.remove('dragging')
  d.item.classList.remove('drop-slot')
  if(!d.item.isConnected)return
  if(commit)reorder(d.item.dataset.id,d.ids[d.index])
  else content()
}
document.addEventListener('pointerdown',()=>skipClick=false,true)
panel.addEventListener('mousedown',e=>{if(e.button===0&&!e.sourceCapabilities?.firesTouchEvents)prepareDrag(e,e,false)})
window.addEventListener('mousemove',e=>dragMove(e,e,false))
window.addEventListener('mouseup',()=>{if(drag&&!drag.touch)endDrag(true)})
panel.addEventListener('touchstart',e=>{if(e.touches.length===1)prepareDrag(e,e.touches[0],true);else endDrag(false)},{passive:true})
panel.addEventListener('touchmove',e=>dragMove(e,e.touches[0],true),{passive:false})
window.addEventListener('touchend',e=>{
  if(!drag?.touch)return
  if(drag.ghost&&e.cancelable)e.preventDefault()
  endDrag(true)
},{passive:false})
window.addEventListener('touchcancel',()=>endDrag(false))
window.addEventListener('blur',()=>endDrag(false))
document.addEventListener('keydown',e=>{if(e.key==='Escape')endDrag(false)})
document.addEventListener('click',e=>{
  if(skipClick&&e.detail){e.preventDefault();e.stopImmediatePropagation();skipClick=false}
},true)
panel.addEventListener('dragstart',e=>e.preventDefault())
panel.addEventListener('contextmenu',e=>{if(drag||e.target.closest('.account'))e.preventDefault()})
dialog.addEventListener('close',()=>{
  if(dialog.open)return
  appearance.endPreview()
  if(dialog.classList.contains('style-preview'))restoreSettings()
  dialog.innerHTML=''
  bulk=null
})
dialog.addEventListener('cancel',e=>{if(committingBatch)e.preventDefault()})
function closeDisplacedMenu(){
  if(!menuViewport)return
  // A scroll event queued before the click can arrive after the menu opens.
  if([scrollX,scrollY,innerWidth,innerHeight].some((v,i)=>v!==menuViewport[i])){
    menuViewport=null
    pop.hidePopover()
  }
}
window.addEventListener('resize',closeDisplacedMenu)
window.addEventListener('scroll',closeDisplacedMenu)
let day=deltaDate(0)
function refreshDay(){
  if(!document.hidden&&!dialog.open&&!committingBatch&&pruneRecent())draw()
  if(day!==deltaDate(0)){day=deltaDate(0);draw();transmitReminders()}
}
setInterval(refreshDay,60000)
document.addEventListener('visibilitychange',refreshDay)
// DEVICE_EXTENSIONS
// PHONE_START
start()

