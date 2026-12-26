package ai.kollabor.notifications

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.util.Base64
import android.webkit.WebView
import androidx.appcompat.app.AppCompatActivity
import androidx.core.app.NotificationManagerCompat
import androidx.lifecycle.Lifecycle
import app.tauri.annotation.Command
import app.tauri.annotation.Permission
import app.tauri.annotation.PermissionCallback
import app.tauri.annotation.TauriPlugin
import app.tauri.plugin.Invoke
import app.tauri.plugin.JSObject
import app.tauri.plugin.Plugin
import com.google.android.gms.common.ConnectionResult
import com.google.android.gms.common.GoogleApiAvailabilityLight
import com.google.firebase.FirebaseApp
import com.google.firebase.messaging.FirebaseMessaging

@TauriPlugin(permissions = [Permission(strings = [Manifest.permission.POST_NOTIFICATIONS], alias = "notifications")])
class NotificationsPlugin(private val host: Activity) : Plugin(host) {
    private val handler = Handler(Looper.getMainLooper())
    private val pending = mutableSetOf<Invoke>()
    private var opened: Notes.Opened? = null
    private fun finish(invoke: Invoke, action: () -> Unit) {
        if (pending.remove(invoke)) action()
    }
    @Command fun available(invoke: Invoke) {
        val id = host.resources.getIdentifier("google_app_id", "string", host.packageName)
        val configured = id != 0 && host.getString(id).isNotBlank()
        invoke.resolve(JSObject().put("available", configured && GoogleApiAvailabilityLight.getInstance().isGooglePlayServicesAvailable(host) == ConnectionResult.SUCCESS))
    }
    @Command fun enable(invoke: Invoke) {
        host.runOnUiThread {
            pending.add(invoke)
            val prefs = host.getSharedPreferences("kollab-notifications", Activity.MODE_PRIVATE)
            if (Build.VERSION.SDK_INT >= 33 && !NotificationManagerCompat.from(host).areNotificationsEnabled() && !prefs.getBoolean("asked", false)) {
                prefs.edit().putBoolean("asked", true).apply()
                requestPermissionForAlias("notifications", invoke, "permissionResult")
            } else start(invoke)
        }
    }
    @PermissionCallback fun permissionResult(invoke: Invoke) { start(invoke) }
    private fun start(invoke: Invoke) {
        if (!pending.contains(invoke)) return
        if (!NotificationManagerCompat.from(host).areNotificationsEnabled()) {
            finish(invoke) { invoke.resolve() }; return
        }
        // The person may take any time to answer. Only Google's answer has a limit: without a connection it never comes.
        handler.postDelayed({ finish(invoke) { invoke.reject("Notifications could not start.") } }, 15000)
        try {
            host.getSharedPreferences("kollab-notifications", Activity.MODE_PRIVATE).edit().putBoolean("firebase-started", true).apply()
            FirebaseMessaging.getInstance().token.addOnCompleteListener { task ->
                if (!pending.contains(invoke)) return@addOnCompleteListener
                if (!task.isSuccessful || task.result.isNullOrBlank()) {
                    finish(invoke) { invoke.reject("Notifications could not start.") }
                } else try {
                    val key = Base64.encodeToString(Keys(host).get(), Base64.NO_WRAP)
                    finish(invoke) { invoke.resolve(JSObject().put("token", task.result).put("key", key)) }
                } catch (_: Exception) { finish(invoke) { invoke.reject("Notifications could not start.") } }
            }
        } catch (_: Exception) { finish(invoke) { invoke.reject("Notifications could not start.") } }
    }
    @Command fun openSettings(invoke: Invoke) {
        try {
            val intent = if (Build.VERSION.SDK_INT >= 26) Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, host.packageName)
                else Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", host.packageName, null))
            host.startActivity(intent); invoke.resolve()
        } catch (_: Exception) { invoke.reject("Settings unavailable.") }
    }
    @Command fun forget(invoke: Invoke) {
        host.runOnUiThread {
            pending.toList().forEach { finish(it) { it.reject("Notifications could not start.") } }
            try { Keys(host).forget() } catch (_: Exception) { }
            val prefs = host.getSharedPreferences("kollab-notifications", Activity.MODE_PRIVATE)
            try { if (prefs.getBoolean("firebase-started", false) && FirebaseApp.getApps(host).isNotEmpty()) FirebaseMessaging.getInstance().deleteToken() } catch (_: Exception) { }
            prefs.edit().remove("firebase-started").apply()
            NotificationManagerCompat.from(host).cancelAll()
            invoke.resolve()
        }
    }
    private fun readIntent(intent: Intent?) {
        val tap = Notes.tapped(host, intent) ?: return
        opened = tap
        trigger("opened", JSObject().put("session", tap.session))
    }
    override fun load(webView: WebView) {
        // The page can load after Kollab came to the front. Then the first onResume is gone already.
        Notes.inFront = (host as? AppCompatActivity)?.lifecycle?.currentState?.isAtLeast(Lifecycle.State.RESUMED) == true
        readIntent(host.intent)
    }
    override fun onNewIntent(intent: Intent) { readIntent(intent) }
    override fun onResume(activity: AppCompatActivity) { Notes.inFront = true }
    override fun onPause(activity: AppCompatActivity) { Notes.inFront = false }
    @Command fun takeOpened(invoke: Invoke) {
        val result = JSObject().put("session", opened?.session).put("approval", opened?.approval).put("answer", opened?.answer).put("at", opened?.at)
        opened = null
        invoke.resolve(result)
    }
}
