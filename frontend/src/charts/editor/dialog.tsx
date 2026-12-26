import { keepPreviousData, type UseQueryResult, useQuery } from "@tanstack/react-query";
import { ArrowLeft, Sparkles } from "lucide-react";
import { useState } from "react";
import { api, errorText } from "@/api/client";
import { q, useAction } from "@/api/queries";
import type { ChartData, ChartSpec, LibraryChartOut } from "@/api/schema";
import { useDebounced } from "@/lib/debounce";
import { Button } from "@/ui/button";
import { Dialog, useClose } from "@/ui/dialog";
import { inputClass } from "@/ui/form";
import { Bones, Loaded } from "@/ui/page";
import { Chart } from "../chart";
import { Builder, TypeIcon } from "./builder";
import { ready, startWith } from "./spec";

export interface ChartDraft {
  title: string | null;
  spec: ChartSpec;
}

const IDEAS = [
  "Horas pendientes por persona",
  "Riesgos abiertos por categoría e impacto",
  "Gasto real y presupuesto por trimestre",
  "Tareas bloqueadas con su responsable",
];

/** Crear o cambiar un gráfico: de la galería, contándolo con palabras o pieza a pieza. */
export function ChartDialog({
  initial,
  project_ids,
  action = "Añadir",
  onSave,
  onClose,
}: {
  initial?: ChartDraft | undefined;
  /** Los proyectos con los que se ve ahora. No se guardan con el gráfico. */
  project_ids: readonly string[];
  action?: string;
  onSave: (draft: ChartDraft) => void;
  onClose: () => void;
}) {
  const [draft, setDraft] = useState<ChartDraft | null>(initial ?? null);
  const [notice, setNotice] = useState<string | null>(null);
  const spec = useDebounced(draft?.spec ?? null, 250);
  const preview = useQuery({
    ...q.chart({ spec: ready(spec ?? { type: "stat", dataset: "tasks" }), project_ids: [...project_ids] }),
    enabled: spec !== null,
    placeholderData: keepPreviousData,
    retry: false,
  });
  const start = (next: ChartDraft, note: string | null = null) => {
    setDraft(next);
    setNotice(note);
  };

  return (
    <Dialog
      title={draft ? (initial ? "Cambiar el gráfico" : "Ajusta el gráfico") : "Nuevo gráfico"}
      width="68rem"
      onClose={onClose}
      flush={draft !== null}
      tall={draft !== null}
      startsInField={!draft}
      isDirty={() => draft !== null && JSON.stringify(draft) !== JSON.stringify(initial ?? null)}
      footer={
        draft ? (
          <>
            {!initial && (
              <Button icon={ArrowLeft} variant="quiet" className="me-auto" onClick={() => setDraft(null)}>
                Elegir otro
              </Button>
            )}
            <Finish
              label={initial ? "Guardar" : action}
              disabled={preview.isError}
              onFinish={() => onSave({ title: draft.title?.trim() || null, spec: ready(draft.spec) })}
            />
          </>
        ) : undefined
      }
    >
      {draft ? (
        <Adjust draft={draft} onChange={setDraft} notice={notice} preview={preview} />
      ) : (
        <Choose project_ids={project_ids} onStart={start} />
      )}
    </Dialog>
  );
}

function Finish({ label, disabled, onFinish }: { label: string; disabled: boolean; onFinish: () => void }) {
  const close = useClose();
  return (
    <>
      <Button onClick={() => close()}>Cancelar</Button>
      <Button
        variant="primary"
        disabled={disabled}
        onClick={() => {
          onFinish();
          close(true);
        }}
      >
        {label}
      </Button>
    </>
  );
}

// ── Elegir ──────────────────────────────────────────────────────────────

