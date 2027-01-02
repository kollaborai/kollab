package ai.kollabor.notifications

import java.io.File
import java.util.Base64
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

class SealTest {
    private fun example(): ByteArray {
        val root = generateSequence(File(System.getProperty("user.dir"))) { it.parentFile }
            .first { File(it, "docs/features/phone-access.md").isFile }
        val text = File(root, "docs/features/phone-access.md").readText()
        val value = Regex("```text\\s+([A-Za-z0-9+/=]+)\\s+```").find(text.substringAfter("The sealed text is AES-256-GCM"))!!.groupValues[1]
        return Base64.getDecoder().decode(value)
    }
    @Test fun opensExampleAndRejectsInvalidSeals() {
        val key = ByteArray(32) { it.toByte() }
        val sealed = example()
        assertEquals("{\"v\":1,\"title\":\"Lapis\",\"body\":\"Finished: Fixed the login test.\",\"session\":\"sess_1\",\"kind\":\"finished\"}", openSeal(sealed, key))
        val changed = sealed.clone().also { it[20] = (it[20].toInt() xor 1).toByte() }
        assertThrows(Exception::class.java) { openSeal(changed, key) }
        assertThrows(Exception::class.java) { openSeal(sealed, ByteArray(32)) }
        assertThrows(Exception::class.java) { openSeal(ByteArray(27), key) }
    }
}
