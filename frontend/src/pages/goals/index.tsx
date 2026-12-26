import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { q } from "@/api/queries";
import type { GoalOut, GoalState, ResultOut } from "@/api/schema";
import { Spark } from "@/charts/spark";
import { listed, plural, quantity } from "@/lib/format";
import { HEALTH } from "@/lib/labels";
import { useParam } from "@/lib/params";
import { projectOption, useProjects } from "@/project/picker";
import { useMe } from "@/session";
import { Button } from "@/ui/button";
import { FilterSelect, Segmented } from "@/ui/form";
import { StatusIcon } from "@/ui/icons";
import { Bones, Empty, Headline, Loaded, PageHeader, Section } from "@/ui/page";
import { Progress } from "@/ui/status";
import { GoalDialog } from "./editor";
import { aimOf, scopeOf, spanOf } from "./parts";

const GROUPS: readonly [GoalState, string][] = [
  ["active", "En marcha"],
  ["ended", "Con el plazo cumplido"],
  ["upcoming", "Más adelante"],
];

/** Lo que se quiere conseguir, con resultados que se miden solos cada semana. */
export function Component() {
  const me = useMe();
  const navigate = useNavigate();
  const [project_id, setProject] = useParam("project");
  const [show, setShow] = useParam("show");
  const [adds, setAdds] = useState(false);
  const isClosed = show === "closed";
  const projects = useProjects(project_id);
  const goals = useQuery({
    ...q.goals(project_id || undefined, isClosed),
    placeholderData: keepPreviousData,
  });
  const add = me.can_write && (
    <Button variant="primary" icon={Plus} onClick={() => setAdds(true)}>
      Nuevo objetivo
    </Button>
  );
  return (
    <>
      <PageHeader
        title="Objetivos"
        meta={!isClosed && <Headline>{goals.data && summaryOf(goals.data)}</Headline>}
        actions={add}
      >
        <div className="mt-5 flex flex-wrap items-center justify-between gap-3">
          <Segmented
            label="Qué objetivos ver"
            value={isClosed ? "closed" : "open"}
            onChange={(next) => setShow(next === "closed" ? "closed" : null)}
            options={[
              { value: "open", label: "Abiertos" },
              { value: "closed", label: "Cerrados" },
            ]}
          />
          <FilterSelect
            label="Todos los proyectos"
            value={project_id}
            onChange={setProject}
            options={projects.map(projectOption)}
          />
        </div>
      </PageHeader>
      <Loaded query={goals} bones={<Bones rows={10} />}>
        {(all) => {
          const closed = all.filter((goal) => goal.state === "closed");
          if (isClosed) {
            return closed.length ? (
              <List goals={closed} />
            ) : (
              <Empty title="Ningún objetivo cerrado">
                Al cerrar un objetivo se guardan los valores que tenía ese día.
              </Empty>
            );
          }
          if (!all.length) {
            return (
              <Empty title="Todavía no hay objetivos" action={add}>
                Di qué quieres conseguir y con qué KPI se comprueba. El avance se calcula solo con los datos
                de los proyectos, y se ve si va al ritmo que hace falta.
              </Empty>
            );
          }
          return (
            <div className="grid gap-10">
              {GROUPS.map(([state, title]) => {
                const own = all.filter((goal) => goal.state === state);
                return (
                  own.length > 0 && (
                    <Section key={state} title={title}>
                      <List goals={own} />
                    </Section>
                  )
                );
              })}
            </div>
          );
        }}
      </Loaded>
      {adds && (
        <GoalDialog
          project_id={project_id || undefined}
          onClose={() => setAdds(false)}
          onSaved={(goal) => void navigate(`/goals/${goal.id}`)}
        />
      )}
    </>
  );
}

function summaryOf(goals: readonly GoalOut[]): string {
  const active = goals.filter((goal) => goal.state === "active");
  const later = goals.filter((goal) => goal.state === "upcoming").length;
  const waits = later ? ` ${plural(later, "empieza", "empiezan")} más adelante.` : "";
  if (!active.length) return `Ninguno en marcha.${waits}`;
  const late = active.filter((goal) => ["RED", "ORANGE", "YELLOW"].includes(goal.status)).length;
  const good = active.filter((goal) => goal.status === "GREEN").length;
  const parts = [
    late > 0 && plural(late, "va por detrás", "van por detrás"),
    good > 0 && plural(good, "va a tiempo", "van a tiempo"),
  ].filter((part) => part !== false);
  const start = `${active.length} en marcha`;
  return `${parts.length ? `${start}: ${listed(parts)}` : start}.${waits}`;
}

function List({ goals }: { goals: readonly GoalOut[] }) {
  return (
    <ul className="@container border-line border-t">
      {goals.map((goal) => (
        <li
          key={goal.id}
          className="grid gap-x-10 gap-y-4 border-line border-b py-5 @4xl:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]"
        >
          <About goal={goal} />
          <Results goal={goal} />
        </li>
      ))}
    </ul>
  );
}

function About({ goal }: { goal: GoalOut }) {
  return (
    <div className="flex min-w-0 gap-3">
      <span className="mt-0.5 shrink-0">
        <StatusIcon status={goal.status} size={18} label={`${HEALTH[goal.status]}:`} />
      </span>
      <div className="min-w-0">
        <h3 className="text-md leading-snug">
          <Link to={`/goals/${goal.id}`} className="hover:underline">
            {goal.name}
          </Link>
        </h3>
        <p className="mt-1 text-pretty">{goal.summary}</p>
        <p className="mt-2 text-ink-2 text-sm">
          {[scopeOf(goal), goal.owner?.name, spanOf(goal)].filter(Boolean).join(" · ")}
        </p>
      </div>
    </div>
  );
}

function Results({ goal }: { goal: GoalOut }) {
  return (
    <ul className="grid content-start">
      {goal.results.map((result) => (
        <li
          key={result.id}
          className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-5 gap-y-1.5 border-line py-2 not-first:border-t sm:grid-cols-[minmax(0,1fr)_9.5rem_6rem_4.5rem] sm:first:pt-0.5"
        >
          <span className="min-w-0 text-pretty">{result.name}</span>
          <span className="text-end sm:text-start">
            <b className="tnum font-[600]">
              {result.value === null ? "Sin valor" : quantity(result.value, result.unit, goal.currency)}
            </b>
            <span className="block text-ink-2 text-sm">{aimOf(result, goal.currency)}</span>
          </span>
          <span className="max-sm:col-span-2">{goal.state !== "upcoming" && <Bar result={result} />}</span>
          <span className="max-sm:hidden">
            <Spark series={result.series} />
          </span>
        </li>
      ))}
    </ul>
  );
}

export function Bar({ result }: { result: ResultOut }) {
  const done = result.progress === null ? "sin medir" : quantity(Math.round(result.progress), "pct");
  return (
    <Progress
      value={result.progress}
      expected={result.expected}
      label={`Avance ${done}; tocaba ${quantity(Math.round(result.expected), "pct")}`}
    />
  );
}
