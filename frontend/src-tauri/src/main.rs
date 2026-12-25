// En Windows, la aplicación no abre además una ventana de consola.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

fn main() {
    atalaya_lib::run();
}
