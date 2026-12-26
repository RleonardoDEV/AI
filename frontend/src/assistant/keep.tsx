import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router";
import { api } from "@/api/client";
import { q, useAction } from "@/api/queries";
import type { ChartItemOut, ChartSpec } from "@/api/schema";
import { newId } from "@/lib/id";
import { useProjects } from "@/project/picker";
import { FormDialog, SelectField, TextField } from "@/ui/form";
import { toast } from "@/ui/toast";

const NEW = "new";

/** Lleva un gráfico de una respuesta a un panel o a un informe. */
export function KeepChart({
  item,
  where,
  onClose,
}: {
  item: ChartItemOut;
  where: "dashboard" | "report";
  onClose: () => void;
}) {
  const navigate = useNavigate();
  const [target, setTarget] = useState("");
  const dashboards = useQuery({ ...q.dashboards(), enabled: where === "dashboard" }).data ?? [];
  const reports = useQuery({ ...q.reports(), enabled: where === "report" }).data ?? [];
  const [only, ...others] = item.project_ids;
  const projects = useProjects(only);
  const project = others.length ? undefined : projects.find((one) => one.id === only);
  const title = item.data.title;

  const keep = useAction(
    async (name: string | null): Promise<string> => {
      if (where === "report") {
        const { version } = await api.get("/reports/{report_id}", { path: { report_id: target } });
        await api.post("/reports/{report_id}/blocks", {
          path: { report_id: target },
          body: { version, recipe: { kind: "chart", spec: { ...item.spec, title }, width: "full" } },
        });
        return `/reports/${target}`;
      }
      const width = item.spec.type === "stat" ? 1 : 2;
      const widget = {
        id: newId(),
        kind: "chart" as const,
        width,
        title,
        spec: about(item.spec, project?.name),
      };
      if (target === NEW) {
        const made = await api.post("/dashboards", { body: { name: name ?? "Panel", widgets: [widget] } });
        return `/dashboards/${made.id}`;
      }
      const path = { dashboard_id: target };
      const old = await api.get("/dashboards/{dashboard_id}", { path });
      await api.put("/dashboards/{dashboard_id}", {
        path,
        body: {
          name: old.name,
          description: old.description,
          is_shared: old.is_shared,
          version: old.version,
          widgets: [...old.widgets, widget],
        },
      });
      return `/dashboards/${target}`;
    },
    {
      touches: [[where === "report" ? "reports" : "dashboards"]],
      onDone: (to) => {
        toast(where === "report" ? "Gráfico añadido al informe" : "Gráfico añadido al panel", {
          link: { label: "Abrir", to },
        });
        onClose();
      },
    },
  );

  const options =
    where === "report"
      ? reports
          .filter((one) => one.can_edit && one.status === "DRAFT")
          .map((one) => ({ value: one.id, label: one.title }))
      : [
          ...dashboards.filter((one) => one.can_edit).map((one) => ({ value: one.id, label: one.name })),
          { value: NEW, label: "Un panel nuevo" },
        ];
  if (where === "report" && !options.length) {
    return (
      <FormDialog
        title="No hay ningún borrador"
        description="Crea antes un informe y añade después el gráfico."
        submit="Crear un informe"
        onClose={onClose}
        onSubmit={() => navigate("/reports?new=1")}
      >
        {null}
      </FormDialog>
    );
  }
  return (
    <FormDialog
      title={where === "report" ? "Añadir a un informe" : "Añadir a un panel"}
      description={title}
      submit="Añadir"
      onClose={onClose}
      onSubmit={(values) => keep.mutateAsync(values.text("name"))}
    >
      <SelectField
        name="target"
        label={where === "report" ? "Informe" : "Panel"}
        required
        empty="Elige uno"
        value={target}
        onChange={(event) => setTarget(event.target.value)}
        options={options}
      />
      {target === NEW && <TextField name="name" label="Nombre del panel" required maxLength={120} />}
    </FormDialog>
  );
}

/** En un panel el gráfico tiene que seguir hablando del mismo proyecto. */
function about(spec: ChartSpec, project: string | undefined): ChartSpec {
  const filters = spec.filters ?? [];
  if (!project || filters.some((filter) => filter.field === "project")) return spec;
  return { ...spec, filters: [...filters, { field: "project", op: "in", values: [project] }] };
}
