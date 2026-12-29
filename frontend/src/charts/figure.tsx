import {
  ChartColumn,
  Copy,
  Download,
  EllipsisVertical,
  ImageDown,
  MessageSquareText,
  Table2,
} from "lucide-react";
import { type ReactNode, useId, useRef, useState } from "react";
import type { AskedChartIn, ChartData } from "@/api/schema";
import { cx } from "@/lib/cx";
import { saveBlob } from "@/lib/download";
import { askAssistant } from "@/shell/ui";
import { IconButton } from "@/ui/button";
import { Menu, MenuDivider, MenuItem } from "@/ui/menu";
import { Claim } from "@/ui/status";
import { toast } from "@/ui/toast";
import { Chart } from "./chart";
import type { LegendItem } from "./plots";
import { isDrawable } from "./plots";
import { ChartTable, toCsv } from "./table";

const canCopyImages = typeof ClipboardItem !== "undefined" && Boolean(navigator.clipboard?.write);
const fileName = (title: string) => title.replace(/[\\/:*?"<>|]/g, "").trim() || "Gráfico";

/** Lo que se ve ahora en la leyenda, para que la imagen copiada la lleve también. */
function legendIn(figure: HTMLElement): LegendItem[] {
  return [...figure.querySelectorAll<HTMLElement>("[data-paint]")].map((item) => ({
    label: item.textContent ?? "",
    paint: item.dataset.paint ?? "s1",
  }));
}

/**
 * Un gráfico con su título y sus notas. Siempre se puede ver como tabla, llevárselo
 * como imagen o como datos, y preguntar por él al copiloto.
 */
export function ChartFigure({
  data,
  title = data.title,
  name = title,
  level = 3,
  isFilling,
  project_id,
  source,
  asks = `Explícame el gráfico «${name}».`,
  onAsk,
  menu,
  className,
}: {
  data: ChartData;
  title?: string;
  /** Cómo se llama fuera de su página, si allí el título no se basta: «CPI, semana a semana». */
  name?: string;
  level?: 2 | 3;
  isFilling?: boolean;
  project_id?: string | undefined;
  /** De dónde sale. Con esto el copiloto habla de este gráfico y no de otro parecido. */
  source?: AskedChartIn | undefined;
  /** Lo que se le pregunta al copiloto; `null` si no tiene forma de verlo. */
  asks?: string | null;
  /** Al preguntar. Dentro de una ventana hay que cerrarla: la respuesta llega detrás. */
  onAsk?: () => void;
  /** Órdenes propias de quien lo enseña, encima de las comunes. */
  menu?: ReactNode;
  className?: string;
}) {
  const id = useId();
  const figure = useRef<HTMLElement>(null);
  const [isTable, setTable] = useState(false);
  const Heading = level === 2 ? "h2" : "h3";
  const isPlot = isDrawable(data);

  async function image(): Promise<Blob> {
    const svg = figure.current?.querySelector<SVGSVGElement>("svg[data-plot]");
    if (!svg || !figure.current) throw new Error("no hay gráfico");
    const { chartImage } = await import("./image");
    return chartImage(svg, { ...data, title: name }, legendIn(figure.current));
  }

  async function attempt(run: () => Promise<unknown>, done?: string) {
    try {
      await run();
      if (done) toast(done);
    } catch {
      toast("No se ha podido crear la imagen en este navegador.", { isError: true });
    }
  }

  return (
    <figure
      ref={figure}
      aria-labelledby={id}
      className={cx("@container min-w-0", isFilling && "flex h-full min-h-0 flex-col", className)}
    >
      <div className="mb-2 flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <Heading id={id} className="text-base [text-wrap:pretty]">
            {title}
          </Heading>
          {data.subtitle && <p className="text-ink-2 text-sm">{data.subtitle}</p>}
          <span className="@2xs:hidden">
            <Claim type={data.claim ?? "FACT"} />
          </span>
        </div>
        <span className="@max-2xs:hidden">
          <Claim type={data.claim ?? "FACT"} />
        </span>
        <Menu
          align="end"
          trigger={
            <IconButton
              icon={EllipsisVertical}
              label={`Opciones de «${title}»`}
              hint="Opciones"
              className="-me-1.5 -mt-1.5"
            />
          }
        >
          {menu}
          {menu && <MenuDivider />}
          {isPlot && (
            <MenuItem icon={isTable ? ChartColumn : Table2} onSelect={() => setTable(!isTable)}>
              {isTable ? "Ver como gráfico" : "Ver como tabla"}
            </MenuItem>
          )}
          {isPlot && !isTable && canCopyImages && (
            <MenuItem
              icon={Copy}
              onSelect={() =>
                attempt(
                  () => navigator.clipboard.write([new ClipboardItem({ "image/png": image() })]),
                  "Imagen copiada",
                )
              }
            >
              Copiar como imagen
            </MenuItem>
          )}
          {isPlot && !isTable && (
            <MenuItem
              icon={ImageDown}
              onSelect={() => attempt(async () => saveBlob(await image(), `${fileName(name)}.png`))}
            >
              Descargar imagen
            </MenuItem>
          )}
          <MenuItem
            icon={Download}
            onSelect={() =>
              saveBlob(new Blob([toCsv(data)], { type: "text/csv;charset=utf-8" }), `${fileName(name)}.csv`)
            }
          >
            Descargar datos (CSV)
          </MenuItem>
          {asks !== null && (
            <MenuItem
              icon={MessageSquareText}
              onSelect={() => {
                onAsk?.();
                askAssistant(
                  asks,
                  project_id ?? null,
                  source && { ...source, spec: { ...source.spec, title: name.slice(0, 120) } },
                );
              }}
            >
              Preguntar al copiloto
            </MenuItem>
          )}
        </Menu>
      </div>
      <div className={cx(isFilling && "min-h-0 flex-1", isFilling && !isPlot && "overflow-auto")}>
        {isTable ? (
          <ChartTable data={data} isFilling={isFilling} />
        ) : (
          <Chart data={data} isFilling={isFilling ?? false} />
        )}
      </div>
      {(data.notes ?? []).length > 0 && !data.is_empty && (
        <figcaption className="mt-2 text-ink-2 text-xs">{data.notes?.join(" ")}</figcaption>
      )}
    </figure>
  );
}
