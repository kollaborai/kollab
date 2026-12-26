package ai.kollabor.notifications

import android.Manifest
import android.app.NotificationManager
import android.content.Intent
import android.os.Build
import android.util.Base64
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import java.security.SecureRandom
import java.util.UUID
import javax.crypto.Cipher
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class NotesTest {
    private val context = InstrumentationRegistry.getInstrumentation().targetContext
    private val manager get() = context.getSystemService(NotificationManager::class.java)
    private fun seal(key: ByteArray, title: String, approval: Boolean = false): Map<String, String> {
        val nonce = ByteArray(12).also { SecureRandom().nextBytes(it) }
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, SecretKeySpec(key, "AES"), GCMParameterSpec(128, nonce))
        val json = if (approval) """{"v":1,"title":"$title","body":"Approve?","session":"chat-1","kind":"approval","approval":"permission-1"}""" else """{"v":1,"title":"$title","body":"Finished","session":"chat-1","kind":"finished"}"""
        return mapOf("sealed" to Base64.encodeToString(nonce + cipher.doFinal(json.toByteArray()), Base64.NO_WRAP))
    }
    @Before fun setup() {
        if (Build.VERSION.SDK_INT >= 33) InstrumentationRegistry.getInstrumentation().uiAutomation
            .grantRuntimePermission(context.packageName, Manifest.permission.POST_NOTIFICATIONS)
        manager.cancelAll(); Keys(context).forget(); Notes.inFront = false
    }
    @After fun cleanup() { manager.cancelAll(); Keys(context).forget(); Notes.inFront = false }
    @Test fun showsReplacesFallsBackAndRespectsForegroundAndForgottenKey() {
        val keys = Keys(context)
        val key = keys.get()
        Notes.show(context, seal(key, "First"))
        var notes = manager.activeNotifications
        assertEquals(1, notes.size)
        assertEquals("First", notes[0].notification.extras.getString("android.title"))
        assertEquals("Finished", notes[0].notification.extras.getString("android.text"))
        if (Build.VERSION.SDK_INT >= 26) assertEquals("Agents", manager.getNotificationChannel("agents").name)
        Notes.show(context, seal(key, "Second"))
        notes = manager.activeNotifications
        assertEquals(1, notes.size)
        assertEquals("Second", notes[0].notification.extras.getString("android.title"))
        manager.cancelAll()
        Notes.show(context, mapOf("sealed" to "bad"))
        assertEquals("An agent has news for you.", manager.activeNotifications.single().notification.extras.getString("android.text"))
        manager.cancelAll()
        Notes.inFront = true
        Notes.show(context, seal(key, "Hidden"))
        assertEquals(0, manager.activeNotifications.size)
        Notes.inFront = false
        keys.forget()
        assertNull(keys.peek())
        Notes.show(context, seal(key, "Forgotten"))
        assertEquals(0, manager.activeNotifications.size)
    }
    @Test fun approvalHasTwoActionsAndOrdinaryNotesHaveNone() {
        val key = Keys(context).get()
        Notes.show(context, seal(key, "Approval", true))
        val actions = manager.activeNotifications.single().notification.actions
        assertEquals(listOf("Allow once", "Deny"), actions.map { it.title.toString() })
        assertNotEquals(actions[0].actionIntent, actions[1].actionIntent)
        manager.cancelAll()
        Notes.show(context, seal(key, "Finished"))
        assertTrue(manager.activeNotifications.single().notification.actions.isNullOrEmpty())
        val tap = Intent().putExtra("kollab.session", "chat-1").putExtra("kollab.tap", UUID.randomUUID().toString())
            .putExtra("kollab.approval", "permission-1").putExtra("kollab.answer", "deny")
        val before = System.currentTimeMillis()
        val opened = Notes.tapped(context, tap)!!
        assertEquals("permission-1", opened.approval)
        assertEquals("deny", opened.answer)
        assertTrue(opened.at >= before && opened.at <= System.currentTimeMillis())
        assertNull(Notes.tapped(context, Intent(tap)))
    }
    @Test fun aTapCountsOnce() {
        // Android hands the same intent over again when it brings Kollab back from the recent apps.
        val tap = Intent().putExtra("kollab.session", "chat-1").putExtra("kollab.tap", UUID.randomUUID().toString())
        assertEquals("chat-1", Notes.tapped(context, tap)?.session)
        assertNull(Notes.tapped(context, Intent(tap)))
        assertEquals("chat-1", Notes.tapped(context, Intent(tap).putExtra("kollab.tap", UUID.randomUUID().toString()))?.session)
        assertNull(Notes.tapped(context, Intent()))
        assertNull(Notes.tapped(context, null))
    }
}
