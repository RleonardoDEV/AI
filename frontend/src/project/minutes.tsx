import { useQuery } from "@tanstack/react-query";
import { NotebookPen } from "lucide-react";
import { useState } from "react";
import { api } from "@/api/client";
import { q, touched, useAction } from "@/api/queries";
import type { MinutesItemOut, MinutesOut, ProjectOut } from "@/api/schema";
import { cx } from "@/lib/cx";
import { today } from "@/lib/dates";
import { plural, shortDate } from "@/lib/format";
import { Button } from "@/ui/button";
import { Dialog, useClose } from "@/ui/dialog";
import { DateField, FormDialog, inputClass, SelectField, TextArea } from "@/ui/form";
import { StatusIcon } from "@/ui/icons";
import { Empty } from "@/ui/page";
import { Tag } from "@/ui/status";
import { useTeamNames } from "./fields";

const KIND: Record<MinutesItemOut["kind"], string> = {
  task: "Tarea nueva",
  decision: "Decisión tomada",
  open_decision: "Decisión pendiente",
  risk: "Riesgo",
  issue: "Incidencia",
  change: "Cambio de alcance",
  progress: "Avance de una tarea",
};

interface Reading {
  result: MinutesOut;
  /** Lo que se pegó, para poder guardarlo como documento. */
  text: string | null;
}

/** De un acta a tareas, decisiones y riesgos, cada uno con la frase de la que sale. */
export function MinutesDialog({
  project,
  document_id,
  onClose,
}: {
  project: ProjectOut;
  document_id?: string;
  onClose: () => void;
}) {
  const [reading, setReading] = useState<Reading | null>(null);
  if (reading) return <Review project={project} reading={reading} onClose={onClose} />;
  return <Source project={project} document_id={document_id} onRead={setReading} onClose={onClose} />;
}

function Source({
  project,
  document_id,
  onRead,
  onClose,
}: {
  project: ProjectOut;
  document_id: string | undefined;
  onRead: (reading: Reading) => void;
  onClose: () => void;
}) {
  const documents = useQuery(q.documents(project.id));
  const [chosen, setChosen] = useState(document_id ?? "");
  return (
    <FormDialog
      title="Pasar un acta al plan"
      description="Lee el acta y propone tareas, decisiones, riesgos e incidencias. Tú eliges qué se añade."
      submit="Leer el acta"
      width="44rem"
      onClose={onClose}
      check={(values) =>
        !chosen && (values.text("text")?.length ?? 0) < 10
          ? { text: "Pega el acta o elige un documento del proyecto." }
          : null
      }
      onSubmit={async (values) => {
        const text = chosen ? null : values.text("text");
        const result = await api.post("/projects/{project_id}/minutes", {
          path: { project_id: project.id },
          body: { text, document_id: chosen || null, held_on: values.text("held_on") },
        });
        onRead({ result, text });
        return false;
      }}
    >
      {Boolean(documents.data?.length) && (
        <SelectField
          name="document"
          label="De dónde"
          value={chosen}
          onChange={(event) => setChosen(event.target.value)}
          empty="Pegar el texto"
          options={(documents.data ?? []).map((item) => ({ value: item.id, label: item.name }))}
        />
      )}
      {!chosen && (
        <TextArea
          name="text"
          label="Acta o notas de la reunión"
          required
          rows={12}
          maxLength={60000}
          placeholder={
            "Marta prepara el presupuesto antes del 15 de enero.\nSe decide aplazar la quinta sociedad."
          }
          hint="Las fechas y las personas tienen que estar escritas: lo que no se dice se deja en blanco."
        />
      )}
      <DateField
        name="held_on"
        label="Fecha de la reunión"
        max={today()}
        className="sm:w-60"
        hint="Para entender «el próximo martes». Si el acta la lleva, no hace falta."
      />
    </FormDialog>
  );
}

type Body = Record<string, unknown>;

