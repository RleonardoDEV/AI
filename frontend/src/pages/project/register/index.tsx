import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { type ReactNode, useMemo, useState } from "react";
import { q } from "@/api/queries";
import type { Level, ProjectOut, RegisterKind, RegisterOut, RiskOut } from "@/api/schema";
import { cx } from "@/lib/cx";
import { today } from "@/lib/dates";
import { money, nearDate, plural, relativeDay, signed } from "@/lib/format";
import { IMPACT, LEVEL, REGISTER_STATUS, RISK_STATUS } from "@/lib/labels";
import { useParam } from "@/lib/params";
import { useProject } from "@/project/use";
import { Button } from "@/ui/button";
import { Switch } from "@/ui/form";
import { Bones, Empty, Loaded } from "@/ui/page";
import { LevelMark, Person, Tag } from "@/ui/status";
import { type Column, DataTable } from "@/ui/table";
import { TabButtons } from "@/ui/tabs";
import { EntryDot, EntrySheet, NewEntry, NewRisk, RiskSheet } from "./entries";

type View = "risks" | "issues" | "changes" | "decisions";
const KIND: Record<Exclude<View, "risks">, RegisterKind> = {
  issues: "ISSUE",
  changes: "CHANGE",
  decisions: "DECISION",
};
const LEVELS: readonly Level[] = ["LOW", "MEDIUM", "HIGH"];
const WEIGHT: Record<Level, number> = { LOW: 1, MEDIUM: 2, HIGH: 3 };

const isOpenRisk = (risk: RiskOut) => risk.status === "OPEN" || risk.status === "MITIGATING";
const isOpenEntry = (entry: RegisterOut) => entry.status === "OPEN" || entry.status === "IN_PROGRESS";
const exposure = (risk: RiskOut) =>
  risk.probability && risk.impact ? WEIGHT[risk.probability] * WEIGHT[risk.impact] : null;

export function Component() {
  const project = useProject();
  const risks = useQuery(q.risks(project.id));
  const register = useQuery(q.register(project.id));
  return (
    <Loaded query={risks} bones={<Bones rows={10} />}>
      {(all) => (
        <Loaded query={register} bones={<Bones rows={10} />}>
          {(entries) => <Register project={project} risks={all} entries={entries} />}
        </Loaded>
      )}
    </Loaded>
  );
}

function Register({
  project,
  risks,
  entries,
}: {
  project: ProjectOut;
  risks: readonly RiskOut[];
  entries: readonly RegisterOut[];
}) {
  const [asked, setView] = useParam("kind");
  const [item, setItem] = useParam("item");
  const [adding, setAdding] = useState(false);
  const risk = risks.find((one) => one.key === item);
  const entry = entries.find((one) => one.key === item);
  // Un enlace a un elemento concreto abre su apartado aunque no lo diga.
  const own = entry && (Object.keys(KIND) as (keyof typeof KIND)[]).find((key) => KIND[key] === entry.kind);
  const view = ((asked as View) || own) ?? "risks";
  const count = (kind: RegisterKind) => entries.filter((one) => one.kind === kind && isOpenEntry(one)).length;

  return (
    <>
      <TabButtons<View>
        label="Qué registro ver"
        value={view}
        onChange={(next) => setView(next === "risks" ? null : next)}
        items={[
          { value: "risks", label: "Riesgos", count: risks.filter(isOpenRisk).length },
          { value: "issues", label: "Incidencias", count: count("ISSUE") },
          { value: "changes", label: "Cambios", count: count("CHANGE") },
          { value: "decisions", label: "Decisiones", count: count("DECISION") },
        ]}
      />
      <div className="mt-5">
        {view === "risks" ? (
          <Risks project={project} risks={risks} item={item} onOpen={setItem} onAdd={() => setAdding(true)} />
        ) : (
          <Entries
            key={view}
            project={project}
            kind={KIND[view]}
            entries={entries.filter((one) => one.kind === KIND[view])}
            item={item}
            onOpen={setItem}
            onAdd={() => setAdding(true)}
          />
        )}
      </div>
      {risk && <RiskSheet key={risk.id} project={project} risk={risk} onClose={() => setItem(null)} />}
      {entry && <EntrySheet key={entry.id} project={project} entry={entry} onClose={() => setItem(null)} />}
      {adding &&
        (view === "risks" ? (
          <NewRisk project={project} onClose={() => setAdding(false)} />
        ) : (
          <NewEntry project={project} kind={KIND[view]} onClose={() => setAdding(false)} />
        ))}
    </>
  );
}

