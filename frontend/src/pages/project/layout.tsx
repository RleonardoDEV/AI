import { useQuery } from "@tanstack/react-query";
import { FileText } from "lucide-react";
import { Outlet, useParams } from "react-router";
import { q } from "@/api/queries";
import type { ProjectOut } from "@/api/schema";
import { shortDate } from "@/lib/format";
import { HEALTH, PROJECT_STATUS } from "@/lib/labels";
import { ArchivedNote, ProjectMenu } from "@/project/actions";
import { ButtonLink } from "@/ui/button";
import { StatusIcon } from "@/ui/icons";
import { Bones, Loaded, PageHeader } from "@/ui/page";
import { TabLinks } from "@/ui/tabs";

export function Component() {
  const { id = "" } = useParams();
  const project = useQuery(q.project(id));
  return (
    <Loaded query={project} bones={<Bones rows={8} />}>
      {(data) => <Project key={data.id} project={data} />}
    </Loaded>
  );
}

function Project({ project }: { project: ProjectOut }) {
  const portfolio = useQuery(q.portfolio());
  const summary = portfolio.data?.projects.find((item) => item.id === project.id);
  const base = `/projects/${project.id}`;
  const facts = [
    project.status !== "ACTIVE" && PROJECT_STATUS[project.status],
    project.client,
    project.manager,
    project.start_date && project.target_end
      ? `${shortDate(project.start_date)} – ${shortDate(project.target_end)}`
      : project.target_end && `Comprometido para el ${shortDate(project.target_end)}`,
  ].filter((fact): fact is string => Boolean(fact));

  return (
    <>
      <PageHeader
        tabTitle={project.name}
        title={
          <span className="flex items-center gap-3">
            {summary && <StatusIcon status={summary.health} size={22} label={HEALTH[summary.health]} />}
            {project.name}
          </span>
        }
        meta={
          <ul className="flex flex-wrap gap-x-2">
            {[project.code, ...facts].map((fact) => (
              <li key={fact} className="not-last:after:ms-2 not-last:after:content-['·'] first:font-[560]">
                {fact}
              </li>
            ))}
          </ul>
        }
        actions={
          <>
            <ButtonLink to={`/reports?new=1&project=${project.id}`} icon={FileText} className="max-sm:hidden">
              Informe
            </ButtonLink>
            <ProjectMenu project={project} />
          </>
        }
      >
        <TabLinks
          label="Secciones del proyecto"
          items={[
            { to: base, label: "Resumen", end: true },
            { to: `${base}/plan`, label: "Plan" },
            { to: `${base}/register`, label: "Registro" },
            { to: `${base}/team`, label: "Equipo" },
            { to: `${base}/finance`, label: "Finanzas" },
            { to: `${base}/forecast`, label: "Pronóstico" },
            { to: `${base}/documents`, label: "Documentos" },
          ]}
        />
      </PageHeader>
      {project.is_archived && <ArchivedNote project={project} />}
      <Outlet context={project} />
    </>
  );
}
