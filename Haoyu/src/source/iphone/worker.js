'use strict'
// Never cache redirects, login pages, API responses or a visitor's private records.
const root=self.registration.scope
const prefix='bindly-static:'+root+':'
const current=prefix+'__VERSION__'
const paths=/*STATIC_FILES*/
const home=new URL('./',root).href
const urlFor=name=>new URL(name==='index.html'?'./':name,root).href
const resources=new Set(paths.map(urlFor))
const embedded=/*LOCAL_ASSETS*/null
const release=/*FILE_UPDATES*/null

function packagedResponse(name){
  const [type,data]=embedded[name]
  const binary=atob(data)
  const body=new Uint8Array(binary.length)
  for(let i=0;i<binary.length;i++)body[i]=binary.charCodeAt(i)
  return new Response(body,{headers:{'Content-Type':type,'X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer'}})
}

// Some engines acknowledge a Cache.put() but cannot read it back on disk.
// Keep a single, versioned copy of the static files in IndexedDB in that case.
const fallbackName=prefix+'files'
async function storeOperation(mode,operation,name=fallbackName){
  const db=await new Promise((resolve,reject)=>{
    const request=indexedDB.open(name,1)
    request.onupgradeneeded=()=>request.result.createObjectStore('resources')
    request.onsuccess=()=>resolve(request.result)
    request.onerror=()=>reject(request.error)
  })
  try{
    return await new Promise((resolve,reject)=>{
      const tx=db.transaction('resources',mode)
      const request=operation(tx.objectStore('resources'))
      tx.onabort=()=>reject(tx.error)
      tx.oncomplete=()=>resolve(request?.result)
    })
  }finally{db.close()}
}
// The signed page lives in its own database. Neither updating nor repairing the
// bundled cache opens the account store. An interrupted write keeps the old page.
const releaseDB=prefix+'release'
async function decodeUpdate(bytes){
  if(!release||!(bytes instanceof ArrayBuffer)||bytes.byteLength<=64||bytes.byteLength>8000000)return null
  const publicKey=Uint8Array.from(atob(release.public),c=>c.charCodeAt(0))
  const key=await crypto.subtle.importKey('spki',publicKey,{name:'ECDSA',namedCurve:'P-256'},false,['verify'])
  const payload=new Uint8Array(bytes,64)
  const verified=await crypto.subtle.verify({name:'ECDSA',hash:'SHA-256'},key,new Uint8Array(bytes,0,64),payload)
  if(!verified)return null
  const file=JSON.parse(new TextDecoder().decode(payload))
  if(file.app!=='haoyu-ios-1'||!Number.isSafeInteger(file.stamp)||!/^[a-f0-9]{16}$/.test(file.version))return null
  if(typeof file.html!=='string'||!file.html.includes("const build='"+file.version+"'"))return null
  return file
}
async function savedUpdate(){
  if(!release)return null
  try{
    const saved=await storeOperation('readonly',s=>s.get('active'),releaseDB)
    if(!saved||saved.stamp<=release.stamp||saved.base!==release.base)return null
    const file=await decodeUpdate(saved.bytes)
    if(file&&file.base===release.base&&file.stamp===saved.stamp)return file
  }catch{}
  return null
}
async function handleUpdate({bytes,install}){
  const file=await decodeUpdate(bytes)
  if(!file)return {status:'invalid'}
  if(file.base!==release.base)return {status:'bootstrap'}
  const {version,stamp,base}=file
  const status=active=>{
    if(active.version===version)return 'same'
    return stamp<=active.stamp?'older':'ready'
  }
  const result={version,status:status((await savedUpdate())||release)}
  if(!install||result.status!=='ready')return result
  await storeOperation('readwrite',store=>{
    const req=store.get('active')
    req.onsuccess=()=>{
      const existing=req.result
      if(existing?.base===base&&existing.stamp>=stamp){result.status=status(existing);return}
      store.put({bytes,stamp,base,version},'active')
      result.status='installed'
    }
  },releaseDB)
  return result
}
async function readAsset(url){
  if(release&&url===home){
    const file=await savedUpdate()
    if(file)return new Response(file.html,{headers:{'Content-Type':'text/html; charset=utf-8','X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer'}})
  }
  const cached=await caches.match(url,{cacheName:current,ignoreVary:true}).catch(()=>null)
  if(cached)return cached
  const file=await storeOperation('readonly',store=>store.get(url)).catch(()=>null)
  return file?.version===current?new Response(file.bytes,{headers:file.headers}):null
}
async function complete(){
  const results=await Promise.all([...resources].map(readAsset))
  return results.every(Boolean)
}

