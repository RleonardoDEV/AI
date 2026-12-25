import { useQuery } from "@tanstack/react-query";
import { ClipboardList, Plus, X } from "lucide-react";
import { type ReactNode, useMemo, useState } from "react";
import { api } from "@/api/client";
import { q, touched, useAction } from "@/api/queries";
import type { WorkspaceIn } from "@/api/schema";
import { today, weekdayOf } from "@/lib/dates";
import { capital, dayMonth, listed, NBSP, plural, shortDate, WEEKDAYS } from "@/lib/format";
import { useMe } from "@/session";
import { Button } from "@/ui/button";
import {
  DateField,
  Form,
  FormDialog,
  NumberField,
  SelectField,
  Switch,
  TextArea,
  TextField,
} from "@/ui/form";
import { StatusIcon } from "@/ui/icons";
import { Loaded, Section } from "@/ui/page";
import { daysIn } from "./holidays";
import { AdminOnly } from "./parts";

export function Component() {
  return (
    <AdminOnly>
      <div className="grid max-w-3xl gap-12">
        <General />
        <Holidays />
        <Sharing />
        <Engine />
      </div>
    </AdminOnly>
  );
}

function useSave(done: string | ((input: WorkspaceIn) => string)) {
  return useAction((body: WorkspaceIn) => api.patch("/workspace", { body }), {
    done: (_, input) => (typeof done === "string" ? done : done(input)),
    touches: touched("workspace", null),
  });
}

function General() {
  const { workspace } = useMe();
  const save = useSave("Ajustes guardados");
  const currencies = useMemo(() => {
    const names = new Intl.DisplayNames("es", { type: "currency" });
    return Intl.supportedValuesOf("currency")
      .map((code) => ({ value: code, label: `${capital(names.of(code) ?? code)} (${code})` }))
      .sort((a, b) => a.label.localeCompare(b.label, "es"));
  }, []);
  return (
    <Section title="General">
      <Form
        key={`${workspace.name}${workspace.currency}${workspace.tolerance_workdays}`}
        className="grid max-w-md gap-4"
        onSubmit={(values) =>
          save.mutateAsync({
            name: values.required("name"),
            currency: values.required("currency"),
            tolerance_workdays: values.number("tolerance_workdays"),
          })
        }
      >
        <TextField
          name="name"
          label="Nombre del espacio"
          defaultValue={workspace.name}
          required
          maxLength={120}
          autoComplete="organization"
          missing="Escribe el nombre del espacio."
        />
        <SelectField
          name="currency"
          label="Moneda"
          defaultValue={workspace.currency}
          options={currencies}
          hint="La de la cartera y la de los proyectos nuevos. No convierte importes."
        />
        <NumberField
          name="tolerance_workdays"
          label="Margen antes de hablar de retraso"
          suffix="días laborables"
          min={1}
          max={60}
          required
          defaultValue={workspace.tolerance_workdays}
          hint="La probabilidad de retraso cuenta solo los que lo superan."
        />
        <Button type="submit" busy={save.isPending} className="justify-self-start">
          Guardar
        </Button>
      </Form>
    </Section>
  );
}

// ── Festivos ─────────────────────────────────────────────────────────────

function Holidays() {
  const { holidays } = useMe().workspace;
  const [isPasting, setPasting] = useState(false);
  const save = useSave("Festivos guardados");
  const years = Map.groupBy(holidays, (day) => day.slice(0, 4));
  const add = (days: readonly string[]) => save.mutateAsync({ holidays: [...holidays, ...days] });
  return (
    <Section
      title="Festivos"
      note="No cuentan como laborables en ningún plan."
      actions={
        <Button size="sm" icon={ClipboardList} onClick={() => setPasting(true)}>
          Pegar una lista
        </Button>
      }
    >
      <div className="grid gap-5">
        {[...years].map(([year, days]) => (
          <div key={year}>
            <h3 className="mb-2 text-base">{year}</h3>
            <ul className="flex flex-wrap gap-2">
              {days.map((day) => (
                <li
                  key={day}
                  className="flex items-center rounded-full border border-line ps-3 [&>button]:rounded-full"
                >
                  <span>
                    {WEEKDAYS[weekdayOf(day)]?.slice(0, 3)}, {dayMonth(day)}
                  </span>
                  <button
                    type="button"
                    aria-label={`Quitar el ${shortDate(day)}`}
                    className="grid size-8 place-items-center text-ink-2 hover:text-ink pointer-coarse:size-11"
                    onClick={() => save.mutate({ holidays: holidays.filter((one) => one !== day) })}
                  >
                    <X size={14} aria-hidden="true" />
                  </button>
                </li>
              ))}
            </ul>
          </div>
        ))}
        {!holidays.length && (
          <p className="text-ink-2">Aún no hay ninguno: solo se descuentan los fines de semana.</p>
        )}
        <AddHoliday onAdd={(day) => add([day])} />
      </div>
      {isPasting && (
        <PasteHolidays known={holidays} onClose={() => setPasting(false)} onSave={(days) => add(days)} />
      )}
    </Section>
  );
}

