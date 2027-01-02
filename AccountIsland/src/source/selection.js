// Only the local vault contains the recovery list. backup() always writes v3
// active records, including when making a transfer or using the iPhone share sheet.
const retentionMs=30*86400000
const recentItems=(records=data,now=Date.now())=>(records.recent||[]).filter(e=>e.when>now-retentionMs)
function checkRecent(active,recent){
  if(!Array.isArray(recent))throw Error('最近删除格式不正确')
  const accounts=recent.map((entry,i)=>{
    if(Object.keys(entry).length!==3||!Number.isSafeInteger(entry.when)||entry.when<0||
      !Number.isSafeInteger(entry.position)||entry.position<0||typeof entry.account?.id!=='string'||
      !/^[A-Za-z0-9_-]{1,50}$/.test(entry.account.id))throw Error('删除记录不完整')
    // The same backup may have been imported and deleted more than once.
    return {...entry.account,id:'d'+i}
  })
  validate({...active,accounts},true)
}
function readLocal(raw){
  const parsed=JSON.parse(raw)
  if(!Object.hasOwn(parsed,'recent'))return validate(parsed)
  const {recent,...active}=parsed
  if(active.version!==3)throw Error('本地版本不正确')
  validate(active)
  checkRecent(active,recent)
  return parsed
}
function localText(records){
  const {recent,...active}=records
  const text=backup(validate(active))
  if(!recent?.length)return text
  checkRecent(active,recent)
  const retained=recentItems(records)
  return retained.length?JSON.stringify({...JSON.parse(text),recent:retained}):text
}
function pruneRecent(){
  if(!data.recent?.length||readOnly||!$('#warning').hidden)return false
  const retained=recentItems()
  if(retained.length===data.recent.length)return false
  if(retained.length)data.recent=retained
  else delete data.recent
  save()
  return true
}
function recentSummary(){
  const n=recentItems().length
  return (n?n+' 条记录 · ':'')+'本机保留 30 天，不导出、不提醒'
}
const recentEntry=()=>pref('archive-restore','recent','最近删除',recentSummary())
function updateRecentCount(){
  for(const item of document.querySelectorAll('[data-action=recent] small'))item.textContent=recentSummary()
}
function moveToRecent(accounts,confirmed=false){
  const warning=removalImpact(accounts)
  if(warning&&!confirmed)return ask('删除关联账号',warning,'确认删除',()=>moveToRecent(accounts,true),true)
  const remove=new Set(accounts),when=Date.now(),remaining=[],entries=[]
  const ids=new Set(accounts.map(a=>a.id))
  data.accounts.forEach((account,position)=>{
    if(remove.has(account))entries.push({account,position,when})
    else remaining.push(ids.has(account.parentId)?detachAccount(account,true):account)
  })
  if(!entries.length)return
  const next={...data,accounts:remaining,recent:entries.concat(recentItems())}
  return commitBatch(next,'已移至最近删除 · '+entries.length+' 个账号')
}
function restorePlan(entries){
  const keys=new Set(data.accounts.map(accountKey))
  const ids=new Set(data.accounts.map(a=>a.id))
  const accepted=new Set(),accounts=data.accounts.slice(),restored=new Map(),copies=[]
  // Replay deletion batches newest first. Within a batch, insert in original order.
  for(const entry of entries){
    if(entry.when<=Date.now()-retentionMs)continue
    const key=accountKey(entry.account)
    if(keys.has(key))continue
    const a={...entry.account}
    while(ids.has(a.id))a.id=id()
    ids.add(a.id)
    restored.set(entry.when+':'+entry.account.id,a.id)
    copies.push([entry,a])
    keys.add(key)
    accounts.splice(entry.position,0,a)
    accepted.add(entry)
  }
  for(const [entry,a] of copies){
    if(!a.parentId)continue
    const parent=restored.get(entry.when+':'+a.parentId)||a.parentId
    if(ids.has(parent)&&parent!==a.id)a.parentId=parent
    else{delete a.parentId;delete a.relation}
  }
  try{relationOrder(accounts)}catch{
    for(const [,a] of copies){delete a.parentId;delete a.relation}
  }
  return {count:accepted.size,next:{...data,accounts,recent:recentItems().filter(e=>!accepted.has(e))}}
}

