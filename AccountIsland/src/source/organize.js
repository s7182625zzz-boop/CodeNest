// Keep the current list live until the whole proposed change has been written.
let committingBatch=false
async function commitBatch(next,message,home=false,undo=true,after=null,keepOpen=false,checkCopy=false){
  if(committingBatch||committingTransfer)return false
  const previous=data,form=dialog.open?$('#editor'):null
  if(readOnly||!$('#warning').hidden){
    feedback('请先处理首页的保存提示，当前记录没有改变。')
    return false
  }
  committingBatch=true
  if(form)form.inert=true
  let ok=false
  try{ok=await save(next,checkCopy)}
  finally{committingBatch=false;if(form)form.inert=false}
  if(!ok){
    feedback($('#warning').hidden?(saveProblem||'未能写入，原记录已保留。请检查可用空间后重试。'):$('#warning').textContent)
    return false
  }
  data=next
  recordLocalChange(previous,next,checkCopy)
  if(!keepOpen)dismiss()
  if(![':none',':multi'].includes(state.bind)&&!lookup(state.bind))state.bind=''
  if(state.category>=defaultGroups.length+data.categories.length)state.category=-1
  if(after)after()
  if(home){
    state.listSort=0
    navigate(0)
  }else draw()
  if(message)toast(message,undo?()=>commitBatch(previous,'已撤销',false,false,()=>{
    if(typeof undo==='function')undo()
    reset()
  }):null)
  return true
}
function changeAccount(a,patch,message,undo=true){
  return commitBatch({...data,accounts:data.accounts.map(item=>item.id===a.id?{...item,...patch}:item)},message,false,undo)
}
function matchesBinding(a,key){
  if(!key)return true
  const links=effectiveAccount(a).links
  if(key===':none')return !links.length
  if(key===':multi')return links.length>1
  return links.includes(key)
}
function bindingLabel(key){
  if(key===':none')return '未绑定'
  if(key===':multi')return '多个绑定'
  return lookup(key)?.label||'全部账号'
}
const privateContact=b=>visibleBinding(b.value,onDevice||state.mask)
function identityLine(a,mask=true){
  return [userLabel(a,'user',mask),a.accountId?'ID '+userLabel(a,'accountId',mask):''].filter(Boolean).join(' · ')||groups[a.c][0]
}
function bindingHub(){
  const tally=new Map(data.bindings.map(b=>[b.id,0]))
  for(const a of data.accounts)for(const key of effectiveAccount(a).links)tally.set(key,tally.get(key)+1)
  const counters=['',':none',':multi'].map(key=>`<button type="button" ${act('binding-view',key)}>
    <b>${data.accounts.filter(a=>matchesBinding(a,key)).length}</b>${bindingLabel(key)}${icon('chevron-right',14)}</button>`).join('')
  const entries=data.bindings.map(b=>`<div class="contact-line">
    <button type="button" class="contact-open" ${act('binding-view',b.id)}>
      ${b.avatar?picture(b.avatar,38):`<i class="contact-glyph">${icon(phone(b),20)}</i>`}
      <span><b>${esc(b.label)}</b><small>${esc(privateContact(b))}</small></span><em>${tally.get(b.id)} 个</em>
    </button>
    ${btn('organize-links','整理','',b.id,'link-btn','整理'+b.label)}
  </div>`).join('')
  show('我的绑定',`<div class="hub-stats">${counters}</div>
    ${data.bindings.length?pref('link-2','switch-plan','绑定关系与换号','按手机号或邮箱查看换绑进度'):''}
    <div class="contact-list">${entries}</div>
    <p class="batch-caption">同一个账号可以绑定多个号码或邮箱。点左侧查看账号，点「整理」批量修改。</p>`,
    btn('new-bind','新增绑定','plus','','link-btn')+btn('organize-links','给账号添加绑定','link-2',':all','primary'))
  dialog.classList.add('organizer')
}
// Replacement preserves unrelated links, including a destination already on the record.
function proposedLinks(links,from,to,kind){
  if(kind==='add')return links.includes(to)?links:[...links,to]
  const rest=links.filter(key=>key!==from)
  if(kind==='remove'||rest.includes(to))return rest
  return links.map(key=>key===from?to:key)
}
function organizeLinks(from){
  const source=lookup(from)
  const targets=data.bindings.filter(b=>b!==source)
  if(!source&&from!==':all')return
  const base=source?data.accounts.filter(a=>a.links.includes(from)):data.accounts
  const modes=source&&base.length?(targets.length?['replace','add','remove']:['remove']):['add']
  const names={replace:'更换绑定',add:'追加绑定',remove:'解除绑定'}
  let mode=modes[0],dest=source&&!base.length?from:targets[0]?.id
  let q='',unlinked=false
  const selected=new Set()
  const candidates=()=>source&&!base.length?data.accounts:base
  function render(){
    const options=source&&!base.length?[source]:targets
    show('整理关联账号',`<div class="batch-controls">
      ${source?`<div class="batch-source">${icon(phone(source),18)}<b>${esc(source.label)}</b><span>${esc(privateContact(source))}</span></div>`:''}
      ${modes.length>1?`<div class="batch-modes">${modes.map(k=>`<button type="button" data-mode="${k}" aria-pressed="${mode===k}">${names[k]}</button>`).join('')}</div>`:''}
      <label class="batch-target" ${mode==='remove'?'hidden':''}><span>${mode==='replace'?'换为':'添加'}</span>
        <select aria-label="目标绑定" id="batch-dest">${options.map(b=>option(b.id,b.label+' · '+privateContact(b),b.id===dest)).join('')}</select>
      </label>
      <p class="batch-caption">${mode==='remove'?'只移除此绑定，保留账号和其他绑定。':mode==='add'?'保留已有绑定，已关联目标的账号会自动跳过。':'只更换当前绑定，其他绑定会保留。'}${relations().children.size?' 此处修改直接绑定，未单独绑定的共用应用将跟随主账号。':''}</p>
      <label class="batch-search">${icon('search',17)}<input type="search" id="batch-search" value="${esc(q)}" placeholder="搜索应用、昵称或 ID" aria-label="搜索待整理账号"></label>
      <div class="batch-tools">${!source||!base.length?`<label><input type="checkbox" id="unlinked" ${unlinked?'checked':''}>仅未绑定</label>`:''}
        <span id="match-count"></span><button type="button" class="link-btn" id="select-matches">全选</button>
      </div>
    </div><div id="batch-accounts"></div>`,btn('binding-hub','返回','','','secondary')+submit('预览更改'))
    dialog.classList.add('organizer','batch-picker')
    const choose=$('#select-matches'),list=$('#batch-accounts'),proceed=$('#editor [type=submit]')
    let shown=[]
    function count(){
      proceed.disabled=!selected.size
      proceed.textContent=selected.size?'预览更改 · '+selected.size:'预览更改'
      choose.disabled=!shown.length
      choose.textContent=shown.length&&shown.every(a=>selected.has(a.id))?'取消全选':'全选'
      $('#match-count').textContent=shown.length+' 个账号'
    }
    function filter(){
      shown=candidates().filter(a=>(!unlinked||!a.links.length)&&(mode!=='add'||!a.links.includes(dest))&&
        matches(q,a,userLabel(a,'user',true),userLabel(a,'accountId',true)))
      list.innerHTML=shown.map(a=>`<label class="batch-account">${art(a,36)}
        <span><b>${esc(a.name)}</b><small>${esc(identityLine(a))}</small></span>
        <input type="checkbox" value="${a.id}" ${selected.has(a.id)?'checked':''}>
      </label>`).join('')||empty(q||unlinked?'没有符合条件的账号':'没有需要调整的账号')
      count()
    }
    for(const button of document.querySelectorAll('[data-mode]')){
      button.onclick=()=>{
        if(mode===button.dataset.mode)return
        mode=button.dataset.mode
        selected.clear()
        render()
      }
    }
    $('#batch-dest').onchange=e=>{dest=e.target.value;selected.clear();filter()}
    $('#batch-search').oninput=e=>{q=e.target.value;filter()}
    if($('#unlinked'))$('#unlinked').onchange=e=>{unlinked=e.target.checked;selected.clear();filter()}
    list.onchange=({target:t})=>{if(t.checked)selected.add(t.value);else selected.delete(t.value);count()}
    choose.onclick=()=>{
      const clear=shown.every(a=>selected.has(a.id))
      for(const a of shown)if(clear)selected.delete(a.id);else selected.add(a.id)
      filter()
    }
    filter()
    formSubmit(()=>{if(selected.size)review()})
  }
  function review(){
    const changes=[],existing=new Map()
    let conflict=''
    const records=data.accounts.map(a=>{
      if(!selected.has(a.id))return a
      const next={...a,links:proposedLinks(a.links,from,dest,mode)}
      changes.push({a,next})
      return next
    })
    for(const a of records){
      const key=accountKey(a),other=existing.get(key)
      if(other&&(selected.has(a.id)||selected.has(other.id)))conflict=a.name
      existing.set(key,a)
    }
    const contact=(key,title)=>{
      const b=lookup(key)
      return `<div class="review-contact"><span>${title}</span><b>${esc(b.label)}</b>${esc(privateContact(b))}</div>`
    }
    show('确认整理',`<div class="batch-summary">
      <b>${names[mode]} · ${changes.length} 个账号</b>
      ${mode!=='add'?contact(from,mode==='remove'?'解除':'原来'):''}
      ${mode!=='remove'?contact(dest,mode==='add'?'添加':'换为'):''}
      <p>只更新号屿记录。平台上的绑定需自行修改。</p></div>
      ${conflict?`<p role="alert" class="batch-error">「${esc(conflict)}」修改后会出现无法区分的账号。请返回调整选择，或先补充各自的账号 ID。</p>`:''}
      ${changes.map(({a,next})=>`<div class="review-row">${art(a,38)}<div><b>${esc(a.name)}</b> · ${esc(identityLine(a))}
      <small>${next.links.length?'改后绑定　'+esc(next.links.map(bindingLabel).join('、')):'改后未绑定'}</small></div></div>`).join('')}`,
      '<button type="button" class="secondary" id="revise-links">返回修改</button>'+submit('确认更改'))
    dialog.classList.add('organizer')
    $('#revise-links').onclick=render
    $('#editor [type=submit]').disabled=!!conflict
    formSubmit(()=>{
      if(!conflict)verifyFor('批量修改 '+changes.length+' 个账号的绑定记录',()=>
        commitBatch({...data,accounts:records},'已整理 '+changes.length+' 个账号'))
    })
  }
  render()
}

