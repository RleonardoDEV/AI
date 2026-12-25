import { useQuery } from "@tanstack/react-query";
import { useOutletContext } from "react-router";
import { q } from "@/api/queries";
import type { ProjectOut } from "@/api/schema";
import { useMe } from "@/session";

/** El proyecto de la pantalla en la que se está. */
export const useProject = () => useOutletContext<ProjectOut>();

/** Archivar, borrar y dar acceso es cosa de quien responde del proyecto o de administración. */
export function useIsOwner(project_id: string): boolean {
  const me = useMe();
  const members = useQuery({ ...q.members(project_id), enabled: !me.is_admin });
  return (
    me.is_admin ||
    (me.can_write &&
      Boolean(members.data?.some((member) => member.user_id === me.id && member.role === "OWNER")))
  );
}
