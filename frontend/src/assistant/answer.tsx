import { useQueryClient } from "@tanstack/react-query";
import { Check, CornerDownRight, FileText, LayoutDashboard, X } from "lucide-react";
import { memo, type ReactNode, useState } from "react";
import { Link } from "react-router";
import { api } from "@/api/client";
import { q, touched, useAction } from "@/api/queries";
import type { AnswerOut, ChartItemOut, ConversationDetailOut, MessageOut, Proposal } from "@/api/schema";
import { ChartFigure } from "@/charts/figure";
import { plural } from "@/lib/format";
import { useMe } from "@/session";
import { Button } from "@/ui/button";
import { CopyButton } from "@/ui/copy";
import { Spinner } from "@/ui/icons";
import { MenuItem } from "@/ui/menu";
import { StatementList } from "@/ui/statements";
import { KeepChart } from "./keep";

/** Dónde está guardada la respuesta: hace falta para aplicar lo que propone. */
export interface AnswerPlace {
  conversation_id: string;
  message_id: string;
}

export const Answer = memo(function Answer({
  message,
  place,
  isRunning,
  isLast,
  onAsk,
  children,
}: {
  message: MessageOut;
  place: AnswerPlace | null;
  isRunning: boolean;
  isLast: boolean;
  onAsk: (question: string) => void;
  /** Qué ha pasado si la respuesta no ha terminado bien. */
  children?: ReactNode;
}) {
  const answer: AnswerOut = message.answer ?? { engine: "local" };
  const { statements = [], charts = [], proposals = [], steps = [], follow_ups = [] } = answer;
  const isEmpty = !statements.length && !charts.length && !proposals.length && !answer.note;
  return (
    <div className="grid min-w-0 gap-3">
      {isRunning && <Working steps={steps} isEmpty={isEmpty} />}
      <StatementList items={statements} evidence={answer.evidence} isLead />
      {answer.note && <p className="max-w-prose whitespace-pre-line text-pretty">{answer.note}</p>}
      {charts.map((chart) => (
        <AnswerChart key={chart.id} item={chart} />
      ))}
      <Proposals items={proposals} place={isRunning ? null : place} />
      {(answer.notice || (answer.discarded ?? 0) > 0) && (
        <p className="max-w-prose text-ink-2 text-sm">
          {answer.notice}{" "}
          {(answer.discarded ?? 0) > 0 &&
            `Se ha descartado ${plural(answer.discarded ?? 0, "frase")} que no se podía contrastar con los datos.`}
        </p>
      )}
      {children}
      {!isRunning && !isEmpty && message.text && (
        <div className="-ms-2 flex flex-wrap items-center gap-x-2 text-ink-2 text-xs">
          <CopyButton text={message.text} variant="quiet" size="sm">
            Copiar
          </CopyButton>
          <span>{answer.engine === "local" ? "Motor incluido, sin IA externa" : answer.engine}</span>
          <Steps steps={steps} />
        </div>
      )}
      {!isRunning && isLast && follow_ups.length > 0 && (
        <ul className="grid justify-items-start gap-0.5" aria-label="Para seguir">
          {follow_ups.map((question) => (
            <li key={question}>
              <Suggestion text={question} onAsk={onAsk} />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
});

/** Una pregunta ya escrita: se pulsa y se hace. */
export function Suggestion({ text, onAsk }: { text: string; onAsk: (question: string) => void }) {
  return (
    <button
      type="button"
      className="-ms-2 flex min-h-control items-center gap-2 rounded-md px-2 py-1 text-start hover:bg-hover"
      onClick={() => onAsk(text)}
    >
      <CornerDownRight size={15} strokeWidth={1.75} aria-hidden="true" className="shrink-0 text-ink-2" />
      {text}
    </button>
  );
}

type StepList = NonNullable<AnswerOut["steps"]>;

/** Qué está mirando mientras responde. */
function Working({ steps, isEmpty }: { steps: StepList; isEmpty: boolean }) {
  const now = steps.findLast((step) => step.status === "running") ?? steps.at(-1);
  return (
    <p className="flex items-center gap-2 text-ink-2">
      <Spinner />
      {now?.label ?? (isEmpty ? "Pensando" : "Redactando")}…
    </p>
  );
}

/** Lo que ha mirado, por si se quiere saber. */
function Steps({ steps }: { steps: StepList }) {
  if (!steps.length) return null;
  return (
    <details>
      <summary className="w-fit rounded-sm hover:text-ink">{plural(steps.length, "consulta")}</summary>
      <ul className="mt-1 grid gap-0.5 ps-1">
        {steps.map((step) => (
          <li key={step.id} className="flex items-center gap-1.5">
            {step.status === "error" ? (
              <X size={13} aria-label="Ha fallado:" />
            ) : (
              <Check size={13} aria-hidden="true" />
            )}
            {step.label}
          </li>
        ))}
      </ul>
    </details>
  );
}

function AnswerChart({ item }: { item: ChartItemOut }) {
  const me = useMe();
  const [keep, setKeep] = useState<"dashboard" | "report" | null>(null);
  return (
    <>
      <ChartFigure
        data={item.data}
        source={{ spec: item.spec, project_ids: item.project_ids }}
        project_id={item.project_ids.length === 1 ? item.project_ids[0] : undefined}
        menu={
          me.can_write && (
            <>
              <MenuItem icon={LayoutDashboard} onSelect={() => setKeep("dashboard")}>
                Añadir a un panel…
              </MenuItem>
              <MenuItem icon={FileText} onSelect={() => setKeep("report")}>
                Añadir a un informe…
              </MenuItem>
            </>
          )
        }
      />
      {keep && <KeepChart item={item} where={keep} onClose={() => setKeep(null)} />}
    </>
  );
}

// ── Propuestas ───────────────────────────────────────────────────────────

/** Lo que el copiloto propone cambiar. No cambia nada hasta que una persona lo aplica. */
function Proposals({ items, place }: { items: readonly Proposal[]; place: AnswerPlace | null }) {
  const me = useMe();
  const client = useQueryClient();
  const apply = useAction(
    async (wanted: readonly Proposal[]) => {
      if (!place) return;
      // De una en una: si una no se puede aplicar, las anteriores quedan hechas y se ve cuál es.
      for (const { id: proposal_id } of wanted) {
        const done = await api.post(
          "/assistant/conversations/{conversation_id}/messages/{message_id}/proposals/{proposal_id}/apply",
          { path: { ...place, proposal_id } },
        );
        client.setQueryData<ConversationDetailOut>(q.conversation(place.conversation_id).queryKey, (old) =>
          marked(old, place.message_id, done),
        );
      }
    },
    {
      touches: (_, wanted) => [
        ["reports", "list"],
        ["routines"],
        ...wanted.flatMap((one) => (one.project_id ? touched("project", one.project_id) : [])),
      ],
    },
  );
  const pending = items.filter((item) => item.status !== "applied");
  if (!items.length) return null;
  return (
    <div className="grid gap-2">
      {items.map((item) => (
        <section key={item.id} className="rounded-md border border-line-2 px-3.5 py-3">
          <h3 className="font-[620]">{item.title}</h3>
          <p className="text-ink-2 text-sm">{item.project}</p>
          {item.details.length > 0 && (
            <dl className="mt-2 grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1">
              {item.details.map(([name, value]) => (
                <div key={name} className="contents">
                  <dt className="text-ink-2">{name}</dt>
                  <dd className="whitespace-pre-line [overflow-wrap:anywhere]">{value}</dd>
                </div>
              ))}
            </dl>
          )}
          <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1">
            {item.status === "applied" ? (
              <Applied item={item} />
            ) : (
              <Button
                variant="primary"
                disabled={!me.can_write || !place}
                busy={apply.isPending && apply.variables.some((one) => one.id === item.id)}
                onClick={() => apply.mutate([item])}
                aria-label={`Aplicar: ${item.title}`}
              >
                Aplicar
              </Button>
            )}
            {!me.can_write && item.status !== "applied" && (
              <span className="text-ink-2 text-sm">Tu acceso es solo de lectura.</span>
            )}
          </div>
        </section>
      ))}
      {pending.length > 1 && me.can_write && (
        <Button
          className="justify-self-start"
          disabled={!place}
          busy={apply.isPending && apply.variables.length > 1}
          onClick={() => apply.mutate(pending)}
        >
          Aplicar las {pending.length}
        </Button>
      )}
    </div>
  );
}

function marked(old: ConversationDetailOut | undefined, message_id: string, done: Proposal) {
  if (!old) return old;
  return {
    ...old,
    messages: old.messages.map((message) =>
      message.id === message_id && message.answer
        ? {
            ...message,
            answer: {
              ...message.answer,
              proposals: (message.answer.proposals ?? []).map((one) => (one.id === done.id ? done : one)),
            },
          }
        : message,
    ),
  };
}

function Applied({ item }: { item: Proposal }) {
  const [to, name] = linkOf(item);
  return (
    <>
      <span role="status" className="flex items-center gap-1.5 font-[560]">
        <Check size={16} aria-hidden="true" className="text-good" />
        {item.item.kind === "replan" && item.result ? `Aplicado: ${item.result}` : "Aplicado"}
      </span>
      <Link to={to} className="text-accent underline decoration-from-font underline-offset-3">
        {name}
      </Link>
    </>
  );
}

function linkOf({ item, project_id, result }: Proposal): [to: string, name: string] {
  const project = `/projects/${project_id}`;
  const key = encodeURIComponent(result ?? String(item.key ?? ""));
  switch (item.kind) {
    case "create_report":
      return [`/reports/${result}`, "Abrir el informe"];
    case "create_routine":
      return ["/routines", "Ver las rutinas"];
    case "replan":
      return [`${project}/plan`, "Ver el plan"];
    case "take_baseline":
      return [`${project}/plan?open=baselines`, "Ver las líneas base"];
    case "create_task":
    case "update_task":
      return [`${project}/plan?item=${key}`, "Ver la tarea"];
    default:
      return [`${project}/register?item=${key}`, "Ver en el registro"];
  }
}
