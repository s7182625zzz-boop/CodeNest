@file:Suppress("DEPRECATION","OVERRIDE_DEPRECATION")
package app.haoyu.offline

import android.app.*
import android.content.*
import android.content.res.Configuration
import android.graphics.Color
import android.hardware.biometrics.BiometricManager.Authenticators
import android.hardware.biometrics.BiometricPrompt
import android.net.Uri
import android.os.*
import android.view.*
import android.webkit.*
import android.widget.FrameLayout
import android.window.OnBackInvokedDispatcher
import org.json.JSONObject
import java.util.UUID

private const val ORIGIN = "https://appassets.androidplatform.net"
private const val PAGE = ORIGIN + "/index.html"
private const val PICK = 1
private const val EXPORT = 2
private const val VERIFY = 3
private const val NOTIFY = 4
private const val TRANSFER = 5
private data class Export(val id: Int, val content: String, val encrypted: Boolean)

class MainActivity : Activity() {
    private lateinit var web: WebView
    private lateinit var root: FrameLayout
    private val main = Handler(Looper.getMainLooper())
    private var pageReady = false
    private var auth: Pair<Int,()->Unit>? = null
    private var cancellation: CancellationSignal? = null
    private var chooser: ValueCallback<Array<Uri>>? = null
    private var export: Export? = null
    private var transferId = 0
    @Volatile private var lastEncrypted: Uri? = null
    private var notifyId = 0
    private var clipLabel = ""
    private var clipExpiry = 0L
    private val clipboard by lazy { getSystemService(CLIPBOARD_SERVICE) as ClipboardManager }

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        root = FrameLayout(this)
        web = WebView(this)
        root.addView(web)
        setContentView(root)
        if (Build.VERSION.SDK_INT >= 30) {
            window.setDecorFitsSystemWindows(false)
            root.setOnApplyWindowInsetsListener { v, insets ->
                val space = insets.getInsets(WindowInsets.Type.systemBars() or
                    WindowInsets.Type.displayCutout() or WindowInsets.Type.ime())
                v.setPadding(space.left,space.top,space.right,space.bottom)
                WindowInsets.CONSUMED
            }
            root.requestApplyInsets()
        }
        if (Build.VERSION.SDK_INT >= 33) {
            onBackInvokedDispatcher.registerOnBackInvokedCallback(OnBackInvokedDispatcher.PRIORITY_DEFAULT) { goBack() }
        }
        web.importantForAutofill = View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS
        web.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            allowFileAccess = false
            allowContentAccess = false
            mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
        }
        web.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, req: WebResourceRequest) = true
            override fun shouldInterceptRequest(view: WebView, req: WebResourceRequest): WebResourceResponse {
                if (req.isForMainFrame && req.method=="GET" && req.url.toString()==PAGE) {
                    return WebResourceResponse("text/html","UTF-8",assets.open("index.html"))
                }
                return WebResourceResponse("text/plain","UTF-8",403,"Blocked",emptyMap(),null)
            }
            override fun onPageFinished(view: WebView, url: String) { if (url==PAGE) themeChanged() }
        }
        web.webChromeClient = object : WebChromeClient() {
            override fun onShowFileChooser(view: WebView, callback: ValueCallback<Array<Uri>>, params: FileChooserParams): Boolean {
                if (view.url != PAGE || chooser != null) return false
                val mime = if (params.acceptTypes.any { it.startsWith("image/") }) "image/*" else "*/*"
                chooser = callback
                try {
                    startActivityForResult(Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
                        addCategory(Intent.CATEGORY_OPENABLE)
                        type = mime
                    },PICK)
                } catch(e: Exception) { chooser=null; callback.onReceiveValue(null) }
                return true
            }
        }
        web.addJavascriptInterface(Bridge(),"Haoyu")
        themeChanged()
        web.loadUrl(PAGE)
    }

    private fun paintBars(color: Int) {
        root.setBackgroundColor(color)
        if (Build.VERSION.SDK_INT < 35) {
            window.statusBarColor = color
            window.navigationBarColor = color
        }
        val flags = View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR or View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR
        val view = window.decorView
        view.systemUiVisibility = (view.systemUiVisibility and flags.inv()) or
            (if (Color.luminance(color) > 0.5f) flags else 0)
    }

    private fun themeChanged() {
        val dark = (resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK)==Configuration.UI_MODE_NIGHT_YES
        if (web.url==PAGE) web.evaluateJavascript("if(typeof appearance!='undefined')appearance.systemDark(" + dark + ")",null)
        else paintBars(Color.parseColor(if (dark) "#10141E" else "#F7F8FC"))
    }

    override fun onConfigurationChanged(config: Configuration) {
        super.onConfigurationChanged(config)
        themeChanged()
    }

    override fun onNewIntent(next: Intent) {
        super.onNewIntent(next)
        setIntent(next)
        openReminder()
    }

    private fun openReminder() {
        if (pageReady && intent.getBooleanExtra("reminders",false)) {
            intent.removeExtra("reminders")
            web.evaluateJavascript("if(!dialog.open && !readOnly)reminders()",null)
        }
    }

    override fun onStop() {
        if (pageReady) web.evaluateJavascript("backgroundMask()",null)
        super.onStop()
    }

    override fun onDestroy() {
        cancellation?.cancel()
        chooser?.onReceiveValue(null)
        web.removeJavascriptInterface("Haoyu")
        root.removeView(web)
        web.destroy()
        super.onDestroy()
    }

    override fun onBackPressed() = goBack()
    private fun goBack() {
        if (pageReady) web.evaluateJavascript("deviceBack()",null) else moveTaskToBack(true)
    }

    private fun reply(id: Int, value: Any? = null, error: String? = null) {
        val data = JSONObject().put("id",id).put("value",value).put("error",error).toString()
        main.post {
            if (!isDestroyed && web.url==PAGE) web.postWebMessage(WebMessage(data),Uri.parse(ORIGIN))
        }
    }
    private fun task(id: Int, error: String, work: ()->Any) {
        Store.worker.execute {
            try { reply(id,work()) } catch(e: Exception) { reply(id,error=error) }
        }
    }

    private inner class Bridge {
        @JavascriptInterface fun postMessage(raw: String) {
            if (raw.length > 42000000) return
            val message = runCatching { JSONObject(raw) }.getOrNull() ?: return
            val id = message.optInt("id")
            if (id<1) return
            val value = message.optString("value")
            main.post {
                if (isDestroyed || web.url != PAGE) return@post
                try { handle(id,message.getString("action"),value) }
                catch(e: Exception) { reply(id,error="未能完成此操作，请重试") }
            }
        }
    }
    private fun handle(id: Int, action: String, value: String) {
        val c = applicationContext
        when(action) {
            "appearance" -> {
                require(Regex("#[a-fA-F0-9]{6}").matches(value))
                paintBars(Color.parseColor(value))
                reply(id,true)
            }
            "load" -> task(id,"无法读取加密记录") { Store.read(c) }
            "write" -> task(id,"无法写入本机，请检查可用空间") { Store.write(c,value) }
            "verify" -> verify(id,value) { reply(id,true) }
            "copy" -> verify(id,"复制到剪贴板") { copy(value); reply(id,true) }
            "export" -> {
                val file = JSONObject(value)
                val name = file.getString("filename")
                val text = file.getString("text")
                require(name.length in 1..180 && '/' !in name && '\\' !in name)
                when {
                    name.endsWith(".haoyu") && text.startsWith("HAOYU-1\n") && text.length <= 21400000 ->
                        saveAs(id,name,text,"application/octet-stream")
                    name.endsWith(".json") && text.length <= 16000000 ->
                        verify(id,"导出含完整账号与绑定信息的明文备份") { saveAs(id,name,text,"application/json") }
                    name.endsWith(".ics") && text.startsWith("BEGIN:VCALENDAR") ->
                        saveAs(id,name,text,"text/calendar")
                    else -> error("format")
                }
            }
            "ready" -> { pageReady=true; reply(id,true); openReminder() }
            "locate-transfer" -> {
                val uri = checkNotNull(lastEncrypted)
                val send = Intent(Intent.ACTION_SEND).apply {
                    type="application/octet-stream"
                    putExtra(Intent.EXTRA_STREAM,uri)
                    clipData=ClipData.newRawUri("号屿加密迁移文件",uri)
                    addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                }
                startActivity(Intent.createChooser(send,"分享加密迁移文件"))
                reply(id,true)
            }
            "pick-transfer" -> {
                check(transferId==0)
                startActivityForResult(Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
                    type="*/*"
                    addCategory(Intent.CATEGORY_OPENABLE)
                },TRANSFER)
                transferId=id
            }
            "minimize" -> { reply(id,true); moveTaskToBack(true) }
            "tray-state" -> task(id,"未能读取通知设置") { Reminder.active(c) }
            "alerts" -> task(id,"未能设置提醒") { Reminder.refresh(c) }
            "reminder-time" -> task(id,"未能设置提醒时间") { Reminder.time(c,value) }
            "tray" -> {
                if (value=="1" && Build.VERSION.SDK_INT>=33 && !Reminder.allowed(c)) {
                    notifyId=id
                    requestPermissions(arrayOf(android.Manifest.permission.POST_NOTIFICATIONS),NOTIFY)
                } else task(id,"未能设置通知") { Reminder.enable(c,value=="1") }
            }
            "external" -> {
                val uri = Uri.parse(value)
                require(uri.scheme in listOf("http","https") && !uri.host.isNullOrBlank() && uri.userInfo==null)
                startActivity(Intent(Intent.ACTION_VIEW,uri).addCategory(Intent.CATEGORY_BROWSABLE))
                reply(id,true)
            }
            else -> reply(id,error="不支持此操作")
        }
    }
    override fun onRequestPermissionsResult(code: Int, permissions: Array<out String>, results: IntArray) {
        super.onRequestPermissionsResult(code,permissions,results)
        if (code==NOTIFY && notifyId>0) {
            task(notifyId,"未能设置通知") { Reminder.enable(applicationContext,true) }
            notifyId=0
        }
    }

    private fun saveAs(id: Int, name: String, text: String, mime: String) {
        check(export==null)
        val picker = Intent(Intent.ACTION_CREATE_DOCUMENT).apply {
            addCategory(Intent.CATEGORY_OPENABLE)
            type=mime
            putExtra(Intent.EXTRA_TITLE,name)
        }
        startActivityForResult(picker,EXPORT)
        export=Export(id,text,name.endsWith(".haoyu"))
    }
    override fun onActivityResult(code: Int, result: Int, response: Intent?) {
        super.onActivityResult(code,result,response)
        val uri = response?.data?.takeIf { result==RESULT_OK && it.scheme=="content" }
        when(code) {
            PICK -> {
                chooser?.onReceiveValue(uri?.let { arrayOf(it) })
                chooser=null
            }
            VERIFY -> verified(result==RESULT_OK)
            TRANSFER -> {
                val id=transferId
                transferId=0
                if (id==0) return
                if (uri==null) reply(id,false)
                else task(id,"无法读取，请选择本机的迁移文件或 JSON 备份") {
                    checkNotNull(contentResolver.openInputStream(uri)).bufferedReader(Charsets.UTF_8).use { input ->
                        val text=StringBuilder()
                        val buf=CharArray(8192)
                        while (true) {
                            val n=input.read(buf)
                            if (n<0) break
                            require(text.length+n<=21400000)
                            text.append(buf,0,n)
                        }
                        text.toString()
                    }
                }
            }
            EXPORT -> {
                val entry=export ?: return
                export=null
                if (uri==null) reply(entry.id,false)
                else task(entry.id,"保存失败，请重新选择文件夹") {
                    checkNotNull(contentResolver.openOutputStream(uri,"wt")).use { it.write(entry.content.toByteArray()) }
                    if (entry.encrypted) lastEncrypted=uri
                    true
                }
            }
        }
    }

    private fun verify(id: Int, reason: String, done: ()->Unit) {
        check(auth==null)
        val lock = getSystemService(KEYGUARD_SERVICE) as KeyguardManager
        if (!lock.isDeviceSecure) { reply(id,error="请先在手机系统中设置锁屏密码"); return }
        auth=Pair(id,done)
        try {
            if (Build.VERSION.SDK_INT>=30) {
                val prompt = BiometricPrompt.Builder(this).setTitle("号屿 · 身份验证").setSubtitle(reason.take(100))
                    .setAllowedAuthenticators(Authenticators.BIOMETRIC_STRONG or Authenticators.DEVICE_CREDENTIAL).build()
                val signal = CancellationSignal()
                cancellation = signal
                prompt.authenticate(signal,mainExecutor,object: BiometricPrompt.AuthenticationCallback() {
                    override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) = verified(true)
                    override fun onAuthenticationError(code: Int, message: CharSequence) = verified(false)
                })
            } else {
                startActivityForResult(checkNotNull(lock.createConfirmDeviceCredentialIntent("号屿",reason)),VERIFY)
            }
        } catch (e: Exception) { auth=null; throw e }
    }
    private fun verified(success: Boolean) {
        val current = auth ?: return
        auth = null
        cancellation = null
        if (!success) reply(current.first,error="未通过系统验证")
        else try { current.second() } catch(e: Exception) { reply(current.first,error="未能完成操作") }
    }
    private fun copy(value: String) {
        require(value.length in 1..512)
        clipLabel = "号屿-" + UUID.randomUUID().toString()
        val clip = ClipData.newPlainText(clipLabel,value)
        clip.description.extras = PersistableBundle().apply { putBoolean("android.content.extra.IS_SENSITIVE",true) }
        clipboard.setPrimaryClip(clip)
        clipExpiry = SystemClock.elapsedRealtime()+30000
        main.postDelayed({ cleanClipboard() },30000)
    }
    private fun cleanClipboard() {
        if (clipExpiry==0L || SystemClock.elapsedRealtime()<clipExpiry) return
        runCatching {
            val description = clipboard.primaryClipDescription ?: return
            if (description.label?.toString()==clipLabel) clipboard.clearPrimaryClip()
            clipExpiry=0
        }
    }
    override fun onWindowFocusChanged(focus: Boolean) {
        super.onWindowFocusChanged(focus)
        if (focus) cleanClipboard()
    }
}
