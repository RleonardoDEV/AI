import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ArrowRight, Plus, X } from "lucide-react";
import { type ComponentProps, type ReactNode, useId, useMemo, useState } from "react";
import { api, errorText } from "@/api/client";
import { q } from "@/api/queries";
import type { ProjectOut, ScenarioOut, TaskOut, WhatIfOut } from "@/api/schema";
import { ChartFigure } from "@/charts/figure";
import { cx } from "@/lib/cx";
import { addDays, addWorkdays, today } from "@/lib/dates";
import { useDebounced } from "@/lib/debounce";
import { chance, daysText, nearDate, number, plural, quantity } from "@/lib/format";
import { useTeamNames } from "@/project/fields";
import { Button, IconButton } from "@/ui/button";
import { inputClass, parseNumber } from "@/ui/form";
import { Menu, MenuItem } from "@/ui/menu";
import { Bones, Section } from "@/ui/page";
import { Claim, Health } from "@/ui/status";
import { compareChart } from "./finish";

type Kind =
  | "resolve_block"
  | "remove_resource"
  | "add_capacity"
  | "delay_task"
  | "scale_effort"
  | "drop_task"
  | "move_deadline";
/** Un cambio a medio escribir: todo texto, hasta que está completo. */
interface Draft {
  id: number;
  kind: Kind;
  values: Record<string, string>;
}

const NAMES: Record<Kind, string> = {
  resolve_block: "Se desbloquea una tarea",
  remove_resource: "Falta alguien",
  add_capacity: "Se suma una persona",
  delay_task: "Una tarea se retrasa",
  scale_effort: "Cuesta más o menos trabajo",
  drop_task: "Se quita una tarea",
  move_deadline: "Cambia la fecha comprometida",
};

/** El cambio tal como lo espera el servidor, o nada si le falta algún dato. */
function changeOf({ kind, values }: Draft): object | null {
  const { task, resource, start, end, on, role, mode, scope } = values;
  const amount = parseNumber(values.amount ?? "");
  switch (kind) {
    case "resolve_block":
      return task && on ? { kind, task, on } : null;
    case "remove_resource":
      return resource && start && end && end >= start ? { kind, resource, start, end, mode } : null;
    case "add_capacity":
      return start && end && end >= start ? { kind, start, end, role: role || null } : null;
    case "delay_task":
      return task && amount && amount >= 1 && amount <= 250
        ? { kind, task, workdays: Math.round(amount) }
        : null;
    case "scale_effort": {
      if (!amount || amount < -90 || amount > 300) return null;
      const [type, name] = (scope ?? "").split(/:(.*)/s);
      return { kind, pct: amount, ...(type && name ? { [type]: name } : {}) };
    }
    case "drop_task":
      return task ? { kind, task } : null;
    case "move_deadline":
      return end ? { kind, end } : null;
  }
}

let counter = 0;

