import { useQuery } from "@tanstack/react-query";
import { FileText, Plus } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { q } from "@/api/queries";
import type { AlertOut, PortfolioOut, ProjectSummaryOut } from "@/api/schema";
import {
  chance,
  compact,
  fold,
  longDate,
  nearDate,
  number,
  plural,
  quantity,
  relativeDay,
  weekday,
} from "@/lib/format";
import { DIMENSION, DIMENSIONS, HEALTH, HEALTH_ORDER } from "@/lib/labels";
import { useMe } from "@/session";
import { Button, ButtonLink } from "@/ui/button";
import { FilterSelect, SearchBox, Segmented } from "@/ui/form";
import { StatusIcon } from "@/ui/icons";
import { KpiStrip } from "@/ui/kpi";
import { Menu, MenuItem } from "@/ui/menu";
import { Bones, Empty, Loaded, PageHeader, Section } from "@/ui/page";
import { Person, Progress } from "@/ui/status";
import { type Column, DataTable } from "@/ui/table";
import { Horizon } from "./horizon";
import { NewProject } from "./new";

const STRIP = [
  "delay_probability",
  "progress_gap",
  "on_time_delivery",
  "eac",
  "overdue_ratio",
  "high_issues",
];

export function Component() {
  const portfolio = useQuery(q.portfolio());
  return (
    <Loaded query={portfolio} bones={<Bones rows={9} />}>
      {(data) => <Portfolio data={data} />}
    </Loaded>
  );
}

function Portfolio({ data }: { data: PortfolioOut }) {
  const me = useMe();
  const [params, setParams] = useSearchParams();
  const kind = params.get("new");
  const closeNew = () =>
    setParams(
      (current) => {
        current.delete("new");
        return current;
      },
      { replace: true, preventScrollReset: true },
    );
  const kpis = STRIP.flatMap((key) => data.kpis.filter((kpi) => kpi.key === key));
  return (
    <>
      <PageHeader
        title="Cartera"
        meta={<Summary data={data} />}
        actions={
          <>
            {me.can_write && data.projects.length > 0 && (
              <ButtonLink to="/reports?new=portfolio" icon={FileText}>
                Informe de cartera
              </ButtonLink>
            )}
            {me.can_write && (
              <Menu
                align="end"
                trigger={
                  <Button variant="primary" icon={Plus}>
                    Nuevo proyecto
                  </Button>
                }
              >
                <MenuItem to="/?new=blank">Desde cero</MenuItem>
                <MenuItem to="/?new=describe">A partir de una descripción</MenuItem>
                <MenuItem to="/?new=excel">Importar de Excel</MenuItem>
              </Menu>
            )}
          </>
        }
      />
      {data.projects.length === 0 ? (
        <Empty
          title="Todavía no hay proyectos"
          action={me.can_write && <ButtonLink to="/?new=blank">Crear el primero</ButtonLink>}
        >
          {me.can_write
            ? "Empieza desde cero, describe el proyecto con tus palabras o trae el plan que ya tienes en Excel."
            : "Cuando te den acceso a un proyecto aparecerá aquí."}
        </Empty>
      ) : (
        <div className="grid gap-10">
          <Projects data={data} />
          <KpiStrip kpis={kpis} currency={data.currency} />
          <div className="grid gap-x-12 gap-y-10 xl:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)]">
            <Alerts />
            <Milestones data={data} />
          </div>
        </div>
      )}
      {kind && me.can_write && <NewProject key={kind} kind={kind} onClose={closeNew} />}
    </>
  );
}

function Summary({ data }: { data: PortfolioOut }) {
  return (
    <p className="flex flex-wrap items-center gap-x-4 gap-y-1">
      <span className="first-letter:uppercase">
        {weekday(data.as_of)}, {longDate(data.as_of)}
      </span>
      {HEALTH_ORDER.map((status) => {
        const count = data.health_counts[status] ?? 0;
        if (!count) return null;
        return (
          <span key={status} className="inline-flex items-center gap-1.5">
            <StatusIcon status={status} size={14} />
            {count} {HEALTH[status].toLowerCase()}
          </span>
        );
      })}
    </p>
  );
}

type View = "horizon" | "table" | "health";

