# Lo que la página llama por su nombre (MainActivity.kt): al encoger la versión que se publica no se
# puede renombrar ni quitar.
-keepattributes RuntimeVisibleAnnotations
-keepclassmembers class io.github.rleonardodev.atalaya.** {
  @android.webkit.JavascriptInterface public <methods>;
}
