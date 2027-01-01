import { ChevronDown, Flag, Plus } from "lucide-react";
import { useMemo, useRef, useState } from "react";
import { api } from "@/api/client";
import { touched, useAction } from "@/api/queries";
import type { BulkTaskPatch, Level, ProjectOut, TaskOut, TaskStatus } from "@/api/schema";
import { cx } from "@/lib/cx";
import { daysText, nearDate, plural, quantity } from "@/lib/format";
import { LEVEL, TASK_STATUS } from "@/lib/labels";
import { useTaskChange } from "@/project/edits";
import { useTeamNames } from "@/project/fields";
import { Button } from "@/ui/button";
import { confirm } from "@/ui/dialog";
import { Menu, MenuChoice, MenuChoices } from "@/ui/menu";
import { LevelMark, Person, Progress, TaskDot } from "@/ui/status";
import { type Group, type Item, NO_PHASE, spanOf } from "./model";

interface PlanTableProps {
  project: ProjectOut;
  groups: readonly Group[];
  today: string;
  onOpen: (key: string) => void;
  selected: string;
}

const HEAD = "@max-3xl:hidden";
const WIDE = "@max-5xl:hidden";

export function PlanTable({ project, groups, today, onOpen, selected }: PlanTableProps) {
  const [closed, setClosed] = useState<ReadonlySet<string>>(new Set());
  const [marked, setMarked] = useState<ReadonlySet<string>>(new Set());
  const canEdit = project.can_edit;
  const all = useMemo(() => groups.flatMap((group) => group.items), [groups]);
  // Un filtro puede haber quitado de la vista algo que estaba marcado: no se cambia a ciegas.
  const chosen = all.filter((item) => marked.has(item.task.id));

  function mark(ids: readonly string[], isOn: boolean) {
    const next = new Set(marked);
    for (const id of ids) {
      if (isOn) next.add(id);
      else next.delete(id);
    }
    setMarked(next);
  }

  return (
    <div className="@container">
      {/* biome-ignore lint/a11y/noNoninteractiveTabindex: con el teclado también hay que poder desplazarla */}
      <section aria-label="Tareas del plan" tabIndex={0} className="scroll-x">
        <table className="table">
          <thead>
            <tr>
              {canEdit && (
                <th scope="col" className="w-8">
                  <input
                    type="checkbox"
                    aria-label="Marcar todas"
                    className="block size-4 accent-accent"
                    checked={chosen.length > 0 && chosen.length === all.length}
                    ref={(box) => {
                      if (box) box.indeterminate = chosen.length > 0 && chosen.length < all.length;
                    }}
                    onChange={(event) =>
                      mark(
                        all.map((item) => item.task.id),
                        event.target.checked,
                      )
                    }
                  />
                </th>
              )}
              <th scope="col">Tarea</th>
              <th scope="col" className={HEAD}>
                Responsable
              </th>
              <th scope="col" className={`num ${WIDE}`}>
                Inicio
              </th>
              <th scope="col" className="num">
                Fin
              </th>
              <th scope="col" className="num">
                Previsión
              </th>
              <th scope="col" className={`${HEAD} w-36`}>
                Avance
              </th>
              <th scope="col" className={WIDE}>
                Prioridad
              </th>
            </tr>
          </thead>
          {groups.map((group) => {
            const isOpen = !closed.has(group.phase);
            const span = spanOf(group.items);
            const done = group.items.filter((item) => !item.isOpen).length;
            return (
              <tbody key={group.phase}>
                <tr>
                  <th
                    scope="rowgroup"
                    colSpan={canEdit ? 8 : 7}
                    className="ps-0! text-base! text-ink! font-[620]!"
                  >
                    <button
                      type="button"
                      aria-expanded={isOpen}
                      className="flex min-h-control w-full items-center gap-1 text-start"
                      onClick={() => {
                        const next = new Set(closed);
                        if (!next.delete(group.phase)) next.add(group.phase);
                        setClosed(next);
                      }}
                    >
                      <ChevronDown
                        size={16}
                        strokeWidth={1.75}
                        aria-hidden="true"
                        className={cx("text-ink-2 transition-transform", !isOpen && "-rotate-90")}
                      />
                      {group.phase}
                      <span className="ps-2 font-normal text-ink-2 text-sm">
                        {done} de {group.items.length}
                        {span && `, del ${nearDate(span.start, today)} al ${nearDate(span.end, today)}`}
                      </span>
                    </button>
                  </th>
                </tr>
                {isOpen &&
                  group.items.map((item) => (
                    <Row
                      key={item.task.id}
                      project={project}
                      item={item}
                      today={today}
                      isMarked={marked.has(item.task.id)}
                      isSelected={item.task.key === selected}
                      onMark={(isOn) => mark([item.task.id], isOn)}
                      onOpen={onOpen}
                    />
                  ))}
                {isOpen && canEdit && <QuickAdd project={project} phase={group.phase} />}
              </tbody>
            );
          })}
        </table>
      </section>
      {chosen.length > 0 && (
        <BulkBar
          project={project}
          tasks={chosen.map((item) => item.task)}
          onDone={() => setMarked(new Set())}
        />
      )}
    </div>
  );
}

