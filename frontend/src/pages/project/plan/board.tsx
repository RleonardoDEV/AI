import { CalendarDays, EllipsisVertical, Flag, ListChecks } from "lucide-react";
import { type PointerEvent, useRef, useState } from "react";
import type { ProjectOut, TaskStatus } from "@/api/schema";
import { cx } from "@/lib/cx";
import { daysText, nearDate, relativeDay } from "@/lib/format";
import { TASK_STATUS } from "@/lib/labels";
import { useTaskChange } from "@/project/edits";
import { Button, IconButton } from "@/ui/button";
import { FormDialog, TextArea } from "@/ui/form";
import { Menu, MenuChoice, MenuChoices, MenuDivider, MenuItem } from "@/ui/menu";
import { Avatar, Tag, TaskDot } from "@/ui/status";
import type { Item } from "./model";

const COLUMNS: readonly TaskStatus[] = ["NOT_STARTED", "IN_PROGRESS", "BLOCKED", "DONE"];
const SHOWN_DONE = 8;

export function Board({
  project,
  items,
  today,
  onOpen,
}: {
  project: ProjectOut;
  items: readonly Item[];
  today: string;
  onOpen: (key: string) => void;
}) {
  const change = useTaskChange(project.id);
  const [over, setOver] = useState<TaskStatus | null>(null);
  const [blocking, setBlocking] = useState<Item | null>(null);
  const [showsAll, setShowsAll] = useState(false);

  function move(item: Item, status: TaskStatus) {
    if (item.task.status === status) return;
    // Un bloqueo sin motivo no ayuda a nadie a resolverlo.
    if (status === "BLOCKED") setBlocking(item);
    else change.mutate({ id: item.task.id, patch: { status } });
  }

  return (
    <>
      <div className="scroll-x -mx-1 snap-x snap-proximity px-1 pb-2">
        <div className="grid auto-cols-[minmax(16.5rem,1fr)] grid-flow-col gap-4">
          {COLUMNS.map((status) => {
            const own = items.filter((item) => item.task.status === status).sort(byDate(status));
            const shown = status === "DONE" && !showsAll ? own.slice(0, SHOWN_DONE) : own;
            return (
              <section
                key={status}
                data-status={status}
                aria-label={TASK_STATUS[status]}
                className={cx(
                  "flex min-h-72 snap-start flex-col rounded-lg bg-sunken p-2 outline-2 outline-transparent -outline-offset-2 transition-colors",
                  over === status && "bg-accent-soft! outline-accent!",
                )}
              >
                <h2 className="flex items-center gap-2 px-1.5 pt-1 pb-2.5 text-base">
                  <TaskDot status={status} />
                  {TASK_STATUS[status]}
                  <span className="tnum font-normal text-ink-2">{own.length}</span>
                </h2>
                <ul className="grid grid-cols-1 content-start gap-2">
                  {shown.map((item) => (
                    <Card
                      key={item.task.id}
                      item={item}
                      today={today}
                      canEdit={project.can_edit}
                      onOpen={() => onOpen(item.task.key)}
                      onOver={setOver}
                      onMove={(next) => move(item, next)}
                    />
                  ))}
                </ul>
                {!own.length && <p className="px-1.5 py-2 text-ink-2">Ninguna</p>}
                {shown.length < own.length && (
                  <Button
                    variant="quiet"
                    size="sm"
                    className="mt-2 self-start"
                    onClick={() => setShowsAll(true)}
                  >
                    Ver las {own.length}
                  </Button>
                )}
              </section>
            );
          })}
        </div>
      </div>
      {blocking && (
        <FormDialog
          title={`Bloquear «${blocking.task.title}»`}
          submit="Bloquear"
          onClose={() => setBlocking(null)}
          onSubmit={(values) =>
            change.mutateAsync({
              id: blocking.task.id,
              patch: { status: "BLOCKED", blocked_reason: values.text("reason") },
            })
          }
        >
          <TextArea
            name="reason"
            label="Qué falta para seguir"
            maxLength={240}
            hint="Sale en el resumen del proyecto y en los avisos, para que alguien pueda desbloquearla."
          />
        </FormDialog>
      )}
    </>
  );
}

/** Lo pendiente, por fecha; lo terminado, de lo último a lo primero. */
function byDate(status: TaskStatus) {
  const date = (item: Item) =>
    (status === "DONE" ? item.task.actual_end : item.task.planned_end) ?? (status === "DONE" ? "" : "9999");
  return (a: Item, b: Item) =>
    status === "DONE" ? date(b).localeCompare(date(a)) : date(a).localeCompare(date(b));
}

