package ai.kollabor.kollab

import android.graphics.Color
import android.os.Build
import android.os.Bundle
import android.os.Environment
import android.view.View
import android.view.WindowManager
import android.webkit.WebView
import androidx.activity.OnBackPressedCallback
import androidx.activity.SystemBarStyle
import androidx.activity.enableEdgeToEdge
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.webkit.WebViewCompat

class MainActivity : TauriActivity() {
  override fun onCreate(savedInstanceState: Bundle?) {
    // The PhoneLink page is dark: light status bar icons even in light mode, as on iOS (#369).
    enableEdgeToEdge(statusBarStyle = SystemBarStyle.dark(Color.TRANSPARENT))
    super.onCreate(savedInstanceState)
    // The app switcher shows no chat, terminal or file content, as the iOS cover does (#2152).
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) setRecentsScreenshotEnabled(false)
    fitOldWebView()
    // The web view keeps every photo from the camera here. A chat has its own copy (#3533).
    getExternalFilesDir(Environment.DIRECTORY_PICTURES)?.listFiles()?.forEach { it.delete() }
  }

  // Back closes what is open on the page. With nothing open the app goes to the background and keeps its connection.
  // Tauri's own answer ends the activity, and an app that is opened again while it still ends crashes (#3401).
  override fun onWebViewCreate(webView: WebView) {
    onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
      override fun handleOnBackPressed() {
        webView.evaluateJavascript("window.__KOLLAB_BACK__ && window.__KOLLAB_BACK__()") { closed ->
          if (closed != "true") moveTaskToBack(true)
        }
      }
    })
  }

  // Web views before 139 leave the page under the keyboard, and the oldest also under the status bar. From 139 on they
  // make the room themselves (#3411).
  private fun fitOldWebView() {
    val version = WebViewCompat.getCurrentWebViewPackage(this)?.versionName?.substringBefore('.')?.toIntOrNull()
    if (version == null || version >= 139) return
    val page = findViewById<View>(android.R.id.content)
    page.setBackgroundColor(Color.BLACK)
    ViewCompat.setOnApplyWindowInsetsListener(page) { view, insets ->
      val taken = insets.getInsets(
        WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout() or WindowInsetsCompat.Type.ime()
      )
      view.setPadding(taken.left, taken.top, taken.right, taken.bottom)
      WindowInsetsCompat.CONSUMED
    }
  }

  // Before Android 13 the switcher snapshot is taken as the app pauses: FLAG_SECURE blanks it,
  // and it comes off again on return so people can still take screenshots in the app.
  override fun onPause() {
    if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
    super.onPause()
  }

  override fun onResume() {
    super.onResume()
    if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) window.clearFlags(WindowManager.LayoutParams.FLAG_SECURE)
  }
}
