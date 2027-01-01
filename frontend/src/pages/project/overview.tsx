import { useQuery } from "@tanstack/react-query";
import { CalendarSync, ChevronDown, FileUp, ListPlus } from "lucide-react";
import { type ReactNode, useState } from "react";
import { Link } from "react-router";
import { q } from "@/api/queries";
import type {
  AttentionOut,
  ChartSpec,
  DimensionOut,
  HealthOut,
  MilestoneOut,
  OverviewOut,
} from "@/api/schema";
import { ChartFigure } from "@/charts/figure";
import { Comments } from "@/comments/thread";
import { chance, dayMonth, daysText, longDate, nearDate, plural, quantity } from "@/lib/format";
import { DIMENSION, HEALTH } from "@/lib/labels";
import { ImportDialog } from "@/project/import";
import { ProjectTimeline } from "@/project/timeline";
import { useProject } from "@/project/use";
import { Button, ButtonLink } from "@/ui/button";
import { StatusIcon } from "@/ui/icons";
import { KpiStrip } from "@/ui/kpi";
import { Bones, Empty, Loaded, Section } from "@/ui/page";
import { Person, Progress, TaskDot } from "@/ui/status";

const STRIP = ["progress", "spi", "cpi", "eac", "overdue_ratio", "high_issues"];

export function Component() {
  const project = useProject();
  const overview = useQuery(q.overview(project.id));
  return (
    <Loaded query={overview} bones={<Bones rows={9} />}>
      {(data) => (data.summary.tasks_total ? <Overview data={data} /> : <NoPlan />)}
    </Loaded>
  );
}

function NoPlan() {
  const project = useProject();
  const [isImporting, setImporting] = useState(false);
  return (
    <>
      <Empty
        title="El plan está vacío"
        action={
          project.can_edit && (
            <>
              <ButtonLink to={`/projects/${project.id}/plan?new=1`} variant="primary" icon={ListPlus}>
                Añadir una tarea
              </ButtonLink>
              <Button icon={FileUp} onClick={() => setImporting(true)}>
                Importar de Excel
              </Button>
            </>
          )
        }
      >
        Con las tareas y sus fechas ya se puede calcular cuándo terminará el proyecto, qué lo retrasa y cuánto
        costará.
      </Empty>
      {isImporting && <ImportDialog project_id={project.id} onClose={() => setImporting(false)} />}
    </>
  );
}

function Overview({ data }: { data: OverviewOut }) {
  const project = useProject();
  const { summary } = data;
  const kpis = STRIP.flatMap((key) => data.kpis.filter((kpi) => kpi.key === key));
  return (
    <div className="grid gap-10">
      <div>
        <Outlook data={data} />
        <ProjectTimeline summary={summary} milestones={data.milestones} today={data.health.as_of} />
      </div>
      <KpiStrip kpis={kpis} currency={summary.currency} />
      <div className="grid gap-x-12 gap-y-10 xl:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)]">
        <Attention items={data.attention} />
        <div className="grid content-start gap-10">
          <Reasons health={data.health} />
          <Milestones items={data.milestones} today={data.health.as_of} />
        </div>
      </div>
      <Trends />
      <div className="grid gap-x-12 gap-y-10 xl:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)]">
        <Section title="Conversación">
          <Comments
            place={{ project_id: project.id, target: "project" }}
            empty="Lo que se escriba aquí lo ve todo el que tiene acceso al proyecto."
          />
        </Section>
        <Goals />
      </div>
    </div>
  );
}

