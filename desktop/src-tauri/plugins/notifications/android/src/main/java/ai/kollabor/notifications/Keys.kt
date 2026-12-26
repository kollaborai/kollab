package ai.kollabor.notifications

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyStore
import java.security.SecureRandom
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

class Keys(context: Context) {
    private val prefs = context.getSharedPreferences("kollab-notifications", Context.MODE_PRIVATE)
    private val alias = "kollab-notifications-seal"
    private fun store() = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
    companion object { private val lock = Any() }
    fun peek(): ByteArray? = synchronized(lock) {
        try {
            val bytes = Base64.decode(prefs.getString("key", null) ?: return@synchronized null, Base64.NO_WRAP)
            val key = store().getKey(alias, null) as? SecretKey ?: return@synchronized null
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, key, GCMParameterSpec(128, bytes.copyOfRange(0, 12)))
            cipher.doFinal(bytes.copyOfRange(12, bytes.size)).takeIf { it.size == 32 }
        } catch (_: Exception) { null }
    }
    fun get(): ByteArray = synchronized(lock) {
        peek()?.let { return@synchronized it }
        forget()
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        generator.init(KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build())
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, generator.generateKey())
        val bytes = ByteArray(32).also { SecureRandom().nextBytes(it) }
        check(prefs.edit().putString("key", Base64.encodeToString(cipher.iv + cipher.doFinal(bytes), Base64.NO_WRAP)).commit())
        bytes
    }
    fun forget() = synchronized(lock) {
        prefs.edit().remove("key").commit()
        store().deleteEntry(alias)
    }
}
