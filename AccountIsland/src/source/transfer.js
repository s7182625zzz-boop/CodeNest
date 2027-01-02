// All platforms use the same file format. The transfer code never enters the file.
let reminderTime='09:00'
let hideTransferCode=null
let committingTransfer=false
dialog.addEventListener('cancel',e=>{if(committingTransfer)e.preventDefault()})
function timeSetting(){
  return '<label class="appearance">'+icon('clock-3',21)+'每日提醒时间<input id="alarm-time" aria-label="每日提醒时间" type="time" required value="'+esc(reminderTime)+'"></label>'
}
function wireTimeSetting(){
  const field=$('#alarm-time')
  field.onchange=async()=>{
    if(!field.reportValidity())return
    const value=field.value
    try{
      await nativeCall('reminder-time',value)
      reminderTime=value
      feedback(notificationsOn?'已更新提醒时间':'时间已保存，开启提醒后生效')
    }catch(e){field.value=reminderTime;feedback(e.message)}
  }
}
function deviceBack(){
  if(pop.offsetWidth){pop.hidePopover();return}
  if(dialog.open){dismiss();return}
  if(document.body.classList.contains('expanded')){document.body.classList.remove('expanded');return}
  if(!settingsPage.hidden){leaveSettings();return}
  if(state.q||state.bind||state.category!==-1||state.page||state.tab||state.filter!==-1||state.flags.length||state.alertsOnly){navigate(0);return}
  backgroundMask()
  nativeCall('minimize').catch(()=>{})
}
const transferAlphabet='ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
function newTransferCode(){
  return Array.from(crypto.getRandomValues(new Uint8Array(16)),v=>transferAlphabet[v&31]).join('')
}
function transferKey(code,salt,usage){
  if(!crypto.subtle)throw Error('请更新系统 WebView 后再试')
  const bytes=new TextEncoder().encode(code)
  return crypto.subtle.importKey('raw',bytes,'PBKDF2',false,['deriveKey']).then(pass=>
    crypto.subtle.deriveKey({name:'PBKDF2',salt,iterations:600000,hash:'SHA-256'},pass,
      {name:'AES-GCM',length:256},false,[usage]))
}
const transferHeader='HAOYU-1\n'
async function sealTransfer(raw,code){
  const bytes=new TextEncoder().encode(raw)
  if(bytes.length>16000000)throw Error('记录超过 16 MB')
  const salt=crypto.getRandomValues(new Uint8Array(16))
  const iv=crypto.getRandomValues(new Uint8Array(12))
  const key=await transferKey(code,salt,'encrypt')
  const body=new Uint8Array(await crypto.subtle.encrypt({name:'AES-GCM',iv},key,bytes))
  const chunks=[String.fromCharCode(...salt,...iv)]
  for(let i=0;i<body.length;i+=8192)chunks.push(String.fromCharCode(...body.subarray(i,i+8192)))
  return transferHeader+btoa(chunks.join(''))
}
async function openTransfer(text,code){
  if(!text.startsWith(transferHeader)||text.length>21400000)throw Error()
  const raw=atob(text.slice(transferHeader.length))
  if(raw.length<45||raw.length>16000044)throw Error()
  const bytes=new Uint8Array(raw.length)
  for(let i=0;i<raw.length;i++)bytes[i]=raw.charCodeAt(i)
  const key=await transferKey(code,bytes.subarray(0,16),'decrypt')
  const data=await crypto.subtle.decrypt({name:'AES-GCM',iv:bytes.subarray(16,28)},key,bytes.subarray(28))
  return validate(JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(data)))
}