function Bar({
  summary,
  closed,
  showsClosed,
  onClosed,
  action,
}: {
  summary: ReactNode;
  closed: number;
  showsClosed: boolean;
  onClosed: (isOn: boolean) => void;
  action: ReactNode;
}) {
  return (
    <div className="mb-3 flex flex-wrap items-center gap-x-5 gap-y-2">
      <p className="me-auto text-ink-2">{summary}</p>
      {closed > 0 && (
        <Switch
          label={`Ver también ${plural(closed, "cerrado", "cerrados")}`}
          checked={showsClosed}
          onChange={onClosed}
        />
      )}
      {action}
    </div>
  );
}

/** Una fecha límite: en rojo y con palabras si ya ha pasado y sigue abierta. */
function Due({ date, isOpen }: { date: string | null; isOpen: boolean }) {
  if (!date) return <span className="text-ink-2">—</span>;
  const now = today();
  if (!isOpen || date >= now) return nearDate(date, now);
  return (
    <span className="font-[560] text-danger">
      {nearDate(date, now)}
      <span className="sr-only"> (vencida)</span>
    </span>
  );
}

function OpenLink({ isOpen, onOpen, children }: { isOpen: boolean; onOpen: () => void; children: string }) {
  return (
    <button
      type="button"
      className={cx("row-link py-1 text-start", !isOpen && "text-ink-2")}
      onClick={onOpen}
    >
      {children}
    </button>
  );
}

// ── Riesgos ─────────────────────────────────────────────────────────────

function Risks({
  project,
  risks,
  item,
  onOpen,
  onAdd,
}: {
  project: ProjectOut;
  risks: readonly RiskOut[];
  item: string;
  onOpen: (key: string) => void;
  onAdd: () => void;
}) {
  const [showsClosed, setClosed] = useState(false);
  const [cell, setCell] = useState<string | null>(null);
  const open = risks.filter(isOpenRisk);
  const shown = (showsClosed ? risks : open).filter(
    (risk) => !cell || `${risk.probability} ${risk.impact}` === cell,
  );
  const serious = open.filter((risk) => (exposure(risk) ?? 0) >= 6);
  const bare = serious.filter((risk) => !risk.mitigation).length;
  const unrated = open.filter((risk) => exposure(risk) === null).length;

  const columns = useMemo<Column<RiskOut>[]>(
    () => [
      {
        key: "risk",
        label: "Riesgo",
        className: "min-w-56 wrap-anywhere",
        sort: (risk) => risk.description,
        cell: (risk) => (
          <span className="flex items-start gap-2">
            <span className="pt-1.5">
              <EntryDot status={risk.status} />
            </span>
            <span className="min-w-0">
              <OpenLink isOpen={isOpenRisk(risk)} onOpen={() => onOpen(risk.key)}>
                {risk.description}
              </OpenLink>
              <span className="line-clamp-2 text-ink-2 text-sm">
                {risk.mitigation ?? (isOpenRisk(risk) ? "Sin plan de mitigación" : "")}
              </span>
            </span>
          </span>
        ),
      },
      {
        key: "exposure",
        label: "Exposición",
        sort: exposure,
        cell: (risk) =>
          risk.probability && risk.impact ? (
            <span className="flex items-center gap-2 whitespace-nowrap">
              <Score value={WEIGHT[risk.probability] * WEIGHT[risk.impact]} />
              <span className="text-ink-2 text-sm @max-3xl:hidden">
                {LEVEL[risk.probability]} × {IMPACT[risk.impact].toLowerCase()}
              </span>
            </span>
          ) : (
            <span className="text-ink-2">Sin valorar</span>
          ),
      },
      {
        key: "owner",
        label: "Responsable",
        from: "md",
        className: "max-w-44",
        sort: (risk) => risk.owner,
        cell: (risk) => <Person name={risk.owner} />,
      },
      {
        key: "status",
        label: "Estado",
        from: "lg",
        sort: (risk) => RISK_STATUS[risk.status],
        cell: (risk) => RISK_STATUS[risk.status],
      },
      {
        key: "due",
        label: "Revisar antes de",
        from: "lg",
        isNumber: true,
        sort: (risk) => risk.due_date,
        cell: (risk) => <Due date={risk.due_date} isOpen={isOpenRisk(risk)} />,
      },
    ],
    [onOpen],
  );

  const action = project.can_edit && (
    <Button variant="primary" icon={Plus} onClick={onAdd}>
      Nuevo riesgo
    </Button>
  );
  if (!risks.length) {
    return (
      <Empty title="No hay riesgos anotados" action={action}>
        Anota lo que puede torcerse, con su probabilidad y su impacto: entra en la previsión de fechas y en la
        salud del proyecto.
      </Empty>
    );
  }
  return (
    <>
      <Bar
        summary={
          serious.length
            ? `${plural(serious.length, "riesgo grave abierto", "riesgos graves abiertos")}${
                bare ? `, ${bare === serious.length ? "sin" : `${bare} sin`} plan de mitigación` : ""
              }.`
            : `${plural(open.length, "riesgo abierto", "riesgos abiertos")}, ninguno grave.`
        }
        closed={risks.length - open.length}
        showsClosed={showsClosed}
        onClosed={setClosed}
        action={action}
      />
      <div className="grid gap-x-10 gap-y-6 lg:grid-cols-[15.5rem_minmax(0,1fr)]">
        <div>
          <Matrix risks={open} value={cell} onChange={setCell} />
          {unrated > 0 && (
            <p className="mt-3 text-ink-2 text-sm">{plural(unrated, "riesgo", "riesgos")} sin valorar.</p>
          )}
        </div>
        {shown.length ? (
          <DataTable
            label="Riesgos"
            rows={shown}
            columns={columns}
            rowKey={(risk) => risk.id}
            initial={{ key: "exposure", down: true }}
            isOn={(risk) => risk.key === item}
          />
        ) : (
          <Empty title="Ningún riesgo aquí" compact>
            {cell ? "Elige otra casilla o quita la selección." : "Los que hay están cerrados."}
          </Empty>
        )}
      </div>
    </>
  );
}

