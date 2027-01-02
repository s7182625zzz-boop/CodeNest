// Group for display only. Account IDs, links and backup keys keep their original values.
const serviceKey=a=>searchText(a.name).trim()
function groupServices(){
  const index=new Map()
  for(const a of data.accounts){
    const key=serviceKey(a)
    if(!index.has(key))index.set(key,[])
    index.get(key).push(a)
  }
  return index
}
function catalog(){
  const {library,filter,q}=state
  const index=groupServices()
  const search=accountSearch(q)
  const mine=[...index.values()].filter(rows=>rows.some(a=>(filter<0||a.c===filter)&&search(a)))
  const multi=mine.filter(rows=>rows.length>1)
  const all=choices(q,filter)
  const modes=[['mine','我的应用',mine.length],['multi','多账号',multi.length],['all','全部应用',all.length]]
  const saved=library==='multi'?multi:mine
  const categories=library==='all'?defaultGroups.slice(0,uncategorized):groups
  const used=new Set(data.accounts.map(a=>a.c))
  const tabs=modes.map(([key,label,n])=>`<button type="button" ${act('library-mode',key)} aria-pressed="${library===key}">${label}<span>${n}</span></button>`).join('')
  const category=(i,name)=>`<button type="button" ${act('library-category',i)} class="${filter===i?'active':''}" aria-pressed="${filter===i}">${esc(name)}</button>`
  const section=category(-1,'全部')+categories.map(([name],i)=>library==='all'||i===filter||used.has(i)?category(i,name):'').join('')
  const tile=app=>{
    const records=index.get(serviceKey(app))
    if(!records)return buttonApp(app,false,true)
    return `<button type="button" class="choice recorded" ${act('service',records[0].id)}>
      ${art(app,32)}<span>${esc(app.name)}</span><em aria-label="已存 ${records.length} 个账号">${records.length}</em></button>`
  }
  const card=rows=>{
    const a=rows[0]
    const names=[...new Set(rows.map(x=>groups[x.c][0]))]
    return `<button type="button" class="service-card" ${act('service',a.id)}>
      ${art(a,42)}<span class="service-name"><b>${esc(a.name)}</b><small>${esc(names.join(' · '))}</small></span>
      <span class="service-total ${rows.length>1?'many':''}">${rows.length} 个账号</span>${icon('chevron-right',16)}</button>`
  }
  const nothing=library==='all'?empty('没有找到应用','custom','自定义添加'):
    q||filter>=0?empty('没有匹配的应用','reset','清除搜索和筛选'):
    library==='multi'?empty('每个应用目前都只有一个账号','add','添加账号'):empty('还没有保存账号','add','添加账号')
  const strip=panel.querySelector('.catalog .chips')
  const offset=strip?.scrollLeft||0
  panel.innerHTML=`<div class="catalog">
    <div class="library-head"><div class="library-tabs" role="group" aria-label="应用范围">${tabs}</div>
      ${btn('custom','自定义应用','plus','','link-btn')}</div>
    <div class="chips">${section}</div>
    ${library==='all'?all.length?`<div class="appgrid">${all.map(tile).join('')}</div>`:nothing:
      saved.length?`<div class="service-grid">${saved.map(card).join('')}</div>`:nothing}
    </div>`
  const bar=panel.querySelector('.chips')
  bar.scrollLeft=filter===-1?0:offset
  $('#query').placeholder=library==='all'?'搜索应用库':'搜索应用、昵称、ID 或绑定'
}