// Selection is scoped to the list the user was looking at. Search and
// "only selected" narrow that snapshot without silently changing the selection.
function selectRecords(deleted=false,initial=''){
  const items=deleted?recentItems():pick(results(),state.tab).map(account=>({account}))
  if(!items.length){
    show(deleted?'最近删除':'多选账号',empty(deleted?'最近 30 天没有删除的账号':'当前没有可选账号'),btn('close','完成','','','primary'))
    dialog.classList.add('organizer')
    return
  }
  const chosen=new Set(items.filter(e=>!deleted&&e.account.id===initial))
  let query='',only=false,scroll=0
  const keys=new Map(data.bindings.map(b=>[b.id,b]))
  function render(){
    let mask=onDevice,expiry
    const tools=deleted?
      btn('recover','恢复','archive-restore')+btn('purge','永久删除','trash-2','','red'):
      btn('categorize','移至分类','folder-open')+btn('favorite','收藏','star')+btn('remove','删除','trash-2','','red')
    show(deleted?'最近删除':'多选账号','<div id="selection-list"></div>',tools)
    dialog.classList.add('organizer','selection-sheet')
    if(items.length<=5)dialog.classList.add('compact-selection')
    $('.dialog-body').insertAdjacentHTML('beforebegin',`<div class="selection-head">
      ${deleted?'<p>保留 30 天。已删除的账号不会提醒或导出。</p>':''}
      <div class="selection-search"><label class="batch-search">${icon('search',17)}<input type="search" id="selection-find"
        autocomplete="off" spellcheck="false" autocorrect="off" value="${esc(query)}" placeholder="搜索${deleted?'已删除的账号':'当前列表'}" aria-label="搜索可选账号"></label>
        ${onDevice?'<button type="button" id="selection-privacy" aria-label="验证后显示昵称和账号 ID" aria-pressed="false">'+icon('eye-off',19)+'</button>':''}</div>
      <div class="selection-controls">
        <button type="button" id="selection-only" aria-pressed="${only}"></button>
        <span id="selection-count" role="status"></span>
        <button type="button" id="selection-all">全选</button>
      </div></div>`)
    const list=$('#selection-list'),all=$('#selection-all'),filter=$('#selection-only'),body=$('.dialog-body')
    const buttons=[...dialog.querySelectorAll('.foot button')]
    const favorite=buttons.find(b=>b.dataset.action==='favorite')
    const lock=$('#selection-privacy'),find=$('#selection-find')
    let shown=[]
    function update(){
      const count=chosen.size
      filter.textContent='已选 '+count+ (only?' · 返回':'')
      filter.disabled=!count&&!only
      filter.setAttribute('aria-pressed',String(only))
      $('#selection-count').textContent='当前 '+shown.length+' 项'
      all.disabled=!shown.length
      all.textContent=shown.length&&shown.every(i=>chosen.has(items[i]))?'取消全选':'全选'
      for(const button of buttons)button.disabled=!count
      if(favorite)favorite.lastChild.textContent=count&&[...chosen].every(item=>item.account.star)?'取消收藏':'收藏'
    }
    function search(){
      shown=[]
      items.forEach((entry,i)=>{
        if(only&&!chosen.has(entry))return
        const a=entry.account
        if(!query||matches(query,a,userLabel(a,'user',mask),userLabel(a,'accountId',mask),mask?'':a.note,a.date,
          ...a.links.flatMap(key=>{
            const b=keys.get(key)
            return [b.label,mask?privateContact(b):b.value]
          })))shown.push(i)
      })
      list.innerHTML=shown.map(i=>{
        const entry=items[i],a=entry.account
        const remaining=Math.max(1,Math.ceil((entry.when+retentionMs-Date.now())/86400000))
        return `<label class="selection-row">
          <input type="checkbox" value="${i}" ${chosen.has(entry)?'checked':''}>
          <i class="tick">${icon('check',15)}</i>${art(a,39)}
          <span class="selection-name"><b>${esc(a.name)}${a.star?icon('star',13):''}</b><small>${esc(identityLine(a,mask))}</small></span>
          <span class="selection-meta">${deleted?'剩 '+remaining+' 天':esc(groups[a.c][0])}</span>
        </label>`
      }).join('')||empty('没有符合条件的账号')
      update()
    }
    function protect(){
      clearTimeout(expiry)
      if(!lock||mask||!lock.isConnected)return
      mask=true
      find.value=query=''
      lock.innerHTML=icon('eye-off',19)
      lock.setAttribute('aria-pressed','false')
      lock.setAttribute('aria-label','验证后显示昵称和账号 ID')
      search()
    }
    if(lock){
      lock.addEventListener('protect',protect)
      lock.onclick=()=>{
        if(!mask)return protect()
        verifyFor('显示列表中的昵称和账号 ID 30 秒',()=>{
          if(!lock.isConnected||document.hidden)return
          mask=false
          lock.innerHTML=icon('eye',19)
          lock.setAttribute('aria-pressed','true')
          lock.setAttribute('aria-label','重新隐藏昵称和账号 ID')
          expiry=setTimeout(protect,30000)
          search()
        })
      }
    }
    find.oninput=e=>{query=e.target.value;search();body.scrollTop=0}
    list.onchange=({target})=>{
      const entry=items[+target.value]
      if(target.checked)chosen.add(entry);else chosen.delete(entry)
      if(only){if(!chosen.size)only=false;search()}else update()
    }
    all.onclick=()=>{
      const clear=shown.every(i=>chosen.has(items[i]))
      for(const i of shown)if(clear)chosen.delete(items[i]);else chosen.add(items[i])
      if(!chosen.size)only=false
      search()
    }
    filter.onclick=()=>{only=!only;search();body.scrollTop=0}
    $('#editor').onsubmit=e=>e.preventDefault()
    for(const button of buttons)button.onclick=()=>{
      scroll=body.scrollTop
      protect()
      if(chosen.size)review(button.dataset.action)
    }
    search()
    body.scrollTop=scroll
  }
  function review(kind){
    const selection=items.filter(item=>chosen.has(item))
    const accounts=selection.map(item=>item.account)
    const n=accounts.length
    const favorite=!accounts.every(a=>a.star)
    const title={categorize:'移至分类',favorite:favorite?'添加收藏':'取消收藏',remove:'移至最近删除',recover:'恢复账号',purge:'永久删除'}[kind]
    const plan=kind==='recover'?restorePlan(selection):null
    const hint={
      remove:removalImpact(accounts)||'只删除号屿里的记录，可在「设置 → 最近删除」中恢复，保留 30 天。',
      recover:plan?('可恢复 '+plan.count+' 个。'+(n>plan.count?'重复或到期的记录将跳过，不会覆盖已有账号。':'将尽量放回原来的位置。')):'',
      purge:'将从本机永久移除选中的记录，无法撤销。其他设备和已有备份不会改变。'
    }[kind]
    const summary=accounts.map(a=>`<div class="review-row">${art(a,34)}
      <div><b>${esc(a.name)}</b><small>${esc(identityLine(a))}</small></div></div>`).join('')
    show(title,`${kind==='categorize'?row('目标分类',catSelect(-1).replace('>',' required><option value="" selected disabled>选择分类</option>')):''}
      <div class="batch-summary"><b>已选 ${n} 个账号</b>${hint?`<p>${hint}</p>`:''}</div>${summary}`,
      '<button type="button" id="selection-back" class="secondary">返回修改</button>'+
      `<button type="submit" class="${kind==='purge'||kind==='remove'?'danger':'primary'}" ${plan&&!plan.count?'disabled':''}>${kind==='categorize'?'确认移动':kind==='remove'?'确认删除':title}</button>`)
    dialog.classList.add('organizer','selection-review')
    $('#selection-back').onclick=render
    formSubmit(f=>{
      const chosenAccounts=new Set(accounts)
      const commit=()=>{
        if(kind==='remove')return moveToRecent(accounts,true)
        if(kind==='purge')return commitBatch({...data,recent:recentItems().filter(e=>!chosen.has(e))},'已永久删除 '+n+' 个账号',false,false)
        if(kind==='recover'){
          const fresh=restorePlan(selection)
          if(!fresh.count)return feedback('没有可以恢复的账号')
          return commitBatch(fresh.next,'已恢复 '+fresh.count+' 个账号')
        }
        const changes=kind==='categorize'?{c:+f.get('category')}:{star:favorite}
        const next=data.accounts.map(a=>chosenAccounts.has(a)?{...a,...changes}:a)
        return commitBatch({...data,accounts:next},title+' · '+n+' 个账号')
      }
      verifyFor(title+' · '+n+' 个账号',commit)
    })
  }
  render()
}
