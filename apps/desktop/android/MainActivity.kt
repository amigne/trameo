// The activity of the Android application (#393). `tauri android init` generates the Android
// project at each build (`gen/android` is not kept), and scripts/android-apk.sh then puts
// this file in place of the generated MainActivity.kt.
//
// The window is drawn edge to edge (enforced from Android 15), so the page is kept out of
// the status bar, the navigation bar, a display cutout and the on-screen keyboard by giving
// the view that holds it these insets as padding. The areas behind the bars get the colour
// the page gives (`TrameoSystemBars`, apps/web/src/app/system-bars.ts), and icons that
// stay readable on it.
package io.github.amigne.trameo

import android.graphics.Color
import android.os.Build
import android.os.Bundle
import android.view.View
import android.view.WindowManager
import android.webkit.JavascriptInterface
import android.webkit.WebView
import androidx.activity.enableEdgeToEdge
import androidx.core.graphics.ColorUtils
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat

class MainActivity : TauriActivity() {
  override fun onCreate(savedInstanceState: Bundle?) {
    enableEdgeToEdge()
    super.onCreate(savedInstanceState)
    // Before Android 11, the keyboard is part of the insets only when the window resizes.
    @Suppress("DEPRECATION")
    window.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE)
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
      window.isNavigationBarContrastEnforced = false
    }
    val content = findViewById<View>(android.R.id.content)
    ViewCompat.setOnApplyWindowInsetsListener(content) { view, insets ->
      val bars = insets.getInsets(
        WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout(),
      )
      val keyboard = insets.getInsets(WindowInsetsCompat.Type.ime())
      view.setPadding(bars.left, bars.top, bars.right, maxOf(bars.bottom, keyboard.bottom))
      WindowInsetsCompat.CONSUMED
    }
  }

  override fun onWebViewCreate(webView: WebView) {
    webView.addJavascriptInterface(SystemBars(), "TrameoSystemBars")
  }

  private inner class SystemBars {
    /** The page's background, `#rrggbb`: behind the bars, with icons that suit it. */
    @JavascriptInterface
    fun setColor(color: String) {
      if (!Regex("#[0-9a-fA-F]{6}").matches(color)) return
      val background = Color.parseColor(color)
      val light = ColorUtils.calculateLuminance(background) > 0.5
      runOnUiThread {
        findViewById<View>(android.R.id.content).setBackgroundColor(background)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
          // Before Android 10, the navigation bar keeps a colour of its own.
          @Suppress("DEPRECATION")
          window.navigationBarColor = Color.TRANSPARENT
        }
        WindowCompat.getInsetsController(window, window.decorView).apply {
          isAppearanceLightStatusBars = light
          isAppearanceLightNavigationBars = light
        }
      }
    }
  }
}
