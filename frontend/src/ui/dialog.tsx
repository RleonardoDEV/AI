import { X } from "lucide-react";
import {
  createContext,
  type ReactNode,
  type SyntheticEvent,
  useContext,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { cx } from "@/lib/cx";
import { Button, IconButton } from "./button";
import { useModal } from "./modals";
import { ModalErrors } from "./toast";

const CloseContext = createContext<(force?: boolean) => void>(() => undefined);

/** Cierra el diálogo en el que está el componente. */
export function useClose() {
  return useContext(CloseContext);
}

const knowsClosedBy = "closedBy" in (globalThis.HTMLDialogElement?.prototype ?? {});

export interface DialogProps {
  title: ReactNode;
  children: ReactNode;
  onClose: () => void;
  footer?: ReactNode;
  description?: ReactNode;
  /** Ficha lateral en lugar de ventana centrada. */
  sheet?: boolean;
  width?: string;
  /** Devuelve verdadero si hay algo sin guardar: entonces pregunta antes de cerrar. */
  isDirty?: () => boolean;
  actions?: ReactNode;
  /** El contenido llega hasta el borde. */
  flush?: boolean;
  /** Tan alta como se pueda, aunque sobre sitio: el contenido se reparte la altura. */
  tall?: boolean;
  /** Al abrir, el foco va al primer campo si está a la vista; si no, al título, y se lee de qué va. */
  startsInField?: boolean;
}

const FIELD =
  ":is(input:not([type=hidden], [type=checkbox], [type=radio], [type=file]), textarea, select):enabled";

const bottomOf = (element: Element) => element.getBoundingClientRect().bottom;

export function Dialog(props: DialogProps) {
  const { title, children, onClose, footer, description, sheet, width, isDirty, actions } = props;
  const { flush, tall, startsInField } = props;
  const dialog = useRef<HTMLDialogElement>(null);
  const body = useRef<HTMLDivElement>(null);
  const pressedOutside = useRef(false);
  const [asks, setAsks] = useState(false);
  const isInFront = useModal(dialog);
  const id = useId();

  useLayoutEffect(() => {
    const element = dialog.current;
    if (!element) return;
    if (!element.open) {
      element.showModal();
      const wanted = element.querySelector<HTMLElement>("[data-autofocus]");
      const field = startsInField ? element.querySelector<HTMLElement>(FIELD) : null;
      // En un teléfono puede quedar tan abajo que la ventana se abriría por el final.
      const isInSight = field && bottomOf(field) <= bottomOf(body.current ?? element);
      (wanted ?? (isInSight ? field : element.querySelector<HTMLElement>("h1")))?.focus();
    }
    // El navegador devuelve el foco a quien abrió, pero solo si el diálogo se cierra antes de
    // quitarlo del documento. Y antes de que se abra el que lo sustituya, si lo hay.
    return () => element.close();
  }, [startsInField]);

  function close(force = false) {
    if (!force && isDirty?.()) setAsks(true);
    else dialog.current?.close();
  }

  function isOutside(event: { clientX: number; clientY: number }): boolean {
    const box = dialog.current?.getBoundingClientRect();
    if (!box) return false;
    return (
      event.clientX < box.left ||
      event.clientX > box.right ||
      event.clientY < box.top ||
      event.clientY > box.bottom
    );
  }

  return (
    <CloseContext value={close}>
      <dialog
        ref={dialog}
        className={cx("overlay dialog", sheet && "sheet", tall && "tall")}
        style={width ? ({ "--dialog": width } as object) : undefined}
        aria-labelledby={id}
        closedby={isDirty ? "closerequest" : "any"}
        // El aviso llega un instante después: si mientras tanto se ha vuelto a abrir, no cuenta.
        onClose={(event) => {
          if (event.target === dialog.current && !dialog.current.open) onClose();
        }}
        onCancel={(event: SyntheticEvent) => {
          if (event.target !== dialog.current || !isDirty?.()) return;
          event.preventDefault();
          setAsks(true);
        }}
        // Donde no existe `closedby`: se cierra solo si se pulsa y se suelta fuera.
        onPointerDown={(event) => {
          pressedOutside.current = !knowsClosedBy && !isDirty && isOutside(event);
        }}
        onPointerUp={(event) => {
          if (pressedOutside.current && isOutside(event)) dialog.current?.close();
        }}
      >
        <header className="flex items-start gap-3 border-line border-b px-5 py-3.5">
          <div className="min-w-0 flex-1 self-center">
            <h1 id={id} tabIndex={-1} className="text-lg outline-none">
              {title}
            </h1>
            {description && <p className="mt-0.5 text-ink-2">{description}</p>}
          </div>
          {actions}
          <IconButton icon={X} label="Cerrar" onClick={() => close()} className="-me-1.5" />
        </header>
        <div
          ref={body}
          className={cx("min-h-0 flex-1 overflow-y-auto overscroll-contain", !flush && "px-5 py-4")}
        >
          {children}
        </div>
        {isInFront && <ModalErrors />}
        {asks ? (
          <footer className="flex flex-wrap items-center gap-2 border-line border-t bg-warning-soft px-5 py-3">
            <p id={`${id}w`} className="me-auto max-sm:w-full">
              Hay cambios sin guardar.
            </p>
            <Button variant="danger" onClick={() => dialog.current?.close()}>
              Descartar
            </Button>
            <Button autoFocus aria-describedby={`${id}w`} onClick={() => setAsks(false)}>
              Seguir editando
            </Button>
          </footer>
        ) : (
          footer && (
            <footer className="flex flex-wrap items-center justify-end gap-2 border-line border-t px-5 py-3">
              {footer}
            </footer>
          )
        )}
      </dialog>
    </CloseContext>
  );
}

interface Question {
  title: string;
  text?: ReactNode;
  action: string;
  /** La acción no destruye nada: el botón es el principal y no el rojo. */
  isSafe?: boolean;
  resolve: (accepted: boolean) => void;
}

let ask: ((question: Question) => void) | null = null;

/** Pregunta antes de algo que no se deshace. `await confirm({ title, action })`. */
export function confirm(question: Omit<Question, "resolve">): Promise<boolean> {
  return new Promise((resolve) => {
    if (ask) ask({ ...question, resolve });
    else resolve(false);
  });
}

export function ConfirmHost() {
  const [question, setQuestion] = useState<Question | null>(null);
  const answer = useRef(false);
  useEffect(() => {
    ask = (next) => {
      answer.current = false;
      setQuestion(next);
    };
    return () => {
      ask = null;
    };
  }, []);
  if (!question) return null;
  return (
    <Dialog
      title={question.title}
      width="27rem"
      onClose={() => {
        setQuestion(null);
        question.resolve(answer.current);
      }}
      footer={
        <ConfirmButtons
          action={question.action}
          isSafe={question.isSafe ?? false}
          accept={() => {
            answer.current = true;
          }}
        />
      }
    >
      {question.text ?? <p>Esta acción no se puede deshacer.</p>}
    </Dialog>
  );
}

function ConfirmButtons({ action, isSafe, accept }: { action: string; isSafe: boolean; accept: () => void }) {
  const close = useClose();
  return (
    <>
      <Button data-autofocus={isSafe ? undefined : ""} onClick={() => close()}>
        Cancelar
      </Button>
      <Button
        data-autofocus={isSafe ? "" : undefined}
        variant={isSafe ? "primary" : "destructive"}
        onClick={() => {
          accept();
          close(true);
        }}
      >
        {action}
      </Button>
    </>
  );
}
