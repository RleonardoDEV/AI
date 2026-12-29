import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ChartColumn,
  Check,
  Columns2,
  Copy,
  Download,
  EllipsisVertical,
  FileCode,
  FileSpreadsheet,
  FileText,
  FileType,
  Gauge,
  Globe,
  ListPlus,
  Lock,
  LockOpen,
  type LucideIcon,
  Maximize2,
  MoveDown,
  MoveUp,
  Pencil,
  Plus,
  Presentation,
  RotateCcw,
  Share2,
  Sparkles,
  Trash2,
} from "lucide-react";
import { memo, type ReactNode, useCallback, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { api } from "@/api/client";
import { q, useAction } from "@/api/queries";
import type { ChartRecipe, ReportDetailOut } from "@/api/schema";
import { ChartDialog, type ChartDraft } from "@/charts/editor/dialog";
import { Comments } from "@/comments/thread";
import { cx } from "@/lib/cx";
import { today } from "@/lib/dates";
import { download } from "@/lib/download";
import { listed, longDate, plural } from "@/lib/format";
import { newId } from "@/lib/id";
import { moved } from "@/lib/moved";
import { useMe } from "@/session";
import { Button, IconButton } from "@/ui/button";
import { confirm } from "@/ui/dialog";
import { DragHandle } from "@/ui/drag";
import { FormDialog, TextArea, TextField } from "@/ui/form";
import { Spinner } from "@/ui/icons";
import { Linked } from "@/ui/linked";
import { Menu, MenuDivider, MenuItem } from "@/ui/menu";
import { Bones, Empty, Loaded, PageHeader, Section } from "@/ui/page";
import { Tag } from "@/ui/status";
import { toast } from "@/ui/toast";
import { AddDialog, type Choice, KpisDialog, type Recipe } from "./add";
import {
  ChartView,
  canBeHalf,
  HealthView,
  isHalf,
  Kpis,
  Later,
  type LineTools,
  Prose,
  Statements,
} from "./blocks";
import { type Doc, type Facts, isWritten, type Line, type Piece, serverIndex } from "./draft";
import type { Snapshot } from "./editing";
import { useEditing } from "./opened";
import { ShareDialog } from "./share";

export function Component() {
  const { id = "" } = useParams();
  const report = useQuery(q.report(id));
  return (
    <Loaded query={report} bones={<Bones rows={12} />}>
      {(item) => <Report key={item.id} report={item} />}
    </Loaded>
  );
}

/** Lo que se está haciendo con un bloque en una ventana aparte. */
type Task =
  | { do: "add" | "chart" | "kpis"; after: string | null }
  | { do: "change-chart" | "change-kpis" | "rename" | "write"; piece: Piece };

function Report({ report }: { report: ReportDetailOut }) {
  const { editing, doc, state, error } = useEditing(report);
  const [task, setTask] = useState<Task | null>(null);
  const [fresh, setFresh] = useState<string | null>(null);
  const [writing, setWriting] = useState<ReadonlySet<string>>(new Set());
  const [isSharing, setSharing] = useState(false);
  const catalog = useQuery(q.reportCatalog()).data;
  const library = useQuery({ ...q.chartLibrary(), enabled: task?.do === "change-chart" }).data;
  const isDraft = report.status === "DRAFT" && report.can_edit;
  const isPortfolio = !report.project_id;
  const project_ids = report.projects.map((project) => project.id);
  const path = { report_id: report.id };

  const topicNames = useMemo(
    () => new Map(catalog?.topics.map((topic) => [topic.key, topic.name])),
    [catalog],
  );
  const nameOf = useCallback(
    (piece: Piece): string => {
      switch (piece.type) {
        case "heading":
        case "text":
          return piece.text.trim().slice(0, 60) || (piece.type === "heading" ? "Título" : "Texto");
        case "statements":
          return topicNames.get(piece.recipe.topic) ?? "Apartado";
        case "chart":
          return piece.title ?? piece.data.title;
        case "kpis":
          return "Indicadores";
        case "health":
          return "Salud";
      }
    },
    [topicNames],
  );

  // ── Cambios ────────────────────────────────────────────────────────────
  const change = useCallback(
    (id: string, edit: (piece: Piece) => Piece) =>
      editing.change((old) => ({
        ...old,
        pieces: old.pieces.map((piece) => (piece.id === id ? edit(piece) : piece)),
      })),
    [editing],
  );
  const drop = useCallback(
    (id: string) =>
      editing.change((old) => ({ ...old, pieces: old.pieces.filter((piece) => piece.id !== id) })),
    [editing],
  );
  const after = (pieces: readonly Piece[], id: string | null) =>
    id === null ? pieces.length : pieces.findIndex((piece) => piece.id === id) + 1;

  const add = useAction(({ recipe, place }: { recipe: Recipe; place: string | null }) =>
    editing.order((version) => {
      const local = editing.get().doc;
      const index = serverIndex(local, after(local.pieces, place));
      return api.post("/reports/{report_id}/blocks", { path, body: { version, recipe, index } });
    }),
  );
  const replace = async (piece: Piece, recipe: Recipe) => {
    await add.mutateAsync({ recipe, place: piece.id });
    drop(piece.id);
  };
  function insert(type: "heading" | "text", place: string | null) {
    const piece: Piece = { type, id: newId(), text: "" };
    editing.change((old) => {
      const pieces = [...old.pieces];
      pieces.splice(after(pieces, place), 0, piece);
      return { ...old, pieces };
    });
    setFresh(piece.id);
  }
  function choose(choice: Choice, place: string | null) {
    if (choice === "heading" || choice === "text") insert(choice, place);
    else if (choice === "chart" || choice === "kpis") setTask({ do: choice, after: place });
    else add.mutate({ recipe: choice, place });
  }

  const write = useAction(
    async ({ piece, instruction }: { piece: Piece; instruction: string }) => {
      await editing.flush();
      setWriting((old) => new Set(old).add(piece.id));
      try {
        const next = await api.post("/reports/{report_id}/blocks/{block_id}/write", {
          path: { ...path, block_id: piece.id },
          body: { instruction },
        });
        await editing.receive(next);
      } finally {
        setWriting((old) => new Set([...old].filter((id) => id !== piece.id)));
      }
    },
    { done: (_, { piece }) => `«${nameOf(piece)}» está redactado de nuevo` },
  );

  const refresh = useAction(
    () => editing.order((version) => api.post("/reports/{report_id}/refresh", { path, body: { version } })),
    { done: "Informe actualizado con los datos de hoy" },
  );
  async function askRefresh() {
    const touched = doc.pieces.filter(
      (piece): piece is Piece & Facts =>
        piece.type === "statements" &&
        ((piece.engine ?? "local") !== "local" || piece.items.some((line) => line.edited)),
    );
    const isSure =
      !touched.length ||
      (await confirm({
        title: "¿Actualizar con los datos de hoy?",
        text: `Las cifras, los gráficos y las frases se vuelven a calcular. Se pierde lo que se ha retocado o redactado con IA en ${listed(touched.map((piece) => `«${nameOf(piece)}»`))}. Los títulos y los textos que has escrito tú se quedan.`,
        action: "Actualizar",
      }));
    if (isSure) refresh.mutate();
  }

  // ── Piezas ─────────────────────────────────────────────────────────────
  const shown = doc.pieces.filter((piece) => !piece.isGone);
  const lead = shown.find((piece) => piece.type !== "heading");
  const [dragged, setDragged] = useState<string | null>(null);
  const [said, setSaid] = useState("");
  const before = useRef<Piece[]>([]);

  const move = useCallback(
    (id: string, to: (visible: readonly Piece[], from: number) => number) => {
      const { pieces } = editing.get().doc;
      const visible = pieces.filter((piece) => !piece.isGone);
      const from = visible.findIndex((piece) => piece.id === id);
      const place = to(visible, from);
      const target = visible[place];
      if (from < 0 || !target || place === from) return;
      const at = (one: string) => pieces.findIndex((piece) => piece.id === one);
      editing.change((old) => ({ ...old, pieces: moved(pieces, at(id), at(target.id)) }) satisfies Doc);
      setSaid(`En el lugar ${place + 1} de ${visible.length}`);
    },
    [editing],
  );

  const tools = useMemo<Tools>(() => {
    // Quitar algo lo pueden pedir a la vez su botón y el campo que se queda vacío: se mira cómo
    // está ahora, no cómo se dibujó.
    const now = (id: string) => editing.get().doc.pieces.find((piece) => piece.id === id && !piece.isGone);
    const lines = (id: string, edit: (items: Line[]) => Line[]) =>
      change(id, (piece) => (piece.type === "statements" ? { ...piece, items: edit(piece.items) } : piece));
    const line = (id: string, key: string, edit: (line: Line) => Line) =>
      lines(id, (items) => items.map((one) => (one.key === key ? edit(one) : one)));
    function remove(id: string, name: string) {
      const piece = now(id);
      if (!piece) return;
      // Un texto que se ha dejado en blanco no tiene nada que deshacer.
      if (isWritten(piece) && "text" in piece && !piece.text.trim()) return drop(id);
      change(id, (one) => ({ ...one, isGone: true }));
      toast(`«${name}» quitado del informe`, {
        undo: () => change(id, ({ isGone: _, ...one }) => one as Piece),
        onGone: () => drop(id),
      });
    }
    return {
      onText: (id, text) => change(id, (piece) => ({ ...piece, text }) as Piece),
      onLine: (id, key, text) => line(id, key, (one) => ({ ...one, text })),
      onRemove: remove,
      onRemoveLine: (id, name, key) => {
        const piece = now(id);
        const left = piece?.type === "statements" ? piece.items.filter((one) => !one.isGone) : [];
        if (!left.some((one) => one.key === key)) return;
        if (left.length === 1) return remove(id, name);
        line(id, key, (one) => ({ ...one, isGone: true }));
        toast("Frase quitada", {
          undo: () => line(id, key, ({ isGone: _, ...one }) => one),
          onGone: () => lines(id, (items) => items.filter((one) => one.key !== key)),
        });
      },
      onWidth: (id, width) => change(id, (piece) => ({ ...piece, width }) as Piece),
      onStep: (id, step) => move(id, (_, from) => from + step),
      onOver: (id, other) => move(id, (visible) => visible.findIndex((piece) => piece.id === other)),
      onDrag: (id) => {
        if (id) before.current = editing.get().doc.pieces;
        setDragged(id);
      },
      onCancel: () => editing.change((old) => ({ ...old, pieces: before.current })),
      onTask: setTask,
    };
  }, [change, drop, move, editing]);

  function chartRecipe(draft: ChartDraft, width?: "full" | "half"): ChartRecipe {
    return { kind: "chart", spec: { ...draft.spec, title: draft.title }, width: width ?? "full" };
  }
  function chartDraft(piece: Piece): ChartDraft | undefined {
    if (piece.type !== "chart") return undefined;
    const spec = piece.recipe.spec ?? library?.find((one) => one.key === piece.recipe.chart)?.spec;
    return spec ? { title: piece.title ?? spec.title ?? piece.data.title, spec } : undefined;
  }

  return (
    <>
      <PageHeader
        tabTitle={doc.title}
        title={
          isDraft ? (
            <Prose
              label="Título del informe"
              value={doc.title}
              isLine
              maxLength={200}
              onChange={(title) => editing.change((old) => ({ ...old, title }))}
              onEmpty={() => editing.change((old) => ({ ...old, title: report.title }))}
              className="-ms-1.5 -my-0.5"
            />
          ) : (
            doc.title
          )
        }
        meta={
          <About
            report={report}
            isDraft={isDraft}
            audience={doc.audience}
            onAudience={(audience) => editing.change((old) => ({ ...old, audience }))}
            onRefresh={askRefresh}
            isRefreshing={refresh.isPending}
          />
        }
        actions={
          <>
            {isDraft ? (
              <Saved
                state={state}
                error={error}
                onRetry={() => void editing.flush().catch(() => undefined)}
              />
            ) : (
              report.status === "FINAL" && <Tag icon={Lock}>Cerrado</Tag>
            )}
            {report.can_edit && (
              <Button icon={Share2} onClick={() => setSharing(true)}>
                Compartir
              </Button>
            )}
            <Export report={report} title={doc.title} prepare={editing.flush} />
            <ReportMenu
              report={report}
              order={editing.order}
              onRefresh={isDraft ? askRefresh : undefined}
              title={doc.title}
            />
          </>
        }
      />
      <p className="sr-only" role="status">
        {said}
      </p>
      <article className="@container max-w-4xl" aria-busy={add.isPending || refresh.isPending}>
        {shown.length ? (
          <div className="grid gap-x-8 gap-y-5 @2xl:grid-cols-2">
            {shown.map((piece, index) => (
              <Row
                key={piece.id}
                piece={piece}
                name={nameOf(piece)}
                isFirst={index === 0}
                isLast={index === shown.length - 1}
                isLead={piece === lead}
                isNew={piece.id === fresh}
                isDragged={piece.id === dragged}
                isWriting={writing.has(piece.id)}
                isPortfolio={isPortfolio}
                as_of={report.as_of}
                project_id={report.project_id ?? undefined}
                tools={isDraft ? tools : undefined}
              />
            ))}
          </div>
        ) : (
          <Empty title="Este informe está vacío">
            Añade un apartado con datos, un gráfico o escribe lo que quieras contar.
          </Empty>
        )}
        {isDraft && (
          <Button
            icon={Plus}
            className="mt-7"
            busy={add.isPending}
            onClick={() => setTask({ do: "add", after: null })}
          >
            Añadir
          </Button>
        )}
      </article>
      <Section title="Conversación" className="mt-14 max-w-4xl print:hidden">
        <Comments
          place={{ report_id: report.id, target: "report" }}
          empty="Lo que se escriba aquí no sale en el informe. Lo ve quien tiene acceso a él."
        />
      </Section>

      {isSharing && (
        <ShareDialog report={{ id: report.id, title: doc.title }} onClose={() => setSharing(false)} />
      )}
      {task?.do === "add" && (
        <AddDialog
          isPortfolio={isPortfolio}
          onChoose={(choice) => choose(choice, task.after)}
          onClose={() => setTask((now) => (now === task ? null : now))}
        />
      )}
      {task?.do === "chart" && (
        <ChartDialog
          action="Añadir al informe"
          project_ids={project_ids}
          onSave={(draft) => add.mutate({ recipe: chartRecipe(draft), place: task.after })}
          onClose={() => setTask(null)}
        />
      )}
      {task?.do === "change-chart" && library && (
        <ChartDialog
          initial={chartDraft(task.piece)}
          project_ids={project_ids}
          onSave={(draft) =>
            void replace(
              task.piece,
              chartRecipe(draft, task.piece.type === "chart" ? task.piece.width : undefined),
            )
          }
          onClose={() => setTask(null)}
        />
      )}
      {task?.do === "kpis" && (
        <KpisDialog
          action="Añadir al informe"
          onSave={(keys) => add.mutate({ recipe: { kind: "kpis", keys }, place: task.after })}
          onClose={() => setTask(null)}
        />
      )}
      {task?.do === "change-kpis" && task.piece.type === "kpis" && (
        <KpisDialog
          initial={task.piece.recipe.keys}
          action="Cambiar"
          onSave={(keys) => void replace(task.piece, { kind: "kpis", keys })}
          onClose={() => setTask(null)}
        />
      )}
      {task?.do === "rename" && (
        <FormDialog
          title="Título del gráfico"
          submit="Cambiar"
          onClose={() => setTask(null)}
          onSubmit={(values) => {
            const title = values.required("title");
            change(task.piece.id, (piece) => ({ ...piece, title }) as Piece);
          }}
        >
          <TextField
            name="title"
            label="Título"
            required
            maxLength={160}
            defaultValue={nameOf(task.piece)}
            hint="Di lo que se ve, no solo de qué trata: «Tres personas van sobrecargadas»."
          />
        </FormDialog>
      )}
      {task?.do === "write" && (
        <WriteDialog
          name={nameOf(task.piece)}
          onWrite={(instruction) => write.mutate({ piece: task.piece, instruction })}
          onClose={() => setTask(null)}
        />
      )}
    </>
  );
}

// ── Cabecera ─────────────────────────────────────────────────────────────

function About({
  report,
  isDraft,
  audience,
  onAudience,
  onRefresh,
  isRefreshing,
}: {
  report: ReportDetailOut;
  isDraft: boolean;
  audience: string;
  onAudience: (audience: string) => void;
  onRefresh: () => void;
  isRefreshing: boolean;
}) {
  const [project] = report.projects;
  const isOld = report.as_of < today();
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
      <span>
        {report.project_id && project ? (
          <Link
            to={`/projects/${project.id}`}
            className="inline-block py-1 underline decoration-line-2 underline-offset-3"
          >
            {project.name}
          </Link>
        ) : (
          plural(report.project_count, "proyecto")
        )}
      </span>
      <span>
        Datos del {longDate(report.as_of)}, últimos {plural(report.days, "día")}
        {isDraft && isOld && (
          <Button
            size="sm"
            variant="quiet"
            className="ms-1.5 text-accent"
            busy={isRefreshing}
            onClick={onRefresh}
          >
            Actualizar
          </Button>
        )}
      </span>
      {isDraft ? (
        <label className="flex items-center gap-1">
          Para
          <input
            type="text"
            value={audience}
            maxLength={120}
            placeholder="quién va a leerlo"
            autoComplete="off"
            className="field-sizing-content min-w-36 max-w-80 rounded-sm bg-transparent px-1.5 py-0.5 text-ink placeholder:text-ink-2 hover:bg-hover focus:bg-surface"
            onChange={(event) => onAudience(event.target.value)}
          />
        </label>
      ) : (
        audience && <span>Para {audience.charAt(0).toLowerCase() + audience.slice(1)}</span>
      )}
      {report.author && <span>De {report.author}</span>}
    </div>
  );
}