/** Lo primero que se quiere saber: cuándo acaba y si llega. */
function Outlook({ data }: { data: OverviewOut }) {
  const project = useProject();
  const { summary } = data;
  const { projected_finish, target_end, slip_days, finish_p80, delay_probability, tasks_undated } = summary;
  const dates = `/projects/${project.id}/plan?open=dates`;
  let lead: ReactNode = "Faltan fechas en el plan para saber cuándo terminará.";
  if (summary.tasks_open === 0) {
    lead = "Todas las tareas del plan están terminadas.";
  } else if (projected_finish && !target_end) {
    lead = (
      <>
        Al ritmo actual terminará el <b>{longDate(projected_finish)}</b>. Sin una fecha comprometida no se
        puede decir si llega a tiempo.
      </>
    );
  } else if (projected_finish) {
    const slip = slip_days ?? 0;
    lead = (
      <>
        Al ritmo actual terminará el <b>{longDate(projected_finish)}</b>,{" "}
        {slip > 0
          ? `${daysText(slip)} después de lo comprometido.`
          : slip < 0
            ? `${daysText(-slip)} antes de lo comprometido.`
            : "justo el día comprometido."}
      </>
    );
  }
  const isOpen = summary.tasks_open > 0 && projected_finish;
  return (
    <div className="mb-5 max-w-3xl">
      <p className="text-lg [&_b]:font-[640]">{lead}</p>
      {isOpen && (
        <p className="mt-1 text-ink-2">
          {delay_probability !== null && <>Probabilidad de retraso: {chance(delay_probability)}. </>}
          {finish_p80 && <>Con un 80&nbsp;% de confianza estará antes del {longDate(finish_p80)}.</>}
        </p>
      )}
      {tasks_undated > 0 && (
        <p className="mt-1 text-ink-2">
          {isOpen
            ? `Se cuenta con que ${plural(tasks_undated, "tarea sin fechas puede", "tareas sin fechas pueden")} empezar ya.`
            : `${plural(tasks_undated, "tarea pendiente no las tiene", "tareas pendientes no las tienen")}.`}
          {isOpen && project.can_edit && (
            <>
              {" "}
              <Link to={dates} className="text-accent underline underline-offset-2">
                Proponer fechas
              </Link>
            </>
          )}
        </p>
      )}
      {tasks_undated > 0 && !isOpen && project.can_edit && (
        <ButtonLink to={dates} variant="primary" icon={CalendarSync} className="mt-3">
          Proponer fechas
        </ButtonLink>
      )}
    </div>
  );
}

const URGENCY = { critical: "RED", warning: "ORANGE", info: "YELLOW" } as const;
const PLACE: Record<string, string> = {
  task: "plan",
  risk: "register",
  register: "register",
  person: "team",
  resource: "team",
};
const SHOWN = 6;

function Attention({ items }: { items: readonly AttentionOut[] }) {
  const project = useProject();
  const [isAll, setAll] = useState(false);
  const shown = isAll ? items : items.slice(0, SHOWN);
  return (
    <Section title="Lo que pide atención" note={items.length > 0 && plural(items.length, "asunto")}>
      {items.length ? (
        <>
          <ul className="border-line border-t">
            {shown.map((item) => {
              const status = URGENCY[item.urgency as keyof typeof URGENCY] ?? "YELLOW";
              return (
                <li
                  key={`${item.kind}${item.ref_key}`}
                  className="relative grid grid-cols-[auto_minmax(0,1fr)_auto] gap-x-3 border-line border-b py-3 hover:bg-hover"
                >
                  <span className="mt-0.5">
                    <StatusIcon status={status} label={HEALTH[status]} />
                  </span>
                  <div className="min-w-0">
                    <Link
                      to={`/projects/${project.id}/${PLACE[item.ref_type] ?? "plan"}?item=${encodeURIComponent(item.ref_key)}`}
                      className="row-link font-[600]"
                    >
                      {item.title}
                    </Link>
                    <p className="text-ink-2">{item.detail}</p>
                    <p className="mt-0.5">{item.action}.</p>
                  </div>
                  {item.owner && (
                    <span className="max-w-44 max-sm:hidden">
                      <Person name={item.owner} />
                    </span>
                  )}
                </li>
              );
            })}
          </ul>
          {items.length > SHOWN && (
            <Button variant="quiet" size="sm" className="-ms-2 mt-2" onClick={() => setAll(!isAll)}>
              {isAll ? "Ver solo lo primero" : `Ver los ${items.length}`}
            </Button>
          )}
        </>
      ) : (
        <Empty title="Nada urgente" compact>
          Ni bloqueos, ni vencimientos, ni riesgos altos sin tratar.
        </Empty>
      )}
    </Section>
  );
}

/** Por qué está en ese estado: cada dimensión con sus razones y de dónde salen. */
function Reasons({ health }: { health: HealthOut }) {
  return (
    <Section title="Por qué está así" id="salud">
      <ul className="border-line border-t">
        {health.dimensions.map((item) => (
          <Dimension key={item.dimension} item={item} />
        ))}
      </ul>
    </Section>
  );
}

