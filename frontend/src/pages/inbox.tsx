import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Archive,
  ArchiveRestore,
  AtSign,
  Bell,
  CalendarClock,
  CalendarSync,
  Clock,
  Ellipsis,
  KeyRound,
  ListChecks,
  type LucideIcon,
  Mail,
  MailOpen,
  MessageSquareText,
  Play,
  UserPlus,
} from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router";
import { api, errorText } from "@/api/client";
import { q, refresh } from "@/api/queries";
import type { InboxAction, InboxOut, NoticeKind, NoticeOut } from "@/api/schema";
import { cx } from "@/lib/cx";
import { addDays, today, weekdayOf } from "@/lib/dates";
import { ago, clock, localDate, moment, plural, relativeDay } from "@/lib/format";
import { useParam } from "@/lib/params";
import { ItemSheet, placeOfLink, readPlace, writePlace } from "@/project/sheet";
import { IconButton } from "@/ui/button";
import { DateField, FormDialog } from "@/ui/form";
import { Menu, MenuDivider, MenuItem } from "@/ui/menu";
import { Bones, Empty, Headline, Loaded, PageHeader } from "@/ui/page";
import { Tag } from "@/ui/status";
import { SwipeRow } from "@/ui/swipe";
import { TabButtons } from "@/ui/tabs";
import { toast } from "@/ui/toast";

type Tab = "priority" | "other" | "snoozed" | "archived";

const ICON: Record<NoticeKind, LucideIcon> = {
  mention: AtSign,
  comment: MessageSquareText,
  assigned: UserPlus,
  ready: Play,
  plan: CalendarSync,
  alert: Bell,
  access: KeyRound,
  routine: CalendarClock,
};
const EMPTY: Record<Tab, [string, string]> = {
  priority: ["Nada te está esperando", "Aquí llegan las menciones, lo que te asignan y las alertas graves."],
  other: ["Sin novedades", "Aquí llega lo que solo informa: comentarios, cambios de fechas y rutinas."],
  snoozed: ["Nada aplazado", "Lo que aplaces vuelve a la bandeja, como nuevo, cuando llegue su momento."],
  archived: ["Nada archivado", "Lo que archives se queda aquí noventa días."],
};

/** Avisos personales: primero lo que pide una respuesta y aparte lo que solo informa. */
export function Component() {
  const [asked, setTab] = useParam("tab");
  const tab: Tab = asked in EMPTY ? (asked as Tab) : "priority";
  const state = tab === "snoozed" || tab === "archived" ? tab : "open";
  const inbox = useQuery(q.inbox(state));
  const unread = useQuery(q.unread()).data;
  const change = useInboxChange();
  const isMain = state === "open";
  const priority = tab === "priority";
  const all = (action: "read" | "archive") => change.mutate({ action, priority });
  return (
    <>
      <PageHeader
        title="Bandeja"
        meta={
          <Headline>
            {unread &&
              (unread.priority
                ? `${plural(unread.priority, "aviso pide", "avisos piden")} tu atención.`
                : "Nada pide tu atención.")}
          </Headline>
        }
        actions={
          isMain && (
            <Menu
              align="end"
              trigger={<IconButton icon={Ellipsis} label="Más acciones de la bandeja" hint="Más acciones" />}
            >
              <MenuItem icon={ListChecks} onSelect={() => all("read")}>
                Marcar todo como leído
              </MenuItem>
              <MenuItem icon={Archive} onSelect={() => all("archive")}>
                Archivar todo
              </MenuItem>
            </Menu>
          )
        }
      />
      <TabButtons<Tab>
        label="Qué avisos ver"
        value={tab}
        onChange={(next) => setTab(next === "priority" ? null : next)}
        items={[
          { value: "priority", label: "Prioritarios", count: unread?.priority },
          { value: "other", label: "Resto", count: unread?.other },
          { value: "snoozed", label: "Aplazados" },
          { value: "archived", label: "Archivados" },
        ]}
      />
      <div className="mt-2">
        <Loaded query={inbox} bones={<Bones rows={8} className="mt-4" />}>
          {({ items }) => (
            <Notices
              tab={tab}
              items={isMain ? items.filter((item) => item.is_priority === priority) : items}
              change={change}
            />
          )}
        </Loaded>
      </div>
    </>
  );
}

