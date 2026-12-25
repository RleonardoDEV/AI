import { useQuery } from "@tanstack/react-query";
import { q } from "@/api/queries";
import type { ProjectIn, ProjectOut } from "@/api/schema";
import { today } from "@/lib/dates";
import { PROJECT_STATUS } from "@/lib/labels";
import { useMe } from "@/session";
import { DateField, options, SelectField, SuggestField, TextArea, TextField, type Values } from "@/ui/form";

/** Personas y equipos que ya aparecen en el espacio, para no escribir dos veces el mismo nombre. */
export function usePeopleNames(): string[] {
  const people = useQuery(q.people());
  return (people.data ?? []).map((person) => person.name);
}

/** Quien ya trabaja en el proyecto, delante; detrás, el resto de personas del espacio. */
export function useTeamNames(project_id: string): string[] {
  const team = useQuery(q.resources(project_id));
  const tasks = useQuery(q.tasks(project_id));
  const people = usePeopleNames();
  return known([
    ...(team.data ?? []).map((person) => person.name),
    ...(tasks.data ?? []).map((task) => task.owner),
    ...people,
  ]);
}

const known = (values: (string | null)[]) => [
  ...new Set(values.filter((value): value is string => Boolean(value))),
];

export function ProjectFields({ project }: { project?: ProjectOut }) {
  const me = useMe();
  const names = usePeopleNames();
  const portfolio = useQuery(q.portfolio());
  const others = portfolio.data?.projects ?? [];
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <TextField
        className="sm:col-span-2"
        name="name"
        label="Nombre"
        defaultValue={project?.name}
        required
        maxLength={160}
        missing="Escribe el nombre del proyecto."
      />
      <TextArea
        className="sm:col-span-2"
        name="description"
        label="Para qué es"
        maxLength={4000}
        defaultValue={project?.description ?? ""}
      />
      <DateField
        name="start_date"
        label="Empieza"
        defaultValue={project ? (project.start_date ?? "") : today()}
      />
      <DateField
        name="target_end"
        label="Fecha comprometida"
        hint="La previsión se compara siempre con ella."
        defaultValue={project?.target_end ?? ""}
      />
      <SuggestField
        name="manager"
        label="Responsable"
        maxLength={120}
        defaultValue={project ? (project.manager ?? "") : me.name}
        suggestions={names}
      />
      <SelectField
        name="status"
        label="Estado"
        defaultValue={project?.status ?? "ACTIVE"}
        options={options(PROJECT_STATUS)}
      />
      <SuggestField
        name="client"
        label="Cliente"
        maxLength={120}
        defaultValue={project?.client ?? ""}
        suggestions={known(others.map((item) => item.client))}
      />
      <SuggestField
        name="category"
        label="Tipo de proyecto"
        maxLength={80}
        defaultValue={project?.category ?? ""}
        suggestions={known(others.map((item) => item.category))}
      />
      <TextField
        name="code"
        label="Código"
        hint={project ? undefined : "Si lo dejas vacío se saca del nombre."}
        maxLength={12}
        autoCapitalize="characters"
        spellCheck={false}
        defaultValue={project?.code}
      />
      <TextField
        name="currency"
        label="Moneda"
        maxLength={3}
        autoCapitalize="characters"
        spellCheck={false}
        pattern="[A-Za-z]{3}"
        title="Escribe el código de tres letras, como EUR."
        defaultValue={project?.currency ?? me.workspace.currency}
      />
    </div>
  );
}

export function checkDates(values: Values): Record<string, string> | null {
  const [start, end] = [values.text("start_date"), values.text("target_end")];
  return start && end && end < start ? { target_end: "Es anterior a la fecha de inicio." } : null;
}

export function projectBody(values: Values): ProjectIn {
  return {
    name: values.required("name"),
    description: values.text("description"),
    start_date: values.text("start_date"),
    target_end: values.text("target_end"),
    manager: values.text("manager"),
    status: values.choice<ProjectOut["status"]>("status") ?? "ACTIVE",
    client: values.text("client"),
    category: values.text("category"),
    code: values.text("code")?.toUpperCase() ?? null,
    currency: values.text("currency")?.toUpperCase() ?? null,
  };
}
