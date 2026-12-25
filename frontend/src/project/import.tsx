import { Download } from "lucide-react";
import { useState } from "react";
import { api } from "@/api/client";
import { useAction, useProjectChanged } from "@/api/queries";
import type { ImportPreviewOut } from "@/api/schema";
import { download } from "@/lib/download";
import { number, plural } from "@/lib/format";
import { Button } from "@/ui/button";
import { FileDrop } from "@/ui/file";
import { FormDialog } from "@/ui/form";
import { StatusIcon } from "@/ui/icons";
import { toast } from "@/ui/toast";

type Source = ImportPreviewOut["sources"][number];

const SOURCE: Record<Source["source"], { name: string; one: string; many: string }> = {
  project_plan: { name: "Plan", one: "tarea", many: "tareas" },
  risks: { name: "Riesgos", one: "riesgo", many: "riesgos" },
  resources: { name: "Equipo", one: "persona", many: "personas" },
  budget: { name: "Presupuesto", one: "partida", many: "partidas" },
};

const REASON: Record<string, string> = {
  formula_without_cached_value: "La fórmula no guarda su resultado: abre el fichero en Excel y guárdalo",
  missing_required: "Falta un dato obligatorio",
  probable_subtotal_row: "Parece una fila de total",
  validation_error: "El valor no es válido",
  unparseable_date: "No se entiende la fecha",
  unparseable_number: "No se entiende el número",
  unparseable_boolean: "Se esperaba sí o no",
  missing_status: "Falta el estado",
  unknown_status: "No se reconoce el estado",
  unknown_level: "No se reconoce el nivel",
};

const FIELD: Record<string, string> = {
  task_id: "Código",
  task: "Tarea",
  owner: "Responsable",
  planned_start: "Inicio previsto",
  planned_end: "Fin previsto",
  actual_start: "Inicio real",
  actual_end: "Fin real",
  status: "Estado",
  estimated_hours: "Horas estimadas",
  actual_hours: "Horas reales",
  milestone: "Hito",
  depends_on: "Depende de",
  critical: "Crítica",
  progress_pct: "Avance",
  risk_id: "Código",
  description: "Descripción",
  category: "Categoría",
  probability: "Probabilidad",
  impact: "Impacto",
  mitigation: "Mitigación",
  identified_on: "Detectado",
  due_date: "Vence",
  resource: "Persona",
  role: "Función",
  allocation_pct: "Dedicación",
  available_from: "Disponible desde",
  available_to: "Disponible hasta",
  absence_days: "Ausencias",
  key_resource: "Persona clave",
  item: "Partida",
  planned_amount: "Previsto",
  actual_amount: "Gastado",
  currency: "Moneda",
  period: "Periodo",
  planned_hours: "Horas previstas",
};
const fieldName = (key: string) => FIELD[key] ?? key;

export function ImportReview({ preview, isNew }: { preview: ImportPreviewOut; isNew?: boolean }) {
  return (
    <div className="grid gap-5">
      {preview.sources.map((source) => (
        <SourceReview key={source.source} source={source} isNew={isNew ?? false} />
      ))}
    </div>
  );
}

