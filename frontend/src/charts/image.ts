import fontUrl from "@fontsource-variable/archivo/files/archivo-latin-standard-normal.woff2?url";
import type { ChartData } from "@/api/schema";
import type { LegendItem } from "./plots";
import { textWidth } from "./text";

const SVG = "http://www.w3.org/2000/svg";
const PADDING = 24;

async function embeddedFont(): Promise<string> {
  const blob = await (await fetch(fontUrl)).blob();
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(blob);
  });
}

function make(name: string, attributes: Record<string, string | number>, text?: string): SVGElement {
  const element = document.createElementNS(SVG, name);
  for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, String(value));
  if (text) element.textContent = text;
  return element;
}

/** Fija en cada marca el color que se ve ahora: fuera de la página no hay variables. */
function freeze(from: Element, to: Element) {
  const style = getComputedStyle(from);
  for (const name of ["fill", "stroke", "font-size", "font-weight", "paint-order"]) {
    if (from.hasAttribute(name) || name === "font-size") to.setAttribute(name, style.getPropertyValue(name));
  }
  for (const [index, child] of [...from.children].entries()) {
    const copy = to.children[index];
    if (copy) freeze(child, copy);
  }
}

/** El gráfico tal como se ve, con su título y su leyenda, para pegarlo en otro sitio. */
export async function chartImage(
  svg: SVGSVGElement,
  data: ChartData,
  legend: readonly LegendItem[],
): Promise<Blob> {
  const root = getComputedStyle(document.documentElement);
  const token = (name: string) => {
    const probe = document.createElement("i");
    probe.style.color = `var(--${name})`;
    document.body.append(probe);
    const color = getComputedStyle(probe).color;
    probe.remove();
    return color;
  };
  const width = svg.width.baseVal.value + PADDING * 2;
  const family = 'Archivo, "Helvetica Neue", Arial, sans-serif';
  const out = make("svg", { xmlns: SVG, width, "font-family": family }) as SVGSVGElement;
  out.append(
    make(
      "style",
      {},
      `@font-face{font-family:Archivo;src:url(${await embeddedFont()});font-weight:100 900;font-stretch:62% 125%}` +
        `text{word-spacing:.045em}.tnum{font-variant-numeric:tabular-nums}`,
    ),
  );
  const background = make("rect", { width: "100%", height: "100%", fill: token("surface") });
  out.append(background);
  out.append(
    make("text", { x: PADDING, y: 36, fill: token("ink"), "font-size": 16, "font-weight": 650 }, data.title),
  );
  let y = 52;
  if (data.subtitle) {
    out.append(make("text", { x: PADDING, y: y + 4, fill: token("ink-2"), "font-size": 13 }, data.subtitle));
    y += 18;
  }
  if (legend.length > 1) {
    let x = PADDING;
    y += 10;
    for (const item of legend) {
      const size = textWidth(item.label, { size: 12 }) + 32;
      if (x > PADDING && x + size > width) [x, y] = [PADDING, y + 18];
      out.append(make("rect", { x, y: y - 9, width: 10, height: 10, rx: 3, fill: token(item.paint) }));
      out.append(make("text", { x: x + 15, y, fill: token("ink-2"), "font-size": 12 }, item.label));
      x += size;
    }
    y += 8;
  }
  const body = svg.cloneNode(true) as SVGSVGElement;
  freeze(svg, body);
  body.setAttribute("x", String(PADDING));
  body.setAttribute("y", String(y + 6));
  body.setAttribute("overflow", "visible");
  body.removeAttribute("class");
  out.append(body);
  const height = y + 6 + svg.height.baseVal.value + PADDING;
  out.setAttribute("height", String(height));
  out.style.colorScheme = root.colorScheme;

  const url = URL.createObjectURL(
    new Blob([new XMLSerializer().serializeToString(out)], { type: "image/svg+xml" }),
  );
  try {
    const image = new Image();
    image.src = url;
    await image.decode();
    const canvas = document.createElement("canvas");
    [canvas.width, canvas.height] = [width * 2, height * 2];
    const context = canvas.getContext("2d");
    context?.scale(2, 2);
    context?.drawImage(image, 0, 0);
    return await new Promise((resolve, reject) =>
      canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error("imagen vacía"))), "image/png"),
    );
  } finally {
    URL.revokeObjectURL(url);
  }
}
