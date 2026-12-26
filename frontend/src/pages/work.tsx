import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Check,
  CircleAlert,
  GitCompareArrows,
  type LucideIcon,
  Plus,
  Scale,
  TriangleAlert,
} from "lucide-react";
import { useState } from "react";
import { ApiError, api, errorText } from "@/api/client";
import { q, refresh, touched, useAction } from "@/api/queries";
import type { MyWorkOut, WorkGroup, WorkItemOut } from "@/api/schema";
import { listed, longDate, nearDate, plural, relativeDay } from "@/lib/format";
import { useParam } from "@/lib/params";
import { ItemSheet, readPlace, writePlace } from "@/project/sheet";
import { useMe } from "@/session";
import { Button } from "@/ui/button";
import { CopyButton } from "@/ui/copy";
import { DateField, FormDialog, SelectField, TextField } from "@/ui/form";
import { Bones, Empty, Headline, Loaded, PageHeader, Section } from "@/ui/page";
import { Tag } from "@/ui/status";
import { toast } from "@/ui/toast";

const GROUPS: readonly [WorkGroup, string, string?][] = [
  ["overdue", "Vencido"],
  ["today", "Para hoy", "Vence hoy o ya se puede avanzar"],
  ["week", "Esta semana"],
  ["later", "Más adelante"],
  ["waiting", "A la espera", "Depende de otra tarea o de que alguien la desbloquee"],
  ["undated", "Sin fecha"],
];
const KIND: Record<Exclude<WorkItemOut["kind"], "task">, [LucideIcon, string]> = {
  risk: [TriangleAlert, "Riesgo"],
  issue: [CircleAlert, "Incidencia"],
  change: [GitCompareArrows, "Cambio"],
  decision: [Scale, "Decisión"],
};

const placeOf = (item: WorkItemOut) =>
  writePlace({ project_id: item.project_id, isTask: item.kind === "task", key: item.key });

/** Lo que tiene pendiente quien mira, en todos sus proyectos. */
export function Component() {
  const me = useMe();
  const work = useQuery(q.work());
  const [open, setOpen] = useParam("item");
  const [adding, setAdding] = useState(false);
  const place = readPlace(open);
  return (
    <>
      <PageHeader
        title="Mi trabajo"
        meta={<Headline>{work.data && summaryOf(work.data)}</Headline>}
        actions={
          me.can_write && (
            <Button variant="primary" icon={Plus} onClick={() => setAdding(true)}>
              Nueva tarea
            </Button>
          )
        }
      />
      <Loaded query={work} bones={<Bones rows={12} />}>
        {(data) => <Pending work={data} onOpen={(item) => setOpen(placeOf(item))} />}
      </Loaded>
      {place && (
        <ItemSheet
          key={open}
          place={place}
          onOpen={(next) => setOpen(writePlace(next))}
          onClose={() => setOpen(null)}
        />
      )}
      {adding && <NewTask onClose={() => setAdding(false)} />}
    </>
  );
}

function summaryOf({ items, as_of }: MyWorkOut): string {
  const day = longDate(as_of);
  const count = (group: WorkGroup) => items.filter((item) => item.group === group).length;
  const [late, now, soon] = [count("overdue"), count("today"), count("week")];
  const parts = [
    late > 0 && plural(late, "cosa vencida", "cosas vencidas"),
    now > 0 && `${now} para hoy`,
    soon > 0 && `${soon} para el resto de la semana`,
  ].filter((part) => part !== false);
  if (!items.length) return `${day}. No tienes nada pendiente.`;
  return parts.length ? `${day}. Tienes ${listed(parts)}.` : `${day}. Nada te corre prisa.`;
}