const HEAT: Record<number, number> = { 1: 0, 2: 2, 3: 3, 4: 5, 6: 7, 9: 9 };

function Score({ value }: { value: number }) {
  const step = HEAT[value] ?? 0;
  return (
    <span
      className="tnum inline-grid h-5.5 min-w-7 place-items-center rounded-sm font-[620] text-sm forced-color-adjust-none"
      style={{ background: `var(--h${step})`, color: `var(--on-h${step})` }}
    >
      {value}
    </span>
  );
}

/** Probabilidad por impacto. Cada casilla dice cuántos hay y, al pulsarla, los filtra. */
function Matrix({
  risks,
  value,
  onChange,
}: {
  risks: readonly RiskOut[];
  value: string | null;
  onChange: (cell: string | null) => void;
}) {
  return (
    <fieldset className="grid grid-cols-[auto_repeat(3,minmax(0,1fr))] gap-0.5 text-sm max-lg:max-w-72">
      <legend className="mb-2 font-[600] text-base">Riesgos abiertos</legend>
      {[...LEVELS].reverse().map((probability) => (
        <div key={probability} className="contents">
          <span className="flex items-center justify-end pe-1.5 text-ink-2">{LEVEL[probability]}</span>
          {LEVELS.map((impact) => {
            const key = `${probability} ${impact}`;
            const step = HEAT[WEIGHT[probability] * WEIGHT[impact]] ?? 0;
            const count = risks.filter(
              (risk) => risk.probability === probability && risk.impact === impact,
            ).length;
            return (
              <button
                key={key}
                type="button"
                aria-pressed={value === key}
                aria-label={`${plural(count, "riesgo", "riesgos")} de probabilidad ${LEVEL[probability].toLowerCase()} e impacto ${IMPACT[impact].toLowerCase()}`}
                disabled={!count && value !== key}
                className="tnum grid h-13 place-items-center rounded-sm font-[640] text-md outline-offset-1 forced-color-adjust-none enabled:hover:brightness-95 aria-pressed:outline-2 aria-pressed:outline-ink"
                style={{ background: `var(--h${step})`, color: `var(--on-h${step})` }}
                onClick={() => onChange(value === key ? null : key)}
              >
                {count || ""}
              </button>
            );
          })}
        </div>
      ))}
      <span />
      {LEVELS.map((impact) => (
        <span key={impact} className="pt-0.5 text-center text-ink-2">
          {IMPACT[impact]}
        </span>
      ))}
      <span className="col-span-4 pt-1 text-ink-2">
        De abajo arriba, la probabilidad; de izquierda a derecha, el impacto.
        {value && (
          <button
            type="button"
            className="ms-1.5 text-accent underline underline-offset-2"
            onClick={() => onChange(null)}
          >
            Ver todos
          </button>
        )}
      </span>
    </fieldset>
  );
}

