import { ChevronDown, Eye, EyeOff, Search, X } from "lucide-react";
import {
  type ComponentProps,
  createContext,
  type ReactNode,
  type Ref,
  useCallback,
  useContext,
  useId,
  useImperativeHandle,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { errorText } from "@/api/client";
import { cx } from "@/lib/cx";
import { number, shortDate } from "@/lib/format";
import { Button, IconButton } from "./button";
import { Dialog, type DialogProps, useClose } from "./dialog";

// ── Lectura de los valores ──────────────────────────────────────────────

/** «1.234,5», «1234.5» y «1 234,5» son el mismo número. */
export function parseNumber(text: string): number | null {
  const clean = text.replace(/[\s\u00a0€$%h]/g, "");
  if (!clean) return null;
  const normal = clean.includes(",")
    ? clean.replaceAll(".", "").replace(",", ".")
    : /^-?\d{1,3}(\.\d{3})+$/.test(clean)
      ? clean.replaceAll(".", "")
      : clean;
  const value = Number(normal);
  return Number.isFinite(value) ? value : null;
}

/** Un número tal y como se escribe en un campo: con coma y sin puntos de millar. */
export function writeNumber(value: number | null | undefined): string {
  return value === null || value === undefined ? "" : String(value).replace(".", ",");
}

export class Values {
  readonly data: FormData;
  constructor(form: HTMLFormElement) {
    this.data = new FormData(form);
  }
  has(name: string): boolean {
    return this.data.has(name);
  }
  text(name: string): string | null {
    return String(this.data.get(name) ?? "").trim() || null;
  }
  required(name: string): string {
    return this.text(name) ?? "";
  }
  number(name: string): number | null {
    return parseNumber(String(this.data.get(name) ?? ""));
  }
  flag(name: string): boolean {
    return this.data.get(name) !== null;
  }
  all(name: string): string[] {
    return this.data.getAll(name).map(String).filter(Boolean);
  }
  choice<T extends string>(name: string): T | null {
    return this.text(name) as T | null;
  }
}

// ── Formulario ──────────────────────────────────────────────────────────

type Errors = Record<string, string>;
type Control = HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement;

interface FormState {
  errors: Errors;
  recheck: (control: Control) => void;
  /** El valor de partida de un campo ha llegado tarde: no es algo que haya cambiado la persona. */
  settle: (name: string) => void;
}
const ALONE: FormState = { errors: {}, recheck: () => undefined, settle: () => undefined };
const FormContext = createContext<FormState>(ALONE);

function problemOf(control: Control): string | null {
  const { validity, value, dataset } = control;
  if (validity.valueMissing) return dataset.missing ?? "Falta este dato.";
  if (validity.typeMismatch) return "Escribe un correo válido, como nombre@empresa.com.";
  if (validity.tooShort) return `Escribe al menos ${(control as HTMLInputElement).minLength} caracteres.`;
  if (validity.patternMismatch) return control.title || "El formato no es correcto.";
  if (validity.badInput) return "La fecha no es válida.";
  // Los números se comprueban más abajo: aquí solo llegan fechas.
  if (validity.rangeUnderflow)
    return `Tiene que ser a partir del ${shortDate((control as HTMLInputElement).min)}.`;
  if (validity.rangeOverflow) return `Como muy tarde, el ${shortDate((control as HTMLInputElement).max)}.`;
  if (dataset.number !== undefined && value.trim()) {
    const parsed = parseNumber(value);
    if (parsed === null) return "Escribe un número.";
    const [low, high] = [dataset.low, dataset.high].map((limit) =>
      limit === undefined ? null : Number(limit),
    );
    if (low !== null && low !== undefined && parsed < low) return `El mínimo es ${number(low)}.`;
    if (high !== null && high !== undefined && parsed > high) return `El máximo es ${number(high)}.`;
  }
  return null;
}

function controlsOf(form: HTMLFormElement): Control[] {
  return [...form.elements].filter(
    (element): element is Control =>
      (element instanceof HTMLInputElement ||
        element instanceof HTMLSelectElement ||
        element instanceof HTMLTextAreaElement) &&
      Boolean(element.name),
  );
}

export interface FormHandle {
  isDirty: () => boolean;
}

export interface FormProps extends Omit<ComponentProps<"form">, "onSubmit" | "ref"> {
  onSubmit: (values: Values, submitter: string | null) => Promise<unknown> | unknown;
  /** Reglas que miran varios campos a la vez. Devuelve el error de cada campo. */
  check?: (values: Values) => Errors | null | undefined;
  onBusy?: (isBusy: boolean) => void;
  handle?: Ref<FormHandle>;
}

type Entry = [name: string, value: FormDataEntryValue];

const entriesOf = (form: HTMLFormElement | null): Entry[] =>
  form ? [...new FormData(form)].filter(([, value]) => typeof value === "string") : [];
const isSame = (one: readonly Entry[], other: readonly Entry[]) =>
  JSON.stringify(one) === JSON.stringify(other);

export function Form({ onSubmit, check, onBusy, handle, children, ...rest }: FormProps) {
  const form = useRef<HTMLFormElement>(null);
  const initial = useRef<Entry[]>([]);
  const busy = useRef(false);
  const [errors, setErrors] = useState<Errors>({});
  const [failure, setFailure] = useState<string | null>(null);

  useLayoutEffect(() => {
    initial.current = entriesOf(form.current);
  }, []);
  useImperativeHandle(
    handle,
    () => ({ isDirty: () => !isSame(entriesOf(form.current), initial.current) }),
    [],
  );
  const settle = useCallback((name: string) => {
    const now = entriesOf(form.current);
    const others = (entries: readonly Entry[]) => entries.filter(([key]) => key !== name);
    if (isSame(others(now), others(initial.current))) initial.current = now;
  }, []);

  function recheck(control: Control) {
    if (!(control.name in errors)) return;
    const problem = problemOf(control);
    setErrors(({ [control.name]: _, ...others }) =>
      problem ? { ...others, [control.name]: problem } : others,
    );
  }

  async function submit(target: HTMLFormElement, submitter: string | null) {
    if (busy.current) return;
    const found: Errors = {};
    for (const control of controlsOf(target)) {
      const problem = control.disabled ? null : problemOf(control);
      if (problem && !(control.name in found)) found[control.name] = problem;
    }
    const values = new Values(target);
    if (!Object.keys(found).length) Object.assign(found, check?.(values) ?? {});
    setErrors(found);
    setFailure(null);
    const first = controlsOf(target).find((control) => control.name in found);
    if (first) return first.focus();
    const [other] = Object.values(found);
    if (other) return setFailure(other);

    busy.current = true;
    onBusy?.(true);
    try {
      await onSubmit(values, submitter);
      initial.current = entriesOf(form.current);
    } catch (error) {
      setFailure(errorText(error));
    } finally {
      busy.current = false;
      onBusy?.(false);
    }
  }

  return (
    <FormContext value={{ errors, recheck, settle }}>
      <form
        ref={form}
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          event.stopPropagation();
          const submitter = (event.nativeEvent as SubmitEvent).submitter as HTMLButtonElement | null;
          void submit(event.currentTarget, submitter?.value || null);
        }}
        {...rest}
      >
        {children}
        {/* Una rejilla ya separa sus filas. */}
        <div role="alert" className="empty:hidden [form:not(.grid)>&]:mt-4">
          {failure && <p className="rounded-md bg-critical-soft px-3 py-2">{failure}</p>}
        </div>
      </form>
    </FormContext>
  );
}

