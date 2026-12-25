import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router";
import { api } from "@/api/client";
import { refresh, touched } from "@/api/queries";
import type { ImportPreviewOut, PlanDraftOut, ProjectOut } from "@/api/schema";
import { today } from "@/lib/dates";
import { nearDate, plural } from "@/lib/format";
import { IMPACT, LEVEL } from "@/lib/labels";
import { checkDates, ProjectFields, projectBody, usePeopleNames } from "@/project/fields";
import { EXCEL, fileBody, ImportReview, TemplateButton } from "@/project/import";
import { useMe } from "@/session";
import { FileDrop } from "@/ui/file";
import { DateField, FormDialog, inputClass, TextArea, TextField, type Values } from "@/ui/form";
import { Tag } from "@/ui/status";
import { toast } from "@/ui/toast";

export type NewKind = "blank" | "describe" | "excel";

export function NewProject({ kind, onClose }: { kind: string; onClose: () => void }) {
  if (kind === "describe") return <Describe onClose={onClose} />;
  if (kind === "excel") return <FromExcel onClose={onClose} />;
  return <Blank onClose={onClose} />;
}

function useCreated() {
  const client = useQueryClient();
  const navigate = useNavigate();
  return async (project: ProjectOut, where = "") => {
    await refresh(client, ...touched("project", project.id));
    toast(`«${project.name}» ya está en la cartera`);
    // Se espera a estar allí: si el diálogo se cerrara antes, quitaría el `?new=` de la dirección
    // y con eso cancelaría el cambio de pantalla. Al volver atrás no se abre otra vez.
    await navigate(`/projects/${project.id}${where}`, { replace: true });
  };
}

function Blank({ onClose }: { onClose: () => void }) {
  const created = useCreated();
  return (
    <FormDialog
      title="Nuevo proyecto"
      width="42rem"
      submit="Crear el proyecto"
      onClose={onClose}
      check={checkDates}
      onSubmit={async (values) => {
        await created(await api.post("/projects", { body: projectBody(values) }), "/plan");
      }}
    >
      <ProjectFields />
    </FormDialog>
  );
}

const EXAMPLE =
  "Abrir una tienda en Valencia antes del verano: buscar local, obra, contratar a seis personas, dar de alta el almacén y preparar la inauguración.";

/** La IA propone tareas, orden y riesgos; quien crea el proyecto decide qué se queda. */
function Describe({ onClose }: { onClose: () => void }) {
  const created = useCreated();
  const [draft, setDraft] = useState<PlanDraftOut | null>(null);
  return (
    <FormDialog
      title={draft ? "Revisa el plan antes de crearlo" : "Un proyecto a partir de una descripción"}
      description={
        draft
          ? "Quita lo que sobre y cambia lo que haga falta. Todavía no se ha creado nada."
          : "Cuenta qué hay que conseguir y con qué partes. Tendrás un plan para revisar."
      }
      width={draft ? "56rem" : "40rem"}
      submit={draft ? "Crear el proyecto" : "Proponer un plan"}
      onClose={onClose}
      check={(values) => (draft ? null : checkDates(values))}
      onSubmit={async (values) => {
        if (!draft) {
          const body = {
            text: values.required("text"),
            start_date: values.text("start_date"),
            target_end: values.text("target_end"),
          };
          setDraft(await api.post("/ai/plan", { body }));
          return false;
        }
        await created(await api.post("/projects/from-plan", { body: planBody(draft, values) }), "/plan");
      }}
    >
      {draft ? (
        <Draft draft={draft} />
      ) : (
        <>
          <TextArea
            name="text"
            label="Descripción"
            rows={6}
            minLength={3}
            maxLength={6000}
            required
            placeholder={EXAMPLE}
            missing="Cuenta en un par de frases de qué va el proyecto."
          />
          <div className="grid gap-4 sm:grid-cols-2">
            <DateField name="start_date" label="Empieza" defaultValue={today()} />
            <DateField name="target_end" label="Tiene que estar para" />
          </div>
        </>
      )}
    </FormDialog>
  );
}

