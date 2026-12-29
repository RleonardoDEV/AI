import { keepPreviousData, useQuery } from "@tanstack/react-query";
import {
  BookOpenText,
  ClipboardList,
  CornerDownLeft,
  FilePlus2,
  FileText,
  FolderPlus,
  LayoutDashboard,
  type LucideIcon,
  MessagesSquare,
  SquareCheck,
  Target,
  TriangleAlert,
  UserRound,
} from "lucide-react";
import { useDeferredValue, useEffect, useId, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { q } from "@/api/queries";
import type { SearchOut } from "@/api/schema";
import { cx } from "@/lib/cx";
import { bestMatches } from "@/lib/format";
import { useMe } from "@/session";
import { StatusIcon } from "@/ui/icons";
import { useModal } from "@/ui/modals";
import { FOLLOW, HOME, SETTINGS, sectionsFor } from "./places";
import { askAssistant, paletteOpen } from "./ui";

interface Result {
  id: string;
  title: string;
  detail?: string;
  icon: LucideIcon;
  mark?: React.ReactNode;
  run: () => void;
}
interface Group {
  name: string;
  items: Result[];
}

const KIND: Record<SearchOut["kind"], LucideIcon> = {
  project: ClipboardList,
  task: SquareCheck,
  risk: TriangleAlert,
  register: BookOpenText,
  person: UserRound,
  document: FileText,
  report: FileText,
  dashboard: LayoutDashboard,
  goal: Target,
};

export function Palette() {
  return paletteOpen.use() ? <Open /> : null;
}

function Open() {
  const dialog = useRef<HTMLDialogElement>(null);
  const [text, setText] = useState("");
  const [active, setActive] = useState(0);
  const id = useId();
  useModal(dialog);
  const groups = useResults(text.trim());
  const results = groups.flatMap((group) => group.items);
  const current = Math.min(active, results.length - 1);

  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);
  useEffect(() => {
    document.getElementById(`${id}-${current}`)?.scrollIntoView({ block: "nearest" });
  }, [current, id]);

  function run(result: Result | undefined) {
    if (!result) return;
    dialog.current?.close();
    result.run();
  }

  let index = -1;
  return (
    <dialog
      ref={dialog}
      closedby="any"
      aria-label="Buscar o ir a"
      className="overlay dialog mt-[max(1rem,12dvh)]! mb-auto! max-h-[min(34rem,80dvh)]! rounded-lg!"
      style={{ "--dialog": "40rem" } as object}
      onClose={(event) => {
        if (!event.currentTarget.open) paletteOpen.set(false);
      }}
    >
      <input
        autoFocus
        role="combobox"
        aria-expanded={results.length > 0}
        aria-controls={`${id}-list`}
        aria-activedescendant={current >= 0 ? `${id}-${current}` : undefined}
        aria-label="Buscar proyectos, tareas, personas, documentos…"
        placeholder="Buscar proyectos, tareas, personas, documentos…"
        autoComplete="off"
        spellCheck={false}
        enterKeyHint="go"
        className="w-full border-line border-b bg-transparent px-5 py-4 text-md outline-none"
        value={text}
        onChange={(event) => {
          setText(event.target.value);
          setActive(0);
        }}
        onKeyDown={(event) => {
          // Mientras se compone un carácter, Intro confirma ese carácter y no el resultado.
          if (event.nativeEvent.isComposing) return;
          if (event.key === "ArrowDown" || event.key === "ArrowUp") {
            event.preventDefault();
            const step = event.key === "ArrowDown" ? 1 : -1;
            setActive((current + step + results.length) % Math.max(1, results.length));
          } else if (event.key === "Enter") {
            event.preventDefault();
            run(results[current]);
          }
        }}
      />
      <div
        id={`${id}-list`}
        role="listbox"
        aria-label="Resultados"
        className="min-h-0 flex-1 overflow-y-auto p-2"
      >
        {groups.map((group) => (
          // biome-ignore lint/a11y/useSemanticElements: grupo dentro de una lista de opciones
          <div key={group.name} role="group" aria-label={group.name}>
            <p aria-hidden="true" className="px-3 pt-2.5 pb-1 text-ink-2 text-sm">
              {group.name}
            </p>
            {group.items.map((item) => {
              index += 1;
              const position = index;
              const Icon = item.icon;
              return (
                // biome-ignore lint/a11y/useKeyWithClickEvents: el teclado se maneja desde el campo de búsqueda
                <div
                  key={item.id}
                  id={`${id}-${position}`}
                  role="option"
                  tabIndex={-1}
                  aria-selected={position === current}
                  className={cx(
                    "flex min-h-control cursor-pointer items-center gap-3 rounded-md px-3 py-1",
                    position === current && "bg-hover",
                  )}
                  onPointerMove={() => setActive(position)}
                  onClick={() => run(item)}
                >
                  {item.mark ?? (
                    <Icon size={17} strokeWidth={1.75} aria-hidden="true" className="shrink-0 text-ink-2" />
                  )}
                  <span className="min-w-0 truncate">{item.title}</span>
                  {item.detail && (
                    <span className="min-w-0 flex-1 truncate text-ink-2 text-sm">{item.detail}</span>
                  )}
                  {position === current && (
                    <CornerDownLeft size={15} aria-hidden="true" className="ms-auto shrink-0 text-ink-2" />
                  )}
                </div>
              );
            })}
          </div>
        ))}
        {!results.length && <p className="px-3 py-6 text-ink-2">No hay nada con ese nombre.</p>}
      </div>
    </dialog>
  );
}