export interface FormDialogProps
  extends Omit<DialogProps, "children" | "footer" | "isDirty">,
    Pick<FormProps, "onSubmit" | "check"> {
  submit: string;
  children: ReactNode;
  /** Botones a la izquierda del pie, como «Eliminar». */
  aside?: ReactNode;
  submitDisabled?: boolean;
}

/** Diálogo con un formulario dentro. Se cierra solo cuando se ha guardado. */
export function FormDialog({
  onSubmit,
  check,
  submit,
  children,
  aside,
  submitDisabled,
  ...dialog
}: FormDialogProps) {
  const id = useId();
  const handle = useRef<FormHandle>(null);
  const [isBusy, setBusy] = useState(false);
  return (
    <Dialog
      startsInField
      {...dialog}
      isDirty={() => handle.current?.isDirty() ?? false}
      footer={
        <>
          {aside && <div className="me-auto flex gap-2">{aside}</div>}
          <CancelButton />
          <Button type="submit" form={id} variant="primary" busy={isBusy} disabled={submitDisabled}>
            {submit}
          </Button>
        </>
      }
    >
      <ClosingForm id={id} handle={handle} check={check} onSubmit={onSubmit} onBusy={setBusy}>
        {children}
      </ClosingForm>
    </Dialog>
  );
}

