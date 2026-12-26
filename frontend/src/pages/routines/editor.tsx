import { useQuery } from "@tanstack/react-query";
import { type ReactNode, useId, useState } from "react";
import { api } from "@/api/client";
import { q, useAction } from "@/api/queries";
import type { RoutineIn, RoutineOut } from "@/api/schema";
import { dayAndTime, WEEKDAYS } from "@/lib/format";
import { HEALTH } from "@/lib/labels";
import { unitMark } from "@/lib/units";
import { usePeopleNames } from "@/project/fields";
import { projectOption, useProjects } from "@/project/picker";
import { useMe } from "@/session";
import { FormDialog, TextField } from "@/ui/form";
import { Choice, Hole } from "@/ui/hole";
import {
  type ActionKind,
  bodyOf,
  change,
  type Draft,
  needsProject,
  problemsOf,
  type Recipient,
  recipientsOf,
  type TriggerKind,
} from "./draft";

const WHEN: Record<TriggerKind, string> = {
  calendar: "En una fecha que se repite",
  blocked: "Una tarea se queda bloqueada",
  due: "Una tarea está a punto de vencer",
  overdue: "Una tarea vence",
  undecided: "Una decisión se retrasa",
  health: "Un proyecto empeora",
  kpi: "Un KPI cruza un límite",
};
const THEN: Record<ActionKind, string> = {
  notify: "Avisar",
  report: "Crear un informe",
  task: "Crear una tarea",
};
const TO: Record<Recipient, string> = {
  me: "a mí",
  lead: "a quien dirige el proyecto",
  owner: "a cada responsable, de lo suyo",
  team: "a todo el equipo",
};

/** Cuándo se pone en marcha y qué hace, escrito como una frase. */
export function RoutineDialog({
  initial,
  name,
  routine,
  onClose,
}: {
  initial: Draft;
  name?: string | undefined;
  /** La que se cambia; sin ella, se crea otra. */
  routine?: RoutineOut;
  onClose: () => void;
}) {
  const [draft, setDraft] = useState(initial);
  const [isChecked, setChecked] = useState(false);
  const me = useMe();
  const problems = problemsOf(draft);
  const shown = isChecked ? problems : {};
  const set = (patch: Partial<Draft>) => setDraft((old) => change(old, patch));
  const save = useAction(
    (body: RoutineIn) =>
      routine
        ? api.put("/routines/{routine_id}", { path: { routine_id: routine.id }, body })
        : api.post("/routines", { body }),
    {
      done: (saved) => {
        const first =
          draft.trigger === "calendar" && saved.next_run_at
            ? `: la próxima vez será ${dayAndTime(saved.next_run_at)}`
            : "";
        return `${routine ? "Rutina guardada" : "Rutina creada"}${first}`;
      },
      touches: [["routines"]],
    },
  );

  return (
    <FormDialog
      title={routine ? "Cambiar la rutina" : "Nueva rutina"}
      submit={routine ? "Guardar" : "Crear rutina"}
      width="42rem"
      onClose={onClose}
      check={() => {
        setChecked(true);
        const [first] = Object.keys(problems) as (keyof Draft)[];
        // Con el nombre del campo, el foco va al hueco que falta.
        return first ? { [first]: problems[first] ?? "" } : null;
      }}
      onSubmit={(values) => save.mutateAsync(bodyOf(draft, values.text("name"), routine?.is_enabled ?? true))}
    >
      <div className="grid gap-6">
        <Step title="Cuándo" problem={shown.at ?? shown.days ?? shown.kpi ?? shown.value}>
          <Choice
            name="trigger"
            aria-label="Qué la pone en marcha"
            value={draft.trigger}
            onChange={(event) => set({ trigger: event.target.value as TriggerKind })}
          >
            {Object.entries(WHEN).map(([kind, label]) => (
              <option key={kind} value={kind}>
                {label}
              </option>
            ))}
          </Choice>
          <Sentence>
            <When draft={draft} set={set} />
          </Sentence>
        </Step>
        <Step title="Dónde" problem={shown.project_id}>
          <Where draft={draft} set={set} isInvalid={Boolean(shown.project_id)} />
        </Step>
        <Step title="Qué hace" problem={shown.template ?? shown.title ?? shown.due_in}>
          <Sentence>
            {me.can_write ? (
              <Choice
                name="action"
                aria-label="Qué hace"
                value={draft.action}
                onChange={(event) => set({ action: event.target.value as ActionKind })}
              >
                {Object.entries(THEN).map(([kind, label]) => (
                  <option key={kind} value={kind}>
                    {label}
                  </option>
                ))}
              </Choice>
            ) : (
              THEN.notify
            )}
            <Then draft={draft} set={set} canWrite={me.can_write} />
          </Sentence>
        </Step>
        <TextField
          name="name"
          label="Nombre"
          maxLength={120}
          defaultValue={name}
          hint="Si lo dejas vacío, se llamará como lo que hace."
        />
      </div>
    </FormDialog>
  );
}