function Pending({ work, onOpen }: { work: MyWorkOut; onOpen: (item: WorkItemOut) => void }) {
  if (!work.items.length && !work.done.length) {
    return (
      <Empty title="Nada a tu nombre">
        Aquí aparecen las tareas, los riesgos, las incidencias y las decisiones en las que figuras como
        responsable, de todos tus proyectos y por orden de urgencia.
      </Empty>
    );
  }
  // Lo que ya está arriba con su motivo no se repite debajo.
  const first = new Set(work.focus.map(placeOf));
  const rest = work.items.filter((item) => !first.has(placeOf(item)));
  return (
    <div className="grid gap-x-12 gap-y-10 xl:grid-cols-[minmax(0,1fr)_20rem]">
      <div className="grid min-w-0 content-start gap-9">
        {work.focus.length > 0 && <Focus items={work.focus} onOpen={onOpen} />}
        {GROUPS.map(([group, title, note]) => {
          const items = rest.filter((item) => item.group === group);
          if (!items.length) return null;
          return (
            <Section key={group} title={title} note={note}>
              <ul className="border-line border-t">
                {items.map((item) => (
                  <Row key={placeOf(item)} item={item} today={work.as_of} onOpen={onOpen} />
                ))}
              </ul>
            </Section>
          );
        })}
      </div>
      <aside aria-label="Lo que espera algo de ti" className="grid content-start gap-9">
        <Section title="Parte del día" actions={<CopyButton text={work.standup} size="sm" variant="quiet" />}>
          <p className="whitespace-pre-line rounded-lg bg-sunken p-4 text-sm">{work.standup}</p>
        </Section>
        {work.done.length > 0 && (
          <Section title="Terminado" note={`Desde ${relativeDay(work.since, work.as_of)}`}>
            <ul className="border-line border-t">
              {work.done.map((item) => (
                <li
                  key={`${item.project_id}/${item.key}`}
                  className="flex min-h-row items-center gap-2.5 border-line border-b py-1.5"
                >
                  <Check size={15} aria-hidden="true" className="shrink-0 text-ink-2" />
                  <span className="min-w-0 flex-1">{item.title}</span>
                  <span className="text-ink-2 text-sm">{item.project_code}</span>
                </li>
              ))}
            </ul>
          </Section>
        )}
      </aside>
    </div>
  );
}

/** Por dónde empezar, con el motivo a la vista: es un orden, no una nota. */
function Focus({ items, onOpen }: { items: readonly WorkItemOut[]; onOpen: (item: WorkItemOut) => void }) {
  return (
    <Section title="Por dónde empezar">
      <ol className="grid border-line border-y sm:grid-flow-col sm:auto-cols-fr">
        {items.map((item, index) => (
          <li
            key={placeOf(item)}
            className="flex gap-3 py-3.5 not-first:border-line not-first:border-t sm:px-5 sm:first:ps-0 sm:last:pe-0 sm:not-first:border-s sm:not-first:border-t-0"
          >
            <span aria-hidden="true" className="wide text-ink-2 text-lg leading-tight">
              {index + 1}
            </span>
            <div className="min-w-0 flex-1">
              <button
                type="button"
                className="text-start font-[600] leading-snug hover:underline"
                onClick={() => onOpen(item)}
              >
                {item.title}
              </button>
              <p className="mt-1 text-pretty text-ink-2 text-sm">
                {item.project_name}
                {item.why && `. ${item.why}`}
              </p>
            </div>
            {item.kind === "task" && <FinishButton item={item} />}
          </li>
        ))}
      </ol>
    </Section>
  );
}

function Row({
  item,
  today,
  onOpen,
}: {
  item: WorkItemOut;
  today: string;
  onOpen: (item: WorkItemOut) => void;
}) {
  const about = aboutOf(item, today);
  return (
    <li className="flex min-h-row items-center gap-3 border-line border-b py-1.5">
      {item.kind === "task" ? <FinishButton item={item} /> : <KindIcon kind={item.kind} />}
      <div className="min-w-0 flex-1">
        <button type="button" className="text-start hover:underline" onClick={() => onOpen(item)}>
          {item.title}
        </button>
        {item.milestone && (
          <span className="ms-2">
            <Tag>Hito</Tag>
          </span>
        )}
        {about && <p className="text-pretty text-ink-2 text-sm">{about}</p>}
      </div>
      <span className="w-40 shrink-0 truncate text-ink-2 max-md:w-auto max-md:text-sm">
        <span className="max-md:hidden">{item.project_name}</span>
        <span className="md:hidden">{item.project_code}</span>
      </span>
      <span className="tnum w-20 shrink-0 text-end max-md:w-auto max-md:text-sm">
        {item.due ? nearDate(item.due, today) : <span className="text-ink-2">—</span>}
      </span>
    </li>
  );
}

function FinishButton({ item }: { item: WorkItemOut }) {
  const projects = useQuery(q.projects(false)).data ?? [];
  const canEdit = projects.find((project) => project.id === item.project_id)?.can_edit ?? false;
  const finish = useFinish();
  return (
    <button
      type="button"
      disabled={!canEdit}
      aria-label={`Terminar «${item.title}»`}
      className="group/check -m-1.5 grid shrink-0 place-items-center self-start p-1.5 pointer-coarse:-m-3 pointer-coarse:p-3"
      onClick={() => finish.mutate(item)}
    >
      <span className="grid size-4.5 place-items-center rounded-full border-2 border-field text-transparent group-hover/check:border-good group-hover/check:text-good group-focus-visible/check:text-good group-disabled/check:border-line-2 group-disabled/check:text-transparent">
        <Check size={11} strokeWidth={3} aria-hidden="true" />
      </span>
    </button>
  );
}

