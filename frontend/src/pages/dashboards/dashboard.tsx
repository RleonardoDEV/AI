import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ChevronDown,
  Copy,
  EllipsisVertical,
  Heading,
  type LucideIcon,
  MoveDown,
  MoveUp,
  Pencil,
  Plus,
  Trash2,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useBeforeUnload, useBlocker, useNavigate, useParams } from "react-router";
import { api } from "@/api/client";
import { q, useAction } from "@/api/queries";
import type { BatchItemOut, ChartSpec, DashboardDetailOut, Widget } from "@/api/schema";
import { Chart } from "@/charts/chart";
import { ChartDialog, type ChartDraft } from "@/charts/editor/dialog";
import { ChartFigure } from "@/charts/figure";
import { cx } from "@/lib/cx";
import { newId } from "@/lib/id";
import { moved } from "@/lib/moved";
import { useParam } from "@/lib/params";
import { ProjectFilter, useProjectFilter } from "@/project/picker";
import { useMe } from "@/session";
import { Button, IconButton } from "@/ui/button";
import { confirm } from "@/ui/dialog";
import { DragHandle } from "@/ui/drag";
import { CheckField, FormDialog, TextArea, TextField } from "@/ui/form";
import { Linked } from "@/ui/linked";
import { Menu, MenuChoice, MenuChoices, MenuDivider, MenuItem } from "@/ui/menu";
import { Bones, Empty, Failure, Loaded, PageHeader } from "@/ui/page";
import { toast } from "@/ui/toast";
import { type Place, placesOf, WIDTHS } from "./layout";

const NONE: BatchItemOut[] = [];

export function Component() {
  const { id = "" } = useParams();
  const dashboard = useQuery(q.dashboard(id));
  return (
    <Loaded query={dashboard} bones={<Bones rows={9} />}>
      {(item) => <Dashboard key={item.id} item={item} />}
    </Loaded>
  );
}

