import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Sparkles } from "lucide-react";
import { type RefObject, useMemo, useRef, useState } from "react";
import { api, errorText } from "@/api/client";
import { q, refresh, useAction } from "@/api/queries";
import type { FormulaHelpOut, KpiDefinitionOut, KpiIn, KpiOut } from "@/api/schema";
import { Spark } from "@/charts/spark";
import { useDebounced } from "@/lib/debounce";
import { fold, quantity } from "@/lib/format";
import { HEALTH } from "@/lib/labels";
import { Button } from "@/ui/button";
import {
  FormDialog,
  inputClass,
  NumberField,
  type Option,
  RadioField,
  SelectField,
  TextArea,
  TextField,
  Values,
} from "@/ui/form";
import { StatusIcon } from "@/ui/icons";
import { kpiText } from "@/ui/kpi";
import { Popover } from "@/ui/menu";
import { Bones } from "@/ui/page";
import { Delta } from "@/ui/status";
import { toast } from "@/ui/toast";
import { readable } from "./formula";

const UNITS: readonly Option[] = [
  { value: "number", label: "Número" },
  { value: "count", label: "Cantidad" },
  { value: "pct", label: "Porcentaje (45 se lee 45 %)" },
  { value: "ratio", label: "Índice con decimales (0,97)" },
  { value: "currency", label: "Importe" },
  { value: "hours", label: "Horas" },
  { value: "days", label: "Días" },
  { value: "points", label: "Puntos" },
  { value: "chance", label: "Probabilidad (45 se lee 45 %)" },
];

const FUNCTIONS: Record<string, string> = {
  min: "min(a, b): el menor",
  max: "max(a, b): el mayor",
  abs: "abs(a): sin signo",
  round: "round(a, 1): redondeado",
  coalesce: "coalesce(a, 0): el primero que tenga dato",
  si: "si(a > b, x, y): x si se cumple; si no, y",
};

type Draft = Pick<KpiIn, "name" | "description" | "formula" | "unit" | "direction" | "target" | "thresholds">;

const EMPTY: Draft = { name: "", formula: "", unit: "number", direction: "up" };

function bodyOf(values: Values): KpiIn {
  const [yellow, orange, red] = ["yellow", "orange", "red"].map((step) => values.number(step));
  return {
    name: values.required("name"),
    description: values.text("description"),
    formula: values.required("formula"),
    unit: (values.text("unit") ?? "number") as NonNullable<KpiIn["unit"]>,
    direction: values.text("direction") === "down" ? "down" : "up",
    target: values.number("target"),
    thresholds:
      typeof yellow === "number" && typeof orange === "number" && typeof red === "number"
        ? { yellow, orange, red }
        : null,
  };
}

/** Un KPI propio: contado con palabras o con su fórmula, viendo siempre cuánto daría hoy. */
export function KpiDialog({
  initial,
  project_id,
  currency,
  onClose,
  onSaved,
}: {
  initial?: KpiDefinitionOut;
  project_id: string | undefined;
  currency: string;
  onClose: () => void;
  onSaved: (key: string) => void;
}) {
  const client = useQueryClient();
  const start = useMemo<Draft>(
    () =>
      initial
        ? {
            name: initial.name,
            description: initial.description,
            formula: initial.formula,
            target: initial.target,
            unit: initial.unit as NonNullable<KpiIn["unit"]>,
            direction: initial.direction === "down" ? "down" : "up",
            thresholds: hasSteps(initial.thresholds) ? initial.thresholds : null,
          }
        : EMPTY,
    [initial],
  );
  const [seed, setSeed] = useState({ draft: start, turn: 0 });
  const [live, setLive] = useState<KpiIn>(start);
  const fields = useRef<HTMLDivElement>(null);

  return (
    <FormDialog
      title={initial ? `Editar «${initial.name}»` : "Nuevo KPI"}
      submit={initial ? "Guardar" : "Crear KPI"}
      width="60rem"
      onClose={onClose}
      check={(values) => {
        const steps = ["yellow", "orange", "red"].filter((step) => values.text(step) !== null);
        if (steps.length && steps.length < 3)
          return {
            [["yellow", "orange", "red"].find((step) => !steps.includes(step)) as string]:
              "Pon los tres avisos o ninguno.",
          };
        return null;
      }}
      onSubmit={async (values) => {
        const body = bodyOf(values);
        const saved = initial
          ? await api.put("/kpis/custom/{kpi_id}", { path: { kpi_id: initial.id }, body })
          : await api.post("/kpis/custom", { body });
        await refresh(client, ["kpis"], ["charts"]);
        toast(initial ? "KPI guardado" : "KPI creado: ya se puede usar en paneles, objetivos y rutinas");
        onSaved(saved.key);
      }}
    >
      <div className="grid gap-x-8 gap-y-5 md:grid-cols-[1fr_17rem]">
        <div className="grid min-w-0 content-start gap-4">
          {!initial && (
            <Describe
              onMade={(kpi) => {
                setSeed((old) => ({ draft: kpi, turn: old.turn + 1 }));
                setLive(kpi);
              }}
            />
          )}
          <div
            ref={fields}
            key={seed.turn}
            className="grid gap-4"
            onInput={(event) => {
              const form = event.currentTarget.closest("form");
              if (form) setLive(bodyOf(new Values(form)));
            }}
          >
            <Fields
              draft={seed.draft}
              direction={live.direction ?? "up"}
              formula={live.formula}
              box={fields}
            />
          </div>
        </div>
        <Preview kpi={live} project_id={project_id} currency={currency} />
      </div>
    </FormDialog>
  );
}

