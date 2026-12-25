import { cloneElement, type ReactElement, type ReactNode, useId } from "react";
import { placeByHand } from "./anchor";

interface TipTarget {
  id?: string;
  interestfor?: string;
  "aria-describedby"?: string;
  "aria-label"?: string;
}

const triggerOf = (id: string) => document.querySelector(`[interestfor="${id}"]`);

/**
 * La aclaración sobra con el menú del botón abierto, porque taparía su primera orden, y también
 * cuando el foco ha vuelto solo a él tras elegir con el ratón: nadie está preguntando qué es.
 */
function isUnasked(trigger: Element | null): boolean {
  if (!trigger) return false;
  const isLeftover = trigger.matches(":focus") && !trigger.matches(":hover, :focus-visible");
  return trigger.ariaExpanded === "true" || isLeftover;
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
        onBeforeToggle={(event) => {
          if (event.newState === "open" && isUnasked(triggerOf(id))) event.preventDefault();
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
