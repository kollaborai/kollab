package ai.kollabor.notifications

import javax.crypto.Cipher
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec

fun openSeal(sealed: ByteArray, key: ByteArray): String {
    require(key.size == 32 && sealed.size >= 28)
    val cipher = Cipher.getInstance("AES/GCM/NoPadding")
    cipher.init(Cipher.DECRYPT_MODE, SecretKeySpec(key, "AES"), GCMParameterSpec(128, sealed.copyOfRange(0, 12)))
    return cipher.doFinal(sealed.copyOfRange(12, sealed.size)).toString(Charsets.UTF_8)
}
