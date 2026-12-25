import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CheckCheck,
  EllipsisVertical,
  MessagesSquare,
  NotebookPen,
  Pencil,
  RotateCcw,
  Trash2,
} from "lucide-react";
import { type ReactNode, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { api } from "@/api/client";
import { q, useAction } from "@/api/queries";
import type { GoalOut, ResultOut } from "@/api/schema";
import { ChartFigure } from "@/charts/figure";
import { daysBetween, today } from "@/lib/dates";
import { nearDate, quantity, shortDate } from "@/lib/format";
import { HEALTH } from "@/lib/labels";
import { unitMark } from "@/lib/units";
import { askAssistant } from "@/shell/ui";
import { Button, IconButton } from "@/ui/button";
import { confirm } from "@/ui/dialog";
import { DateField, FormDialog, NumberField } from "@/ui/form";
import { StatusIcon } from "@/ui/icons";
import { Linked } from "@/ui/linked";
import { Menu, MenuDivider, MenuItem } from "@/ui/menu";
import { Bones, Loaded, PageHeader, Section } from "@/ui/page";
import { Claim, Person, Progress } from "@/ui/status";
import { GoalDialog } from "./editor";
import { Bar } from "./index";
import { pathOf, sentenceOf, seriesOf, spanOf } from "./parts";

export function Component() {
  const { id = "" } = useParams();
  const goal = useQuery(q.goal(id));
  return (
    <Loaded query={goal} bones={<Bones rows={10} />}>
      {(data) => <Goal goal={data} />}
    </Loaded>
  );
}

const byHand = (result: ResultOut) => result.kpi === null;

function Goal({ goal }: { goal: GoalOut }) {
  const now = today();
  const [open, setOpen] = useState<"edit" | "values" | null>(null);
  const path = useMemo(() => pathOf(goal, now), [goal, now]);
  const isClosed = goal.state === "closed";
  const canNote = goal.can_edit && !isClosed && goal.state !== "upcoming" && goal.results.some(byHand);
  const project_id = goal.projects.length === 1 ? goal.projects[0]?.id : undefined;
  return (
    <>
      <PageHeader
        title={goal.name}
        meta={
          goal.description && (
            <p className="max-w-prose whitespace-pre-line">
              <Linked>{goal.description}</Linked>
            </p>
          )
        }
        actions={
          <>
            {canNote && (
              <Button icon={NotebookPen} variant="primary" onClick={() => setOpen("values")}>
                Anotar valores
              </Button>
            )}
            <GoalMenu goal={goal} project_id={project_id} onEdit={() => setOpen("edit")} />
          </>
        }
      />
      <div className="grid gap-x-12 gap-y-6 border-line border-y py-6 lg:grid-cols-[minmax(0,1fr)_22rem]">
        <div>
          <p className="wide flex max-w-[46ch] gap-3 text-pretty text-lg">
            <span className="mt-1 shrink-0">
              <StatusIcon status={goal.status} size={20} label={`${HEALTH[goal.status]}:`} />
            </span>
            {goal.summary}
          </p>
          {goal.progress !== null && (
            <div className="mt-5 max-w-lg">
              <Progress
                value={goal.progress}
                expected={isClosed ? null : goal.expected}
                label={`Avance ${percent(goal.progress)}`}
              />
              <p className="mt-2 flex flex-wrap justify-between gap-x-6 text-ink-2 text-sm">
                <span>
                  Lleva <b className="font-[600] text-ink">{percent(goal.progress)}</b>
                </span>
                {!isClosed && <span>Hoy tocaba {percent(goal.expected)}</span>}
              </p>
            </div>
          )}
        </div>
        <dl className="grid h-fit grid-cols-[auto_minmax(0,1fr)] items-baseline gap-x-6 gap-y-2.5">
          <Fact name="Responsable">
            <Person name={goal.owner?.name} />
          </Fact>
          <Fact name="Plazo">{spanOf(goal)}</Fact>
          <Fact name="Se mide en">
            {goal.is_portfolio
              ? "Toda la cartera"
              : goal.projects.map((project) => (
                  <Link
                    key={project.id}
                    to={`/projects/${project.id}`}
                    className="block w-fit underline decoration-line-2 underline-offset-3 hover:decoration-current"
                  >
                    {project.name}
                  </Link>
                ))}
            {!goal.is_portfolio && !goal.projects.length && "Sus proyectos ya no existen"}
          </Fact>
          {goal.closed_at && <Fact name="Cerrado">{shortDate(goal.closed_at.slice(0, 10))}</Fact>}
        </dl>
      </div>
      {!path.is_empty && (
        <ChartFigure
          level={2}
          data={path}
          name={goal.name}
          project_id={project_id}
          asks={questionAbout(goal)}
          className="mt-10"
        />
      )}
      <Section title="Resultados" className="mt-10">
        <ul className="grid gap-x-12 border-line border-t lg:grid-cols-2">
          {goal.results.map((result) => (
            <li key={result.id} className="min-w-0 border-line border-b py-6">
              <Result result={result} goal={goal} today={now} project_id={project_id} />
            </li>
          ))}
        </ul>
      </Section>
      {open === "edit" && <GoalDialog goal={goal} onClose={() => setOpen(null)} />}
      {open === "values" && <ValuesDialog goal={goal} onClose={() => setOpen(null)} />}
    </>
  );
}

const percent = (value: number) => quantity(Math.round(value), "pct");
const questionAbout = (goal: GoalOut) =>
  `¿Cómo va el objetivo «${goal.name}» y qué haría falta para cumplirlo?`;

function Fact({ name, children }: { name: string; children: ReactNode }) {
  return (
    <>
      <dt className="text-ink-2">{name}</dt>
      <dd className="min-w-0">{children}</dd>
    </>
  );
}

function Result({
  result,
  goal,
  today,
  project_id,
}: {
  result: ResultOut;
  goal: GoalOut;
  today: string;
  project_id: string | undefined;
}) {
  const data = useMemo(() => seriesOf(result, goal.currency, today), [result, goal.currency, today]);
  if (!data.is_empty) return <ChartFigure data={data} project_id={project_id} asks={questionAbout(goal)} />;
  return (
    <div className="grid max-w-md gap-2">
      <div className="flex items-start gap-3">
        <h3 className="min-w-0 flex-1 text-base">{result.name}</h3>
        <Claim type={result.claim} />
      </div>
      <p className="text-ink-2">{sentenceOf(result)}</p>
      {goal.state !== "upcoming" && <Bar result={result} />}
    </div>
  );
}

// ── Órdenes ──────────────────────────────────────────────────────────────

function GoalMenu({
  goal,
  project_id,
  onEdit,
}: {
  goal: GoalOut;
  project_id: string | undefined;
  onEdit: () => void;
}) {
  const client = useQueryClient();
  const navigate = useNavigate();
  const path = { goal_id: goal.id };
  const keep = (saved: GoalOut) => client.setQueryData(q.goal(goal.id).queryKey, saved);
  const close = useAction(() => api.post("/goals/{goal_id}/close", { path }), {
    done: "Objetivo cerrado con los valores de hoy",
    onDone: keep,
    touches: [["goals"]],
  });
  const reopen = useAction(() => api.post("/goals/{goal_id}/reopen", { path }), {
    done: "Objetivo abierto otra vez",
    onDone: keep,
    touches: [["goals"]],
  });
  const remove = useAction(() => api.delete("/goals/{goal_id}", { path }), {
    done: "Objetivo borrado",
    onDone: () => navigate("/goals"),
    touches: [["goals", { project_id: undefined, closed: false }]],
  });

  async function askToRemove() {
    const accepted = await confirm({
      title: `¿Borrar «${goal.name}»?`,
      text: (
        <p>
          Se pierden también los valores anotados. Si ya no hace falta seguirlo, cerrarlo conserva cómo
          terminó.
        </p>
      ),
      action: "Borrar",
    });
    if (accepted) remove.mutate();
  }

  return (
    <Menu
      align="end"
      trigger={<IconButton icon={EllipsisVertical} label="Opciones del objetivo" hint="Opciones" />}
    >
      <MenuItem icon={MessagesSquare} onSelect={() => askAssistant(questionAbout(goal), project_id ?? null)}>
        Preguntar al copiloto
      </MenuItem>
      {goal.can_edit && (
        <>
          <MenuDivider />
          {goal.state === "closed" ? (
            <MenuItem icon={RotateCcw} onSelect={() => reopen.mutate()}>
              Volver a abrir
            </MenuItem>
          ) : (
            <>
              <MenuItem icon={Pencil} onSelect={onEdit}>
                Editar…
              </MenuItem>
              {goal.state !== "upcoming" && (
                <MenuItem icon={CheckCheck} onSelect={() => close.mutate()}>
                  Cerrar con los valores de hoy
                </MenuItem>
              )}
            </>
          )}
          <MenuDivider />
          <MenuItem icon={Trash2} danger onSelect={() => void askToRemove()}>
            Borrar…
          </MenuItem>
        </>
      )}
    </Menu>
  );
}

/** Los resultados que no salen de un KPI los anota quien los conoce. */
function ValuesDialog({ goal, onClose }: { goal: GoalOut; onClose: () => void }) {
  const client = useQueryClient();
  const now = today();
  // Con el plazo cumplido se anota el valor que tenía al acabar.
  const latest = daysBetween(now, goal.ends_on) < 0 ? goal.ends_on : now;
  const results = goal.results.filter(byHand);
  const save = useAction(
    (body: { on: string; values: { id: string; value: number }[] }) =>
      api.post("/goals/{goal_id}/check-in", { path: { goal_id: goal.id }, body }),
    {
      done: "Valores anotados",
      onDone: (saved) => client.setQueryData(q.goal(goal.id).queryKey, saved),
      touches: [["goals"]],
    },
  );
  return (
    <FormDialog
      title="Anotar valores"
      description="Los que salen de un KPI se miden solos."
      submit="Anotar"
      width="28rem"
      startsInField
      onClose={onClose}
      check={(values) =>
        results.some((result) => values.number(result.id) !== null)
          ? null
          : { [results[0]?.id ?? ""]: "Escribe al menos un valor." }
      }
      onSubmit={(values) =>
        save.mutateAsync({
          on: values.required("on"),
          values: results.flatMap(({ id }) => {
            const value = values.number(id);
            return value === null ? [] : [{ id, value }];
          }),
        })
      }
    >
      <div className="grid gap-4">
        {results.map((result) => (
          <NumberField
            key={result.id}
            name={result.id}
            label={result.name}
            suffix={unitMark(result.unit, goal.currency)}
            hint={lastOf(result, goal.currency, now)}
          />
        ))}
        <DateField
          label="Medido el"
          name="on"
          required
          defaultValue={latest}
          min={goal.starts_on}
          max={latest}
          missing="Elige el día."
        />
      </div>
    </FormDialog>
  );
}

function lastOf(result: ResultOut, currency: string, now: string): string {
  const aim = `El objetivo es ${quantity(result.target, result.unit, currency)}.`;
  const last = result.series.at(-1);
  return last
    ? `Último valor: ${quantity(last.value, result.unit, currency)}, ${nearDate(last.on, now)}. ${aim}`
    : aim;
}
