import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, ChevronDown, Folder, Square } from "lucide-react";
import { type ReactNode, type RefObject, useCallback, useEffect, useRef, useState } from "react";
import { useMatch } from "react-router";
import { ApiError } from "@/api/client";
import { q } from "@/api/queries";
import type { AskedChartIn } from "@/api/schema";
import { cx } from "@/lib/cx";
import { useProjects } from "@/project/picker";
import { pendingQuestion, takeAssistantFocus } from "@/shell/ui";
import { Button, IconButton } from "@/ui/button";
import { Menu, MenuChoice, MenuChoices, MenuDivider } from "@/ui/menu";
import { Bones } from "@/ui/page";
import { Answer, Suggestion } from "./answer";
import { ask, live, openConversation, openTalk, stop, turnsOf } from "./talk";

/** La conversación y el cuadro para preguntar. En su pantalla se desplaza la página entera. */
export function Thread({ isPage }: { isPage?: boolean }) {
  const client = useQueryClient();
  const id = openTalk.use();
  const running = live.use();
  const now = running && running.conversation_id === id ? running : null;
  const saved = useQuery({ ...q.conversation(id ?? ""), enabled: Boolean(id) });
  const [project_id, setProject] = useScope(saved.data?.project_id);
  const box = useRef<HTMLDivElement>(null);
  const content = useRef<HTMLDivElement>(null);
  const field = useRef<HTMLTextAreaElement>(null);
  const turns = turnsOf(saved.data?.messages ?? [], now);
  const { isAway, toEnd } = useFollow(turns.length > 0, isPage ? null : box, content);

  const send = useCallback(
    (text: string, about: string | null | undefined = project_id, chart?: AskedChartIn) => {
      toEnd();
      void ask(client, text, about ?? undefined, chart);
    },
    [client, project_id, toEnd],
  );

  // Alguien ha preguntado desde otro sitio: un gráfico, un indicador o el buscador.
  const pending = pendingQuestion.use();
  useEffect(() => {
    const question = pending && pendingQuestion.get();
    if (!question) return;
    pendingQuestion.set(null);
    // Lo que venga después, como las preguntas que se sugieren, sigue hablando de lo mismo.
    if (question.project_id !== undefined) setProject(question.project_id);
    send(question.text, question.project_id, question.chart);
  }, [pending, send, setProject]);

  // Se borró desde otro dispositivo: se empieza de cero. Una pregunta en marcha ya lo hace sola.
  const isRunning = now?.state === "running";
  const isLost = saved.error instanceof ApiError && saved.error.status === 404;
  useEffect(() => {
    if (isLost && !isRunning) openConversation(client, null);
  }, [isLost, isRunning, client]);

  const isLoading = Boolean(id) && saved.isPending && !now;
  return (
    <>
      <div
        ref={box}
        className={cx("min-h-0 flex-1", !isPage && "overflow-y-auto overscroll-contain px-4 py-4")}
      >
        <div ref={content}>
          {isLoading ? (
            <Bones rows={5} />
          ) : turns.length ? (
            <div role="log" aria-label="Conversación" aria-busy={isRunning} className="grid gap-5">
              {turns.map((message, index) => {
                const isLast = index === turns.length - 1;
                if (message.role === "user") return <Question key={message.id} text={message.text} />;
                const isNow = now?.message_id === message.id && message.answer === now.answer;
                return (
                  <Answer
                    key={message.id}
                    message={message}
                    place={id ? { conversation_id: id, message_id: message.id } : null}
                    isRunning={isNow && isRunning}
                    isLast={isLast}
                    onAsk={send}
                  >
                    {isNow && now.state === "stopped" && (
                      <p className="text-ink-2">Has parado la respuesta.</p>
                    )}
                    {isNow && now.state === "failed" && (
                      <p className="flex flex-wrap items-center gap-2" role="alert">
                        {now.error}
                        <Button
                          size="sm"
                          onClick={() => send(now.question, now.project_id ?? null, now.chart)}
                        >
                          Reintentar
                        </Button>
                      </p>
                    )}
                  </Answer>
                );
              })}
            </div>
          ) : (
            <Start project_id={project_id} onAsk={send} />
          )}
        </div>
      </div>
      <div
        className={cx(
          "relative bg-surface",
          isPage
            ? "sticky bottom-[calc(3.5rem+env(safe-area-inset-bottom))] pt-3 pb-3 sm:bottom-0 sm:pb-5"
            : "px-3 pb-3",
        )}
      >
        {isAway && turns.length > 0 && (
          <span className="-top-11 absolute inset-x-0 flex justify-center">
            <IconButton
              icon={ArrowDown}
              label="Ir al final de la conversación"
              hint="Ir al final"
              className="border border-line-2 bg-surface shadow-lg"
              onClick={() => {
                // El botón desaparece al llegar: el foco pasa a lo que toca después.
                if (matchMedia("(pointer: fine)").matches) field.current?.focus({ preventScroll: true });
                toEnd("smooth");
              }}
            />
          </span>
        )}
        <Composer
          field={field}
          isRunning={isRunning}
          onAsk={send}
          onStop={() => stop(client)}
          scope={<Scope value={project_id} onChange={setProject} />}
        />
      </div>
    </>
  );
}

