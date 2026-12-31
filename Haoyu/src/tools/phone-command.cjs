// Test the command copied from the bundled guide, never execute a downloaded response.
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const {spawn}=require('node:child_process')
const guide=fs.readFileSync('source/iphone/install.html','utf8')
const short=guide.match(/<textarea id="short-command"[^>]*>([^<]+)<\/textarea>/)[1]
assert.equal(short,'python3 -m http.server 49371 --bind 127.0.0.1')
const instructions=fs.readFileSync('../iPhone/README.md','utf8')
assert(instructions.includes(short))
const command=guide.match(/<textarea id="command"[^>]*>([^<]+)<\/textarea>/)[1]
assert(instructions.includes(command))
const installer=guide.match(/<textarea id="auto-command"[^>]*>([^<]+)<\/textarea>/)[1]
const archive=fs.readFileSync('Bindly.zip')
const checksum=bytes=>require('node:crypto').createHash('sha256').update(bytes).digest('hex')
function autoCommand(url,recovery){
  const input=recovery||archive
  assert(/^([0-9.]+):\d+$/.test(url.host))
  assert(/^\/[a-zA-Z0-9_-]{16}\/install\/(Bindly|Haoyu-Start)\.zip$/.test(url.pathname))
  assert.equal(url.pathname.endsWith('Haoyu-Start.zip'),!!recovery)
  const template=recovery?installer.replace('Bindly-','HaoyuStart-'):installer
  return template.replace('PACKAGE_HOST',url.host).replace('PACKAGE_PATH',url.pathname)
    .replace('PACKAGE_HASH',checksum(input)).replace('PACKAGE_LENGTH',String(input.length+1))
}
const base=path.resolve('tools/python-build')
const address='http://127.0.0.1:49371/'

async function start(layout,url,recovery){
  const input=recovery||archive
  const zipName=(recovery?'HaoyuStart-':'Bindly-')+checksum(input).slice(0,12)+'.zip'
  const script=(url?autoCommand(url,recovery):command).match(/^python3 -c "([^"\r\n]+)"$/)[1]
  const home=fs.mkdtempSync(path.join(base,'iphone-layout-'))
  const docs=path.join(home,'Documents')
  const payload=path.join(docs,'Bindly 2','Bindly')
  fs.mkdirSync(payload,{recursive:true})
  let cwd=home
  if(url){
    cwd=docs
    if(layout==='saved')fs.writeFileSync(path.join(docs,zipName),input)
    if(layout==='corrupt')fs.writeFileSync(path.join(docs,zipName),'wrong file')
  }else if(layout==='zip'){
    fs.copyFileSync('Bindly.zip',path.join(docs,'Bindly 2.zip'))
    // An existing unpacked installation must not hide the new download.
    fs.cpSync('Bindly-Local',payload,{recursive:true})
    fs.writeFileSync(path.join(payload,'index.html'),'<meta name="bindly-local" content="1">Old version')
  }else if(layout==='short'){
    cwd=path.join(home,'Downloads','Bindly 2')
    fs.cpSync('Bindly-Local',cwd,{recursive:true})
    fs.writeFileSync(path.join(home,'Downloads','backup.json'),'private')
    assert.deepEqual(fs.readdirSync(cwd).sort(),fs.readdirSync('Bindly-Local').sort())
  }else if(layout==='picked'){
    cwd=path.join(home,'Downloads','Bindly 2')
    fs.cpSync('Bindly-Local',cwd,{recursive:true})
    // A previous valid-looking install in Documents must not override the selected folder.
    fs.cpSync('Bindly-Local',payload,{recursive:true})
    fs.writeFileSync(path.join(payload,'index.html'),'<meta name="bindly-local">v=haoyu previous')
  }else if(layout!=='empty'){
    fs.cpSync('Bindly-Local',payload,{recursive:true})
    if(layout==='incomplete')fs.unlinkSync(path.join(payload,'sw.js'))
    if(layout==='wrong')fs.writeFileSync(path.join(payload,'index.html'),'Not the local app')
  }
  for(const dir of [cwd,docs,payload]){
    if(layout!=='short'||dir!==cwd)fs.writeFileSync(path.join(dir,'backup.json'),'private')
  }
  const args=layout==='short'?short.split(' ').slice(1):['-c',script]
  const python=spawn(path.resolve('Bindly/runtime/python.exe'),['-u',...args],{
    windowsHide:true,cwd,env:{...process.env,HOME:home,USERPROFILE:home,TEMP:home,TMP:home,TMPDIR:home}
  })
  let stderr='',stdout=''
  python.stderr.on('data',chunk=>{stderr+=chunk})
  async function stop(){
    if(python.pid&&python.exitCode===null&&python.signalCode===null){
      await new Promise(resolve=>{python.once('close',resolve);python.kill()})
    }
    if(path.dirname(home)===base&&/^iphone-layout-[a-zA-Z0-9]{6}$/.test(path.basename(home))){
      fs.rmSync(home,{recursive:true,force:true,maxRetries:5})
    }
  }
  let timer
  try{
    await new Promise((resolve,reject)=>{
      timer=setTimeout(()=>reject(Error('No startup message: '+stderr)),10000)
      python.once('error',reject)
      python.once('close',()=>reject(Error(stderr||'Service exited')))
      python.stdout.on('data',chunk=>{
        stdout+=chunk
        if(layout==='short'&&stdout.includes('Serving HTTP on 127.0.0.1 port 49371'))resolve()
        if(stdout.includes((url?'Haoyu OK ':'Bindly OK ')+address))resolve()
      })
    })
    if(url){
      assert.equal(stdout.includes('Downloading...'),layout==='direct')
      assert(input.equals(fs.readFileSync(path.join(docs,zipName))))
    }
    for(const name of ['',...fs.readdirSync('Bindly-Local')]){
      const response=await fetch(address+name,{signal:AbortSignal.timeout(4000)})
      assert.equal(response.status,200)
      const source=recovery&&(!name||name==='index.html')?'source/iphone/recover.html':path.join('Bindly-Local',name||'index.html')
      assert(fs.readFileSync(source).equals(Buffer.from(await response.arrayBuffer())))
    }
    assert.equal((await fetch(address+'backup.json')).status,404)
    assert.equal((await fetch(address+zipName)).status,404)
    console.log(layout,'startup command served only the app, root and all six files OK')
    return {stop}
  }catch(error){
    await stop()
    throw error
  }finally{clearTimeout(timer)}
}

async function check(){
  for(const layout of ['empty','incomplete','wrong']){
    await assert.rejects(async()=>{
      const phone=await start(layout)
      await phone.stop()
    },/Bindly missing/)
  }
  console.log('Missing, incomplete and unrelated app files refused before starting')
  for(const layout of ['short','zip','nested','picked']){
    const phone=await start(layout)
    await phone.stop()
  }
}
module.exports={command,short,start,autoCommand}
if(require.main===module)check()
