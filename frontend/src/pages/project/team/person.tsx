import { useQuery } from "@tanstack/react-query";
import { Plus, Trash2, UserPlus, X } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { api } from "@/api/client";
import { q, saver, touched, useAction } from "@/api/queries";
import type { AbsenceIo, PersonLoadOut, ProjectOut, ResourceOut, ResourcePatch } from "@/api/schema";
import { today } from "@/lib/dates";
import { dayMonth, nearDate, plural, quantity } from "@/lib/format";
import { usePeopleNames } from "@/project/fields";
import { Button, IconButton } from "@/ui/button";
import { confirm, Dialog, useClose } from "@/ui/dialog";
import { EditDate, EditNumber, EditText, Property } from "@/ui/edit";
import { CheckField, DateField, Form, FormDialog, NumberField, SuggestField, TextField } from "@/ui/form";
import { StatusIcon } from "@/ui/icons";
import { Avatar, TaskDot } from "@/ui/status";

/** Por encima de esto no cabe en la semana, aunque se apriete. */
export const TOO_MUCH = 110;

export function PersonSheet({
  project,
  name,
  person,
  load,
  onClose,
  onRename,
}: {
  project: ProjectOut;
  name: string;
  /** Sin ella, la persona tiene tareas pero no está dada de alta en el equipo. */
  person: ResourceOut | undefined;
  load: PersonLoadOut | undefined;
  onClose: () => void;
  onRename: (name: string) => void;
}) {
  const tasks = useQuery(q.tasks(project.id));
  const isLocked = !project.can_edit;
  const open = (tasks.data ?? [])
    .filter((task) => task.owner === name && task.status !== "DONE" && task.status !== "CANCELLED")
    .sort((a, b) => (a.planned_end ?? "9").localeCompare(b.planned_end ?? "9"));
  const touches = touched("project", project.id);
  const join = useAction(
    () => api.post("/projects/{project_id}/resources", { path: { project_id: project.id }, body: { name } }),
    { done: `${name} ya está en el equipo`, touches },
  );
  return (
    <Dialog
      sheet
      width="34rem"
      title={
        <span className="flex items-center gap-2.5">
          <Avatar name={name} size={30} />
          {name}
        </span>
      }
      description={
        load && load.remaining_hours > 0
          ? `Le quedan ${quantity(load.remaining_hours, "hours")} en ${plural(load.open_tasks, "tarea")}`
          : undefined
      }
      onClose={onClose}
      footer={person && !isLocked && <Leave project={project} person={person} />}
    >
      <div className="grid gap-6">
        {person ? (
          <Fields project={project} person={person} isLocked={isLocked} onRename={onRename} />
        ) : (
          <div className="grid justify-items-start gap-3">
            <p className="text-ink-2">
              No está en el equipo de este proyecto: no se conoce su dedicación ni sus ausencias.
            </p>
            {!isLocked && (
              <Button icon={UserPlus} busy={join.isPending} onClick={() => join.mutate()}>
                Añadir al equipo
              </Button>
            )}
          </div>
        )}
        <section>
          <h2 className="mb-1.5 text-base">Lo que tiene pendiente</h2>
          {open.length ? (
            <ul className="border-line border-t">
              {open.map((task) => (
                <li key={task.id} className="flex min-h-control items-center gap-2 border-line border-b">
                  <TaskDot status={task.status} />
                  <Link
                    to={`/projects/${project.id}/plan?item=${encodeURIComponent(task.key)}`}
                    className="min-w-0 flex-1 truncate py-1.5 hover:underline"
                  >
                    {task.title}
                  </Link>
                  <span className="tnum text-ink-2">
                    {task.planned_end ? nearDate(task.planned_end, today()) : "sin fecha"}
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-ink-2">Nada en este proyecto.</p>
          )}
        </section>
        {load && load.weeks.length > 0 && <Weeks weeks={load.weeks} />}
      </div>
    </Dialog>
  );
}

/** Las horas detrás de los porcentajes del mapa de carga. */
function Weeks({ weeks }: { weeks: PersonLoadOut["weeks"] }) {
  return (
    <section>
      <h2 className="mb-1.5 text-base">Horas por semana</h2>
      <table className="table">
        <thead>
          <tr>
            <th scope="col">Semana del</th>
            <th scope="col" className="num">
              Trabajo
            </th>
            <th scope="col" className="num">
              Caben
            </th>
          </tr>
        </thead>
        <tbody>
          {weeks.map((week) => (
            <tr key={week.start}>
              <td>{dayMonth(week.start)}</td>
              <td className="num">
                <span className="inline-flex items-center gap-1.5">
                  {(week.load_pct ?? 0) > TOO_MUCH || (week.capacity === 0 && week.hours > 0) ? (
                    <StatusIcon status="RED" size={14} label="No cabe:" />
                  ) : null}
                  {quantity(week.hours, "hours")}
                </span>
              </td>
              <td className="num">{week.capacity === 0 ? "fuera" : quantity(week.capacity, "hours")}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function Fields({
  project,
  person,
  isLocked,
  onRename,
}: {
  project: ProjectOut;
  person: ResourceOut;
  isLocked: boolean;
  onRename: (name: string) => void;
}) {
  const change = useAction(
    (body: ResourcePatch) =>
      api.patch("/projects/{project_id}/resources/{resource_id}", {
        path: { project_id: project.id, resource_id: person.id },
        body,
      }),
    {
      touches: touched("project", project.id),
      onDone: (saved) => {
        if (saved.name !== person.name) onRename(saved.name);
      },
    },
  );
  const save = saver(change);
  return (
    <>
      <div className="grid gap-0.5">
        <Property label="Nombre">
          {(id) => (
            <EditText
              id={id}
              isRequired
              value={person.name}
              maxLength={120}
              isLocked={isLocked}
              onSave={(name) => name && save({ name })}
            />
          )}
        </Property>
        <Property label="Función">
          {(id) => (
            <EditText
              id={id}
              value={person.role}
              maxLength={80}
              isLocked={isLocked}
              placeholder="Sin indicar"
              onSave={(role) => save({ role })}
            />
          )}
        </Property>
        <Property label="Dedicación" hint="Parte de su jornada que pone en este proyecto.">
          {(id) => (
            <EditNumber
              id={id}
              value={person.allocation_pct}
              max={200}
              suffix="%"
              isLocked={isLocked}
              placeholder="Sin indicar"
              onSave={(allocation_pct) => save({ allocation_pct })}
            />
          )}
        </Property>
        <Property label="Desde">
          {(id) => (
            <EditDate
              id={id}
              value={person.available_from}
              isLocked={isLocked}
              onSave={(available_from) => save({ available_from })}
            />
          )}
        </Property>
        <Property label="Hasta">
          {(id) => (
            <EditDate
              id={id}
              value={person.available_to}
              isLocked={isLocked}
              onSave={(available_to) => save({ available_to })}
            />
          )}
        </Property>
        <Property label="Persona clave" hint="Si falta, nadie más puede hacer su trabajo.">
          {(id) => (
            <span className="flex min-h-control items-center px-2">
              <input
                id={id}
                type="checkbox"
                checked={person.key_resource}
                disabled={isLocked}
                className="size-4 accent-accent"
                onChange={(event) => save({ key_resource: event.target.checked })}
              />
            </span>
          )}
        </Property>
      </div>
      <Absences
        absences={person.absences}
        isLocked={isLocked}
        onSave={(absences) => change.mutateAsync({ absences })}
      />
    </>
  );
}

function Absences({
  absences,
  isLocked,
  onSave,
}: {
  absences: readonly AbsenceIo[];
  isLocked: boolean;
  onSave: (absences: AbsenceIo[]) => Promise<unknown>;
}) {
  const [adding, setAdding] = useState(false);
  const now = today();
  const sorted = [...absences].sort((a, b) => a.start.localeCompare(b.start));
  return (
    <section>
      <h2 className="mb-1.5 text-base">Ausencias</h2>
      {sorted.length ? (
        <ul className="border-line border-t">
          {sorted.map((absence) => (
            <li
              key={`${absence.start} ${absence.end}`}
              className="flex min-h-control items-center gap-2 border-line border-b"
            >
              <span className="min-w-0 flex-1 py-1.5">
                {absence.start === absence.end
                  ? nearDate(absence.start, now)
                  : `${nearDate(absence.start, now)} – ${nearDate(absence.end, now)}`}
                {absence.reason && <span className="text-ink-2"> · {absence.reason}</span>}
              </span>
              {!isLocked && (
                <IconButton
                  icon={X}
                  size="sm"
                  label={`Quitar la ausencia del ${nearDate(absence.start, now)}`}
                  onClick={() => void onSave(absences.filter((one) => one !== absence))}
                />
              )}
            </li>
          ))}
        </ul>
      ) : (
        !adding && <p className="text-ink-2">Ninguna anotada.</p>
      )}
      {adding ? (
        <Form
          className="mt-3 grid gap-3 rounded-md bg-sunken p-3"
          check={(values) => {
            const [start, end] = [values.text("start"), values.text("end")];
            return start && end && end < start ? { end: "Es anterior al primer día." } : null;
          }}
          onSubmit={async (values) => {
            const start = values.required("start");
            await onSave([
              ...absences,
              { start, end: values.text("end") ?? start, reason: values.text("reason") },
            ]);
            setAdding(false);
          }}
        >
          <div className="grid gap-3 sm:grid-cols-2">
            <DateField name="start" label="Primer día" required missing="Elige el primer día." />
            <DateField name="end" label="Último día" />
          </div>
          <TextField name="reason" label="Motivo" maxLength={80} placeholder="Vacaciones, formación…" />
          <div className="flex gap-2">
            <Button type="submit" variant="primary" size="sm">
              Añadir
            </Button>
            <Button size="sm" onClick={() => setAdding(false)}>
              Cancelar
            </Button>
          </div>
        </Form>
      ) : (
        !isLocked && (
          <Button
            variant="quiet"
            size="sm"
            icon={Plus}
            className="mt-2 -ms-2"
            onClick={() => setAdding(true)}
          >
            Añadir una ausencia
          </Button>
        )
      )}
    </section>
  );
}

function Leave({ project, person }: { project: ProjectOut; person: ResourceOut }) {
  const close = useClose();
  const remove = useAction(
    () =>
      api.delete("/projects/{project_id}/resources/{resource_id}", {
        path: { project_id: project.id, resource_id: person.id },
      }),
    {
      done: `${person.name} ya no está en el equipo`,
      onDone: () => close(true),
      touches: touched("project", project.id),
    },
  );
  return (
    <Button
      variant="danger"
      icon={Trash2}
      className="me-auto"
      busy={remove.isPending}
      onClick={async () => {
        const isSure = await confirm({
          title: `¿Quitar a ${person.name} del equipo?`,
          text: "Sus tareas siguen a su nombre: reasígnalas en el plan si ya no las va a hacer.",
          action: "Quitar",
        });
        if (isSure) remove.mutate();
      }}
    >
      Quitar del equipo
    </Button>
  );
}

export function AddPerson({ project, onClose }: { project: ProjectOut; onClose: () => void }) {
  const names = usePeopleNames();
  const resources = useQuery(q.resources(project.id));
  const taken = new Set((resources.data ?? []).map((person) => person.name));
  const add = useAction(
    (body: { name: string; role: string | null; allocation_pct: number | null; key_resource: boolean }) =>
      api.post("/projects/{project_id}/resources", { path: { project_id: project.id }, body }),
    { done: (saved) => `${saved.name} ya está en el equipo`, touches: touched("project", project.id) },
  );
  return (
    <FormDialog
      title="Añadir a alguien al equipo"
      description="Sirve para repartir la carga y prever fechas. No le da acceso al proyecto."
      submit="Añadir"
      onClose={onClose}
      check={(values) => (taken.has(values.text("name") ?? "") ? { name: "Ya está en el equipo." } : null)}
      onSubmit={(values) =>
        add.mutateAsync({
          name: values.required("name"),
          role: values.text("role"),
          allocation_pct: values.number("allocation_pct"),
          key_resource: values.flag("key_resource"),
        })
      }
    >
      <SuggestField
        name="name"
        label="Nombre"
        required
        maxLength={120}
        missing="Escribe el nombre."
        suggestions={names.filter((name) => !taken.has(name))}
      />
      <div className="grid gap-4 sm:grid-cols-2">
        <TextField name="role" label="Función" maxLength={80} />
        <NumberField
          name="allocation_pct"
          label="Dedicación"
          min={0}
          max={200}
          defaultValue={100}
          suffix="%"
        />
      </div>
      <CheckField
        name="key_resource"
        label="Es una persona clave"
        hint="Si falta, nadie más puede hacer su trabajo."
      />
    </FormDialog>
  );
}