// ── La lista ─────────────────────────────────────────────────────────────

function Notices({
  tab,
  items,
  change,
}: {
  tab: Tab;
  items: readonly NoticeOut[];
  change: ReturnType<typeof useInboxChange>;
}) {
  const navigate = useNavigate();
  const [open, setOpen] = useParam("item");
  const place = readPlace(open);
  const act = (action: InboxAction["action"], item: NoticeOut, until?: string) =>
    change.mutate({ action, ids: [item.id], ...(until ? { until } : {}) });

  function show(item: NoticeOut) {
    if (!item.read_at) act("read", item);
    // Una tarea o una decisión se abren aquí mismo: al cerrarla se sigue por donde se iba.
    const target = placeOfLink(item.link);
    if (target) setOpen(writePlace(target));
    else void navigate(item.link);
  }

  const now = today();
  const days = Map.groupBy(items, (item) => localDate(item.created_at));
  return (
    <>
      {items.length ? (
        [...days].map(([day, notices]) => (
          <section key={day} className="mt-6">
            <h2 className="mb-1 font-normal text-ink-2 text-sm first-letter:uppercase">
              {relativeDay(day, now)}
            </h2>
            <ul className="border-line border-t">
              {notices.map((item) => (
                <Notice
                  key={item.id}
                  item={item}
                  tab={tab}
                  onOpen={() => show(item)}
                  onAct={(action, until) => act(action, item, until)}
                />
              ))}
            </ul>
          </section>
        ))
      ) : (
        <div className="mt-6">
          <Empty title={EMPTY[tab][0]}>{EMPTY[tab][1]}</Empty>
        </div>
      )}
      {place && (
        <ItemSheet
          key={open}
          place={place}
          onOpen={(next) => setOpen(writePlace(next))}
          onClose={() => setOpen(null)}
        />
      )}
    </>
  );
}

const isRecent = (instant: string) => Date.now() - Date.parse(instant) < 3_600_000;

type Act = (action: InboxAction["action"], until?: string) => void;

function Notice({ item, tab, onOpen, onAct }: { item: NoticeOut; tab: Tab; onOpen: () => void; onAct: Act }) {
  const Icon = ICON[item.kind] ?? Bell;
  const isNew = !item.read_at;
  const isArchived = tab === "archived";
  const body = (
    <div className="relative flex items-start gap-3 py-3 has-[.row-link:hover]:bg-hover sm:-mx-3 sm:rounded-md sm:px-3">
      <span className="relative mt-0.5 shrink-0 text-ink-2">
        <Icon size={18} strokeWidth={1.75} aria-hidden="true" />
        {isNew && (
          <i className="-end-0.5 -top-0.5 absolute size-2 rounded-full bg-accent outline-2 outline-surface" />
        )}
      </span>
      <div className="min-w-0 flex-1">
        <button
          type="button"
          className={cx("row-link text-pretty text-start", isNew && "font-[620]")}
          onClick={onOpen}
        >
          {isNew && <span className="sr-only">Sin leer: </span>}
          {item.title}
        </button>
        {item.body && <p className="mt-0.5 line-clamp-2 max-w-[80ch] text-pretty text-ink-2">{item.body}</p>}
        <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-ink-2 text-sm">
          <time dateTime={item.created_at}>
            {isRecent(item.created_at) ? ago(item.created_at) : clock(item.created_at)}
          </time>
          {item.project_code && <span>{item.project_code}</span>}
          {item.count > 1 && <Tag>{plural(item.count, "aviso")} seguidos</Tag>}
          {tab === "snoozed" && item.snoozed_until && <Tag>Vuelve {moment(item.snoozed_until)}</Tag>}
        </p>
      </div>
      <div className="relative flex shrink-0 items-center">
        {isArchived || tab === "snoozed" ? (
          <IconButton
            icon={isArchived ? ArchiveRestore : Bell}
            label={`Devolver a la bandeja: ${item.title}`}
            hint="Devolver a la bandeja"
            onClick={(event) => leaving(event.currentTarget, () => onAct("restore"))}
          />
        ) : (
          <span className="flex max-sm:hidden">
            <SnoozeMenu item={item} onAct={onAct} />
            <IconButton
              icon={Archive}
              label={`Archivar: ${item.title}`}
              hint="Archivar"
              onClick={(event) => leaving(event.currentTarget, () => onAct("archive"))}
            />
          </span>
        )}
        {!isArchived && <NoticeMenu item={item} tab={tab} onAct={onAct} />}
      </div>
    </div>
  );
  if (tab === "archived" || tab === "snoozed") return <li className="border-line border-b">{body}</li>;
  return (
    <SwipeRow
      className="border-line border-b"
      start={{
        icon: Archive,
        fill: "var(--accent)",
        ink: "var(--on-accent)",
        run: () => onAct("archive"),
      }}
      end={{
        icon: Clock,
        fill: "var(--ink-2)",
        ink: "var(--surface)",
        run: () => onAct("snooze", tomorrow()),
      }}
    >
      {body}
    </SwipeRow>
  );
}

