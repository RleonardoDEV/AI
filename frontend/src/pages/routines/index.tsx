import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Ellipsis, History, Pencil, Play, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { api } from "@/api/client";
import { q, useAction } from "@/api/queries";
import type { RoutineOut, RoutineTemplateOut, RunOut } from "@/api/schema";
import { capital, dayAndTime, listed, plural } from "@/lib/format";
import { useParam } from "@/lib/params";
import { projectOption, useProjects } from "@/project/picker";
import { useMe } from "@/session";
import { Button, IconButton } from "@/ui/button";
import { confirm, Dialog } from "@/ui/dialog";
import { FilterSelect, Switch } from "@/ui/form";
import { StatusIcon } from "@/ui/icons";
import { Menu, MenuDivider, MenuItem } from "@/ui/menu";
import { Bones, Empty, Headline, Loaded, PageHeader, Section } from "@/ui/page";
import { toast } from "@/ui/toast";
import { type Draft, draftOf, EMPTY } from "./draft";
import { RoutineDialog } from "./editor";

interface Editing {
  draft: Draft;
  name?: string | undefined;
  routine?: RoutineOut;
}

/** Lo que Atalaya hace por su cuenta: cuándo mira y qué hace cuando se cumple. */
export function Component() {
  const [project_id, setProject] = useParam("project");
  const projects = useProjects(project_id);
  const routines = useQuery(q.routines(project_id || undefined));
  const templates = useQuery(q.routineTemplates()).data ?? [];
  const [editing, setEditing] = useState<Editing | null>(null);
  const [history, setHistory] = useState<RoutineOut | null>(null);
  const add = (
    <Button variant="primary" icon={Plus} onClick={() => setEditing({ draft: { ...EMPTY, project_id } })}>
      Nueva rutina
    </Button>
  );
  const mine = routines.data?.filter((routine) => routine.is_mine) ?? [];
  const others = routines.data?.filter((routine) => !routine.is_mine) ?? [];
  const list = (items: readonly RoutineOut[]) => (
    <ul className="border-line border-t">
      {items.map((routine) => (
        <Routine
          key={routine.id}
          routine={routine}
          onEdit={() => setEditing({ draft: draftOf(routine), name: routine.name, routine })}
          onHistory={() => setHistory(routine)}
        />
      ))}
    </ul>
  );
  const ideas = templates.filter((template) => !routines.data?.some((routine) => isSame(routine, template)));

  return (
    <>
      <PageHeader
        title="Rutinas"
        meta={routines.data?.length !== 0 && <Headline>{routines.data && summaryOf(routines.data)}</Headline>}
        actions={
          <>
            <FilterSelect
              label="Todos los proyectos"
              value={project_id}
              onChange={setProject}
              options={projects.map(projectOption)}
            />
            {add}
          </>
        }
      />
      <Loaded query={routines} bones={<Bones rows={8} />}>
        {(all) => (
          <div className="grid gap-12">
            {!all.length && (
              <Empty title="Todavía no hay rutinas">
                Una rutina avisa, crea un informe o añade una tarea en la fecha que digas o en cuanto pase
                algo. Empieza con una de estas ideas o escribe la tuya.
              </Empty>
            )}
            {mine.length > 0 &&
              (others.length > 0 ? <Section title="Tuyas">{list(mine)}</Section> : list(mine))}
            {others.length > 0 && <Section title="De otras personas">{list(others)}</Section>}
            {ideas.length > 0 && (
              <Ideas
                templates={ideas}
                onUse={(template) =>
                  setEditing({ draft: { ...draftOf(template), project_id }, name: template.name })
                }
              />
            )}
          </div>
        )}
      </Loaded>
      {editing && (
        <RoutineDialog
          initial={editing.draft}
          name={editing.name}
          {...(editing.routine ? { routine: editing.routine } : {})}
          onClose={() => setEditing(null)}
        />
      )}
      {history && <HistoryDialog routine={history} onClose={() => setHistory(null)} />}
    </>
  );
}

const isSame = (routine: RoutineOut, template: RoutineTemplateOut) =>
  routine.when === template.when && routine.then === template.then;