function Step({
  title,
  problem,
  children,
}: {
  title: string;
  problem: string | undefined;
  children: ReactNode;
}) {
  return (
    <fieldset className="grid min-w-0 justify-items-start gap-2.5">
      <legend className="mb-1.5 font-[640]">{title}</legend>
      {children}
      {problem && (
        <p role="alert" className="text-danger">
          {problem}
        </p>
      )}
    </fieldset>
  );
}

const Sentence = ({ children }: { children: ReactNode }) => (
  <div className="flex w-full flex-wrap items-center gap-x-2 gap-y-2">{children}</div>
);

interface PartProps {
  draft: Draft;
  set: (patch: Partial<Draft>) => void;
}

function When({ draft, set }: PartProps) {
  const catalog = useQuery(q.kpiCatalog()).data ?? [];
  const currency = useMe().workspace.currency;
  const days = (label: string) => (
    <Hole
      name="days"
      inputMode="numeric"
      aria-label={label}
      width="3.5rem"
      className="text-end"
      value={draft.days}
      onChange={(event) => set({ days: event.target.value })}
    />
  );
  switch (draft.trigger) {
    case "calendar":
      return (
        <>
          Cada
          <Choice
            name="every"
            aria-label="Cada cuánto"
            value={draft.every}
            onChange={(event) => set({ every: event.target.value as Draft["every"] })}
          >
            <option value="day">día laborable</option>
            <option value="week">semana</option>
            <option value="month">mes</option>
          </Choice>
          {draft.every === "week" && (
            <>
              el
              <Choice
                name="weekday"
                aria-label="Qué día de la semana"
                value={draft.weekday}
                onChange={(event) => set({ weekday: event.target.value })}
              >
                {WEEKDAYS.map((day, index) => (
                  <option key={day} value={index}>
                    {day}
                  </option>
                ))}
              </Choice>
            </>
          )}
          {draft.every === "month" && (
            <>
              el
              <Choice
                name="day"
                aria-label="Qué día del mes"
                value={draft.day}
                onChange={(event) => set({ day: event.target.value })}
              >
                <option value="0">último día laborable</option>
                {Array.from({ length: 28 }, (_, index) => index + 1).map((day) => (
                  <option key={day} value={day}>
                    día {day}
                  </option>
                ))}
              </Choice>
            </>
          )}
          a las
          <Hole
            type="time"
            name="at"
            aria-label="A qué hora"
            value={draft.at}
            onChange={(event) => set({ at: event.target.value.slice(0, 5) })}
          />
        </>
      );
    case "blocked":
      return <>Cuando una tarea lleva {days("Días bloqueada")} días o más bloqueada</>;
    case "due":
      return <>Cuando a una tarea le quedan {days("Días que faltan")} días o menos</>;
    case "overdue":
      return <>Cuando una tarea lleva {days("Días vencida")} días o más vencida</>;
    case "undecided":
      return <>Cuando una decisión lleva {days("Días de retraso")} días o más sin tomar tras su fecha</>;
    case "health":
      return (
        <>
          Cuando un proyecto pasa a
          <Choice
            name="level"
            aria-label="A qué estado"
            value={draft.level}
            onChange={(event) => set({ level: event.target.value as Draft["level"] })}
          >
            {(["YELLOW", "ORANGE", "RED"] as const).map((level) => (
              <option key={level} value={level}>
                {HEALTH[level].toLowerCase()}
              </option>
            ))}
          </Choice>
          {draft.level !== "RED" && "o peor"}
        </>
      );
    default: {
      const kpi = catalog.find((one) => one.key === draft.kpi);
      return (
        <>
          Cuando
          <Choice
            name="kpi"
            aria-label="Qué KPI"
            value={draft.kpi}
            onChange={(event) => {
              const next = catalog.find((one) => one.key === event.target.value);
              // Lo normal es querer saber cuándo empeora.
              set({ kpi: event.target.value, op: next?.direction === "down" ? "above" : "below" });
            }}
          >
            <option value="">elige un KPI</option>
            {[...Map.groupBy(catalog, (one) => one.category)].map(([category, own]) => (
              <optgroup key={category} label={category}>
                {own.map((one) => (
                  <option key={one.key} value={one.key}>
                    {one.name}
                  </option>
                ))}
              </optgroup>
            ))}
          </Choice>
          <Choice
            name="op"
            aria-label="En qué sentido"
            value={draft.op}
            onChange={(event) => set({ op: event.target.value as Draft["op"] })}
          >
            <option value="below">baja de</option>
            <option value="above">pasa de</option>
          </Choice>
          <Hole
            name="value"
            inputMode="decimal"
            aria-label="Límite"
            width="6rem"
            className="text-end"
            value={draft.value}
            onChange={(event) => set({ value: event.target.value })}
          />
          {kpi && unitMark(kpi.unit, currency)}
        </>
      );
    }
  }
}