const hasSteps = (steps: Record<string, number>): steps is { yellow: number; orange: number; red: number } =>
  ["yellow", "orange", "red"].every((step) => typeof steps[step] === "number");

function Describe({ onMade }: { onMade: (kpi: Draft) => void }) {
  const [text, setText] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const design = useAction((wish: string) => api.post("/ai/kpi", { body: { text: wish } }), {
    onDone: (made) => {
      setNotice(made.notice ?? "Propuesta lista. Revisa la fórmula y el resultado antes de crearlo.");
      onMade(made.kpi);
    },
  });
  const send = () => text.trim() && design.mutate(text.trim());
  return (
    <div className="grid gap-2 rounded-md bg-sunken p-3">
      <label htmlFor="kpi-wish" className="font-[600]">
        Cuenta qué quieres medir
      </label>
      <div className="flex gap-2 max-sm:flex-col">
        <input
          id="kpi-wish"
          className={inputClass}
          value={text}
          maxLength={600}
          autoComplete="off"
          placeholder="Coste medio de cada tarea terminada"
          onChange={(event) => setText(event.target.value)}
          onKeyDown={(event) => {
            // Dentro de otro formulario, Intro guardaría el KPI en vez de pedir la propuesta.
            if (event.key !== "Enter" || event.nativeEvent.isComposing) return;
            event.preventDefault();
            send();
          }}
        />
        <Button icon={Sparkles} busy={design.isPending} disabled={!text.trim()} onClick={send}>
          Proponer
        </Button>
      </div>
      <p role="status" className="text-ink-2 text-sm">
        {notice ?? "O rellena tú los campos."}
      </p>
    </div>
  );
}

function Fields({
  draft,
  direction,
  formula,
  box,
}: {
  draft: Draft;
  direction: "up" | "down";
  formula: string;
  box: RefObject<HTMLDivElement | null>;
}) {
  const help = useQuery(q.kpiMetrics()).data;

  function insert(text: string) {
    const area = box.current?.querySelector<HTMLTextAreaElement>("textarea[name=formula]");
    if (!area) return;
    const [from, to] = [area.selectionStart, area.selectionEnd];
    const before = area.value.slice(0, from);
    area.setRangeText(`${before && !/[\s(]$/.test(before) ? " " : ""}${text}`, from, to, "end");
    area.dispatchEvent(new Event("input", { bubbles: true }));
    area.focus();
  }

  const words = direction === "up" ? "por debajo de" : "por encima de";
  return (
    <>
      <TextField name="name" label="Nombre" required maxLength={120} defaultValue={draft.name} />
      <div className="grid gap-1.5">
        <TextArea
          name="formula"
          label="Fórmula"
          required
          missing="Escribe una fórmula."
          rows={2}
          maxLength={400}
          spellCheck={false}
          autoCapitalize="none"
          autoCorrect="off"
          defaultValue={draft.formula}
          className="[&_textarea]:font-mono"
        />
        <div className="flex flex-wrap items-start justify-between gap-2">
          <p className="min-w-0 flex-1 text-ink-2 text-sm">
            {formula && help
              ? readable(formula, help.metrics)
              : "Usa + − * / y paréntesis con los datos del proyecto."}
          </p>
          {help && <Pieces help={help} onPick={insert} />}
        </div>
      </div>
      <TextArea
        name="description"
        label="Qué dice este KPI"
        rows={2}
        maxLength={600}
        defaultValue={draft.description ?? ""}
      />
      <div className="grid gap-4 sm:grid-cols-2">
        <SelectField
          name="unit"
          label="El resultado es"
          options={UNITS}
          defaultValue={draft.unit ?? "number"}
        />
        <NumberField name="target" label="Objetivo" defaultValue={draft.target ?? null} />
      </div>
      <RadioField
        name="direction"
        label="Va mejor cuando"
        defaultValue={draft.direction ?? "up"}
        options={[
          { value: "up", label: "Sube" },
          { value: "down", label: "Baja" },
        ]}
      />
      <fieldset>
        <legend className="mb-1.5 font-[560]">Avisar con colores si está {words}</legend>
        <div className="grid gap-3 sm:grid-cols-3">
          <NumberField name="yellow" label="Atención" defaultValue={draft.thresholds?.yellow ?? null} />
          <NumberField name="orange" label="En riesgo" defaultValue={draft.thresholds?.orange ?? null} />
          <NumberField name="red" label="Crítico" defaultValue={draft.thresholds?.red ?? null} />
        </div>
      </fieldset>
    </>
  );
}

