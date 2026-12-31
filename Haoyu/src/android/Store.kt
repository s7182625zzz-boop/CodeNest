package app.haoyu.offline

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.AtomicFile
import org.json.JSONObject
import java.io.File
import java.security.KeyStore
import java.util.concurrent.Executors
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

object Store {
    val worker = Executors.newSingleThreadExecutor()
    private const val ALIAS = "haoyu.vault.1"
    private const val MAX = 16000000
    private fun vault(context: Context) = AtomicFile(File(context.noBackupFilesDir, "accounts.bin"))

    private fun key(create: Boolean): SecretKey {
        val keys = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        val current = keys.getKey(ALIAS, null)
        if (current != null) return current as SecretKey
        check(create)
        val spec = KeyGenParameterSpec.Builder(ALIAS,
            KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
            .setKeySize(256).setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build()
        return KeyGenerator.getInstance("AES","AndroidKeyStore").apply { init(spec) }.generateKey()
    }

    fun read(context: Context): String {
        val file = vault(context)
        if (!file.baseFile.exists() && !File(file.baseFile.path + ".bak").exists()) return ""
        val bytes = file.readFully()
        require(bytes.size in 29..(MAX+28))
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE,key(false),GCMParameterSpec(128,bytes,0,12))
        return String(cipher.doFinal(bytes,12,bytes.size-12),Charsets.UTF_8)
    }

    fun write(context: Context, value: String): Boolean {
        val bytes = value.toByteArray()
        require(bytes.size in 1..MAX)
        val obj = JSONObject(value)
        val hasRecent = obj.has("recent")
        require(obj.getInt("version")==3 && obj.length()==(if (hasRecent) 5 else 4))
        for (k in listOf("categories","bindings","accounts")) obj.getJSONArray(k)
        if (hasRecent) {
            val recent = obj.getJSONArray("recent")
            for (i in 0 until recent.length()) {
                val entry = recent.getJSONObject(i)
                require(entry.length()==3 && entry.getLong("when")>=0 && entry.getInt("position")>=0)
                entry.getJSONObject("account")
            }
        }
        val file = vault(context)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE,key(!file.baseFile.exists()))
        require(cipher.iv.size==12)
        val encrypted = cipher.doFinal(bytes)
        val out = file.startWrite()
        try {
            out.write(cipher.iv)
            out.write(encrypted)
            file.finishWrite(out)
        } catch (error: Exception) {
            file.failWrite(out)
            throw error
        }
        return true
    }
}
