import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { api, errorText } from "@/api/client";
import { q, refresh } from "@/api/queries";
import type { CatalogKpiOut, GoalIn, GoalOut, ResultIn, ResultOut } from "@/api/schema";
import { today } from "@/lib/dates";
import { useDebounced } from "@/lib/debounce";
import { shortDate } from "@/lib/format";
import { newId } from "@/lib/id";
import { UNITS, unitMark } from "@/lib/units";
import { ProjectChecks } from "@/project/picker";
import { useMe } from "@/session";
import { Button, IconButton } from "@/ui/button";
import {
  DateField,
  FormDialog,
  NumberField,
  type Option,
  parseNumber,
  RadioField,
  SelectField,
  TextArea,
  TextField,
  writeNumber,
} from "@/ui/form";
import { toast } from "@/ui/toast";
import { periodsFrom, usualPeriod } from "./parts";

const MAX_RESULTS = 8;
const OWN = "own";
const CUSTOM = "custom";

/** Un resultado mientras se escribe: las cifras son texto hasta que se guardan. */
interface Row {
  key: string;
  id: string | null;
  /** Vacío hasta que se elige; «own» si el valor lo anota alguien. */
  measure: string;
  name: string;
  unit: string;
  start: string;
  target: string;
}

const emptyRow = (): Row => ({
  key: newId(),
  id: null,
  measure: "",
  name: "",
  unit: "number",
  start: "",
  target: "",
});

const rowOf = (result: ResultOut): Row => ({
  key: result.id,
  id: result.id,
  measure: result.kpi ?? OWN,
  name: result.name,
  unit: result.unit,
  start: writeNumber(result.start),
  target: writeNumber(result.target),
});

/** Lo que se envía, o nada si a la fila todavía le falta algo. */
function resultOf(row: Row, kpis: ReadonlyMap<string, CatalogKpiOut>): ResultIn | null {
  const target = parseNumber(row.target);
  if (!row.measure || target === null) return null;
  const id = row.id ? { id: row.id } : {};
  if (row.measure !== OWN) {
    const isRenamed = row.name !== "" && row.name !== kpis.get(row.measure)?.name;
    return { ...id, kpi: row.measure, target, ...(isRenamed ? { name: row.name } : {}) };
  }
  if (!row.name.trim()) return null;
  return {
    ...id,
    name: row.name.trim(),
    unit: row.unit as NonNullable<ResultIn["unit"]>,
    start: parseNumber(row.start),
    target,
  };
}