/** Cambiar el estado sin abrir la ficha: es lo que más se hace en una tabla de tareas. */
export function StatusMenu({
  project_id,
  task,
  canEdit,
}: {
  project_id: string;
  task: TaskOut;
  canEdit: boolean;
}) {
  const change = useTaskChange(project_id);
  const name = TASK_STATUS[task.status];
  if (!canEdit) {
    return (
      <span className="grid size-6 place-items-center" title={name}>
        <TaskDot status={task.status} />
        <span className="sr-only">{name}</span>
      </span>
    );
  }
  return (
    <Menu
      trigger={
        <button
          type="button"
          aria-label={`Estado de «${task.title}»: ${name}`}
          title={name}
          className="grid size-6 shrink-0 place-items-center rounded-md hover:bg-hover"
        >
          <TaskDot status={task.status} />
        </button>
      }
    >
      <MenuChoices label="Estado">
        {(Object.keys(TASK_STATUS) as TaskStatus[]).map((status) => (
          <MenuChoice
            key={status}
            checked={status === task.status}
            onSelect={() => change.mutate({ id: task.id, patch: { status } })}
          >
            <span className="flex items-center gap-2">
              <TaskDot status={status} />
              {TASK_STATUS[status]}
            </span>
          </MenuChoice>
        ))}
      </MenuChoices>
    </Menu>
  );
}

function Row({
  project,
  item,
  today,
  isMarked,
  isSelected,
  onMark,
  onOpen,
}: {
  project: ProjectOut;
  item: Item;
  today: string;
  isMarked: boolean;
  isSelected: boolean;
  onMark: (isOn: boolean) => void;
  onOpen: (key: string) => void;
}) {
  const { task, plan, isOpen, slip } = item;
  // De lo terminado, las fechas reales; de lo demás, las del plan. Mezclarlas confunde.
  const isDone = task.status === "DONE";
  const end = isDone ? (task.actual_end ?? task.planned_end) : task.planned_end;
  const start = isDone ? (task.actual_start ?? task.planned_start) : task.planned_start;
  const progress = plan?.progress_pct ?? task.progress_pct;
  return (
    <tr data-on={isSelected || isMarked || undefined}>
      {project.can_edit && (
        <td>
          <input
            type="checkbox"
            aria-label={`Marcar «${task.title}»`}
            className="block size-4 accent-accent"
            checked={isMarked}
            onChange={(event) => onMark(event.target.checked)}
          />
        </td>
      )}
      <td className="max-w-0 w-full min-w-32 sm:min-w-48">
        <span className="flex items-center gap-1.5">
          <StatusMenu project_id={project.id} task={task} canEdit={project.can_edit} />
          <button
            type="button"
            className={cx(
              "row-link min-w-0 truncate text-start",
              task.status === "CANCELLED" && "text-ink-2 line-through",
            )}
            onClick={() => onOpen(task.key)}
          >
            {task.title}
          </button>
          {task.milestone && (
            <Flag size={13} strokeWidth={2} aria-label="Hito" className="shrink-0 text-ink-2" />
          )}
        </span>
      </td>
      <td className={`${HEAD} max-w-44`}>{!task.milestone && <Person name={task.owner} />}</td>
      <td className={`num ${WIDE}`}>{start ? nearDate(start, today) : "—"}</td>
      <td className="num">{end ? nearDate(end, today) : "—"}</td>
      <td className="num">
        {isOpen && plan && !plan.supposed ? (
          <span title={slip > 0 ? `${daysText(slip)} después de lo previsto` : undefined}>
            {nearDate(plan.finish, today)}
            {slip > 0 && <span className="text-danger"> +{slip}</span>}
          </span>
        ) : (
          <span className="text-ink-2">{isDone ? "Terminada" : "—"}</span>
        )}
      </td>
      <td className={HEAD}>
        {!task.milestone && progress !== null && progress !== undefined && (
          <span className="flex items-center gap-2">
            <span className="flex-1">
              <Progress value={progress} label={`Avance: ${quantity(progress, "pct")}`} />
            </span>
            <span className="tnum w-11 text-end text-ink-2 text-sm">{Math.round(progress)}&nbsp;%</span>
          </span>
        )}
      </td>
      <td className={WIDE}>
        <LevelMark level={task.priority} />
      </td>
    </tr>
  );
}

