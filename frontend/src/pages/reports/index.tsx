import { useQuery } from "@tanstack/react-query";
import { Lock, Plus, Share2 } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router";
import { api } from "@/api/client";
import { q, useAction } from "@/api/queries";
import type { AppApiV1ReportsTemplateOut, ReportIn, ReportOut } from "@/api/schema";
import { ago, fold, plural, shortDate } from "@/lib/format";
import { useParam } from "@/lib/params";
import { ProjectChecks, projectOption, useProjects } from "@/project/picker";
import { useMe } from "@/session";
import { Button } from "@/ui/button";
import { FilterSelect, FormDialog, RadioField, SearchBox, SelectField, TextField } from "@/ui/form";
import { Bones, Empty, Loaded, PageHeader } from "@/ui/page";
import { Tag } from "@/ui/status";
import { type Column, DataTable } from "@/ui/table";

const PERIODS = [
  { value: "7", label: "Última semana" },
  { value: "14", label: "Últimas dos semanas" },
  { value: "30", label: "Último mes" },
  { value: "90", label: "Último trimestre" },
];

export function Component() {
  const me = useMe();
  const [project_id, setProject] = useParam("project");
  const [kind, setNew] = useParam("new");
  const [text, setText] = useState("");
  const reports = useQuery(q.reports(project_id || undefined));
  const projects = useProjects(project_id);
  const archived = useQuery(q.projects(true)).data;
  const shares = useQuery(q.shares()).data;
  const names = useMemo(
    () => new Map([...projects, ...(archived ?? [])].map((project) => [project.id, project.name])),
    [projects, archived],
  );
  const shared = useMemo(() => new Set(shares?.map((share) => share.report_id)), [shares]);

  const columns: Column<ReportOut>[] = [
    {
      key: "title",
      label: "Informe",
      className: "min-w-44 wrap-anywhere",
      sort: (row) => row.title,
      cell: (row) => (
        <>
          <span className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-0.5">
            <Link to={`/reports/${row.id}`} className="row-link font-[560]">
              {row.title}
            </Link>
            {row.status === "FINAL" && <Tag icon={Lock}>Cerrado</Tag>}
            {shared.has(row.id) && <Tag icon={Share2}>Con enlace</Tag>}
          </span>
          <span className="line-clamp-1 text-ink-2 text-sm">
            {/* El de cada semana se llama igual: donde no cabe la columna, la fecha va aquí. */}
            <span className="@md:hidden">
              {shortDate(row.as_of)}
              {row.excerpt && " · "}
            </span>
            {row.excerpt}
          </span>
        </>
      ),
    },
    {
      key: "scope",
      label: "De qué trata",
      from: "md",
      className: "min-w-40 wrap-anywhere",
      sort: (row) => scopeOf(row, names),
      cell: (row) => scopeOf(row, names),
    },
    {
      key: "audience",
      label: "Para",
      from: "xl",
      className: "min-w-40 wrap-anywhere",
      sort: (row) => row.audience,
      cell: (row) => row.audience,
    },
    {
      key: "as_of",
      label: "Datos del",
      from: "sm",
      sort: (row) => row.as_of,
      cell: (row) => <span className="whitespace-nowrap">{shortDate(row.as_of)}</span>,
    },
    { key: "author", label: "De", from: "lg", sort: (row) => row.author, cell: (row) => row.author },
    {
      key: "updated",
      label: "Último cambio",
      from: "lg",
      sort: (row) => row.updated_at,
      cell: (row) => <span className="whitespace-nowrap text-ink-2">{ago(row.updated_at)}</span>,
    },
  ];

  const create = me.can_write && (
    <Button variant="primary" icon={Plus} onClick={() => setNew("1")}>
      Nuevo informe
    </Button>
  );
  return (
    <>
      <PageHeader
        title="Informes"
        meta="Se redactan con los datos del día y se quedan como están: cada cifra dice de dónde sale."
        actions={create}
      />
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <SearchBox label="Buscar un informe" value={text} onChange={setText} className="w-60 max-w-full" />
        <FilterSelect
          label="Todos los proyectos"
          value={project_id}
          onChange={(id) => setProject(id || null)}
          options={projects.map(projectOption)}
        />
      </div>
      <Loaded query={reports} bones={<Bones rows={6} />}>
        {(items) => {
          const wanted = fold(text);
          const shown = items.filter((item) =>
            fold(`${item.title} ${item.audience} ${item.author ?? ""} ${scopeOf(item, names)}`).includes(
              wanted,
            ),
          );
          return shown.length ? (
            <DataTable
              label="Informes"
              rows={shown}
              columns={columns}
              rowKey={(row) => row.id}
              initial={{ key: "updated", down: true }}
            />
          ) : (
            <Empty
              title={text ? "Ningún informe coincide" : "Todavía no hay informes"}
              action={!text && create}
            >
              {!text &&
                "Elige una plantilla y en unos segundos tienes un borrador con cifras, gráficos y texto. Después lo retocas, lo descargas o lo compartes con un enlace."}
            </Empty>
          );
        }}
      </Loaded>
      {kind && me.can_write && (
        <NewReport isPortfolio={kind === "portfolio"} project_id={project_id} onClose={() => setNew(null)} />
      )}
    </>
  );
}