/** Un objetivo: para cuándo, en qué proyectos y con qué se comprueba. */
export function GoalDialog({
  goal,
  project_id,
  onClose,
  onSaved,
}: {
  goal?: GoalOut;
  project_id?: string | undefined;
  onClose: () => void;
  onSaved?: (goal: GoalOut) => void;
}) {
  const me = useMe();
  const client = useQueryClient();
  const now = today();
  const people = useQuery(q.people()).data ?? [];
  const catalog = useQuery(q.kpiCatalog()).data ?? [];
  const kpis = new Map(catalog.map((kpi) => [kpi.key, kpi]));

  const periods = periodsFrom(now);
  const usual = usualPeriod(now);
  const [dates, setDates] = useState({
    starts_on: goal?.starts_on ?? usual.starts_on,
    ends_on: goal?.ends_on ?? usual.ends_on,
  });
  const matching = periods.find(
    (period) => period.starts_on === dates.starts_on && period.ends_on === dates.ends_on,
  );
  const [isCustom, setCustom] = useState(!matching);
  const [picked, setPicked] = useState<string[]>(
    () => goal?.projects.map((project) => project.id) ?? (project_id ? [project_id] : []),
  );
  const [isWide, setWide] = useState(goal ? goal.is_portfolio : !project_id);
  const [rows, setRows] = useState<Row[]>(() => goal?.results.map(rowOf) ?? [emptyRow()]);
  const edit = (key: string, patch: Partial<Row>) =>
    setRows((old) => old.map((row) => (row.key === key ? { ...row, ...patch } : row)));

  const results = rows.map((row) => resultOf(row, kpis));
  const ready = results.filter((result) => result !== null);
  const draft: Omit<GoalIn, "name"> = {
    ...dates,
    project_ids: isWide ? [] : picked,
    results: ready,
  };
  const preview = usePreview(ready.length > 0 && (isWide || picked.length > 0) ? draft : null);
  // La vista previa llega solo con las filas completas: cada una busca la suya.
  const shown = new Map<string, ResultOut>();
  if (preview.data && preview.data.results.length === ready.length) {
    let index = 0;
    for (const [position, row] of rows.entries()) {
      const found = results[position] && preview.data.results[index++];
      if (found) shown.set(row.key, found);
    }
  }

  async function save(name: string, description: string | null, owner_id: string | null) {
    const body = { ...draft, name, description, owner_id };
    const saved = goal
      ? await api.patch("/goals/{goal_id}", {
          path: { goal_id: goal.id },
          body: { ...body, version: goal.version },
        })
      : await api.post("/goals", { body });
    client.setQueryData(q.goal(saved.id).queryKey, saved);
    await refresh(client, ["goals"]);
    toast(goal ? "Objetivo guardado" : "Objetivo creado");
    onSaved?.(saved);
  }

  return (
    <FormDialog
      title={goal ? "Editar el objetivo" : "Nuevo objetivo"}
      submit={goal ? "Guardar" : "Crear objetivo"}
      width="46rem"
      startsInField={!goal}
      onClose={onClose}
      check={(values): Record<string, string> | null => {
        if (dates.ends_on <= dates.starts_on) return { ends_on: "Tiene que ser posterior al inicio." };
        if (!isWide && !picked.length) return { scope: "Elige al menos un proyecto." };
        return values.required("name") ? null : { name: "Ponle un nombre." };
      }}
      onSubmit={(values) =>
        save(values.required("name"), values.text("description"), values.text("owner_id"))
      }
    >
      <div className="grid gap-6">
        <TextField
          name="name"
          label="Qué se quiere conseguir"
          required
          maxLength={160}
          defaultValue={goal?.name}
          missing="Escribe el objetivo."
        />
        <div className="grid gap-4 sm:grid-cols-2">
          <SelectField
            name="period"
            label="Plazo"
            value={isCustom || !matching ? CUSTOM : matching.label}
            onChange={(event) => {
              const period = periods.find((one) => one.label === event.target.value);
              setCustom(!period);
              if (period) setDates({ starts_on: period.starts_on, ends_on: period.ends_on });
            }}
            options={[
              ...periods.map(({ label }) => ({ value: label, label })),
              { value: CUSTOM, label: "Otras fechas" },
            ]}
            {...(isCustom ? {} : { hint: `Hasta el ${shortDate(dates.ends_on)}` })}
          />
          <SelectField
            // Las personas llegan un instante después: sin esto, la elegida no aparecería marcada.
            key={people.length}
            name="owner_id"
            label="Responsable"
            defaultValue={goal?.owner?.id ?? me.id}
            options={people.map((person) => ({ value: person.id, label: person.name }))}
          />
          {isCustom && (
            <>
              <DateField
                name="starts_on"
                label="Empieza"
                required
                value={dates.starts_on}
                onChange={(event) => setDates({ ...dates, starts_on: event.target.value })}
              />
              <DateField
                name="ends_on"
                label="Termina"
                required
                value={dates.ends_on}
                onChange={(event) => setDates({ ...dates, ends_on: event.target.value })}
              />
            </>
          )}
        </div>
        <div className="grid gap-3">
          <RadioField
            name="scope"
            label="Se mide en"
            value={isWide ? "all" : "some"}
            onChange={(value) => setWide(value === "all")}
            options={[
              { value: "all", label: "Toda la cartera" },
              { value: "some", label: "Algunos proyectos" },
            ]}
          />
          {!isWide && (
            <ProjectChecks
              value={picked}
              onChange={setPicked}
              className="rounded-md border border-line p-2 sm:[&_ul]:grid-cols-2"
            />
          )}
        </div>
        <fieldset className="grid min-w-0 gap-3">
          <legend className="font-[560]">Cómo se sabrá</legend>
          <p className="mb-3 text-ink-2 text-sm">
            Un KPI se mide solo cada semana. Con una medida propia, el valor lo anota alguien.
          </p>
          <ul className="border-line border-t">
            {rows.map((row, index) => (
              <ResultRow
                key={row.key}
                row={row}
                index={index}
                kpis={kpis}
                currency={goal?.currency ?? me.workspace.currency}
                text={shown.get(row.key)?.text}
                canRemove={rows.length > 1}
                onEdit={(patch) => edit(row.key, patch)}
                onRemove={() => setRows((old) => old.filter((one) => one.key !== row.key))}
              />
            ))}
          </ul>
          <div className="flex flex-wrap items-center justify-between gap-3">
            {rows.length < MAX_RESULTS && (
              <Button size="sm" icon={Plus} onClick={() => setRows((old) => [...old, emptyRow()])}>
                Añadir otro resultado
              </Button>
            )}
            <p role="status" className="min-w-0 flex-1 text-pretty text-ink-2 text-sm">
              {preview.isError
                ? errorText(preview.error)
                : preview.data && preview.data.state !== "upcoming" && ready.length === rows.length
                  ? `Con los datos de hoy: ${firstLower(preview.data.summary)}`
                  : null}
            </p>
          </div>
        </fieldset>
        <TextArea
          name="description"
          label="Por qué importa"
          rows={2}
          maxLength={8000}
          defaultValue={goal?.description ?? ""}
        />
      </div>
    </FormDialog>
  );
}

