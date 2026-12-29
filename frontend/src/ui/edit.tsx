// Campos que se guardan solos: se cambia el valor y ya está. Intro o salir del campo guarda;
// Escape lo deja como estaba.
import { ChevronDown } from "lucide-react";
import { type KeyboardEvent, type ReactNode, type Ref, useId, useRef, useState } from "react";
import { cx } from "@/lib/cx";
import { afterPress } from "@/lib/press";
import { type Option, parseNumber, writeNumber } from "./form";

const FIELD =
  "min-h-control w-full rounded-md border border-transparent bg-transparent px-2 py-1 hover:border-line-2 focus:border-field focus:bg-surface read-only:hover:border-transparent disabled:opacity-100 disabled:hover:border-transparent placeholder:text-ink-2";

/** Una propiedad: su nombre a la izquierda y el valor, que se edita, a la derecha. */
export function Property({
  label,
  children,
  hint,
}: {
  label: string;
  children: (id: string) => ReactNode;
  hint?: ReactNode;
}) {
  const id = useId();
  return (
    <div className="grid grid-cols-[8.5rem_minmax(0,1fr)] items-start gap-x-2 max-sm:grid-cols-[7rem_minmax(0,1fr)]">
      <label htmlFor={id} className="flex min-h-control items-center text-ink-2">
        {label}
      </label>
      <div className="min-w-0">
        {children(id)}
        {hint && <p className="px-2 pb-1 text-ink-2 text-sm">{hint}</p>}
      </div>
    </div>
  );
}

interface EditProps<T> {
  id?: string | undefined;
  value: T;
  /** Si devuelve una promesa y contesta `false`, no se ha podido guardar. */
  onSave: (value: T) => unknown;
  isLocked?: boolean | undefined;
  placeholder?: string | undefined;
  className?: string | undefined;
  "aria-label"?: string | undefined;
}

/** Lo tecleado, ya leído: el valor que se guarda, o por qué no vale. */
type Reading<T> = { value: T } | { problem: string };

/** Lo que necesita un campo de texto para guardarse al salir o con Intro. */
function useCommit<T>(value: string, read: (text: string) => Reading<T>, onSave: (value: T) => unknown) {
  const isCancelled = useRef(false);
  const [problem, setProblem] = useState<string | null>(null);
  // Lo que no se ha podido guardar se queda en el campo: volver a escribirlo sería perderlo.
  const [unsaved, setUnsaved] = useState<string | null>(null);

  async function send(text: string) {
    const reading = read(text);
    const isWrong = "problem" in reading;
    // El aviso ocupa sitio: que no mueva lo que se está pulsando.
    afterPress(() => setProblem(isWrong ? reading.problem : null));
    if (!isWrong) setUnsaved((await onSave(reading.value)) === false ? text : null);
  }

  return {
    note: <Note problem={problem} onRetry={unsaved === null ? undefined : () => void send(unsaved)} />,
    // Si el valor cambia por otro lado, el campo empieza de nuevo con el que hay ahora.
    key: unsaved === null ? `=${value}` : `?${unsaved}`,
    props: {
      defaultValue: unsaved ?? value,
      "aria-invalid": problem ? true : undefined,
      onBlur: (event: { currentTarget: HTMLInputElement | HTMLTextAreaElement }) => {
        const field = event.currentTarget;
        const text = field.value.trim();
        if (isCancelled.current || text === value) {
          field.value = value;
          setUnsaved(null);
          afterPress(() => setProblem(null));
        } else void send(text);
        isCancelled.current = false;
      },
      onKeyDown: (event: KeyboardEvent<HTMLInputElement | HTMLTextAreaElement>) => {
        if (event.nativeEvent.isComposing) return;
        const isLong = event.currentTarget instanceof HTMLTextAreaElement;
        if (event.key === "Enter" && (!isLong || event.ctrlKey || event.metaKey)) {
          event.preventDefault();
          event.currentTarget.blur();
        } else if (event.key === "Escape" && event.currentTarget.value !== value) {
          // Descarta lo escrito sin cerrar la ficha en la que está.
          event.preventDefault();
          event.stopPropagation();
          isCancelled.current = true;
          event.currentTarget.blur();
        }
      },
    },
  };
}

function Note({ problem, onRetry }: { problem: string | null; onRetry: (() => void) | undefined }) {
  return (
    <span role="alert" className="block px-2 text-danger text-sm empty:hidden">
      {problem ??
        (onRetry && (
          <>
            No se ha guardado.{" "}
            <button type="button" className="underline" onClick={onRetry}>
              Reintentar
            </button>
          </>
        ))}
    </span>
  );
}

const readText =
  (isRequired: boolean | undefined) =>
  (text: string): Reading<string | null> =>
    isRequired && !text ? { problem: "No puede quedar vacío." } : { value: text || null };