function Question({ text }: { text: string }) {
  return (
    <p className="ms-10 justify-self-end whitespace-pre-wrap rounded-lg bg-sunken px-3.5 py-2 [overflow-wrap:anywhere]">
      <span className="sr-only">Tu pregunta: </span>
      {text}
    </p>
  );
}

function Start({ project_id, onAsk }: { project_id: string | undefined; onAsk: (question: string) => void }) {
  const status = useQuery(q.assistant(project_id)).data;
  return (
    <div className="grid gap-4">
      <p className="max-w-prose text-pretty text-md">
        Pregunta por tus proyectos, pide un gráfico o un informe, o dile qué hay que cambiar. Cada cifra lleva
        su fuente, y ningún cambio se hace sin que lo apliques tú.
      </p>
      {status && (
        <>
          <ul className="grid justify-items-start gap-0.5">
            {status.suggestions.map((question) => (
              <li key={question}>
                <Suggestion text={question} onAsk={onAsk} />
              </li>
            ))}
          </ul>
          <p className="max-w-prose text-pretty text-ink-2 text-sm">
            {status.problem
              ? `${status.problem} Mientras tanto responde el motor incluido, sin IA externa.`
              : status.is_ai
                ? `Responde ${status.model ?? "el proveedor de IA configurado"}. Solo ve los proyectos a los que tienes acceso.`
                : "Responde el motor incluido: entiende las preguntas habituales y no envía nada fuera. Con un proveedor de IA configurado, la conversación es libre."}
          </p>
        </>
      )}
    </div>
  );
}

// ── Preguntar ────────────────────────────────────────────────────────────

function Composer({
  field,
  isRunning,
  scope,
  onAsk,
  onStop,
}: {
  field: RefObject<HTMLTextAreaElement | null>;
  isRunning: boolean;
  scope: ReactNode;
  onAsk: (text: string) => void;
  onStop: () => void;
}) {
  const [text, setText] = useState("");
  useEffect(() => {
    if (takeAssistantFocus()) field.current?.focus({ preventScroll: true });
  }, [field]);
  return (
    <form
      className="rounded-lg border border-field bg-surface focus-within:border-accent focus-within:outline-1 focus-within:outline-accent"
      onSubmit={(event) => {
        event.preventDefault();
        const question = text.trim();
        if (!question || isRunning) return;
        setText("");
        onAsk(question);
      }}
    >
      <textarea
        ref={field}
        rows={2}
        value={text}
        maxLength={2000}
        aria-label="Tu pregunta"
        placeholder="Pregunta o pide un cambio"
        enterKeyHint="send"
        className="field-sizing-content block max-h-52 min-h-15 w-full resize-none bg-transparent px-3.5 pt-3 outline-none placeholder:text-ink-2"
        onChange={(event) => setText(event.target.value)}
        onKeyDown={(event) => {
          // Mientras se compone un carácter, Intro lo confirma: no envía.
          if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
          event.preventDefault();
          event.currentTarget.form?.requestSubmit();
        }}
      />
      <div className="flex items-center justify-between gap-2 p-1.5">
        {scope}
        {isRunning ? (
          <IconButton
            icon={Square}
            label="Parar la respuesta"
            hint="Parar"
            variant="default"
            onClick={onStop}
          />
        ) : (
          <IconButton type="submit" icon={ArrowUp} label="Preguntar" variant="primary" />
        )}
      </div>
    </form>
  );
}

