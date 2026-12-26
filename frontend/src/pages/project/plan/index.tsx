import { useQuery } from "@tanstack/react-query";
import {
  CalendarSync,
  ChartGantt,
  Download,
  Ellipsis,
  FileUp,
  History,
  ListPlus,
  NotebookPen,
  Plus,
  SquareKanban,
  Table2,
} from "lucide-react";
import { useMemo, useState } from "react";
import { q, useAction } from "@/api/queries";
import type { ProjectOut, ScheduleOut, TaskOut } from "@/api/schema";
import { download } from "@/lib/download";
import { nearDate, plural } from "@/lib/format";
import { useParam } from "@/lib/params";
import { createStore } from "@/lib/store";
import { useTaskChange } from "@/project/edits";
import { ImportDialog } from "@/project/import";
import { MinutesDialog } from "@/project/minutes";
import { TaskSheet } from "@/project/task";
import { useProject } from "@/project/use";
import { Button, IconButton } from "@/ui/button";
import { FilterSelect, SearchBox, Segmented, Switch } from "@/ui/form";
import { StatusIcon } from "@/ui/icons";
import { Menu, MenuDivider, MenuItem } from "@/ui/menu";
import { Bones, Empty, Loaded } from "@/ui/page";
import { toast } from "@/ui/toast";
import { Baselines } from "./baselines";
import { Board } from "./board";
import { type Compare, Gantt, GanttLegend, type Zoom } from "./gantt";
import { filtered, grouped, type Item, itemsOf, NOBODY, SHOW } from "./model";
import { NewTask } from "./new";
import { Replan } from "./replan";
import { PlanTable } from "./table";

type View = "gantt" | "table" | "board";
/** La vista preferida se recuerda; en un teléfono se empieza por la lista. */
const preferredView = createStore<View | null>(null, "atalaya.plan.view");
const ganttZoom = createStore<Zoom>("all", "atalaya.plan.zoom");

export function Component() {
  const project = useProject();
  const tasks = useQuery(q.tasks(project.id));
  const schedule = useQuery(q.schedule(project.id));
  return (
    <Loaded query={tasks} bones={<Bones rows={12} />}>
      {(all) => (
        <Loaded query={schedule} bones={<Bones rows={12} />}>
          {(plan) => <Plan project={project} tasks={all} schedule={plan} />}
        </Loaded>
      )}
    </Loaded>
  );
}

