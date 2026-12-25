import { useQuery } from "@tanstack/react-query";
import { UserPlus } from "lucide-react";
import { useState } from "react";
import { q } from "@/api/queries";
import type { PersonLoadOut, ProjectOut, ResourceOut } from "@/api/schema";
import { cx } from "@/lib/cx";
import { today } from "@/lib/dates";
import { dayMonth, listed, nearDate, number, plural } from "@/lib/format";
import { useParam } from "@/lib/params";
import { useProject } from "@/project/use";
import { Button } from "@/ui/button";
import { Segmented } from "@/ui/form";
import { Bones, Empty, Loaded } from "@/ui/page";
import { Avatar, Tag } from "@/ui/status";
import { AddPerson, PersonSheet } from "./person";

/** Por encima de esto no cabe en la semana, aunque se apriete. */
const TOO_MUCH = 110;

export function Component() {
  const project = useProject();
  const [weeks, setWeeks] = useState<"8" | "12" | "20">("12");
  const team = useQuery({ ...q.team(project.id, Number(weeks)), placeholderData: (before) => before });
  const resources = useQuery(q.resources(project.id));
  return (
    <Loaded query={team} bones={<Bones rows={8} />}>
      {(load) => (
        <Team
          project={project}
          load={load}
          resources={resources.data ?? []}
          controls={
            <Segmented
              label="Cuántas semanas"
              value={weeks}
              onChange={setWeeks}
              options={[
                { value: "8", label: "8 semanas" },
                { value: "12", label: "12" },
                { value: "20", label: "20" },
              ]}
            />
          }
        />
      )}
    </Loaded>
  );
}

