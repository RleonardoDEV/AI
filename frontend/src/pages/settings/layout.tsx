import { Outlet } from "react-router";
import { useMe } from "@/session";
import { sectionsFor } from "@/shell/places";
import { PageHeader } from "@/ui/page";
import { TabLinks } from "@/ui/tabs";

/** Ajustes: lo propio primero; lo de todo el espacio, solo para administración. */
export function Component() {
  const { is_admin } = useMe();
  return (
    <>
      <PageHeader title="Ajustes">
        <TabLinks label="Apartados de los ajustes" items={sectionsFor(is_admin)} />
      </PageHeader>
      <Outlet />
    </>
  );
}
