import { useQuery } from "@tanstack/react-query";
import { MessageSquareText, Pencil, Trash2 } from "lucide-react";
import { useState } from "react";
import { api } from "@/api/client";
import { q, useAction } from "@/api/queries";
import type { ChartSpec, KpiOut, ProjectOut } from "@/api/schema";
import { ChartFigure } from "@/charts/figure";
import { HEALTH } from "@/lib/labels";
import { askAssistant } from "@/shell/ui";
import { Button } from "@/ui/button";
import { confirm, Dialog } from "@/ui/dialog";
import { StatusIcon } from "@/ui/icons";
import { KpiOrigin, kpiText } from "@/ui/kpi";
import { Bones, Loaded } from "@/ui/page";
import { Delta } from "@/ui/status";
import { KpiDialog } from "./editor";

/** Un indicador por dentro: cómo ha ido, qué proyecto lo empuja y de dónde sale. */
export function KpiSheet({
  kpi,
  currency,
  project,
  onClose,
}: {
  kpi: KpiOut;
  currency: string;
  project: ProjectOut | undefined;
  onClose: () => void;
}) {
  const own = useQuery({ ...q.kpiCustom(), enabled: kpi.is_custom }).data?.find((one) => one.key === kpi.key);
  const [edits, setEdits] = useState(false);
  const remove = useAction((kpi_id: string) => api.delete("/kpis/custom/{kpi_id}", { path: { kpi_id } }), {
    done: "KPI borrado",
    touches: [["kpis"], ["charts"]],
    onDone: onClose,
  });
  if (edits && own) {
    return (
      <KpiDialog
        initial={own}
        project_id={project?.id}
        currency={currency}
        onClose={() => setEdits(false)}
        onSaved={() => undefined}
      />
    );
  }
  return (
    <Dialog
      sheet
      title={kpi.name}
      description={project ? project.name : "Toda la cartera"}
      onClose={onClose}
      footer={
        <>
          {own?.can_edit && (
            <Button
              icon={Trash2}
              variant="danger"
              className="me-auto"
              onClick={async () => {
                const isSure = await confirm({
                  title: `¿Borrar el KPI «${kpi.name}»?`,
                  text: "Los paneles, objetivos y rutinas que lo usan dejarán de mostrarlo.",
                  action: "Borrar",
                });
                if (isSure) remove.mutate(own.id);
              }}
            >
              Borrar
            </Button>
          )}
          <Button
            icon={MessageSquareText}
            onClick={() => {
              onClose();
              askAssistant(`¿Por qué está así «${kpi.name}» y qué puedo hacer?`, project?.id ?? null);
            }}
          >
            Preguntar al copiloto
          </Button>
          {own?.can_edit && (
            <Button icon={Pencil} onClick={() => setEdits(true)}>
              Editar
            </Button>
          )}
        </>
      }
    >
      <div className="grid gap-7">
        <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
          <p className="wide font-[640] text-2xl">{kpiText(kpi, currency)}</p>
          {kpi.status && kpi.status !== "UNKNOWN" && (
            <span className="inline-flex items-center gap-1.5">
              <StatusIcon status={kpi.status} size={15} />
              {HEALTH[kpi.status]}
            </span>
          )}
          <Delta kpi={kpi} currency={currency} />
        </div>
        <Plot
          title="Semana a semana"
          name={`${kpi.name}, semana a semana`}
          project_id={project?.id}
          onAsk={onClose}
          spec={{
            type: "line",
            dataset: "history",
            x: { field: "date" },
            measures: [{ kpi: kpi.key }],
          }}
        />
        {!project && (
          <Plot
            title="Por proyecto"
            name={`${kpi.name}, por proyecto`}
            onAsk={onClose}
            spec={{
              type: "hbar",
              dataset: "projects",
              x: { field: "project" },
              measures: [{ kpi: kpi.key }],
              // Primero lo que está peor.
              sort: kpi.direction === "up" ? "value_asc" : "value_desc",
            }}
          />
        )}
        <section>
          <h2 className="mb-2 text-base">De dónde sale</h2>
          <KpiOrigin kpi={kpi} currency={currency} isWide />
        </section>
      </div>
    </Dialog>
  );
}

function Plot({
  title,
  name,
  spec,
  project_id,
  onAsk,
}: {
  title: string;
  name: string;
  spec: ChartSpec;
  project_id?: string | undefined;
  onAsk: () => void;
}) {
  const source = { spec, project_ids: project_id ? [project_id] : [] };
  const chart = useQuery(q.chart(source));
  return (
    // Con la altura que tendrá: si no, al llegar cada gráfico bajaría de golpe lo que tiene debajo.
    <Loaded query={chart} bones={<Bones rows={7} className="h-67.5" />}>
      {(data) => (
        <ChartFigure
          data={{ ...data, subtitle: null }}
          title={title}
          name={name}
          level={2}
          project_id={project_id}
          source={source}
          onAsk={onAsk}
        />
      )}
    </Loaded>
  );
}