function serviceDetails(app){
  const rows=groupServices().get(serviceKey(app))
  if(!rows)return
  let locked=onDevice,timer
  const contact=b=>`<button type="button" ${act('binding-view',b.id)}>
    ${icon(phone(b),16)}<span>${esc(b.label)}</span><span>${esc(visibleBinding(b.value,onDevice?locked:state.mask))}</span>${icon('chevron-right',15)}
  </button>`
  const item=a=>{
    const name=userLabel(a,'user',locked),code=userLabel(a,'accountId',locked)
    return `<section class="service-record">
      <div class="service-person">
        <button type="button" ${act('edit',a.id)}><span><b>${esc(name||'ID '+code)}</b>
          ${name&&code?`<small>ID ${esc(code)}</small>`:''}</span>${icon('pencil',16)}</button>
        ${ib('star',a.star?'取消收藏':'收藏','star',a.id,a.star?'starred':'')}
      </div>
      ${a.note?`<p>${icon(locked?'lock-keyhole':'book-open',15)}<span>${locked?'备注已隐藏':esc(a.note)}</span></p>`:''}
      <div class="service-links">${a.links.map(lookup).filter(Boolean).map(contact).join('')||'<small>未绑定</small>'}</div>
      ${a.date?`<button type="button" class="service-date ${needsReminder(a)?'due':''}" ${act('date',a.id)}>${icon('calendar-days',16)}会员到期日<span>${a.date.replaceAll('-','.')}</span>${icon('chevron-right',15)}</button>`:''}
    </section>`
  }
  show('同应用账号',`<div class="service-heading">${art(app,46)}<div><b>${esc(app.name)}</b><small>共 ${rows.length} 个账号</small></div>
    ${onDevice?'<button type="button" id="service-privacy" class="link-btn"></button>':rows.some(a=>a.accountId)?'<span id="service-id"></span>':''}</div>
    <div id="service-list"></div>`,btn('service-add','添加同应用账号','plus',app.id,'primary'))
  dialog.classList.add('organizer','service-sheet')
  const list=$('#service-list'),control=$('#service-privacy')
  function render(){
    list.innerHTML=rows.map(item).join('')
    if(control)control.textContent=locked?'验证查看':'立即隐藏'
    const slot=$('#service-id')
    if(slot)slot.innerHTML=idEye('service-id-mask')
  }
  render()
  if(control){
    function protect(){
      clearTimeout(timer)
      if(!locked&&control.isConnected){locked=true;render()}
    }
    control.addEventListener('protect',protect)
    dialog.addEventListener('close',protect,{once:true})
    control.onclick=()=>{
      if(!locked)return protect()
      verifyFor('查看此应用的账号与绑定 30 秒',()=>{
        if(document.hidden||!control.isConnected||!locked)return
        locked=false;render()
        timer=setTimeout(protect,30000)
      })
    }
  }else{
    const slot=$('#service-id')
    if(slot)slot.onclick=()=>{
      setIdHidden(!state.idHidden)
      render()
    }
  }
}

const recordFilters={
  multiple:{label:'同应用多账号',test:(a,index)=>index.get(serviceKey(a)).length>1},
  note:{label:'有备注',test:a=>!!a.note},
  missingId:{label:'未填 ID',test:a=>!effectiveAccount(a).accountId},
  star:{label:'已收藏',test:a=>a.star}
}
function filterForm(){
  const flags=Object.entries(recordFilters).filter(([key])=>key!=='star'||state.page!==2)
  const choice=(name,label,checked)=>`<label><input type="checkbox" name="${name}" ${checked?'checked':''}>${label}</label>`
  show('筛选账号',row('绑定方式',bindSelect(state.bind))+
    (state.category===-1?row('账号分类',catSelect(state.filter,true)):'')+
    `<div class="filter-choices">${flags.map(([key,o])=>choice(key,o.label,state.flags.includes(key))).join('')}
      ${choice('alertsOnly','当前需要续费提醒',state.alertsOnly)}</div>`,
    btn('unfilter','清除筛选','','','secondary')+submit('查看账号'))
  dialog.classList.add('organizer','filter-sheet')
  const values=f=>({bind:f.get('binding'),filter:f.has('category')?+f.get('category'):-1,
    alertsOnly:f.has('alertsOnly'),flags:flags.map(([key])=>key).filter(key=>f.has(key))})
  const form=$('#editor'),button=form.querySelector('[type=submit]')
  button.setAttribute('aria-live','polite')
  form.onchange=()=>{
    const draft={...state,...values(new FormData(form)),sort:0}
    const n=pick(results(true,true,draft),state.tab).length
    button.textContent=`查看 ${n} 个账号`
  }
  form.onchange()
  formSubmit(f=>{
    Object.assign(state,values(f))
    dismiss();identities();content()
  })
}
function activeFilters(period){
  const tags=[['period',period?periodLabel(period):''],['bind',state.bind?bindingLabel(state.bind):''],
    ['filter',state.filter>=0?groups[state.filter][0]:''],['alertsOnly',state.alertsOnly?'当前续费提醒':''],
    ...state.flags.map(key=>[key,recordFilters[key].label])]
  return `<div class="applied">${tags.filter(([,label])=>label).map(([key,label])=>btn('remove-filter',label,'x',key,'filter-tag','移除筛选，'+label)).join('')}
    ${btn('unfilter','清除筛选')}</div>`
}
function removeFilter(key){
  if(key==='period')agenda.period=''
  else if(key==='bind')state.bind=''
  else if(key==='filter')state.filter=-1
  else if(key==='alertsOnly')state.alertsOnly=false
  else state.flags=state.flags.filter(k=>k!==key)
  identities();content()
}