function Where({ draft, set, isInvalid }: PartProps & { isInvalid: boolean }) {
  const projects = useProjects(draft.project_id);
  const isForOthers = draft.action !== "notify" || draft.to !== "me";
  // El que ya tiene sale siempre, aunque se haya archivado: en blanco parecería que mira a todos.
  const shown = projects.filter(
    (project) => !isForOthers || project.can_edit || project.id === draft.project_id,
  );
  return (
    <Choice
      name="project_id"
      aria-label="En qué proyecto"
      aria-invalid={isInvalid || undefined}
      value={draft.project_id}
      onChange={(event) => set({ project_id: event.target.value })}
    >
      <option value="">{needsProject(draft) ? "Elige un proyecto" : "Todos los proyectos que veo"}</option>
      {shown.map(projectOption).map(({ value, label }) => (
        <option key={value} value={value}>
          {label}
        </option>
      ))}
    </Choice>
  );
}

function Then({ draft, set, canWrite }: PartProps & { canWrite: boolean }) {
  const id = useId();
  const people = usePeopleNames();
  const templates = (useQuery(q.reportCatalog()).data?.templates ?? []).filter((template) =>
    template.scopes.includes(draft.project_id || needsProject(draft) ? "project" : "portfolio"),
  );
  const to = canWrite ? (
    <Choice
      name="to"
      aria-label="A quién"
      value={draft.to}
      onChange={(event) => set({ to: event.target.value as Recipient })}
    >
      {recipientsOf(draft).map((who) => (
        <option key={who} value={who}>
          {TO[who]}
        </option>
      ))}
    </Choice>
  ) : (
    TO.me
  );
  if (draft.action === "task") {
    return (
      <>
        <Hole
          name="title"
          aria-label="Título de la tarea"
          width="19rem"
          maxLength={240}
          value={draft.title}
          onChange={(event) => set({ title: event.target.value })}
        />
        para
        <Hole
          name="owner"
          aria-label="Responsable de la tarea"
          placeholder="sin asignar"
          width="11rem"
          list={id}
          value={draft.owner}
          onChange={(event) => set({ owner: event.target.value })}
        />
        <datalist id={id}>
          {people.map((name) => (
            <option key={name} value={name} />
          ))}
        </datalist>
        con
        <Hole
          name="due_in"
          inputMode="numeric"
          aria-label="Días laborables de plazo"
          width="3.5rem"
          className="text-end"
          value={draft.due_in}
          onChange={(event) => set({ due_in: event.target.value })}
        />
        días laborables de plazo
      </>
    );
  }
  if (draft.action === "report") {
    return (
      <>
        <Choice
          name="template"
          aria-label="Qué informe"
          value={templates.some((template) => template.key === draft.template) ? draft.template : ""}
          onChange={(event) => set({ template: event.target.value })}
        >
          <option value="">elige cuál</option>
          {templates.map((template) => (
            <option key={template.key} value={template.key}>
              {template.name}
            </option>
          ))}
        </Choice>
        y avisar {to}
      </>
    );
  }
  return (
    <>
      {to}
      <TextField
        name="message"
        label="Qué dirá el aviso"
        className="mt-1.5 w-full"
        maxLength={300}
        required={draft.trigger === "calendar"}
        missing="Escribe qué dirá el aviso."
        {...(draft.trigger === "calendar" ? {} : { hint: "Se añade a lo que haya pasado." })}
        value={draft.message}
        onChange={(event) => set({ message: event.target.value })}
      />
    </>
  );
}
