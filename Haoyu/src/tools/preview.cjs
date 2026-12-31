const path=require('node:path')
const {pathToFileURL}=require('node:url')
const {chromium}=require(process.env.PW_PATH||'playwright-core')
async function open(callback,seed=true){
 const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',headless:true})
 try{
   const p=await browser.newPage({viewport:{width:1440,height:950},offline:true})
   const errors=[]
   p.on('pageerror',e=>{console.error(e);errors.push(e)})
   p.on('console',m=>{if(m.type()==='error'){console.log(m.text().slice(0,200));errors.push(m.text())}})
   p.setDefaultTimeout(3500)
   await p.goto(pathToFileURL(path.resolve('index.html')).href)
   if(seed){
     await p.locator('.get-started [data-action=sample]').click()
     await p.locator('#editor [type=submit]').click()
     await p.reload()
   }
   await callback(p)
   if(errors.length)throw Error(errors.length+' browser errors')
 }finally{await browser.close()}
}
module.exports=open
if(require.main===module)open(async p=>{
 for (const [width,height] of [[1440,950],[1280,800],[390,844],[1024,760]]){
    await p.setViewportSize({width,height})
    await p.screenshot({path:`previews/preview-${width}.png`})
 }
 console.log((await p.locator('body').innerText()).slice(0,280))
 await p.click('[data-action=add]')
 await p.screenshot({path:'previews/preview-picker.png'})
})