const SAVED: Record<Snapshot["state"], string> = {
  saved: "Guardado",
  pending: "Sin guardar",
  saving: "Guardando…",
  offline: "Sin conexión: se guardará al volver",
  failed: "No se ha guardado",
};

function Saved({
  state,
  error,
  onRetry,
}: {
  state: Snapshot["state"];
  error: string | null;
  onRetry: () => void;
}) {
  return (
    <span className="flex items-center gap-1.5 text-ink-2 text-sm max-sm:order-last max-sm:basis-full">
      <span role="status" className="flex items-center gap-1.5">
        {state === "saved" && <Check size={14} aria-hidden="true" />}
        {SAVED[state]}
        {state === "failed" && error && `: ${error}`}
      </span>
      {state === "failed" && (
        <Button size="sm" onClick={onRetry}>
          Reintentar
        </Button>
      )}
    </span>
  );
}

const FORMATS: readonly (readonly [
  format: "pdf" | "pptx" | "docx" | "xlsx" | "html" | "md",
  string,
  LucideIcon,
])[] = [
  ["pdf", "PDF", FileText],
  ["pptx", "PowerPoint", Presentation],
  ["docx", "Word", FileType],
  ["xlsx", "Excel, con los datos", FileSpreadsheet],
  ["html", "Página web", Globe],
  ["md", "Markdown", FileCode],
];