function Card({
  item,
  today,
  canEdit,
  onOpen,
  onOver,
  onMove,
}: {
  item: Item;
  today: string;
  canEdit: boolean;
  onOpen: () => void;
  onOver: (status: TaskStatus | null) => void;
  onMove: (status: TaskStatus) => void;
}) {
  const { task, plan, isOpen, slip } = item;
  const card = useRef<HTMLLIElement>(null);
  const drag = useRef<{ pointer: number; x: number; y: number; hasMoved: boolean } | null>(null);
  const [shift, setShift] = useState<{ x: number; y: number } | null>(null);
  const steps = task.checklist.length;
  const end = task.status === "DONE" ? (task.actual_end ?? task.planned_end) : task.planned_end;
  const isPast = isOpen && end !== null && end < today;

  /** La columna que hay bajo el puntero. La tarjeta que se arrastra no cuenta: no recibe eventos. */
  function columnAt(event: PointerEvent): TaskStatus | null {
    const found = document
      .elementFromPoint(event.clientX, event.clientY)
      ?.closest<HTMLElement>("[data-status]");
    return (found?.dataset.status as TaskStatus | undefined) ?? null;
  }

  function stop() {
    setShift(null);
    onOver(null);
    // El «click» llega después de soltar: hasta entonces hay que recordar que se arrastró.
    setTimeout(() => {
      drag.current = null;
    });
  }

  return (
    <li
      ref={card}
      className={cx(
        "relative rounded-md border border-line bg-surface p-2.5 shadow-sm",
        canEdit && "[@media(pointer:fine)]:cursor-grab",
        shift && "pointer-events-none z-10 rotate-1 cursor-grabbing select-none shadow-lg",
      )}
      style={shift ? { translate: `${shift.x}px ${shift.y}px` } : undefined}
      onPointerDown={(event) => {
        // Con el dedo se desplaza el tablero; ahí se mueve con el menú de la tarjeta.
        const isControl = (event.target as Element).closest("[data-menu]");
        if (!canEdit || event.button !== 0 || event.pointerType === "touch" || isControl || drag.current)
          return;
        drag.current = { pointer: event.pointerId, x: event.clientX, y: event.clientY, hasMoved: false };
      }}
      onPointerMove={(event) => {
        const current = drag.current;
        if (current?.pointer !== event.pointerId) return;
        const [x, y] = [event.clientX - current.x, event.clientY - current.y];
        if (!current.hasMoved) {
          if (Math.hypot(x, y) < 5) return;
          current.hasMoved = true;
          card.current?.setPointerCapture(event.pointerId);
        }
        setShift({ x, y });
        onOver(columnAt(event));
      }}
      onPointerUp={(event) => {
        if (drag.current?.pointer !== event.pointerId) return;
        const status = drag.current.hasMoved ? columnAt(event) : null;
        stop();
        if (status) onMove(status);
      }}
      onPointerCancel={stop}
      onLostPointerCapture={stop}
      onDragStart={(event) => event.preventDefault()}
    >
      <div className="flex items-start gap-2">
        <button
          type="button"
          className="row-link min-w-0 flex-1 text-start font-[560]"
          onClick={() => {
            if (!drag.current?.hasMoved) onOpen();
          }}
        >
          {task.title}
        </button>
        {canEdit && (
          <span data-menu="" className="relative z-1 -me-1 -mt-1">
            <Menu
              align="end"
              trigger={<IconButton icon={EllipsisVertical} size="sm" label={`Opciones de «${task.title}»`} />}
            >
              <MenuChoices label="Estado">
                {COLUMNS.map((status) => (
                  <MenuChoice key={status} checked={status === task.status} onSelect={() => onMove(status)}>
                    {TASK_STATUS[status]}
                  </MenuChoice>
                ))}
              </MenuChoices>
              <MenuDivider />
              <MenuItem onSelect={() => onMove("CANCELLED")}>Cancelar la tarea</MenuItem>
            </Menu>
          </span>
        )}
      </div>
      {task.status === "BLOCKED" && (
        <p className="mt-1 text-ink-2 text-sm">
          {task.blocked_reason ?? "Sin motivo anotado"}
          {task.blocked_since && ` (${relativeDay(task.blocked_since, today)})`}
        </p>
      )}
      <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1.5 text-ink-2 text-sm">
        {end && (
          <span className={cx("inline-flex items-center gap-1", isPast && "font-[560] text-danger")}>
            {task.milestone ? (
              <Flag size={13} strokeWidth={1.9} aria-label="Hito" />
            ) : (
              <CalendarDays size={13} strokeWidth={1.9} aria-hidden="true" />
            )}
            {nearDate(end, today)}
          </span>
        )}
        {steps > 0 && (
          <span className="tnum inline-flex items-center gap-1">
            <ListChecks size={13} strokeWidth={1.9} aria-hidden="true" />
            <span className="sr-only">Pasos:</span>
            {task.checklist.filter((step) => step.done).length}/{steps}
          </span>
        )}
        {task.priority === "HIGH" && isOpen && <Tag tone="serious">Prioridad alta</Tag>}
        {isOpen && !isPast && slip > 0 && <span>Previsión: +{daysText(slip)}</span>}
        {isOpen && plan?.critical && <Tag tone="outline">Ruta crítica</Tag>}
        {task.owner && (
          <span className="ms-auto" title={task.owner}>
            <Avatar name={task.owner} size={22} />
            <span className="sr-only">{task.owner}</span>
          </span>
        )}
      </div>
    </li>
  );
}