function summaryOf(routines: readonly RoutineOut[]): string {
  const active = routines.filter((routine) => routine.is_enabled);
  const paused = routines.length - active.length;
  const parts = [
    plural(active.length, "activa"),
    ...(paused ? [plural(paused, "en pausa", "en pausa")] : []),
  ];
  const [next] = active
    .filter((routine) => routine.trigger.kind === "calendar" && routine.next_run_at)
    .sort((a, b) => (a.next_run_at ?? "").localeCompare(b.next_run_at ?? ""));
  const soon = next?.next_run_at ? ` La próxima es «${next.name}», ${dayAndTime(next.next_run_at)}.` : "";
  return `${listed(parts)}.${soon}`;
}

// ── Cada rutina ──────────────────────────────────────────────────────────

const sentence = ({ when, then }: Pick<RoutineOut, "when" | "then">) =>
  `${when}, ${then}${/[.!?]»$/.test(then) ? "" : "."}`;

function Routine({
  routine,
  onEdit,
  onHistory,
}: {
  routine: RoutineOut;
  onEdit: () => void;
  onHistory: () => void;
}) {
  const path = { routine_id: routine.id };
  const toggle = useAction(
    (is_enabled: boolean) => api.patch("/routines/{routine_id}", { path, body: { is_enabled } }),
    { done: (saved) => (saved.is_enabled ? "Rutina activada" : "Rutina en pausa"), touches: [["routines"]] },
  );
  // Mientras se guarda se ve ya lo pedido.
  const isOn = toggle.isPending ? toggle.variables : routine.is_enabled;
  return (
    <li className="flex items-start gap-4 border-line border-b py-4">
      <span className="mt-0.5">
        <Switch
          quiet
          label={`Activar «${routine.name}»`}
          checked={isOn}
          disabled={!routine.can_manage}
          onChange={(next) => toggle.mutate(next)}
        />
      </span>
      <div className="min-w-0 flex-1">
        <h3 className="text-base">{routine.name}</h3>
        <p className="mt-0.5 max-w-[80ch] text-pretty">{sentence(routine)}</p>
        <p className="mt-1.5 flex flex-wrap gap-x-4 gap-y-0.5 text-ink-2 text-sm">
          <span>
            {routine.project ? (
              <Link to={`/projects/${routine.project.id}`} className="hover:underline">
                {routine.project.name}
              </Link>
            ) : (
              "Todos los proyectos"
            )}
          </span>
          {!routine.is_mine && <span>De {routine.owner}</span>}
          {isOn && routine.trigger.kind === "calendar" && routine.next_run_at && (
            <span>Próxima vez: {dayAndTime(routine.next_run_at)}</span>
          )}
        </p>
        {routine.last_run && <LastRun run={routine.last_run} />}
      </div>
      <RoutineMenu routine={routine} onEdit={onEdit} onHistory={onHistory} />
    </li>
  );
}

function LastRun({ run }: { run: RunOut }) {
  const isFailed = run.status === "failed";
  return (
    <p className="mt-1.5 flex max-w-[80ch] items-start gap-1.5 text-pretty text-ink-2 text-sm">
      {isFailed && (
        <span className="mt-0.5 shrink-0">
          <StatusIcon status="RED" size={14} label="Falló:" />
        </span>
      )}
      <span>
        {capital(dayAndTime(run.created_at))}: <Summary run={run} />
      </span>
    </p>
  );
}

const Summary = ({ run }: { run: RunOut }) =>
  run.link ? (
    <Link to={run.link} className="underline decoration-line-2 underline-offset-3 hover:decoration-current">
      {run.summary}
    </Link>
  ) : (
    run.summary
  );