function Export({
  report,
  title,
  prepare,
}: {
  report: ReportDetailOut;
  title: string;
  prepare: () => Promise<void>;
}) {
  const save = useAction(async (format: (typeof FORMATS)[number][0]) => {
    await prepare();
    await download(
      "/reports/{report_id}/export",
      { path: { report_id: report.id }, query: { format } },
      `${title}.${format}`,
    );
  });
  return (
    <Menu
      align="end"
      trigger={
        <Button variant="primary" icon={Download} busy={save.isPending}>
          Descargar
        </Button>
      }
    >
      {FORMATS.map(([format, name, icon]) => (
        <MenuItem key={format} icon={icon} onSelect={() => save.mutate(format)}>
          {name}
        </MenuItem>
      ))}
    </Menu>
  );
}

function ReportMenu({
  report,
  title,
  order,
  onRefresh,
}: {
  report: ReportDetailOut;
  title: string;
  order: ReturnType<typeof useEditing>["editing"]["order"];
  onRefresh: (() => void) | undefined;
}) {
  const me = useMe();
  const navigate = useNavigate();
  const client = useQueryClient();
  const path = { report_id: report.id };
  const isFinal = report.status === "FINAL";
  const duplicate = useAction(() => api.post("/reports/{report_id}/duplicate", { path }), {
    done: "Edición nueva creada, con los datos de hoy",
    touches: [["reports", "list"]],
    onDone: (made) => navigate(`/reports/${made.id}`),
  });
  const close = useAction(
    (status: "DRAFT" | "FINAL") =>
      order((version) => api.patch("/reports/{report_id}", { path, body: { version, status } })),
    {
      done: (next) =>
        next.status === "FINAL"
          ? "Informe cerrado: ya no cambia, aunque cambien los datos"
          : "Informe abierto de nuevo como borrador",
      touches: [["reports", "list"]],
    },
  );
  const remove = useAction(() => api.delete("/reports/{report_id}", { path }), {
    done: "Informe borrado",
    onDone: () => {
      navigate("/reports");
      return client.invalidateQueries({ queryKey: ["reports", "list"] });
    },
  });
  if (!me.can_write) return null;
  return (
    <Menu
      align="end"
      trigger={<IconButton icon={EllipsisVertical} label="Más opciones del informe" hint="Más opciones" />}
    >
      {onRefresh && (
        <MenuItem icon={RotateCcw} onSelect={onRefresh}>
          Actualizar con los datos de hoy
        </MenuItem>
      )}
      <MenuItem icon={Copy} onSelect={() => duplicate.mutate()}>
        Edición nueva con los datos de hoy
      </MenuItem>
      {report.can_edit && (
        <>
          <MenuItem
            icon={isFinal ? LockOpen : Lock}
            onSelect={() => close.mutate(isFinal ? "DRAFT" : "FINAL")}
          >
            {isFinal ? "Volver a abrirlo" : "Cerrar el informe"}
          </MenuItem>
          <MenuDivider />
          <MenuItem
            icon={Trash2}
            danger
            onSelect={async () => {
              const isSure = await confirm({
                title: `¿Borrar «${title}»?`,
                text: "Dejan de funcionar también los enlaces que hayas compartido. Los proyectos no cambian.",
                action: "Borrar el informe",
              });
              if (isSure) remove.mutate();
            }}
          >
            Borrar
          </MenuItem>
        </>
      )}
    </Menu>
  );
}