function Dashboard({ item }: { item: DashboardDetailOut }) {
  const [project_ids, setProjects] = useProjectFilter();
  const [edit, setEdit] = useParam("edit");
  const [draft, setDraft] = useState<Widget[] | null>(edit && item.can_edit ? item.widgets : null);
  const [editing, setEditing] = useState<Widget | "chart" | "text" | null>(null);
  const isDirty = draft !== null && JSON.stringify(draft) !== JSON.stringify(item.widgets);
  useLeaveCheck(isDirty);

  const save = useAction(
    (widgets: Widget[]) =>
      api.put("/dashboards/{dashboard_id}", {
        path: { dashboard_id: item.id },
        body: {
          name: item.name,
          description: item.description,
          is_shared: item.is_shared,
          version: item.version,
          widgets,
        },
      }),
    { touches: [["dashboards"]] },
  );

  const widgets = draft ?? item.widgets;
  const charts = widgets.filter((widget) => widget.spec);
  const data = useQuery({
    ...q.chartBatch(
      charts.map((widget) => ({ id: widget.id, spec: widget.spec as ChartSpec })),
      project_ids,
    ),
    enabled: charts.length > 0,
    placeholderData: keepPreviousData,
  });

  function start() {
    setDraft(item.widgets);
    setEdit("1");
  }
  function finish() {
    setDraft(null);
    setEdit(null);
  }
  function put(widget: Widget) {
    setDraft((old) => {
      const all = old ?? item.widgets;
      return all.some((one) => one.id === widget.id)
        ? all.map((one) => (one.id === widget.id ? widget : one))
        : [...all, widget];
    });
    setEdit("1");
  }
  const saveChart = (made: ChartDraft) =>
    put(
      typeof editing === "object" && editing
        ? { ...editing, ...made }
        : { id: newId(), kind: "chart", width: made.spec.type === "stat" ? 1 : 2, ...made },
    );

  return (
    <>
      <PageHeader
        title={item.name}
        meta={
          <>
            {item.description && <p>{item.description}</p>}
            {!item.is_mine && <p>De {item.owner}, compartido con todo el espacio.</p>}
          </>
        }
        actions={
          draft ? (
            <>
              {/* Por parejas: en un teléfono no caben los cuatro y «Guardar» se quedaba solo. */}
              <div className="flex gap-2">
                <Button icon={Plus} onClick={() => setEditing("chart")}>
                  Gráfico
                </Button>
                <Button icon={Heading} onClick={() => setEditing("text")}>
                  Texto
                </Button>
              </div>
              <div className="flex gap-2">
                <Button variant="quiet" onClick={finish}>
                  {isDirty ? "Descartar" : "Cerrar"}
                </Button>
                <Button
                  variant="primary"
                  disabled={!isDirty}
                  busy={save.isPending}
                  onClick={() =>
                    save.mutate(draft, {
                      onSuccess: () => {
                        finish();
                        toast("Panel guardado");
                      },
                    })
                  }
                >
                  Guardar
                </Button>
              </div>
            </>
          ) : (
            <>
              <ProjectFilter value={project_ids} onChange={setProjects} />
              {item.can_edit && (
                <Button icon={Pencil} onClick={start}>
                  Editar
                </Button>
              )}
              <DashboardMenu item={item} />
            </>
          )
        }
      />
      {!draft && data.isError ? (
        <Failure error={data.error} retry={() => void data.refetch()} />
      ) : widgets.length ? (
        <Grid
          widgets={widgets}
          results={data.data ?? NONE}
          isFetching={data.isFetching}
          error={data.error}
          project_ids={project_ids}
          onChange={draft ? setDraft : undefined}
          onEdit={setEditing}
        />
      ) : (
        <Empty
          title="Este panel está vacío"
          action={
            item.can_edit && (
              <Button variant="primary" icon={Plus} onClick={() => setEditing("chart")}>
                Añadir un gráfico
              </Button>
            )
          }
        >
          Elige gráficos de la galería, cuéntale a la IA lo que quieres ver o arma uno pieza a pieza.
        </Empty>
      )}
      {editing === "text" || (typeof editing === "object" && editing?.kind === "text") ? (
        <TextDialog
          initial={typeof editing === "object" ? editing : null}
          onSave={put}
          onClose={() => setEditing(null)}
        />
      ) : (
        editing && (
          <ChartDialog
            initial={
              typeof editing === "object" && editing.spec
                ? { title: editing.title ?? null, spec: editing.spec }
                : undefined
            }
            action="Añadir al panel"
            project_ids={project_ids}
            onSave={saveChart}
            onClose={() => setEditing(null)}
          />
        )
      )}
    </>
  );
}

/** Pregunta antes de perder un panel a medio cambiar, se salga por un enlace o cerrando la pestaña. */
function useLeaveCheck(isDirty: boolean) {
  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) => isDirty && currentLocation.pathname !== nextLocation.pathname,
  );
  useBeforeUnload((event) => {
    if (isDirty) event.preventDefault();
  });
  useEffect(() => {
    if (blocker.state !== "blocked") return;
    void confirm({
      title: "¿Salir sin guardar?",
      text: "Se pierden los cambios que has hecho en este panel.",
      action: "Salir sin guardar",
    }).then((leaves) => (leaves ? blocker.proceed() : blocker.reset()));
  }, [blocker]);
}

// ── Rejilla ─────────────────────────────────────────────────────────────

const SMALL = { 1: "col-span-1", 2: "col-span-2" } as const;
const MEDIUM = { 1: "@2xl:col-span-1", 2: "@2xl:col-span-2" } as const;
const LARGE: Record<number, string> = {
  1: "@5xl:col-span-1",
  2: "@5xl:col-span-2",
  3: "@5xl:col-span-3",
  4: "@5xl:col-span-4",
};