/** Los datos que se pueden usar en una fórmula, con su nombre de verdad. */
function Pieces({ help, onPick }: { help: FormulaHelpOut; onPick: (text: string) => void }) {
  const [text, setText] = useState("");
  const wanted = fold(text);
  const shown = help.metrics.filter((metric) => fold(`${metric.label} ${metric.key}`).includes(wanted));
  const groups = [...new Set(shown.map((metric) => metric.group))];
  return (
    <Popover
      label="Datos para la fórmula"
      align="end"
      trigger={
        <Button size="sm" icon={Plus}>
          Insertar dato
        </Button>
      }
    >
      {(close) => (
        <div className="grid w-80 max-w-[80dvw] gap-2">
          <input
            type="search"
            aria-label="Buscar un dato"
            placeholder="Buscar"
            autoComplete="off"
            className={inputClass}
            value={text}
            onChange={(event) => setText(event.target.value)}
            onInput={(event) => event.stopPropagation()}
          />
          <div className="grid max-h-72 gap-3 overflow-y-auto overscroll-contain">
            {groups.map((group) => (
              <section key={group}>
                <h2 className="mb-1 px-2 text-ink-2 text-xs">{group}</h2>
                {shown
                  .filter((metric) => metric.group === group)
                  .map((metric) => (
                    <Piece
                      key={metric.key}
                      label={metric.label}
                      code={metric.key}
                      onPick={() => {
                        close();
                        onPick(metric.key);
                      }}
                    />
                  ))}
              </section>
            ))}
            {!wanted && (
              <section>
                <h2 className="mb-1 px-2 text-ink-2 text-xs">Funciones</h2>
                {help.functions.map((name) => (
                  <Piece
                    key={name}
                    label={FUNCTIONS[name]?.split(": ")[1] ?? name}
                    code={FUNCTIONS[name]?.split(": ")[0] ?? name}
                    onPick={() => {
                      close();
                      onPick(`${name}(`);
                    }}
                  />
                ))}
              </section>
            )}
            {!shown.length && <p className="px-2 text-ink-2">Ningún dato coincide.</p>}
          </div>
        </div>
      )}
    </Popover>
  );
}

function Piece({ label, code, onPick }: { label: string; code: string; onPick: () => void }) {
  return (
    <button
      type="button"
      onClick={onPick}
      className="block w-full rounded-sm px-2 py-1.5 text-start hover:bg-hover"
    >
      <span className="block first-letter:uppercase">{label}</span>
      <code className="block text-ink-2 text-xs">{code}</code>
    </button>
  );
}

function Preview({
  kpi,
  project_id,
  currency,
}: {
  kpi: KpiIn;
  project_id: string | undefined;
  currency: string;
}) {
  const body = useDebounced(JSON.stringify({ ...kpi, name: kpi.name || "Sin nombre" }), 350);
  const hasFormula = Boolean(kpi.formula.trim());
  const preview = useQuery({
    queryKey: ["kpis", "preview", project_id ?? null, body],
    queryFn: ({ signal }) =>
      api.post("/kpis/preview", {
        body: { kpi: JSON.parse(body) as KpiIn, project_id: project_id ?? null },
        signal,
      }),
    enabled: hasFormula,
    placeholderData: keepPreviousData,
    retry: false,
  });
  const result = hasFormula && !preview.isError ? preview.data : undefined;
  return (
    <aside aria-label="Resultado de hoy" className="border-line md:border-s md:ps-6">
      <h2 className="text-base">Hoy daría</h2>
      <div aria-live="polite">
        {result ? (
          <Result kpi={result} currency={currency} />
        ) : preview.isError && hasFormula ? (
          <p className="mt-2 rounded-md bg-warning-soft px-3 py-2 text-sm">{errorText(preview.error)}</p>
        ) : hasFormula ? (
          <Bones rows={3} />
        ) : (
          <p className="mt-1 text-ink-2">Escribe una fórmula para ver el resultado con los datos de hoy.</p>
        )}
      </div>
    </aside>
  );
}

function Result({ kpi, currency }: { kpi: KpiOut; currency: string }) {
  return (
    <div className="grid gap-3">
      <p className="wide mt-1 flex items-center gap-2 font-[640] text-2xl">
        {kpiText(kpi, currency)}
        {kpi.status && kpi.status !== "UNKNOWN" && (
          <StatusIcon status={kpi.status} label={HEALTH[kpi.status]} />
        )}
      </p>
      {kpi.value === null && (
        <p className="text-ink-2 text-sm">Falta algún dato para calcularlo, o se divide entre cero.</p>
      )}
      <Delta kpi={kpi} currency={currency} />
      <Spark series={kpi.series} width={200} height={52} />
      {kpi.inputs.length > 0 && (
        <dl className="grid gap-1 border-line border-t pt-3 text-sm">
          {kpi.inputs.map((input) => (
            <div key={input.key} className="flex justify-between gap-3">
              <dt className="min-w-0 text-ink-2">{input.label}</dt>
              <dd className="tnum whitespace-nowrap">{quantity(input.value, input.unit, currency)}</dd>
            </div>
          ))}
        </dl>
      )}
    </div>
  );
}
