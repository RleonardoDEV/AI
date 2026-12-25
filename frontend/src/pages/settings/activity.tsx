import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import { Link } from "react-router";
import { q } from "@/api/queries";
import type { ActivityOut } from "@/api/schema";
import { today } from "@/lib/dates";
import { capital, clock, localDate, relativeDay } from "@/lib/format";
import { useParam } from "@/lib/params";
import { FilterSelect } from "@/ui/form";
import { Empty, Loaded } from "@/ui/page";
import { sayWhat, whereOf } from "./actions";
import { AdminOnly } from "./parts";

const MOST = 200;

/** Quién hizo qué y cuándo, sin el contenido: eso no se guarda. */
export function Component() {
  return (
    <AdminOnly>
      <Activity />
    </AdminOnly>
  );
}

const names = (values: (string | null)[]) =>
  [...new Set(values.filter((value) => value !== null))]
    .sort((a, b) => a.localeCompare(b, "es"))
    .map((value) => ({ value, label: value }));

function Activity() {
  const activity = useQuery(q.activity(MOST));
  const users = useQuery(q.users()).data;
  const [person, setPerson] = useParam("person");
  const [project, setProject] = useParam("project");
  const all = activity.data ?? [];
  const nameOf = useMemo(() => {
    const known = new Map(users?.map((user) => [user.id, user.name]));
    return (id: unknown) => known.get(String(id)) ?? null;
  }, [users]);

  return (
    <div className="max-w-4xl">
      <div className="mb-5 flex flex-wrap items-center gap-2">
        <FilterSelect
          label="Todas las personas"
          value={person}
          onChange={setPerson}
          options={names(all.map((entry) => entry.user))}
        />
        <FilterSelect
          label="Todos los proyectos"
          value={project}
          onChange={setProject}
          options={names(all.map((entry) => entry.project))}
        />
        <p className="text-ink-2">Las últimas {MOST} entradas, de la más reciente a la más antigua.</p>
      </div>
      <Loaded query={activity}>
        {(entries) => {
          const shown = entries.filter(
            (entry) => (!person || entry.user === person) && (!project || entry.project === project),
          );
          if (!shown.length) {
            return <Empty title="Nada con ese filtro">Prueba con otra persona u otro proyecto.</Empty>;
          }
          return (
            <div className="grid gap-7">
              {[...Map.groupBy(shown, (entry) => localDate(entry.at))].map(([day, own]) => (
                <section key={day}>
                  <h2 className="mb-1.5 text-base">{capital(relativeDay(day, today()))}</h2>
                  <ol className="border-line border-t">
                    {own.map((entry) => (
                      <Entry key={entry.id} entry={entry} nameOf={nameOf} />
                    ))}
                  </ol>
                </section>
              ))}
            </div>
          );
        }}
      </Loaded>
    </div>
  );
}

function Entry({ entry, nameOf }: { entry: ActivityOut; nameOf: (id: unknown) => string | null }) {
  const to = whereOf(entry);
  return (
    <li className="grid grid-cols-[3.25rem_minmax(0,1fr)] gap-x-3 border-line border-b py-2 leading-snug">
      <time dateTime={entry.at} className="tnum text-end text-ink-2">
        {clock(entry.at)}
      </time>
      <p className="text-pretty">
        <span className="font-[560]">{entry.user}</span> {sayWhat(entry, nameOf)}
        {entry.project && to && (
          <>
            {" · "}
            <Link to={to} className="underline decoration-line-2 underline-offset-3 hover:decoration-current">
              {entry.project}
            </Link>
          </>
        )}
      </p>
    </li>
  );
}
