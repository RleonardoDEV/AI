import { useQuery } from "@tanstack/react-query";
import { BellOff, Check, Ellipsis, Eye, MessagesSquare, RotateCcw } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { api } from "@/api/client";
import { q, touched, useAction } from "@/api/queries";
import type { AlertOut, MuteOut, ProjectOut } from "@/api/schema";
import { Spark } from "@/charts/spark";
import { addDays, today } from "@/lib/dates";
import { listed, localDate, nearDate, plural, quantity, relativeDay } from "@/lib/format";
import { useParam } from "@/lib/params";
import { ProjectFilter, useProjectFilter } from "@/project/picker";
import { askAssistant } from "@/shell/ui";
import { Button, IconButton } from "@/ui/button";
import { FormDialog, RadioField, Segmented, TextField } from "@/ui/form";
import { StatusIcon } from "@/ui/icons";
import { Menu, MenuDivider, MenuItem } from "@/ui/menu";
import { Bones, Empty, Headline, Loaded, PageHeader, Section } from "@/ui/page";

/** Con qué se ha comparado: lo que manda el motor de alertas en `payload`. */
interface Trend {
  series: { value: number | null }[];
  contributors: { metric: string; label: string; unit: string; before: number; now: number }[];
}
const SEVERITY = {
  CRITICAL: { status: "RED", label: "Grave" },
  WARNING: { status: "YELLOW", label: "A vigilar" },
  INFO: { status: "UNKNOWN", label: "Para saber" },
} as const;
const severityOf = (alert: AlertOut) => SEVERITY[alert.severity as keyof typeof SEVERITY] ?? SEVERITY.INFO;
const isOpen = (alert: AlertOut) => alert.status !== "RESOLVED";

/** Lo que empeora de forma sostenida, antes de que se note en una fecha o en un importe. */
export function Component() {
  const [ids, setIds] = useProjectFilter();
  const [asked, setState] = useParam("state");
  const state = asked === "all" ? "all" : "open";
  const alerts = useQuery({ ...q.alerts(state), placeholderData: (before) => before });
  const list = useQuery(q.projects(false)).data;
  const projects = list ?? [];
  // Un aviso antiguo puede llevar a un proyecto que ya no está: decir que no hay alertas despistaría.
  const isLost = list !== undefined && ids.some((id) => !list.some((project) => project.id === id));
  const mutes = (useQuery(q.mutes()).data ?? []).filter(
    (mute) => !ids.length || ids.includes(mute.project_id),
  );
  const shown = (alerts.data ?? []).filter((alert) => !ids.length || ids.includes(alert.project_id));
  return (
    <>
      <PageHeader title="Alertas" meta={!isLost && <Headline>{alerts.data && summaryOf(shown)}</Headline>}>
        <div className="mt-5 flex flex-wrap items-center justify-between gap-3">
          <Segmented
            label="Qué alertas ver"
            value={state}
            onChange={(next) => setState(next === "all" ? "all" : null)}
            options={[
              { value: "open", label: "Abiertas" },
              { value: "all", label: "Todas" },
            ]}
          />
          <ProjectFilter value={ids} onChange={setIds} />
        </div>
      </PageHeader>
      <Loaded query={alerts} bones={<Bones rows={10} />}>
        {() =>
          isLost ? (
            <Empty
              title="Esto no está disponible"
              action={<Button onClick={() => setIds([])}>Ver todos los proyectos</Button>}
            >
              Alguno de los proyectos no existe, está archivado o no tienes acceso a él.
            </Empty>
          ) : shown.length ? (
            <ByProject alerts={shown} projects={projects} />
          ) : (
            <Empty
              title={state === "open" ? "Ninguna alerta abierta" : "Todavía no ha habido alertas"}
              action={state === "open" && <Button onClick={() => setState("all")}>Ver las resueltas</Button>}
            >
              Cada noche se comparan las últimas semanas de cada proyecto. Aquí aparece lo que empeora de
              forma sostenida: ritmo, bloqueos, incidencias, coste o decisiones que se acumulan.
            </Empty>
          )
        }
      </Loaded>
      {mutes.length > 0 && <Muted mutes={mutes} projects={projects} />}
    </>
  );
}

function summaryOf(alerts: readonly AlertOut[]): string {
  const open = alerts.filter(isOpen);
  if (!open.length) return "Ninguna abierta.";
  const count = (severity: string) => open.filter((alert) => alert.severity === severity).length;
  const [serious, watch] = [count("CRITICAL"), count("WARNING")];
  const parts = [
    serious > 0 && plural(serious, "grave"),
    watch > 0 && `${watch} a vigilar`,
    open.length > serious + watch && `${open.length - serious - watch} para saber`,
  ].filter((part) => part !== false);
  const projects = new Set(open.map((alert) => alert.project_id)).size;
  return `${plural(open.length, "alerta abierta", "alertas abiertas")} en ${plural(projects, "proyecto")}: ${listed(parts)}.`;
}

