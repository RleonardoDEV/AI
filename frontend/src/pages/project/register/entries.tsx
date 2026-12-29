import { Trash2 } from "lucide-react";
import type { ReactNode } from "react";
import { api } from "@/api/client";
import { saver, touched, useAction } from "@/api/queries";
import type {
  Level,
  ProjectOut,
  RegisterIn,
  RegisterKind,
  RegisterOut,
  RegisterPatch,
  RegisterStatus,
  RiskIn,
  RiskOut,
  RiskPatch,
  RiskStatus,
} from "@/api/schema";
import { Comments } from "@/comments/thread";
import { plural } from "@/lib/format";
import { IMPACT, LEVEL, REGISTER_KIND, REGISTER_STATUS, RISK_STATUS } from "@/lib/labels";
import { useTeamNames } from "@/project/fields";
import { Button } from "@/ui/button";
import { confirm, Dialog, useClose } from "@/ui/dialog";
import { EditArea, EditDate, EditNumber, EditSelect, EditText, Property } from "@/ui/edit";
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
import { Tag, TaskDot } from "@/ui/status";

const LEVELS = ["HIGH", "MEDIUM", "LOW"];

/** El mismo punto que llevan las tareas: abierto, en marcha, resuelto o descartado. */
export function EntryDot({ status }: { status: RiskStatus | RegisterStatus }) {
  const as = {
    OPEN: "NOT_STARTED",
    IN_PROGRESS: "IN_PROGRESS",
    MITIGATING: "IN_PROGRESS",
    RESOLVED: "DONE",
    CLOSED: "DONE",
    REJECTED: "CANCELLED",
    ACCEPTED: "CANCELLED",
  } as const;
  return <TaskDot status={as[status]} />;
}

export function RiskSheet({
  project,
  risk,
  onClose,
}: {
  project: ProjectOut;
  risk: RiskOut;
  onClose: () => void;
}) {
  const names = useTeamNames(project.id);
  const isLocked = !project.can_edit;
  const path = { project_id: project.id, risk_id: risk.id };
  const touches = touched("project", project.id);
  const change = useAction(
    (body: RiskPatch) => api.patch("/projects/{project_id}/risks/{risk_id}", { path, body }),
    { touches },
  );
  const save = saver(change);
  return (
    <Dialog
      sheet
      width="36rem"
      title={<SheetTitle name="Riesgo" code={risk.key} status={risk.status} />}
      onClose={onClose}
      footer={
        !isLocked && (
          <Remove
            title="¿Borrar este riesgo?"
            text="Si ya no preocupa, es mejor cerrarlo: así queda constancia."
            touches={touches}
            run={() => api.delete("/projects/{project_id}/risks/{risk_id}", { path })}
          >
            Borrar el riesgo
          </Remove>
        )
      }
    >
      <div className="grid gap-6">
        <EditArea
          isLine
          isRequired
          aria-label="Qué puede pasar"
          value={risk.description}
          maxLength={2000}
          isLocked={isLocked}
          className="wide -mx-2 font-[640] text-lg leading-6!"
          onSave={(description) => description && save({ description })}
        />
        <div className="grid gap-0.5">
          <Property label="Estado">
            {(id) => (
              <EditSelect<RiskStatus>
                id={id}
                value={risk.status}
                options={options(RISK_STATUS)}
                isLocked={isLocked}
                onSave={(status) => status && save({ status })}
              />
            )}
          </Property>
          <Property label="Probabilidad">
            {(id) => (
              <EditSelect<Level>
                id={id}
                value={risk.probability}
                options={options(LEVEL, LEVELS)}
                empty="Sin valorar"
                isLocked={isLocked}
                onSave={(probability) => save({ probability })}
              />
            )}
          </Property>
          <Property label="Impacto">
            {(id) => (
              <EditSelect<Level>
                id={id}
                value={risk.impact}
                options={options(IMPACT, LEVELS)}
                empty="Sin valorar"
                isLocked={isLocked}
                onSave={(impact) => save({ impact })}
              />
            )}
          </Property>
          <Owner names={names} value={risk.owner} isLocked={isLocked} onSave={(owner) => save({ owner })} />
          <Property label="Categoría">
            {(id) => (
              <EditText
                id={id}
                value={risk.category}
                maxLength={80}
                isLocked={isLocked}
                placeholder="Sin categoría"
                onSave={(category) => save({ category })}
              />
            )}
          </Property>
          <Dated
            label="Detectado"
            value={risk.identified_on}
            isLocked={isLocked}
            onSave={(identified_on) => save({ identified_on })}
          />
          <Dated
            label="Revisar antes de"
            value={risk.due_date}
            isLocked={isLocked}
            onSave={(due_date) => save({ due_date })}
          />
        </div>
        <Block title="Qué se hace para evitarlo">
          <EditArea
            aria-label="Qué se hace para evitarlo"
            value={risk.mitigation}
            maxLength={8000}
            isLocked={isLocked}
            placeholder="Escribe el plan de mitigación"
            className="-mx-2 min-h-16"
            onSave={(mitigation) => save({ mitigation })}
          />
        </Block>
        <Block title="Comentarios">
          <Comments place={{ project_id: project.id, target: "risk", key: risk.key }} />
        </Block>
      </div>
    </Dialog>
  );
}

