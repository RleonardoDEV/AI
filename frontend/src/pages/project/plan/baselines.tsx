import { useQuery } from "@tanstack/react-query";
import {
  ArrowLeft,
  Bookmark,
  EllipsisVertical,
  GitCompareArrows,
  Pencil,
  RotateCcw,
  Trash2,
} from "lucide-react";
import { type ReactNode, useState } from "react";
import { api } from "@/api/client";
import { q, touched, useAction } from "@/api/queries";
import type { BaselineOut, ComparisonOut, ProjectOut, TaskChangeOut } from "@/api/schema";
import { today } from "@/lib/dates";
import { dayMonth, nearDate, plural, quantity, shortDate, signed } from "@/lib/format";
import { Button, IconButton } from "@/ui/button";
import { confirm, Dialog } from "@/ui/dialog";
import { Form, FormDialog, TextField } from "@/ui/form";
import { Menu, MenuDivider, MenuItem } from "@/ui/menu";
import { Bones, Empty, Loaded } from "@/ui/page";
import { Tag } from "@/ui/status";

/** Fotos del plan: lo que se prometió, para compararlo con lo que hay. */
export function Baselines({ project, onClose }: { project: ProjectOut; onClose: () => void }) {
  const [chosen, setChosen] = useState<BaselineOut | null>(null);
  return (
    <Dialog
      width="52rem"
      title={chosen ? `Desde «${chosen.name}»` : "Líneas base"}
      description={
        chosen
          ? `Qué ha cambiado en el plan desde el ${shortDate(chosen.taken_on)}.`
          : "Fotos del plan en un momento dado. Con ellas se ve cuánto se ha movido lo que se prometió."
      }
      onClose={onClose}
      footer={
        chosen && (
          <Button icon={ArrowLeft} onClick={() => setChosen(null)}>
            Todas las líneas base
          </Button>
        )
      }
    >
      {chosen ? (
        <Comparison project={project} baseline={chosen} />
      ) : (
        <List project={project} onCompare={setChosen} />
      )}
    </Dialog>
  );
}

function List({ project, onCompare }: { project: ProjectOut; onCompare: (baseline: BaselineOut) => void }) {
  const baselines = useQuery(q.baselines(project.id));
  const [renaming, setRenaming] = useState<BaselineOut | null>(null);
  const path = { project_id: project.id };
  const touches = touched("project", project.id);
  const create = useAction(
    (name: string) => api.post("/projects/{project_id}/baselines", { path, body: { name } }),
    { done: "Plan guardado como línea base", touches },
  );
  const refer = useAction(
    (baseline: BaselineOut) =>
      api.patch("/projects/{project_id}/baselines/{baseline_id}", {
        path: { ...path, baseline_id: baseline.id },
        body: { is_reference: true },
      }),
    { done: (saved) => `Ahora se mide contra «${saved.name}»`, touches },
  );
  const restore = useAction(
    (baseline: BaselineOut) =>
      api.post("/projects/{project_id}/baselines/{baseline_id}/restore", {
        path: { ...path, baseline_id: baseline.id },
      }),
    {
      done: (result) =>
        `${plural(result.moved, "tarea movida", "tareas movidas")}. El plan de antes también se ha guardado.`,
      touches,
    },
  );
  const remove = useAction(
    (baseline: BaselineOut) =>
      api.delete("/projects/{project_id}/baselines/{baseline_id}", {
        path: { ...path, baseline_id: baseline.id },
      }),
    { done: "Línea base borrada", touches },
  );

  return (
    <>
      <Loaded query={baselines} bones={<Bones rows={4} />}>
        {(rows) => (
          <>
            {project.can_edit && (
              <Form
                key={rows.length}
                className="mb-5 flex items-end gap-2"
                onSubmit={(values) => create.mutateAsync(values.required("name"))}
              >
                <TextField
                  className="flex-1"
                  name="name"
                  label="Guardar el plan de hoy"
                  required
                  maxLength={120}
                  defaultValue={`Plan del ${dayMonth(today())}`}
                  missing="Ponle un nombre."
                />
                <Button type="submit" busy={create.isPending}>
                  Guardar
                </Button>
              </Form>
            )}
            {rows.length ? (
              <ul className="border-line border-t">
                {rows.map((baseline) => (
                  <li key={baseline.id} className="flex items-center gap-3 border-line border-b py-2.5">
                    <div className="min-w-0 flex-1">
                      <p className="flex flex-wrap items-center gap-x-2 gap-y-1">
                        <span className="font-[600]">{baseline.name}</span>
                        {baseline.is_reference && <Tag tone="accent">De referencia</Tag>}
                        {baseline.is_automatic && <Tag tone="outline">Automática</Tag>}
                      </p>
                      <p className="text-ink-2">
                        {[
                          shortDate(baseline.taken_on),
                          baseline.author,
                          plural(baseline.tasks, "tarea"),
                          baseline.end && `terminaba el ${shortDate(baseline.end)}`,
                        ]
                          .filter(Boolean)
                          .join(" · ")}
                      </p>
                    </div>
                    <Button size="sm" icon={GitCompareArrows} onClick={() => onCompare(baseline)}>
                      Comparar
                    </Button>
                    {project.can_edit && (
                      <Menu
                        align="end"
                        trigger={
                          <IconButton
                            icon={EllipsisVertical}
                            size="sm"
                            label={`Opciones de «${baseline.name}»`}
                          />
                        }
                      >
                        {!baseline.is_reference && (
                          <MenuItem icon={Bookmark} onSelect={() => refer.mutate(baseline)}>
                            Usar como referencia
                          </MenuItem>
                        )}
                        <MenuItem icon={Pencil} onSelect={() => setRenaming(baseline)}>
                          Cambiar el nombre
                        </MenuItem>
                        <MenuItem
                          icon={RotateCcw}
                          onSelect={async () => {
                            const isSure = await confirm({
                              title: `¿Volver a las fechas de «${baseline.name}»?`,
                              text: "Las tareas sin terminar recuperan sus fechas de entonces. Antes se guarda una foto del plan de ahora.",
                              action: "Volver a esas fechas",
                              isSafe: true,
                            });
                            if (isSure) restore.mutate(baseline);
                          }}
                        >
                          Volver a estas fechas
                        </MenuItem>
                        <MenuDivider />
                        <MenuItem
                          danger
                          icon={Trash2}
                          onSelect={async () => {
                            const isSure = await confirm({
                              title: `¿Borrar «${baseline.name}»?`,
                              text: baseline.is_reference
                                ? "Es la de referencia: el proyecto dejará de medirse contra ella."
                                : undefined,
                              action: "Borrar",
                            });
                            if (isSure) remove.mutate(baseline);
                          }}
                        >
                          Borrar
                        </MenuItem>
                      </Menu>
                    )}
                  </li>
                ))}
              </ul>
            ) : (
              <Empty title="Todavía no hay ninguna" compact>
                Guarda el plan cuando se apruebe: es la única forma de saber después cuánto se ha movido.
              </Empty>
            )}
          </>
        )}
      </Loaded>
      {renaming && (
        <FormDialog
          title="Cambiar el nombre"
          submit="Guardar"
          width="26rem"
          onClose={() => setRenaming(null)}
          onSubmit={async (values) => {
            await api.patch("/projects/{project_id}/baselines/{baseline_id}", {
              path: { ...path, baseline_id: renaming.id },
              body: { name: values.required("name") },
            });
            await baselines.refetch();
          }}
        >
          <TextField
            name="name"
            label="Nombre"
            required
            maxLength={120}
            defaultValue={renaming.name}
            missing="Ponle un nombre."
          />
        </FormDialog>
      )}
    </>
  );
}

