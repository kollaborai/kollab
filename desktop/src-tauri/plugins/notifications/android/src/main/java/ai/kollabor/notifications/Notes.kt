package ai.kollabor.notifications

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.os.Build
import android.util.Base64
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import java.util.UUID
import org.json.JSONObject

object Notes {
    @Volatile var inFront = false
    data class Opened(val session: String, val approval: String?, val answer: String?, val at: Long)
    /** The chat of a tapped notification, once: Android hands over the same intent again when it brings Kollab back from the recent apps. */
    fun tapped(context: Context, intent: Intent?): Opened? {
        val session = intent?.getStringExtra("kollab.session") ?: return null
        val tap = intent.getStringExtra("kollab.tap") ?: return null
        val prefs = context.getSharedPreferences("kollab-notifications", Context.MODE_PRIVATE)
        if (tap == prefs.getString("tap", null)) return null
        prefs.edit().putString("tap", tap).apply()
        NotificationManagerCompat.from(context).cancel(session, 0)
        return Opened(session, intent.getStringExtra("kollab.approval"), intent.getStringExtra("kollab.answer"), intent.getLongExtra("kollab.at", 0L))
    }
    fun show(context: Context, data: Map<String, String>) {
        if (inFront) return
        val key = Keys(context).peek() ?: return
        var title = "Kollab"
        var body = "An agent has news for you."
        var session: String? = null
        var approval: String? = null
        try {
            val json = JSONObject(openSeal(Base64.decode(data.getValue("sealed"), Base64.DEFAULT), key))
            require(json.getInt("v") == 1)
            require(json.getString("kind").isNotBlank())
            val t = json.getString("title").takeIf { it.isNotBlank() } ?: error("title")
            val b = json.getString("body").takeIf { it.isNotBlank() } ?: error("body")
            val s = json.getString("session").takeIf { it.isNotBlank() } ?: error("session")
            title = t; body = b; session = s
            approval = json.optString("approval").takeIf { it.isNotBlank() }
        } catch (_: Exception) { }
        val manager = NotificationManagerCompat.from(context)
        if (!manager.areNotificationsEnabled()) return
        if (Build.VERSION.SDK_INT >= 26) {
            context.getSystemService(NotificationManager::class.java).createNotificationChannel(
                NotificationChannel("agents", "Agents", NotificationManager.IMPORTANCE_DEFAULT))
        }
        val launch = context.packageManager.getLaunchIntentForPackage(context.packageName)
        val pending = launch?.let {
            it.addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP)
            if (session != null) it.putExtra("kollab.session", session).putExtra("kollab.tap", UUID.randomUUID().toString())
            PendingIntent.getActivity(context, session?.hashCode() ?: 0, it, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        }
        val builder = NotificationCompat.Builder(context, "agents").setSmallIcon(R.drawable.notification_mark)
            .setContentTitle(title).setContentText(body).setStyle(NotificationCompat.BigTextStyle().bigText(body))
            .setAutoCancel(true).setContentIntent(pending).setPriority(NotificationCompat.PRIORITY_DEFAULT)
        if (approval != null && session != null && launch != null) {
            // Conservative bound until the actual press time can be captured reliably.
            val createdAt = System.currentTimeMillis()
            listOf("allow" to "Allow once", "deny" to "Deny").forEachIndexed { index, (answer, label) ->
                val actionIntent = Intent(launch).setAction("ai.kollabor.notifications.$answer.$approval")
                    .putExtra("kollab.session", session).putExtra("kollab.tap", UUID.randomUUID().toString())
                    .putExtra("kollab.approval", approval).putExtra("kollab.answer", answer).putExtra("kollab.at", createdAt)
                val actionPending = PendingIntent.getActivity(context, 31 * approval.hashCode() + index + 1, actionIntent, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
                builder.addAction(NotificationCompat.Action.Builder(0, label, actionPending)
                    .setAuthenticationRequired(true).build())
            }
        }
        try { manager.notify(session, 0, builder.build()) } catch (_: SecurityException) { }
    }
}