function Grid({
  widgets,
  results,
  isFetching,
  error,
  project_ids,
  onChange,
  onEdit,
}: {
  widgets: readonly Widget[];
  results: readonly BatchItemOut[];
  isFetching: boolean;
  error: Error | null;
  project_ids: string[];
  onChange: ((widgets: Widget[]) => void) | undefined;
  onEdit: (widget: Widget) => void;
}) {
  const [dragged, setDragged] = useState<string | null>(null);
  const [said, setSaid] = useState("");
  const start = useRef(widgets);
  const places = placesOf(widgets);
  const byId = new Map(results.map((result) => [result.id, result]));

  function move(id: string, to: number) {
    const from = widgets.findIndex((widget) => widget.id === id);
    if (from < 0 || to < 0 || to >= widgets.length || from === to) return;
    onChange?.(moved(widgets, from, to));
    setSaid(`En el lugar ${to + 1} de ${widgets.length}`);
  }

  return (
    <div className="@container">
      <p className="sr-only" role="status">
        {said}
      </p>
      <ul className="grid grid-cols-2 gap-x-8 gap-y-9 @5xl:grid-cols-4" aria-busy={isFetching}>
        {widgets.map((widget, index) => (
          <Tile
            key={widget.id}
            widget={widget}
            place={places[index] as Place}
            result={byId.get(widget.id)}
            error={error}
            project_ids={project_ids}
            isDragged={dragged === widget.id}
            tools={
              onChange && {
                isFirst: index === 0,
                isLast: index === widgets.length - 1,
                onDrag: (isOn) => {
                  setDragged(isOn ? widget.id : null);
                  if (isOn) start.current = widgets;
                },
                onCancel: () => onChange([...start.current]),
                onMoveOver: (id) =>
                  move(
                    widget.id,
                    widgets.findIndex((one) => one.id === id),
                  ),
                onStep: (step) => move(widget.id, index + step),
                onWidth: (width) =>
                  onChange(widgets.map((one) => (one.id === widget.id ? { ...one, width } : one))),
                onEdit: () => onEdit(widget),
                onRemove: () => {
                  onChange(widgets.filter((one) => one.id !== widget.id));
                  toast("Quitado del panel", { undo: () => onChange([...widgets]) });
                },
              }
            }
          />
        ))}
      </ul>
    </div>
  );
}

interface Tools {
  isFirst: boolean;
  isLast: boolean;
  onDrag: (isOn: boolean) => void;
  onMoveOver: (id: string) => void;
  onCancel: () => void;
  onStep: (step: number) => void;
  onWidth: (width: number) => void;
  onEdit: () => void;
  onRemove: () => void;
}

/** Lo que ocupará una cifra: donde es estrecha, su línea cae debajo. Así nada salta al llegar. */
const figureHeight = (place: Place): string =>
  cx("@min-[46rem]:min-h-30 min-h-45", place.large === 1 && "@5xl:min-h-45");

function Tile({
  widget,
  place,
  result,
  error,
  project_ids,
  isDragged,
  tools,
}: {
  widget: Widget;
  place: Place;
  result: BatchItemOut | undefined;
  error: Error | null;
  project_ids: string[];
  isDragged: boolean;
  tools: Tools | undefined;
}) {
  const data = result?.chart;
  const title = widget.title || data?.title || (widget.kind === "text" ? "Texto" : "Gráfico");
  const type = widget.spec?.type;
  return (
    <li
      data-item={widget.id}
      className={cx(
        "flex min-w-0 flex-col border-line border-t pt-3",
        SMALL[place.small],
        MEDIUM[place.medium],
        LARGE[place.large],
        type === "stat"
          ? figureHeight(place)
          : widget.kind === "text" || type === "share"
            ? "min-h-0"
            : "min-h-86",
        tools && "border-line-2 border-dashed",
        isDragged && "rounded-md bg-accent-soft outline-2 outline-accent outline-offset-6",
      )}
    >
      {tools && <TileTools widget={widget} title={title} {...tools} />}
      {widget.kind === "text" ? (
        <>
          {widget.title && <h2 className="text-md">{widget.title}</h2>}
          {widget.text && (
            <p className="mt-1 max-w-prose whitespace-pre-line text-pretty text-ink-2">
              <Linked>{widget.text}</Linked>
            </p>
          )}
        </>
      ) : result?.error || (error && !data) ? (
        <>
          <h2 className="text-base">{title}</h2>
          <p className="mt-2 text-ink-2">{result?.error ?? "No se ha podido calcular."}</p>
        </>
      ) : !data ? (
        <div aria-busy="true">
          <span className="sr-only">Calculando «{title}»…</span>
          <Bones rows={type === "stat" ? 3 : 7} />
        </div>
      ) : tools ? (
        <>
          <h2 className="mb-2 text-base">{title}</h2>
          <div className="min-h-0 flex-1 overflow-x-auto">
            <Chart data={data} isFilling />
          </div>
        </>
      ) : (
        <ChartFigure
          data={data}
          title={title}
          level={2}
          isFilling
          project_id={project_ids.length === 1 ? project_ids[0] : undefined}
          source={widget.spec ? { spec: widget.spec, project_ids } : undefined}
          className="min-h-0 flex-1"
        />
      )}
    </li>
  );
}

