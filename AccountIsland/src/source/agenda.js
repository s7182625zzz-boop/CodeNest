const agenda={month:deltaDate(0).slice(0,7),period:'',sort:4,folded:prefValue('agenda-folded','0')==='1'}
const periodLabel=value=>{
  const [year,month,day]=value.split('-')
  return year+'年'+Number(month)+'月'+(day?Number(day)+'日':'')
}
// Anchor to the original calendar date. Clamp to the last day of a shorter month.
function addMonths(value,months){
  const [year,month,day]=value.split('-').map(Number)
  const end=new Date(year,month+months,0,12)
  if(end.getFullYear()<1000||end.getFullYear()>9999)return ''
  end.setDate(Math.min(day,end.getDate()))
  return dateString(end)
}
function changeAgenda(step){
  const value=step==='today'?deltaDate(0):addMonths(agenda.month+'-01',Number(step))
  if(!value)return
  agenda.month=value.slice(0,7)
  agenda.period=step==='today'?'':agenda.month
  state.tab=1
  content()
  hero.querySelector('[data-action=agenda-change][data-arg="'+step+'"]')?.focus({preventScroll:true})
}
function pickPeriod(value){
  agenda.month=value.slice(0,7)
  agenda.period=agenda.period===value?'':value
  state.tab=1
  content()
  hero.querySelector('[data-action=agenda-pick][data-arg="'+value+'"]')?.focus({preventScroll:true})
}
function toggleAgenda(){
  agenda.folded=!agenda.folded
  setPref('agenda-folded',agenda.folded?'1':'0')
  content()
  hero.querySelector('[data-action=agenda-fold]').focus({preventScroll:true})
}
function renderAgenda(rows){
  const {month,period,folded}=agenda
  const [year,num]=month.split('-').map(Number)
  const start=(new Date(year,num-1,1,12).getDay()+6)%7
  const length=new Date(year,num,0,12).getDate()
  const today=deltaDate(0)
  const counts=new Map()
  let total=0
  for(const a of rows){
    counts.set(a.date,(counts.get(a.date)||0)+1)
    if(a.date.startsWith(month))total++
  }
  const dates=Array.from({length},(_,i)=>{
    const date=month+'-'+String(i+1).padStart(2,'0')
    const n=counts.get(date)||0
    const selected=period===date
    return `<button type="button" ${act('agenda-pick',date)} class="day-tile"
      ${i===0?'style="grid-column:'+(start+1)+'"':''} ${date===today?'aria-current="date"':''}
      aria-label="${periodLabel(date)}，${n} 个到期账号" aria-pressed="${selected}" ${!n?'disabled':''}>
      <span>${i+1}</span>${n?`<i aria-hidden="true">${'<s></s>'.repeat(Math.min(n,3))}</i>`:''}
    </button>`
  }).join('')
  const next=rows.filter(a=>a.date>=today).sort((a,b)=>a.date.localeCompare(b.date)).slice(0,4)
  const selected=period===month
  hero.innerHTML=`<section class="agenda ${folded?'is-folded':''}" aria-label="到期日历">
    <div class="agenda-main">
      <div class="month-head">
        <button class="month-title" type="button" ${act('agenda-fold')} aria-expanded="${!folded}" aria-controls="month-grid">
          ${periodLabel(month)}${icon('chevron-down',16)}
        </button>
        <button type="button" class="month-count" ${act('agenda-pick',month)} aria-pressed="${selected}" aria-label="筛选${periodLabel(month)}，共 ${total} 个到期账号">${total} 项</button>
        ${ib('agenda-change','上个月','chevron-left','-1','month-prev')}
        ${btn('agenda-change','今天','','today','month-today')}
        ${ib('agenda-change','下个月','chevron-right','1')}
      </div>
      <div id="month-grid" ${folded?'hidden':''}>
        <div class="week-labels" aria-hidden="true">${[...'一二三四五六日'].map(day=>`<span>${day}</span>`).join('')}</div>
        <div class="month-dates">${dates}</div>
      </div>
    </div>
    <div class="next-renewals" ${folded?'hidden':''}>
      <div><h2>接下来到期</h2>${btn('calendar-all','导出日历','calendar-days','','link-btn')}</div>
      ${next.map(a=>`<button type="button" ${act('date',a.id)}>
        ${art(a,35)}<span><b>${esc(a.name)}</b><small>${esc(identityLine(a))}</small></span>
        <em class="${needsReminder(a)?'near':''}">${a.date.replaceAll('-','.')}</em>${icon('chevron-right',16)}
      </button>`).join('')||'<p class="batch-caption">当前没有接下来的到期记录。</p>'}
    </div>
  </section>`
  // Only react to a clear one-finger horizontal swipe inside the calendar.
  const grid=$('.agenda-main')
  let startTouch
  grid.ontouchstart=e=>{startTouch=e.touches.length===1?e.touches[0]:null}
  grid.ontouchcancel=()=>{startTouch=null}
  grid.ontouchend=e=>{
    if(!startTouch||e.touches.length)return
    const dx=e.changedTouches[0].clientX-startTouch.clientX,dy=e.changedTouches[0].clientY-startTouch.clientY
    startTouch=null
    if(Math.abs(dx)<54||Math.abs(dx)<Math.abs(dy)*1.6)return
    if(e.cancelable)e.preventDefault()
    changeAgenda(dx<0?'1':'-1')
  }
}
function editRenewal(a){
  const base=a.date&&days(a.date)>=0?a.date:deltaDate(0)
  const before={date:a.date,remind:a.remind}
  const compactHint='按'+(base===deltaDate(0)?'今天':'原到期日')+' '+base.replaceAll('-','.')+' 推算'
  const shortcuts=[[1,'1 个月'],[3,'3 个月'],[12,'1 年']]
  show('会员到期日',`<div class="renewal-subject">${art(a,46)}
      <div><b>${esc(a.name)}</b><small>${esc(identityLine(a))}</small></div>
      ${btn('edit','账号详情','',a.id,'link-btn')}
    </div>
    ${a.relation==='shared'?`<p class="batch-caption">留空沿用主账号日期${effectiveAccount(get(a.parentId)).date?'（'+effectiveAccount(get(a.parentId)).date+'）':''}，只提醒一次。填写后为此应用单独提醒。</p>`:''}
    <label class="renewal-date"><span>到期日</span>${dateField('date',a.date,'aria-label="到期日"')}</label>
    <div class="date-shortcuts">${shortcuts.map(([n,label])=>`<button type="button" data-months="${n}"
      aria-pressed="false" ${!addMonths(base,n)?'disabled':''}>＋${label}</button>`).join('')}</div>
    <p class="batch-caption">${compactHint}，请核对官方显示的日期。</p>
    <div class="renewal-reminder">
      <label><input type="checkbox" name="remindOn" ${a.date&&a.remind>=0?'checked':''}>续费提醒</label>
      <select name="remind" aria-label="提醒时间">${reminderDays.filter(n=>n>=0).map(n=>option(n,n?'提前 '+n+' 天':'到期当天',n===(a.remind<0?7:a.remind))).join('')}</select>
    </div>
    <button type="button" ${act('calendar',a.id)} class="calendar-save calendar-action">${icon('calendar-days',19)}导出日历提醒</button>
    <p class="batch-caption calendar-hint">${onDevice?'请在设置中开启系统或托盘提醒，也可以导出日历。':'关闭网页后需要提醒，请将导出的文件添加到系统日历。'}请自行前往官方渠道续费。</p>`,
    '<button type="button" id="clear-date" class="link-btn">清除日期</button>'+cancel()+submit('保存'))
  dialog.classList.add('organizer','renewal-editor')
  const date=$('#editor [name=date]'),toggle=$('#editor [name=remindOn]'),time=$('#editor [name=remind]')
  const controls=[...document.querySelectorAll('[data-months]')]
  let hasValue=!!date.value
  function refresh(){
    if(!date.value)toggle.checked=false
    else if(!hasValue)toggle.checked=true
    hasValue=!!date.value
    toggle.disabled=!hasValue
    time.hidden=!toggle.checked
    $('#clear-date').hidden=!hasValue
    $('.calendar-save').hidden=!toggle.checked||!date.validity.valid||days(date.value)<0
    $('.calendar-hint').hidden=!toggle.checked
    for(const btn of controls)btn.setAttribute('aria-pressed',String(hasValue&&addMonths(base,+btn.dataset.months)===date.value))
  }
  for(const btn of controls)btn.onclick=()=>{date.value=addMonths(base,+btn.dataset.months);refresh()}
  $('#clear-date').onclick=()=>{date.value='';refresh()}
  date.oninput=toggle.onchange=refresh
  refresh()
  formSubmit(()=>{
    const patch={date:date.value,remind:toggle.checked?+time.value:-1}
    if(patch.date===before.date&&patch.remind===before.remind){dismiss();return}
    changeAccount(a,patch,patch.date?'已更新到期日 · '+patch.date.replaceAll('-','.'):'已清除到期日')
  })
}
