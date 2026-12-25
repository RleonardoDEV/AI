import { Trash2 } from "lucide-react";
import { api } from "@/api/client";
import { touched, useAction } from "@/api/queries";
import type { BudgetIn, BudgetOut, ProjectOut } from "@/api/schema";
import { symbol } from "@/lib/format";
import { Button } from "@/ui/button";
import { confirm, useClose } from "@/ui/dialog";
import { FormDialog, NumberField, SuggestField, TextField } from "@/ui/form";

export function BudgetDialog({
  project,
  line,
  lines,
  onClose,
}: {
  project: ProjectOut;
  line: BudgetOut | null;
  lines: readonly BudgetOut[];
  onClose: () => void;
}) {
  const categories = [...new Set(lines.flatMap((one) => one.category ?? []))];
  const path = { project_id: project.id };
  const save = useAction(
    (body: BudgetIn) =>
      line
        ? api.patch("/projects/{project_id}/budget/{entry_id}", {
            path: { ...path, entry_id: line.id },
            body,
          })
        : api.post("/projects/{project_id}/budget", { path, body }),
    { done: line ? "Partida guardada" : "Partida añadida", touches: touched("project", project.id) },
  );
  const unit = symbol(project.currency);
  return (
    <FormDialog
      title={line ? "Editar la partida" : "Nueva partida"}
      submit={line ? "Guardar" : "Añadir"}
      width="36rem"
      onClose={onClose}
      aside={line && <Remove project={project} line={line} />}
      check={(values) =>
        ["planned_amount", "actual_amount", "planned_hours", "actual_hours"].some(
          (key) => values.text(key) !== null,
        )
          ? null
          : { planned_amount: "Pon al menos un importe o unas horas." }
      }
      onSubmit={(values) =>
        save.mutateAsync({
          item: values.required("item"),
          category: values.text("category"),
          period: values.text("period"),
          planned_amount: values.number("planned_amount"),
          actual_amount: values.number("actual_amount"),
          planned_hours: values.number("planned_hours"),
          actual_hours: values.number("actual_hours"),
        })
      }
    >
      <TextField
        name="item"
        label="Partida"
        required
        maxLength={160}
        defaultValue={line?.item}
        missing="Ponle un nombre."
      />
      <div className="grid gap-4 sm:grid-cols-2">
        <SuggestField
          name="category"
          label="Categoría"
          maxLength={80}
          defaultValue={line?.category ?? ""}
          suggestions={categories}
        />
        <TextField
          name="period"
          label="Mes"
          maxLength={20}
          defaultValue={line?.period ?? ""}
          placeholder="2027-01"
          hint="Año y mes, para ver el gasto por periodo."
        />
        <NumberField
          name="planned_amount"
          label="Previsto"
          defaultValue={line?.planned_amount ?? undefined}
          suffix={unit}
        />
        <NumberField
          name="actual_amount"
          label="Gastado"
          defaultValue={line?.actual_amount ?? undefined}
          suffix={unit}
        />
        <NumberField
          name="planned_hours"
          label="Horas previstas"
          min={0}
          defaultValue={line?.planned_hours ?? undefined}
          suffix="h"
        />
        <NumberField
          name="actual_hours"
          label="Horas gastadas"
          min={0}
          defaultValue={line?.actual_hours ?? undefined}
          suffix="h"
        />
      </div>
    </FormDialog>
  );
}

function Remove({ project, line }: { project: ProjectOut; line: BudgetOut }) {
  const close = useClose();
  const remove = useAction(
    () =>
      api.delete("/projects/{project_id}/budget/{entry_id}", {
        path: { project_id: project.id, entry_id: line.id },
      }),
    { done: "Partida borrada", onDone: () => close(true), touches: touched("project", project.id) },
  );
  return (
    <Button
      variant="danger"
      icon={Trash2}
      busy={remove.isPending}
      onClick={async () => {
        if (await confirm({ title: `¿Borrar «${line.item}»?`, action: "Borrar" })) remove.mutate();
      }}
    >
      Borrar
    </Button>
  );
}
