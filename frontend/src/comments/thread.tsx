import { useQuery } from "@tanstack/react-query";
import { type KeyboardEvent, type ReactNode, useId, useMemo, useRef, useState } from "react";
import { api } from "@/api/client";
import { q, useAction } from "@/api/queries";
import type { CommentOut, ThreadOut } from "@/api/schema";
import { cx } from "@/lib/cx";
import { ago, fold, moment, plural } from "@/lib/format";
import { useMe } from "@/session";
import { Button } from "@/ui/button";
import { inputClass } from "@/ui/form";
import { Linked } from "@/ui/linked";
import { Bones, Loaded } from "@/ui/page";
import { Avatar } from "@/ui/status";

type Target = CommentOut["target"];
type Mentionable = ThreadOut["people"][number];

export type CommentPlace =
  | { project_id: string; target: Exclude<Target, "report">; key?: string }
  | { report_id: string; target: "report"; key?: string };

/** La conversación sobre una cosa concreta: un proyecto, una tarea, un riesgo o un informe. */
export function Comments({ place, empty }: { place: CommentPlace; empty?: ReactNode }) {
  const scope = "report_id" in place ? { report_id: place.report_id } : { project_id: place.project_id };
  const thread = useQuery(q.comments(scope));
  return (
    <Loaded query={thread} bones={<Bones rows={2} />}>
      {(data) => {
        const own = data.comments.filter(
          (comment) => comment.target === place.target && (comment.key ?? "") === (place.key ?? ""),
        );
        return (
          <div className="grid gap-4">
            {own.length > 0 && (
              <ol className="grid gap-4">
                {own.map((comment) => (
                  <Comment key={comment.id} comment={comment} people={data.people} />
                ))}
              </ol>
            )}
            {!own.length && empty && <p className="text-ink-2">{empty}</p>}
            <Composer place={place} people={data.people} />
          </div>
        );
      }}
    </Loaded>
  );
}

const TOUCHES = [["comments"], ["work"]];

function Comment({ comment, people }: { comment: CommentOut; people: readonly Mentionable[] }) {
  const me = useMe();
  const [isEditing, setEditing] = useState(false);
  const isMine = comment.author_id === me.id;
  const path = { comment_id: comment.id };
  const save = useAction((text: string) => api.patch("/comments/{comment_id}", { path, body: { text } }), {
    touches: TOUCHES,
    onDone: () => setEditing(false),
  });
  const remove = useAction(() => api.delete("/comments/{comment_id}", { path }), {
    touches: TOUCHES,
    done: "Comentario borrado",
  });
  return (
    <li className="grid grid-cols-[auto_1fr] gap-x-3">
      <Avatar name={comment.author} size={28} />
      <div className="min-w-0">
        <p className="flex flex-wrap items-baseline gap-x-2">
          <span className="font-[600]">{comment.author}</span>
          <time
            dateTime={comment.created_at}
            title={moment(comment.created_at)}
            className="text-ink-2 text-sm"
          >
            {ago(comment.created_at)}
            {comment.edited_at && ", editado"}
          </time>
        </p>
        {isEditing ? (
          <TextBox
            people={people}
            initial={comment.text}
            label="Cambiar el comentario"
            submit="Guardar"
            isBusy={save.isPending}
            onCancel={() => setEditing(false)}
            onSubmit={(text) => save.mutateAsync(text)}
          />
        ) : (
          <p className="whitespace-pre-wrap [overflow-wrap:anywhere]">
            <Mentions text={comment.text} people={people} />
          </p>
        )}
        {isMine && !isEditing && (
          <p className="mt-0.5 flex gap-3 text-ink-2 text-sm">
            <button type="button" className="hover:text-ink hover:underline" onClick={() => setEditing(true)}>
              Editar
            </button>
            <button type="button" className="hover:text-ink hover:underline" onClick={() => remove.mutate()}>
              Borrar
            </button>
          </p>
        )}
      </div>
    </li>
  );
}