function ByProject({ alerts, projects }: { alerts: readonly AlertOut[]; projects: readonly ProjectOut[] }) {
  return (
    <div className="grid gap-10">
      {[...Map.groupBy(alerts, (alert) => alert.project_id)].map(([project_id, own]) => {
        const canEdit = projects.find((project) => project.id === project_id)?.can_edit ?? false;
        return (
          <Section
            key={project_id}
            title={
              <Link to={`/projects/${project_id}`} className="hover:underline">
                {own[0]?.project_name}
              </Link>
            }
            note={plural(own.length, "alerta")}
          >
            <ul className="border-line border-t">
              {own.map((alert) => (
                <Alert key={alert.id} alert={alert} canEdit={canEdit} />
              ))}
            </ul>
          </Section>
        );
      })}
    </div>
  );
}

function Alert({ alert, canEdit }: { alert: AlertOut; canEdit: boolean }) {
  const [muting, setMuting] = useState(false);
  const { status, label } = severityOf(alert);
  const { series = [], contributors = [] } = alert.payload as Partial<Trend>;
  // Lo que cambió a la vez va aparte: junto al mensaje se pierde lo principal.
  const text = contributors.length ? alert.message.split(" En el mismo periodo:")[0] : alert.message;
  return (
    <li className="grid gap-x-6 gap-y-3 border-line border-b py-4 md:grid-cols-[minmax(0,1fr)_7rem_12.5rem]">
      <div className="flex min-w-0 gap-3">
        <span className="mt-0.5 shrink-0">
          <StatusIcon status={isOpen(alert) ? status : "GREEN"} size={18} label={`${label}:`} />
        </span>
        <div className="min-w-0">
          <h3 className="font-[620] text-base">{alert.title}</h3>
          <p className="mt-0.5 max-w-prose text-pretty">{text}</p>
          {contributors.length > 0 && (
            <dl className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-ink-2 text-sm">
              {contributors.map((item) => (
                <div key={item.metric} className="flex gap-1.5">
                  <dt>{item.label}</dt>
                  <dd className="tnum text-ink">
                    {quantity(item.before, item.unit)}
                    <span aria-hidden="true"> → </span>
                    <span className="sr-only"> pasa a </span>
                    {quantity(item.now, item.unit)}
                  </dd>
                </div>
              ))}
            </dl>
          )}
          <p className="mt-2 text-ink-2 text-sm">{historyOf(alert)}</p>
        </div>
      </div>
      <div className="max-md:hidden">
        {series.length > 1 && <Spark series={series} width={112} height={40} />}
      </div>
      <div className="flex items-start gap-1.5 max-md:ps-8 md:justify-end">
        <Actions alert={alert} canEdit={canEdit} onMute={() => setMuting(true)} />
      </div>
      {muting && <MuteDialog alert={alert} onClose={() => setMuting(false)} />}
    </li>
  );
}

const VERB: Record<string, string> = {
  acknowledged: "La ha visto",
  resolved: "La dio por resuelta",
  reopened: "La ha reabierto",
  muted: "La ha silenciado",
};

function historyOf(alert: AlertOut): string {
  const now = today();
  const since = `Salta desde ${relativeDay(localDate(alert.created_at), now)}`;
  const last = (alert.history as { at: string; action: string; by: string }[]).at(-1);
  const verb = last && VERB[last.action];
  return verb ? `${since}. ${verb} ${last.by}, ${relativeDay(localDate(last.at), now)}.` : `${since}.`;
}

