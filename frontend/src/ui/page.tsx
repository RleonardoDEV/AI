import type { UseQueryResult } from "@tanstack/react-query";
import { type ReactNode, useEffect } from "react";
import { ApiError, errorText } from "@/api/client";
import { APP_NAME } from "@/lib/brand";
import { cx } from "@/lib/cx";
import { useParam } from "@/lib/params";
import { Button } from "./button";

/** Cabecera de una pantalla: qué es, en qué estado está y qué se puede hacer. */
export function PageHeader({
  title,
  meta,
  actions,
  children,
  tabTitle,
}: {
  title: ReactNode;
  meta?: ReactNode;
  actions?: ReactNode;
  children?: ReactNode;
  /** Título de la pestaña si `title` no es un texto. */
  tabTitle?: string;
}) {
  const name = tabTitle ?? (typeof title === "string" ? title : undefined);
  useEffect(() => {
    if (name) document.title = `${name} · ${APP_NAME}`;
  }, [name]);
  return (
    <header className="mb-6">
      <div className="flex flex-wrap items-start gap-x-4 gap-y-3">
        <div className="min-w-0 flex-[1_1_14rem]">
          <h1 className="text-2xl tracking-[-.01em] max-sm:text-xl">{title}</h1>
          {meta && <div className="mt-1 text-ink-2">{meta}</div>}
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
      {children}
    </header>
  );
}

/** La frase que resume la pantalla. Mientras llega se le guarda el sitio: nada salta después. */
export function Headline({ children }: { children: string | undefined }) {
  return (
    <p>
      {children ?? (
        <span aria-hidden="true" className="bone inline-block h-[0.85em] w-72 max-w-full align-middle" />
      )}
    </p>
  );
}

export function Section({
  title,
  note,
  actions,
  children,
  className,
  id,
}: {
  title: ReactNode;
  note?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
  id?: string;
}) {
  return (
    <section className={cx("min-w-0", className)} id={id}>
      <div className="mb-3 flex min-h-8 flex-wrap items-center gap-x-3 gap-y-2">
        <h2 className="text-md">{title}</h2>
        {note && <p className="text-ink-2">{note}</p>}
        {actions && <div className="ms-auto flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
      {children}
    </section>
  );
}

/** Lo que se ve cuando no hay nada: por qué está vacío y cómo se llena. */
export function Empty({
  title,
  children,
  action,
  compact,
}: {
  title: string;
  children?: ReactNode;
  action?: ReactNode;
  compact?: boolean;
}) {
  return (
    <div
      className={cx(
        "grid justify-items-start gap-1",
        compact ? "py-3" : "border-line border-y py-10 sm:px-6",
      )}
    >
      <p className={cx(!compact && "wide font-[620] text-md")}>{title}</p>
      {children && <div className="max-w-prose text-ink-2">{children}</div>}
      {action && <div className="mt-3 flex flex-wrap gap-2">{action}</div>}
    </div>
  );
}

export function Failure({ error, retry }: { error: unknown; retry?: () => void }) {
  const isMissing = error instanceof ApiError && (error.status === 403 || error.status === 404);
  return (
    <div role="alert" className="grid justify-items-start gap-3 border-line border-y py-8 sm:px-6">
      <p className="wide font-[620] text-md">
        {isMissing ? "Esto no está disponible" : "No se ha podido cargar"}
      </p>
      <p className="max-w-prose text-ink-2">{errorText(error)}</p>
      {retry && !isMissing && <Button onClick={retry}>Volver a intentarlo</Button>}
      {error instanceof ApiError && error.code === "project_denied" && <AllProjects />}
    </div>
  );
}

/** El filtro va en la dirección, y un enlace antiguo puede llevar un proyecto que ya no está. */
function AllProjects() {
  const [project, setProject] = useParam("project");
  return project && <Button onClick={() => setProject(null)}>Ver todos los proyectos</Button>;
}

/** Huecos con la forma de lo que va a llegar. */
export function Bones({ rows = 6, className }: { rows?: number; className?: string }) {
  return (
    <div aria-hidden="true" className={cx("grid gap-3 py-2", className)}>
      {Array.from({ length: rows }, (_, index) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: huecos idénticos y sin estado
        <div key={index} className="bone h-5" style={{ inlineSize: `${92 - ((index * 17) % 38)}%` }} />
      ))}
    </div>
  );
}

/**
 * Enseña una consulta en sus tres momentos. Si ya había datos se quedan en pantalla
 * mientras llegan los nuevos: nada parpadea al recargar.
 */
export function Loaded<T>({
  query,
  children,
  bones = <Bones />,
}: {
  query: UseQueryResult<T>;
  children: (data: T) => ReactNode;
  bones?: ReactNode;
}) {
  if (query.data !== undefined) return <>{children(query.data)}</>;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  return (
    <div aria-busy="true">
      <span role="status" className="sr-only">
        Cargando…
      </span>
      {bones}
    </div>
  );
}