// ── Incidencias, cambios y decisiones ───────────────────────────────────

const NAME: Record<RegisterKind, string> = { ISSUE: "Incidencia", CHANGE: "Cambio", DECISION: "Decisión" };
const ADD: Record<RegisterKind, string> = {
  ISSUE: "Nueva incidencia",
  CHANGE: "Nuevo cambio",
  DECISION: "Nueva decisión",
};
const NOTHING: Record<RegisterKind, { title: string; text: string }> = {
  ISSUE: {
    title: "No hay incidencias anotadas",
    text: "Aquí van los problemas que ya han ocurrido y hay que resolver.",
  },
  CHANGE: {
    title: "No hay cambios de alcance",
    text: "Anota lo que se pide de más, con los días y el dinero que cuesta: así se ve cuánto ha crecido el proyecto.",
  },
  DECISION: {
    title: "No hay decisiones anotadas",
    text: "Anota lo que está pendiente de decidir, quién decide y antes de cuándo.",
  },
};

function Entries({
  project,
  kind,
  entries,
  item,
  onOpen,
  onAdd,
}: {
  project: ProjectOut;
  kind: RegisterKind;
  entries: readonly RegisterOut[];
  item: string;
  onOpen: (key: string) => void;
  onAdd: () => void;
}) {
  const open = entries.filter(isOpenEntry);
  const [showsClosed, setClosed] = useState(open.length === 0);
  const now = today();
  const columns = useMemo<Column<RegisterOut>[]>(() => {
    const first: Column<RegisterOut> = {
      key: "title",
      label: NAME[kind],
      className: "min-w-52 wrap-anywhere",
      sort: (entry) => entry.title,
      cell: (entry) => (
        <span className="flex items-start gap-2">
          <span className="pt-1.5">
            <EntryDot status={entry.status} />
          </span>
          <span className="min-w-0">
            <OpenLink isOpen={isOpenEntry(entry)} onOpen={() => onOpen(entry.key)}>
              {entry.title}
            </OpenLink>
            {(entry.from_customer || entry.reopened > 0) && (
              <span className="flex flex-wrap gap-1.5 pb-1">
                {entry.from_customer && <Tag>Cliente</Tag>}
                {entry.reopened > 0 && <Tag tone="warning">Reabierta</Tag>}
              </span>
            )}
          </span>
        </span>
      ),
    };
    const owner: Column<RegisterOut> = {
      key: "owner",
      label: "Responsable",
      from: "md",
      className: "max-w-44",
      sort: (entry) => entry.owner,
      cell: (entry) => <Person name={entry.owner} />,
    };
    const status: Column<RegisterOut> = {
      key: "status",
      label: "Estado",
      from: "sm",
      sort: (entry) => REGISTER_STATUS[entry.status],
      cell: (entry) => REGISTER_STATUS[entry.status],
    };
    const raised: Column<RegisterOut> = {
      key: "raised",
      label: kind === "DECISION" ? "Planteada" : "Abierta",
      from: "lg",
      isNumber: true,
      sort: (entry) => entry.raised_on,
      cell: (entry) => (entry.raised_on ? relativeDay(entry.raised_on, now) : "—"),
    };
    const due: Column<RegisterOut> = {
      key: "due",
      label: "Fecha límite",
      isNumber: true,
      sort: (entry) => entry.due_date,
      cell: (entry) => <Due date={entry.due_date} isOpen={isOpenEntry(entry)} />,
    };
    if (kind === "ISSUE") {
      const severity: Column<RegisterOut> = {
        key: "severity",
        label: "Gravedad",
        sort: (entry) => (entry.severity ? WEIGHT[entry.severity] : null),
        cell: (entry) => <LevelMark level={entry.severity} />,
      };
      return [first, severity, owner, status, raised, due];
    }
    if (kind === "CHANGE") {
      const days: Column<RegisterOut> = {
        key: "days",
        label: "Días",
        isNumber: true,
        sort: (entry) => entry.impact_days,
        cell: (entry) => (entry.impact_days === null ? "—" : signed(entry.impact_days, "count")),
      };
      const cost: Column<RegisterOut> = {
        key: "cost",
        label: "Coste",
        isNumber: true,
        sort: (entry) => entry.impact_cost,
        cell: (entry) => (entry.impact_cost === null ? "—" : money(entry.impact_cost, project.currency)),
      };
      return [first, days, cost, owner, status, raised];
    }
    return [first, owner, status, raised, due];
  }, [kind, now, onOpen, project.currency]);

  const action = project.can_edit && (
    <Button variant="primary" icon={Plus} onClick={onAdd}>
      {ADD[kind]}
    </Button>
  );
  if (!entries.length) {
    return (
      <Empty title={NOTHING[kind].title} action={action}>
        {NOTHING[kind].text}
      </Empty>
    );
  }
  const shown = showsClosed ? entries : open;
  return (
    <>
      <Bar
        summary={summaryOf(kind, entries, project.currency, now)}
        closed={entries.length - open.length}
        showsClosed={showsClosed}
        onClosed={setClosed}
        action={action}
      />
      {shown.length ? (
        <DataTable
          label={NOTHING[kind].title}
          rows={shown}
          columns={columns}
          rowKey={(entry) => entry.id}
          initial={
            kind === "ISSUE"
              ? { key: "severity", down: true }
              : { key: kind === "CHANGE" ? "raised" : "due", down: false }
          }
          isOn={(entry) => entry.key === item}
        />
      ) : (
        <Empty title="Todo resuelto" compact>
          No queda nada abierto en este registro.
        </Empty>
      )}
    </>
  );
}