function Choose({
  project_ids,
  onStart,
}: {
  project_ids: readonly string[];
  onStart: (draft: ChartDraft, notice?: string | null) => void;
}) {
  const library = useQuery(q.chartLibrary());
  const catalog = useQuery(q.chartCatalog());
  const [text, setText] = useState("");
  const design = useAction(
    (wish: string) => api.post("/ai/chart", { body: { text: wish, project_ids: [...project_ids] } }),
    { onDone: (made) => onStart({ title: null, spec: made.spec }, made.notice ?? null) },
  );
  return (
    <div className="grid gap-7">
      <form
        className="grid gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          if (text.trim()) design.mutate(text.trim());
        }}
      >
        <label htmlFor="chart-wish" className="font-[600]">
          Cuenta qué quieres ver
        </label>
        <div className="flex gap-2 max-sm:flex-col">
          <input
            id="chart-wish"
            className={inputClass}
            value={text}
            onChange={(event) => setText(event.target.value)}
            maxLength={600}
            autoComplete="off"
            enterKeyHint="go"
          />
          <Button
            type="submit"
            variant="primary"
            icon={Sparkles}
            busy={design.isPending}
            disabled={!text.trim()}
          >
            Preparar
          </Button>
        </div>
        <p className="text-ink-2 text-sm">
          Por ejemplo:{" "}
          {IDEAS.map((idea, index) => (
            <span key={idea}>
              {index > 0 && ", "}
              <button
                type="button"
                className="underline decoration-line-2 underline-offset-3 hover:text-ink hover:decoration-current"
                onClick={() => {
                  setText(idea);
                  design.mutate(idea);
                }}
              >
                {idea.charAt(0).toLowerCase() + idea.slice(1)}
              </button>
            </span>
          ))}
          .
        </p>
      </form>
      <Loaded query={library} bones={<Bones rows={8} />}>
        {(charts) => (
          <div className="grid gap-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-base">O elige de la galería</h2>
              <Button
                size="sm"
                disabled={!catalog.data}
                onClick={() => {
                  const first = catalog.data?.datasets[0];
                  if (first) onStart({ title: null, spec: startWith(first) });
                }}
              >
                Empezar de cero
              </Button>
            </div>
            {[...new Set(charts.map((chart) => chart.category))].map((category) => (
              <section key={category} className="grid gap-1.5 sm:grid-cols-[9rem_1fr]">
                <h3 className="pt-2 font-[600] text-ink-2 text-sm">{category}</h3>
                <ul className="grid gap-x-4 sm:grid-cols-2">
                  {charts
                    .filter((chart) => chart.category === category)
                    .map((chart) => (
                      <GalleryItem
                        key={chart.key}
                        chart={chart}
                        onPick={() => onStart({ title: chart.name, spec: chart.spec })}
                      />
                    ))}
                </ul>
              </section>
            ))}
          </div>
        )}
      </Loaded>
    </div>
  );
}

function GalleryItem({ chart, onPick }: { chart: LibraryChartOut; onPick: () => void }) {
  return (
    <li className="border-line border-t">
      <button
        type="button"
        onClick={onPick}
        className="flex h-full w-full items-start gap-3 rounded-sm px-2 py-2.5 text-start hover:bg-hover"
      >
        <TypeIcon type={chart.spec.type} className="mt-0.5 shrink-0 text-accent" />
        <span>
          <span className="block font-[560]">{chart.name}</span>
          <span className="block text-ink-2 text-sm">{chart.description}</span>
        </span>
      </button>
    </li>
  );
}

// ── Ajustar ─────────────────────────────────────────────────────────────

function Adjust({
  draft,
  onChange,
  notice,
  preview,
}: {
  draft: ChartDraft;
  onChange: (draft: ChartDraft) => void;
  notice: string | null;
  preview: UseQueryResult<ChartData>;
}) {
  const catalog = useQuery(q.chartCatalog());
  const data = preview.data;
  return (
    <div className="grid min-h-0 md:h-full md:grid-cols-[24rem_1fr] md:grid-rows-[minmax(0,1fr)]">
      <div className="order-2 min-w-0 border-line p-5 max-md:border-t md:order-1 md:overflow-y-auto md:overscroll-contain md:border-e">
        <Loaded query={catalog}>
          {(all) => (
            <Builder
              // Al cambiar de conjunto de datos, los campos escritos a mano empiezan de nuevo.
              key={draft.spec.dataset}
              catalog={all}
              spec={draft.spec}
              onChange={(spec) => onChange({ ...draft, spec })}
            />
          )}
        </Loaded>
      </div>
      <div className="order-1 flex min-h-80 min-w-0 flex-col p-5 md:order-2 md:min-h-0">
        <input
          aria-label="Título del gráfico"
          className="wide -mx-2 w-[calc(100%+1rem)] rounded-sm border border-transparent bg-transparent px-2 py-1 font-[640] text-md placeholder:text-ink hover:border-line focus:border-field"
          maxLength={120}
          value={draft.title ?? ""}
          placeholder={data?.title ?? "Título"}
          onChange={(event) => onChange({ ...draft, title: event.target.value })}
        />
        {data?.subtitle && <p className="text-ink-2 text-sm">{data.subtitle}</p>}
        {notice && <p className="mt-2 rounded-md bg-accent-soft px-3 py-2 text-sm">{notice}</p>}
        {preview.isError && (
          <p role="alert" className="mt-2 rounded-md bg-warning-soft px-3 py-2 text-sm">
            {errorText(preview.error)}
          </p>
        )}
        <div className="mt-3 min-h-64 flex-1 overflow-auto md:min-h-0" aria-busy={preview.isFetching}>
          {data ? <Chart data={data} isFilling={!data.stat} /> : !preview.isError && <Bones rows={6} />}
        </div>
        {data && !preview.isError && (
          <p className="mt-2 text-ink-2 text-xs">
            {[data.source, ...(data.notes ?? [])].filter(Boolean).join(" · ")}
          </p>
        )}
      </div>
    </div>
  );
}
