import { useQuery } from "@tanstack/react-query";
import { ChevronDown } from "lucide-react";
import { useId, useState } from "react";
import { q } from "@/api/queries";
import type { ProjectOut } from "@/api/schema";
import { cx } from "@/lib/cx";
import { fold, plural } from "@/lib/format";
import { useParam } from "@/lib/params";
import { Button } from "@/ui/button";
import { inputClass } from "@/ui/form";
import { Popover } from "@/ui/menu";

const SEARCH_FROM = 9;

/** Los proyectos elegidos en la dirección: así un panel filtrado se puede enlazar. */
export function useProjectFilter(): [string[], (ids: readonly string[]) => void] {
  const [value, set] = useParam("project");
  return [value ? value.split(",") : [], (ids) => set(ids.join(",") || null)];
}

export function usePickedNames(ids: readonly string[]): string {
  const projects = useQuery(q.projects(false)).data ?? [];
  if (!ids.length) return "Todos los proyectos";
  const names = projects.filter((project) => ids.includes(project.id)).map((project) => project.name);
  return names.length === 1 ? (names[0] ?? "") : `${ids.length} proyectos`;
}

/** Filtro de proyectos sobre un panel, unos indicadores o una lista de informes. */
export function ProjectFilter({
  value,
  onChange,
}: {
  value: readonly string[];
  onChange: (ids: string[]) => void;
}) {
  const text = usePickedNames(value);
  return (
    <Popover
      label="Proyectos"
      align="end"
      trigger={
        <button
          type="button"
          className={cx(
            "inline-flex min-h-control max-w-60 items-center gap-1.5 rounded-md border bg-surface px-2.5 hover:bg-[color-mix(in_oklab,var(--surface)_95%,var(--ink))]",
            value.length ? "border-accent font-[560]" : "border-field",
          )}
        >
          <span className="truncate">{text}</span>
          <ChevronDown size={14} aria-hidden="true" className="shrink-0 text-ink-2" />
        </button>
      }
    >
      <ProjectChecks value={value} onChange={onChange} />
      {value.length > 0 && (
        <Button size="sm" variant="quiet" className="mt-2 -ms-1" onClick={() => onChange([])}>
          Ver todos los proyectos
        </Button>
      )}
    </Popover>
  );
}

/** Casillas con los proyectos. Con `name` se envían con el formulario. */
export function ProjectChecks({
  value,
  onChange,
  name,
  className,
}: {
  value: readonly string[];
  onChange: (ids: string[]) => void;
  name?: string;
  className?: string;
}) {
  const projects = useQuery(q.projects(false)).data ?? [];
  const [text, setText] = useState("");
  const wanted = fold(text);
  const shown = projects.filter((project) =>
    fold(`${project.name} ${project.code} ${project.client}`).includes(wanted),
  );
  return (
    <div className={cx("grid min-w-60 gap-2", className)}>
      {projects.length >= SEARCH_FROM && (
        <input
          type="search"
          aria-label="Buscar un proyecto"
          placeholder="Buscar"
          autoComplete="off"
          className={inputClass}
          value={text}
          onChange={(event) => setText(event.target.value)}
        />
      )}
      <ul className="grid max-h-72 gap-0.5 overflow-y-auto overscroll-contain">
        {shown.map((project) => (
          <Check
            key={project.id}
            project={project}
            name={name}
            isOn={value.includes(project.id)}
            onChange={(isOn) =>
              onChange(isOn ? [...value, project.id] : value.filter((id) => id !== project.id))
            }
          />
        ))}
      </ul>
      {!shown.length && <p className="text-ink-2">Ningún proyecto coincide.</p>}
    </div>
  );
}

function Check({
  project,
  name,
  isOn,
  onChange,
}: {
  project: ProjectOut;
  name: string | undefined;
  isOn: boolean;
  onChange: (isOn: boolean) => void;
}) {
  const id = useId();
  return (
    <li className="flex min-h-8 items-center gap-2.5 rounded-sm px-1.5 hover:bg-hover">
      <input
        id={id}
        type="checkbox"
        name={name}
        value={project.id}
        className="size-4 shrink-0 accent-accent"
        checked={isOn}
        onChange={(event) => onChange(event.target.checked)}
      />
      <label htmlFor={id} className="flex-1 cursor-pointer py-1">
        {project.name}
      </label>
    </li>
  );
}

/** «Todo el espacio, 3 proyectos o el nombre del único», para escribirlo en una frase. */
export const scopeText = (names: readonly string[]) =>
  !names.length
    ? "Toda la cartera"
    : names.length === 1
      ? (names[0] ?? "")
      : plural(names.length, "proyecto");
