import { useQuery } from "@tanstack/react-query";
import { q } from "@/api/queries";
import type { ProjectOut } from "@/api/schema";
import { EntrySheet, RiskSheet } from "@/pages/project/register/entries";
import { Dialog } from "@/ui/dialog";
import { Bones, Empty, Failure } from "@/ui/page";
import { TaskSheet } from "./task";

/** Una tarea o algo del registro, en su proyecto. Así se guarda en la dirección. */
export interface Place {
  project_id: string;
  isTask: boolean;
  key: string;
}

export const writePlace = ({ project_id, isTask, key }: Place) =>
  `${project_id}/${isTask ? "plan" : "register"}/${key}`;

export function readPlace(text: string): Place | null {
  const [project_id, where, ...key] = text.split("/");
  if (!project_id || !key.length || (where !== "plan" && where !== "register")) return null;
  return { project_id, isTask: where === "plan", key: key.join("/") };
}

/** Del enlace de un aviso («/projects/…/plan?item=B4») a su ficha. */
export function placeOfLink(link: string): Place | null {
  const match = /^\/projects\/([^/?]+)\/(plan|register)\?item=(.+)$/.exec(link);
  if (!match) return null;
  return { project_id: match[1] ?? "", isTask: match[2] === "plan", key: decodeURIComponent(match[3] ?? "") };
}

/** La ficha de algo abierta desde fuera de su proyecto, sin perder la lista de la que se viene. */
export function ItemSheet({
  place,
  onOpen,
  onClose,
}: {
  place: Place;
  onOpen: (place: Place) => void;
  onClose: () => void;
}) {
  const project = useQuery(q.project(place.project_id));
  if (!project.data) {
    return (
      <Dialog sheet width="38rem" title={place.key} onClose={onClose}>
        {project.error ? <Failure error={project.error} /> : <Bones rows={10} />}
      </Dialog>
    );
  }
  if (!place.isTask) return <FromRegister project={project.data} itemKey={place.key} onClose={onClose} />;
  return (
    <TaskSheet
      project={project.data}
      taskKey={place.key}
      onOpen={(key) => onOpen({ ...place, key })}
      onClose={onClose}
    />
  );
}

function FromRegister({
  project,
  itemKey,
  onClose,
}: {
  project: ProjectOut;
  itemKey: string;
  onClose: () => void;
}) {
  const risks = useQuery(q.risks(project.id)).data;
  const entries = useQuery(q.register(project.id)).data;
  const risk = risks?.find((one) => one.key === itemKey);
  const entry = entries?.find((one) => one.key === itemKey);
  if (risk) return <RiskSheet project={project} risk={risk} onClose={onClose} />;
  if (entry) return <EntrySheet project={project} entry={entry} onClose={onClose} />;
  return (
    <Dialog sheet width="38rem" title={itemKey} onClose={onClose}>
      {risks && entries ? (
        <Empty title="Ya no está en el registro" compact>
          Puede que alguien lo haya borrado.
        </Empty>
      ) : (
        <Bones rows={10} />
      )}
    </Dialog>
  );
}
