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
      if(old.parentId!==incoming.parentId||old.relation!==incoming.relation){
        compare('账号关系',a=>{
          const provider=merged.accounts.find(x=>x.id===a.parentId)
          return provider?relationName(a)+' · '+provider.name+' '+userLabel(provider,'user',mask):'独立账号'
        })
      }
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
  const differences=[],bindingUpdates=[],categoryUpdates=[],recordOrder=[]
  const catMap=defaultGroups.map((_,i)=>i)
  const categoryNames=new Map(groupList(merged.categories).map(([name],i)=>[name.toLowerCase(),i]))
  for(const cat of incoming.categories){
    const name=cat.name.toLowerCase()
    if(!categoryNames.has(name)){
      categoryNames.set(name,defaultGroups.length+merged.categories.length)
      merged.categories.push(cat);counts.categories++
    }else{
      const index=categoryNames.get(name)-defaultGroups.length
      if(index>=0&&merged.categories[index].avatar!==cat.avatar)categoryUpdates.push({index,cat})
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
    }else{
      const old=merged.bindings.find(item=>item.id===values.get(val))
      if(['label','avatar','cover','style'].some(k=>(old[k]??'')!==(b[k]??''))){
        bindingUpdates.push({...b,id:old.id,value:old.value})
      }
    }
    bindMap.set(b.id,values.get(val))
  }
  const details=a=>JSON.stringify([a.user,a.accountId||'',a.note||'',[...a.links].sort(),a.c,a.date,a.remind,a.avatar,a.url,a.star,a.parentId||'',a.relation||''])
  // Only original rows can be matched, once each. Legacy files may contain
  // multiple distinct records with the same nickname and binding.
  const map=new Map()
  merged.accounts.forEach((a,i)=>{
    const key=accountKey(a)
    if(!map.has(key))map.set(key,[])
    map.get(key).push(i)
  })
  const original=new Map(merged.accounts.map((a,i)=>[a.id,i]))
  const ids=new Set(original.keys())
  const entries=incoming.accounts.map(item=>({...item,c:catMap[item.c],links:item.links.map(v=>bindMap.get(v))}))
  const reserved=new Map(),claimed=new Set()
  for(const a of entries){
    const i=original.get(a.id),old=merged.accounts[i]
    if(!old)continue
    if(accountKey(old)===accountKey(a)||
      (old.created===a.created&&old.name===a.name&&(!old.accountId||!a.accountId)&&
        (old.user===a.user||sameLinks(old.links,a.links)))){
      reserved.set(a.id,i)
      claimed.add(i)
    }
  }
  // Resolve providers before their dependents. Never attach by source id alone,
  // as it may already identify a different local account.
  const mapped=new Map(),ordered=relationOrder(entries),added=new Map(),conflicting=new Set()
  for(const item of ordered){
    const a=item.parentId?{...item,parentId:mapped.get(item.parentId)}:item
    const signature=accountKey(a)
    const candidates=map.get(signature)||[]
    const index=reserved.get(a.id)??candidates.find(i=>!claimed.has(i)&&details(merged.accounts[i])===details(a))??candidates.find(i=>!claimed.has(i))
    if(index===undefined){
      const next=uniqueId(ids,a.id)
      mapped.set(a.id,next)
      added.set(a.id,{...a,id:next})
      counts.added++
    }else{
      const old=merged.accounts[index]
      mapped.set(a.id,old.id)
      claimed.add(index)
      if(!a.accountId&&old.accountId)a.accountId=old.accountId
      if(details(old)===details(a))counts.same++
      else{
        counts.conflicts++
        conflicting.add(old.id)
        differences.push({index,old,incoming:{...a,id:old.id,created:old.created},source:a})
      }
    }
  }
  const indices=new Map(original)
  for(const a of entries){
    if(added.has(a.id)){
      indices.set(mapped.get(a.id),merged.accounts.length)
      merged.accounts.push(added.get(a.id))
    }
    recordOrder.push(indices.get(mapped.get(a.id)))
  }
  // Keeping both versions of a provider also needs a copy of any otherwise
  // identical existing child. Keep the old family untouched.
  const forked=new Set(),forkRows=[]
  for(const a of ordered){
    const key=mapped.get(a.id),parent=mapped.get(a.parentId)
    if(conflicting.has(key)||forked.has(parent)){
      const copy=!added.has(a.id)
      if(copy)forked.add(key)
      forkRows.push({key,parent,copy,source:a,index:indices.get(key)})
    }
  }
  if(counts.same+counts.added+counts.conflicts!==entries.length)throw Error('迁移数量核对失败')
  const orderChanged=recordOrder.some((n,i)=>n!==i)
  return {merged:validate(merged),counts,differences,bindingUpdates,categoryUpdates,recordOrder,orderChanged,forkRows,forkCount:forked.size}
}
function mergeOptions(plan){
  const total=plan.bindingUpdates.length+plan.categoryUpdates.length
  const toggle=(key,text)=>`<label class="option-line"><input type="checkbox" id="${key}"><span>${text}</span></label>`
  return '<div class="merge-extras">'+
    (total?toggle('import-art','同步副本中的 '+plan.bindingUpdates.length+' 个绑定的名称和图片、'+plan.categoryUpdates.length+' 个分类图标'):'')+
    (plan.orderChanged?toggle('import-order','沿用导入顺序，本机独有账号排在后面'):'')+
    (plan.counts.conflicts?toggle('keep-both','保留两份，含关联应用共增加 '+plan.forkCount+' 条副本'):'')+'</div>'
}
function extraSelection(){
  return ['import-art','import-order','keep-both'].some(k=>$('#'+k)?.checked)
}
function mergedResult(plan,updates,onlyNew=false){
  const result={...data,...plan.merged,accounts:plan.merged.accounts.slice()}
  const order=plan.recordOrder
  if(onlyNew)return result
  if($('#keep-both')?.checked){
    const ids=new Set(result.accounts.map(a=>a.id))
    const copies=new Map()
    for(const {source,key,parent,copy,index} of plan.forkRows){
      let next=key
      if(copy){
        next=source.id
        while(ids.has(next))next=id()
        ids.add(next)
        copies.set(key,next)
      }
      const item={...source,id:next}
      if(parent)item.parentId=copies.get(parent)||parent
      if(copy)result.accounts.push(item)
      else result.accounts[index]=item
    }
  }else for(const change of updates)result.accounts[change.index]=change.incoming
  if($('#import-art')?.checked){
    const map=new Map(plan.bindingUpdates.map(b=>[b.id,b]))
    result.bindings=result.bindings.map(b=>map.get(b.id)||b)
    result.categories=result.categories.slice()
    for(const {index,cat} of plan.categoryUpdates)result.categories[index]=cat
  }
  if($('#import-order')?.checked){
    const used=new Set(order)
    result.accounts=[...order.map(i=>result.accounts[i]),...result.accounts.filter((_,i)=>!used.has(i))]
  }
  return result
}
