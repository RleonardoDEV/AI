import { cloneElement, type ReactElement, type ReactNode, useId } from "react";
import { placeByHand } from "./anchor";

interface TipTarget {
  id?: string;
  interestfor?: string;
  "aria-describedby"?: string;
  "aria-label"?: string;
}

const triggerOf = (id: string) => document.querySelector(`[interestfor="${id}"]`);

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
        // Con el menú del botón ya abierto, la aclaración solo taparía su primera orden.
        onBeforeToggle={(event) => {
          if (event.newState === "open" && triggerOf(id)?.ariaExpanded === "true") event.preventDefault();
        }}
        onToggle={(event) => {
          if (event.newState === "open") placeByHand(event.currentTarget, triggerOf(id), "center");
        }}
      >
        {text}
      </span>
    </>
  );
}
