import { useQuery } from "@tanstack/react-query";
import { FileUp, Plus } from "lucide-react";
import { useMemo, useState } from "react";
import { q } from "@/api/queries";
import type { BudgetOut, ChartData, FinanceOut, ProjectOut } from "@/api/schema";
import { ChartFigure } from "@/charts/figure";
import { dayMonth, monthYear, quantity, shortDate } from "@/lib/format";
import { ImportDialog } from "@/project/import";
import { useProject } from "@/project/use";
import { Button } from "@/ui/button";
import { KpiStrip } from "@/ui/kpi";
import { Bones, Empty, Loaded, Section } from "@/ui/page";
import { type Column, DataTable } from "@/ui/table";
import { BudgetDialog } from "./line";

const KPIS = ["cpi", "spi", "eac_variance", "burn", "tcpi"];

export function Component() {
  const project = useProject();
  const finance = useQuery(q.finance(project.id));
  const budget = useQuery(q.budget(project.id));
  const [editing, setEditing] = useState<BudgetOut | "new" | null>(null);
  const [importing, setImporting] = useState(false);
  const add = project.can_edit && (
    <Button icon={Plus} onClick={() => setEditing("new")}>
      Añadir partida
    </Button>
  );
  return (
    <>
      <Loaded query={finance} bones={<Bones rows={10} />}>
        {(data) =>
          data ? (
            <Report project={project} data={data} />
          ) : budget.data?.length ? (
            <Empty title="Faltan datos para calcular el coste" compact>
              Con el importe previsto de cada partida y las fechas de las tareas se calcula cuánto debería
              haberse gastado y cuánto costará al terminar.
            </Empty>
          ) : (
            <Empty
              title="Este proyecto no tiene presupuesto"
              action={
                project.can_edit && (
                  <>
                    <Button variant="primary" icon={Plus} onClick={() => setEditing("new")}>
                      Añadir una partida
                    </Button>
                    <Button icon={FileUp} onClick={() => setImporting(true)}>
                      Importar de Excel
                    </Button>
                  </>
                )
              }
            >
              Con lo previsto y lo gastado por partida se ve si el dinero va al mismo ritmo que el trabajo y
              cuánto costará al terminar.
            </Empty>
          )
        }
      </Loaded>
      {/* Detrás del informe: si se adelantara, saltaría hacia abajo cuando él llegase. */}
      {!finance.isPending && Boolean(budget.data?.length) && (
        <Section title="Partidas" actions={add} className="mt-12">
          <Lines project={project} rows={budget.data ?? []} onOpen={setEditing} />
        </Section>
      )}
      {editing && (
        <BudgetDialog
          project={project}
          line={editing === "new" ? null : editing}
          lines={budget.data ?? []}
          onClose={() => setEditing(null)}
        />
      )}
      {importing && <ImportDialog project_id={project.id} onClose={() => setImporting(false)} />}
    </>
  );
}

function Report({ project, data }: { project: ProjectOut; data: FinanceOut }) {
  const kpis = useQuery(q.kpiValues(project.id));
  const shown = kpis.data && KPIS.flatMap((key) => kpis.data.find((kpi) => kpi.key === key) ?? []);
  const amount = (value: number | null) => quantity(value, data.unit, data.currency);
  const over = data.eac === null ? null : data.eac - data.bac;
  const charts = useMemo(() => chartsOf(data), [data]);
  return (
    <div className="grid gap-10">
      <div>
        <p className="wide max-w-[46ch] text-pretty text-lg">
          {data.eac === null || over === null ? (
            <>
              Se han gastado <b className="font-[660]">{amount(data.ac)}</b> de {amount(data.bac)}.
            </>
          ) : (
            <>
              Al ritmo actual costará <b className="font-[660]">{amount(data.eac)}</b>
              {Math.abs(over) < data.bac * 0.01
                ? ", lo presupuestado."
                : `, ${amount(Math.abs(over))} ${over > 0 ? "más" : "menos"} de lo presupuestado.`}
            </>
          )}
        </p>
        <p className="mt-1.5 max-w-[75ch] text-ink-2">
          El trabajo terminado vale {amount(data.ev)} y ha costado {amount(data.ac)}; a{" "}
          {shortDate(data.as_of)} debería haberse completado por valor de {amount(data.pv)}.
          {data.progress_is_declared && " El avance es el que declara el equipo."}
        </p>
      </div>
      {!kpis.isError && shown?.length !== 0 && (
        <KpiStrip kpis={shown} count={KPIS.length} currency={project.currency} />
      )}
      {charts.curve && (
        <ChartFigure
          level={2}
          data={charts.curve}
          project_id={project.id}
          asks="¿Cómo vamos de presupuesto y de valor ganado?"
        />
      )}
      <div className="grid gap-10 lg:grid-cols-2">
        {charts.category && (
          <ChartFigure
            level={2}
            data={charts.category}
            name="Presupuesto por categoría"
            project_id={project.id}
            asks="¿En qué se está yendo el presupuesto?"
          />
        )}
        {charts.period && (
          <ChartFigure
            level={2}
            data={charts.period}
            name="Presupuesto por periodo"
            project_id={project.id}
            asks="¿Cómo va el gasto mes a mes?"
          />
        )}
      </div>
    </div>
  );
}