async function preload(){
  const entries=await Promise.all(paths.map(async name=>{
    const url=urlFor(name)
    if(embedded)return [url,packagedResponse(name)]
    const response=await fetch(url,{cache:'reload',redirect:'error',credentials:'same-origin'})
    if(!response.ok||response.url!==url)throw Error('Unexpected response')
    if(name==='index.html'){
      if(!(await response.clone().text()).includes('<meta name="bindly-page" content="offline">'))throw Error('Unexpected page')
    }else if(name.endsWith('.png')){
      if(!response.headers.get('Content-Type')?.startsWith('image/png'))throw Error('Invalid icon')
    }else if((await response.clone().json()).short_name!=='号屿')throw Error('Invalid manifest')
    return [url,response]
  }))
  try{
    const cache=await caches.open(current)
    for(const [url,response] of entries)await cache.put(url,response.clone())
    const saved=await Promise.all([...resources].map(url=>cache.match(url,{ignoreVary:true})))
    if(saved.some(response=>!response))throw Error('Incomplete cache')
  }catch{
    const files=await Promise.all(entries.map(async ([url,response])=>{
      const headers=['content-type','content-security-policy','referrer-policy','x-content-type-options']
        .filter(name=>response.headers.has(name)).map(name=>[name,response.headers.get(name)])
      return [url,{version:current,headers,bytes:await response.arrayBuffer()}]
    }))
    await storeOperation('readwrite',store=>{
      store.clear()
      for(const [url,file] of files)store.put(file,url)
    })
    if(!await complete())throw Error('Offline files unavailable')
  }
  await self.skipWaiting()
}
self.addEventListener('install',e=>e.waitUntil(preload()))
self.addEventListener('activate',e=>e.waitUntil((async()=>{
  const stale=(await caches.keys().catch(()=>[])).filter(key=>key.startsWith(prefix)&&key!==current)
  await Promise.all(stale.map(key=>caches.delete(key)))
  await self.clients.claim()
})()))
self.addEventListener('fetch',event=>{
  const request=event.request
  if(request.method!=='GET')return
  const url=new URL(request.url)
  url.search=''
  const key=url.href===new URL('index.html',root).href?home:url.href
  if(!resources.has(key))return
  event.respondWith((async()=>{
    const cached=await readAsset(key)
    if(cached)return cached
    if(embedded)return packagedResponse(paths.find(name=>urlFor(name)===key))
    return fetch(request)
  })())
})
self.addEventListener('message',event=>{
  if(release&&event.data?.type==='iphone-update'&&event.ports[0]){
    const port=event.ports[0]
    event.waitUntil(handleUpdate(event.data).then(result=>port.postMessage(result))
      .catch(()=>port.postMessage({status:'failed'})))
    return
  }
  if(!['check-offline','repair-offline','installed-version'].includes(event.data)||!event.ports[0])return
  event.waitUntil((async()=>{
    if(event.data==='repair-offline')await preload()
    const saved=await complete()
    const info=event.data==='installed-version'&&saved
    event.ports[0].postMessage(info?((await savedUpdate())?.version||current.slice(prefix.length)):saved)
  })().catch(()=>event.ports[0].postMessage(false)))
})