// ── Un bloque ────────────────────────────────────────────────────────────

interface Tools {
  onText: (id: string, text: string) => void;
  onLine: (id: string, key: string, text: string) => void;
  onRemove: (id: string, name: string) => void;
  onRemoveLine: (id: string, name: string, key: string) => void;
  onWidth: (id: string, width: "full" | "half") => void;
  onStep: (id: string, step: number) => void;
  onOver: (id: string, other: string) => void;
  onDrag: (id: string | null) => void;
  onCancel: () => void;
  onTask: (task: Task) => void;
}

interface RowProps {
  piece: Piece;
  name: string;
  isFirst: boolean;
  isLast: boolean;
  /** El primer texto del informe se lee antes que nada. */
  isLead: boolean;
  isNew: boolean;
  isDragged: boolean;
  isWriting: boolean;
  isPortfolio: boolean;
  as_of: string;
  project_id: string | undefined;
  tools: Tools | undefined;
}

const Row = memo(function Row(props: RowProps) {
  const { piece, name, isDragged, isWriting, tools } = props;
  const isWide = !(piece.type === "chart" && isHalf(piece));
  const orders = tools && <Orders {...props} tools={tools} />;
  return (
    <div
      data-item={piece.id}
      className={cx(
        "group/row relative min-w-0",
        isWide && "@2xl:col-span-2",
        piece.type === "heading" && !props.isFirst && "mt-5",
        tools && piece.type !== "chart" && "pe-10 xl:pe-0",
        isDragged && "rounded-md bg-accent-soft outline-2 outline-accent outline-offset-6",
      )}
    >
      {tools && (
        <DragHandle
          id={piece.id}
          label={`Mover «${name}» con las flechas`}
          className="-start-8 -top-1 absolute w-7 bg-surface opacity-0 focus-visible:opacity-100 group-hover/row:opacity-100 max-lg:hidden"
          onDrag={(isOn) => tools.onDrag(isOn ? piece.id : null)}
          onOver={(other) => tools.onOver(piece.id, other)}
          onStep={(step) => tools.onStep(piece.id, step)}
          onCancel={tools.onCancel}
        />
      )}
      <Content {...props} menu={orders} />
      {orders && piece.type !== "chart" && (
        <span className="-top-1.5 absolute end-0 opacity-0 xl:-end-10 focus-within:opacity-100 group-hover/row:opacity-100 pointer-coarse:opacity-100 has-aria-expanded:opacity-100">
          <Menu
            align="end"
            trigger={<IconButton icon={EllipsisVertical} label={`Opciones de «${name}»`} hint="Opciones" />}
          >
            {orders}
          </Menu>
        </span>
      )}
      {isWriting && (
        <p
          role="status"
          className="absolute inset-0 grid place-items-center rounded-md bg-[color-mix(in_oklab,var(--surface)_82%,transparent)]"
        >
          <span className="overlay flex items-center gap-2 px-3 py-2">
            <Spinner /> Redactando «{name}»…
          </span>
        </p>
      )}
    </div>
  );
});

