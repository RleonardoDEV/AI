import { cloneElement, type ReactElement, type ReactNode, useId } from "react";
import { placeByHand } from "./anchor";

interface TipTarget {
  id?: string;
  interestfor?: string;
  "aria-describedby"?: string;
  "aria-label"?: string;
}

/** Aclaración breve al pasar por encima o al llegar con el teclado. Solo para lo prescindible. */
export function Tip({ text, children }: { text: ReactNode; children: ReactElement<TipTarget> }) {
  const id = useId();
  // Si el texto es el propio nombre del botón, describirlo otra vez lo leería dos veces.
  const isName = children.props["aria-label"] === text;
  return (
    <>
      {cloneElement(children, { interestfor: id, ...(isName ? {} : { "aria-describedby": id }) })}
      <span
        id={id}
        popover="hint"
        role="tooltip"
        className="tip"
        onToggle={(event) => {
          if (event.newState !== "open") return;
          placeByHand(event.currentTarget, document.querySelector(`[interestfor="${id}"]`), "center");
        }}
      >
        {text}
      </span>
    </>
  );
}