/** El campo de cada tipo de cambio que hace de título y el que hace de plazo. */
function fieldsOf(item: MinutesItemOut): { title: string; due: string | null } | null {
  switch (item.item.kind) {
    case "create_task":
      return { title: "title", due: "planned_end" };
    case "create_risk":
      return { title: "description", due: "due_date" };
    case "create_register":
      // Una decisión ya tomada no tiene plazo.
      return { title: "title", due: item.kind === "decision" ? null : "due_date" };
    default:
      // Lo que se dice de una tarea que ya existe se acepta o no, pero no se reescribe aquí.
      return null;
  }
}

/** Datos que ya se pueden cambiar en los campos: enseñarlos dos veces sería contradecirse. */
const EDITABLE = new Set([
  "Responsable",
  "Fin planificado",
  "Fecha límite",
  "Vence",
  "Título",
  "Descripción",
]);

interface Point {
  id: number;
  source: MinutesItemOut;
  isOn: boolean;
  body: Body;
}

function Review({
  project,
  reading,
  onClose,
}: {
  project: ProjectOut;
  reading: Reading;
  onClose: () => void;
}) {
  const { result, text } = reading;
  const names = useTeamNames(project.id);
  const [points, setPoints] = useState<Point[]>(() =>
    result.items.map((source, id) => ({
      id,
      source,
      isOn: source.is_suggested,
      body: source.item.body as Body,
    })),
  );
  const [saves, setSaves] = useState(true);
  const chosen = points.filter((point) => point.isOn);
  const change = (id: number, next: Partial<Point>) =>
    setPoints(points.map((point) => (point.id === id ? { ...point, ...next } : point)));

  return (
    <Dialog
      title="Lo que dice el acta"
      description={`Reunión del ${shortDate(result.held_on)}${result.source ? ` · ${result.source}` : ""}`}
      width="50rem"
      onClose={onClose}
      isDirty={() => chosen.length > 0}
      footer={
        points.length > 0 && (
          <Apply
            project={project}
            points={chosen}
            save={text && saves ? { name: `Acta del ${shortDate(result.held_on)}`, text } : null}
          />
        )
      }
    >
      {result.notes.map((note) => (
        <p key={note} className="mb-4 flex gap-2.5 rounded-md bg-warning-soft px-3 py-2">
          <span className="mt-0.5">
            <StatusIcon status="YELLOW" />
          </span>
          {note}
        </p>
      ))}
      {points.length ? (
        <>
          <ul className="border-line border-t">
            {points.map((point) => (
              <PointRow
                key={point.id}
                point={point}
                names={names}
                isPasted={Boolean(text)}
                onChange={(next) => change(point.id, next)}
              />
            ))}
          </ul>
          {text && (
            <label className="mt-4 flex items-start gap-2.5">
              <input
                type="checkbox"
                checked={saves}
                className="mt-0.5 size-4 accent-accent"
                onChange={(event) => setSaves(event.target.checked)}
              />
              <span>
                Guardar el acta entre los documentos del proyecto
                <span className="block text-ink-2 text-sm">
                  Así se podrá buscar y el copiloto podrá citarla. Se borra sola a los 180 días.
                </span>
              </span>
            </label>
          )}
        </>
      ) : (
        <Empty title="No se ha encontrado nada que añadir" compact>
          Se buscan compromisos con persona o fecha, decisiones, riesgos, incidencias y cambios de alcance.
        </Empty>
      )}
      {result.engine === "local" && (
        <p className="mt-5 text-ink-2 text-sm">
          Leído con reglas, sin un modelo de IA: entiende frases directas como «Marta entrega el informe el
          viernes». Revisa que no falte nada.
        </p>
      )}
    </Dialog>
  );
}

