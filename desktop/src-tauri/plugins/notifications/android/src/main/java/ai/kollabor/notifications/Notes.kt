package ai.kollabor.notifications

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.os.Build
import android.util.Base64
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import org.json.JSONObject

object Notes {
    @Volatile var inFront = false
    fun show(context: Context, data: Map<String, String>) {
        if (inFront) return
        val key = Keys(context).peek() ?: return
        var title = "Kollab"
        var body = "An agent has news for you."
        var session: String? = null
        try {
            val json = JSONObject(openSeal(Base64.decode(data.getValue("sealed"), Base64.DEFAULT), key))
            require(json.getInt("v") == 1)
            require(json.getString("kind").isNotBlank())
            val t = json.getString("title").takeIf { it.isNotBlank() } ?: error("title")
            val b = json.getString("body").takeIf { it.isNotBlank() } ?: error("body")
            val s = json.getString("session").takeIf { it.isNotBlank() } ?: error("session")
            title = t; body = b; session = s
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
            if (session != null) it.putExtra("kollab.session", session)
            PendingIntent.getActivity(context, session?.hashCode() ?: 0, it, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        }
        val builder = NotificationCompat.Builder(context, "agents").setSmallIcon(R.drawable.notification_mark)
            .setContentTitle(title).setContentText(body).setStyle(NotificationCompat.BigTextStyle().bigText(body))
            .setAutoCancel(true).setContentIntent(pending).setPriority(NotificationCompat.PRIORITY_DEFAULT)
        if (session != null) builder.setGroup(session)
        try { manager.notify(session, 0, builder.build()) } catch (_: SecurityException) { }
    }
}
