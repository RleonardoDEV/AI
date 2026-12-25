//! Atalaya como aplicación de escritorio y móvil.
//!
//! Es la misma interfaz que en el navegador, dentro de una ventana del sistema. Aquí solo hay
//! lo que una página no puede hacer: guardar un fichero donde se elija, abrir los enlaces en
//! el navegador, recordar el tamaño de la ventana y no arrancar dos veces.

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let mut builder = tauri::Builder::default();

    #[cfg(desktop)]
    {
        use tauri::Manager;
        // Tiene que ir la primera: si ya hay una ventana abierta, se trae delante y se sale.
        builder = builder
            .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
                if let Some(window) = app.get_webview_window("main") {
                    let _ = window.unminimize();
                    let _ = window.set_focus();
                }
            }))
            .plugin(tauri_plugin_window_state::Builder::default().build());
    }

    builder
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_fs::init())
        .plugin(tauri_plugin_opener::init())
        .run(tauri::generate_context!())
        .expect("no se ha podido abrir la ventana de Atalaya");
}