function Dimension({ item }: { item: DimensionOut }) {
  const [first, ...others] = item.reasons;
  const row = (
    <span className="grid flex-1 grid-cols-[auto_6.5rem_minmax(0,1fr)] items-baseline gap-x-2.5">
      <span className="translate-y-0.5">
        <StatusIcon status={item.status} size={15} label={HEALTH[item.status]} />
      </span>
      <span className="font-[560]">{DIMENSION[item.dimension]}</span>
      <span className="text-ink-2">{first?.text ?? "Sin nada que señalar"}</span>
    </span>
  );
  return (
    <li className="border-line border-b">
      {others.length ? (
        <details className="group">
          <summary className="flex items-start gap-2 py-2.5 hover:bg-hover [&::-webkit-details-marker]:hidden">
            {row}
            <ChevronDown
              size={16}
              strokeWidth={1.75}
              aria-hidden="true"
              className="mt-0.5 shrink-0 text-ink-2 transition-transform group-open:rotate-180"
            />
          </summary>
          <ul className="grid gap-1.5 pb-3 ps-[8.375rem] pe-6 text-ink-2">
            {others.map((reason) => (
              <li key={reason.text}>{reason.text}</li>
            ))}
            <li className="text-sm">
              De: {[...new Set(item.reasons.map((reason) => reason.evidence.citation))].join(" · ")}
            </li>
          </ul>
        </details>
      ) : (
        <div className="flex py-2.5 pe-6">{row}</div>
      )}
    </li>
  );
}

function Milestones({ items, today }: { items: readonly MilestoneOut[]; today: string }) {
  const project = useProject();
  if (!items.length) return null;
  return (
    <Section title="Hitos">
      <ul className="border-line border-t">
        {items.map((item) => (
          <li
            key={item.key}
            className="relative grid grid-cols-[auto_minmax(0,1fr)_auto] items-baseline gap-x-2.5 border-line border-b py-2.5 hover:bg-hover"
          >
            <span className="self-center">
              <TaskDot status={item.status} />
            </span>
            <Link to={`/projects/${project.id}/plan?item=${item.key}`} className="row-link">
              {item.title}
            </Link>
            <MilestoneDate date={item.planned ?? item.projected} today={today} />
            {item.status !== "DONE" && item.delay_probability !== null && (
              <span className="col-span-2 col-start-2 text-ink-2 text-sm">
                Probabilidad de retraso: {chance(item.delay_probability)}
                {item.p80 && `; con prudencia, el ${dayMonth(item.p80)}`}
              </span>
            )}
          </li>
        ))}
      </ul>
    </Section>
  );
}

function MilestoneDate({ date, today }: { date: string | null; today: string }) {
  return date ? <span>{nearDate(date, today)}</span> : <span className="text-ink-2">Sin fecha</span>;
}

const WORK: ChartSpec = {
  type: "line",
  dataset: "history",
  title: "Trabajo previsto y completado",
  x: { field: "date" },
  measures: [
    { field: "scheduled_work", label: "Previsto a esa fecha" },
    { field: "earned_work", label: "Completado" },
  ],
};
const DELAY: ChartSpec = {
  type: "area",
  dataset: "history",
  title: "Probabilidad de retraso",
  x: { field: "date" },
  measures: [{ field: "delay_probability" }],
};

function Trends() {
  const project = useProject();
  return (
    <Section title="Cómo ha evolucionado">
      <div className="grid gap-x-12 gap-y-8 lg:grid-cols-2">
        <Trend source={{ spec: WORK, project_ids: [project.id] }} />
        <Trend source={{ spec: DELAY, project_ids: [project.id] }} />
      </div>
    </Section>
  );
}

function Trend({ source }: { source: { spec: ChartSpec; project_ids: string[] } }) {
  return (
    <Loaded query={useQuery(q.chart(source))} bones={<div className="bone h-64" />}>
      {(data) => <ChartFigure data={data} source={source} project_id={source.project_ids[0]} />}
    </Loaded>
  );
}

function Goals() {
  const project = useProject();
  const goals = useQuery(q.goals(project.id));
  if (!goals.data?.length) return null;
  return (
    <Section title="Objetivos a los que contribuye">
      <ul className="border-line border-t">
        {goals.data.map((goal) => (
          <li key={goal.id} className="relative grid gap-1.5 border-line border-b py-3 hover:bg-hover">
            <span className="flex items-baseline justify-between gap-3">
              <Link to={`/goals/${goal.id}`} className="row-link font-[600]">
                {goal.name}
              </Link>
              <span className="tnum">{quantity(goal.progress, "pct")}</span>
            </span>
            <Progress
              value={goal.progress}
              expected={goal.expected}
              label={`Avance ${quantity(goal.progress, "pct")}, tocaría ${quantity(goal.expected, "pct")}`}
            />
          </li>
        ))}
      </ul>
    </Section>
  );
}
