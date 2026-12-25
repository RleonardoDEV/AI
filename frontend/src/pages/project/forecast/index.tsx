import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import { Link } from "react-router";
import { q } from "@/api/queries";
import type { ForecastOut, ProjectOut } from "@/api/schema";
import { ChartFigure } from "@/charts/figure";
import { chance, daysText, longDate, nearDate, number } from "@/lib/format";
import { useProject } from "@/project/use";
import { Bones, Empty, Loaded, Section } from "@/ui/page";
import { Claim } from "@/ui/status";
import { finishChart } from "./finish";
import { WhatIf } from "./whatif";

export function Component() {
  const project = useProject();
  const forecast = useQuery(q.forecast(project.id));
  return (
    <Loaded query={forecast} bones={<Bones rows={10} />}>
      {(data) =>
        data ? (
          <Forecast project={project} data={data} />
        ) : (
          <Empty title="Todavía no se puede prever la fecha de fin">
            Hacen falta tareas abiertas con fechas y una fecha comprometida para el proyecto. Con eso se
            simulan miles de finales posibles.
          </Empty>
        )
      }
    </Loaded>
  );
}

function Forecast({ project, data }: { project: ProjectOut; data: ForecastOut }) {
  const { as_of } = data;
  const chart = useMemo(
    () =>
      finishChart(
        data.histogram,
        [
          { label: `Comprometida: ${nearDate(data.committed_end, as_of)}`, date: data.committed_end },
          { label: `50 %: ${nearDate(data.p50, as_of)}`, date: data.p50 },
          { label: `80 %: ${nearDate(data.p80, as_of)}`, date: data.p80 },
        ],
        as_of,
      ),
    [data, as_of],
  );
  const late = data.delay_days_p80;
  return (
    <div className="grid gap-12">
      <div className="grid gap-8">
        <div>
          <p className="wide max-w-[46ch] text-pretty text-lg">
            Con un 80 % de confianza terminará antes del <b className="font-[660]">{longDate(data.p80)}</b>
            {late > 0 ? `, ${daysText(late)} después de lo comprometido.` : ", dentro de lo comprometido."}
          </p>
          <p className="mt-1.5 max-w-[75ch] text-ink-2">
            La mitad de los finales simulados caen antes del {longDate(data.p50)}. La probabilidad de pasarse
            más de {daysText(data.tolerance_workdays)} laborables de la fecha comprometida es{" "}
            {data.delay_probability > 99 || data.delay_probability < 1 ? "" : "del "}
            <b className="font-[600] text-ink">{chance(data.delay_probability)}</b>.
          </p>
        </div>
        <ChartFigure level={2} data={chart} project_id={project.id} />
      </div>

      <WhatIf project={project} />

      <div className="grid gap-12 lg:grid-cols-2">
        <Factors data={data} />
        {data.milestones.length > 0 && (
          <Section title="Hitos">
            <div className="scroll-x">
              <table className="table">
                <thead>
                  <tr>
                    <th scope="col">Hito</th>
                    <th scope="col" className="num">
                      Plan
                    </th>
                    <th scope="col" className="num max-sm:hidden">
                      50 %
                    </th>
                    <th scope="col" className="num">
                      80 %
                    </th>
                    <th scope="col" className="num">
                      Retraso
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {data.milestones.map((milestone) => (
                    <tr key={milestone.key}>
                      <td>
                        <Link
                          to={`/projects/${project.id}/plan?item=${encodeURIComponent(milestone.key)}`}
                          className="row-link"
                        >
                          {milestone.title}
                        </Link>
                      </td>
                      <td className="num">{nearDate(milestone.planned, as_of)}</td>
                      <td className="num max-sm:hidden">{nearDate(milestone.p50, as_of)}</td>
                      <td className="num">{nearDate(milestone.p80, as_of)}</td>
                      <td className="num">{chance(milestone.delay_probability)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Section>
        )}
      </div>

      <details className="text-ink-2">
        <summary className="w-fit hover:text-ink">Cómo se calcula</summary>
        <ul className="mt-2 max-w-[75ch] list-disc ps-5">
          {data.assumptions.map((text) => (
            <li key={text}>{text}</li>
          ))}
        </ul>
      </details>
    </div>
  );
}

/** Qué parte de la probabilidad de retraso viene de cada cosa. */
function Factors({ data }: { data: ForecastOut }) {
  const factors = [...data.factors].sort((a, b) => b.points - a.points);
  const top = Math.max(data.base_probability, ...factors.map((factor) => Math.abs(factor.points)), 1);
  return (
    <Section title="Qué empuja la fecha" actions={<Claim type="PREDICTION" />}>
      <p className="mb-3 text-ink-2">
        Si todo fuera como está escrito en el plan, la probabilidad de retraso sería{" "}
        {data.base_probability > 99 || data.base_probability < 1 ? "" : "del "}
        {chance(data.base_probability)}. Esto es lo que suma puntos:
      </p>
      <ul className="border-line border-t">
        {factors.map((factor) => (
          <li key={factor.key} className="border-line border-b py-2.5">
            <p className="flex items-baseline justify-between gap-3">
              <span className="font-[560]">{factor.label}</span>
              <span className="tnum">
                {factor.points > 0 ? "+" : ""}
                {number(factor.points, 1)} puntos
              </span>
            </p>
            <span aria-hidden="true" className="mt-1.5 mb-1 block h-1.5 rounded-full bg-sunken">
              <i
                className="block h-full rounded-full"
                style={{
                  inlineSize: `${(Math.abs(factor.points) / top) * 100}%`,
                  background: factor.points < 0 ? "var(--good)" : "var(--s1)",
                }}
              />
            </span>
            <p className="text-ink-2 text-sm">{factor.detail}</p>
          </li>
        ))}
      </ul>
    </Section>
  );
}
