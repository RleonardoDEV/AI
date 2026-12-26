import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ArrowRight } from "lucide-react";
import { useState } from "react";
import { ApiError, api, errorText } from "@/api/client";
import { q, touched, useAction } from "@/api/queries";
import type { ProjectOut, ReplanOut } from "@/api/schema";
import { cx } from "@/lib/cx";
import { chance, nearDate, plural, signed } from "@/lib/format";
import { Button } from "@/ui/button";
import { Dialog, useClose } from "@/ui/dialog";
import { Switch } from "@/ui/form";
import { StatusIcon } from "@/ui/icons";
import { Bones, Empty, Loaded } from "@/ui/page";
import { toast } from "@/ui/toast";

/**
 * Pone fechas posibles a un plan que ya no lo es. Primero enseña qué movería y por qué; no se
 * toca nada hasta que alguien lo acepta, y el plan de antes queda guardado.
 */
export function Replan({
  project,
  isFirst,
  onClose,
}: {
  project: ProjectOut;
  /** Se ha abierto porque faltan fechas, no porque las que hay ya no valgan. */
  isFirst: boolean;
  onClose: () => void;
}) {
  const [pull_forward, setPull] = useState(false);
  const [kept, setKept] = useState<ReadonlySet<string>>(new Set());
  const body = { pull_forward, keep: [...kept].sort() };
  const preview = useQuery({
    ...q.replan(project.id, body),
    placeholderData: keepPreviousData,
    staleTime: 0,
  });

  function keep(key: string, isKept: boolean) {
    const next = new Set(kept);
    if (isKept) next.add(key);
    else next.delete(key);
    setKept(next);
  }

  return (
    <Dialog
      title={isFirst ? "Proponer fechas" : "Reajustar las fechas"}
      description={
        isFirst
          ? "Según lo que dura cada tarea, lo que va delante y el tiempo de quien la lleva. No cambia nada hasta que lo aceptes."
          : "Propone fechas que se pueden cumplir con lo que se sabe hoy. No cambia nada hasta que lo aceptes."
      }
      width="54rem"
      onClose={onClose}
      footer={
        <Apply
          project={project}
          body={body}
          preview={preview.data}
          isStale={preview.isPlaceholderData}
          retry={() => void preview.refetch()}
        />
      }
    >
      <Loaded query={preview} bones={<Bones rows={9} />}>
        {(data) => (
          <div className={cx("transition-opacity", preview.isPlaceholderData && "opacity-50")}>
            <Preview data={data} kept={kept} onKeep={keep}>
              <Switch label="Adelantar lo que se pueda" checked={pull_forward} onChange={setPull} />
            </Preview>
          </div>
        )}
      </Loaded>
    </Dialog>
  );
}

