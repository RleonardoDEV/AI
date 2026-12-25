import { Outlet } from "react-router";
import { useMe } from "@/session";
import { PageHeader } from "@/ui/page";
import { TabLinks } from "@/ui/tabs";

/** Ajustes: lo propio primero; lo de todo el espacio, solo para administración. */
export function Component() {
  const { is_admin } = useMe();
  return (
    <>
      <PageHeader title="Ajustes">
        <TabLinks
          label="Apartados de los ajustes"
          items={[
            { to: "/settings", label: "Tu cuenta", end: true },
            { to: "/settings/connect", label: "Conectar otras aplicaciones" },
            { to: "/settings/links", label: "Enlaces públicos" },
            ...(is_admin
              ? [
                  { to: "/settings/workspace", label: "Espacio" },
                  { to: "/settings/people", label: "Personas" },
                  { to: "/settings/activity", label: "Actividad" },
                ]
              : []),
          ]}
        />
      </PageHeader>
      <Outlet />
    </>
  );
}