/** Un envío que devuelve `false` deja el diálogo abierto: queda otro paso. */
function ClosingForm({ onSubmit, children, ...rest }: FormProps) {
  const close = useClose();
  return (
    <Form
      {...rest}
      className="grid gap-4"
      onSubmit={async (values, submitter) => {
        if ((await onSubmit(values, submitter)) !== false) close(true);
      }}
    >
      {children}
    </Form>
  );
}

function CancelButton() {
  const close = useClose();
  return <Button onClick={() => close()}>Cancelar</Button>;
}

// ── Campos ──────────────────────────────────────────────────────────────

const INPUT =
  "w-full min-h-control rounded-md border border-field bg-surface px-2.5 py-1 placeholder:text-ink-2 hover:border-ink-2 disabled:cursor-not-allowed disabled:bg-sunken disabled:text-ink-2 aria-invalid:border-critical aria-invalid:outline-critical";

export const inputClass = INPUT;

interface FieldProps {
  label: ReactNode;
  name: string;
  hint?: ReactNode;
  /** Texto del error cuando falta: «Escribe el nombre del proyecto». */
  missing?: string;
  /** La etiqueta solo se lee en voz alta: el sitio ya deja claro qué es. */
  quiet?: boolean;
  className?: string | undefined;
}

function useField({ name, hint, missing }: Pick<FieldProps, "name" | "hint" | "missing">) {
  const id = useId();
  const { errors, recheck } = useContext(FormContext);
  const error = errors[name];
  return {
    id,
    error,
    control: {
      id,
      name,
      "data-missing": missing,
      "aria-invalid": error ? true : undefined,
      "aria-describedby": cx(error && `${id}e`, hint ? `${id}h` : null) || undefined,
      onInput: (event: { currentTarget: Control }) => recheck(event.currentTarget),
    },
  };
}

function Shell({
  id,
  label,
  hint,
  error,
  quiet,
  optional,
  className,
  children,
}: Omit<FieldProps, "name"> & {
  id: string;
  error?: string | undefined;
  optional?: boolean;
  children: ReactNode;
}) {
  return (
    <div className={cx("grid content-start gap-1", className)}>
      <label htmlFor={id} className={cx(quiet ? "sr-only" : "font-[560]")}>
        {label}
        {optional && <span className="font-normal text-ink-2"> (opcional)</span>}
      </label>
      {children}
      {error && (
        <p id={`${id}e`} className="text-danger text-sm">
          {error}
        </p>
      )}
      {hint && (
        <p id={`${id}h`} className="text-ink-2 text-sm">
          {hint}
        </p>
      )}
    </div>
  );
}

type InputProps = FieldProps & Omit<ComponentProps<"input">, "name" | "className"> & { suffix?: ReactNode };