function RoutineMenu({
  routine,
  onEdit,
  onHistory,
}: {
  routine: RoutineOut;
  onEdit: () => void;
  onHistory: () => void;
}) {
  const client = useQueryClient();
  const path = { routine_id: routine.id };
  const run = useAction(() => api.post("/routines/{routine_id}/run", { path }), {
    onDone: (result) => {
      toast(result.summary, {
        isError: result.status === "failed",
        ...(result.link ? { link: { to: result.link, label: "Ver" } } : {}),
      });
    },
    touches: [["routines"], ["inbox"], ["reports"]],
  });
  const remove = useAction(() => api.delete("/routines/{routine_id}", { path }), {
    done: "Rutina borrada",
    onDone: () => client.removeQueries({ queryKey: q.routineRuns(routine.id).queryKey }),
    touches: [["routines", { project_id: undefined }], ["routines"]],
  });

  async function askToRemove() {
    const accepted = await confirm({
      title: `¿Borrar «${routine.name}»?`,
      text: <p>Se borra también su historial. Lo que ya creó, como informes o tareas, se conserva.</p>,
      action: "Borrar",
    });
    if (accepted) remove.mutate();
  }

  return (
    <Menu
      align="end"
      trigger={<IconButton icon={Ellipsis} label={`Opciones de «${routine.name}»`} hint="Opciones" />}
    >
      {routine.is_mine && (
        <MenuItem icon={Play} onSelect={() => run.mutate()}>
          Ejecutar ahora
        </MenuItem>
      )}
      <MenuItem icon={History} onSelect={onHistory}>
        Ver lo que ha hecho
      </MenuItem>
      {routine.is_mine && (
        <MenuItem icon={Pencil} onSelect={onEdit}>
          Cambiar…
        </MenuItem>
      )}
      {routine.can_manage && (
        <>
          <MenuDivider />
          <MenuItem icon={Trash2} danger onSelect={() => void askToRemove()}>
            Borrar…
          </MenuItem>
        </>
      )}
    </Menu>
  );
}

function HistoryDialog({ routine, onClose }: { routine: RoutineOut; onClose: () => void }) {
  const runs = useQuery(q.routineRuns(routine.id));
  return (
    <Dialog title={routine.name} description={sentence(routine)} sheet onClose={onClose}>
      <Loaded query={runs}>
        {(all) =>
          all.length ? (
            <ol className="grid gap-4">
              {all.map((run) => (
                <li key={run.id} className="grid grid-cols-[1.25rem_minmax(0,1fr)] gap-x-2.5">
                  <span className="mt-0.5">
                    <StatusIcon
                      status={run.status === "failed" ? "RED" : run.status === "done" ? "GREEN" : "UNKNOWN"}
                      size={16}
                      label={
                        run.status === "failed" ? "Falló" : run.status === "done" ? "Hecho" : "Nada que hacer"
                      }
                    />
                  </span>
                  <div>
                    <p className="text-ink-2 text-sm">{capital(dayAndTime(run.created_at))}</p>
                    <p className="text-pretty">
                      <Summary run={run} />
                    </p>
                  </div>
                </li>
              ))}
            </ol>
          ) : (
            <Empty title="Todavía no se ha ejecutado" compact>
              Aquí quedará cada vez que haga algo, durante noventa días.
            </Empty>
          )
        }
      </Loaded>
    </Dialog>
  );
}

function Ideas({
  templates,
  onUse,
}: {
  templates: readonly RoutineTemplateOut[];
  onUse: (template: RoutineTemplateOut) => void;
}) {
  const me = useMe();
  // Quien solo lee puede crear avisos para sí, pero no informes, tareas ni avisos a otros.
  const shown = templates.filter(
    ({ action }) => me.can_write || (action.kind === "notify" && action.to === "me"),
  );
  if (!shown.length) return null;
  return (
    <Section title="Ideas para empezar">
      <ul className="grid gap-x-12 border-line border-t lg:grid-cols-2">
        {shown.map((template) => (
          <li key={template.key} className="flex items-start gap-4 border-line border-b py-3.5">
            <div className="min-w-0 flex-1">
              <h3 className="text-base">{template.name}</h3>
              <p className="mt-0.5 text-pretty text-ink-2">{template.description}</p>
            </div>
            <Button size="sm" aria-label={`Usar «${template.name}»`} onClick={() => onUse(template)}>
              Usar
            </Button>
          </li>
        ))}
      </ul>
    </Section>
  );
}
