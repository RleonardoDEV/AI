// Un clic es pulsar y soltar en el mismo sitio. Si al pulsar algo cambia de altura (un campo vacío
// que desaparece al perder el foco, una fila que se añade), lo de debajo se mueve antes de soltar y
// el clic no le llega a nadie: hay que darle dos veces.
let isPressed = false;
const ENDS = ["pointerup", "pointercancel"] as const;
const press = (event: PointerEvent) => {
  isPressed = event.type === "pointerdown";
};
for (const type of ["pointerdown", ...ENDS] as const) addEventListener(type, press, true);

/** Lo hace cuando termina el clic en curso. Si no hay ninguno, en cuanto se pueda. */
export function afterPress(run: () => void): void {
  // Con el dedo, el foco se va cuando ya se ha levantado: el clic viene en el mismo turno.
  if (!isPressed) return void setTimeout(run);
  const waiting = new AbortController();
  for (const end of ENDS) {
    addEventListener(
      end,
      () => {
        waiting.abort();
        setTimeout(run);
      },
      { capture: true, signal: waiting.signal },
    );
  }
}