function TileTools({
  widget,
  title,
  isFirst,
  isLast,
  onDrag,
  onMoveOver,
  onCancel,
  onStep,
  onWidth,
  onEdit,
  onRemove,
}: Tools & { widget: Widget; title: string }) {
  const width = WIDTHS.find((one) => one.value === (widget.width ?? 2))?.label;
  return (
    <div className="@container mb-2 rounded-md bg-sunken p-1">
      <div className="flex items-center gap-1">
        <DragHandle
          id={widget.id}
          label={`Mover «${title}» con las flechas`}
          onDrag={onDrag}
          onOver={onMoveOver}
          onStep={onStep}
          onCancel={onCancel}
        />
        <Menu
          trigger={
            <Button size="sm" variant="quiet" aria-label={`${width}: ancho y orden de «${title}»`}>
              {width}
              <ChevronDown size={14} aria-hidden="true" className="text-ink-2" />
            </Button>
          }
        >
          <MenuChoices label="Ancho">
            {WIDTHS.map((one) => (
              <MenuChoice
                key={one.value}
                checked={one.value === (widget.width ?? 2)}
                onSelect={() => onWidth(one.value)}
              >
                {one.label}
              </MenuChoice>
            ))}
          </MenuChoices>
          {/* Arrastrar no puede ser la única forma de moverlo sin teclado. */}
          <MenuDivider />
          <MenuItem icon={MoveUp} disabled={isFirst} onSelect={() => onStep(-1)}>
            Mover antes
          </MenuItem>
          <MenuItem icon={MoveDown} disabled={isLast} onSelect={() => onStep(1)}>
            Mover después
          </MenuItem>
          <MenuDivider />
          <MenuItem icon={Pencil} onSelect={onEdit}>
            Cambiar…
          </MenuItem>
          <MenuItem icon={Trash2} danger onSelect={onRemove}>
            Quitar
          </MenuItem>
        </Menu>
        {/* En lo más estrecho no caben: quedan en el menú. */}
        <span className="ms-auto flex @max-[12.5rem]:hidden">
          <Tool icon={Pencil} label={`Cambiar «${title}»`} hint="Cambiar" onClick={onEdit} />
          <Tool icon={Trash2} label={`Quitar «${title}»`} hint="Quitar" onClick={onRemove} />
        </span>
      </div>
    </div>
  );
}

const Tool = (props: { icon: LucideIcon; label: string; hint: string; onClick: () => void }) => (
  <IconButton size="sm" {...props} />
);

// ── Diálogos y órdenes ──────────────────────────────────────────────────