/** Resalta «@Nombre» solo si es alguien que puede leerlo, y hace pulsables las direcciones web. */
function Mentions({ text, people }: { text: string; people: readonly Mentionable[] }) {
  const names = people.map((person) => person.name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  if (!names.length || !text.includes("@")) return <Linked>{text}</Linked>;
  const parts = text.split(new RegExp(`(@(?:${names.sort((a, b) => b.length - a.length).join("|")}))`, "i"));
  return parts.map((part, index) =>
    index % 2 ? (
      // biome-ignore lint/suspicious/noArrayIndexKey: trozos de un mismo texto, siempre en su sitio
      <span key={index} className="rounded-sm bg-accent-soft px-0.5 font-[560]">
        {part}
      </span>
    ) : (
      // biome-ignore lint/suspicious/noArrayIndexKey: por lo mismo
      <Linked key={index}>{part}</Linked>
    ),
  );
}

function Composer({ place, people }: { place: CommentPlace; people: readonly Mentionable[] }) {
  const [round, setRound] = useState(0);
  const send = useAction((text: string) => api.post("/comments", { body: { ...place, text } }), {
    touches: TOUCHES,
    // Un formulario nuevo: vacío y sin el texto que se acaba de enviar.
    onDone: () => setRound(round + 1),
  });
  return (
    <TextBox
      key={round}
      people={people}
      label="Escribir un comentario"
      submit="Comentar"
      isBusy={send.isPending}
      hasFocus={round > 0}
      onSubmit={(text) => send.mutateAsync(text)}
    />
  );
}

/** Cuadro de texto que propone a quién mencionar al escribir «@». */
function TextBox({
  people,
  initial = "",
  label,
  submit,
  isBusy,
  hasFocus,
  onSubmit,
  onCancel,
}: {
  people: readonly Mentionable[];
  initial?: string;
  label: string;
  submit: string;
  isBusy: boolean;
  hasFocus?: boolean;
  onSubmit: (text: string) => Promise<unknown>;
  onCancel?: () => void;
}) {
  const [text, setText] = useState(initial);
  const [caret, setCaret] = useState(initial.length);
  const [active, setActive] = useState(0);
  const [isClosed, setClosed] = useState(false);
  const area = useRef<HTMLTextAreaElement>(null);
  const list = useId();

  const typed = /(?:^|[\s(])@([^\s@][^@\n]{0,40}|)$/.exec(text.slice(0, caret))?.[1];
  const found = useMemo(() => {
    if (typed === undefined) return [];
    return people.filter((person) => fold(person.name).includes(fold(typed))).slice(0, 6);
  }, [people, typed]);
  const isOpen = found.length > 0 && !isClosed && typed !== found[0]?.name;

  function mention(person: Mentionable) {
    const start = caret - (typed?.length ?? 0);
    const next = `${text.slice(0, start)}${person.name} ${text.slice(caret)}`;
    const at = start + person.name.length + 1;
    setText(next);
    setCaret(at);
    setActive(0);
    requestAnimationFrame(() => area.current?.setSelectionRange(at, at));
  }

  function send() {
    const clean = text.trim();
    if (clean && !isBusy) void onSubmit(clean).catch(() => undefined);
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    // Mientras se compone un carácter, Intro lo confirma: no es nuestro.
    if (event.nativeEvent.isComposing) return;
    if (isOpen) {
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        setActive((active + (event.key === "ArrowDown" ? 1 : -1) + found.length) % found.length);
        return;
      }
      if (event.key === "Enter" || event.key === "Tab") {
        event.preventDefault();
        const person = found[active];
        if (person) mention(person);
        return;
      }
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        setClosed(true);
        return;
      }
    }
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      send();
    }
  }

  return (
    <form
      className="relative grid gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        event.stopPropagation();
        send();
      }}
    >
      <textarea
        ref={area}
        // biome-ignore lint/a11y/noAutofocus: se acaba de enviar otro y se sigue escribiendo
        autoFocus={hasFocus ?? Boolean(onCancel)}
        aria-label={label}
        placeholder={onCancel ? undefined : "Escribe un comentario. Con @ avisas a alguien."}
        rows={onCancel ? 3 : 2}
        maxLength={4000}
        value={text}
        // Un área de texto no puede declararse «combobox»: se dice lo mismo sin cambiarle el papel.
        aria-haspopup="listbox"
        aria-controls={isOpen ? list : undefined}
        aria-autocomplete="list"
        aria-activedescendant={isOpen ? `${list}-${active}` : undefined}
        className={cx(inputClass, "field-sizing-content max-h-60 resize-none py-2 leading-5")}
        onChange={(event) => {
          setText(event.target.value);
          setCaret(event.target.selectionStart);
          setClosed(false);
          setActive(0);
        }}
        onSelect={(event) => setCaret(event.currentTarget.selectionStart)}
        onKeyDown={onKeyDown}
        onBlur={() => setClosed(true)}
        onFocus={() => setClosed(false)}
      />
      <p role="status" className="sr-only">
        {isOpen && `${plural(found.length, "persona")}. Con las flechas eliges y con Intro la mencionas.`}
      </p>
      {isOpen && (
        <div
          id={list}
          role="listbox"
          aria-label="Personas"
          className="overlay absolute inset-x-0 top-full z-10 -mt-10 max-w-72 p-1"
        >
          {found.map((person, index) => (
            <div
              key={person.id}
              id={`${list}-${index}`}
              role="option"
              tabIndex={-1}
              aria-selected={index === active}
              className="flex min-h-control cursor-pointer items-center gap-2 rounded-md px-2 aria-selected:bg-hover"
              onPointerDown={(event) => {
                event.preventDefault();
                mention(person);
              }}
            >
              <Avatar name={person.name} size={22} />
              {person.name}
            </div>
          ))}
        </div>
      )}
      {(text.trim() || onCancel) && (
        <div className="flex gap-2">
          <Button type="submit" variant="primary" size="sm" busy={isBusy} disabled={!text.trim()}>
            {submit}
          </Button>
          {onCancel && (
            <Button size="sm" onClick={onCancel}>
              Cancelar
            </Button>
          )}
        </div>
      )}
    </form>
  );
}