/** Al quitar una fila con el teclado, el foco pasa al mismo botón de la siguiente. */
function leaving(button: HTMLElement, act: () => void) {
  const row = button.closest("li");
  const next = row?.nextElementSibling ?? row?.previousElementSibling;
  const index = row ? [...row.querySelectorAll("button")].indexOf(button as HTMLButtonElement) : -1;
  if (document.activeElement === button) next?.querySelectorAll("button")[index]?.focus();
  act();
}

function NoticeMenu({ item, tab, onAct }: { item: NoticeOut; tab: Tab; onAct: Act }) {
  const [picking, setPicking] = useState(false);
  return (
    <>
      <span className={cx("flex", tab !== "snoozed" && "sm:hidden")}>
        <Menu
          align="end"
          trigger={<IconButton icon={Ellipsis} label={`Qué hacer con: ${item.title}`} hint="Más acciones" />}
        >
          <ReadItem item={item} onAct={onAct} />
          <MenuItem icon={Archive} onSelect={() => onAct("archive")}>
            Archivar
          </MenuItem>
          <MenuDivider />
          <SnoozeItems onAct={onAct} onPick={() => setPicking(true)} />
        </Menu>
      </span>
      {picking && <SnoozeUntil onAct={onAct} onClose={() => setPicking(false)} />}
    </>
  );
}

function SnoozeMenu({ item, onAct }: { item: NoticeOut; onAct: Act }) {
  const [picking, setPicking] = useState(false);
  return (
    <>
      <Menu align="end" trigger={<IconButton icon={Clock} label={`Aplazar: ${item.title}`} hint="Aplazar" />}>
        <SnoozeItems onAct={onAct} onPick={() => setPicking(true)} />
        <MenuDivider />
        <ReadItem item={item} onAct={onAct} />
      </Menu>
      {picking && <SnoozeUntil onAct={onAct} onClose={() => setPicking(false)} />}
    </>
  );
}

const ReadItem = ({ item, onAct }: { item: NoticeOut; onAct: Act }) =>
  item.read_at ? (
    <MenuItem icon={Mail} onSelect={() => onAct("unread")}>
      Marcar como no leído
    </MenuItem>
  ) : (
    <MenuItem icon={MailOpen} onSelect={() => onAct("read")}>
      Marcar como leído
    </MenuItem>
  );

// ── Aplazar ──────────────────────────────────────────────────────────────