function TextDialog({
  initial,
  onSave,
  onClose,
}: {
  initial: Widget | null;
  onSave: (widget: Widget) => void;
  onClose: () => void;
}) {
  return (
    <FormDialog
      title={initial ? "Cambiar el texto" : "Nuevo texto"}
      submit={initial ? "Guardar" : "Añadir al panel"}
      onClose={onClose}
      check={(values) =>
        values.text("title") || values.text("text") ? null : { title: "Escribe un título o un texto." }
      }
      onSubmit={(values) =>
        onSave({
          id: initial?.id ?? newId(),
          kind: "text",
          width: initial?.width ?? 4,
          title: values.text("title"),
          text: values.text("text"),
        })
      }
    >
      <TextField name="title" label="Título" maxLength={120} defaultValue={initial?.title ?? ""} />
      <TextArea
        name="text"
        label="Texto"
        rows={5}
        maxLength={2000}
        defaultValue={initial?.text ?? ""}
        hint="Sirve para separar partes del panel o explicar qué hay que mirar."
      />
    </FormDialog>
  );
}

function DashboardMenu({ item }: { item: DashboardDetailOut }) {
  const me = useMe();
  const navigate = useNavigate();
  const client = useQueryClient();
  const [renames, setRenames] = useState(false);
  const path = { dashboard_id: item.id };
  const duplicate = useAction(() => api.post("/dashboards/{dashboard_id}/duplicate", { path }), {
    touches: [["dashboards"]],
    done: "Copia creada: es tuya y solo la ves tú",
    onDone: (made) => navigate(`/dashboards/${made.id}`),
  });
  const remove = useAction(() => api.delete("/dashboards/{dashboard_id}", { path }), {
    done: "Panel borrado",
    // Solo la lista: volver a pedir el que se acaba de borrar daría un error.
    onDone: () => {
      navigate("/dashboards");
      return client.invalidateQueries({ queryKey: ["dashboards"], exact: true });
    },
  });
  const update = useAction(
    (body: { name: string; description: string | null; is_shared: boolean }) =>
      api.put("/dashboards/{dashboard_id}", {
        path,
        body: { ...body, version: item.version, widgets: item.widgets },
      }),
    { touches: [["dashboards"]] },
  );
  if (!me.can_write) return null;
  return (
    <>
      <Menu
        align="end"
        trigger={<IconButton icon={EllipsisVertical} label="Más opciones del panel" hint="Más opciones" />}
      >
        {item.can_edit && (
          <MenuItem icon={Pencil} onSelect={() => setRenames(true)}>
            Nombre y acceso
          </MenuItem>
        )}
        <MenuItem icon={Copy} onSelect={() => duplicate.mutate()}>
          {item.can_edit ? "Duplicar" : "Duplicar para adaptarlo"}
        </MenuItem>
        {item.can_edit && (
          <>
            <MenuDivider />
            <MenuItem
              icon={Trash2}
              danger
              onSelect={async () => {
                const isSure = await confirm({
                  title: `¿Borrar el panel «${item.name}»?`,
                  text: item.is_shared
                    ? "Dejará de verlo todo el espacio. Los proyectos y sus datos no cambian."
                    : "Los proyectos y sus datos no cambian.",
                  action: "Borrar el panel",
                });
                if (isSure) remove.mutate();
              }}
            >
              Borrar
            </MenuItem>
          </>
        )}
      </Menu>
      {renames && (
        <FormDialog
          title="Nombre y acceso"
          submit="Guardar"
          onClose={() => setRenames(false)}
          onSubmit={(values) =>
            update.mutateAsync({
              name: values.required("name"),
              description: values.text("description"),
              is_shared: values.flag("is_shared"),
            })
          }
        >
          <TextField name="name" label="Nombre" required maxLength={120} defaultValue={item.name} />
          <TextField
            name="description"
            label="Para qué sirve"
            maxLength={240}
            defaultValue={item.description ?? ""}
          />
          <CheckField
            name="is_shared"
            label="Compartir con el espacio"
            hint="Cada persona ve los datos de los proyectos a los que tiene acceso. Solo tú puedes cambiarlo."
            defaultChecked={item.is_shared}
          />
        </FormDialog>
      )}
    </>
  );
}