function Comparison({ project, baseline }: { project: ProjectOut; baseline: BaselineOut }) {
  const comparison = useQuery(q.comparison(project.id, baseline.id));
  return (
    <Loaded query={comparison} bones={<Bones rows={8} />}>
      {(data) => (
        <div className="grid gap-5">
          <ul className="grid gap-1.5">
            {data.summary.map((line, index) => (
              <li key={line} className={index === 0 ? "text-md" : "text-ink-2"}>
                {line}
              </li>
            ))}
          </ul>
          {data.changes.length > 0 && <Changes data={data} />}
          {data.unchanged > 0 && (
            <p className="text-ink-2">{plural(data.unchanged, "tarea sigue", "tareas siguen")} igual.</p>
          )}
        </div>
      )}
    </Loaded>
  );
}

function Changes({ data }: { data: ComparisonOut }) {
  const now = data.projected_end ?? today();
  const date = (iso: string | null | undefined) => (iso ? nearDate(iso, now) : "—");
  return (
    <div className="scroll-x">
      <table className="table">
        <thead>
          <tr>
            <th scope="col">Tarea</th>
            <th scope="col">Fechas</th>
            <th scope="col" className="num">
              Horas
            </th>
            <th scope="col" className="max-sm:hidden">
              Responsable
            </th>
          </tr>
        </thead>
        <tbody>
          {data.changes.map((change) => {
            const { before, after } = change;
            return (
              <tr key={change.key}>
                <td>
                  <span className="flex flex-wrap items-center gap-x-2">
                    <Was change={change} kind="title" before={before?.title} after={change.title} />
                    {!before && <Tag tone="accent">Nueva</Tag>}
                    {!after && <Tag tone="serious">Quitada</Tag>}
                  </span>
                </td>
                <td className="whitespace-nowrap">
                  <Was
                    change={change}
                    kind="dates"
                    before={
                      before &&
                      (change.milestone ? date(before.end) : `${date(before.start)} – ${date(before.end)}`)
                    }
                    after={
                      after &&
                      (change.milestone ? date(after.end) : `${date(after.start)} – ${date(after.end)}`)
                    }
                  />
                  {change.days ? (
                    <span className={change.days > 0 ? "text-danger" : "text-ink-2"}>
                      {" "}
                      {signed(change.days, "days")}
                    </span>
                  ) : null}
                </td>
                <td className="num">
                  <Was
                    change={change}
                    kind="hours"
                    before={before && hours(before.hours)}
                    after={after && hours(after.hours)}
                  />
                </td>
                <td className="max-sm:hidden">
                  <Was
                    change={change}
                    kind="owner"
                    before={before && (before.owner ?? "Sin asignar")}
                    after={after && (after.owner ?? "Sin asignar")}
                  />
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

const hours = (value: number | null) => (value === null ? "—" : quantity(value, "hours"));

/** El valor de antes tachado junto al de ahora; si no ha cambiado, solo el que hay. */
function Was({
  change,
  kind,
  before,
  after,
}: {
  change: TaskChangeOut;
  kind: TaskChangeOut["kinds"][number];
  before: ReactNode;
  after: ReactNode;
}) {
  const isGone = !change.after;
  if (isGone) return <s className="text-ink-2">{before}</s>;
  if (!change.before || !change.kinds.includes(kind)) return <span>{after}</span>;
  return (
    <>
      <s className="text-ink-2">
        <span className="sr-only">Antes: </span>
        {before}
      </s>{" "}
      <span className="font-[560]">
        <span className="sr-only">Ahora: </span>
        {after}
      </span>
    </>
  );
}
