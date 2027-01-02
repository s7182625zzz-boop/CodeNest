// Edges live on the child. No contact ever creates an edge implicitly.
// Effective values are read-only projections. Only explicit dates schedule alerts.
let cachedRelations
const foldedFamilies=new Set()
function relations(){
  if(cachedRelations?.source===data.accounts)return cachedRelations
  const byId=new Map(),children=new Map(),values=new Map(),depth=new Map()
  const roots=[]
  for(const a of data.accounts){
    byId.set(a.id,a)
    if(!a.parentId){roots.push(a);continue}
    if(!children.has(a.parentId))children.set(a.parentId,[])
    children.get(a.parentId).push(a)
  }
  for(const a of relationOrder(data.accounts)){
    const p=a.relation==='shared'&&values.get(a.parentId)
    depth.set(a.id,a.parentId?depth.get(a.parentId)+1:0)
    values.set(a.id,p?{...a,user:a.user||p.user,accountId:a.accountId||p.accountId||'',
      links:a.links.length?a.links:p.links,date:a.date||p.date,remind:a.date?a.remind:p.remind}:a)
  }
  return cachedRelations={byId,children,values,depth,roots,source:data.accounts}
}
function effectiveAccount(a){
  if(!a.parentId)return a
  return relations().values.get(a.id)||a
}
const relationName=a=>a.relation==='login'?'第三方登录':a.relation==='shared'?'共用账号':'主账号'
const childrenOf=a=>relations().children.get(a.id)||[]
function familyRows(roots,fold=false){
  const out=[],stack=roots.slice().reverse()
  while(stack.length){
    const a=stack.pop()
    out.push(a)
    if(fold&&foldedFamilies.has(a.id))continue
    const children=childrenOf(a)
    for(let i=children.length-1;i>=0;--i)stack.push(children[i])
  }
  return out
}
function familyRoot(a){
  while(a.parentId)a=relations().byId.get(a.parentId)
  return a
}
function detachAccount(a,retain=false){
  const {parentId,relation,...own}=a
  if(retain&&relation==='shared'){
    const inherited=effectiveAccount(a)
    own.user=inherited.user
    own.accountId=inherited.accountId||''
    own.links=[...inherited.links]
  }
  return own
}
function removalImpact(items){
  const ids=new Set(items.map(a=>a.id)),direct=data.accounts.filter(a=>!ids.has(a.id)&&ids.has(a.parentId))
  if(!direct.length&&!items.some(a=>a.parentId))return ''
  const names=direct.slice(0,3).map(a=>a.name).join('、')
  return '仅删除选中的 '+items.length+' 条本机记录。'+(direct.length?
    names+(direct.length>3?'等':'')+' 共 '+direct.length+' 个直接关联账号会解除关联，保留现用昵称、ID 和绑定，停止共用到期日。':'对应的账号关联也会解除。')+
    '官方授权不受影响。立即撤销可还原完整关系。'
}
function groupedHome(){
  return state.page===0&&state.category<0&&!state.q&&!state.bind&&state.filter<0&&!state.alertsOnly&&!state.tab&&!state.flags.length&&!state.sort&&relations().children.size>0
}
function groupedList(){return groupedHome()&&prefValue('group-relations','1')!=='0'}
function relationToolbar(){
  if(!groupedHome())return ''
  const grouped=groupedList()
  return `<div class="relationship-tools">
    ${btn('relation-map','账号关系图','link-2','','link-btn')}
    <div>${grouped?btn('fold-all',foldedFamilies.size?'全部展开':'全部收起',foldedFamilies.size?'chevron-down':'chevron-up') : ''}
    ${btn('group-list',grouped?'平铺显示':'按账号分组',grouped?'list':'blocks')}</div>
    </div>`
}
function familyRowInfo(a,grouped){
  const parent=a.parentId&&relations().byId.get(a.parentId),count=childrenOf(a).length
  const prefix=parent?(a.relation==='login'?'授权':'共用')+' · '+parent.name:count?'主账号':groups[a.c][0]
  const extra=count?' · '+count+' 个关联':''
  return {prefix:prefix+extra,foldable:grouped&&count,child:grouped&&!!parent,
    depth:grouped?Math.min(2,relations().depth.get(a.id)):0}
}
function familyMove(src,dest,step=0){
  const a=get(src),level=relations().depth.get(src)
  let b=get(dest)
  const peers=a.parentId?childrenOf(get(a.parentId)):relations().roots
  if(step)b=peers[peers.indexOf(a)+step]
  while(b&&relations().depth.get(b.id)>level)b=get(b.parentId)
  if(!b||b===a||a.parentId!==b.parentId){
    content()
    if(b!==a)toast('分组时可在同一级拖动。跨组调整请先平铺显示。')
    return
  }
  const sorted=peers.slice(),ids=new Set(peers.map(x=>x.id))
  moveBeforeOrAfter(sorted,src,b.id)
  let i=0
  const accounts=data.accounts.map(x=>ids.has(x.id)?sorted[i++]:x)
  commitBatch({...data,accounts},'已调整顺序').then(ok=>{if(!ok)content()})
}
function relationLabel(a){
  const contact=a.links.map(k=>lookup(k)?.label).filter(Boolean).join('、')
  return [a.name,identityLine(a),contact].filter(Boolean).join(' · ')
}
function relationChoice(a){
  return `<span class="relation-ident">${art(a,34)}<span><b>${esc(a.name)}</b><small>${esc(identityLine(effectiveAccount(a)))}</small></span></span>`
}
function relationMap(contactId='',focus=''){
  const graph=relations(),contact=lookup(contactId),target=get(focus)
  const roots=target?[familyRoot(target)]:contact?data.accounts.filter(a=>a.links.includes(contact.id)):graph.roots
  const included=new Set(roots.map(a=>a.id)),seen=new Set()
  const nodes=[]
  // A contact can be linked to both a parent and a child. Render each node once.
  for(const a of familyRows(graph.roots)){
    if(!included.has(a.id)&&!seen.has(a.parentId))continue
    seen.add(a.id)
    nodes.push(a)
  }
  const choice=`<label class="field">查看范围<select id="relation-scope">
    ${target?option('focus','当前账号关系',true):''}
    ${option('','全部账号',!contact&&!target)}
    ${data.bindings.map(b=>option('b:'+b.id,b.label+' · '+privateContact(b),b===contact)).join('')}</select></label>`
  const levels=new Map()
  show('账号关系图',`<div class="rel-page">${choice}
    <div class="rel-summary">${icon(contact?phone(contact):'link-2',22)}<div><b>${esc(contact?.label||'账号与应用')}</b>
    <small>${nodes.length} 条记录 · ${nodes.filter(a=>a.relation==='shared').length} 个共用 · ${nodes.filter(a=>a.relation==='login').length} 个授权</small></div></div>
    <div class="family-tree">${nodes.map(a=>{
      const level=seen.has(a.parentId)?levels.get(a.parentId)+1:0
      levels.set(a.id,level)
      const p=graph.byId.get(a.parentId),tag=p?(a.relation==='login'?'登录授权':'共用')+' · '+p.name:childrenOf(a).length?'主账号':'独立账号'
      return `<button type="button" ${act('relations',a.id)} class="rel-node ${level?'branch':''} ${a===target?'highlight':''}" style="--indent:${Math.min(3,level)}">
       ${relationChoice(a)}<span class="rel-tag ${a.relation||''}">${esc(tag)}</span>${icon('chevron-right',16)}</button>`
    }).join('')||empty('此范围还没有账号')}</div></div>`,
    (contact?btn('switch-plan','换号清单','',contact.id,'secondary'):cancel())+btn('add','添加账号','plus','','primary'))
  $('#relation-scope').onchange=e=>relationMap(e.target.value.slice(2))
  if(target)dialog.querySelector('.highlight')?.scrollIntoView({block:'nearest'})
}
function relationshipCard(a){
  const p=get(a.parentId),count=childrenOf(a).length
  const label=p?relationName(a)+' · '+p.name:count?'主账号 · '+count+' 个直接关联':'独立账号'
  const hint=a.relation==='shared'?'留空的昵称、ID、绑定和到期日沿用主账号。填写后仅用于此应用。':a.relation==='login'?'只记录登录授权，此应用的资料和会员独立保存。':''
  return `<div class="rel-detail">${btn('relations',label,'link-2',a.id,'relationship-entry') }
    ${hint?`<small>${hint}</small>`:''}</div>`
}
function manageRelations(a){
  const parent=get(a.parentId),children=childrenOf(a),effective=effectiveAccount(a)
  const inherited=a.relation==='shared'
  const branch=(b,tag)=>`<button type="button" ${act('relations',b.id)} class="rel-node">${relationChoice(b)}
      <span class="rel-tag ${b.relation||''}">${esc(tag)}</span>${icon('chevron-right',16)}</button>`
  show('统一账号',`<div class="rel-page">
    <div class="rel-summary">${art(a,46)}<div><b>${esc(a.name)}</b><small>${esc(identityLine(effective))}</small></div>
    ${ib('edit','编辑账号','pencil',a.id)}</div>
    ${parent?`<section><h3>${inherited?'共用的主账号':'登录授权来自'}</h3>${branch(parent,'查看主账号')}
    <small>${inherited?'未单独填写的信息沿用主账号。':'授权关系仅供记录，不会读取主账号信息。'}</small></section>`:''}
    <div class="rel-facts"><span>${icon('link',16)}${esc(effective.links.map(k=>lookup(k)?.label).join('、')||'未绑定')}</span>
    <span>${icon('calendar-days',16)}${effective.date?(a.date?'到期 ':'共用到期日 ')+effective.date:'未填日期'}</span></div>
    <section><h3>关联应用 <span>${children.length}</span></h3>
    ${children.map(child=>branch(child,relationName(child))).join('')||'<small>可以把已有应用关联到这里，也可以添加新应用。</small>'}
    <div class="rel-actions">${btn('relations-attach','关联已有应用','link-2',a.id,'secondary')+btn('relations-add','添加新应用','plus',a.id,'secondary')}</div>
    </section><section class="rel-options">
    ${btn('relations-parent',parent?'更换主账号或登录方式':'关联到其他主账号','circle-user-round',a.id,'link-btn')}
    ${btn('family-view','查看这组关系','blocks',a.id,'link-btn')}
    ${parent?btn('relations-leave','解除与主账号的关联','',a.id,'red'):''}
    ${children.length?btn('relations-split','拆分这组应用','',a.id,'red'):''}
    </section></div>`,btn('relation-map','全部关系','','','secondary')+btn('close','完成','','','primary'))
}
function unlinkRelations(a,all){
  const set=new Set(all?childrenOf(a):[a])
  ask(all?'拆分这组应用':'解除与主账号的关联',
    '将解除 '+set.size+' 个账号的直接关联。保留现用昵称、ID 和绑定，单独填写的到期日不变，共用到期日不再显示。官方授权不受影响。',
    all?'确认拆分':'确认解除',()=>verifyFor('更改本机账号关系',()=>{
      const accounts=data.accounts.map(item=>set.has(item)?detachAccount(item,true):item)
      commitBatch({...data,accounts},'已解除 '+set.size+' 个关联')
    }))
}
function chooseRelations(a,attach){
  const excluded=new Set((attach?[familyRoot(a)]:familyRows([a])).map(x=>x.id))
  const options=(attach?relations().roots:data.accounts).filter(x=>!excluded.has(x.id))
  const title=attach?'关联已有应用':'选择主账号'
  if(!options.length){
    show(title,empty(attach?'没有可直接关联的独立账号':'请先添加另一个账号')+
      '<p class="hint">已关联的应用可在它自己的「统一账号」中更换主账号。</p>',
      btn('relations','返回','',a.id,'secondary')+btn(attach?'relations-add':'add','添加账号','plus',a.id,'primary'))
    return
  }
  const mode=attach?'shared':a.relation||'shared'
  show(title,`<div class="rel-page">
    <div class="rel-summary">${art(a,40)}<div><b>${esc(a.name)}</b><small>${attach?'作为主账号，可选多个应用':'选择此应用使用的主账号'}</small></div></div>
    ${relationTypeField(mode)}
    <label class="search">${icon('search')}<input type="search" id="rel-find" placeholder="查找应用或昵称"></label>
    <div class="rel-choices">${options.map(x=>`<label class="rel-choice">
      <input type="${attach?'checkbox':'radio'}" name="related" value="${x.id}" ${!attach&&a.parentId===x.id?'checked':''}>
      ${relationChoice(x)}<small>${esc(x.links.map(k=>lookup(k)?.label).join('、'))}</small></label>`).join('')}</div>
    <small id="rel-status" role="status"></small></div>`,
    btn('relations','返回','',a.id,'secondary')+submit('确认关联'))
  wireRelationType()
  const choices=Array.from(dialog.querySelectorAll('.rel-choice')),find=$('#rel-find')
  function update(){
    const term=searchText(find.value.trim())
    choices.forEach(el=>el.hidden=!searchText(el.textContent).includes(term))
    const n=dialog.querySelectorAll('[name=related]:checked').length
    $('#rel-status').textContent='已选 '+n+' 个账号'+(choices.every(el=>el.hidden)?' · 没有匹配的应用':'')
    $('#editor [type=submit]').disabled=!n
  }
  find.oninput=update
  $('.rel-choices').onchange=update
  update()
  formSubmit(f=>{
    const chosen=new Set(f.getAll('related')),relation=f.get('relation')
    if(!chosen.size)return
    const accounts=data.accounts.map(x=>(attach?chosen.has(x.id):x===a)?
      {...x,parentId:attach?a.id:f.get('related'),relation}:x)
    try{relationOrder(accounts)}catch(e){return feedback(e.message)}
    verifyFor('确认账号关联',()=>commitBatch({...data,accounts},'已更新 '+chosen.size+' 个账号的关联',true))
  })
}
function relationTypeField(mode){
  return row('关联方式',`<select name="relation">${option('shared','共用一个账号',mode==='shared')}${option('login','第三方登录',mode==='login')}</select>`)+'<small id="rel-type-note"></small>'
}
function wireRelationType(){
  const field=$('#editor [name=relation]')
  field.onchange=()=>$('#rel-type-note').textContent=field.value==='shared'?
    '留空的昵称、ID、绑定和到期日沿用主账号。原有信息会保留，共用日期只提醒一次。':'仅记录登录来源。昵称、ID、绑定和会员都保持独立。'
  field.onchange()
}
// The default remains independent, including for old datasets and shared contacts.
function bulkRelations(){
  const mode=bulk.mode||'independent'
  return `<section class="rel-bulk">
    ${row('账号关系',`<select name="linkMode" id="link-mode">${option('independent','分别创建账号',mode==='independent')}
      ${option('new','共用一个账号',mode==='new') }${option('shared','关联已有账号',mode==='shared')}${option('login','通过第三方账号登录',mode==='login')}</select>`)}
    <div id="link-new" hidden>
      ${row('主账号名称',input('providerName',bulk.providerName||'','例如 微软账号',40))}
      <div class="split identity-fields">${row('主账号昵称',input('providerUser',bulk.providerUser||'','选填',64))}
        ${row('主账号 ID',input('providerCode',bulk.providerCode||'','选填',120,idAttrs))}</div>
      ${row('共用会员到期日（选填）',dateField('providerDate',bulk.providerDate))}
    </div>
    <div id="link-existing" hidden>
      ${row('选择主账号',`<select name="provider">${option('','请选择已有账号',!bulk.provider)}
        ${data.accounts.map(a=>option(a.id,relationLabel(a),bulk.provider===a.id)).join('')}</select>`)}
    </div>
    <p class="hint" id="link-description" hidden></p></section>`
}
function wireBulkRelations(){
  const mode=$('#link-mode'),newFields=$('#link-new'),existing=$('#link-existing'),hint=$('#link-description')
  function refresh(){
    bulk.mode=mode.value
    const fresh=bulk.mode==='new',choose=['shared','login'].includes(bulk.mode)
    newFields.hidden=!fresh
    existing.hidden=!choose
    for(const i of newFields.querySelectorAll('input'))i.disabled=!fresh
    $('[name=providerName]').required=fresh
    $('[name=provider]').disabled=!choose
    $('[name=provider]').required=choose
    hint.hidden=!fresh&&!choose
    hint.textContent=choose&&!data.accounts.length?'还没有主账号，请先创建一个账号。':
      bulk.mode==='login'?'仅记录登录来源。下方应用的昵称、ID、绑定和会员独立保存。':
      (fresh?'所选手机号和邮箱绑定主账号。':'没有另选绑定时沿用主账号。')+'应用昵称、ID 和到期日留空时沿用主账号，共用日期只提醒一次。'
  }
  mode.onchange=refresh
  for(const field of dialog.querySelectorAll('.rel-bulk [name^=provider]')){
    field.oninput=field.onchange=()=>bulk[field.name]=field.value
  }
  refresh()
}
function newProvider(f){
  const name=f.get('providerName').trim(),base=byName.get(name.toLowerCase())
  return {id:id(),name:base?.name||name,c:base?.c??(state.category>=0?state.category:uncategorized),
    user:f.get('providerUser').trim(),accountId:f.get('providerCode').trim(),links:[...bulk.links],
    date:f.get('providerDate'),remind:7,note:'',url:'',avatar:'',star:false,created:Date.now()}
}
