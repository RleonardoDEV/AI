import { Fragment, type ReactNode } from "react";

// Solo direcciones completas: «empresa.com» puede ser un nombre y no un enlace.
const ADDRESS = /(https?:\/\/[^\s<>"«»]+)/i;

/** Lo que cierra la frase no es de la dirección: «(mira https://ejemplo.com/a).» */
export function trimmed(address: string): [url: string, rest: string] {
  let end = address.length;
  while (end > 0) {
    const last = address[end - 1] as string;
    const before = address.slice(0, end);
    const isSpare =
      /[.,;:!?'…]/.test(last) ||
      (last === ")" && before.split(")").length > before.split("(").length) ||
      (last === "]" && before.split("]").length > before.split("[").length);
    if (!isSpare) break;
    end -= 1;
  }
  return [address.slice(0, end), address.slice(end)];
}

/**
 * Un texto escrito por una persona, con sus direcciones web pulsables.
 *
 * Se enseña la dirección tal cual, sin otro texto que la tape: se ve adónde lleva antes de
 * pulsar. En la aplicación de escritorio se abre en el navegador, no en su ventana.
 */
export function Linked({ children: text }: { children: string }): ReactNode {
  if (!text.includes("://")) return text;
  return text.split(ADDRESS).map((part, index) => {
    if (index % 2 === 0) return part;
    const [url, rest] = trimmed(part);
    if (!URL.canParse(url)) return part;
    return (
      // biome-ignore lint/suspicious/noArrayIndexKey: trozos de un mismo texto, siempre en su sitio
      <Fragment key={index}>
        <a
          href={url}
          target="_blank"
          rel="noopener noreferrer"
          className="text-accent underline [overflow-wrap:anywhere]"
        >
          {url}
        </a>
        {rest}
      </Fragment>
    );
  });
}