function previewImport(incoming){
  const hasData=data.accounts.length+data.bindings.length+data.categories.length+recentItems().length>0
  const plan=hasData?mergeTransfer(data,incoming):null
  const c=plan?.counts
  const change=hasData&&(c.added+c.bindings+c.categories>0)
  const counts=[['账号','accounts'],['绑定方式','bindings'],['自建分类','categories']]
  show('恢复备份',`<div class="import-preview">
    <div class="import-line"><span>记录类型</span><span>本机</span><span>备份</span></div>
    ${counts.map(([label,k])=>`<div class="import-line"><b>${label}</b><span>${data[k].length}</span><span>${incoming[k].length}</span></div>`).join('')}
    </div>
    ${hasData?`<div class="import-options">
      <label><input type="radio" name="method" value="merge" checked><span><b>合并到本机</b>
      <small>新增 ${c.added} 个账号、${c.bindings} 个绑定、${c.categories} 个分类。跳过 ${c.same} 个重复账号，默认保留本机已有信息。</small></span></label>
      ${c.conflicts?`<details class="import-diffs">
        <summary>查看 ${c.conflicts} 个有差异的账号</summary>
        <small>本机 → 备份。勾选后用备份里的整条记录更新本机。</small>
        ${comparisonList(plan.differences)}
      </details>`:''}
      <label><input type="radio" name="method" value="replace"><span><b>完整替换</b><small>只保留备份中的记录和顺序。本机独有的内容${recentItems().length?'和最近删除的 '+recentItems().length+' 条记录':''}会被移除。</small></span></label>
    </div>`:''}
    ${plan?mergeOptions(plan):''}
    <p id="import-summary" class="batch-summary" role="status"></p>`,cancel()+submit('确认恢复'))
  dialog.classList.add('organizer')
  if(c?.conflicts)renderComparisons(plan.merged,plan.differences)
  const button=$('#editor [type=submit]')
  const merging=()=>$('#editor [name=method]:checked')?.value==='merge'
  const updates=()=>Array.from(document.querySelectorAll('#editor [name=replaceAccount]:checked'),x=>plan.differences[+x.value])
  function refresh(){
    const merge=merging()
    const keep=merge&&$('#keep-both')?.checked
    const n=merge&&!keep?updates().length:0
    if($('.merge-extras'))$('.merge-extras').hidden=!merge
    for(const box of dialog.querySelectorAll('[name=replaceAccount]'))box.disabled=!!keep
    if($('.import-diffs'))$('.import-diffs').hidden=!merge
    button.disabled=merge&&!change&&!n&&!extraSelection()
    button.className=hasData&&!merge?'danger':'primary'
    button.textContent=merge?(n?'确认合并':'确认补充'):hasData?'确认替换':'确认恢复'
    $('#import-summary').textContent=button.disabled?(c.conflicts?'没有新记录。可展开差异，勾选需要更新的账号。':'本机已有全部记录，无需重复导入。'):
      (merge?'合并后共 ':'恢复后共 ')+((merge?plan.merged:incoming).accounts.length+(keep?plan.forkCount:0))+' 个账号。'+(n?'将更新已勾选的 '+n+' 个账号。':hasData&&!merge?'建议先导出本机备份。':'')
  }
  $('#editor').onchange=refresh
  refresh()
  formSubmit(()=>{
    const merge=merging()
    if(button.disabled)return
    const next=merge?mergedResult(plan,updates()):incoming
    const commit=()=>commitImport(next,merge?'已合并备份':'已恢复备份')
    if(hasData)verifyFor(merge?'从备份合并记录':'用备份替换现有记录',commit)
    else commit()
  })
}