function Plan({
  project,
  tasks,
  schedule,
}: {
  project: ProjectOut;
  tasks: readonly TaskOut[];
  schedule: ScheduleOut;
}) {
  const [asked, setView] = useParam("view");
  const [item, setItem] = useParam("item");
  const [adding, setAdding] = useParam("new");
  const [text, setText] = useParam("q");
  const [owner, setOwner] = useParam("owner");
  const [show, setShow] = useParam("show");
  // En la dirección, para poder enlazar cada ventana: el copiloto lleva a las líneas base.
  const [dialog, setDialog] = useParam("open");
  const [compare, setCompare] = useState<Compare>("forecast");
  const zoom = ganttZoom.use();
  const preferred = preferredView.use();
  const [isNarrow] = useState(() => matchMedia("(width < 48rem)").matches);
  const view = (asked as View) || preferred || (isNarrow ? "table" : "gantt");
  const change = useTaskChange(project.id);

  const items = useMemo(() => itemsOf(tasks, schedule), [tasks, schedule]);
  const shown = useMemo(() => filtered(items, { text, owner, show }), [items, text, owner, show]);
  const groups = useMemo(
    () => grouped(view === "gantt" ? shown.filter((one) => one.task.status !== "CANCELLED") : shown),
    [shown, view],
  );
  const owners = useMemo(
    () => [...new Set(tasks.flatMap((task) => task.owner ?? []))].sort((a, b) => a.localeCompare(b, "es")),
    [tasks],
  );
  const save = useAction(() =>
    download("/projects/{project_id}/export", { path: { project_id: project.id } }, `${project.code}.xlsx`),
  );
  const isFiltered = Boolean(text || owner || show);

  function move(moved: Item, range: { start: string; end: string }) {
    const { task } = moved;
    const before = { planned_start: task.planned_start, planned_end: task.planned_end };
    change.mutate(
      { id: task.id, patch: { planned_start: range.start, planned_end: range.end } },
      {
        onSuccess: () =>
          toast(
            task.milestone
              ? `«${task.title}» pasa al ${nearDate(range.end, schedule.as_of)}`
              : `«${task.title}»: del ${nearDate(range.start, schedule.as_of)} al ${nearDate(range.end, schedule.as_of)}`,
            { undo: () => change.mutate({ id: task.id, patch: before }) },
          ),
      },
    );
  }

  const sheet = item && (
    <TaskSheet key={item} project={project} taskKey={item} onOpen={setItem} onClose={() => setItem(null)} />
  );
  const dialogs = (
    <>
      {adding && project.can_edit && (
        <NewTask project={project} onClose={() => setAdding(null)} onOpen={() => undefined} />
      )}
      {dialog === "baselines" && <Baselines project={project} onClose={() => setDialog(null)} />}
      {project.can_edit && (
        <>
          {dialog === "import" && <ImportDialog project_id={project.id} onClose={() => setDialog(null)} />}
          {(dialog === "replan" || dialog === "dates") && (
            <Replan project={project} isFirst={dialog === "dates"} onClose={() => setDialog(null)} />
          )}
          {dialog === "minutes" && <MinutesDialog project={project} onClose={() => setDialog(null)} />}
        </>
      )}
    </>
  );

  const empty = (
    <Empty
      title="El plan está vacío"
      action={
        project.can_edit && (
          <>
            <Button variant="primary" icon={ListPlus} onClick={() => setAdding("1")}>
              Añadir una tarea
            </Button>
            <Button icon={FileUp} onClick={() => setDialog("import")}>
              Importar de Excel
            </Button>
            <Button icon={NotebookPen} onClick={() => setDialog("minutes")}>
              Pasar un acta
            </Button>
          </>
        )
      }
    >
      Añade las tareas una a una, impórtalas de un Excel o pega el acta de una reunión para convertirla en
      tareas.
    </Empty>
  );
  const plan = (
    <>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <Segmented<View>
          label="Vista del plan"
          value={view}
          onChange={(next) => {
            preferredView.set(next);
            setView(null);
          }}
          options={[
            { value: "gantt", label: <Look icon={ChartGantt}>Cronograma</Look> },
            { value: "table", label: <Look icon={Table2}>Tabla</Look> },
            { value: "board", label: <Look icon={SquareKanban}>Tablero</Look> },
          ]}
        />
        <SearchBox
          label="Buscar en el plan"
          value={text}
          onChange={setText}
          className="max-sm:order-1 max-sm:w-full sm:max-w-52 sm:flex-[1_1_9rem]"
        />
        <FilterSelect
          label="Responsable"
          value={owner}
          onChange={setOwner}
          options={[
            ...owners.map((name) => ({ value: name, label: name })),
            { value: NOBODY, label: "Sin asignar" },
          ]}
        />
        <FilterSelect label="Todas las tareas" value={show} onChange={setShow} options={SHOW} />
        <div className="ms-auto flex gap-2">
          <Menu
            align="end"
            trigger={<IconButton icon={Ellipsis} label="Más opciones del plan" variant="default" />}
          >
            {project.can_edit && (
              <MenuItem icon={CalendarSync} onSelect={() => setDialog("replan")}>
                Reajustar las fechas
              </MenuItem>
            )}
            <MenuItem icon={History} onSelect={() => setDialog("baselines")}>
              Líneas base
            </MenuItem>
            {project.can_edit && (
              <>
                <MenuItem icon={NotebookPen} onSelect={() => setDialog("minutes")}>
                  Pasar un acta al plan
                </MenuItem>
                <MenuDivider />
                <MenuItem icon={FileUp} onSelect={() => setDialog("import")}>
                  Actualizar desde Excel
                </MenuItem>
              </>
            )}
            <MenuItem icon={Download} onSelect={() => save.mutate()}>
              Descargar en Excel
            </MenuItem>
          </Menu>
          {project.can_edit && (
            <Button variant="primary" icon={Plus} onClick={() => setAdding("1")}>
              Nueva tarea
            </Button>
          )}
        </div>
      </div>

      <Notes project={project} schedule={schedule} items={items} onReplan={setDialog} onOpen={setItem} />

      {shown.length === 0 ? (
        <Empty
          title="Ninguna tarea coincide"
          action={
            isFiltered && (
              <Button
                onClick={() => {
                  setText(null);
                  setOwner(null);
                  setShow(null);
                }}
              >
                Quitar los filtros
              </Button>
            )
          }
        >
          Hay {plural(tasks.length, "tarea")} en el plan, pero ninguna cumple lo que has puesto.
        </Empty>
      ) : view === "gantt" ? (
        <>
          <div className="mb-3 flex flex-wrap items-center gap-x-4 gap-y-2">
            <Segmented<Zoom>
              label="Escala"
              value={zoom}
              onChange={ganttZoom.set}
              options={[
                { value: "all", label: "Todo" },
                { value: "months", label: "Meses" },
                { value: "weeks", label: "Semanas" },
              ]}
            />
            {schedule.reference && (
              <Switch
                label="Comparar con la línea base"
                checked={compare === "baseline"}
                onChange={(isOn) => setCompare(isOn ? "baseline" : "forecast")}
              />
            )}
          </div>
          <Gantt
            groups={groups}
            schedule={schedule}
            zoom={zoom}
            compare={schedule.reference ? compare : "forecast"}
            canEdit={project.can_edit}
            onOpen={setItem}
            onMove={move}
          />
          <GanttLegend schedule={schedule} compare={schedule.reference ? compare : "forecast"} />
        </>
      ) : view === "table" ? (
        <PlanTable
          project={project}
          groups={groups}
          today={schedule.as_of}
          onOpen={setItem}
          selected={item}
        />
      ) : (
        <Board project={project} items={shown} today={schedule.as_of} onOpen={setItem} />
      )}
    </>
  );

  return (
    <>
      {tasks.length ? plan : empty}
      {sheet}
      {/* Siempre en el mismo sitio: la ventana con la que se crea la primera tarea no puede
          volver a empezar porque el plan deje de estar vacío. */}
      {dialogs}
    </>
  );
}

