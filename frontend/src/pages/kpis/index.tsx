import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useState } from "react";
import { q } from "@/api/queries";
import type { KpiOut } from "@/api/schema";
import { Spark } from "@/charts/spark";
import { cx } from "@/lib/cx";
import { fold, quantity } from "@/lib/format";
import { HEALTH } from "@/lib/labels";
import { useParam } from "@/lib/params";
import { projectOption, useProjects } from "@/project/picker";
import { useMe } from "@/session";
import { Button } from "@/ui/button";
import { FilterSelect, SearchBox, Segmented } from "@/ui/form";
import { StatusIcon } from "@/ui/icons";
import { kpiText } from "@/ui/kpi";
import { Empty, Headline, Loaded, PageHeader } from "@/ui/page";
import { Delta, Tag } from "@/ui/status";
import { KpiDialog } from "./editor";
import { KpiSheet } from "./sheet";

const needsCare = (kpi: KpiOut) => kpi.status === "RED" || kpi.status === "ORANGE" || kpi.status === "YELLOW";

export function Component() {
  const me = useMe();
  const [project_id, setProject] = useParam("project");
  const [show, setShow] = useParam("show");
  const [opened, setOpened] = useParam("kpi");
  const [text, setText] = useState("");
  const [adds, setAdds] = useState(false);
  const projects = useProjects(project_id);
  const values = useQuery(q.kpiValues(project_id || undefined));
  const project = projects.find((one) => one.id === project_id);
  const currency = project?.currency ?? me.workspace.currency;
  const open = values.data?.find((kpi) => kpi.key === opened);

  return (
    <>
      <PageHeader
        title="KPI"
        meta={<Headline>{values.data && summary(values.data, project?.name)}</Headline>}
        actions={
          <>
            <FilterSelect
              label="Toda la cartera"
              value={project_id}
              onChange={setProject}
              options={projects.map(projectOption)}
            />
            {me.can_write && (
              <Button variant="primary" icon={Plus} onClick={() => setAdds(true)}>
                Nuevo KPI
              </Button>
            )}
          </>
        }
      />
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <Segmented
          label="Qué indicadores se ven"
          value={show === "care" || show === "own" ? show : "all"}
          onChange={(next) => setShow(next === "all" ? null : next)}
          options={[
            { value: "all", label: "Todos" },
            { value: "care", label: "Con desvío" },
            { value: "own", label: "Propios" },
          ]}
        />
        <SearchBox label="Buscar un KPI" value={text} onChange={setText} className="w-60 max-w-full" />
      </div>
      <Loaded query={values}>
        {(kpis) => {
          const wanted = fold(text);
          const shown = kpis.filter(
            (kpi) =>
              (show !== "care" || needsCare(kpi)) &&
              (show !== "own" || kpi.is_custom) &&
              fold(`${kpi.name} ${kpi.key} ${kpi.description}`).includes(wanted),
          );
          if (!shown.length) {
            return (
              <Empty
                title={
                  text
                    ? "Ningún KPI coincide"
                    : show === "own"
                      ? "Todavía no hay KPI propios"
                      : "Ningún KPI se ha desviado"
                }
                action={
                  show === "own" && me.can_write && <Button onClick={() => setAdds(true)}>Crear uno</Button>
                }
              >
                {show === "own" && !text
                  ? "Escribe una fórmula con los datos de los proyectos o cuéntale a la IA qué quieres medir."
                  : null}
              </Empty>
            );
          }
          return <Values kpis={shown} currency={currency} onOpen={setOpened} />;
        }}
      </Loaded>
      {open && <KpiSheet kpi={open} currency={currency} project={project} onClose={() => setOpened(null)} />}
      {adds && (
        <KpiDialog
          project_id={project_id || undefined}
          currency={currency}
          onClose={() => setAdds(false)}
          onSaved={(key) => {
            setText("");
            setOpened(key);
          }}
        />
      )}
    </>
  );
}

function summary(kpis: readonly KpiOut[], project: string | undefined): string {
  const care = kpis.filter(needsCare);
  const critical = kpis.filter((kpi) => kpi.status === "RED").length;
  const where = project ? `En ${project}` : "En el conjunto de la cartera";
  if (!care.length) return `${where}, ningún indicador se ha desviado.`;
  if (care.length === 1)
    return `${where} se ha desviado uno de los ${kpis.length} indicadores${critical ? " y está en situación crítica" : ""}.`;
  const worst = critical ? `, ${critical === 1 ? "uno" : critical} de ellos en situación crítica` : "";
  return `${where} se han desviado ${care.length} de los ${kpis.length} indicadores${worst}.`;
}

function Values({
  kpis,
  currency,
  onOpen,
}: {
  kpis: readonly KpiOut[];
  currency: string;
  onOpen: (key: string) => void;
}) {
  const categories = [...new Set(kpis.map((kpi) => kpi.category))];
  return (
    <div className="@container">
      {/* biome-ignore lint/a11y/noNoninteractiveTabindex: con el teclado también hay que poder desplazarla */}
      <section aria-label="Valores de los KPI" tabIndex={0} className="scroll-x">
        <table className="table">
          <thead>
            <tr>
              <th scope="col">KPI</th>
              <th scope="col" className="num">
                Hoy
              </th>
              <th scope="col" className="@max-md:hidden">
                En una semana
              </th>
              <th scope="col" className="num @max-2xl:hidden">
                Objetivo
              </th>
              <th scope="col">Estado</th>
              <th scope="col" className="@max-3xl:hidden">
                Evolución
              </th>
            </tr>
          </thead>
          {categories.map((category) => (
            <tbody key={category}>
              <tr>
                <th scope="rowgroup" colSpan={6} className="pt-6! font-[640] text-ink text-md">
                  {category}
                </th>
              </tr>
              {kpis
                .filter((kpi) => kpi.category === category)
                .map((kpi) => (
                  <tr key={kpi.key}>
                    <td className="wrap-anywhere min-w-40">
                      <button
                        type="button"
                        className="row-link text-start font-[560]"
                        onClick={() => onOpen(kpi.key)}
                      >
                        {kpi.name}
                      </button>
                      {kpi.is_custom && (
                        <span className="ms-2">
                          <Tag tone="outline">Propio</Tag>
                        </span>
                      )}
                    </td>
                    <td className="num font-[600]">{kpiText(kpi, currency)}</td>
                    <td className="whitespace-nowrap @max-md:hidden">
                      <Delta kpi={kpi} currency={currency} />
                    </td>
                    <td className="num text-ink-2 @max-2xl:hidden">
                      {typeof kpi.target === "number" ? quantity(kpi.target, kpi.unit, currency) : ""}
                    </td>
                    <td className="whitespace-nowrap">
                      {kpi.status && kpi.status !== "UNKNOWN" && (
                        <span className="inline-flex items-center gap-1.5">
                          <StatusIcon status={kpi.status} size={14} label={HEALTH[kpi.status]} />
                          <span className={cx("@max-md:hidden", kpi.status === "GREEN" && "text-ink-2")}>
                            {HEALTH[kpi.status]}
                          </span>
                        </span>
                      )}
                    </td>
                    <td className="@max-3xl:hidden">
                      <Spark series={kpi.series} width={96} height={24} />
                    </td>
                  </tr>
                ))}
            </tbody>
          ))}
        </table>
      </section>
    </div>
  );
}