export function TextField({ label, name, hint, missing, quiet, className, suffix, ...rest }: InputProps) {
  const { id, error, control } = useField({ name, hint, missing });
  return (
    <Shell
      {...{ id, label, hint, error, quiet, className }}
      optional={!rest.required && !rest.disabled && !quiet}
    >
      <span className="relative flex items-center">
        <input
          type="text"
          autoComplete="off"
          className={cx(INPUT, suffix ? "pe-14" : null)}
          {...control}
          {...rest}
        />
        {suffix && <span className="pointer-events-none absolute end-2.5 text-ink-2">{suffix}</span>}
      </span>
    </Shell>
  );
}

export function PasswordField({ label, name, hint, missing, className, ...rest }: InputProps) {
  const { id, error, control } = useField({ name, hint, missing });
  const [isVisible, setVisible] = useState(false);
  return (
    <Shell {...{ id, label, hint, error, className }}>
      <span className="relative flex items-center">
        <input
          type={isVisible ? "text" : "password"}
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
          required
          className={cx(INPUT, "pe-11")}
          {...control}
          {...rest}
        />
        <span className="absolute end-0.5">
          <IconButton
            icon={isVisible ? EyeOff : Eye}
            label="Mostrar la contraseña"
            aria-pressed={isVisible}
            size="sm"
            onClick={() => setVisible(!isVisible)}
          />
        </span>
      </span>
    </Shell>
  );
}

type NumberProps = Omit<InputProps, "defaultValue" | "min" | "max"> & {
  defaultValue?: number | null | undefined;
  min?: number;
  max?: number;
};

export function NumberField({ defaultValue, min, max, ...rest }: NumberProps) {
  return (
    <TextField
      {...rest}
      inputMode="decimal"
      {...(rest.value === undefined ? { defaultValue: writeNumber(defaultValue) } : {})}
      data-number=""
      data-low={min}
      data-high={max}
    />
  );
}

export function DateField(props: InputProps) {
  return <TextField type="date" min="2000-01-01" max="2100-12-31" {...props} />;
}

type AreaProps = FieldProps & Omit<ComponentProps<"textarea">, "name" | "className">;

export function TextArea({ label, name, hint, missing, quiet, className, ...rest }: AreaProps) {
  const { id, error, control } = useField({ name, hint, missing });
  return (
    <Shell {...{ id, label, hint, error, quiet, className }} optional={!rest.required && !quiet}>
      <textarea
        rows={3}
        className={cx(INPUT, "field-sizing-content max-h-80 py-1.5 leading-5")}
        {...control}
        {...rest}
      />
    </Shell>
  );
}

export interface Option {
  value: string;
  label: string;
  disabled?: boolean;
  /** En una lista larga, el apartado en el que sale. */
  group?: string;
}

export function options(names: Record<string, string>, keys = Object.keys(names)): Option[] {
  return keys.map((value) => ({ value, label: names[value] ?? value }));
}

const asOption = (item: Option) => (
  <option key={item.value} value={item.value} disabled={item.disabled}>
    {item.label}
  </option>
);

type SelectProps = FieldProps &
  Omit<ComponentProps<"select">, "name" | "className" | "children"> & {
    options: readonly Option[];
    /** Primera opción, sin valor: «Sin prioridad». */
    empty?: string | undefined;
  };

export function SelectField({
  label,
  name,
  hint,
  missing,
  quiet,
  className,
  options: items,
  empty,
  ...rest
}: SelectProps) {
  const { id, error, control } = useField({ name, hint, missing });
  const { settle } = useContext(FormContext);
  const element = useRef<HTMLSelectElement>(null);
  const isTouched = useRef(false);

  // El valor de partida puede estar antes que sus opciones, y React solo lo aplica al principio: sin
  // esto quedaría elegida la primera de la lista.
  const first = rest.defaultValue === undefined ? null : String(rest.defaultValue);
  const isThere = first !== null && items.some((item) => item.value === first);
  useLayoutEffect(() => {
    const select = element.current;
    if (!select || !isThere || isTouched.current || select.value === first) return;
    select.value = first ?? "";
    settle(name);
  }, [isThere, first, name, settle]);

  return (
    <Shell {...{ id, label, hint, error, quiet, className }}>
      <span className="relative flex items-center">
        <select
          ref={element}
          className={cx(INPUT, "appearance-none truncate pe-8")}
          {...control}
          {...rest}
          onChange={(event) => {
            isTouched.current = true;
            rest.onChange?.(event);
          }}
        >
          {empty !== undefined && <option value="">{empty}</option>}
          {[...Map.groupBy(items, (item) => item.group)].map(([group, own]) =>
            group ? (
              <optgroup key={group} label={group}>
                {own.map(asOption)}
              </optgroup>
            ) : (
              own.map(asOption)
            ),
          )}
        </select>
        <ChevronDown
          size={16}
          aria-hidden="true"
          className="pointer-events-none absolute end-2.5 text-ink-2"
        />
      </span>
    </Shell>
  );
}