/** «¿Y si…?»: cambios de mentira sobre el plan para ver qué pasaría. No guarda nada. */
export function WhatIf({ project }: { project: ProjectOut }) {
  const tasks = useQuery(q.tasks(project.id));
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const open = useMemo(
    () => (tasks.data ?? []).filter((task) => task.status !== "DONE" && task.status !== "CANCELLED"),
    [tasks.data],
  );
  const resources = useQuery(q.resources(project.id));
  const now = today();
  const soon = addWorkdays(now, 1);
  const blocked = open.filter((task) => task.status === "BLOCKED");
  const key = resources.data?.find((person) => person.key_resource) ?? resources.data?.[0];

  function add(kind: Kind, values: Record<string, string> = {}) {
    const start: Record<Kind, Record<string, string>> = {
      resolve_block: { task: blocked[0]?.key ?? "", on: soon },
      remove_resource: {
        resource: key?.name ?? "",
        start: soon,
        end: addDays(soon, 14),
        mode: "redistribute",
      },
      add_capacity: { start: soon, end: addDays(soon, 42), role: "" },
      delay_task: { task: open[0]?.key ?? "", amount: "5" },
      scale_effort: { scope: "", amount: "20" },
      drop_task: { task: "" },
      move_deadline: { end: project.target_end ? addDays(project.target_end, 28) : "" },
    };
    counter += 1;
    setDrafts([...drafts, { id: counter, kind, values: { ...start[kind], ...values } }]);
  }

  const kinds = (Object.keys(NAMES) as Kind[]).filter(
    (kind) =>
      (kind !== "resolve_block" || blocked.length > 0) &&
      (kind !== "add_capacity" || Boolean(resources.data?.length)) &&
      (!["delay_task", "scale_effort", "drop_task"].includes(kind) || open.length > 0),
  );
  const ideas = [
    blocked[0] && { text: `Mañana se desbloquea «${blocked[0].title}»`, run: () => add("resolve_block") },
    key && { text: `${key.name} falta dos semanas`, run: () => add("remove_resource") },
    resources.data?.length && { text: "Se suma una persona mes y medio", run: () => add("add_capacity") },
  ].filter((idea) => typeof idea === "object");

  return (
    <Section
      title="¿Y si…?"
      note="Prueba cambios y mira qué pasaría. No se guarda nada."
      actions={
        drafts.length > 0 && (
          <Button size="sm" variant="quiet" onClick={() => setDrafts([])}>
            Empezar de nuevo
          </Button>
        )
      }
      className="rounded-lg bg-sunken p-5 max-sm:-mx-4 max-sm:rounded-none max-sm:px-4"
    >
      {drafts.length > 0 && (
        <ul className="mb-3 grid gap-2">
          {drafts.map((draft) => (
            <Row
              key={draft.id}
              draft={draft}
              project={project}
              tasks={open}
              onChange={(values) =>
                setDrafts(
                  drafts.map((one) =>
                    one.id === draft.id ? { ...one, values: { ...one.values, ...values } } : one,
                  ),
                )
              }
              onRemove={() => setDrafts(drafts.filter((one) => one.id !== draft.id))}
            />
          ))}
        </ul>
      )}
      <div className="flex flex-wrap items-center gap-2">
        {drafts.length < 12 && (
          <Menu trigger={<Button icon={Plus}>Añadir un cambio</Button>}>
            {kinds.map((kind) => (
              <MenuItem key={kind} onSelect={() => add(kind)}>
                {NAMES[kind]}
              </MenuItem>
            ))}
          </Menu>
        )}
        {drafts.length === 0 &&
          ideas.map((idea) => (
            <Button key={idea.text} variant="quiet" className="text-ink-2" onClick={idea.run}>
              {idea.text}
            </Button>
          ))}
      </div>
      {drafts.length > 0 && <Result project={project} drafts={drafts} />}
    </Section>
  );
}

// ── Cada cambio, como una frase con huecos ──────────────────────────────