function Actions({ alert, canEdit, onMute }: { alert: AlertOut; canEdit: boolean; onMute: () => void }) {
  const change = useAction(
    (action: "acknowledge" | "resolve" | "reopen") =>
      api.post("/alerts/{alert_id}/{action}", { path: { alert_id: alert.id, action } }),
    { touches: [["alerts"], ...touched("alerts", alert.project_id)] },
  );
  const question = `¿Por qué salta la alerta «${alert.title}» en ${alert.project_name} y qué haría falta para corregirlo?`;
  const about = `${alert.title}, ${alert.project_name}`;
  return (
    <>
      {canEdit && alert.status === "ACTIVE" && (
        <Button
          icon={Eye}
          aria-label={`Enterado: ${about}`}
          busy={change.isPending}
          onClick={() => change.mutate("acknowledge")}
        >
          Enterado
        </Button>
      )}
      {canEdit && alert.status === "ACKNOWLEDGED" && (
        <Button
          icon={Check}
          aria-label={`Resuelta: ${about}`}
          busy={change.isPending}
          onClick={() => change.mutate("resolve")}
        >
          Resuelta
        </Button>
      )}
      <Menu
        align="end"
        trigger={<IconButton icon={Ellipsis} label={`Más acciones: ${about}`} hint="Más acciones" />}
      >
        <MenuItem icon={MessagesSquare} onSelect={() => askAssistant(question, alert.project_id)}>
          Preguntar al copiloto
        </MenuItem>
        {canEdit && (
          <>
            <MenuDivider />
            {alert.status === "ACTIVE" && (
              <MenuItem icon={Check} onSelect={() => change.mutate("resolve")}>
                Dar por resuelta
              </MenuItem>
            )}
            {alert.status !== "ACTIVE" && (
              <MenuItem icon={RotateCcw} onSelect={() => change.mutate("reopen")}>
                Volver a abrir
              </MenuItem>
            )}
            <MenuItem icon={BellOff} onSelect={onMute}>
              Silenciar en este proyecto…
            </MenuItem>
          </>
        )}
      </Menu>
    </>
  );
}

// ── Silencio ─────────────────────────────────────────────────────────────

const LENGTHS = [
  ["7", "Una semana"],
  ["14", "Dos semanas"],
  ["30", "Un mes"],
  ["90", "Tres meses"],
] as const;

function MuteDialog({ alert, onClose }: { alert: AlertOut; onClose: () => void }) {
  const now = today();
  const mute = useAction(
    (body: { reason: string; until: string }) =>
      api.post("/projects/{project_id}/mutes", {
        path: { project_id: alert.project_id },
        body: { ...body, rule_id: alert.rule_id },
      }),
    {
      done: (made) => `En silencio hasta el ${nearDate(made.until, now)}`,
      touches: [["alerts"], ...touched("alerts", alert.project_id)],
    },
  );
  return (
    <FormDialog
      title="Silenciar la alerta"
      description={`«${alert.title}» deja de avisar en ${alert.project_name}. El resto de alertas y de proyectos siguen igual.`}
      submit="Silenciar"
      width="30rem"
      onClose={onClose}
      onSubmit={async (values) => {
        await mute.mutateAsync({
          reason: values.required("reason"),
          until: addDays(now, Number(values.required("days"))),
        });
      }}
    >
      <div className="grid gap-5">
        <TextField
          label="Por qué"
          name="reason"
          required
          maxLength={240}
          minLength={3}
          hint="Lo verá quien mire las alertas del proyecto."
          missing="Escribe el motivo: es lo que evita que se olvide."
        />
        <RadioField
          label="Durante"
          name="days"
          defaultValue="14"
          options={LENGTHS.map(([value, label]) => ({
            value,
            label,
            hint: `Hasta el ${nearDate(addDays(now, Number(value)), now)}`,
          }))}
        />
      </div>
    </FormDialog>
  );
}

function Muted({ mutes, projects }: { mutes: readonly MuteOut[]; projects: readonly ProjectOut[] }) {
  const restore = useAction(
    (mute: MuteOut) =>
      api.delete("/projects/{project_id}/mutes/{rule_id}", {
        path: { project_id: mute.project_id, rule_id: mute.rule_id },
      }),
    { done: "Vuelve a avisar", touches: [["alerts"]] },
  );
  return (
    <Section title="En silencio" note="No avisan hasta la fecha indicada" className="mt-12">
      <ul className="border-line border-t">
        {mutes.map((mute) => (
          <li
            key={`${mute.project_id}/${mute.rule_id}`}
            className="flex flex-wrap items-center gap-x-4 gap-y-1 border-line border-b py-2.5"
          >
            <BellOff size={17} strokeWidth={1.75} aria-hidden="true" className="shrink-0 text-ink-2" />
            <div className="min-w-0 flex-[1_1_16rem]">
              <p>{mute.title}</p>
              <p className="text-ink-2 text-sm">
                {mute.project_name}. {mute.reason}
              </p>
            </div>
            <span className="text-ink-2">Hasta el {nearDate(mute.until, today())}</span>
            {projects.find((project) => project.id === mute.project_id)?.can_edit && (
              <Button
                size="sm"
                variant="quiet"
                aria-label={`Volver a avisar: ${mute.title}, ${mute.project_name}`}
                onClick={() => restore.mutate(mute)}
              >
                Volver a avisar
              </Button>
            )}
          </li>
        ))}
      </ul>
    </Section>
  );
}