const MORNING = 8;
/** La hora es la de quien aplaza, no la del servidor. */
const at = (day: string, hour = MORNING) =>
  new Date(`${day}T${String(hour).padStart(2, "0")}:00`).toISOString();
const tomorrow = () => at(addDays(today(), 1));

function SnoozeItems({ onAct, onPick }: { onAct: Act; onPick: () => void }) {
  const now = today();
  const monday = addDays(now, 7 - weekdayOf(now));
  const choices: [string, string][] = [["Hasta mañana", tomorrow()]];
  if (new Date().getHours() < 15) choices.unshift(["Hasta esta tarde", at(now, 16)]);
  if (addDays(now, 1) !== monday) choices.push(["Hasta el lunes", at(monday)]);
  choices.push(["Una semana", at(addDays(now, 7))]);
  return (
    <>
      {choices.map(([label, until]) => (
        <MenuItem key={label} icon={Clock} onSelect={() => onAct("snooze", until)}>
          {label}
        </MenuItem>
      ))}
      <MenuItem icon={CalendarClock} onSelect={onPick}>
        Elegir el día…
      </MenuItem>
    </>
  );
}

function SnoozeUntil({ onAct, onClose }: { onAct: Act; onClose: () => void }) {
  const first = addDays(today(), 1);
  return (
    <FormDialog
      title="Aplazar el aviso"
      submit="Aplazar"
      width="24rem"
      onClose={onClose}
      check={(values) => (values.required("day") < first ? { day: "Tiene que ser un día futuro." } : null)}
      onSubmit={(values) => onAct("snooze", at(values.required("day")))}
    >
      <DateField
        label="Que vuelva el"
        name="day"
        required
        min={first}
        defaultValue={first}
        missing="Elige un día."
      />
    </FormDialog>
  );
}

// ── Cambios ──────────────────────────────────────────────────────────────

const DONE: Partial<Record<InboxAction["action"], string>> = {
  archive: "Aviso archivado",
  snooze: "Aviso aplazado",
};

function useInboxChange() {
  const client = useQueryClient();
  const root = ["inbox"];
  return useMutation({
    mutationFn: (body: InboxAction) => api.post("/inbox", { body }),
    onMutate: async (body) => {
      await client.cancelQueries({ queryKey: root });
      const before = client.getQueriesData({ queryKey: root });
      for (const state of ["open", "snoozed", "archived"]) {
        client.setQueryData(q.inbox(state).queryKey, (old) => old && after(old, body));
      }
      return before;
    },
    onError: (error, _body, before) => {
      for (const [key, data] of before ?? []) client.setQueryData(key, data);
      toast(errorText(error), { isError: true });
    },
    onSuccess: (counts, { action, ids }) => {
      client.setQueryData(q.unread().queryKey, counts);
      const text = DONE[action];
      if (!text) return;
      if (!ids) {
        toast("Todo archivado", { link: { to: "/inbox?tab=archived", label: "Ver lo archivado" } });
        return;
      }
      toast(text, {
        undo: () => {
          void api
            .post("/inbox", { body: { action: "restore", ids } })
            .catch((error) => toast(errorText(error), { isError: true }))
            .then(() => refresh(client, root));
        },
      });
    },
    onSettled: () => refresh(client, root),
  });
}

/** Cómo queda la lista a la vista en cuanto se pulsa, sin esperar al servidor. */
function after(inbox: InboxOut, { action, ids, priority }: InboxAction): InboxOut {
  const isChosen = (item: NoticeOut) =>
    ids
      ? ids.includes(item.id)
      : priority === null || priority === undefined || item.is_priority === priority;
  if (action === "read" || action === "unread") {
    const read_at = action === "read" ? new Date().toISOString() : null;
    return { ...inbox, items: inbox.items.map((item) => (isChosen(item) ? { ...item, read_at } : item)) };
  }
  return { ...inbox, items: inbox.items.filter((item) => !isChosen(item)) };
}
