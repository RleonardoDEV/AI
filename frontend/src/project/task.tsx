import { useQuery } from "@tanstack/react-query";
import { Trash2, X } from "lucide-react";
import { type ReactNode, useId, useMemo } from "react";
import { api } from "@/api/client";
import { q, saver, touched, useAction } from "@/api/queries";
import type { Level, ProjectOut, ScheduledTaskOut, TaskOut, TaskPatch, TaskStatus } from "@/api/schema";
import { Comments } from "@/comments/thread";
import { daysText, nearDate, relativeDay } from "@/lib/format";
import { LEVEL, TASK_STATUS } from "@/lib/labels";
import { Button, IconButton } from "@/ui/button";
import { confirm, Dialog, useClose } from "@/ui/dialog";
import { EditArea, EditDate, EditNumber, EditSelect, EditText, Property } from "@/ui/edit";
import { options } from "@/ui/form";
import { Bones, Empty } from "@/ui/page";
import { Tag, TaskDot } from "@/ui/status";
import { Checklist } from "./checklist";
import { useTaskChange } from "./edits";
import { useTeamNames } from "./fields";

/** La ficha de una tarea. Cada dato se guarda al cambiarlo. */
export function TaskSheet({
  project,
  taskKey,
  onOpen,
  onClose,
}: {
  project: ProjectOut;
  taskKey: string;
  onOpen: (key: string) => void;
  onClose: () => void;
}) {
  const tasks = useQuery(q.tasks(project.id));
  const schedule = useQuery(q.schedule(project.id));
  const task = tasks.data?.find((item) => item.key === taskKey);
  return (
    <Dialog
      sheet
      width="38rem"
      title={
        <span className="flex items-center gap-2 font-[560] text-base text-ink-2">
          {task && <TaskDot status={task.status} />}
          {taskKey}
          {task?.milestone && <Tag>Hito</Tag>}
        </span>
      }
      onClose={onClose}
      footer={task && project.can_edit ? <Remove project={project} task={task} /> : undefined}
    >
      {!tasks.data ? (
        <Bones rows={10} />
      ) : task ? (
        <Detail
          key={task.id}
          project={project}
          task={task}
          tasks={tasks.data}
          plan={schedule.data?.tasks.find((item) => item.key === taskKey)}
          today={schedule.data?.as_of}
          onOpen={onOpen}
        />
      ) : (
        <Empty title="Esta tarea ya no está en el plan" compact>
          Puede que alguien la haya borrado.
        </Empty>
      )}
    </Dialog>
  );
}