export function EntrySheet({
  project,
  entry,
  onClose,
}: {
  project: ProjectOut;
  entry: RegisterOut;
  onClose: () => void;
}) {
  const names = useTeamNames(project.id);
  const isLocked = !project.can_edit;
  const path = { project_id: project.id, item_id: entry.id };
  const touches = touched("project", project.id);
  const change = useAction(
    (body: RegisterPatch) => api.patch("/projects/{project_id}/register/{item_id}", { path, body }),
    { touches },
  );
  const save = saver(change);
  return (
    <Dialog
      sheet
      width="36rem"
      title={<SheetTitle name={REGISTER_KIND[entry.kind]} code={entry.key} status={entry.status} />}
      onClose={onClose}
      footer={
        !isLocked && (
          <Remove
            title={`¿Borrar «${entry.title}»?`}
            text="Si está resuelto o descartado, cambia su estado: así queda constancia."
            touches={touches}
            run={() => api.delete("/projects/{project_id}/register/{item_id}", { path })}
          >
            Borrar
          </Remove>
        )
      }
    >
      <div className="grid gap-6">
        <div>
          <EditArea
            isLine
            isRequired
            aria-label="Título"
            value={entry.title}
            maxLength={240}
            isLocked={isLocked}
            className="wide -mx-2 font-[640] text-lg leading-6!"
            onSave={(title) => title && save({ title })}
          />
          {entry.reopened > 0 && (
            <p className="mt-1">
              <Tag tone="warning">Reabierta {plural(entry.reopened, "vez", "veces")}</Tag>
            </p>
          )}
        </div>
        <div className="grid gap-0.5">
          <Property label="Estado">
            {(id) => (
              <EditSelect<RegisterStatus>
                id={id}
                value={entry.status}
                options={options(REGISTER_STATUS)}
                isLocked={isLocked}
                onSave={(status) => status && save({ status })}
              />
            )}
          </Property>
          {entry.kind === "ISSUE" && (
            <Property label="Gravedad">
              {(id) => (
                <EditSelect<Level>
                  id={id}
                  value={entry.severity}
                  options={options(LEVEL, LEVELS)}
                  empty="Sin valorar"
                  isLocked={isLocked}
                  onSave={(severity) => save({ severity })}
                />
              )}
            </Property>
          )}
          <Owner names={names} value={entry.owner} isLocked={isLocked} onSave={(owner) => save({ owner })} />
          <Property label="Depende del cliente">
            {(id) => (
              <span className="flex min-h-control items-center px-2">
                <input
                  id={id}
                  type="checkbox"
                  checked={entry.from_customer}
                  disabled={isLocked}
                  className="size-4 accent-accent"
                  onChange={(event) => save({ from_customer: event.target.checked })}
                />
              </span>
            )}
          </Property>
          {entry.kind === "CHANGE" && (
            <>
              <Property label="Días de más">
                {(id) => (
                  <EditNumber
                    id={id}
                    value={entry.impact_days}
                    min={-1000}
                    suffix="días"
                    isLocked={isLocked}
                    placeholder="Sin valorar"
                    className="pe-12"
                    onSave={(impact_days) => save({ impact_days })}
                  />
                )}
              </Property>
              <Property label="Coste de más">
                {(id) => (
                  <EditNumber
                    id={id}
                    value={entry.impact_cost}
                    min={-1e12}
                    isLocked={isLocked}
                    placeholder="Sin valorar"
                    onSave={(impact_cost) => save({ impact_cost })}
                  />
                )}
              </Property>
            </>
          )}
          <Dated
            label={entry.kind === "DECISION" ? "Planteada" : "Fecha de alta"}
            value={entry.raised_on}
            isLocked={isLocked}
            onSave={(raised_on) => save({ raised_on })}
          />
          <Dated
            label="Fecha límite"
            value={entry.due_date}
            isLocked={isLocked}
            onSave={(due_date) => save({ due_date })}
          />
          {entry.closed_on && (
            <Dated
              label="Fecha de cierre"
              value={entry.closed_on}
              isLocked={isLocked}
              onSave={(closed_on) => save({ closed_on })}
            />
          )}
        </div>
        <Block title="Detalle">
          <EditArea
            aria-label="Detalle"
            value={entry.detail}
            maxLength={8000}
            isLocked={isLocked}
            placeholder="Añade el contexto que haga falta"
            className="-mx-2 min-h-16"
            onSave={(detail) => save({ detail })}
          />
        </Block>
        <Block title="Comentarios">
          <Comments place={{ project_id: project.id, target: "register", key: entry.key }} />
        </Block>
      </div>
    </Dialog>
  );
}