function Row({
  draft,
  project,
  tasks,
  onChange,
  onRemove,
}: {
  draft: Draft;
  project: ProjectOut;
  tasks: readonly TaskOut[];
  onChange: (values: Record<string, string>) => void;
  onRemove: () => void;
}) {
  const names = useTeamNames(project.id);
  const resources = useQuery(q.resources(project.id));
  const { kind, values } = draft;
  const team = useMemo(() => {
    const people = new Set((resources.data ?? []).map((person) => person.name));
    for (const task of tasks) if (task.owner) people.add(task.owner);
    return names.filter((name) => people.has(name));
  }, [resources.data, tasks, names]);
  const roles = [...new Set((resources.data ?? []).flatMap((person) => person.role ?? []))];
  const phases = [...new Set(tasks.flatMap((task) => task.phase ?? []))];

  const date = (name: string, label: string) => (
    <Hole
      type="date"
      aria-label={label}
      value={values[name] ?? ""}
      onChange={(event) => onChange({ [name]: event.target.value })}
    />
  );
  const pick = (name: string, label: string, children: ReactNode) => (
    <Choice
      aria-label={label}
      value={values[name] ?? ""}
      onChange={(event) => onChange({ [name]: event.target.value })}
    >
      {children}
    </Choice>
  );
  const task = (only?: TaskOut["status"]) =>
    pick(
      "task",
      "Tarea",
      <>
        <option value="">Elige una tarea</option>
        {tasks
          .filter((one) => !only || one.status === only)
          .map((one) => (
            <option key={one.key} value={one.key}>
              {one.title}
            </option>
          ))}
      </>,
    );
  const amount = (label: string) => (
    <Hole
      type="text"
      inputMode="decimal"
      aria-label={label}
      className="w-16! text-end"
      value={values.amount ?? ""}
      onChange={(event) => onChange({ amount: event.target.value })}
    />
  );

  return (
    <li className="flex items-start gap-2 rounded-md bg-surface p-2 ps-3 shadow-sm">
      <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-2 gap-y-1.5">
        {kind === "resolve_block" && (
          <>
            {task("BLOCKED")} se desbloquea el {date("on", "Fecha en la que se desbloquea")}
          </>
        )}
        {kind === "remove_resource" && (
          <>
            {pick(
              "resource",
              "Persona",
              team.map((name) => (
                <option key={name} value={name}>
                  {name}
                </option>
              )),
            )}{" "}
            falta del {date("start", "Primer día")} al {date("end", "Último día")}{" "}
            {pick(
              "mode",
              "Qué pasa con su trabajo",
              <>
                <option value="redistribute">y el resto absorbe su trabajo</option>
                <option value="pause">y su trabajo espera a que vuelva</option>
              </>,
            )}
          </>
        )}
        {kind === "add_capacity" && (
          <>
            Se suma una persona{" "}
            {pick(
              "role",
              "Función",
              <>
                <option value="">de cualquier función</option>
                {roles.map((role) => (
                  <option key={role} value={role}>
                    de {role.toLowerCase()}
                  </option>
                ))}
              </>,
            )}{" "}
            del {date("start", "Primer día")} al {date("end", "Último día")}
          </>
        )}
        {kind === "delay_task" && (
          <>
            {task()} se retrasa {amount("Días laborables de retraso")} días laborables
          </>
        )}
        {kind === "scale_effort" && (
          <>
            {pick(
              "scope",
              "Qué parte del trabajo",
              <>
                <option value="">Todo lo que queda</option>
                <optgroup label="Una fase">
                  {phases.map((phase) => (
                    <option key={phase} value={`phase:${phase}`}>
                      {phase}
                    </option>
                  ))}
                </optgroup>
                <optgroup label="Una tarea">
                  {tasks
                    .filter((one) => !one.milestone)
                    .map((one) => (
                      <option key={one.key} value={`task:${one.key}`}>
                        {one.title}
                      </option>
                    ))}
                </optgroup>
              </>,
            )}{" "}
            cuesta un {amount("Porcentaje de más; en negativo, de menos")} % más
          </>
        )}
        {kind === "drop_task" && <>No se hace {task()}</>}
        {kind === "move_deadline" && (
          <>La fecha comprometida pasa al {date("end", "Nueva fecha comprometida")}</>
        )}
      </div>
      <IconButton icon={X} size="sm" label="Quitar este cambio" onClick={onRemove} />
    </li>
  );
}

function Hole({ className, ...rest }: ComponentProps<"input">) {
  return <input autoComplete="off" className={cx(inputClass, "w-auto!", className)} {...rest} />;
}

function Choice({ className, ...rest }: ComponentProps<"select">) {
  return (
    <select
      className={cx(inputClass, "w-auto! max-w-full cursor-pointer pe-7 [appearance:auto]", className)}
      {...rest}
    />
  );
}

// ── Resultado ───────────────────────────────────────────────────────────

function Result({ project, drafts }: { project: ProjectOut; drafts: readonly Draft[] }) {
  const wait = useId();
  const changes = drafts.flatMap((draft) => changeOf(draft) ?? []);
  // Mientras se escribe no se lanza una simulación por tecla.
  const settled = useDebounced(JSON.stringify(changes), 450);
  const missing = drafts.length - changes.length;
  const result = useQuery({
    queryKey: ["project", project.id, "whatif", settled],
    queryFn: ({ signal }) =>
      api.post("/projects/{project_id}/whatif", {
        path: { project_id: project.id },
        body: { changes: JSON.parse(settled) },
        signal,
      }),
    enabled: settled !== "[]",
    placeholderData: keepPreviousData,
    retry: false,
  });
  if (missing === drafts.length)
    return <p className="mt-4 text-ink-2">Completa el cambio para ver qué pasaría.</p>;
  if (result.error) {
    return (
      <p role="alert" className="mt-4 text-danger">
        {errorText(result.error)}
      </p>
    );
  }
  if (!result.data) return <Bones rows={5} className="mt-5" />;
  const isOld = result.isPlaceholderData || settled !== JSON.stringify(changes);
  return (
    <div
      className={cx("mt-5 grid gap-6 transition-opacity", isOld && "opacity-60")}
      aria-busy={isOld}
      aria-describedby={wait}
    >
      <p id={wait} role="status" className="sr-only">
        {isOld ? "Calculando" : verdict(result.data)}
      </p>
      <Outcome project={project} data={result.data} />
    </div>
  );
}