export function EditText({
  value,
  onSave,
  isLocked,
  suggestions,
  className,
  isRequired,
  maxLength,
  ...rest
}: EditProps<string | null> & {
  suggestions?: readonly string[];
  isRequired?: boolean;
  maxLength?: number;
}) {
  const list = useId();
  const { key, note, props } = useCommit(value ?? "", readText(isRequired), onSave);
  return (
    <>
      <input
        key={key}
        type="text"
        autoComplete="off"
        readOnly={isLocked}
        maxLength={maxLength}
        list={suggestions && !isLocked ? list : undefined}
        className={cx(FIELD, className)}
        {...props}
        {...rest}
      />
      {suggestions && (
        <datalist id={list}>
          {suggestions.map((item) => (
            <option key={item} value={item} />
          ))}
        </datalist>
      )}
      {note}
    </>
  );
}

/** Texto largo que crece con lo que se escribe. */
export function EditArea({
  value,
  onSave,
  isLocked,
  className,
  isLine,
  isRequired,
  ref,
  ...rest
}: EditProps<string | null> & {
  /** Un título: Intro guarda en vez de partir la línea. */
  isLine?: boolean;
  isRequired?: boolean;
  maxLength?: number;
  ref?: Ref<HTMLTextAreaElement>;
}) {
  const { key, note, props } = useCommit(value ?? "", readText(isRequired), onSave);
  return (
    <>
      <textarea
        key={key}
        ref={ref}
        rows={1}
        readOnly={isLocked}
        className={cx(FIELD, "field-sizing-content resize-none leading-5", className)}
        {...props}
        {...rest}
        onKeyDown={(event) => {
          if (isLine && event.key === "Enter" && !event.nativeEvent.isComposing) {
            event.preventDefault();
            event.currentTarget.blur();
          } else props.onKeyDown(event);
        }}
      />
      {note}
    </>
  );
}

export function EditNumber({
  value,
  onSave,
  isLocked,
  min = 0,
  max,
  suffix,
  className,
  ...rest
}: EditProps<number | null> & { min?: number; max?: number; suffix?: string }) {
  const read = (text: string): Reading<number | null> => {
    const number = parseNumber(text);
    if (text && number === null) return { problem: "Escribe un número." };
    if (number !== null && (number < min || (max !== undefined && number > max))) {
      return {
        problem: max === undefined ? `Tiene que ser ${min} o más.` : `Tiene que estar entre ${min} y ${max}.`,
      };
    }
    return { value: number };
  };
  const { key, note, props } = useCommit(writeNumber(value), read, onSave);
  return (
    <>
      <span className="relative flex items-center">
        <input
          key={key}
          type="text"
          inputMode="decimal"
          autoComplete="off"
          readOnly={isLocked}
          className={cx(FIELD, suffix && "pe-9", className)}
          {...props}
          {...rest}
        />
        {suffix && value !== null && (
          <span className="pointer-events-none absolute end-2.5 text-ink-2">{suffix}</span>
        )}
      </span>
      {note}
    </>
  );
}

export function EditDate({ value, onSave, isLocked, className, ...rest }: EditProps<string | null>) {
  return (
    <input
      key={value ?? ""}
      type="date"
      min="2000-01-01"
      max="2100-12-31"
      readOnly={isLocked}
      defaultValue={value ?? ""}
      className={cx(FIELD, !value && "text-ink-2", className)}
      // Al teclear una fecha pasa por valores a medias: se guarda al terminar, no en cada tecla.
      onBlur={(event) => {
        const next = event.target.value;
        if (event.target.validity.badInput || !event.target.validity.valid) {
          event.target.value = value ?? "";
        } else if (next !== (value ?? "")) onSave(next || null);
      }}
      onKeyDown={(event) => {
        if (event.key === "Enter") event.currentTarget.blur();
      }}
      {...rest}
    />
  );
}

export function EditSelect<T extends string>({
  value,
  onSave,
  options,
  empty,
  isLocked,
  className,
  ...rest
}: Omit<EditProps<T | null>, "placeholder"> & { options: readonly Option[]; empty?: string }) {
  return (
    <span className="relative flex items-center">
      <select
        value={value ?? ""}
        disabled={isLocked}
        className={cx(FIELD, "peer cursor-pointer appearance-none truncate pe-7", className)}
        onChange={(event) => onSave((event.target.value || null) as T | null)}
        {...rest}
      >
        {empty !== undefined && <option value="">{empty}</option>}
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
      {!isLocked && (
        <ChevronDown
          size={14}
          aria-hidden="true"
          className="pointer-events-none absolute end-2 text-ink-2 opacity-0 peer-hover:opacity-100 peer-focus:opacity-100 pointer-coarse:opacity-100"
        />
      )}
    </span>
  );
}