function SheetTitle({
  name,
  code,
  status,
}: {
  name: string;
  code: string;
  status: RiskStatus | RegisterStatus;
}) {
  return (
    <span className="flex items-center gap-2 font-[560] text-base text-ink-2">
      <EntryDot status={status} />
      {name} {code}
    </span>
  );
}

function Owner({
  names,
  value,
  isLocked,
  onSave,
}: {
  names: readonly string[];
  value: string | null;
  isLocked: boolean;
  onSave: (owner: string | null) => void;
}) {
  return (
    <Property label="Responsable">
      {(id) => (
        <EditText
          id={id}
          value={value}
          suggestions={names}
          maxLength={120}
          isLocked={isLocked}
          placeholder="Sin asignar"
          onSave={onSave}
        />
      )}
    </Property>
  );
}

function Dated({
  label,
  value,
  isLocked,
  onSave,
}: {
  label: string;
  value: string | null;
  isLocked: boolean;
  onSave: (date: string | null) => void;
}) {
  return (
    <Property label={label}>
      {(id) => <EditDate id={id} value={value} isLocked={isLocked} onSave={onSave} />}
    </Property>
  );
}

function Block({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <h2 className="mb-1.5 text-base">{title}</h2>
      {children}
    </section>
  );
}

function Remove({
  title,
  text,
  run,
  touches,
  children,
}: {
  title: string;
  text: string;
  run: () => Promise<unknown>;
  touches: ReturnType<typeof touched>;
  children: string;
}) {
  const close = useClose();
  const remove = useAction(run, { done: "Borrado", onDone: () => close(true), touches });
  return (
    <Button
      variant="danger"
      icon={Trash2}
      className="me-auto"
      busy={remove.isPending}
      onClick={async () => {
        if (await confirm({ title, text, action: "Borrar" })) remove.mutate();
      }}
    >
      {children}
    </Button>
  );
}

// ── Altas ───────────────────────────────────────────────────────────────