function Content({
  piece,
  name,
  isLead,
  isNew,
  isPortfolio,
  isWriting,
  as_of,
  project_id,
  tools,
  menu,
}: RowProps & { menu: ReactNode }) {
  if (piece.type === "heading") {
    return (
      <h2 className="text-lg">
        {tools ? (
          <Prose
            label="Título del apartado"
            value={piece.text}
            isLine
            isNew={isNew}
            maxLength={160}
            placeholder="Título del apartado"
            onChange={(text) => tools.onText(piece.id, text)}
            onEmpty={() => tools.onRemove(piece.id, name)}
            className="-ms-1.5"
          />
        ) : (
          piece.text
        )}
      </h2>
    );
  }
  if (piece.type === "text") {
    return tools ? (
      <Prose
        label="Texto"
        value={piece.text}
        isNew={isNew}
        maxLength={6000}
        placeholder="Escribe aquí"
        onChange={(text) => tools.onText(piece.id, text)}
        onEmpty={() => tools.onRemove(piece.id, name)}
        className="-ms-1.5 max-w-prose"
      />
    ) : (
      <p className="max-w-prose whitespace-pre-line text-pretty">
        <Linked>{piece.text}</Linked>
      </p>
    );
  }
  const later = <Later as_of={piece.as_of} report={as_of} />;
  if (piece.type === "statements") {
    const lines: LineTools | undefined =
      tools && !isWriting
        ? {
            onWrite: (key, text) => tools.onLine(piece.id, key, text),
            onRemove: (key) => tools.onRemoveLine(piece.id, name, key),
          }
        : undefined;
    return (
      <>
        <Statements piece={piece} name={name} isLead={isLead} tools={lines} />
        {later}
      </>
    );
  }
  return (
    <>
      {piece.type === "kpis" ? (
        <Kpis piece={piece} />
      ) : piece.type === "health" ? (
        <HealthView piece={piece} isPortfolio={isPortfolio} />
      ) : (
        <ChartView piece={piece} menu={menu} project_id={project_id} />
      )}
      {later}
    </>
  );
}