/** De qué se habla: lo que esté abierto en pantalla, mientras no se elija otra cosa. */
function useScope(
  talked: string | null | undefined,
): [project_id: string | undefined, set: (id: string | null) => void] {
  const open = useMatch("/projects/:id/*")?.params.id;
  const [picked, setPicked] = useState<{ on: string | undefined; id: string | null } | null>(null);
  const set = useCallback((id: string | null) => setPicked({ on: open, id }), [open]);
  // Lo elegido vale para la pantalla en la que se eligió.
  return [(picked && picked.on === open ? picked.id : (open ?? talked)) ?? undefined, set];
}

function Scope({ value, onChange }: { value: string | undefined; onChange: (id: string | null) => void }) {
  const projects = useProjects(value);
  const name = projects.find((project) => project.id === value)?.name ?? "Toda la cartera";
  return (
    <Menu
      align="up"
      trigger={
        <Button
          size="sm"
          variant="quiet"
          icon={Folder}
          aria-label={`Preguntar sobre: ${name}`}
          className="min-w-0"
        >
          <span className="truncate">{name}</span>
          <ChevronDown size={14} aria-hidden="true" className="shrink-0 text-ink-2" />
        </Button>
      }
    >
      <MenuChoices label="Preguntar sobre">
        <MenuChoice checked={!value} onSelect={() => onChange(null)}>
          Toda la cartera
        </MenuChoice>
        <MenuDivider />
        {projects.map((project) => (
          <MenuChoice key={project.id} checked={project.id === value} onSelect={() => onChange(project.id)}>
            {project.name}
          </MenuChoice>
        ))}
      </MenuChoices>
    </Menu>
  );
}

// ── Desplazamiento ───────────────────────────────────────────────────────

const NEAR = 90;

/** Sigue a la respuesta mientras llega, salvo que se haya subido a leer algo. */
function useFollow(
  isOn: boolean,
  box: RefObject<HTMLElement | null> | null,
  content: RefObject<HTMLElement | null>,
) {
  const isFollowing = useRef(true);
  const [isAway, setAway] = useState(false);
  const scroller = useCallback(
    () => (box ? box.current : document.scrollingElement) as HTMLElement | null,
    [box],
  );
  const toEnd = useCallback(
    (behavior: ScrollBehavior = "auto") => {
      isFollowing.current = true;
      setAway(false);
      const area = scroller();
      const isStill = matchMedia("(prefers-reduced-motion: reduce)").matches;
      area?.scrollTo({ top: area.scrollHeight, behavior: isStill ? "auto" : behavior });
    },
    [scroller],
  );
  useEffect(() => {
    const area = scroller();
    if (!area || !content.current) return;
    const source = box ? area : window;
    let last = area.scrollTop;
    const onScroll = () => {
      const isNear = area.scrollHeight - area.scrollTop - area.clientHeight < NEAR;
      // Solo deja de seguir quien sube. Si la respuesta crece antes de que llegue el aviso del
      // último desplazamiento, el final queda lejos sin que nadie se haya movido.
      if (isNear) isFollowing.current = true;
      else if (area.scrollTop < last - 1) isFollowing.current = false;
      last = area.scrollTop;
      setAway(!isNear && !isFollowing.current);
    };
    source.addEventListener("scroll", onScroll, { passive: true });
    const watch = new ResizeObserver(() => {
      if (!isOn) return;
      if (isFollowing.current) area.scrollTo({ top: area.scrollHeight });
      else onScroll();
    });
    watch.observe(content.current);
    return () => {
      source.removeEventListener("scroll", onScroll);
      watch.disconnect();
    };
  }, [isOn, box, content, scroller]);
  return { isAway, toEnd };
}