function Detail({
  project,
  task,
  tasks,
  plan,
  today,
  onOpen,
}: {
  project: ProjectOut;
  task: TaskOut;
  tasks: readonly TaskOut[];
  plan: ScheduledTaskOut | undefined;
  today: string | undefined;
  onOpen: (key: string) => void;
}) {
  const change = useTaskChange(project.id);
  const names = useTeamNames(project.id);
  const isLocked = !project.can_edit;
  const send = saver(change);
  const save = (patch: TaskPatch) => send({ id: task.id, patch });
  const phases = useMemo(() => [...new Set(tasks.flatMap((item) => item.phase ?? []))], [tasks]);
  const next = tasks.filter((item) => item.depends_on.includes(task.key));

  return (
    <div className="grid gap-6">
      <div>
        <EditArea
          isLine
          isRequired
          aria-label="Título"
          value={task.title}
          maxLength={240}
          isLocked={isLocked}
          className="wide -mx-2 font-[640] text-lg leading-6!"
          onSave={(title) => title && save({ title })}
        />
        {plan && today && <Outlook task={task} plan={plan} today={today} />}
      </div>

      <div className="grid gap-0.5">
        <Property label="Estado">
          {(id) => (
            <EditSelect<TaskStatus>
              id={id}
              value={task.status}
              options={options(TASK_STATUS)}
              isLocked={isLocked}
              onSave={(status) => status && save({ status })}
            />
          )}
        </Property>
        {task.status === "BLOCKED" && (
          <Property
            label="Qué la bloquea"
            hint={task.blocked_since && today && `Parada desde ${relativeDay(task.blocked_since, today)}`}
          >
            {(id) => (
              <EditArea
                id={id}
                value={task.blocked_reason}
                maxLength={240}
                isLocked={isLocked}
                placeholder="Escribe qué falta para seguir"
                onSave={(blocked_reason) => save({ blocked_reason })}
              />
            )}
          </Property>
        )}
        {!task.milestone && (
          <Property label="Responsable">
            {(id) => (
              <EditText
                id={id}
                value={task.owner}
                suggestions={names}
                maxLength={120}
                isLocked={isLocked}
                placeholder="Sin asignar"
                onSave={(owner) => save({ owner })}
              />
            )}
          </Property>
        )}
        {task.milestone ? (
          <Property label="Fecha">
            {(id) => (
              <EditDate
                id={id}
                value={task.planned_end}
                isLocked={isLocked}
                onSave={(date) => save({ planned_start: date, planned_end: date })}
              />
            )}
          </Property>
        ) : (
          <>
            <Property label="Inicio previsto">
              {(id) => (
                <EditDate
                  id={id}
                  value={task.planned_start}
                  isLocked={isLocked}
                  onSave={(planned_start) => save({ planned_start })}
                />
              )}
            </Property>
            <Property label="Fin previsto">
              {(id) => (
                <EditDate
                  id={id}
                  value={task.planned_end}
                  isLocked={isLocked}
                  onSave={(planned_end) => save({ planned_end })}
                />
              )}
            </Property>
          </>
        )}
        {task.actual_start && (
          <Property label="Empezó">
            {(id) => (
              <EditDate
                id={id}
                value={task.actual_start}
                isLocked={isLocked}
                onSave={(actual_start) => save({ actual_start })}
              />
            )}
          </Property>
        )}
        {task.actual_end && (
          <Property label="Terminó">
            {(id) => (
              <EditDate
                id={id}
                value={task.actual_end}
                isLocked={isLocked}
                onSave={(actual_end) => save({ actual_end })}
              />
            )}
          </Property>
        )}
        {!task.milestone && (
          <>
            <Property label="Avance">
              {(id) => (
                <EditNumber
                  id={id}
                  value={task.progress_pct}
                  max={100}
                  suffix="%"
                  isLocked={isLocked}
                  placeholder={plan?.progress_source === "hours" ? "Según las horas" : "Sin declarar"}
                  onSave={(progress_pct) => save({ progress_pct })}
                />
              )}
            </Property>
            <Property label="Horas estimadas">
              {(id) => (
                <EditNumber
                  id={id}
                  value={task.estimated_hours}
                  suffix="h"
                  isLocked={isLocked}
                  placeholder="Sin estimar"
                  onSave={(estimated_hours) => save({ estimated_hours })}
                />
              )}
            </Property>
            <Property label="Horas dedicadas">
              {(id) => (
                <EditNumber
                  id={id}
                  value={task.actual_hours}
                  suffix="h"
                  isLocked={isLocked}
                  placeholder="Sin anotar"
                  onSave={(actual_hours) => save({ actual_hours })}
                />
              )}
            </Property>
          </>
        )}
        <Property label="Prioridad">
          {(id) => (
            <EditSelect<Level>
              id={id}
              value={task.priority}
              options={options(LEVEL, ["HIGH", "MEDIUM", "LOW"])}
              empty="Sin prioridad"
              isLocked={isLocked}
              className={task.priority ? undefined : "text-ink-2"}
              onSave={(priority) => save({ priority })}
            />
          )}
        </Property>
        <Property label="Fase">
          {(id) => (
            <EditText
              id={id}
              value={task.phase}
              suggestions={phases}
              maxLength={80}
              isLocked={isLocked}
              placeholder="Sin fase"
              onSave={(phase) => save({ phase })}
            />
          )}
        </Property>
        <Property label="Es un hito">
          {(id) => (
            <span className="flex min-h-control items-center px-2">
              <input
                id={id}
                type="checkbox"
                checked={task.milestone}
                disabled={isLocked}
                className="size-4 accent-accent"
                onChange={(event) => save({ milestone: event.target.checked })}
              />
            </span>
          )}
        </Property>
      </div>

      <Part title="Depende de">
        <Dependencies task={task} tasks={tasks} isLocked={isLocked} onSave={save} onOpen={onOpen} />
      </Part>
      {next.length > 0 && (
        <Part title="La esperan">
          <TaskLinks tasks={next} onOpen={onOpen} />
        </Part>
      )}
      <Part
        title="Pasos"
        note={
          task.checklist.length
            ? `${task.checklist.filter((item) => item.done).length} de ${task.checklist.length}`
            : undefined
        }
      >
        <Checklist items={task.checklist} isLocked={isLocked} onSave={(checklist) => save({ checklist })} />
      </Part>
      {(task.description || !isLocked) && (
        <Part title="Descripción">
          <EditArea
            aria-label="Descripción"
            value={task.description}
            maxLength={8000}
            isLocked={isLocked}
            placeholder="Añade contexto, criterios o enlaces"
            className="-mx-2 min-h-16"
            onSave={(description) => save({ description })}
          />
        </Part>
      )}
      <Part title="Comentarios">
        <Comments place={{ project_id: project.id, target: "task", key: task.key }} />
      </Part>
    </div>
  );
}

function Part({ title, note, children }: { title: string; note?: string | undefined; children: ReactNode }) {
  return (
    <section>
      <h2 className="mb-1.5 flex items-baseline gap-2 text-base">
        {title}
        {note && <span className="font-normal text-ink-2 [font-stretch:100%]">{note}</span>}
      </h2>
      {children}
    </section>
  );
}