function Orders({ piece, name, isFirst, isLast, isWriting, tools }: RowProps & { tools: Tools }) {
  const hasAi = useQuery(q.config()).data?.ai_is_external ?? false;
  return (
    <>
      {piece.type === "statements" && (
        <MenuItem
          icon={Sparkles}
          disabled={!hasAi || isWriting}
          hint={hasAi ? undefined : "Sin proveedor de IA"}
          onSelect={() => tools.onTask({ do: "write", piece })}
        >
          Redactar con IA…
        </MenuItem>
      )}
      {piece.type === "chart" && (
        <>
          <MenuItem icon={ChartColumn} onSelect={() => tools.onTask({ do: "change-chart", piece })}>
            Cambiar el gráfico…
          </MenuItem>
          <MenuItem icon={Pencil} onSelect={() => tools.onTask({ do: "rename", piece })}>
            Cambiar el título…
          </MenuItem>
          {canBeHalf(piece) && (
            <MenuItem
              icon={isHalf(piece) ? Maximize2 : Columns2}
              onSelect={() => tools.onWidth(piece.id, isHalf(piece) ? "full" : "half")}
            >
              {isHalf(piece) ? "A todo el ancho" : "A media anchura"}
            </MenuItem>
          )}
        </>
      )}
      {piece.type === "kpis" && (
        <MenuItem icon={Gauge} onSelect={() => tools.onTask({ do: "change-kpis", piece })}>
          Elegir indicadores…
        </MenuItem>
      )}
      <MenuItem icon={ListPlus} onSelect={() => tools.onTask({ do: "add", after: piece.id })}>
        Añadir debajo…
      </MenuItem>
      <MenuItem icon={MoveUp} disabled={isFirst} onSelect={() => tools.onStep(piece.id, -1)}>
        Subir
      </MenuItem>
      <MenuItem icon={MoveDown} disabled={isLast} onSelect={() => tools.onStep(piece.id, 1)}>
        Bajar
      </MenuItem>
      <MenuItem icon={Trash2} danger onSelect={() => tools.onRemove(piece.id, name)}>
        Quitar
      </MenuItem>
    </>
  );
}

const IDEAS = [
  "Más breve",
  "Para dirección, sin tecnicismos",
  "Empieza por lo que hay que decidir",
  "Con tono tranquilo",
];

function WriteDialog({
  name,
  onWrite,
  onClose,
}: {
  name: string;
  onWrite: (instruction: string) => void;
  onClose: () => void;
}) {
  const [text, setText] = useState("");
  return (
    <FormDialog
      title={`Redactar «${name}» con IA`}
      description="Solo usa los datos del informe: una cifra que no esté en ellos sale marcada como «Sin contrastar». Puedes seguir editando mientras tanto."
      submit="Redactar"
      onClose={onClose}
      onSubmit={() => onWrite(text.trim())}
    >
      <TextArea
        name="instruction"
        label="Cómo lo quieres"
        rows={3}
        maxLength={600}
        value={text}
        onChange={(event) => setText(event.target.value)}
      />
      <div className="flex flex-wrap gap-2">
        {IDEAS.map((idea) => (
          <Button
            key={idea}
            size="sm"
            onClick={() => setText(text.trim() ? `${text.trim()}. ${idea}` : idea)}
          >
            {idea}
          </Button>
        ))}
      </div>
    </FormDialog>
  );
}