function PointRow({
  point,
  names,
  isPasted,
  onChange,
}: {
  point: Point;
  names: readonly string[];
  /** Quien lo acaba de pegar ya sabe dónde está; de un documento sí se dice el apartado. */
  isPasted: boolean;
  onChange: (next: Partial<Point>) => void;
}) {
  const { source, isOn, body } = point;
  const fields = fieldsOf(source);
  const set = (key: string, value: string) => onChange({ body: { ...body, [key]: value || null } });
  const read = (key: string) => String(body[key] ?? "");
  const rest = source.details.filter(([name]) => !fields || !EDITABLE.has(name));
  const list = `personas-${point.id}`;
  const due = fields?.due;
  return (
    <li className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 border-line border-b py-3.5">
      <input
        type="checkbox"
        checked={isOn}
        aria-label={`Añadir: ${source.title}`}
        className="mt-1 size-4 accent-accent"
        onChange={(event) => onChange({ isOn: event.target.checked })}
      />
      <div className={cx("grid gap-2 transition-opacity", !isOn && "opacity-60")}>
        <p className="flex flex-wrap items-center gap-2">
          <Tag tone={source.kind === "risk" || source.kind === "issue" ? "warning" : "plain"}>
            {KIND[source.kind]}
          </Tag>
          {source.similar && (
            <Tag tone="outline">
              Se parece a «{source.similar.title}» ({source.similar.key})
            </Tag>
          )}
        </p>
        {fields ? (
          <div className="grid gap-2 items-start sm:grid-cols-[minmax(0,1fr)_11rem_9.5rem]">
            <textarea
              aria-label="Título"
              value={read(fields.title)}
              rows={1}
              maxLength={240}
              disabled={!isOn}
              className={cx(inputClass, "field-sizing-content resize-none py-1.5 font-[560]")}
              // El título es una línea que se parte sola, no un texto con párrafos.
              onChange={(event) => set(fields.title, event.target.value.replace(/\n/g, " "))}
            />
            <input
              aria-label="Responsable"
              value={read("owner")}
              list={list}
              maxLength={120}
              disabled={!isOn}
              placeholder="Sin responsable"
              className={inputClass}
              onChange={(event) => set("owner", event.target.value)}
            />
            <datalist id={list}>
              {names.map((name) => (
                <option key={name} value={name} />
              ))}
            </datalist>
            {due && (
              <input
                type="date"
                aria-label="Fecha límite"
                value={read(due)}
                disabled={!isOn}
                className={inputClass}
                onChange={(event) => set(due, event.target.value)}
              />
            )}
          </div>
        ) : (
          <p className="font-[560]">{source.title}</p>
        )}
        {rest.length > 0 && (
          <p className="text-ink-2">{rest.map(([name, value]) => `${name}: ${value}`).join(" · ")}</p>
        )}
        <blockquote className="border-line-2 border-s-2 ps-3 text-ink-2">
          {source.quote}
          {!isPasted && <cite className="block text-sm not-italic">{source.locator}</cite>}
        </blockquote>
        {source.notes.map((note) => (
          <p key={note} className="flex gap-2 text-sm">
            <span className="mt-0.5">
              <StatusIcon status="YELLOW" size={13} />
            </span>
            {note}
          </p>
        ))}
      </div>
    </li>
  );
}

function Apply({
  project,
  points,
  save,
}: {
  project: ProjectOut;
  points: readonly Point[];
  save: { name: string; text: string } | null;
}) {
  const close = useClose();
  const apply = useAction(
    () =>
      api.post("/projects/{project_id}/minutes/apply", {
        path: { project_id: project.id },
        body: {
          items: points.map(({ source, body }) => ({ ...source.item, body })) as never,
          save,
        },
      }),
    {
      done: (result) =>
        `${plural(result.applied.length, "cambio aplicado", "cambios aplicados")} desde el acta`,
      onDone: () => close(true),
      touches: touched("project", project.id),
    },
  );
  const isIncomplete = points.some((point) => {
    const fields = fieldsOf(point.source);
    return fields && !String(point.body[fields.title] ?? "").trim();
  });
  return (
    <>
      <Button onClick={() => close()}>Cancelar</Button>
      <Button
        variant="primary"
        icon={NotebookPen}
        busy={apply.isPending}
        disabled={!points.length || isIncomplete}
        onClick={() => apply.mutate()}
      >
        {points.length ? `Añadir ${plural(points.length, "punto")}` : "Añadir"}
      </Button>
    </>
  );
}
