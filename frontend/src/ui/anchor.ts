// Donde el navegador no sabe anclar con CSS, se coloca a mano junto a su botón. Sin esto el
// menú aparecería en mitad de la ventana.

const canAnchor = globalThis.CSS?.supports?.("position-area: block-end") ?? false;

export function placeByHand(panel: HTMLElement, anchor: Element | null, align = "start"): void {
  if (canAnchor || !anchor) return;
  const at = anchor.getBoundingClientRect();
  const { offsetWidth: width, offsetHeight: height } = panel;
  const below = at.bottom + height + 8 <= innerHeight || at.top < height + 8;
  const left =
    align === "end" ? at.right - width : align === "center" ? (at.left + at.right - width) / 2 : at.left;
  Object.assign(panel.style, {
    position: "fixed",
    inset: "auto",
    margin: "0",
    top: `${align === "up" || !below ? Math.max(4, at.top - height - 4) : at.bottom + 4}px`,
    left: `${Math.max(4, Math.min(left, innerWidth - width - 4))}px`,
  });
}
