import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo } from "react";
import { api } from "@/api/client";
import { q, refresh, touched } from "@/api/queries";
import type { Level, ProjectOut } from "@/api/schema";
import { LEVEL } from "@/lib/labels";
import { useTeamNames } from "@/project/fields";
import {
  CheckField,
  DateField,
  FormDialog,
  NumberField,
  options,
  SelectField,
  SuggestField,
  TextArea,
  TextField,
} from "@/ui/form";
import { toast } from "@/ui/toast";

export function NewTask({
  project,
  onClose,
  onOpen,
}: {
  project: ProjectOut;
  onClose: () => void;
  onOpen: (key: string) => void;
}) {
  const client = useQueryClient();
  const tasks = useQuery(q.tasks(project.id));
  const names = useTeamNames(project.id);
  const phases = useMemo(
    () => [...new Set((tasks.data ?? []).flatMap((task) => task.phase ?? []))],
    [tasks.data],
  );
  return (
    <FormDialog
      title="Nueva tarea"
      submit="Crear"
      width="36rem"
      onClose={onClose}
      check={(values) => {
        const [start, end] = [values.text("start"), values.text("end")];
        return start && end && end < start ? { end: "Es anterior a la fecha de inicio." } : null;
      }}
      onSubmit={async (values) => {
        const before = values.text("after");
        const task = await api.post("/projects/{project_id}/tasks", {
          path: { project_id: project.id },
          body: {
            title: values.required("title"),
            phase: values.text("phase"),
            owner: values.text("owner"),
            planned_start: values.text("start"),
            planned_end: values.text("end"),
            estimated_hours: values.number("hours"),
            priority: values.choice<Level>("priority"),
            milestone: values.flag("milestone"),
            description: values.text("description"),
            depends_on: before ? [before] : [],
          },
        });
        await refresh(client, ...touched("project", project.id));
        toast(`Tarea ${task.key} creada`);
        onOpen(task.key);
      }}
    >
      <TextField
        name="title"
        label="Qué hay que hacer"
        required
        maxLength={240}
        missing="Escribe el título."
      />
      <div className="grid gap-4 sm:grid-cols-2">
        <SuggestField name="owner" label="Responsable" maxLength={120} suggestions={names} />
        <SuggestField name="phase" label="Fase" maxLength={80} suggestions={phases} />
        <DateField name="start" label="Inicio previsto" />
        <DateField name="end" label="Fin previsto" />
        <NumberField name="hours" label="Horas estimadas" min={0} suffix="h" />
        <SelectField
          name="priority"
          label="Prioridad"
          empty="Sin prioridad"
          options={options(LEVEL, ["HIGH", "MEDIUM", "LOW"])}
        />
      </div>
      <SelectField
        name="after"
        label="Va después de"
        empty="Nada: puede empezar cuando toque"
        options={(tasks.data ?? [])
          .filter((task) => task.status !== "CANCELLED")
          .map((task) => ({ value: task.key, label: task.title }))}
      />
      <TextArea name="description" label="Descripción" maxLength={8000} />
      <CheckField
        name="milestone"
        label="Es un hito"
        hint="Una fecha que marca un momento del proyecto: no dura ni consume horas."
      />
    </FormDialog>
  );
}
