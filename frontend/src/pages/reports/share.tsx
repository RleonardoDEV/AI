import { useQuery, useQueryClient } from "@tanstack/react-query";
import { KeyRound, Trash2 } from "lucide-react";
import { useState } from "react";
import { api } from "@/api/client";
import { q, refresh, useAction } from "@/api/queries";
import type { NewShareOut, ShareOut } from "@/api/schema";
import { ago, localDate, plural, shortDate } from "@/lib/format";
import { newId } from "@/lib/id";
import { useMe } from "@/session";
import { Button, buttonClass, IconButton } from "@/ui/button";
import { CopyField } from "@/ui/copy";
import { confirm, Dialog } from "@/ui/dialog";
import { CheckField, Form, Segmented, TextField } from "@/ui/form";
import { Loaded } from "@/ui/page";

type Days = "7" | "30" | "90";

/** Enlaces de solo lectura para quien no tiene cuenta. Caducan siempre y se pueden cortar. */
export function ShareDialog({
  report,
  onClose,
}: {
  report: { id: string; title: string };
  onClose: () => void;
}) {
  const me = useMe();
  const client = useQueryClient();
  const shares = useQuery(q.shares(report.id));
  const [made, setMade] = useState<(NewShareOut & { code: string | null }) | null>(null);
  return (
    <Dialog
      title="Compartir el informe"
      description="Quien tenga el enlace lee lo último que se haya guardado, sin cuenta y sin poder cambiarlo."
      width="36rem"
      onClose={onClose}
    >
      <div className="grid gap-6">
        {made ? (
          <Made made={made} title={report.title} onAnother={() => setMade(null)} />
        ) : me.workspace.allow_sharing ? (
          <NewLink
            report_id={report.id}
            onMade={(next) => {
              setMade(next);
              void refresh(client, ["reports", "shares"]);
            }}
          />
        ) : (
          <p className="rounded-md bg-sunken p-3">
            Administración ha desactivado los enlaces públicos en este espacio. Puedes descargar el informe y
            enviarlo.
          </p>
        )}
        <Loaded query={shares}>
          {(items) =>
            items.length > 0 && (
              <section>
                <h2 className="text-base">Enlaces abiertos</h2>
                <ShareList items={items} />
              </section>
            )
          }
        </Loaded>
      </div>
    </Dialog>
  );
}

function NewLink({
  report_id,
  onMade,
}: {
  report_id: string;
  onMade: (made: NewShareOut & { code: string | null }) => void;
}) {
  const [days, setDays] = useState<Days>("30");
  const [hasCode, setHasCode] = useState(false);
  const [suggested] = useState(() => newId(8));
  return (
    <Form
      className="grid gap-4"
      onSubmit={async (values) => {
        const code = hasCode ? values.required("code") : null;
        const made = await api.post("/reports/{report_id}/shares", {
          path: { report_id },
          body: { days: Number(days) as 7 | 30 | 90, code },
        });
        onMade({ ...made, code });
      }}
    >
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <span className="font-[560]">Deja de funcionar a los</span>
        <Segmented
          label="Cuándo caduca"
          value={days}
          onChange={setDays}
          options={[
            { value: "7", label: "7 días" },
            { value: "30", label: "30 días" },
            { value: "90", label: "90 días" },
          ]}
        />
      </div>
      <CheckField
        name="has_code"
        label="Pedir un código para abrirlo"
        hint="Dáselo por otra vía: así, si el enlace se reenvía, no basta con él."
        checked={hasCode}
        onChange={(event) => setHasCode(event.target.checked)}
      />
      {hasCode && (
        <TextField
          name="code"
          label="Código"
          required
          minLength={6}
          maxLength={64}
          defaultValue={suggested}
          autoComplete="off"
          autoCorrect="off"
          autoCapitalize="none"
          spellCheck={false}
          hint="Al menos seis caracteres."
        />
      )}
      <Button type="submit" variant="primary" className="justify-self-start">
        Crear enlace
      </Button>
    </Form>
  );
}

function Made({
  made,
  title,
  onAnother,
}: {
  made: NewShareOut & { code: string | null };
  title: string;
  onAnother: () => void;
}) {
  const canSend = typeof navigator.share === "function";
  return (
    <div className="grid gap-4 rounded-md bg-accent-soft p-4">
      <p>
        <b className="font-[620]">El enlace está listo.</b> Guárdalo ahora: por seguridad no se vuelve a
        enseñar.
      </p>
      <CopyField label="Enlace" text={made.url} />
      {made.code && <CopyField label="Código" text={made.code} isSecret />}
      <div className="flex flex-wrap gap-2">
        {canSend && (
          <Button
            variant="primary"
            // Si se cierra el panel del sistema sin elegir nada, no ha fallado nada.
            onClick={() => void navigator.share({ title, url: made.url }).catch(() => undefined)}
          >
            Enviar…
          </Button>
        )}
        <a href={made.url} target="_blank" rel="noopener noreferrer" className={buttonClass()}>
          Ver cómo queda
        </a>
        <Button onClick={onAnother}>Crear otro</Button>
      </div>
    </div>
  );
}

/** Los enlaces que siguen abiertos, aquí y en los ajustes. */
export function ShareList({ items, hasTitle }: { items: readonly ShareOut[]; hasTitle?: boolean }) {
  return (
    <ul className="mt-1 border-line border-t">
      {items.map((item) => (
        <Share key={item.id} item={item} hasTitle={hasTitle ?? false} />
      ))}
    </ul>
  );
}

function Share({ item, hasTitle }: { item: ShareOut; hasTitle: boolean }) {
  const remove = useAction(() => api.delete("/shares/{share_id}", { path: { share_id: item.id } }), {
    done: "Enlace borrado: quien lo tenga ya no puede abrirlo",
    touches: [["reports", "shares"]],
  });
  const name = hasTitle ? item.report_title : `Creado ${ago(item.created_at)}`;
  return (
    <li className="flex items-center gap-3 border-line border-b py-2">
      <div className="min-w-0 flex-1">
        <p className="flex items-center gap-1.5 font-[560]">
          <span className="truncate">{name}</span>
          {item.has_code && (
            <KeyRound size={14} aria-label="Pide un código" className="shrink-0 text-ink-2" />
          )}
        </p>
        <p className="text-ink-2 text-sm">
          {[
            hasTitle && `Creado ${ago(item.created_at)}`,
            !item.is_mine && `De ${item.author}`,
            `Caduca el ${shortDate(localDate(item.expires_at))}`,
            item.views
              ? `${plural(item.views, "visita")}, la última ${ago(item.last_viewed_at ?? item.created_at)}`
              : "Nadie lo ha abierto",
          ]
            .filter(Boolean)
            .join(" · ")}
        </p>
      </div>
      <IconButton
        icon={Trash2}
        label={`Borrar el enlace a «${item.report_title}» creado ${ago(item.created_at)}`}
        hint="Borrar el enlace"
        busy={remove.isPending}
        onClick={async () => {
          const isSure = await confirm({
            title: "¿Borrar este enlace?",
            text: "Quien lo tenga dejará de poder abrirlo. El informe no cambia.",
            action: "Borrar el enlace",
          });
          if (isSure) remove.mutate();
        }}
      />
    </li>
  );
}
