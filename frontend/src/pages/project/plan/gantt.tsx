import { ChevronDown, Flag } from "lucide-react";
import {
  type CSSProperties,
  type KeyboardEvent,
  memo,
  type PointerEvent,
  type RefObject,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import type { ScheduleOut } from "@/api/schema";
import { cx } from "@/lib/cx";
import { addDays, addMonths, fromDay, startOfMonth, startOfWeek, toDay } from "@/lib/dates";
import { daysText, monthName, nearDate, plural, quantity, WEEKDAYS } from "@/lib/format";
import { TASK_STATUS } from "@/lib/labels";
import { moveRange, type Range, resizeRange, workdaysIn } from "@/lib/plan";
import { createStore } from "@/lib/store";
import { Avatar, TaskDot } from "@/ui/status";
import { Tip } from "@/ui/tip";
import { type Group, type Item, rangeOf, spanOf } from "./model";

export type Zoom = "all" | "months" | "weeks";
export type Compare = "forecast" | "baseline";

const ROW = 36;
const HEAD = 60;
const DAY_WIDTH = { months: 9, weeks: 26 };

interface GanttProps {
  groups: readonly Group[];
  schedule: ScheduleOut;
  zoom: Zoom;
  compare: Compare;
  canEdit: boolean;
  onOpen: (key: string) => void;
  onMove: (item: Item, range: Range) => void;
}

/** La tarea señalada: sus dependencias se marcan. Va aparte para no redibujar todas las filas. */
const pointed = createStore<string | null>(null);
/** La que se está arrastrando: sus dependencias se ocultan hasta que tenga sitio. */
const dragged = createStore<string | null>(null);

export function Gantt({ groups, schedule, zoom, compare, canEdit, onOpen, onMove }: GanttProps) {
  const scroller = useRef<HTMLElement>(null);
  const space = useTimelineWidth(scroller);
  const [closed, setClosed] = useState<ReadonlySet<string>>(new Set());
  const holidays = useMemo(() => new Set(schedule.holidays), [schedule.holidays]);

  const frame = useMemo(() => frameOf(groups, schedule), [groups, schedule]);
  const days = frame.last - frame.first + 1;
  const px = zoom === "all" ? Math.max(3, Math.min(DAY_WIDTH.weeks, space / days)) : DAY_WIDTH[zoom];
  const width = Math.round(days * px);
  const at = (iso: string) => (toDay(iso) - frame.first) * px;

  const rows = useMemo(() => {
    const list: ({ group: Group; isOpen: boolean } | { item: Item })[] = [];
    for (const group of groups) {
      const isOpen = !closed.has(group.phase);
      if (groups.length > 1 || group.items[0]?.task.phase) list.push({ group, isOpen });
      if (isOpen) list.push(...group.items.map((item) => ({ item })));
    }
    return list;
  }, [groups, closed]);

  // Al abrirlo o cambiar de escala, hoy queda a la vista y con sitio por delante.
  const today = (toDay(schedule.as_of) - frame.first) * px;
  useLayoutEffect(() => {
    const element = scroller.current;
    if (element && width > space) element.scrollLeft = Math.max(0, today - space * 0.3);
  }, [today, width, space]);

  return (
    <section
      ref={scroller}
      aria-label="Cronograma"
      // biome-ignore lint/a11y/noNoninteractiveTabindex: con el teclado también hay que poder desplazarlo
      tabIndex={0}
      className="relative max-h-[calc(100dvh-3rem)] overflow-auto overscroll-x-contain border-line border-y [--name:20rem] max-lg:[--name:15rem] max-sm:[--name:9.5rem]"
      style={{ scrollPaddingInlineStart: "var(--name)" }}
    >
      <div
        className="relative"
        style={{ inlineSize: `calc(var(--name) + ${width}px)`, minInlineSize: "100%" }}
      >
        <Head frame={frame} px={px} width={width} schedule={schedule} at={at} />
        <div className="relative">
          <Backdrop
            frame={frame}
            px={px}
            width={width}
            schedule={schedule}
            at={at}
            height={rows.length * ROW}
          />
          <Links rows={rows} schedule={schedule} at={at} px={px} width={width} />
          <ul>
            {rows.map((row) =>
              "group" in row ? (
                <PhaseRow
                  key={`fase ${row.group.phase}`}
                  group={row.group}
                  isOpen={row.isOpen}
                  at={at}
                  px={px}
                  onToggle={() => {
                    const next = new Set(closed);
                    if (!next.delete(row.group.phase)) next.add(row.group.phase);
                    setClosed(next);
                  }}
                />
              ) : (
                <TaskRow
                  key={row.item.task.id}
                  item={row.item}
                  first={frame.first}
                  px={px}
                  today={schedule.as_of}
                  compare={compare}
                  holidays={holidays}
                  canEdit={canEdit}
                  onOpen={onOpen}
                  onMove={onMove}
                />
              ),
            )}
          </ul>
        </div>
      </div>
    </section>
  );
}

function useTimelineWidth(scroller: RefObject<HTMLElement | null>): number {
  const [space, setSpace] = useState(800);
  useLayoutEffect(() => {
    const element = scroller.current;
    if (!element) return;
    const read = () => {
      const name = element.querySelector<HTMLElement>("[data-name]")?.offsetWidth ?? 0;
      setSpace(Math.max(160, element.clientWidth - name - 1));
    };
    read();
    const observer = new ResizeObserver(read);
    observer.observe(element);
    return () => observer.disconnect();
  }, [scroller]);
  return space;
}

interface Frame {
  first: number;
  last: number;
}

/** Desde la semana en que empieza lo primero hasta un poco después de lo último. */
function frameOf(groups: readonly Group[], schedule: ScheduleOut): Frame {
  const dates = [schedule.as_of, schedule.committed_finish, schedule.projected_finish];
  for (const { items } of groups) {
    for (const { task, plan } of items) {
      dates.push(task.planned_start, task.planned_end, task.actual_start, task.actual_end);
      if (plan) dates.push(plan.supposed ? null : plan.finish, plan.baseline_start, plan.baseline_end);
    }
  }
  const known = dates.filter((date): date is string => Boolean(date)).map(toDay);
  const first = toDay(startOfWeek(fromDay(Math.min(...known) - 2)));
  return { first, last: toDay(addDays(startOfWeek(fromDay(Math.max(...known))), 13)) };
}

type At = (iso: string) => number;
interface Layer {
  frame: Frame;
  px: number;
  width: number;
  schedule: ScheduleOut;
  at: At;
}

function Head({ frame, px, width, schedule, at }: Layer) {
  const months = [];
  for (
    let month = startOfMonth(fromDay(frame.first));
    toDay(month) <= frame.last;
    month = addMonths(month, 1)
  ) {
    const start = Math.max(0, at(month));
    const end = Math.min(width, at(addMonths(month, 1)));
    const isWide = end - start > 86;
    const name = monthName(month);
    months.push(
      <span
        key={month}
        className="absolute top-0 h-6 overflow-clip whitespace-nowrap border-line border-s ps-1.5 pt-1 font-[560] text-sm"
        style={{ insetInlineStart: start, inlineSize: end - start }}
      >
        <span className="sticky start-[calc(var(--name)+.375rem)]">
          {isWide ? `${name} ${month.slice(0, 4)}` : end - start > 26 ? name.slice(0, 3) : ""}
        </span>
      </span>,
    );
  }
  const weeks = [];
  if (px >= 3.6) {
    const step = px >= DAY_WIDTH.weeks ? 1 : 7;
    for (let day = frame.first; day <= frame.last; day += step) {
      const iso = fromDay(day);
      const letter = step === 1 ? WEEKDAYS[(day - frame.first) % 7]?.[0]?.toUpperCase() : "";
      weeks.push(
        <span
          key={day}
          className={cx(
            "tnum absolute top-5.5 whitespace-nowrap text-ink-2 text-xs",
            step === 1 ? "text-center" : "ps-1.5",
            step === 1 && (day - frame.first) % 7 > 4 && "opacity-60",
          )}
          style={{ insetInlineStart: (day - frame.first) * px, inlineSize: px * step }}
        >
          {step === 1 && letter} {Number(iso.slice(8, 10))}
        </span>,
      );
    }
  }
  return (
    <div
      aria-hidden="true"
      className="sticky top-0 z-20 flex border-line-2 border-b bg-surface"
      style={{ blockSize: HEAD }}
    >
      <div
        data-name=""
        className="sticky start-0 z-10 flex w-(--name) shrink-0 items-end border-line border-e bg-surface pb-1.5 text-ink-2 text-sm"
      >
        Tarea
      </div>
      <div className="relative" style={{ inlineSize: width }}>
        {months}
        {weeks}
        <span
          className="-translate-x-1/2 absolute bottom-0 whitespace-nowrap rounded-sm bg-accent px-1.5 font-[560] text-on-accent text-xs"
          style={{ insetInlineStart: at(schedule.as_of) + px / 2 }}
        >
          Hoy
        </span>
        {schedule.committed_finish && (
          <Flag
            size={14}
            strokeWidth={2}
            fill="currentColor"
            className="absolute bottom-0.5"
            style={{ insetInlineStart: at(schedule.committed_finish) + px }}
          />
        )}
      </div>
    </div>
  );
}

/** Fines de semana, meses, hoy y la fecha comprometida: lo que no se toca. */
function Backdrop({ frame, px, width, schedule, at, height }: Layer & { height: number }) {
  const weekend: CSSProperties =
    px >= 5
      ? {
          backgroundImage: `repeating-linear-gradient(90deg, transparent 0 ${px * 5}px, var(--sunken) ${px * 5}px ${px * 7}px)`,
        }
      : {};
  const months = [];
  for (
    let month = addMonths(startOfMonth(fromDay(frame.first)), 1);
    toDay(month) <= frame.last;
    month = addMonths(month, 1)
  ) {
    months.push(month);
  }
  return (
    <div
      aria-hidden="true"
      className="pointer-events-none absolute top-0 start-(--name)"
      style={{ inlineSize: width, blockSize: height, ...weekend }}
    >
      {months.map((month) => (
        <i key={month} className="absolute inset-y-0 w-px bg-line" style={{ insetInlineStart: at(month) }} />
      ))}
      {px >= 5 &&
        schedule.holidays.map((day) => (
          <i
            key={day}
            className="absolute inset-y-0 bg-sunken"
            style={{ insetInlineStart: at(day), inlineSize: px }}
          />
        ))}
      <i
        className="absolute inset-y-0 w-px bg-accent"
        style={{ insetInlineStart: at(schedule.as_of) + px / 2 }}
      />
      {schedule.committed_finish && (
        <i
          className="absolute inset-y-0 border-ink border-s border-dashed"
          style={{ insetInlineStart: at(schedule.committed_finish) + px }}
        />
      )}
    </div>
  );
}

function PhaseRow({
  group,
  isOpen,
  at,
  px,
  onToggle,
}: {
  group: Group;
  isOpen: boolean;
  at: At;
  px: number;
  onToggle: () => void;
}) {
  const span = spanOf(group.items);
  const done = group.items.filter(({ isOpen: open }) => !open).length;
  return (
    <li className="relative flex" style={{ blockSize: ROW }}>
      <div className="sticky start-0 z-10 flex w-(--name) shrink-0 items-center border-line border-e bg-surface pe-2">
        <button
          type="button"
          aria-expanded={isOpen}
          className="flex min-w-0 flex-1 items-center gap-1 self-stretch text-start font-[620] hover:bg-hover"
          onClick={onToggle}
        >
          <ChevronDown
            size={16}
            strokeWidth={1.75}
            aria-hidden="true"
            className={cx("shrink-0 text-ink-2 transition-transform", !isOpen && "-rotate-90")}
          />
          <span className="truncate">{group.phase}</span>
          <span className="ms-auto shrink-0 ps-2 font-normal text-ink-2 text-sm max-sm:hidden">
            {done} de {group.items.length}
          </span>
        </button>
      </div>
      {span && (
        <span
          aria-hidden="true"
          className="absolute top-3.5 h-2 border-ink-2 border-x-2 border-t-[3px]"
          style={{
            insetInlineStart: `calc(var(--name) + ${at(span.start)}px)`,
            inlineSize: Math.max(4, at(span.end) + px - at(span.start)),
          }}
        />
      )}
    </li>
  );
}

interface RowProps extends Pick<GanttProps, "compare" | "canEdit" | "onOpen" | "onMove"> {
  item: Item;
  first: number;
  px: number;
  today: string;
  holidays: ReadonlySet<string>;
}

const TaskRow = memo(function TaskRow({ item, ...rest }: RowProps) {
  const { task } = item;
  return (
    <li
      className="group relative flex"
      style={{ blockSize: ROW }}
      onPointerEnter={() => pointed.set(task.key)}
      onPointerLeave={() => pointed.set(null)}
      onFocus={() => pointed.set(task.key)}
      onBlur={() => pointed.set(null)}
    >
      <div className="sticky start-0 z-10 flex w-(--name) shrink-0 items-center border-line border-e bg-surface">
        <button
          type="button"
          className="flex min-w-0 flex-1 items-center gap-2 self-stretch ps-5 pe-2 text-start group-hover:bg-hover max-sm:ps-1"
          onClick={() => rest.onOpen(task.key)}
        >
          <TaskDot status={task.status} />
          <span className={cx("truncate", task.status === "CANCELLED" && "text-ink-2 line-through")}>
            {task.title}
          </span>
          {task.owner && (
            <span className="ms-auto shrink-0 max-lg:hidden" title={task.owner}>
              <Avatar name={task.owner} size={20} />
            </span>
          )}
        </button>
      </div>
      <Lane item={item} {...rest} />
    </li>
  );
});

type Edge = "move" | "start" | "end";
interface Drag {
  pointer: number;
  x: number;
  edge: Edge;
  hasMoved: boolean;
  isCancelled?: boolean;
}

function Lane({ item, first, px, today, compare, holidays, canEdit, onOpen, onMove }: RowProps) {
  const { task, plan, isOpen } = item;
  const saved = rangeOf(item);
  const [draft, setDraft] = useState<Range | null>(null);
  const drag = useRef<Drag | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const latest = useRef(draft);
  latest.current = draft;

  // Cuando llega el cambio guardado, manda él.
  const signature = saved ? `${saved.start} ${saved.end}` : "";
  // biome-ignore lint/correctness/useExhaustiveDependencies: solo cuando cambian las fechas guardadas
  useEffect(() => setDraft(null), [signature]);

  const range = draft ?? saved;
  const at = (iso: string) => (toDay(iso) - first) * px;
  if (!range || !saved) {
    return (
      <Undated item={item} left={at(today) + px / 2 + 6} canEdit={canEdit} onOpen={() => onOpen(task.key)} />
    );
  }
  const isMovable = canEdit && isOpen;

  function change(edge: Edge, days: number, from: Range): Range {
    return edge === "move" ? moveRange(from, days, holidays) : resizeRange(from, edge, days, holidays);
  }

  function save(next: Range | null) {
    clearTimeout(timer.current);
    if (next && saved && (next.start !== saved.start || next.end !== saved.end)) onMove(item, next);
    else setDraft(null);
  }

  function onPointerDown(event: PointerEvent<HTMLButtonElement>) {
    // Con el dedo se desplaza el cronograma; las fechas se cambian en la ficha.
    if (!isMovable || event.button !== 0 || event.pointerType === "touch" || drag.current) return;
    const edge = ((event.target as HTMLElement).dataset.edge as Edge | undefined) ?? "move";
    drag.current = { pointer: event.pointerId, x: event.clientX, edge, hasMoved: false };
    event.currentTarget.setPointerCapture(event.pointerId);
  }

  function onPointerMove(event: PointerEvent<HTMLButtonElement>) {
    const current = drag.current;
    if (!saved || current?.pointer !== event.pointerId || current.isCancelled) return;
    const distance = event.clientX - current.x;
    if (!current.hasMoved && Math.abs(distance) < 4) return;
    current.hasMoved = true;
    dragged.set(task.key);
    setDraft(change(current.edge, Math.round(distance / px), saved));
  }

  function onKeyDown(event: KeyboardEvent) {
    if (event.key === "Escape" && draft) {
      event.preventDefault();
      clearTimeout(timer.current);
      // El botón sigue pulsado: se recuerda para que al soltarlo no se guarde ni se abra la ficha.
      if (drag.current) drag.current.isCancelled = true;
      setDraft(null);
      return;
    }
    if (!isMovable || !range || !event.shiftKey || !["ArrowLeft", "ArrowRight"].includes(event.key)) return;
    event.preventDefault();
    const step = event.key === "ArrowRight" ? 1 : -1;
    const edge = event.ctrlKey || event.metaKey ? "end" : "move";
    setDraft(change(edge, step, range));
    // Se guarda al dejar de pulsar, no en cada pulsación.
    clearTimeout(timer.current);
    timer.current = setTimeout(() => save(latest.current), 900);
  }

  const start = at(range.start);
  const width = Math.max(task.milestone ? 0 : 6, at(range.end) + px - start);
  const dates = `${nearDate(range.start, today)} – ${nearDate(range.end, today)}`;
  const label = [
    task.title,
    task.milestone ? nearDate(range.end, today) : dates,
    !hasDates(item) && "según lo que va delante",
    TASK_STATUS[task.status].toLowerCase(),
    plan?.critical && "ruta crítica",
    isOpen && plan && plan.slip_days > 0 && `${daysText(plan.slip_days)} de retraso previsto`,
  ]
    .filter(Boolean)
    .join(", ");

  return (
    <div className="relative flex-1 group-hover:bg-hover">
      <Tip text={label}>
        <button
          type="button"
          aria-label={label}
          aria-keyshortcuts={isMovable ? "Shift+ArrowLeft Shift+ArrowRight" : undefined}
          className={cx(
            "absolute outline-offset-1",
            // Con el dedo vale toda la altura de la fila: la barra sola mide menos que una yema.
            "pointer-coarse:after:-inset-x-2 pointer-coarse:after:-inset-y-2.5 pointer-coarse:after:absolute",
            isMovable && "cursor-grab active:cursor-grabbing",
            draft && "z-1",
            task.milestone ? "top-2 grid size-5 place-items-center" : "group/bar top-[.4375rem] h-4",
          )}
          style={
            task.milestone
              ? { insetInlineStart: start + px / 2 - 10 }
              : { insetInlineStart: start, inlineSize: width }
          }
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={(event) => {
            const current = drag.current;
            if (current?.pointer === event.pointerId && current.hasMoved && !current.isCancelled) {
              save(latest.current);
            }
          }}
          onPointerCancel={() => setDraft(null)}
          onLostPointerCapture={() => {
            dragged.set(null);
            // El «click» llega después de soltar: hasta entonces hay que recordar que se arrastró.
            setTimeout(() => {
              drag.current = null;
            });
          }}
          onClick={() => {
            if (!drag.current?.hasMoved) onOpen(task.key);
          }}
          onKeyDown={onKeyDown}
          onBlur={() => {
            if (draft && !drag.current) save(latest.current);
          }}
        >
          {task.milestone ? <Diamond item={item} /> : <Fill item={item} isMovable={isMovable} />}
        </button>
      </Tip>
      {draft && (
        <span
          className="overlay tnum pointer-events-none absolute top-1 z-2 whitespace-nowrap rounded-md px-2 py-0.5 text-sm"
          style={{ insetInlineStart: start + width + 8 }}
        >
          {task.milestone
            ? nearDate(range.end, today)
            : `${dates} · ${plural(workdaysIn(range, holidays), "día laborable", "días laborables")}`}
        </span>
      )}
      {!draft && <Shadow item={item} compare={compare} at={at} px={px} />}
    </div>
  );
}

/** Nadie ha dicho cuándo se hace ni se deduce de otra: no hay barra que dibujar. */
function Undated({
  item: { task },
  left,
  canEdit,
  onOpen,
}: {
  item: Item;
  left: number;
  canEdit: boolean;
  onOpen: () => void;
}) {
  const text = task.milestone ? "Sin fecha" : "Sin fechas";
  const place = "absolute top-1.5 whitespace-nowrap rounded-sm bg-surface px-1 text-ink-2 text-sm";
  return (
    <div className="relative flex-1 group-hover:bg-hover">
      {canEdit ? (
        <button
          type="button"
          aria-label={`${task.title}: ${text.toLowerCase()}`}
          className={cx(place, "underline decoration-dotted underline-offset-3 hover:text-ink")}
          style={{ insetInlineStart: left }}
          onClick={onOpen}
        >
          {text}
        </button>
      ) : (
        <span className={place} style={{ insetInlineStart: left }}>
          {text}
        </span>
      )}
    </div>
  );
}

const hasDates = ({ task }: Item) =>
  Boolean(task.planned_start || task.planned_end) || task.status === "DONE";

function Fill({ item, isMovable }: { item: Item; isMovable: boolean }) {
  const { task, plan } = item;
  const progress = plan?.progress_pct ?? task.progress_pct ?? 0;
  return (
    <span
      className={cx(
        "relative block h-full overflow-hidden rounded-sm forced-color-adjust-none",
        plan?.critical && "outline-2 outline-ink",
        hasDates(item)
          ? "bg-[color-mix(in_oklab,var(--accent)_30%,var(--surface))]"
          : "border border-field border-dashed bg-surface",
      )}
    >
      <i className="absolute inset-y-0 start-0 bg-accent" style={{ inlineSize: `${progress}%` }} />
      {isMovable && (
        <>
          <i
            data-edge="start"
            className="absolute inset-y-0 start-0 w-1.5 cursor-ew-resize group-hover/bar:bg-ink group-hover/bar:opacity-30"
          />
          <i
            data-edge="end"
            className="absolute inset-y-0 end-0 w-1.5 cursor-ew-resize group-hover/bar:bg-ink group-hover/bar:opacity-30"
          />
        </>
      )}
    </span>
  );
}

function Diamond({ item: { task, plan } }: { item: Item }) {
  return (
    <i
      className={cx(
        "size-3 rotate-45 rounded-[2px] border-2 forced-color-adjust-none",
        task.status === "DONE" ? "border-accent bg-accent" : "border-ink bg-surface",
        plan?.critical && task.status !== "DONE" && "bg-ink",
      )}
    />
  );
}

/** Debajo de la barra, la comparación: dónde caerá de verdad o dónde se dijo que caería. */
function Shadow({ item, compare, at, px }: { item: Item; compare: Compare; at: At; px: number }) {
  const { task, plan, isOpen } = item;
  if (!plan) return null;
  if (compare === "baseline") {
    if (!plan.baseline_start || !plan.baseline_end) return null;
    return <Line start={at(plan.baseline_start)} end={at(plan.baseline_end) + px} tone="var(--field)" />;
  }
  if (!isOpen || !task.planned_end) return null;
  const isLate = plan.slip_days > 0;
  const start = task.milestone ? plan.finish : plan.start;
  return (
    <Line
      start={at(start)}
      end={at(plan.finish) + px}
      tone={isLate ? "var(--critical)" : "var(--good)"}
      hasEnd
    />
  );
}

function Line({ start, end, tone, hasEnd }: { start: number; end: number; tone: string; hasEnd?: boolean }) {
  return (
    <span
      aria-hidden="true"
      className="pointer-events-none absolute top-[1.6875rem] h-0.75 rounded-full forced-color-adjust-none"
      style={{ insetInlineStart: start, inlineSize: Math.max(3, end - start), background: tone }}
    >
      {hasEnd && (
        <i className="-top-0.5 absolute end-0 size-1.75 rounded-full" style={{ background: tone }} />
      )}
    </span>
  );
}

// ── Dependencias ────────────────────────────────────────────────────────

interface LinkShape {
  from: string;
  to: string;
  path: string;
  tip: string;
  isCritical: boolean;
}

type GanttRow = { group: Group; isOpen: boolean } | { item: Item };

function Links({
  rows,
  schedule,
  at,
  px,
  width,
}: {
  rows: readonly GanttRow[];
  schedule: ScheduleOut;
  at: At;
  px: number;
  width: number;
}) {
  const target = pointed.use();
  const moving = dragged.use();
  const links = useMemo(() => {
    const critical = new Set(schedule.critical_path);
    const boxes = new Map<string, { start: number; end: number; y: number; item: Item }>();
    rows.forEach((row, index) => {
      if (!("item" in row)) return;
      const range = rangeOf(row.item);
      if (!range) return;
      const middle = at(range.end) + px / 2;
      const { milestone } = row.item.task;
      boxes.set(row.item.task.key, {
        start: milestone ? middle - 8 : at(range.start),
        end: milestone ? middle + 8 : at(range.end) + px,
        y: index * ROW + 15,
        item: row.item,
      });
    });
    const shapes: LinkShape[] = [];
    for (const [key, to] of boxes) {
      for (const before of to.item.task.depends_on) {
        const from = boxes.get(before);
        if (!from) continue;
        shapes.push({
          from: before,
          to: key,
          path: elbow(from.end, from.y, to.start, to.y),
          tip: `M${to.start - 5} ${to.y - 3.5}L${to.start} ${to.y}L${to.start - 5} ${to.y + 3.5}Z`,
          isCritical: critical.has(before) && critical.has(key),
        });
      }
    }
    // Lo que manda se dibuja lo último para que quede encima.
    return shapes.sort((a, b) => Number(a.isCritical) - Number(b.isCritical));
  }, [rows, schedule.critical_path, at, px]);

  return (
    <svg
      aria-hidden="true"
      className="pointer-events-none absolute top-0 start-(--name)"
      width={width}
      height={rows.length * ROW}
    >
      {links.map((link) => {
        if (moving === link.from || moving === link.to) return null;
        const isPointed = target === link.from || target === link.to;
        const tone = isPointed ? "var(--accent)" : link.isCritical ? "var(--ink)" : "var(--field)";
        return (
          <g key={`${link.from} ${link.to}`} opacity={target && !isPointed ? 0.35 : 1}>
            <path
              d={link.path}
              fill="none"
              stroke={tone}
              strokeWidth={link.isCritical || isPointed ? 1.75 : 1}
              strokeLinejoin="round"
            />
            <path d={link.tip} fill={tone} />
          </g>
        );
      })}
    </svg>
  );
}

/** De la salida de una barra a la entrada de otra, con ángulos rectos y esquinas suaves. */
function elbow(x1: number, y1: number, x2: number, y2: number): string {
  const gap = 7;
  if (x2 - x1 >= gap * 2) {
    const middle = x1 + gap;
    return rounded([
      [x1, y1],
      [middle, y1],
      [middle, y2],
      [x2 - 2, y2],
    ]);
  }
  // La siguiente empieza antes de que acabe esta: se rodea por el hueco entre filas.
  const lane = y1 + (y2 > y1 ? 1 : -1) * (ROW / 2 + 1);
  return rounded([
    [x1, y1],
    [x1 + gap, y1],
    [x1 + gap, lane],
    [x2 - gap - 3, lane],
    [x2 - gap - 3, y2],
    [x2 - 2, y2],
  ]);
}

function rounded(points: [number, number][], radius = 4): string {
  let path = `M${points[0]?.join(" ")}`;
  for (let index = 1; index < points.length; index += 1) {
    const [x, y] = points[index] as [number, number];
    const next = points[index + 1];
    const [px, py] = points[index - 1] as [number, number];
    if (!next) {
      path += `L${x} ${y}`;
      continue;
    }
    const before = Math.min(radius, Math.hypot(x - px, y - py) / 2);
    const after = Math.min(radius, Math.hypot(next[0] - x, next[1] - y) / 2);
    path += `L${x - Math.sign(x - px) * before} ${y - Math.sign(y - py) * before}`;
    path += `Q${x} ${y} ${x + Math.sign(next[0] - x) * after} ${y + Math.sign(next[1] - y) * after}`;
  }
  return path;
}

/** Qué significa cada trazo. */
export function GanttLegend({ schedule, compare }: { schedule: ScheduleOut; compare: Compare }) {
  const hasCritical = schedule.critical_path.length > 0;
  return (
    <ul className="mt-3 flex flex-wrap gap-x-5 gap-y-1.5 text-ink-2 text-sm">
      <li className="flex items-center gap-2">
        <span className="h-3 w-8 overflow-hidden rounded-sm bg-[color-mix(in_oklab,var(--accent)_30%,var(--surface))]">
          <i className="block h-full w-1/2 bg-accent" />
        </span>
        Planificado y lo que ya está hecho
      </li>
      {compare === "forecast" ? (
        <>
          <Sample tone="var(--critical)">Previsión con retraso</Sample>
          <Sample tone="var(--good)">Previsión a tiempo</Sample>
        </>
      ) : (
        <Sample tone="var(--field)" isPlain>
          Línea base{schedule.reference ? ` «${schedule.reference.name}»` : ""}
        </Sample>
      )}
      {hasCritical && (
        <li className="flex items-center gap-2">
          <span className="h-3 w-6 rounded-sm bg-[color-mix(in_oklab,var(--accent)_30%,var(--surface))] outline-2 outline-ink" />
          Ruta crítica
        </li>
      )}
      <li className="flex items-center gap-2">
        <i className="mx-1 size-2.5 rotate-45 rounded-[2px] border-2 border-ink" />
        Hito
      </li>
      {schedule.committed_finish && (
        <li className="flex items-center gap-2">
          <Flag size={13} fill="currentColor" aria-hidden="true" className="text-ink" />
          Fecha comprometida
        </li>
      )}
    </ul>
  );
}

function Sample({ tone, isPlain, children }: { tone: string; isPlain?: boolean; children: React.ReactNode }) {
  return (
    <li className="flex items-center gap-2">
      <span className="relative h-0.75 w-7 rounded-full" style={{ background: tone }}>
        {!isPlain && (
          <i className="-top-0.5 absolute end-0 size-1.75 rounded-full" style={{ background: tone }} />
        )}
      </span>
      {children}
    </li>
  );
}

export const progressText = (item: Item) =>
  quantity(item.plan?.progress_pct ?? item.task.progress_pct, "pct");