function Projects({ data }: { data: PortfolioOut }) {
  const [params, setParams] = useSearchParams();
  const view = (params.get("view") as View | null) ?? "horizon";
  const [text, setText] = useState("");
  const [person, setPerson] = useState("");
  const people = [
    ...new Set(data.projects.map((item) => item.manager).filter((name) => name !== null)),
  ].sort();

  const shown = useMemo(() => {
    const wanted = fold(text.trim());
    return data.projects
      .filter((item) => !person || item.manager === person)
      .filter((item) =>
        fold(`${item.name} ${item.code} ${item.client ?? ""} ${item.category ?? ""}`).includes(wanted),
      )
      .sort(
        (a, b) =>
          HEALTH_ORDER.indexOf(a.health) - HEALTH_ORDER.indexOf(b.health) ||
          (b.delay_probability ?? -1) - (a.delay_probability ?? -1),
      );
  }, [data.projects, text, person]);

  function show(next: View) {
    const changed = new URLSearchParams(params);
    if (next === "horizon") changed.delete("view");
    else changed.set("view", next);
    setParams(changed, { replace: true, preventScrollReset: true });
  }

  return (
    <section aria-label="Estado de los proyectos">
      <div className="mb-4 flex flex-wrap items-center gap-2.5">
        <Segmented
          label="Cómo ver los proyectos"
          value={view}
          onChange={show}
          options={[
            { value: "horizon", label: "Horizonte" },
            { value: "table", label: "Tabla" },
            { value: "health", label: "Salud" },
          ]}
        />
        <div className="ms-auto flex flex-wrap items-center gap-2.5 max-sm:w-full">
          <SearchBox value={text} onChange={setText} label="Buscar proyecto" className="w-52 max-sm:flex-1" />
          {people.length > 1 && (
            <FilterSelect
              label="Responsable"
              value={person}
              onChange={setPerson}
              options={people.map((name) => ({ value: name, label: name }))}
            />
          )}
        </div>
      </div>
      {!shown.length ? (
        <Empty title="Ningún proyecto coincide" compact>
          Prueba con otras palabras o quita el filtro.
        </Empty>
      ) : view === "horizon" ? (
        <Horizon projects={shown} today={data.as_of} />
      ) : view === "table" ? (
        <Figures projects={shown} today={data.as_of} />
      ) : (
        <HealthMatrix projects={shown} />
      )}
    </section>
  );
}

const NAME: Column<ProjectSummaryOut> = {
  key: "name",
  label: "Proyecto",
  className: "wrap-anywhere min-w-36",
  cell: (row) => <ProjectName project={row} />,
  sort: (row) => row.name,
};

function ProjectName({ project }: { project: ProjectSummaryOut }) {
  return (
    <span className="flex items-center gap-2.5">
      <StatusIcon status={project.health} label={HEALTH[project.health]} />
      <Link to={`/projects/${project.id}`} className="row-link font-[600]">
        {project.name}
      </Link>
    </span>
  );
}

function Figures({ projects, today }: { projects: readonly ProjectSummaryOut[]; today: string }) {
  const columns: Column<ProjectSummaryOut>[] = [
    NAME,
    {
      key: "manager",
      label: "Responsable",
      className: "max-w-44",
      cell: (row) => <Person name={row.manager} />,
      sort: (row) => row.manager,
      from: "lg",
    },
    {
      key: "progress",
      label: "Avance",
      sort: (row) => row.progress_pct,
      className: "w-34",
      cell: (row) => (
        <span className="grid grid-cols-[1fr_2.75rem] items-center gap-2">
          <Progress
            value={row.progress_pct}
            expected={row.planned_progress_pct}
            label={`Avance ${quantity(row.progress_pct, "pct")}, previsto ${quantity(row.planned_progress_pct, "pct")}`}
          />
          <span className="tnum text-end">
            {row.progress_pct === null ? "—" : `${number(row.progress_pct)} %`}
          </span>
        </span>
      ),
    },
    {
      key: "target",
      label: "Comprometido",
      isNumber: true,
      from: "md",
      cell: (row) => (row.target_end ? nearDate(row.target_end, today) : "—"),
      sort: (row) => row.target_end,
    },
    {
      key: "p80",
      label: "Previsto (80 %)",
      isNumber: true,
      from: "sm",
      cell: (row) => (row.finish_p80 ? nearDate(row.finish_p80, today) : "—"),
      sort: (row) => row.finish_p80,
    },
    {
      key: "delay",
      label: "Retraso",
      isNumber: true,
      cell: (row) => (row.delay_probability === null ? "—" : chance(row.delay_probability)),
      sort: (row) => row.delay_probability,
    },
    {
      key: "spi",
      label: "SPI",
      isNumber: true,
      from: "lg",
      cell: (row) => (row.spi === null ? "—" : number(row.spi, 2)),
      sort: (row) => row.spi,
    },
    {
      key: "cpi",
      label: "CPI",
      isNumber: true,
      from: "lg",
      cell: (row) => (row.cpi === null ? "—" : number(row.cpi, 2)),
      sort: (row) => row.cpi,
    },
    {
      key: "eac",
      label: "Coste al cierre",
      isNumber: true,
      from: "xl",
      cell: (row) => (row.eac === null ? "—" : compact(row.eac, "currency", row.currency)),
      sort: (row) => row.eac,
    },
    {
      key: "overdue",
      label: "Vencidas",
      isNumber: true,
      from: "md",
      cell: (row) => row.tasks_overdue || "—",
      sort: (row) => row.tasks_overdue,
    },
    {
      key: "alerts",
      label: "Alertas",
      isNumber: true,
      from: "md",
      cell: (row) => row.open_alerts || "—",
      sort: (row) => row.open_alerts,
    },
  ];
  return <DataTable label="Proyectos" rows={projects} columns={columns} rowKey={(row) => row.id} />;
}