/** Lo que no cuadra en el plan y, si ya no se puede cumplir, cómo ponerlo al día. */
function Notes({
  project,
  schedule,
  items,
  onReplan,
  onOpen,
}: {
  project: ProjectOut;
  schedule: ScheduleOut;
  items: readonly Item[];
  onReplan: (dialog: "replan" | "dates") => void;
  onOpen: (key: string) => void;
}) {
  const late = items.filter(
    ({ task, isOpen }) => isOpen && task.planned_end !== null && task.planned_end < schedule.as_of,
  ).length;
  // Las que tampoco se pueden deducir de otra. Son las mismas que cuenta el resumen.
  const undated = items.filter(({ isOpen, plan }) => isOpen && plan?.supposed).length;
  const issues = schedule.issues.filter((issue) => issue.kind !== "no_dates");
  if (late + issues.length + undated === 0) return null;
  return (
    <div className="mb-4 grid gap-1.5">
      {late > 0 && (
        <p className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <span className="flex items-center gap-2">
            <StatusIcon status="ORANGE" />
            {plural(late, "tarea ha pasado de fecha", "tareas han pasado de fecha")} sin terminar: el plan ya
            no se puede cumplir tal como está.
          </span>
          {project.can_edit && (
            <button
              type="button"
              className="text-accent underline underline-offset-2"
              onClick={() => onReplan("replan")}
            >
              Reajustar las fechas
            </button>
          )}
        </p>
      )}
      {undated > 0 && (
        <p className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <span className="flex items-center gap-2">
            <StatusIcon status="UNKNOWN" />
            {plural(undated, "tarea no tiene fechas", "tareas no tienen fechas")}.
          </span>
          {project.can_edit && (
            <button
              type="button"
              className="text-accent underline underline-offset-2"
              onClick={() => onReplan("dates")}
            >
              Proponer fechas
            </button>
          )}
        </p>
      )}
      {issues.length > 0 && (
        <details>
          <summary className="w-fit">
            {plural(issues.length, "cosa que revisar", "cosas que revisar")} en el plan
          </summary>
          <ul className="mt-1.5 grid gap-1 ps-4">
            {issues.map(({ kind, task_key: key, detail }) => {
              const about = items.find(({ task }) => task.key === key)?.task;
              return (
                <li key={`${kind} ${key} ${detail}`} className="text-ink-2">
                  {about && (
                    <>
                      <button
                        type="button"
                        className="text-start text-ink underline decoration-line-2 underline-offset-2"
                        onClick={() => onOpen(about.key)}
                      >
                        {about.title}
                      </button>
                      {": "}
                    </>
                  )}
                  {detail}
                </li>
              );
            })}
          </ul>
        </details>
      )}
    </div>
  );
}

function Look({ icon: Icon, children }: { icon: typeof Plus; children: string }) {
  return (
    <>
      <Icon size={16} strokeWidth={1.75} aria-hidden="true" />
      <span className="max-sm:sr-only">{children}</span>
    </>
  );
}