/** Texto libre con sugerencias: la persona puede no estar todavía en el equipo. */
export function SuggestField({ suggestions, ...rest }: InputProps & { suggestions: readonly string[] }) {
  const list = useId();
  return (
    <>
      <TextField {...rest} list={list} />
      <datalist id={list}>
        {suggestions.map((item) => (
          <option key={item} value={item} />
        ))}
      </datalist>
    </>
  );
}

export function CheckField({
  label,
  name,
  hint,
  className,
  ...rest
}: FieldProps & Omit<ComponentProps<"input">, "name" | "className">) {
  const id = useId();
  return (
    <div className={cx("grid grid-cols-[auto_1fr] items-start gap-x-2.5", className)}>
      <input
        id={id}
        name={name}
        type="checkbox"
        value="on"
        aria-describedby={hint ? `${id}h` : undefined}
        className="mt-0.5 size-4 accent-accent"
        {...rest}
      />
      <label htmlFor={id}>{label}</label>
      {hint && (
        <p id={`${id}h`} className="col-start-2 text-ink-2 text-sm">
          {hint}
        </p>
      )}
    </div>
  );
}

/** Hasta cinco opciones que se excluyen: se ven todas a la vez. */
export function RadioField({
  label,
  name,
  options: items,
  hint,
  className,
  defaultValue,
  value,
  onChange,
}: FieldProps & {
  options: readonly (Option & { hint?: string })[];
  defaultValue?: string | undefined;
  value?: string;
  onChange?: (value: string) => void;
}) {
  const id = useId();
  return (
    <fieldset className={cx("grid gap-1.5", className)} aria-describedby={hint ? `${id}h` : undefined}>
      <legend className="mb-1.5 font-[560]">{label}</legend>
      <div className="flex flex-wrap gap-x-5 gap-y-2">
        {items.map((item) => (
          <label key={item.value} className="flex items-start gap-2">
            <input
              type="radio"
              name={name}
              value={item.value}
              className="mt-0.5 size-4 accent-accent"
              {...(value === undefined
                ? { defaultChecked: item.value === defaultValue }
                : { checked: item.value === value })}
              onChange={() => onChange?.(item.value)}
            />
            <span>
              {item.label}
              {item.hint && <span className="block text-ink-2 text-sm">{item.hint}</span>}
            </span>
          </label>
        ))}
      </div>
      {hint && (
        <p id={`${id}h`} className="text-ink-2 text-sm">
          {hint}
        </p>
      )}
    </fieldset>
  );
}

