import { onBackButtonPress } from "@tauri-apps/api/app";
import { closeFrontLayer, frontLayer, modals } from "@/ui/modals";

/**
 * En la aplicación de Android, «atrás» cierra lo que esté abierto encima antes de cambiar de
 * pantalla; en un navegador ya lo hace él. Solo se escucha mientras hay algo abierto: el resto
 * del tiempo lo lleva el sistema, con sus animaciones y su manera de salir.
 */
export function closeWithBack(): void {
  let listener: ReturnType<typeof onBackButtonPress> | null = null;
  function check() {
    const isOpen = frontLayer() !== null;
    if (isOpen === (listener !== null)) return;
    void listener?.then((one) => one.unregister());
    listener = isOpen
      ? onBackButtonPress(({ canGoBack }) => {
          if (!closeFrontLayer() && canGoBack) history.back();
        })
      : null;
  }
  // Los menús lo cuentan con un evento que no sube por el documento; las ventanas, en su lista.
  document.addEventListener("toggle", check, true);
  modals.subscribe(check);
}