function Team({
  project,
  load,
  resources,
  controls,
}: {
  project: ProjectOut;
  load: readonly PersonLoadOut[];
  resources: readonly ResourceOut[];
  controls: React.ReactNode;
}) {
  const [item, setItem] = useParam("item");
  const [adding, setAdding] = useState(false);
  const now = today();
  const action = project.can_edit && (
    <Button variant="primary" icon={UserPlus} onClick={() => setAdding(true)}>
      Añadir persona
    </Button>
  );
  const dialogs = (
    <>
      {item && (
        <PersonSheet
          key={item}
          project={project}
          name={item}
          person={resources.find((one) => one.name === item)}
          load={load.find((one) => one.name === item)}
          onClose={() => setItem(null)}
          onRename={setItem}
        />
      )}
      {adding && <AddPerson project={project} onClose={() => setAdding(false)} />}
    </>
  );
  if (!load.length) {
    return (
      <>
        <Empty title="Todavía no hay equipo" action={action}>
          Añade a quienes trabajan en el proyecto con su dedicación y sus ausencias: con eso se sabe quién va
          sobrecargado y qué fechas son posibles.
        </Empty>
        {dialogs}
      </>
    );
  }
  const weeks = load[0]?.weeks ?? [];
  return (
    <>
      <div className="mb-4 flex flex-wrap items-center gap-x-5 gap-y-3">
        <p className="me-auto max-w-[70ch]">{summaryOf(load, now)}</p>
        {controls}
        {action}
      </div>
      {/* biome-ignore lint/a11y/noNoninteractiveTabindex: con el teclado también hay que poder desplazarla */}
      <section aria-label="Carga de trabajo por semana" tabIndex={0} className="scroll-x">
        <table className="w-full border-separate border-spacing-0.5">
          <caption className="sr-only">
            Porcentaje de la capacidad de cada persona ocupado cada semana por el trabajo que queda.
          </caption>
          <thead>
            <tr className="text-ink-2 text-sm">
              <th scope="col" className="sticky start-0 z-1 bg-surface pb-1 text-start font-normal">
                Persona
              </th>
              {weeks.map((week) => (
                <th key={week.start} scope="col" className="tnum min-w-12 pb-1 text-center font-normal">
                  <span className="sr-only">Semana del </span>
                  {dayMonth(week.start)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {load.map((person) => (
              <tr key={person.name}>
                <th
                  scope="row"
                  className="sticky start-0 z-1 w-64 min-w-48 bg-surface py-1 pe-4 text-start font-normal max-sm:min-w-36"
                >
                  <button
                    type="button"
                    className="flex w-full items-center gap-2.5 text-start hover:underline"
                    onClick={() => setItem(person.name)}
                  >
                    <span className="max-sm:hidden">
                      <Avatar name={person.name} size={28} />
                    </span>
                    <span className="min-w-0">
                      <span className="block truncate font-[560]">{person.name}</span>
                      <span className="block truncate text-ink-2 text-sm">{lineOf(person)}</span>
                    </span>
                  </button>
                </th>
                {person.weeks.map((week) => (
                  <Cell key={week.start} week={week} person={person} />
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </section>
      <ul className="mt-4 flex flex-wrap items-center gap-x-5 gap-y-1.5 text-ink-2 text-sm">
        <li className="flex items-center gap-2">
          <span className="flex gap-0.5">
            {[0, 3, 6, 9].map((step) => (
              <i key={step} className="h-3 w-5 rounded-sm" style={{ background: `var(--h${step})` }} />
            ))}
          </span>
          Porcentaje de su tiempo ocupado
        </li>
        <li className="flex items-center gap-2">
          <i className="h-3 w-5 rounded-sm bg-critical" />
          Más de lo que cabe en la semana
        </li>
        <li className="flex items-center gap-2">
          <Away className="h-3 w-5 rounded-sm" />
          Fuera
        </li>
      </ul>
      {dialogs}
    </>
  );
}

function lineOf(person: PersonLoadOut): string {
  if (!person.in_team) return "Tiene tareas, pero no está en el equipo";
  return [person.role, person.allocation_pct !== null && `${number(person.allocation_pct)} %`]
    .filter(Boolean)
    .join(" · ");
}

/** Rayado: no es poca carga, es que esa semana no está. */
function Away({ className }: { className?: string }) {
  return (
    <span
      aria-hidden="true"
      className={cx("block border border-line-2", className)}
      style={{
        backgroundImage: "repeating-linear-gradient(135deg, transparent 0 4px, var(--line-2) 4px 5px)",
      }}
    />
  );
}

function Cell({ week, person }: { week: PersonLoadOut["weeks"][number]; person: PersonLoadOut }) {
  const { load_pct, hours, capacity } = week;
  const about = `${person.name}, semana del ${dayMonth(week.start)}: ${
    capacity === 0 ? "fuera" : `${plural(Math.round(hours), "hora")} de ${number(capacity)}`
  }`;
  if (capacity === 0) {
    return (
      <td title={about} className="relative h-11 p-0">
        <Away className="absolute inset-0 rounded-sm" />
        {/* Con trabajo asignado en una semana en la que no está, el problema es mayor. */}
        <span className={cx("sr-only", hours > 0 && "not-sr-only absolute inset-0 grid place-items-center")}>
          {hours > 0 ? <Tag tone="critical">{number(hours)} h</Tag> : "Fuera"}
        </span>
      </td>
    );
  }
  const pct = load_pct ?? 0;
  const isOver = pct > TOO_MUCH;
  const step = Math.min(9, Math.floor((Math.min(pct, 100) / 100) * 9.99));
  const [fill, ink] = isOver
    ? ["var(--critical)", "var(--on-critical)"]
    : pct < 0.5
      ? ["var(--sunken)", "var(--ink-2)"]
      : [`var(--h${step})`, `var(--on-h${step})`];
  return (
    <td title={about} className="p-0">
      <span
        className="tnum grid h-11 place-items-center rounded-sm text-sm forced-color-adjust-none"
        style={{ background: fill, color: ink, fontWeight: isOver ? 640 : undefined }}
      >
        {pct < 0.5 ? <span className="sr-only">libre</span> : `${Math.round(pct)}`}
        {isOver && <span className="sr-only"> (sobrecarga)</span>}
      </span>
    </td>
  );
}

/** Quién no llega, quién falta y quién va suelto. */
function summaryOf(load: readonly PersonLoadOut[], now: string): string {
  const over = load.filter((person) => (person.peak_pct ?? 0) > TOO_MUCH);
  const away = load
    .flatMap((person) => person.absences.map((absence) => ({ name: person.name, ...absence })))
    .filter((absence) => absence.end >= now)
    .sort((a, b) => a.start.localeCompare(b.start));
  const outside = load.filter((person) => !person.in_team && person.open_tasks > 0);
  const parts = [
    over.length
      ? `${listed(over.map((person) => person.name))} ${over.length === 1 ? "tiene" : "tienen"} alguna semana con más trabajo del que cabe.`
      : "Nadie tiene más trabajo del que cabe en su semana.",
    away[0]
      ? `${away[0].name} falta del ${nearDate(away[0].start, now)} al ${nearDate(away[0].end, now)}${
          away.length > 1 ? ` y hay ${plural(away.length - 1, "ausencia")} más.` : "."
        }`
      : "",
    outside.length
      ? `${listed(outside.map((person) => person.name))} ${outside.length === 1 ? "tiene" : "tienen"} tareas sin estar en el equipo.`
      : "",
  ];
  return parts.filter(Boolean).join(" ");
}