function KindIcon({ kind }: { kind: Exclude<WorkItemOut["kind"], "task"> }) {
  const [Icon, label] = KIND[kind];
  return (
    <span className="shrink-0 text-ink-2">
      <Icon size={18} strokeWidth={1.75} aria-hidden="true" />
      <span className="sr-only">{label}: </span>
    </span>
  );
}

/** Lo que hay que saber antes de abrirla: por qué urge, a qué espera o si no llega. */
function aboutOf(item: WorkItemOut, today: string): string | null {
  if (item.blocked_reason) return `Bloqueada: ${item.blocked_reason}`;
  if (item.waiting_for.length) return `Espera a ${listed(item.waiting_for.map((name) => `«${name}»`))}`;
  if (item.why) return item.why;
  if (item.expected && item.due && item.expected > item.due) {
    return `Al ritmo actual acabará ${relativeDay(item.expected, today)}`;
  }
  return null;
}

/** Terminar una tarea sin salir de la lista. Se puede deshacer y vuelve a estar como estaba. */
function useFinish() {
  const client = useQueryClient();
  const key = q.work().queryKey;
  return useMutation({
    mutationFn: async (item: WorkItemOut) => {
      const tasks = await client.fetchQuery({ ...q.tasks(item.project_id), staleTime: 5000 });
      const task = tasks.find((one) => one.key === item.key);
      if (!task) throw new ApiError("Esta tarea ya no está en el plan.", 404, "not_found");
      const path = { project_id: item.project_id, task_id: task.id };
      await api.patch("/projects/{project_id}/tasks/{task_id}", { path, body: { status: "DONE" } });
      return { path, before: { status: task.status, progress_pct: task.progress_pct } };
    },
    onMutate: async (item) => {
      await client.cancelQueries({ queryKey: key });
      const before = client.getQueryData(key);
      const isOther = (one: WorkItemOut) => placeOf(one) !== placeOf(item);
      client.setQueryData(
        key,
        (old) => old && { ...old, items: old.items.filter(isOther), focus: old.focus.filter(isOther) },
      );
      return before;
    },
    onError: (error, _item, before) => {
      client.setQueryData(key, before);
      toast(errorText(error), { isError: true });
    },
    onSuccess: ({ path, before }, item) =>
      toast(`Terminada: ${item.title}`, {
        undo: () => {
          void api
            .patch("/projects/{project_id}/tasks/{task_id}", { path, body: before })
            .catch((error) => toast(errorText(error), { isError: true }))
            .then(() => refresh(client, ...touched("project", item.project_id)));
        },
      }),
    onSettled: (_result, _error, item) => refresh(client, ...touched("project", item.project_id)),
  });
}

function NewTask({ onClose }: { onClose: () => void }) {
  const me = useMe();
  const projects = (useQuery(q.projects(false)).data ?? []).filter((project) => project.can_edit);
  const create = useAction(
    ({ project_id, ...body }: { project_id: string; title: string; planned_end: string | null }) =>
      api.post("/projects/{project_id}/tasks", { path: { project_id }, body: { ...body, owner: me.name } }),
    { touches: (_task, { project_id }) => touched("project", project_id) },
  );
  return (
    <FormDialog
      title="Nueva tarea"
      description="Queda a tu nombre. El resto se completa en su ficha."
      submit="Crear"
      submitDisabled={!projects.length}
      onClose={onClose}
      onSubmit={async (values) => {
        const project_id = values.required("project");
        const task = await create.mutateAsync({
          project_id,
          title: values.required("title"),
          planned_end: values.text("planned_end"),
        });
        toast(`Creada: ${task.title}`, {
          link: { to: `/projects/${project_id}/plan?item=${encodeURIComponent(task.key)}`, label: "Abrir" },
        });
      }}
    >
      {projects.length ? (
        <div className="grid gap-4">
          <TextField
            label="Qué hay que hacer"
            name="title"
            required
            maxLength={240}
            missing="Escribe qué hay que hacer."
          />
          <div className="grid gap-4 sm:grid-cols-2">
            <SelectField
              label="Proyecto"
              name="project"
              options={projects.map((project) => ({ value: project.id, label: project.name }))}
            />
            <DateField label="Para cuándo" name="planned_end" />
          </div>
        </div>
      ) : (
        <p className="text-ink-2">No tienes ningún proyecto en el que puedas crear tareas.</p>
      )}
    </FormDialog>
  );
}