/** La conclusión en una frase: es lo que se busca al probar algo. */
function verdict({ baseline, scenario }: WhatIfOut): string {
  if (!baseline.p80 || !scenario.p80) return "No hay datos suficientes para prever la fecha.";
  const days = Math.round((Date.parse(scenario.p80) - Date.parse(baseline.p80)) / 86_400_000);
  if (days === 0) return "No cambia la fecha en la que terminaría.";
  return days < 0 ? `Terminaría ${daysText(-days)} antes.` : `Terminaría ${daysText(days)} más tarde.`;
}

function Outcome({ project, data }: { project: ProjectOut; data: WhatIfOut }) {
  const { baseline, scenario } = data;
  const now = today();
  const chart = useMemo(() => {
    if (!baseline.histogram.length || !scenario.histogram.length) return null;
    const date = scenario.committed_finish ?? baseline.committed_finish;
    return compareChart(
      baseline.histogram,
      scenario.histogram,
      date ? [{ label: `Comprometida: ${nearDate(date, now)}`, date }] : [],
      now,
    );
  }, [baseline, scenario, now]);
  const date = (iso: string | null) => (iso ? nearDate(iso, now) : "—");
  const rows: { name: string; read: (one: ScenarioOut) => ReactNode }[] = [
    { name: "Fin al ritmo actual", read: (one) => date(one.projected_finish) },
    { name: "Con un 80 % de confianza", read: (one) => date(one.p80) },
    { name: "Probabilidad de retraso", read: (one) => chance(one.delay_probability) },
    { name: "Trabajo pendiente", read: (one) => quantity(one.remaining_hours, "hours") },
    {
      name: "Carga del equipo",
      read: (one) => (one.load_pct === null ? "—" : `${number(one.load_pct)} %`),
    },
    { name: "Salud del proyecto", read: (one) => <Health status={one.health} /> },
  ];
  return (
    <>
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <p className="wide font-[600] text-md">{verdict(data)}</p>
        <Claim type="PREDICTION" />
      </div>
      <div className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)]">
        <dl className="self-start border-line-2 border-t">
          {rows.map(({ name, read }) => {
            const [from, to] = [read(baseline), read(scenario)];
            const isSame = name === "Salud del proyecto" ? baseline.health === scenario.health : from === to;
            return (
              <div key={name} className="flex items-center justify-between gap-3 border-line-2 border-b py-2">
                <dt className="text-ink-2">{name}</dt>
                <dd className="flex flex-wrap items-center justify-end gap-x-2">
                  {isSame ? (
                    to
                  ) : (
                    <>
                      <span className="text-ink-2">{from}</span>
                      <ArrowRight size={14} aria-label="pasa a" className="shrink-0 text-ink-2" />
                      <span className="font-[620]">{to}</span>
                    </>
                  )}
                </dd>
              </div>
            );
          })}
        </dl>
        {chart && <ChartFigure data={chart} project_id={project.id} />}
      </div>
      {data.moved.length > 0 && (
        <details>
          <summary className="w-fit">
            {plural(data.moved.length, "tarea cambia", "tareas cambian")} de fecha
          </summary>
          <ul className="mt-2 border-line-2 border-t">
            {data.moved.map((task) => (
              <li key={task.key} className="flex flex-wrap gap-x-3 border-line-2 border-b py-1.5">
                <span className="min-w-0 flex-1">{task.title}</span>
                <span className="tnum text-ink-2">
                  {nearDate(task.before, now)} → {nearDate(task.after, now)}
                </span>
                <span className="tnum w-20 text-end">
                  {task.days > 0 ? "+" : "−"}
                  {daysText(Math.abs(task.days))}
                </span>
              </li>
            ))}
          </ul>
        </details>
      )}
      <details className="text-ink-2">
        <summary className="w-fit hover:text-ink">Con qué supuestos</summary>
        <ul className="mt-2 list-disc ps-5">
          {data.assumptions.map((text) => (
            <li key={text}>{text}</li>
          ))}
        </ul>
      </details>
    </>
  );
}
