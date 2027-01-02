const defaultGroups = [
  ['娱乐','circle-play','#ac6ce8'],['办公','briefcase-business','#3a89e9'],
  ['生活','coffee','#2ab592'],['社交','messages-square','#6078ed'],
  ['其他','shapes','#f29547'],['未分类','folder-open','#8992a6']
]
const sourceTypes=[3,0,4,1,2,4,4,5]
const uncategorized=defaultGroups.length-1
const presets={
  game:['游戏','gamepad-2','#8354d5','#f0eaff'],work:['工作','briefcase-business','#326ada','#e8f0ff'],
  person:['个人','user-round','#169776','#e2f8ef'],study:['学习','book-open','#3379b5','#e8f6ff'],
  shop:['购物','shopping-bag','#dc7424','#fff1df'],media:['影音','circle-play','#d95383','#ffeaf2'],
  money:['金融','wallet','#c57517','#fff2d9'],trip:['旅行','plane','#347ec4','#e8f4ff'],
  transport:['出行','car','#037c9b','#def5fa'],health:['健康','heart-pulse','#d84c69','#ffe9f0'],
  food:['美食','utensils','#d36324','#ffefe5'],tools:['工具','wrench','#596884','#ecf0f7'],
  sports:['运动','dumbbell','#348241','#e8f6df'],music:['音乐','music','#9150ce','#f5eaff'],
  photo:['摄影','camera','#3876c7','#e5efff'],home:['家庭','house','#ce5f3f','#ffede5'],
  ai:['智能','bot','#634fcf','#eeedff'],news:['资讯','newspaper','#13897c','#e4f7f5'],
  mail:['邮箱','mail','#307ebc','#e6f3ff'],edu:['教育','graduation-cap','#966515','#fff2d4']
}
function validCover(value){
  return typeof value==='string' && (value==='' || (value.length<260000 && /^data:image\/jpeg;base64,\/9j\/[a-z0-9+/]+={0,2}$/i.test(value)))
}
function validAvatar(value){
  return typeof value==='string' && (value==='' || Object.hasOwn(presets,value) ||
    value.length<50000 && /^data:image\/jpeg;base64,\/9j\/[a-z0-9+/]+={0,2}$/i.test(value))
}
function safeWebsite(value){
  if(!value)return ''
  if(/[\s\\]/.test(value))return null
  try{
    const url=new URL(/^[a-z][\w+.-]*:/i.test(value)?value:'https://'+value)
    if(!['http:','https:'].includes(url.protocol)||url.username||url.password||!url.hostname)return null
    return url.href.length<=1024?url.href:null
  }catch{return null}
}
let groups=defaultGroups
function groupList(categories){
  return defaultGroups.concat(categories.map(({name,avatar})=>[name,avatar,'#8190ab']))
}
const apps = bundle.apps.map(a=>({...a,c:sourceTypes[a.c]}))
const byName = new Map(apps.map(app => [app.name.toLowerCase(),app]))
const KEY = 'bindly-demo-v1'
const dateString = t => [t.getFullYear(),String(t.getMonth()+1).padStart(2,'0'),String(t.getDate()).padStart(2,'0')].join('-')
function deltaDate(n){
  const t=new Date()
  t.setDate(t.getDate()+n)
  return dateString(t)
}
const days = d => d ? (Date.parse(d)-Date.parse(deltaDate(0)))/86400000 : Infinity
const reminderDays = [7,3,1,0,14,30,-1]
const hasDate = a => Boolean(a.date)
const soon = a => days(a.date)>=0 && days(a.date)<=7
const needsReminder = a => a.remind>=0 && days(a.date)>=0 && days(a.date)<=a.remind
const id = () => 'i'+Array.from(crypto.getRandomValues(new Uint32Array(3)),x=>x.toString(36)).join('')
const blankData = () => ({version:3,categories:[],bindings:[],accounts:[]})
const noteLimit=300
// The record's internal id never doubles as a platform's user-facing identifier.
const accountKey = a => JSON.stringify(a.accountId
  ? [a.name,'id',a.accountId]
  : [a.name,'nickname',a.user,[...a.links].sort(),a.parentId||''])
