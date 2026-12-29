package io.github.rleonardodev.atalaya

import android.content.res.Configuration
import android.os.Bundle
import android.view.View
import android.webkit.JavascriptInterface
import android.webkit.WebView
import androidx.activity.enableEdgeToEdge
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat

class MainActivity : TauriActivity() {
  override fun onCreate(savedInstanceState: Bundle?) {
    enableEdgeToEdge()
    super.onCreate(savedInstanceState)
    leaveRoomForTheSystem()
  }

  override fun onWebViewCreate(webView: WebView) {
    super.onWebViewCreate(webView)
    webView.addJavascriptInterface(SystemBars(), "SystemBars")
  }

  /**
   * Android dibuja la página por debajo de sus barras y del teclado, y no todas las versiones de
   * su navegador se lo dicen a la página. El sitio se deja aquí, igual en todas.
   */
  private fun leaveRoomForTheSystem() {
    val content = findViewById<View>(android.R.id.content)
    ViewCompat.setOnApplyWindowInsetsListener(content) { view, insets ->
      val taken = insets.getInsets(
        WindowInsetsCompat.Type.systemBars() or
          WindowInsetsCompat.Type.displayCutout() or
          WindowInsetsCompat.Type.ime()
      )
      view.setPadding(taken.left, taken.top, taken.right, taken.bottom)
      WindowInsetsCompat.CONSUMED
    }
  }

  /**
   * Ese sitio va del color de la página, y sus iconos, del contrario. Lo dice ella (src/lib/theme.ts)
   * porque el tema puede elegirse en la aplicación y cambiar con ella abierta.
   */
  private inner class SystemBars {
    @JavascriptInterface
    fun setDark(isDark: Boolean) = runOnUiThread {
      val night = if (isDark) Configuration.UI_MODE_NIGHT_YES else Configuration.UI_MODE_NIGHT_NO
      val themed = Configuration(resources.configuration).apply {
        uiMode = (uiMode and Configuration.UI_MODE_NIGHT_MASK.inv()) or night
      }
      window.decorView.setBackgroundColor(createConfigurationContext(themed).getColor(R.color.background))
      WindowCompat.getInsetsController(window, window.decorView).run {
        isAppearanceLightStatusBars = !isDark
        isAppearanceLightNavigationBars = !isDark
      }
    }
  }
}