function transferHome(){
  const from=isAndroid?'smartphone':'monitor',to=isAndroid?'monitor':'smartphone'
  const hasRecords=data.bindings.length+data.accounts.length+data.categories.length>0
  show('换机迁移',`<section class="transfer">
    <div class="route-art" aria-hidden="true">${icon(from,32)}<i></i>${icon('lock-keyhole',20)}<i></i>${icon(to,32)}</div>
    <h3>加密备份与换机</h3>
    <p>在 iPhone、安卓、Windows 和网页版之间传递文件。迁移码与文件请分开保存。</p>
    ${hasRecords?pref('upload','send-transfer','从这台设备导出',data.accounts.length+' 个账号 · '+data.bindings.length+' 个绑定方式') : ''}
    ${pref('folder-open','open-transfer','从另一台设备导入','选择 .haoyu 文件或原有 JSON 备份')}
    <input id="shift-file" type="file" ${phoneApp||isIOS?'':'accept=".haoyu,.json,application/json"'} hidden>
    <div class="tip">${icon('shield-check',19)}<span>导入前可以预览。默认合并，保留本机记录。备注、照片、分类、到期日和提前提醒天数会一起迁移。</span></div>
    </section>`)
  const file=$('#shift-file')
  $('[data-action=open-transfer]').onclick=async()=>{
    if(!isAndroid){file.click();return}
    try{
      const text=await nativeCall('pick-transfer')
      if(text!==false&&file.isConnected)readTransfer(new Blob([text]))
    }catch(e){if(file.isConnected)feedback(e.message)}
  }
  file.onchange=()=>{if(file.files[0])readTransfer(file.files[0])}
  if(hasRecords)$('[data-action=send-transfer]').onclick=()=>verifyFor('创建加密迁移文件',sendTransfer)
}
async function sendTransfer(){
  const form=$('#editor')
  const send=form.querySelector('[data-action=send-transfer]')
  if(!send||send.disabled)return
  send.disabled=true
  const code=newTransferCode()
  const filename='号屿-'+deltaDate(0)+'-'+Date.now().toString().slice(-5)+'.haoyu'
  try{
    feedback('正在加密，请选择文件保存位置…')
    const raw=exportable()
    if(!raw)return
    const text=await sealTransfer(raw,code)
    if(!dialog.open||!form.isConnected)return
    const saved=!onDevice||await nativeCall('export',JSON.stringify({filename,text}))
    if(!dialog.open||!form.isConnected)return
    if(!saved){feedback('已取消，未创建迁移文件');return}
    if(onDevice)backupMarked(raw)
    show(onDevice?'迁移文件已保存':'保存加密备份',`<section class="transfer">
      <h3>请先记下迁移码</h3>
      <p>${onDevice?'在另一台设备的「换机迁移」中选择刚保存的文件，输入下面的迁移码。':'记下迁移码，然后点「保存加密文件」。恢复时在「换机迁移」选择 .haoyu 文件。'}</p>
      <div class="pass-box"><code id="transfer-code"></code>
      <button type="button" class="secondary" id="transfer-copy"></button></div>
      <div class="tip">${icon('key-round',19)}<span>迁移码不会保存。请与文件分开保管。忘记后需在原设备重新导出。</span></div>
      </section>`,(isIOS?'':onDevice?btn('locate-transfer',isAndroid?'分享加密文件':'打开所在文件夹',isAndroid?'share-2':'folder-open','','secondary'):'<button type="button" class="primary" id="save-encrypted">保存加密文件</button>')+
      btn('close',onDevice?'我已记下':'完成','','',onDevice?'primary':'secondary'))
    if(onDevice&&!isIOS)$('[data-action=locate-transfer]').onclick=()=>nativeCall('locate-transfer').catch(e=>feedback(e.message))
    if(!onDevice)$('#save-encrypted').onclick=async()=>{
      const file=new File([text],filename,{type:'application/octet-stream'})
      try{
        if(phoneApp&&navigator.canShare?.({files:[file]}))await navigator.share({files:[file]})
        else download(text,file.type,filename)
        backupMarked(raw)
        feedback('请确认文件已保存，再关闭迁移码。')
      }catch(error){
        if(error.name!=='AbortError'){
          download(text,file.type,filename)
          feedback('已改用浏览器下载，请确认文件已保存。')
        }
      }
    }
    const field=$('#transfer-code'),copy=$('#transfer-copy')
    const display=()=>{
      field.textContent=code.match(/.{4}/g).join(' ')
      copy.textContent='复制迁移码'
      copy.onclick=()=>onDevice?copyRecord(code):hideTransferCode()
      if(!onDevice)copy.textContent='隐藏迁移码'
    }
    hideTransferCode=()=>{
      field.textContent='•••• •••• •••• ••••'
      copy.textContent=onDevice?'验证后查看':'再次查看'
      copy.onclick=()=>verifyFor('查看迁移码',display)
    }
    dialog.addEventListener('close',()=>{
      hideTransferCode=null
      field.textContent=''
      copy.onclick=null
    },{once:true})
    display()
  }catch(e){if(form.isConnected)feedback(e.message||'未能导出，请重试')}
  finally{send.disabled=false}
}
async function readTransfer(file){
  const current=$('#editor')
  try{
    if(!file.size||file.size>21400000)throw Error()
    const text=(await file.text()).replace(/^\uFEFF/,'')
    if(!current.isConnected)return
    if(!text.startsWith(transferHeader)){
      if(file.size>16000000)throw Error()
      return previewTransfer(validate(JSON.parse(text)))
    }
    show('输入迁移码',`<section class="transfer"><p>输入导出设备上显示的 16 位迁移码。</p>
      <label class="field">迁移码<input id="pass-input" autocomplete="off" spellcheck="false" autocapitalize="characters" placeholder="XXXX XXXX XXXX XXXX" maxlength="24" required></label></section>`,btn('transfer','返回','','','secondary')+submit('预览导入'))
    const form=$('#editor'),input=$('#pass-input'),button=form.querySelector('[type=submit]')
    input.focus()
    formSubmit(async()=>{
      const code=input.value.replace(/[\s-]/g,'').toUpperCase()
      if(code.length!==16||![...code].every(c=>transferAlphabet.includes(c)))return feedback('请检查 16 位迁移码')
      if(button.disabled)return
      button.disabled=true
      try{
        const records=await openTransfer(text,code)
        if(form.isConnected){input.value='';previewTransfer(records)}
      }catch{if(form.isConnected)feedback('迁移码不匹配或文件损坏，原有记录未改动')}
      finally{button.disabled=false}
    })
  }catch{feedback('无法识别文件，请选择号屿导出的迁移文件或 JSON 备份')}
}
function previewTransfer(incoming){
  const plan=mergeTransfer(data,incoming)
  const {merged,counts:c,differences}=plan
  const changed=c.added+c.categories+c.bindings
  show('导入预览',`<section class="transfer">
    <div class="transfer-counts">${[[c.added,'新增账号'],[c.same,'重复跳过'],[c.conflicts,'信息不同']].map(([n,t])=>'<div><b>'+n+'</b><span>'+t+'</span></div>').join('')}</div>
    <p>新增 ${c.bindings} 个绑定方式、${c.categories} 个分类。默认保留本机已有信息。</p>
    <label class="field">迁移方式<select id="merge-mode"><option value="merge">智能合并</option><option value="append">只补充新记录</option><option value="replace">完整换机</option></select></label>
    <div id="merge-tuning">${mergeOptions(plan)}
    ${c.conflicts?`<label class="field">以下账号信息不同<select id="conflict-rule"><option value="local">全部保留本机信息</option><option value="incoming">全部使用导入信息</option><option value="some" disabled>仅更新勾选的账号</option></select></label>
    ${comparisonList(differences)}
    <small class="diff-hint">勾选要更新的账号。箭头左侧是本机信息，右侧是导入信息。</small>`:''}
    </div><label class="option-line" id="replace-caution" hidden><input type="checkbox">确认替换本机账号、分类、绑定和最近删除的内容</label>
    <div class="tip">${icon('repeat-2',19)}<span id="result-count"></span></div>
    </section>`,btn('transfer','返回','','','secondary')+submit('确认合并'))
  renderComparisons(merged,differences)
  const form=$('#editor'),rule=$('#conflict-rule'),button=form.querySelector('[type=submit]')
  const boxes=Array.from(form.querySelectorAll('[name=replaceAccount]'))
  const method=$('#merge-mode'),caution=$('#replace-caution input')
  const update=()=>{
    const replace=method.value==='replace',tune=method.value==='merge'
    $('#merge-tuning').hidden=!tune
    $('#replace-caution').hidden=!replace
    if(!replace)caution.checked=false
    const both=tune&&$('#keep-both')?.checked
    for(const box of boxes)box.disabled=!!both
    if(rule)rule.disabled=!!both
    const checked=boxes.filter(x=>x.checked).length
    if(rule)rule.value=!checked?'local':checked===boxes.length?'incoming':'some'
    button.disabled=replace?!caution.checked:!changed&&!(tune&&(checked||extraSelection()))
    button.textContent=replace?'确认替换':button.disabled?'无需导入':tune?'确认合并':'确认补充'
    button.className=replace?'danger':'primary'
    $('#result-count').textContent='导入后共 '+(replace?incoming.accounts.length:merged.accounts.length+(both?plan.forkCount:0))+' 个账号。'+(replace?'仅保留文件里的记录与顺序。':'未选择更新的本机信息保持不变。')+'本次打开期间可在「数据安全」回退。'
  }
  if(rule)rule.onchange=()=>{
    boxes.forEach(x=>x.checked=rule.value==='incoming')
    update()
  }
  form.addEventListener('change',update)
  update()
  formSubmit(()=>{
    if(button.disabled)return
    verifyFor(method.value==='replace'?'替换本机记录':'确认合并迁移记录',async()=>{
      if(!form.isConnected||button.disabled)return
      const updates=differences.filter((_,i)=>boxes[i].checked)
      const result=method.value==='replace'?incoming:mergedResult(plan,updates,method.value==='append')
      await commitImport(result,method.value==='replace'?'已完成换机':'合并完成')
    })
  })
}