function useResults(text: string): Group[] {
  const navigate = useNavigate();
  const me = useMe();
  const wanted = useDeferredValue(text);
  const portfolio = useQuery(q.portfolio());
  const found = useQuery({
    ...q.search(wanted),
    enabled: wanted.length > 1,
    placeholderData: keepPreviousData,
  });

  return useMemo(() => {
    const go = (to: string) => () => void navigate(to);
    const places: Result[] = [...HOME, ...FOLLOW, SETTINGS].map((place) => ({
      id: place.to,
      title: place.label,
      icon: place.icon,
      detail: place.words ?? "",
      run: go(place.to),
    }));
    const actions: Result[] = me.can_write
      ? [
          { id: "new-project", title: "Nuevo proyecto", icon: FolderPlus, run: go("/?new=blank") },
          {
            id: "new-plan",
            title: "Crear un proyecto a partir de una descripción",
            icon: FolderPlus,
            run: go("/?new=describe"),
          },
          { id: "new-report", title: "Nuevo informe", icon: FilePlus2, run: go("/reports?new=1") },
        ]
      : [];
    if (!text) {
      const projects: Result[] = (portfolio.data?.projects ?? []).slice(0, 7).map((project) => ({
        id: project.id,
        title: project.name,
        detail: project.code,
        icon: ClipboardList,
        mark: <StatusIcon status={project.health} />,
        run: go(`/projects/${project.id}`),
      }));
      return [
        { name: "Proyectos", items: projects },
        { name: "Ir a", items: places.map(({ detail: _, ...place }) => place) },
        { name: "Hacer", items: actions },
      ].filter((group) => group.items.length);
    }
    const sections: Result[] = sectionsFor(me.is_admin).map((section) => ({
      id: `settings-${section.to}`,
      title: `Ajustes › ${section.label}`,
      icon: SETTINGS.icon,
      detail: section.words ?? "",
      run: go(section.to),
    }));
    const matching = (all: readonly Result[]) =>
      bestMatches(all, text, (item) => `${item.title} ${item.detail ?? ""}`);
    const items: Result[] = (text.length > 1 ? (found.data ?? []) : []).map((item) => ({
      id: `${item.kind}-${item.link}-${item.key ?? item.title}`,
      title: item.title,
      detail: [item.key, item.detail].filter(Boolean).join(" · "),
      icon: KIND[item.kind],
      run: go(item.link),
    }));
    return [
      { name: "Encontrado", items },
      { name: "Ir a", items: matching([...places, ...sections]).map(({ detail: _, ...place }) => place) },
      { name: "Hacer", items: matching(actions) },
      {
        name: "Copiloto",
        items: [
          { id: "ask", title: `Preguntar: «${text}»`, icon: MessagesSquare, run: () => askAssistant(text) },
        ],
      },
    ].filter((group) => group.items.length);
  }, [text, found.data, portfolio.data, me.can_write, me.is_admin, navigate]);
}