export function NewRisk({ project, onClose }: { project: ProjectOut; onClose: () => void }) {
  const names = useTeamNames(project.id);
  const create = useAction(
    (body: RiskIn) => api.post("/projects/{project_id}/risks", { path: { project_id: project.id }, body }),
    {
      done: "Riesgo anotado",
      touches: touched("project", project.id),
    },
  );
  return (
    <FormDialog
      title="Nuevo riesgo"
      submit="Anotar"
      width="36rem"
      onClose={onClose}
      onSubmit={(values) =>
        create.mutateAsync({
          description: values.required("description"),
          probability: values.choice<Level>("probability"),
          impact: values.choice<Level>("impact"),
          owner: values.text("owner"),
          category: values.text("category"),
          mitigation: values.text("mitigation"),
          due_date: values.text("due_date"),
        })
      }
    >
      <TextArea
        name="description"
        label="Qué puede pasar"
        required
        maxLength={2000}
        missing="Describe el riesgo."
        placeholder="El proveedor puede entregar tarde los certificados"
      />
      <div className="grid gap-4 sm:grid-cols-2">
        <SelectField
          name="probability"
          label="Probabilidad"
          empty="Sin valorar"
          options={options(LEVEL, LEVELS)}
        />
        <SelectField name="impact" label="Impacto" empty="Sin valorar" options={options(IMPACT, LEVELS)} />
        <SuggestField name="owner" label="Responsable" maxLength={120} suggestions={names} />
        <TextField name="category" label="Categoría" maxLength={80} placeholder="Plazo, equipo, proveedor…" />
      </div>
      <TextArea name="mitigation" label="Qué se hace para evitarlo" maxLength={8000} />
      <DateField name="due_date" label="Revisar antes de" className="sm:w-60" />
    </FormDialog>
  );
}

const NEW_TITLE: Record<RegisterKind, string> = {
  ISSUE: "Nueva incidencia",
  CHANGE: "Nuevo cambio",
  DECISION: "Nueva decisión",
};
const NEW_LABEL: Record<RegisterKind, string> = {
  ISSUE: "Qué ha pasado",
  CHANGE: "Qué se pide cambiar",
  DECISION: "Qué hay que decidir",
};

export function NewEntry({
  project,
  kind,
  onClose,
}: {
  project: ProjectOut;
  kind: RegisterKind;
  onClose: () => void;
}) {
  const names = useTeamNames(project.id);
  const create = useAction(
    (body: RegisterIn) =>
      api.post("/projects/{project_id}/register", { path: { project_id: project.id }, body }),
    {
      done: (saved) => `${REGISTER_KIND[saved.kind]} ${saved.key} anotada`,
      touches: touched("project", project.id),
    },
  );
  return (
    <FormDialog
      title={NEW_TITLE[kind]}
      submit="Anotar"
      width="36rem"
      onClose={onClose}
      onSubmit={(values) =>
        create.mutateAsync({
          kind,
          title: values.required("title"),
          owner: values.text("owner"),
          severity: values.choice<Level>("severity"),
          due_date: values.text("due_date"),
          impact_days: values.number("impact_days"),
          impact_cost: values.number("impact_cost"),
          from_customer: values.flag("from_customer"),
          detail: values.text("detail"),
        })
      }
    >
      <TextField
        name="title"
        label={NEW_LABEL[kind]}
        required
        maxLength={240}
        missing="Escribe de qué se trata."
      />
      <div className="grid gap-4 sm:grid-cols-2">
        <SuggestField name="owner" label="Responsable" maxLength={120} suggestions={names} />
        {kind === "ISSUE" && (
          <SelectField
            name="severity"
            label="Gravedad"
            empty="Sin valorar"
            options={options(LEVEL, LEVELS)}
          />
        )}
        <DateField
          name="due_date"
          label={kind === "DECISION" ? "Hay que decidirlo antes de" : "Fecha límite"}
        />
        {kind === "CHANGE" && (
          <>
            <NumberField name="impact_days" label="Días de más" min={-1000} max={1000} suffix="días" />
            <NumberField name="impact_cost" label="Coste de más" min={-1e12} />
          </>
        )}
      </div>
      <TextArea name="detail" label="Detalle" maxLength={8000} />
      <CheckField name="from_customer" label="Depende del cliente" />
    </FormDialog>
  );
}
