// Optional placeholders are explicit. Never save a blank row by accident.
const needsIdentity=a=>!(a.parentId||a.user||a.accountId||a.links.length||a.note||a.date)
function confirmPlaceholder(count){
  if($('#record-placeholder')?.checked)return true
  let prompt=$('#placeholder-note')
  if(!prompt){
    prompt=document.createElement('label')
    prompt.id='placeholder-note'
    prompt.className='checkline'
    prompt.innerHTML='<input id="record-placeholder" type="checkbox"><span></span>'
    $('#editor .dialog-body').append(prompt)
  }
  prompt.lastChild.textContent=count+' 条未填写账号信息。确认仅记录应用，稍后补充'
  prompt.scrollIntoView({block:'nearest'})
  prompt.firstChild.focus()
  return false
}
function exportable(){
  try{
    const text=backup(data)
    validate(JSON.parse(text))
    if(new Blob([text]).size>16000000)throw Error()
    return text
  }catch{
    feedback('无法生成可恢复的备份，请检查记录并将图片和数据总量降到 16 MB 以内。')
    return null
  }
}

// Restore points stay in this app instance, never in browser preferences.
let recoveryPoint=null
const timeLabel=ms=>new Date(ms).toLocaleString('zh-CN',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit',hour12:false})
function commitImport(next,label){
  try{relationOrder(next.accounts)}catch(e){feedback(e.message+'。请调整冲突选择或取消导入。');return false}
  const previous=data
  return commitBatch(next,label+' · 核对通过，共 '+next.accounts.length+' 个账号',true,true,()=>{
    recoveryPoint={previous,time:Date.now()}
  },false,true)
}
function recoverSession(){
  const snapshot=recoveryPoint
  if(!snapshot)return
  ask('恢复到上次导入前','将恢复当时的 '+snapshot.previous.accounts.length+' 个账号。此后在本机的更改会被替换，建议先导出。','恢复记录',()=>
    verifyFor('恢复导入前的本机记录',()=>{
      if(snapshot===recoveryPoint)commitBatch(snapshot.previous,'已恢复导入前的记录',true,true,()=>{recoveryPoint=null},false,true)
    }),true)
}
function backupMarked(raw){
  setPref('backed-up',String(Date.now()))
  if(raw===backup(data))setPref('edits','0')
}
const editCount=()=>Math.max(0,Number(prefValue('edits',0))||0)
const activityTypes=['新增账号','移除账号','修改昵称','修改账号 ID','调整关联','修改到期时间','调整备注','修改收藏','更新分类','更改绑定','调整顺序','导入或恢复','更新账号','最近删除']
function recentActivity(){
  try{
    const events=JSON.parse(prefValue('events','[]'))
    return events.filter(v=>Array.isArray(v)&&Number.isSafeInteger(v[0])&&Date.now()-v[0]<30*86400000&&Array.isArray(v[1])&&v[1].every(i=>Number.isInteger(i)&&activityTypes[i])).slice(0,80)
  }catch{return []}
}
function recordLocalChange(prev,next,imported){
  trimFlags(next)
  if(next===recoveryPoint?.previous)recoveryPoint=null
  if(!next.accounts.length&&!next.bindings.length&&!next.categories.length&&!next.recent?.length&&!imported)return
  setPref('edits',String(editCount()+1))
  if(prev.recent?.some(item=>!next.recent?.includes(item))&&!imported)recoveryPoint=null
  if(prefValue('activity','0')!=='1')return
  const types=new Set()
  if(imported)types.add(11)
  else{
    const before=new Map(prev.accounts.map((a,i)=>[a.id,{a,i}]))
    next.accounts.forEach((a,i)=>{
      const prior=before.get(a.id)
      if(!prior){types.add(0);return}
      before.delete(a.id)
      if(prior.i!==i&&prev.accounts.length===next.accounts.length)types.add(10)
      if(a===prior.a)return
      if(a.parentId!==prior.a.parentId||a.relation!==prior.a.relation)types.add(9)
      for(const [field,n] of [['user',2],['accountId',3],['date',5],['remind',5],['note',6],['star',7],['c',8],['name',12],['avatar',12],['url',12]]){
        if((a[field]??'')!==(prior.a[field]??''))types.add(n)
      }
      if(!sameLinks(a.links,prior.a.links))types.add(4)
    })
    if(before.size)types.add(1)
    if(next.categories!==prev.categories&&JSON.stringify(next.categories)!==JSON.stringify(prev.categories))types.add(8)
    if(next.bindings!==prev.bindings&&JSON.stringify(next.bindings)!==JSON.stringify(prev.bindings))types.add(9)
  }
  if(!types.size)types.add(13)
  setPref('events',JSON.stringify([[Date.now(),[...types]],...recentActivity()].slice(0,80)))
}
function forgetCare(){
  for(const key of ['events','backed-up','edits','switch-plan'])try{localStorage.removeItem('bindly-'+key)}catch{}
}
document.documentElement.dataset.density=prefValue('density','normal')
let curtain=null
function shieldScreen(){
  if(curtain?.open)return
  pop.hidePopover()
  if(drag)endDrag(false)
  if(!curtain){
    curtain=document.createElement('dialog')
    curtain.id='privacy-screen'
    curtain.setAttribute('aria-label','隐私遮挡')
    curtain.innerHTML=`<section>${icon('shield-check',46)}<h2>号屿</h2><p>内容已遮挡</p><button type="button" class="primary">${onDevice?'验证后继续':'继续使用'}</button><p role="status"></p></section>`
    document.body.append(curtain)
    curtain.oncancel=e=>e.preventDefault()
    const button=curtain.querySelector('button')
    button.onclick=async()=>{
      button.disabled=true
      try{
        if(!onDevice||await nativeCall('verify','继续查看号屿')===true){
          curtain.querySelector('[role=status]').textContent=''
          curtain.close()
        }
      }catch{curtain.querySelector('[role=status]').textContent='验证未完成，请重试'}
      finally{button.disabled=false}
    }
  }
  curtain.showModal()
}
function privacyPanel(){
  show('隐私遮挡',`<section class="care">
    <div class="care-hero">${icon('eye-off',28)}<div><strong>临时遮住整个页面</strong><p>昵称、备注、绑定、头像和编辑中的内容都会隐藏。</p></div></div>
    <label class="option-line"><input type="checkbox" id="auto-shade" ${prefValue('auto-shade','0')==='1'?'checked':''}>切到后台或重新打开时自动遮挡</label>
    <p class="care-note">${onDevice?'继续使用需要系统验证。':'网页只能遮挡画面，点击即可继续，不提供系统身份验证。'}桌面可按 Shift + Esc。无法保证系统生成的每张后台缩略图都被遮挡。</p>
    </section>`,cancel()+btn('privacy-now','立即遮挡','eye-off','','primary'))
  $('#auto-shade').onchange=e=>setPref('auto-shade',e.target.checked?'1':'0')
}
document.addEventListener('keydown',e=>{
  if(e.shiftKey&&e.key==='Escape'){e.preventDefault();e.stopImmediatePropagation();shieldScreen()}
},true)
document.addEventListener('visibilitychange',()=>{
  if(document.hidden&&prefValue('auto-shade','0')==='1')shieldScreen()
})
if(prefValue('auto-shade','0')==='1')shieldScreen()
const switchTypes=['待处理','已换绑','已注销','无需更换']
function switchFlags(){
  try{
    const values=JSON.parse(prefValue('switch-plan','[]'))
    return new Map(values.filter(e=>Array.isArray(e)&&typeof e[0]==='string'&&[1,2,3].includes(e[1])))
  }catch{return new Map()}
}
function switchKey(contact,account){return contact.id+':'+account.id}
function trimFlags(next){
  const flags=switchFlags()
  if(!flags.size)return
  const valid=new Set(next.accounts.flatMap(a=>a.links.map(b=>b+':'+a.id)))
  setPref('switch-plan',JSON.stringify([...flags].filter(([k])=>valid.has(k))))
}
function bindingTree(key=''){
  if(!data.bindings.length){
    show('绑定关系与换号',empty('先添加一个手机号或邮箱，即可查看关联路径。'),cancel()+btn('new-bind','添加绑定','plus','','primary'))
    return
  }
  const contact=lookup(key)||data.bindings[0],flags=switchFlags()
  const rows=data.accounts.filter(a=>a.links.includes(contact.id))
  const identity=a=>identityLine(a,onDevice||state.mask)
  show('绑定关系与换号',`<section class="care">
    <label class="field">查看绑定<select id="tree-source">${data.bindings.map(b=>option(b.id,b.label+' · '+privateContact(b),b===contact)).join('')}</select></label>
    <div class="care-hero">${icon(phone(contact),28)}<div><strong>${esc(contact.label)} · ${rows.length} 个账号</strong><p id="switch-stat" aria-live="polite"></p></div></div>
    ${btn('relation-contact','查看账号关系图','link-2',contact.id,'relationship-entry')}
    <p class="care-note">下方只列直接绑定。共用账号和第三方登录请查看关系图。请先到官方平台处理，再在本机标记进度。</p>
    <div class="rel-tree">${rows.map((a,i)=>`<article>
      <div class="tree-main">${art(a,34)}<button type="button" ${act('edit',a.id)}><b>${esc(a.name)}</b><small>${esc(identity(a))}</small></button>
      <select data-progress="${i}" aria-label="${esc(a.name)}的换绑进度">${switchTypes.map((v,n)=>option(n,v,(flags.get(switchKey(contact,a))||0)===n)).join('')}</select></div>
      <div class="tree-extra">${a.links.filter(k=>k!==contact.id).map(k=>btn('switch-plan',esc(lookup(k).label),phone(lookup(k)),k,'link-btn')).join('')}
      ${a.url?btn('open-url','打开已填网址','link',a.id,'link-btn'):''}</div>
      </article>`).join('')||'<p class="care-note">此绑定下暂无账号。</p>'}</div>
    </section>`,btn('binding-hub','我的绑定','','','secondary')+(rows.length?btn('organize-links','整理关联账号','link-2',contact.id,'primary'):btn('close','完成','','','primary')))
  $('#tree-source').onchange=e=>bindingTree(e.target.value)
  function refresh(){
    const counts=switchTypes.map((_,i)=>rows.filter(a=>(flags.get(switchKey(contact,a))||0)===i).length)
    $('#switch-stat').textContent=counts.map((n,i)=>switchTypes[i]+' '+n).join(' · ')
  }
  refresh()
  for(const select of dialog.querySelectorAll('[data-progress]'))select.onchange=()=>{
    const id=switchKey(contact,rows[+select.dataset.progress]),prior=flags.get(id)||0
    const next=+select.value
    if(next)flags.set(id,next);else flags.delete(id)
    const serialized=JSON.stringify([...flags])
    setPref('switch-plan',serialized)
    if(prefValue('switch-plan','')!==serialized){
      if(prior)flags.set(id,prior);else flags.delete(id)
      select.value=String(prior)
      feedback('进度未保存，请检查本机可用空间。')
    }
    refresh()
  }
}
function activityPanel(){
  const list=recentActivity()
  show('变更历史',`<label class="option-line"><input type="checkbox" id="remember-events" ${prefValue('activity','0')==='1'?'checked':''}>仅在本机记录操作</label>
    <p class="care-note">保留最近 30 天内的 80 次操作。只记时间和变动类型，不记录账号、号码或备注原文。关闭即清空。</p>
    <div class="care-list">${list.map(([t,types])=>`<div><span>${types.map(i=>activityTypes[i]).join('、')}</span><small>${timeLabel(t)}</small></div>`).join('')||'<p>还没有变更记录</p>'}</div>`,
    (list.length?btn('erase-log','清空历史','trash-2','','secondary'):'')+btn('close','完成','','','primary'))
  $('#remember-events').onchange=e=>{
    setPref('activity',e.target.checked?'1':'0')
    if(!e.target.checked)setPref('events','[]')
    activityPanel()
  }
}
function backupDue(){
  const t=Number(prefValue('backed-up',0)),days=Number(prefValue('cadence','7'))
  return days>0&&data.accounts.length>0&&(!t||editCount()>0&&Date.now()-t>=days*86400000)
}
async function healthPanel(){
  const when=Number(prefValue('backed-up',0)),n=editCount()
  const line=(k,v)=>`<div><span>${k}</span><b>${esc(v)}</b></div>`
  let bytes=0,valid=false
  try{
    const raw=localText(data)
    bytes=new Blob([raw]).size
    valid=!readOnly&&$('#warning').hidden&&readLocal(raw).accounts.length===data.accounts.length
  }catch{}
  const storage=onDevice?'本机加密':'浏览器本地明文'
  const interval=Number(prefValue('cadence','7'))
  show('数据安全',`<section class="care">
    <div class="care-hero">${icon(valid?'shield-check':'triangle-alert',30)}<div><strong>${valid?'记录格式正常':'请检查本机数据'}</strong>
      <p>${data.accounts.length} 个账号 · ${data.bindings.length} 个绑定 · ${storage}</p></div></div>
    <div class="care-list">
    ${line('记录大小',bytes<1000000?Math.ceil(bytes/1000)+' KB':(bytes/1000000).toFixed(2)+' MB')}
    ${!onDevice?'<div><span>持久化存储</span><b id="persistence">正在检查</b></div>':''}
    ${line('离线程序',phoneApp?.offlineStatus?.().replace('点此检查或重新保存','请到更新与备份检查')||(onDevice?'随应用安装':'保存在本地文件'))}
    ${line(onDevice?'上次导出':'上次发起导出',when?timeLabel(when):'暂无记录')}
    ${line('此后修改',n+' 次')}
    <label>备份提醒<select id="cadence">${[0,7,14,30].map(d=>option(d,d?d+' 天':'关闭',d===interval)).join('')}</select></label>
    </div>
    <p class="care-note">${backupDue()?'建议现在备份。':''}有修改时在设置中提醒。${onDevice?'':'请自行确认文件已落盘。浏览器可能清理本地数据。'}单份上限 16 MB，设备实际可用空间可能更小。</p>
    ${phoneApp?.offlineStatus?pref('smartphone','iphone-help','更新与备份','检查并重新保存离线文件'):''}
    ${pref('lock-keyhole','transfer','加密备份与换机','加密文件和迁移码请分开保管')}
    ${pref('clock-3','audit-log','变更历史',prefValue('activity','0')==='1'?'已开启 · 本机保留 30 天':'已关闭')}
    ${recoveryPoint?pref('archive-restore','restore-session','恢复到上次导入前',timeLabel(recoveryPoint.time)+' · 仅本次打开有效')+btn('forget-session','删除恢复点','trash-2','','link-btn'):'<p class="care-note">导入时自动保留一个恢复点，仅本次打开有效。</p>'}
    </section>`,btn('close','完成','','','primary'))
  $('#cadence').onchange=e=>{setPref('cadence',e.target.value);healthPanel()}
  const node=$('#persistence')
  if(!node)return
  try{
    const persistent=await navigator.storage.persisted()
    node.textContent=persistent?'已获得':'未获得，请定期备份'
  }catch{node.textContent='浏览器不支持查询'}
}