function Preview({
  data,
  kept,
  onKeep,
  children,
}: {
  data: ReplanOut;
  kept: ReadonlySet<string>;
  onKeep: (key: string, isKept: boolean) => void;
  children: React.ReactNode;
}) {
  const { before, after, as_of } = data;
  // Lo que no tenía fechas no se mueve de ningún sitio: sobran el «antes» y los días.
  const isNew = data.moves.every((move) => move.days === null);
  const date = (iso: string | null) => (iso ? nearDate(iso, as_of) : "sin fecha");
  const rows = [
    { name: "Fin del plan", from: date(before.planned_end), to: date(after.planned_end) },
    { name: "Fin previsto al ritmo actual", from: date(before.projected_end), to: date(after.projected_end) },
    {
      name: "Probabilidad de retraso",
      from: chance(before.delay_probability),
      to: chance(after.delay_probability),
    },
    {
      name: "Semanas con alguien sobrecargado",
      from: String(before.overloaded_weeks),
      to: String(after.overloaded_weeks),
    },
  ];
  return (
    <div className="grid gap-5">
      {data.moves.length > 0 && (
        <dl className="grid gap-x-10 border-line border-t sm:grid-cols-2">
          {rows.map((row) => (
            <div
              key={row.name}
              className="flex items-baseline justify-between gap-3 border-line border-b py-2"
            >
              <dt className="text-ink-2">{row.name}</dt>
              <dd className="flex items-center gap-2 whitespace-nowrap">
                {row.from === row.to ? (
                  row.to
                ) : (
                  <>
                    <span className="text-ink-2">{row.from}</span>
                    <ArrowRight size={14} aria-label="pasa a" className="text-ink-2" />
                    <b className="font-[620]">{row.to}</b>
                  </>
                )}
              </dd>
            </div>
          ))}
        </dl>
      )}
      {[...data.warnings, ...data.notes].map((note) => (
        <p key={note} className="flex gap-2.5 rounded-md bg-warning-soft px-3 py-2">
          <span className="mt-0.5">
            <StatusIcon status="YELLOW" />
          </span>
          {note}
        </p>
      ))}
      {children}
      {data.moves.length ? (
        <div className="scroll-x">
          <table className="table">
            <thead>
              <tr>
                <th scope="col" className="w-8">
                  <span className="sr-only">Incluir</span>
                </th>
                <th scope="col">Tarea</th>
                {!isNew && (
                  <th scope="col" className="num max-sm:hidden">
                    Ahora
                  </th>
                )}
                <th scope="col" className="num">
                  {isNew ? "Fechas" : "Quedaría"}
                </th>
                {!isNew && (
                  <th scope="col" className="num">
                    Días
                  </th>
                )}
              </tr>
            </thead>
            <tbody>
              {data.moves.map((move) => (
                <tr key={move.key}>
                  <td>
                    <input
                      type="checkbox"
                      checked
                      aria-label={`${move.days === null ? "Poner fechas a" : "Mover"} «${move.title}»`}
                      className="block size-4 accent-accent"
                      onChange={() => onKeep(move.key, true)}
                    />
                  </td>
                  <td>
                    {move.title}
                    <span className="block text-ink-2 text-sm">{move.detail}</span>
                  </td>
                  {!isNew && (
                    <td className="num text-ink-2 max-sm:hidden">
                      {spanText(move.start_before, move.end_before, as_of, move.milestone)}
                    </td>
                  )}
                  <td className="num font-[560]">{spanText(move.start, move.end, as_of, move.milestone)}</td>
                  {!isNew && <td className="num">{move.days === null ? "—" : signed(move.days, "count")}</td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <Empty title="No hace falta mover nada" compact>
          Las fechas del plan se pueden cumplir con lo que se sabe hoy.
        </Empty>
      )}
      {kept.size > 0 && (
        <p className="text-ink-2">
          {plural(kept.size, "tarea se queda", "tareas se quedan")} donde {kept.size === 1 ? "está" : "están"}
          .{" "}
          <button
            type="button"
            className="text-accent underline underline-offset-2"
            onClick={() => {
              for (const key of kept) onKeep(key, false);
            }}
          >
            Volver a incluir{kept.size === 1 ? "la" : "las"}
          </button>
        </p>
      )}
      <details className="text-ink-2">
        <summary className="w-fit hover:text-ink">Con qué supuestos se calcula</summary>
        <ul className="mt-2 list-disc ps-5">
          {data.assumptions.map((text) => (
            <li key={text}>{text}</li>
          ))}
        </ul>
      </details>
    </div>
  );
}

function spanText(start: string | null, end: string | null, today: string, isMilestone: boolean): string {
  if (!end) return "sin fecha";
  return isMilestone || !start || start === end
    ? nearDate(end, today)
    : `${nearDate(start, today)} – ${nearDate(end, today)}`;
}

function Apply({
  project,
  body,
  preview,
  isStale,
  retry,
}: {
  project: ProjectOut;
  body: { pull_forward: boolean; keep: string[] };
  preview: ReplanOut | undefined;
  isStale: boolean;
  retry: () => void;
}) {
  const close = useClose();
  const path = { project_id: project.id };
  const touches = touched("project", project.id);
  const undo = useAction(
    (baseline_id: string) =>
      api.post("/projects/{project_id}/baselines/{baseline_id}/restore", { path: { ...path, baseline_id } }),
    { done: "Las fechas vuelven a ser las de antes", touches },
  );
  const apply = useAction(
    async () => {
      if (!preview) return null;
      try {
        return await api.post("/projects/{project_id}/replan", {
          path,
          body: { ...body, revision: preview.revision, as_of: preview.as_of },
        });
      } catch (error) {
        // Alguien ha cambiado el plan mientras se miraba: se vuelve a calcular sobre lo nuevo.
        if (error instanceof ApiError && error.status === 409) retry();
        throw new Error(errorText(error));
      }
    },
    {
      touches,
      onDone: (result) => {
        close(true);
        if (!result) return;
        toast(`${plural(result.moved, "tarea")} con fechas nuevas. El plan de antes está en «Líneas base».`, {
          undo: () => undo.mutate(result.saved.id),
        });
      },
    },
  );
  const count = preview?.moves.length ?? 0;
  const isNew = preview?.moves.every((move) => move.days === null);
  return (
    <>
      <Button onClick={() => close()}>Cancelar</Button>
      <Button
        variant="primary"
        busy={apply.isPending}
        disabled={!count || isStale}
        onClick={() => apply.mutate()}
      >
        {count ? `${isNew ? "Poner fechas a" : "Mover"} ${plural(count, "tarea")}` : "Mover"}
      </Button>
    </>
  );
}
