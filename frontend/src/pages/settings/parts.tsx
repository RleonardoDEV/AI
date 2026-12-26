import type { ReactNode } from "react";
import type { HealthStatus } from "@/api/schema";
import { useMe } from "@/session";
import { ButtonLink } from "@/ui/button";
import { StatusIcon } from "@/ui/icons";
import { Empty } from "@/ui/page";

/** El servidor es quien lo impide; esto solo lo explica a quien llega con un enlace. */
export function AdminOnly({ children }: { children: ReactNode }) {
  if (useMe().is_admin) return children;
  return (
    <Empty title="Solo para administración" action={<ButtonLink to="/settings">Ir a tu cuenta</ButtonLink>}>
      Pide a quien administra el espacio que haga el cambio o que te dé ese rol.
    </Empty>
  );
}

/** Cómo está algo del servidor, en una frase. `label` dice el estado a quien no ve el icono. */
export function State({
  status,
  label,
  children,
}: {
  status: HealthStatus;
  label: string;
  children: ReactNode;
}) {
  return (
    <p className="flex max-w-[70ch] items-start gap-2 text-pretty">
      <span className="mt-0.5 shrink-0">
        <StatusIcon status={status} size={18} label={label} />
      </span>
      <span>{children}</span>
    </p>
  );
}