const firstLower = (text: string) => text.charAt(0).toLowerCase() + text.slice(1);

/** De qué valor parte cada resultado y cómo iría hoy, sin guardar nada. */
function usePreview(draft: Omit<GoalIn, "name"> | null) {
  const body = useDebounced(JSON.stringify(draft), 400);
  return useQuery({
    queryKey: ["goals", "preview", body],
    queryFn: ({ signal }) =>
      api.post("/goals/preview", { body: { ...JSON.parse(body), name: "Vista previa" }, signal }),
    enabled: body !== "null",
    placeholderData: keepPreviousData,
    staleTime: 60_000,
    retry: false,
  });
}

function ResultRow({
  row,
  index,
  kpis,
  currency,
  text,
  canRemove,
  onEdit,
  onRemove,
}: {
  row: Row;
  index: number;
  kpis: ReadonlyMap<string, CatalogKpiOut>;
  currency: string;
  /** Cómo queda dicho, con el valor de hoy. */
  text: string | undefined;
  canRemove: boolean;
  onEdit: (patch: Partial<Row>) => void;
  onRemove: () => void;
}) {
  const isOwn = row.measure === OWN;
  const kpi = kpis.get(row.measure);
  const measures: Option[] = [
    { value: OWN, label: "Una medida propia" },
    ...[...kpis.values()].map((one) => ({ value: one.key, label: one.name, group: one.category })),
  ];
  // El KPI se pudo borrar después: se sigue viendo con el nombre que tenía.
  if (row.measure && !isOwn && !kpi && kpis.size) measures.push({ value: row.measure, label: row.name });

  function choose(measure: string) {
    const next = kpis.get(measure);
    const aim = typeof next?.target === "number" ? writeNumber(next.target) : "";
    onEdit({ measure, name: "", start: "", target: aim, unit: next?.unit ?? "number" });
  }

  return (
    <li className="grid gap-3 border-line border-b py-4">
      <div className="flex items-start gap-3">
        <div className="grid min-w-0 flex-1 gap-3 sm:grid-cols-[minmax(0,1fr)_9rem]">
          <SelectField
            key={kpis.size}
            name={`measure-${row.key}`}
            label={`Resultado ${index + 1}`}
            required
            missing="Elige con qué se mide."
            empty="Elige con qué se mide"
            value={row.measure}
            onChange={(event) => choose(event.target.value)}
            options={measures}
          />
          <NumberField
            key={`${row.key}/${row.measure}`}
            name={`target-${row.key}`}
            label="Objetivo"
            required
            missing="Escribe la cifra."
            suffix={unitMark(kpi?.unit ?? row.unit, currency)}
            value={row.target}
            onChange={(event) => onEdit({ target: event.target.value })}
          />
        </div>
        {canRemove && (
          <IconButton
            icon={Trash2}
            label={`Quitar el resultado ${index + 1}`}
            hint="Quitar"
            className="mt-6.5"
            onClick={onRemove}
          />
        )}
      </div>
      {isOwn && (
        <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_minmax(0,11rem)_7rem]">
          <TextField
            name={`name-${row.key}`}
            label="Qué se mide"
            required
            maxLength={160}
            missing="Escribe qué se mide."
            value={row.name}
            onChange={(event) => onEdit({ name: event.target.value })}
          />
          <SelectField
            name={`unit-${row.key}`}
            label="En"
            value={row.unit}
            onChange={(event) => onEdit({ unit: event.target.value })}
            options={UNITS}
          />
          <NumberField
            name={`start-${row.key}`}
            label="Hoy vale"
            required
            missing="Falta."
            value={row.start}
            onChange={(event) => onEdit({ start: event.target.value })}
          />
        </div>
      )}
      <p className="text-pretty text-ink-2 text-sm empty:hidden">{text ?? kpi?.description}</p>
    </li>
  );
}
