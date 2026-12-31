// Keep checkboxes intact while temporarily showing protected comparison text.
function comparisonList(differences){
  return (onDevice?'<button type="button" class="link-btn" id="show-comparison">验证后查看差异详情</button>':'')+
    '<div class="differences">'+differences.map((_,i)=>`<label class="difference"><input type="checkbox"
      name="replaceAccount" value="${i}"><span></span></label>`).join('')+'</div>'
}
function renderComparisons(merged,differences){
  if(!differences.length)return
  const names=groupList(merged.categories)
  const contacts=new Map(merged.bindings.map(b=>[b.id,b]))
  const rows=[...dialog.querySelectorAll('.difference>span')]
  const toggle=$('#show-comparison')
  let timer
  function paint(mask){
    const reminder=n=>n<0?'关闭':n?'提前 '+n+' 天':'当天'
    const links=a=>a.links.map(key=>{
      const b=contacts.get(key)
      return b.label+' '+visibleBinding(b.value,onDevice?mask:state.mask)
    }).join('、')||'未绑定'
    differences.forEach(({old,incoming},i)=>{
      const changes=[]
      function compare(label,read){
        const a=read(old),b=read(incoming)
        changes.push(esc(label)+(a===b?'有变化':'　'+esc(a||'未填')+' → '+esc(b||'未填')))
      }
      if(!old.accountId&&incoming.accountId)compare('账号 ID',a=>userLabel(a,'accountId',mask))
      if(old.user!==incoming.user)compare('昵称',a=>userLabel(a,'user',mask))
      if((old.note||'')!==(incoming.note||''))compare('备注',a=>mask?'':a.note||'')
      if(!sameLinks(old.links,incoming.links))compare('绑定',links)
      if(old.date!==incoming.date)compare('到期日',a=>a.date)
      if(old.remind!==incoming.remind)compare('提醒',a=>reminder(a.remind))
      if(old.c!==incoming.c)compare('分类',a=>names[a.c][0])
      if(old.avatar!==incoming.avatar)changes.push('头像有变化')
      if(old.url!==incoming.url)compare('网址',a=>mask?'':a.url)
      if(old.star!==incoming.star)compare('收藏',a=>a.star?'已收藏':'未收藏')
      const label=old.accountId?'ID '+userLabel(old,'accountId',mask):userLabel(old,'user',mask)||'未填写昵称'
      rows[i].innerHTML='<b>'+esc(old.name)+' · '+esc(label)+'</b><small>'+changes.join('<br>')+'</small>'
    })
  }
  paint(onDevice)
  if(!toggle)return
  function concealDiff(){
    clearTimeout(timer)
    if(!toggle.hidden)return
    toggle.hidden=false
    paint(true)
  }
  toggle.addEventListener('protect',concealDiff)
  toggle.onclick=()=>verifyFor('查看本机与导入账号的差异',()=>{
    if(!toggle.isConnected||document.hidden)return
    paint(false)
    toggle.hidden=true
    timer=setTimeout(concealDiff,30000)
  })
}
// Used by both local JSON import and the installed apps' encrypted transfer.
function mergeTransfer(local,source){
  const merged=JSON.parse(backup(local))
  const incoming=JSON.parse(backup(source))
  const counts={added:0,same:0,conflicts:0,bindings:0,categories:0}
  const differences=[]
  const catMap=defaultGroups.map((_,i)=>i)
  const categoryNames=new Map(groupList(merged.categories).map(([name],i)=>[name.toLowerCase(),i]))
  for(const cat of incoming.categories){
    const name=cat.name.toLowerCase()
    if(!categoryNames.has(name)){
      categoryNames.set(name,defaultGroups.length+merged.categories.length)
      merged.categories.push(cat);counts.categories++
    }
    catMap.push(categoryNames.get(name))
  }
  function uniqueId(set,wanted){
    while(set.has(wanted))wanted=id()
    set.add(wanted)
    return wanted
  }
  const bindMap=new Map()
  const values=new Map(merged.bindings.map(b=>[normalized(b.value),b.id]))
  const used=new Set(merged.bindings.map(b=>b.id))
  for(const b of incoming.bindings){
    const val=normalized(b.value)
    if(!values.has(val)){
      const next=uniqueId(used,b.id)
      merged.bindings.push({...b,id:next})
      values.set(val,next);counts.bindings++
    }
    bindMap.set(b.id,values.get(val))
  }
  const details=a=>JSON.stringify([a.user,a.accountId||'',a.note||'',[...a.links].sort(),a.c,a.date,a.remind,a.avatar,a.url,a.star])
  const map=new Map(merged.accounts.map((a,i)=>[accountKey(a),i]))
  const original=new Map(merged.accounts.map((a,i)=>[a.id,i]))
  const ids=new Set(original.keys())
  const entries=incoming.accounts.map(item=>({...item,c:catMap[item.c],links:item.links.map(v=>bindMap.get(v))}))
  const incomingKeys=new Set(entries.map(accountKey))
  for(const a of entries){
    const signature=accountKey(a)
    let index=map.get(signature)
    // A previously shared record can have its first platform ID added on just one device.
    // Never erase a known ID when a pre-upgrade copy travels back.
    if(index===undefined&&original.has(a.id)){
      const prev=merged.accounts[original.get(a.id)]
      // The same nickname-only record may have moved to a new phone since backup.
      // A different explicit platform ID is always a separate account.
      if((!prev.accountId||!a.accountId)&&!incomingKeys.has(accountKey(prev))&&
          prev.created===a.created&&prev.name===a.name&&(prev.user===a.user||sameLinks(prev.links,a.links))){
        index=original.get(a.id)
        if(!a.accountId)a.accountId=prev.accountId
      }
    }
    if(index===undefined){
      map.set(signature,merged.accounts.length)
      merged.accounts.push({...a,id:uniqueId(ids,a.id)})
      counts.added++
    }else{
      const old=merged.accounts[index]
      if(details(old)===details(a))counts.same++
      else{
        counts.conflicts++
        differences.push({index,old,incoming:{...a,id:old.id,created:old.created}})
      }
    }
  }
  return {merged:validate(merged),counts,differences}
}
