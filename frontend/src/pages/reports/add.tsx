import { useQuery } from "@tanstack/react-query";
import { ChartColumn, Gauge, Heading, type LucideIcon, ShieldCheck, Text, TextQuote } from "lucide-react";
import { type ReactNode, useState } from "react";
import { q } from "@/api/queries";
import type { BlockIn, CatalogKpiOut } from "@/api/schema";
import { Button } from "@/ui/button";
import { Dialog, useClose } from "@/ui/dialog";
import { Loaded } from "@/ui/page";

export type Recipe = BlockIn["recipe"];
export type Choice = Recipe | "heading" | "text" | "kpis" | "chart";

/** Todo lo que se puede meter en un informe: lo que escribe una persona y lo que sale de los datos. */
export function AddDialog({
  isPortfolio,
  onChoose,
  onClose,
}: {
  isPortfolio: boolean;
  onChoose: (choice: Choice) => void;
  onClose: () => void;
}) {
  const catalog = useQuery(q.reportCatalog());
  return (
    <Dialog title="Añadir al informe" width="50rem" onClose={onClose}>
      <div className="grid gap-6">
        <Group title="Escrito por ti">
          <Pick icon={Heading} name="Título" text="Abre un apartado." onPick={() => onChoose("heading")} />
          <Pick
            icon={Text}
            name="Texto"
            text="Un párrafo o los que quieras."
            onPick={() => onChoose("text")}
          />
        </Group>
        <Group title="Cifras y gráficos">
          <Pick
            icon={ChartColumn}
            name="Gráfico o tabla"
            text="De la galería, descrito con palabras o a medida."
            onPick={() => onChoose("chart")}
          />
          <Pick icon={Gauge} name="Indicadores" text="Hasta ocho KPI." onPick={() => onChoose("kpis")} />
          <Pick
            icon={ShieldCheck}
            name="Salud"
            text={isPortfolio ? "El estado de cada proyecto por dimensión." : "Qué va mal y por qué."}
            onPick={() => onChoose({ kind: "health" })}
          />
        </Group>
        <Loaded query={catalog}>
          {({ topics }) => (
            <Group title="Apartados redactados con los datos">
              {topics
                .filter((topic) => topic.scopes.includes(isPortfolio ? "portfolio" : "project"))
                .map((topic) => (
                  <Pick
                    key={topic.key}
                    icon={TextQuote}
                    name={topic.name}
                    text={topic.description}
                    onPick={() => onChoose({ kind: "topic", topic: topic.key })}
                  />
                ))}
            </Group>
          )}
        </Loaded>
      </div>
    </Dialog>
  );
}

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <h2 className="mb-1 text-base">{title}</h2>
      <ul className="-mx-2 grid gap-x-3 sm:grid-cols-2">{children}</ul>
    </section>
  );
}

function Pick({
  icon: Icon,
  name,
  text,
  onPick,
}: {
  icon: LucideIcon;
  name: string;
  text: string;
  onPick: () => void;
}) {
  const close = useClose();
  return (
    <li>
      <button
        type="button"
        className="flex w-full gap-2.5 rounded-md px-2 py-2 text-start hover:bg-hover"
        onClick={() => {
          onPick();
          close(true);
        }}
      >
        <Icon size={17} strokeWidth={1.75} aria-hidden="true" className="mt-0.5 shrink-0 text-ink-2" />
        <span className="min-w-0">
          <span className="block font-[560]">{name}</span>
          <span className="block text-pretty text-ink-2 text-sm">{text}</span>
        </span>
      </button>
    </li>
  );
}

const MOST = 8;
const USUAL = ["progress", "delay_probability", "spi", "cpi"];

/** Qué indicadores lleva la tira, en el orden en que se marcan. */
export function KpisDialog({
  initial = USUAL,
  action,
  onSave,
  onClose,
}: {
  initial?: readonly string[];
  action: string;
  onSave: (keys: string[]) => void;
  onClose: () => void;
}) {
  const catalog = useQuery(q.kpiCatalog());
  const [keys, setKeys] = useState<readonly string[]>(initial);
  const isFull = keys.length >= MOST;
  return (
    <Dialog
      title="Elegir indicadores"
      description={`Hasta ${MOST}. Salen en el orden en que los marques.`}
      width="44rem"
      onClose={onClose}
      isDirty={() => keys.join() !== initial.join()}
      footer={<Finish label={action} disabled={!keys.length} onFinish={() => onSave([...keys])} />}
    >
      <Loaded query={catalog}>
        {(items) => (
          <div className="grid gap-x-8 gap-y-5 sm:grid-cols-2">
            {[...Map.groupBy(items, (item) => item.category)].map(([category, kpis]) => (
              <fieldset key={category} className="min-w-0">
                <legend className="mb-1 font-[620]">{category}</legend>
                {kpis.map((kpi) => (
                  <Kpi
                    key={kpi.key}
                    kpi={kpi}
                    place={keys.indexOf(kpi.key)}
                    disabled={isFull && !keys.includes(kpi.key)}
                    onChange={(isOn) =>
                      setKeys(isOn ? [...keys, kpi.key] : keys.filter((key) => key !== kpi.key))
                    }
                  />
                ))}
              </fieldset>
            ))}
          </div>
        )}
      </Loaded>
    </Dialog>
  );
}

function Kpi({
  kpi,
  place,
  disabled,
  onChange,
}: {
  kpi: CatalogKpiOut;
  place: number;
  disabled: boolean;
  onChange: (isOn: boolean) => void;
}) {
  return (
    <label className="flex min-h-8 cursor-pointer items-center gap-2.5 rounded-sm px-1.5 hover:bg-hover has-disabled:cursor-not-allowed has-disabled:opacity-50">
      <input
        type="checkbox"
        className="size-4 shrink-0 accent-accent"
        checked={place >= 0}
        disabled={disabled}
        onChange={(event) => onChange(event.target.checked)}
      />
      <span className="flex-1 py-1">{kpi.name}</span>
      {place >= 0 && <span className="tnum text-ink-2 text-sm">{place + 1}.º</span>}
    </label>
  );
}

function Finish({ label, disabled, onFinish }: { label: string; disabled: boolean; onFinish: () => void }) {
  const close = useClose();
  return (
    <>
      <Button onClick={() => close()}>Cancelar</Button>
      <Button
        variant="primary"
        disabled={disabled}
        onClick={() => {
          onFinish();
          close(true);
        }}
      >
        {label}
      </Button>
    </>
  );
}