function planBody(draft: PlanDraftOut, values: Values) {
  const kept = new Set(values.all("task"));
  return {
    name: values.required("name"),
    description: draft.description,
    category: draft.category,
    status: "ACTIVE" as const,
    start_date: draft.start_date,
    target_end: values.text("target_end") ?? draft.target_end,
    tasks: draft.tasks
      .filter((task) => kept.has(task.key))
      .map(({ role, depends_on, ...task }) => ({
        ...task,
        title: values.text(`title-${task.key}`) ?? task.title,
        owner: values.text(`owner-${task.key}`),
        // Si se quita una tarea, las que esperaban por ella dejan de hacerlo.
        depends_on: depends_on.filter((key) => kept.has(key)),
        ...(role ? { description: `Perfil: ${role}` } : {}),
      })),
    risks: draft.risks.filter((_, index) => values.all("risk").includes(String(index))),
  };
}

function Draft({ draft }: { draft: PlanDraftOut }) {
  const names = usePeopleNames();
  const phases = [...new Set(draft.tasks.map((task) => task.phase))];
  return (
    <>
      <div className="grid gap-4 sm:grid-cols-[1fr_15rem]">
        <TextField
          name="name"
          label="Nombre"
          defaultValue={draft.name}
          required
          missing="Escribe un nombre."
        />
        <DateField name="target_end" label="Fecha comprometida" defaultValue={draft.target_end} />
      </div>
      {(draft.engine === "local" || draft.notice || draft.notes.length > 0) && (
        <ul className="grid list-disc gap-1 rounded-md bg-sunken py-3 ps-8 pe-4">
          {draft.engine === "local" && (
            <li>
              No hay un modelo de IA conectado: el plan sale de la plantilla
              {draft.category && ` «${draft.category}»`}. Añade después lo que falte de tu descripción.
            </li>
          )}
          {draft.notice && <li>{draft.notice}</li>}
          {draft.notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      )}
      <datalist id="draft-people">
        {names.map((name) => (
          <option key={name} value={name} />
        ))}
      </datalist>
      <div className="@container">
        <h2 className="text-md">{plural(draft.tasks.length, "tarea")}</h2>
        {phases.map((phase) => (
          <fieldset key={phase ?? ""} className="mt-3">
            <legend className="font-[600]">{phase ?? "Sin fase"}</legend>
            <ul className="mt-1.5 border-line border-t">
              {draft.tasks
                .filter((task) => task.phase === phase)
                .map((task) => (
                  <li
                    key={task.key}
                    className="group grid grid-cols-[auto_minmax(0,1fr)] items-center gap-x-2.5 gap-y-1 border-line border-b py-1.5 has-[input[type=checkbox]:not(:checked)]:opacity-50 @2xl:grid-cols-[auto_minmax(0,1fr)_9.5rem_11rem]"
                  >
                    <input
                      type="checkbox"
                      name="task"
                      value={task.key}
                      defaultChecked
                      aria-label={`Incluir «${task.title}»`}
                      className="size-4 accent-accent"
                    />
                    <span className="flex min-w-0 items-center gap-2">
                      <input
                        name={`title-${task.key}`}
                        defaultValue={task.title}
                        maxLength={240}
                        aria-label="Título"
                        className={`${inputClass} border-transparent bg-transparent`}
                      />
                      {task.milestone && <Tag tone="accent">Hito</Tag>}
                    </span>
                    <span className="tnum whitespace-nowrap text-ink-2 max-@2xl:col-start-2 max-@2xl:ps-2.5">
                      {task.planned_start === task.planned_end
                        ? nearDate(task.planned_end, today())
                        : `${nearDate(task.planned_start, today())} – ${nearDate(task.planned_end, today())}`}
                    </span>
                    <input
                      name={`owner-${task.key}`}
                      list="draft-people"
                      maxLength={120}
                      aria-label={`Responsable de «${task.title}»`}
                      placeholder={task.role ?? "Responsable"}
                      className={`${inputClass} max-@2xl:col-start-2`}
                    />
                  </li>
                ))}
            </ul>
          </fieldset>
        ))}
      </div>
      {draft.risks.length > 0 && (
        <fieldset>
          <legend className="font-[660] text-md [font-stretch:112%]">Riesgos que conviene vigilar</legend>
          <ul className="mt-2 grid gap-2.5">
            {draft.risks.map((risk, index) => (
              <li key={risk.description}>
                <label className="flex items-start gap-2.5">
                  <input
                    type="checkbox"
                    name="risk"
                    value={index}
                    defaultChecked
                    className="mt-0.5 size-4 accent-accent"
                  />
                  <span>
                    {risk.description}
                    <span className="block text-ink-2 text-sm">
                      Probabilidad {LEVEL[risk.probability].toLowerCase()}, impacto{" "}
                      {IMPACT[risk.impact].toLowerCase()}
                      {risk.mitigation && `. ${risk.mitigation}`}
                    </span>
                  </span>
                </label>
              </li>
            ))}
          </ul>
        </fieldset>
      )}
    </>
  );
}

function FromExcel({ onClose }: { onClose: () => void }) {
  const me = useMe();
  const client = useQueryClient();
  const created = useCreated();
  const [file, setFile] = useState<File | null>(null);
  const [name, setName] = useState("");
  const [step, setStep] = useState<{ project: ProjectOut; preview: ImportPreviewOut } | null>(null);

  /** El proyecto se crea para poder comparar con él; si al final no se importa, no se queda. */
  async function discard(project: ProjectOut) {
    const path = { project_id: project.id };
    await api.post("/projects/{project_id}/archive", { path });
    await api.delete("/projects/{project_id}", { path });
    await refresh(client, ...touched("project", project.id));
  }

  return (
    <FormDialog
      title="Un proyecto a partir de un Excel"
      description={step ? "Esto es lo que hay en el fichero. Elige qué se trae." : undefined}
      width="38rem"
      submit={step ? "Crear el proyecto" : "Leer el fichero"}
      submitDisabled={!file}
      onClose={() => {
        if (step) void discard(step.project).catch(() => undefined);
        onClose();
      }}
      check={(values) =>
        step && !values.all("sources").length ? { sources: "Elige al menos un apartado." } : null
      }
      onSubmit={async (values) => {
        if (!file) return false;
        if (step) {
          const path = { project_id: step.project.id };
          const body = fileBody(file, { sources: values.all("sources") });
          await api.post("/projects/{project_id}/import", { path, body });
          setStep(null);
          await created(step.project);
          return;
        }
        const project = await api.post("/projects", {
          body: { name: values.required("name"), manager: me.name, status: "ACTIVE" },
        });
        try {
          const path = { project_id: project.id };
          const preview = await api.post("/projects/{project_id}/import/preview", {
            path,
            body: fileBody(file),
          });
          setStep({ project, preview });
        } catch (error) {
          await discard(project).catch(() => undefined);
          throw error;
        }
        return false;
      }}
    >
      {step ? (
        <ImportReview preview={step.preview} isNew />
      ) : (
        <>
          <FileDrop
            label="Elige el fichero o suéltalo aquí"
            hint="Un .xlsx con plan, riesgos, equipo o presupuesto"
            accept={EXCEL}
            file={file}
            onFile={(next) => {
              setFile(next);
              setName((current) => current || next.name.replace(/\.xlsx$/i, "").replaceAll("_", " "));
            }}
          />
          <div>
            <TemplateButton />
          </div>
          <TextField
            name="name"
            label="Nombre del proyecto"
            value={name}
            onChange={(event) => setName(event.target.value)}
            required
            maxLength={160}
            missing="Escribe el nombre del proyecto."
          />
        </>
      )}
    </FormDialog>
  );
}