function sample(){
  const data=blankData()
  data.bindings=[
    {id:'main',label:'主用手机',value:'13800008621',style:0},
    {id:'personal',label:'个人邮箱',value:'linzhou@gmail.com',style:1},
    {id:'work',label:'工作手机',value:'18600003056',style:2}
  ]
  const rows=[
    ['微信','林舟',0,null,true],
    ['哔哩哔哩','林舟的放映室',1,3,true],
    ['网易云音乐','晚风与海',0,73,true],
    ['淘宝','小林同学',0,186],
    ['小红书','林舟在路上',2],
    ['腾讯视频','漫游计划',0,6],
    ['GitHub','linzhou-dev',1,null,true],
    ['京东','海盐拿铁',0,118],
    ['支付宝','林舟',0],
    ['ChatGPT','Lin Zhou',1,24,true],
    ['微信','林舟 · 工作',2],
    ['抖音','海风旅人',0],
    ['QQ','暮色微光',0],
    ['美团','小林',0,1],
    ['网易云音乐','lofi_studio',2],
    ['Notion','Lin Studio',1,65],
    ['Spotify','linz_music',1,18],
    ['百度网盘','快乐云朵',0,-4],
    ['高德地图','小林同学',0],
    ['飞书','林舟',2],
    ['豆包','林间风',2],
    ['知乎','岛屿',1],
    ['拼多多','小舟',0],
    ['滴滴出行','小林',0],
    ['招商银行','林舟',2],
    ['闲鱼','橘子汽水',0],
    ['微博','海风旅人',1],
    ['铁路12306','林舟',0],
    ['QQ音乐','海盐拿铁',0],
    ['钉钉','林舟',2],
    ['Google','Lin',1],
    ['YouTube','Bluesea',1]
  ]
  data.accounts=rows.map(([name,user,b,d,star=false],i)=>({
    id:'a'+i,name,c:byName.get(name.toLowerCase()).c,user,links:[data.bindings[b].id],
    date:d==null?'':deltaDate(d),remind:7,avatar:'',url:'',star,created:Date.now()-i*86400000
  }))
  return data
}
const isEmail = v=>v.includes('@')
function normalized(v){return isEmail(v)?v.trim().toLowerCase():v.replace(/[ ()-]/g,'')}
function validValue(v){
  return typeof v==='string' && v.length<=120 && (isEmail(v)?/^[^\s@]+@[^\s@.]+(?:\.[^\s@.]+)+$/.test(v):/^\+?\d{6,16}$/.test(normalized(v)))
}
function visibleBinding(v,mask=true){
  if(!mask)return v
  if(isEmail(v)){
    const [n,tail]=v.split('@')
    return n.slice(0,Math.min(3,Math.ceil(n.length/2)))+'***@'+tail
  }
  v=normalized(v)
  return v.slice(0,v.length>9?3:1)+' **** '+v.slice(v.length>9?-4:-2)
}
// Keep the display order in the file. This traversal is only for resolving
// references, including when a child appears earlier than its provider.
function relationOrder(accounts){
  const rows=new Map(accounts.map(a=>[a.id,a])),ordered=[],done=new Set()
  for(const start of accounts){
    const path=new Set()
    let a=start
    while(a&&!done.has(a.id)){
      if(path.has(a))throw Error('账号之间不能循环关联，请检查主账号')
      path.add(a)
      if(!a.parentId)break
      a=rows.get(a.parentId)
      if(!a)throw Error('关联的主账号不存在')
    }
    for(const item of [...path].reverse()){ordered.push(item);done.add(item.id)}
  }
  return ordered
}
function validate(raw,archived=false){
  function check(ok){if(!ok)throw Error('文件内容或格式不符合号屿备份规范')}
  function fields(obj,list){
    check(obj && typeof obj==='object' && !Array.isArray(obj))
    const keys = list.split(' ')
    check(Object.keys(obj).length===keys.length && keys.every(k=>Object.hasOwn(obj,k)))
  }
  function str(v,n,empty=false){
    check(typeof v==='string' && v.length<=n && v===v.trim() && (empty || v) && !/[\x00-\x1f]/.test(v))
  }
  const legacy=raw?.version===1
  fields(raw,legacy?'version bindings accounts':'version categories bindings accounts')
  check((legacy||raw.version===2||raw.version===3) && Array.isArray(raw.bindings) && Array.isArray(raw.accounts))
  const categories=legacy?[]:raw.categories
  check(Array.isArray(categories))
  const names=new Set(raw.version===3?defaultGroups.map(([name])=>name):[])
  for(const entry of categories){
    fields(entry,'name avatar')
    const {name,avatar}=entry
    check(validAvatar(avatar))
    str(name,16)
    check(!names.has(name.toLowerCase()))
    names.add(name.toLowerCase())
  }
  const bindIds=new Set(), values=new Set(), ids=new Set()
  function unique(set,v){
    check(typeof v==='string' && /^[A-Za-z0-9_-]{1,50}$/.test(v) && !set.has(v))
    set.add(v)
  }
  for (const b of raw.bindings){
    const images=Object.hasOwn(b,'avatar')||Object.hasOwn(b,'cover')
    fields(b,images?'id label value style avatar cover':'id label value style')
    if(images)check(validAvatar(b.avatar)&&validCover(b.cover))
    unique(bindIds,b.id)
    str(b.label,16)
    str(b.value,120)
    check(validValue(b.value) && !values.has(normalized(b.value)) && [0,1,2].includes(b.style))
    values.add(normalized(b.value))
  }
  for (const a of raw.accounts){
    const hasAccountId=raw.version===3&&Object.hasOwn(a,'accountId')
    const hasNote=raw.version===3&&Object.hasOwn(a,'note')
    const linked=raw.version===3&&Object.hasOwn(a,'parentId')
    if(linked)check(typeof a.parentId==='string'&&/^[A-Za-z0-9_-]{1,50}$/.test(a.parentId)&&['shared','login'].includes(a.relation))
    const current='id name c user links date remind avatar url star created'+(hasAccountId?' accountId':'')+(hasNote?' note':'')+(linked?' parentId relation':'')
    fields(a,legacy?'id name c user binding plan date star renew created':raw.version===2?'id name c user binding date remind avatar url star created':current)
    unique(ids,a.id)
    str(a.name,40)
    str(a.user,64,true)
    if(hasAccountId)str(a.accountId,120,true)
    if(hasNote)check(typeof a.note==='string'&&a.note.length<=noteLimit&&a.note===a.note.trim()&&!/[\x00-\x08\x0b-\x1f]/.test(a.note))
    if(legacy){
      str(a.plan,28,true)
      check(typeof a.renew==='boolean')
    }else{
      check(reminderDays.includes(a.remind)&&validAvatar(a.avatar))
      str(a.url,1024,true)
      check(safeWebsite(a.url)===a.url)
    }
    check(Number.isInteger(a.c)&&a.c>=0&&a.c<(raw.version===3?defaultGroups.length:legacy?7:8)+categories.length)
    if(raw.version<3)check(bindIds.has(a.binding))
    else check(Array.isArray(a.links)&&a.links.length===new Set(a.links).size&&a.links.every(id=>bindIds.has(id)))
    const base=byName.get(a.name.toLowerCase())
    check(!base || base.name===a.name)
    check(typeof a.star==='boolean' && Number.isSafeInteger(a.created))
    check(a.date==='' || (typeof a.date==='string' && /^\d{4}-\d\d-\d\d$/.test(a.date) && Number.isFinite(Date.parse(a.date)) && new Date(a.date).toISOString().slice(0,10)===a.date))
  }
  if(raw.version<3){
    const upgraded=blankData()
    upgraded.bindings=raw.bindings
    const ids=sourceTypes.slice()
    for(const group of categories){
      const index=defaultGroups.findIndex(([name])=>name===group.name)
      ids.push(index>=0?index:defaultGroups.length+upgraded.categories.push(group)-1)
    }
    upgraded.accounts=raw.accounts.map(({plan,renew,binding,...a})=>({remind:7,url:'',avatar:'',...a,links:[binding],c:ids[a.c]}))
    return upgraded
  }

  if(!archived)relationOrder(raw.accounts)
  return raw
}
function backup(data){
  const {version,categories,bindings,accounts}=data
  return JSON.stringify({version,categories:categories.map(({name,avatar})=>({name,avatar})),bindings:bindings.map(({id,label,value,style,avatar='',cover=''})=>({id,label,value,style,avatar,cover})),
    accounts:accounts.map(({id,name,c,user,accountId,note,links,date,remind,avatar,url,star,created,parentId,relation})=>({id,name,c,user,accountId:accountId||undefined,note:note||undefined,links,date,remind,avatar,url,star,created,parentId,relation}))},null,2)
}
function calendarEvent(a){
  const stamp=new Date().toISOString().replace(/[-:]/g,'').replace(/\.\d{3}/,'')
  const summary=a.name.replace(/[\\,;]/g,ch=>'\\'+ch)+' 会员续费提醒'
  const date=a.date.replaceAll('-','')
  const at=new Date(a.date+'T09:00:00')
  // Use a local floating time. If today's 09:00 has passed, schedule just ahead.
  if(at.getTime()<Date.now()+120000)at.setTime(Date.now()+120000)
  const start=dateString(at).replaceAll('-','')+'T'+at.toTimeString().slice(0,8).replaceAll(':','')
  const alarm=trigger=>['BEGIN:VALARM','ACTION:DISPLAY','DESCRIPTION:'+summary,'TRIGGER:'+trigger,'END:VALARM']
  const lines=['BEGIN:VCALENDAR','VERSION:2.0','PRODID:-//Bindly//Renewal//ZH','BEGIN:VEVENT',
    'UID:'+a.id+'-'+date+'@bindly.local','DTSTAMP:'+stamp,'DTSTART:'+start,'DURATION:PT15M','TRANSP:TRANSPARENT',
    'SUMMARY:'+summary,'DESCRIPTION:会员到期日 '+a.date+'。请前往官方 App 或官网自行续费。',
    ...(a.remind>0?alarm('-P'+a.remind+'D'):[]),...alarm('PT0M'),'END:VEVENT','END:VCALENDAR']
  const encoder=new TextEncoder()
  return lines.map(line=>{
    let column=0,folded=''
    for(const char of line){
      const bytes=encoder.encode(char).length
      if(column+bytes>75){folded+='\r\n ';column=1}
      folded+=char;column+=bytes
    }
    return folded
  }).join('\r\n')+'\r\n'
}
function moveBeforeOrAfter(items,src,dest){
  const from=items.findIndex(a=>a.id===src),to=items.findIndex(a=>a.id===dest)
  if(from>=0&&to>=0&&from!==to)items.splice(to,0,...items.splice(from,1))
}