/** Lo que el cálculo dice de esta tarea, en una frase. */
function Outlook({ task, plan, today }: { task: TaskOut; plan: ScheduledTaskOut; today: string }) {
  if (task.status === "DONE" || task.status === "CANCELLED") return null;
  if (plan.supposed) {
    return (
      <p className="mt-1 text-ink-2">
        {task.milestone
          ? "Sin una fecha no se puede prever cuándo se cumplirá."
          : "Sin fechas no se puede prever cuándo terminará."}
      </p>
    );
  }
  const late = plan.slip_days;
  const finish = nearDate(plan.finish, today);
  return (
    <p className="mt-1 text-ink-2">
      Al ritmo actual terminará el <b className="font-[600] text-ink">{finish}</b>
      {late > 0 ? `, ${daysText(late)} tarde` : late < 0 ? `, ${daysText(-late)} antes de lo previsto` : ""}.{" "}
      {plan.critical
        ? "Está en la ruta crítica: si se retrasa, se retrasa el proyecto."
        : plan.float_days >= 1
          ? `Tiene un margen de ${daysText(Math.floor(plan.float_days))} antes de retrasar el proyecto.`
          : ""}
    </p>
  );
}

function TaskLinks({
  tasks,
  onOpen,
  onRemove,
}: {
  tasks: readonly TaskOut[];
  onOpen: (key: string) => void;
  onRemove?: ((key: string) => void) | undefined;
}) {
  return (
    <ul className="border-line border-t">
      {tasks.map((task) => (
        <li key={task.key} className="flex min-h-control items-center gap-2 border-line border-b">
          <TaskDot status={task.status} />
          <button
            type="button"
            className="min-w-0 flex-1 truncate py-1.5 text-start hover:underline"
            onClick={() => onOpen(task.key)}
          >
            {task.title}
          </button>
          {task.planned_end && (
            <span className="tnum text-ink-2">{nearDate(task.planned_end, task.planned_end)}</span>
          )}
          {onRemove && (
            <IconButton
              icon={X}
              size="sm"
              label={`Dejar de depender de «${task.title}»`}
              onClick={() => onRemove(task.key)}
            />
          )}
        </li>
      ))}
    </ul>
  );
}

function Dependencies({
  task,
  tasks,
  isLocked,
  onSave,
  onOpen,
}: {
  task: TaskOut;
  tasks: readonly TaskOut[];
  isLocked: boolean;
  onSave: (patch: TaskPatch) => void;
  onOpen: (key: string) => void;
}) {
  const list = useId();
  const before = task.depends_on.flatMap((key) => tasks.find((item) => item.key === key) ?? []);
  const others = tasks.filter(
    (item) => item.key !== task.key && !task.depends_on.includes(item.key) && item.status !== "CANCELLED",
  );

  function add(field: HTMLInputElement) {
    const typed = field.value.trim();
    const found = others.find((item) => typed === nameOf(item) || typed.toUpperCase() === item.key);
    if (!found) return;
    field.value = "";
    onSave({ depends_on: [...task.depends_on, found.key] });
  }

  return (
    <>
      {before.length > 0 && (
        <TaskLinks
          tasks={before}
          onOpen={onOpen}
          onRemove={
            isLocked
              ? undefined
              : (key) => onSave({ depends_on: task.depends_on.filter((other) => other !== key) })
          }
        />
      )}
      {isLocked ? (
        !before.length && <p className="text-ink-2">De nada.</p>
      ) : (
        <>
          <input
            list={list}
            type="text"
            autoComplete="off"
            aria-label="Añadir una tarea de la que depende"
            placeholder="Escribe el nombre de la tarea que va antes"
            className="-mx-2 mt-1 min-h-control w-[calc(100%+1rem)] rounded-md border border-transparent bg-transparent px-2 placeholder:text-ink-2 hover:border-line-2 focus:border-field"
            onChange={(event) => add(event.currentTarget)}
          />
          <datalist id={list}>
            {others.map((item) => (
              <option key={item.key} value={nameOf(item)} />
            ))}
          </datalist>
        </>
      )}
    </>
  );
}

const nameOf = (task: TaskOut) => `${task.title} (${task.key})`;

function Remove({ project, task }: { project: ProjectOut; task: TaskOut }) {
  const close = useClose();
  const remove = useAction(
    () =>
      api.delete("/projects/{project_id}/tasks/{task_id}", {
        path: { project_id: project.id, task_id: task.id },
      }),
    { done: "Tarea borrada", onDone: () => close(true), touches: touched("project", project.id) },
  );
  return (
    <Button
      variant="danger"
      icon={Trash2}
      busy={remove.isPending}
      className="me-auto"
      onClick={async () => {
        const isSure = await confirm({
          title: `¿Borrar «${task.title}»?`,
          text: "Se borran también sus pasos y sus comentarios. Las tareas que dependían de ella dejan de esperarla.",
          action: "Borrar",
        });
        if (isSure) remove.mutate();
      }}
    >
      Borrar la tarea
    </Button>
  );
}