/** Interruptor: cambia algo en el acto, sin botón de guardar. */
export function Switch({
  checked,
  label,
  onChange,
  disabled,
  quiet,
}: {
  checked: boolean;
  label: string;
  onChange: (checked: boolean) => void;
  disabled?: boolean;
  quiet?: boolean;
}) {
  return (
    <label className="inline-flex items-center gap-2.5">
      <span className="relative inline-flex">
        <input
          type="checkbox"
          // biome-ignore lint/a11y/useAriaPropsForRole: una casilla ya dice sola si está marcada
          role="switch"
          // Donde el navegador ya lo trae, también vibra al tocarlo.
          {...{ switch: "" }}
          className="peer absolute inset-0 z-1 size-full opacity-0"
          checked={checked}
          disabled={disabled}
          onChange={(event) => onChange(event.target.checked)}
        />
        <span
          aria-hidden="true"
          className="flex h-5 w-9 items-center rounded-full bg-field p-0.5 transition-colors peer-checked:bg-accent peer-focus-visible:outline-2 peer-focus-visible:outline-accent peer-focus-visible:outline-offset-2 peer-disabled:opacity-50 [&>i]:transition-transform peer-checked:[&>i]:translate-x-4"
        >
          <i className="block size-4 rounded-full bg-surface" />
        </span>
      </span>
      <span className={quiet ? "sr-only" : ""}>{label}</span>
    </label>
  );
}

/** Pocas vistas de lo mismo: se elige una y el contenido cambia al momento. */
export function Segmented<T extends string>({
  label,
  value,
  onChange,
  options: items,
}: {
  label: string;
  value: T;
  onChange: (value: T) => void;
  options: readonly { value: T; label: ReactNode; title?: string }[];
}) {
  const name = useId();
  return (
    <fieldset className="inline-flex max-w-full rounded-md bg-sunken p-0.5">
      <legend className="sr-only">{label}</legend>
      {items.map((item) => (
        <label
          key={item.value}
          title={item.title}
          className="inline-flex min-h-[calc(var(--control)-.25rem)] cursor-pointer items-center gap-1.5 whitespace-nowrap rounded-[.4rem] px-3 font-[560] text-ink-2 hover:text-ink has-checked:bg-surface has-checked:text-ink has-checked:shadow-sm has-focus-visible:outline-2 has-focus-visible:outline-accent"
        >
          <input
            type="radio"
            name={name}
            className="sr-only"
            checked={item.value === value}
            onChange={() => onChange(item.value)}
          />
          {item.label}
        </label>
      ))}
    </fieldset>
  );
}

export function SearchBox({
  value,
  onChange,
  label,
  className,
}: {
  value: string;
  onChange: (value: string) => void;
  label: string;
  className?: string;
}) {
  const input = useRef<HTMLInputElement>(null);
  return (
    <search className={cx("relative inline-flex items-center", className)}>
      <Search size={16} strokeWidth={1.75} aria-hidden="true" className="absolute start-2.5 text-ink-2" />
      <input
        ref={input}
        type="search"
        value={value}
        aria-label={label}
        placeholder={label}
        enterKeyHint="search"
        className={cx(INPUT, "ps-8 pe-8 [&::-webkit-search-cancel-button]:hidden")}
        onChange={(event) => onChange(event.target.value)}
      />
      {value && (
        <button
          type="button"
          aria-label="Borrar la búsqueda"
          className="absolute end-1 grid size-7 place-items-center rounded-md hover:bg-hover"
          onClick={() => {
            onChange("");
            input.current?.focus();
          }}
        >
          <X size={14} aria-hidden="true" />
        </button>
      )}
    </search>
  );
}

/** Filtro compacto de una barra: la etiqueta va dentro del propio desplegable. */
export function FilterSelect({
  label,
  value,
  onChange,
  options: items,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  options: readonly Option[];
}) {
  return (
    <span className="relative inline-flex items-center">
      <select
        aria-label={label}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className={cx(
          // Con el ancho de lo elegido, no con el de la opción más larga: no cambia al llegar la lista.
          "field-sizing-content min-h-control max-w-52 cursor-pointer appearance-none truncate rounded-md border bg-surface ps-2.5 pe-7 hover:bg-[color-mix(in_oklab,var(--surface)_95%,var(--ink))]",
          value ? "border-accent font-[560]" : "border-field",
        )}
      >
        <option value="">{label}</option>
        {items.map((item) => (
          <option key={item.value} value={item.value}>
            {item.label}
          </option>
        ))}
      </select>
      <ChevronDown size={14} aria-hidden="true" className="pointer-events-none absolute end-2 text-ink-2" />
    </span>
  );
}