/** Escribir y pulsar Intro: el detalle se completa después en la ficha. */
function QuickAdd({ project, phase }: { project: ProjectOut; phase: string }) {
  const input = useRef<HTMLInputElement>(null);
  const create = useAction(
    (title: string) =>
      api.post("/projects/{project_id}/tasks", {
        path: { project_id: project.id },
        body: { title, phase: phase === NO_PHASE ? null : phase },
      }),
    {
      touches: touched("project", project.id),
      onDone: () => {
        if (input.current) input.current.value = "";
        input.current?.focus();
      },
    },
  );
  return (
    <tr>
      <td colSpan={8} className="ps-0!">
        <span className="flex items-center gap-1.5 text-ink-2">
          <span className="grid size-6 place-items-center">
            <Plus size={16} strokeWidth={1.75} aria-hidden="true" />
          </span>
          <input
            ref={input}
            type="text"
            autoComplete="off"
            maxLength={240}
            aria-label={`Añadir una tarea a «${phase}»`}
            placeholder="Añadir una tarea"
            className="min-h-7 w-full max-w-md rounded-md bg-transparent text-ink placeholder:text-ink-2"
            readOnly={create.isPending}
            onKeyDown={(event) => {
              if (event.key !== "Enter" || event.nativeEvent.isComposing) return;
              event.preventDefault();
              const title = event.currentTarget.value.trim();
              if (title && !create.isPending) create.mutate(title);
            }}
          />
        </span>
      </td>
    </tr>
  );
}

function BulkBar({
  project,
  tasks,
  onDone,
}: {
  project: ProjectOut;
  tasks: readonly TaskOut[];
  onDone: () => void;
}) {
  const names = useTeamNames(project.id);
  const path = { project_id: project.id };
  const touches = touched("project", project.id);
  const change = useAction(
    (patch: Omit<BulkTaskPatch, "ids">) =>
      api.patch("/projects/{project_id}/tasks", {
        path,
        body: { ids: tasks.map((task) => task.id), ...patch },
      }),
    { done: (saved) => `${plural(saved.length, "tarea cambiada", "tareas cambiadas")}`, onDone, touches },
  );
  const remove = useAction(
    async () => {
      for (const task of tasks) {
        await api.delete("/projects/{project_id}/tasks/{task_id}", { path: { ...path, task_id: task.id } });
      }
    },
    { done: plural(tasks.length, "tarea borrada", "tareas borradas"), onDone, touches },
  );
  const choose = (
    label: string,
    items: { value: string; text: string }[],
    key: "status" | "owner" | "priority",
  ) => (
    <Menu align="up" trigger={<Button size="sm">{label}</Button>}>
      <MenuChoices label={label}>
        {items.map((item) => (
          <MenuChoice
            key={item.value}
            checked={tasks.every((task) => (task[key] ?? "") === item.value)}
            onSelect={() => change.mutate({ [key]: item.value || null })}
          >
            {item.text}
          </MenuChoice>
        ))}
      </MenuChoices>
    </Menu>
  );
  return (
    <section
      aria-label="Cambiar las tareas marcadas"
      className="overlay sticky bottom-4 z-10 mx-auto mt-4 flex w-fit max-w-full flex-wrap items-center gap-2 px-3 py-2 max-md:bottom-20"
    >
      <p role="status" className="me-1 font-[560]">
        {plural(tasks.length, "marcada", "marcadas")}
      </p>
      {choose(
        "Estado",
        Object.entries(TASK_STATUS).map(([value, text]) => ({ value, text })),
        "status",
      )}
      {choose(
        "Responsable",
        [{ value: "", text: "Sin asignar" }, ...names.slice(0, 14).map((value) => ({ value, text: value }))],
        "owner",
      )}
      {choose(
        "Prioridad",
        [
          ...(["HIGH", "MEDIUM", "LOW"] as Level[]).map((value) => ({ value, text: LEVEL[value] })),
          { value: "", text: "Sin prioridad" },
        ],
        "priority",
      )}
      <Button
        size="sm"
        variant="danger"
        busy={remove.isPending}
        onClick={async () => {
          const isSure = await confirm({
            title: `¿Borrar ${plural(tasks.length, "tarea")}?`,
            text: "Se borran también sus pasos y sus comentarios. No se puede deshacer.",
            action: "Borrar",
          });
          if (isSure) remove.mutate();
        }}
      >
        Borrar
      </Button>
      <Button size="sm" variant="quiet" onClick={onDone}>
        Quitar las marcas
      </Button>
    </section>
  );
}