/** Lo importante de cada registro en una frase. */
function summaryOf(
  kind: RegisterKind,
  entries: readonly RegisterOut[],
  currency: string,
  now: string,
): string {
  const open = entries.filter(isOpenEntry);
  if (kind === "ISSUE") {
    const high = open.filter((entry) => entry.severity === "HIGH").length;
    return `${plural(open.length, "incidencia abierta", "incidencias abiertas")}${high ? `, ${high} de gravedad alta` : ""}.`;
  }
  if (kind === "CHANGE") {
    const total = (of: readonly RegisterOut[], key: "impact_days" | "impact_cost") =>
      of.reduce((sum, entry) => sum + (entry[key] ?? 0), 0);
    const accepted = entries.filter((entry) => entry.status === "RESOLVED");
    const parts = [
      open.length
        ? `${plural(open.length, "cambio sin resolver suma", "cambios sin resolver suman")} ${plural(total(open, "impact_days"), "día")} y ${money(total(open, "impact_cost"), currency)}.`
        : "No hay cambios sin resolver.",
      accepted.length
        ? `Los aceptados: ${plural(total(accepted, "impact_days"), "día")} y ${money(total(accepted, "impact_cost"), currency)}.`
        : "",
    ];
    return parts.join(" ").trim();
  }
  const late = open.filter((entry) => entry.due_date && entry.due_date < now);
  const customer = late.filter((entry) => entry.from_customer).length;
  if (late.length) {
    return `${plural(late.length, "decisión fuera de plazo", "decisiones fuera de plazo")}${customer ? `, ${late.length === 1 ? "" : customer === late.length ? "todas " : `${customer} `}del cliente` : ""}.`;
  }
  return `${plural(open.length, "decisión pendiente", "decisiones pendientes")}, ninguna fuera de plazo.`;
}