function SourceReview({ source, isNew }: { source: Source; isNew: boolean }) {
  const { name, one, many } = SOURCE[source.source];
  const bad = source.quarantined.length;
  const parts = [
    source.created.length && `${plural(source.created.length, "nueva", "nuevas")}`,
    source.updated.length && `${plural(source.updated.length, "cambia", "cambian")}`,
    !isNew && source.unchanged && `${number(source.unchanged)} sin cambios`,
  ].filter(Boolean);
  return (
    <section className="grid gap-2 border-line border-t pt-4 first:border-t-0 first:pt-0">
      <label className="flex items-start gap-2.5">
        <input
          type="checkbox"
          name="sources"
          value={source.source}
          defaultChecked={source.valid_rows > 0}
          disabled={source.valid_rows === 0}
          className="mt-0.5 size-4 accent-accent"
        />
        <span>
          <span className="font-[600]">
            {name}: {plural(source.valid_rows, one, many)}
          </span>
          <span className="block text-ink-2">
            Hoja «{source.sheet_name}»{parts.length > 0 && ` · ${parts.join(" · ")}`}
          </span>
        </span>
      </label>
      {source.missing_columns.length > 0 && (
        <p className="ps-6.5 text-ink-2">
          No están en el fichero: {source.missing_columns.map(fieldName).join(", ")}.
        </p>
      )}
      {source.unmapped_headers.length > 0 && (
        <p className="ps-6.5 text-ink-2">Columnas que no se usan: {source.unmapped_headers.join(", ")}.</p>
      )}
      {!source.is_reliable && (
        <p className="flex items-start gap-2 ps-6.5">
          <StatusIcon status="ORANGE" />
          Se quedan fuera tantas filas que este apartado contará como «sin datos».
        </p>
      )}
      {bad > 0 && (
        <details className="ps-6.5">
          <summary className="cursor-pointer">
            {bad === 1 ? "1 fila se queda fuera" : `${number(bad)} filas se quedan fuera`}
          </summary>
          <ul className="mt-2 grid max-h-52 gap-1 overflow-y-auto overscroll-contain rounded-md bg-sunken p-3">
            {source.quarantined.map((row) => (
              <li key={`${row.row_number}-${row.field_name}`}>
                Fila {row.row_number}: {(REASON[row.reason] ?? "No se puede leer").toLowerCase()}
                {row.field_name && ` en «${fieldName(row.field_name)}»`}
                {row.raw_value && ` (${row.raw_value})`}.
              </li>
            ))}
          </ul>
        </details>
      )}
      {!isNew && source.absent.length > 0 && (
        <p className="ps-6.5 text-ink-2">
          {plural(source.absent.length, `${one} del proyecto no está`, `${many} del proyecto no están`)} en el
          fichero.
        </p>
      )}
    </section>
  );
}

export const EXCEL = ".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";

export function TemplateButton() {
  const save = useAction(() => download("/import/template", {}, "Plantilla de proyecto.xlsx"));
  return (
    <Button variant="quiet" size="sm" icon={Download} busy={save.isPending} onClick={() => save.mutate()}>
      Descargar la plantilla
    </Button>
  );
}

export function fileBody(file: File, extra: Record<string, string | string[]> = {}): FormData {
  const body = new FormData();
  body.set("file", file);
  for (const [name, value] of Object.entries(extra)) {
    for (const item of Array.isArray(value) ? value : [value]) body.append(name, item);
  }
  return body;
}

/** Traer un Excel a un proyecto que ya existe: primero se ve qué cambiaría. */
export function ImportDialog({ project_id, onClose }: { project_id: string; onClose: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<ImportPreviewOut | null>(null);
  const changed = useProjectChanged(project_id);
  const absent = preview?.sources.some((source) => source.absent.length > 0) ?? false;
  return (
    <FormDialog
      title="Importar de Excel"
      description={
        preview ? "Nada ha cambiado todavía. Elige qué se trae." : "Plan, riesgos, equipo y presupuesto."
      }
      width="38rem"
      submit={preview ? "Importar" : "Ver qué cambiaría"}
      submitDisabled={!file}
      onClose={onClose}
      check={(values) =>
        preview && !values.all("sources").length ? { sources: "Elige al menos un apartado." } : null
      }
      onSubmit={async (values) => {
        if (!file) return false;
        const path = { project_id };
        if (!preview) {
          const body = fileBody(file);
          setPreview(await api.post("/projects/{project_id}/import/preview", { path, body }));
          return false;
        }
        const body = fileBody(file, {
          sources: values.all("sources"),
          remove_absent: String(values.flag("remove_absent")),
        });
        await api.post("/projects/{project_id}/import", { path, body });
        toast("Datos importados");
        await changed();
      }}
    >
      <FileDrop
        label="Elige el fichero o suéltalo aquí"
        hint="Un .xlsx con las columnas de la plantilla, en español o en inglés"
        accept={EXCEL}
        file={file}
        compact={preview !== null}
        onFile={(next) => {
          setFile(next);
          setPreview(null);
        }}
      />
      {preview ? (
        <>
          <ImportReview preview={preview} />
          {absent && (
            <label className="flex items-start gap-2.5 border-line border-t pt-4">
              <input type="checkbox" name="remove_absent" className="mt-0.5 size-4 accent-accent" />
              <span>Quitar del proyecto lo que no está en el fichero</span>
            </label>
          )}
        </>
      ) : (
        <div>
          <TemplateButton />
        </div>
      )}
    </FormDialog>
  );
}