/** Qué falla en cada proyecto, y cómo ha llegado hasta aquí. */
function HealthMatrix({ projects }: { projects: readonly ProjectSummaryOut[] }) {
  const columns: Column<ProjectSummaryOut>[] = [
    NAME,
    {
      key: "history",
      label: "Últimas semanas",
      from: "lg",
      cell: (row) => (
        <span className="flex gap-1">
          {row.health_history.map((status, index) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: cada hueco es una semana, siempre en su sitio
            <StatusIcon key={index} status={status} size={12} label={HEALTH[status]} />
          ))}
        </span>
      ),
    },
    ...DIMENSIONS.map(
      (dimension): Column<ProjectSummaryOut> => ({
        key: dimension,
        label: DIMENSION[dimension],
        className: "text-center [&_button]:mx-auto",
        sort: (row) => HEALTH_ORDER.indexOf(row.dimensions[dimension] ?? "UNKNOWN"),
        cell: (row) => {
          const status = row.dimensions[dimension] ?? "UNKNOWN";
          return (
            <span className="inline-block align-middle">
              <StatusIcon status={status} size={18} label={HEALTH[status]} />
            </span>
          );
        },
      }),
    ),
  ];
  return <DataTable label="Salud por dimensión" rows={projects} columns={columns} rowKey={(row) => row.id} />;
}

const WEIGHT = { CRITICAL: 0, WARNING: 1, INFO: 2 } as Record<string, number>;
export const SEVERITY = { CRITICAL: "RED", WARNING: "ORANGE", INFO: "YELLOW" } as const;

function Alerts() {
  const alerts = useQuery(q.alerts());
  const open = [...(alerts.data ?? [])]
    .filter((alert) => alert.status === "ACTIVE")
    .sort((a, b) => (WEIGHT[a.severity] ?? 3) - (WEIGHT[b.severity] ?? 3));
  return (
    <Section
      title="Lo que pide atención"
      actions={
        open.length > 0 && (
          <ButtonLink to="/alerts" variant="quiet" size="sm">
            {open.length > 5 ? `Ver las ${open.length} alertas` : "Ver las alertas"}
          </ButtonLink>
        )
      }
    >
      <Loaded query={alerts} bones={<Bones rows={5} />}>
        {() =>
          open.length ? (
            <ul className="border-line border-t">
              {open.slice(0, 5).map((alert) => (
                <AlertRow key={alert.id} alert={alert} />
              ))}
            </ul>
          ) : (
            <Empty title="Nada nuevo que vigilar" compact>
              Cuando un indicador empeore varias semanas seguidas aparecerá aquí.
            </Empty>
          )
        }
      </Loaded>
    </Section>
  );
}

function AlertRow({ alert }: { alert: AlertOut }) {
  const status = SEVERITY[alert.severity as keyof typeof SEVERITY] ?? "YELLOW";
  return (
    <li className="relative flex items-start gap-3 border-line border-b py-3 hover:bg-hover">
      <span className="mt-0.5">
        <StatusIcon status={status} label={HEALTH[status]} />
      </span>
      <div className="min-w-0 flex-1">
        <Link to={`/alerts?project=${alert.project_id}`} className="row-link font-[600]">
          {alert.title}
        </Link>
        <p className="line-clamp-2 text-ink-2">{alert.message}</p>
      </div>
      <span className="shrink-0 text-ink-2 text-sm max-sm:hidden">{alert.project_name}</span>
    </li>
  );
}

function Milestones({ data }: { data: PortfolioOut }) {
  const next = data.projects
    .flatMap((project) => (project.next_milestone ? [{ project, milestone: project.next_milestone }] : []))
    .sort((a, b) => a.milestone.planned.localeCompare(b.milestone.planned))
    .slice(0, 6);
  return (
    <Section title="Próximos hitos" note="con su probabilidad de llegar tarde">
      <ul className="border-line border-t">
        {next.map(({ project, milestone }) => (
          <li
            key={project.id}
            className="relative grid grid-cols-[5.25rem_minmax(0,1fr)_auto] gap-x-3 border-line border-b py-2.5 hover:bg-hover"
          >
            <span>
              <span className="block font-[600]">{nearDate(milestone.planned, data.as_of)}</span>
              <span className="block text-ink-2 text-sm">{relativeDay(milestone.planned, data.as_of)}</span>
            </span>
            <span className="min-w-0">
              <Link to={`/projects/${project.id}`} className="row-link block truncate">
                {milestone.title}
              </Link>
              <span className="block truncate text-ink-2 text-sm">{project.name}</span>
            </span>
            <span className="self-center whitespace-nowrap">{chance(milestone.delay_probability)}</span>
          </li>
        ))}
      </ul>
      {!next.length && <p className="py-3 text-ink-2">{plural(0, "hito")} por delante.</p>}
    </Section>
  );
}
