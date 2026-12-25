import type { ReactNode } from "react";
import { useMe } from "@/session";
import { ButtonLink } from "@/ui/button";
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