function AddHoliday({ onAdd }: { onAdd: (day: string) => Promise<unknown> }) {
  const [round, setRound] = useState(0);
  return (
    <Form
      key={round}
      className="flex flex-wrap items-end gap-2"
      onSubmit={async (values) => {
        await onAdd(values.required("day"));
        setRound((old) => old + 1);
      }}
    >
      <DateField name="day" label="Añadir un día" required missing="Elige el día." />
      <Button type="submit" icon={Plus}>
        Añadir
      </Button>
    </Form>
  );
}

function PasteHolidays({
  known,
  onClose,
  onSave,
}: {
  known: readonly string[];
  onClose: () => void;
  onSave: (days: string[]) => Promise<unknown>;
}) {
  const [text, setText] = useState("");
  const all = daysIn(text, Number(today().slice(0, 4)));
  const days = all.filter((day) => !known.includes(day));
  const repeated = all.length - days.length;
  return (
    <FormDialog
      title="Pegar una lista de festivos"
      description="Vale el texto de un correo o de una hoja: se reconocen las fechas y se ignora lo demás."
      submit={days.length ? `Añadir ${plural(days.length, "día")}` : "Añadir"}
      submitDisabled={!days.length}
      width="36rem"
      onClose={onClose}
      onSubmit={() => onSave(days)}
    >
      <TextArea
        name="text"
        label="Texto con las fechas"
        className="[&_textarea]:min-h-32"
        required
        value={text}
        onChange={(event) => setText(event.target.value)}
        placeholder="1 de enero de 2027, 6 de enero…"
      />
      <p aria-live="polite" className="text-pretty text-ink-2">
        {text.trim() &&
          (days.length
            ? `Se añadirán ${listed(days.map((day) => shortDate(day)))}.${repeated ? ` ${plural(repeated, "ya estaba", "ya estaban")}.` : ""}`
            : all.length
              ? "Todas esas fechas ya están."
              : "No se reconoce ninguna fecha.")}
      </p>
    </FormDialog>
  );
}

// ── Enlaces y copiloto ───────────────────────────────────────────────────

function Sharing() {
  const { allow_sharing } = useMe().workspace;
  const save = useSave(({ allow_sharing: isOn }) =>
    isOn ? "Se pueden crear enlaces públicos" : "Los enlaces públicos han dejado de funcionar",
  );
  return (
    <Section title="Enlaces públicos a informes">
      <Switch
        label="Permitir que se creen y se abran"
        checked={save.isPending ? Boolean(save.variables.allow_sharing) : allow_sharing}
        onChange={(isOn) => save.mutate({ allow_sharing: isOn })}
      />
      <p className="mt-2 max-w-[70ch] text-pretty text-ink-2">
        Al desactivarlos dejan de abrirse también los que ya existen. Si vuelves a activarlos, funcionan los
        que no hayan caducado.
      </p>
    </Section>
  );
}

const PROVIDERS: Record<string, string> = {
  anthropic: "Claude, de Anthropic",
  openai: "OpenAI",
  azure_openai: "Azure OpenAI",
};

function Engine() {
  const status = useQuery(q.assistant());
  const config = useQuery(q.config()).data;
  const provider = config && (PROVIDERS[config.ai_engine] ?? config.ai_engine);
  return (
    <Section title="Copiloto">
      <Loaded query={status}>
        {({ is_ai, model, problem }) =>
          problem ? (
            <State icon={<StatusIcon status="RED" size={18} label="No funciona:" />}>
              {provider} no responde: {problem} Mientras tanto contesta el motor incluido.
            </State>
          ) : is_ai ? (
            <State icon={<StatusIcon status="GREEN" size={18} label="Conectado:" />}>
              Conectado a {provider}
              {model && `, modelo ${model}`}. Para responder, las preguntas y los datos que hacen falta salen
              de este servidor hacia ese proveedor.
            </State>
          ) : (
            <State icon={<StatusIcon status="GREEN" size={18} label="Activo:" />}>
              Funciona con el motor incluido: contesta con tus datos y nada sale de este servidor. Para que
              también converse y redacte, configura un proveedor de IA en el servidor con
              {NBSP}
              <code className="font-mono text-sm">LLM_PROVIDER</code>.
            </State>
          )
        }
      </Loaded>
      {config && <p className="mt-4 text-ink-2 text-sm">Atalaya {config.version}</p>}
    </Section>
  );
}

const State = ({ icon, children }: { icon: ReactNode; children: ReactNode }) => (
  <p className="flex max-w-[70ch] items-start gap-2 text-pretty">
    <span className="mt-0.5 shrink-0">{icon}</span>
    <span>{children}</span>
  </p>
);