function scopeOf(row: ReportOut, names: ReadonlyMap<string, string>): string {
  if (row.project_id) return names.get(row.project_id) ?? "Un proyecto";
  return `Cartera, ${plural(row.project_count, "proyecto")}`;
}

function NewReport({
  isPortfolio,
  project_id,
  onClose,
}: {
  isPortfolio: boolean;
  project_id: string;
  onClose: () => void;
}) {
  const catalog = useQuery(q.reportCatalog());
  // Se abre con los proyectos ya leídos: si llegaran después, empujarían lo que se está mirando.
  const projects = useQuery(q.projects(false));
  return (
    <Loaded query={catalog} bones={null}>
      {({ templates }) => (
        <Loaded query={projects} bones={null}>
          {() => (
            <NewReportForm
              templates={templates}
              first={isPortfolio ? "portfolio" : "weekly"}
              project_id={project_id}
              onClose={onClose}
            />
          )}
        </Loaded>
      )}
    </Loaded>
  );
}

function NewReportForm({
  templates,
  first,
  project_id,
  onClose,
}: {
  templates: readonly AppApiV1ReportsTemplateOut[];
  first: string;
  project_id: string;
  onClose: () => void;
}) {
  const navigate = useNavigate();
  const projects = useProjects(project_id);
  const [key, setKey] = useState(first);
  const template = templates.find((one) => one.key === key);
  const canBeOne = template?.scopes.includes("project") ?? true;
  const canBeMany = template?.scopes.includes("portfolio") ?? false;
  const [scope, setScope] = useState<"one" | "many">(first === "portfolio" ? "many" : "one");
  const isMany = canBeMany && (scope === "many" || !canBeOne);
  const [chosen, setChosen] = useState<string[]>([]);
  const create = useAction((body: ReportIn) => api.post("/reports", { body }), {
    touches: [["reports", "list"]],
    onDone: async (made) => {
      // Al volver atrás se ve la lista, no otra vez esta ventana.
      await navigate("/reports", { replace: true });
      await navigate(`/reports/${made.id}`);
    },
  });

  return (
    <FormDialog
      title="Nuevo informe"
      submit="Crear borrador"
      width="54rem"
      onClose={onClose}
      onSubmit={(values) =>
        create.mutateAsync({
          template: key,
          title: values.text("title"),
          audience: values.text("audience") ?? "",
          days: Number(values.required("days")),
          project_ids: isMany ? chosen : [values.required("project_id")],
        })
      }
    >
      <div className="grid gap-x-9 gap-y-5 md:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)]">
        <RadioField
          name="template"
          label="Plantilla"
          value={key}
          onChange={setKey}
          options={templates.map((one) => ({ value: one.key, label: one.name, hint: one.description }))}
        />
        <div className="grid content-start gap-4">
          {canBeOne && canBeMany && (
            <RadioField
              name="scope"
              label="De qué trata"
              value={scope}
              onChange={(next) => setScope(next as "one" | "many")}
              options={[
                { value: "one", label: "Un proyecto" },
                { value: "many", label: "La cartera o varios proyectos" },
              ]}
            />
          )}
          {isMany ? (
            <fieldset className="min-w-0">
              <legend className="mb-1 font-[560]">
                Proyectos{" "}
                <span className="font-normal text-ink-2">
                  {chosen.length ? `(${chosen.length} elegidos)` : "(todos)"}
                </span>
              </legend>
              <ProjectChecks value={chosen} onChange={setChosen} className="-mx-1.5" />
            </fieldset>
          ) : (
            <SelectField
              name="project_id"
              label="Proyecto"
              required
              empty="Elige uno"
              defaultValue={project_id}
              options={projects.map(projectOption)}
            />
          )}
          {/* Lo que propone cada plantilla cambia con ella mientras nadie lo toque. */}
          <SelectField
            key={`d${key}`}
            name="days"
            label="Periodo"
            defaultValue={String(nearestPeriod(template?.days ?? 7))}
            options={PERIODS}
          />
          <TextField
            key={`a${key}`}
            name="audience"
            label="Para quién"
            maxLength={120}
            defaultValue={template?.audience ?? ""}
            hint="La IA lo tiene en cuenta al redactar."
          />
          <TextField
            name="title"
            label="Título"
            maxLength={200}
            hint="Si lo dejas vacío, lo pone la plantilla."
          />
        </div>
      </div>
    </FormDialog>
  );
}

const nearestPeriod = (days: number) =>
  PERIODS.map((period) => Number(period.value)).reduce((best, one) =>
    Math.abs(one - days) < Math.abs(best - days) ? one : best,
  );
