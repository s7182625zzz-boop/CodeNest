// The Python package sets this constant. Standalone browser pages have no native access.
const platform='web'
const isAndroid=platform==='android'
const isIOS=platform==='ios'
const mobileDevice=isAndroid||isIOS
const onDevice=platform==='windows'||mobileDevice
const nativeCall=(()=>{
  if(isIOS)return async(action,value='')=>{
    try{return await window.webkit.messageHandlers.island.postMessage({action,value})}
    catch(error){throw Error(error?.message||'操作未完成，请重试')}
  }
  let next=0
  const pending=new Map()
  const receive=result=>{
    const task=pending.get(result.id)
    if(!task)return
    pending.delete(result.id)
    clearTimeout(task.timeout)
    if(result.error)task.reject(new Error(result.error))
    else task.resolve(result.value)
  }
  if(isAndroid)window.addEventListener('message',e=>{
    if((e.source&&e.source!==window)||typeof e.data!=='string')return
    try{receive(JSON.parse(e.data))}catch{}
  })
  else if(onDevice)window.chrome.webview.addEventListener('message',e=>receive(e.data))
  return (action,value='')=>new Promise((resolve,reject)=>{
    const id=++next
    const timeout=setTimeout(()=>receive({id,error:'操作超时，请重试'}),120000)
    pending.set(id,{resolve,reject,timeout})
    const message=JSON.stringify({id,action,value})
    try{
      if(isAndroid)window.Haoyu.postMessage(message)
      else if(onDevice)window.chrome.webview.postMessage(message)
      else throw Error()
    }catch{receive({id,error:'系统服务不可用'})}
  })
})()
if(isAndroid){
  const updateBars=()=>nativeCall('appearance',document.querySelector('meta[name="theme-color"]').content).catch(()=>{})
  window.addEventListener('haoyu-appearance',updateBars)
  updateBars()
}
const prefValue=(key,defaultValue)=>{
  try{return localStorage.getItem('bindly-'+key)??defaultValue}catch{return defaultValue}
}
function setPref(key,value){
  try{localStorage.setItem('bindly-'+key,value)}catch{}
}
function userLabel(a,field='user',mask=field==='accountId'?state.idHidden:state.mask){
  const value=a[field]||''
  if(value&&field==='accountId'&&(onDevice?mask:state.idHidden))return '••••••'
  if(!value||!onDevice||!mask)return value
  const chars=Array.from(value)
  return (chars.length>2?chars[0]:'')+'•••'+(chars.length>3?chars.at(-1):'')
}
let idTimer
function idEye(action='id-mask'){
  const label=state.idHidden?'显示账号 ID':'隐藏账号 ID'
  return `<button type="button" ${act(action)} class="iconbtn id-eye" title="${label}" aria-label="${label}">${icon(state.idHidden?'eye-off':'eye',17)}</button>`
}
function setIdHidden(hidden){
  clearTimeout(idTimer)
  if(drag?.ghost)endDrag(false)
  state.idHidden=hidden
  if(!onDevice)setPref('hide-id',hidden?'1':'0')
  if(hidden&&state.q.trim()&&data.accounts.some(a=>a.accountId&&searchText(state.q).includes(searchText(a.accountId)))){
    state.q=''
    $('#query').value=''
  }
  content()
  if(onDevice&&!hidden){
    idTimer=setTimeout(()=>setIdHidden(true),30000)
    feedback('已显示账号 ID，30 秒后重新遮挡')
  }
}
function toggleId(){
  if(!state.idHidden)return setIdHidden(true)
  verifyFor('显示账号 ID 30 秒',()=>{
    if(!document.hidden)setIdHidden(false)
  })
}
async function verifyFor(action,fn){
  if(!onDevice){fn();return}
  const previous=dialog.open?$('#editor'):null
  try{
    const verified=await nativeCall('verify',action)
    if(verified===true&&previous===(dialog.open?$('#editor'):null))fn()
  }catch(e){feedback(e.message)}
}
function feedback(message){
  if(!dialog.open){toast(message);return}
  let info=$('#device-message')
  if(!info){
    info=document.createElement('p')
    info.id='device-message'
    info.setAttribute('role','status')
    $('.dialog-head').after(info)
  }
  info.textContent=message
}
async function copyRecord(value){
  if(!onDevice||!value)return
  try{
    await nativeCall('copy',value)
    feedback(isAndroid?'已复制，30 秒后尝试清除本次复制':'已复制，30 秒后清除这次复制的内容')
  }catch(e){feedback(e.message)}
}
let notificationsOn=false
function transmitReminders(){
  if(!onDevice||readOnly||!notificationsOn)return
  nativeCall('alerts').catch(e=>feedback(e.message))
}
async function start(){
  let raw
  readOnly=false
  $('#warning').hidden=true
  try{
    raw=onDevice?await nativeCall('load'):localStorage.getItem(KEY)
    data=raw==null||raw===''?blankData():readLocal(raw)
    lastSaved=raw
  }catch(error){
    const warning=$('#warning')
    warning.textContent=onDevice?'无法读取本机数据。为保护原文件，已停止写入。请检查系统登录账户或重试。':
      '本地记录无法读取，原记录未改动。请检查浏览器存储权限或在另一个浏览器恢复 JSON 备份。'
    warning.hidden=false
    readOnly=true
    data=blankData()
  }
  if(readOnly){
    $('#content').innerHTML=empty('无法打开本地记录','retry','重新打开')
    return
  }
  if(onDevice){
    try{notificationsOn=await nativeCall('tray-state')===true}catch{}
    try{reminderTime=await nativeCall('reminder-time')}catch{}
  }
  $('#warning').hidden=true
  pruneRecent()
  draw()
  transmitReminders()
  if(isAndroid)nativeCall('ready').catch(()=>{})
}
let privacyTimer
function backgroundMask(){
  if(typeof hideTransferCode==='function')hideTransferCode()
  if(!onDevice)return
  hideRowNote?.()
  dialog.querySelector('#show-comparison')?.dispatchEvent(new Event('protect'))
  dialog.querySelector('#selection-privacy')?.dispatchEvent(new Event('protect'))
  dialog.querySelector('#service-privacy')?.dispatchEvent(new Event('protect'))
  if(!state.idHidden)setIdHidden(true)
  if(!state.mask)conceal()
  for(const input of dialog.querySelectorAll('.protected-field :is(input,textarea):not([readonly])'))input.dispatchEvent(new Event('protect'))
}
document.addEventListener('visibilitychange',()=>{if(document.hidden)backgroundMask()})
if(onDevice){
  for(const type of ['copy','cut'])document.addEventListener(type,event=>{
    const field=event.target.closest('.protected-field :is(input,textarea)')
    if(!field)return
    event.preventDefault()
    if(!field.readOnly)copyRecord(field.value.slice(field.selectionStart,field.selectionEnd))
  })
}
function conceal(){
  clearTimeout(privacyTimer)
  if(drag?.ghost)endDrag(false)
  state.mask=true
  const maskLabel=$('#settings-page [data-action=setting-mask] small')
  if(maskLabel)maskLabel.textContent='验证身份后显示 30 秒'
  state.q=''
  draw()
}
function reveal(){
  if(!state.mask){conceal();return}
  verifyFor('显示昵称、备注和绑定信息',()=>{
    state.mask=false
    identities();content()
    if(onDevice){
      privacyTimer=setTimeout(conceal,30000)
      feedback('已显示，30 秒后重新遮挡')
    }
  })
}
function protectField(field,value,title){
  if(!onDevice||!value)return
  const control=$('#editor [name="'+field+'"]')
  const {placeholder,required}=control
  control.value=''
  control.placeholder='验证后查看或修改'
  control.readOnly=true
  control.required=false
  const group=document.createElement('span')
  group.className='protected-field'
  control.replaceWith(group)
  group.append(control)
  const unlock=document.createElement('button')
  unlock.type='button'
  unlock.className='iconbtn'
  unlock.setAttribute('aria-label','验证后查看'+title)
  unlock.title=unlock.getAttribute('aria-label')
  unlock.innerHTML=icon('lock-keyhole',17)
  group.append(unlock)
  let draft=value,expiry
  control.addEventListener('protect',()=>{
    if(control.readOnly)return
    clearTimeout(expiry)
    draft=control.value
    control.value=''
    control.readOnly=true
    control.required=false
    control.placeholder=draft===value?'验证后查看或修改':'已遮挡，保存将提交修改'
    group.append(unlock)
  })
  control.readDraft=()=>draft.trim()
  const schedule=()=>{
    clearTimeout(expiry)
    expiry=setTimeout(()=>control.dispatchEvent(new Event('protect')),30000)
  }
  control.addEventListener('input',schedule)
  unlock.onclick=()=>verifyFor('查看和修改'+title,()=>{
    if(!group.isConnected)return
    control.readOnly=false
    control.value=draft
    control.placeholder=placeholder
    control.required=required
    unlock.remove()
    control.focus()
    schedule()
  })
}
function fieldValue(form,field,original){
  const control=$('#editor [name="'+field+'"]')
  return control.readOnly?(control.readDraft?.()??original):form.get(field).trim()
}
function joinCalendar(list){
  const events=list.map(a=>calendarEvent(a).split('\r\n').slice(3,-2).join('\r\n'))
  return ['BEGIN:VCALENDAR','VERSION:2.0','PRODID:-//Bindly//Renewal//ZH',...events,'END:VCALENDAR',''].join('\r\n')
}
function exportAllReminders(){
  const list=data.accounts.filter(a=>a.remind>=0&&hasDate(a)&&days(a.date)>=0)
  if(!list.length){feedback('还没有待提醒的日期');return}
  download(joinCalendar(list),'text/calendar;charset=utf-8','号屿-全部续费提醒.ics')
}
function openWebsite(url){
  const href=safeWebsite(url)
  if(!href)return
  ask('打开外部网站','将打开你填写的网址 '+href+'。请核对域名，在官方渠道自行续费。','继续打开',()=>{
    dismiss()
    if(onDevice)nativeCall('external',href).catch(e=>feedback(e.message))
    else window.open(href,'_blank','noopener,noreferrer')
  })
}
function firstUse(){
  hero.hidden=false
  hero.innerHTML=`<div class="welcome scene0">
    <h2>从一个账号开始</h2>
    <p>记录用哪个手机号或邮箱登录，<br>也可以先添加账号，稍后再绑定。</p>
    ${btn('new-bind','添加手机号或邮箱','plus','','secondary')}
  </div>`
  panel.innerHTML=`<div class="get-started"><h2>开始使用</h2>
  ${recentItems().length?recentEntry():''}
  ${pref('repeat-2','transfer','换机迁移','导入加密文件，先预览再合并')}
  ${pref('layout-grid','add','添加账号','从 '+apps.length+' 个应用中多选，或自定义添加')}
  ${pref('upload','import','导入已有备份','选择号屿导出的 JSON 文件')}
  ${pref('book-open','sample','先看示例','用 32 条记录体验绑定、排序和提醒')}</div>`
  phoneApp?.welcome()
}