/** Los tres gráficos de la página, con la misma forma que los que calcula el servidor. */
function chartsOf(data: FinanceOut): Record<"curve" | "category" | "period", ChartData | null> {
  const currency = data.currency ?? undefined;
  const y = { kind: "number" as const, label: "", unit: data.unit };
  const days = [...new Set([...data.planned_curve, ...data.actual_curve].map((point) => point.date))].sort();
  const planned = new Map(data.planned_curve.map((point) => [point.date, point.planned ?? null]));
  const actual = new Map(data.actual_curve.map((point) => [point.date, point]));
  const pair = (rows: FinanceOut["by_category"]) => [
    { key: "planned", label: "Previsto", slot: 0, values: rows.map((row) => row.planned) },
    { key: "actual", label: "Gastado", slot: 2, values: rows.map((row) => row.actual) },
  ];
  return {
    curve: days.length
      ? {
          type: "line",
          title: "Lo previsto, lo hecho y lo gastado",
          as_of: data.as_of,
          is_empty: false,
          currency,
          source: "Presupuesto y tareas del proyecto",
          row_count: days.length,
          x: { kind: "time", label: "Semana", grain: "week" },
          y,
          categories: days.map((date) => ({ key: date, label: dayMonth(date), date })),
          series: [
            { key: "pv", label: "Previsto", slot: 0, values: days.map((day) => planned.get(day) ?? null) },
            {
              key: "ev",
              label: "Hecho",
              slot: 1,
              values: days.map((day) => actual.get(day)?.earned ?? null),
            },
            {
              key: "ac",
              label: "Gastado",
              slot: 2,
              values: days.map((day) => actual.get(day)?.actual ?? null),
            },
          ],
          references: [{ axis: "y", label: "Presupuesto", value: data.bac }],
        }
      : null,
    category: data.by_category.length
      ? {
          type: "hbar",
          title: "Por categoría",
          as_of: data.as_of,
          is_empty: false,
          currency,
          source: "Presupuesto del proyecto",
          row_count: data.by_category.length,
          x: { kind: "category", label: "Categoría" },
          y,
          categories: data.by_category.map((row) => ({ key: row.category, label: row.category })),
          series: pair(data.by_category),
        }
      : null,
    period:
      data.by_period.length > 1
        ? {
            type: "bar",
            title: "Por periodo",
            as_of: data.as_of,
            is_empty: false,
            currency,
            source: "Presupuesto del proyecto",
            row_count: data.by_period.length,
            x: { kind: "category", label: "Periodo" },
            y,
            categories: data.by_period.map((row) => ({ key: row.category, label: periodName(row.category) })),
            series: pair(data.by_period),
          }
        : null,
  };
}

/** «2026-10» es octubre; cualquier otra forma de llamar a un periodo se deja como está. */
export function periodName(period: string): string {
  return /^\d{4}-\d{2}$/.test(period) ? monthYear(`${period}-01`) : period;
}

function Lines({
  project,
  rows,
  onOpen,
}: {
  project: ProjectOut;
  rows: readonly BudgetOut[];
  onOpen: (line: BudgetOut) => void;
}) {
  const hasMoney = rows.some((row) => row.planned_amount !== null || row.actual_amount !== null);
  const hasHours = rows.some((row) => row.planned_hours !== null || row.actual_hours !== null);
  const total = (key: "planned_amount" | "actual_amount" | "planned_hours" | "actual_hours") =>
    rows.reduce((sum, row) => sum + (row[key] ?? 0), 0);
  const cash = (value: number | null) =>
    value === null ? "—" : quantity(value, "currency", project.currency);
  const time = (value: number | null) => (value === null ? "—" : quantity(value, "hours"));
  const columns: Column<BudgetOut>[] = [
    {
      key: "item",
      label: "Partida",
      className: "min-w-44",
      sort: (row) => row.item,
      cell: (row) =>
        project.can_edit ? (
          <button type="button" className="row-link text-start" onClick={() => onOpen(row)}>
            {row.item}
          </button>
        ) : (
          row.item
        ),
    },
    {
      key: "category",
      label: "Categoría",
      from: "lg",
      sort: (row) => row.category,
      cell: (row) => row.category ?? "—",
    },
    {
      key: "period",
      label: "Periodo",
      from: "md",
      sort: (row) => row.period,
      cell: (row) => (row.period ? periodName(row.period) : "—"),
    },
    ...(hasMoney
      ? ([
          {
            key: "planned",
            label: "Previsto",
            isNumber: true,
            sort: (row) => row.planned_amount,
            cell: (row) => cash(row.planned_amount),
          },
          {
            key: "actual",
            label: "Gastado",
            isNumber: true,
            sort: (row) => row.actual_amount,
            cell: (row) => cash(row.actual_amount),
          },
        ] satisfies Column<BudgetOut>[])
      : []),
    ...(hasHours
      ? ([
          {
            key: "hours",
            label: "Horas previstas",
            isNumber: true,
            from: hasMoney ? "xl" : undefined,
            sort: (row) => row.planned_hours,
            cell: (row) => time(row.planned_hours),
          },
          {
            key: "spent",
            label: "Horas gastadas",
            isNumber: true,
            from: hasMoney ? "xl" : undefined,
            sort: (row) => row.actual_hours,
            cell: (row) => time(row.actual_hours),
          },
        ] as Column<BudgetOut>[])
      : []),
  ];
  return (
    <>
      <DataTable
        label="Partidas del presupuesto"
        rows={rows}
        columns={columns}
        rowKey={(row) => row.id}
        initial={{ key: "period", down: false }}
      />
      <p className="mt-3 text-end text-ink-2">
        {hasMoney && (
          <>
            Total: <b className="font-[620] text-ink">{cash(total("actual_amount"))}</b> gastados de{" "}
            {cash(total("planned_amount"))} previstos.
          </>
        )}
        {hasHours && ` ${time(total("actual_hours"))} gastadas de ${time(total("planned_hours"))} previstas.`}
      </p>
    </>
  );
}
