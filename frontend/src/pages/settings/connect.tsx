import { useQuery } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";
import { type ReactNode, useState } from "react";
import { api } from "@/api/client";
import { q, useAction } from "@/api/queries";
import type { NewTokenOut, TokenKind, TokenOut } from "@/api/schema";
import { ago, localDate, shortDate } from "@/lib/format";
import { Button, IconButton } from "@/ui/button";
import { CopyBlock, CopyField } from "@/ui/copy";
import { confirm, Dialog, useClose } from "@/ui/dialog";
import { Form, SelectField, TextField } from "@/ui/form";
import { Loaded, Section } from "@/ui/page";

/** Claves de solo lectura: con ellas otra aplicación ve lo mismo que la persona, y nada más. */
export function Component() {
  const [adding, setAdding] = useState<TokenKind | null>(null);
  return (
    <div className="grid max-w-3xl gap-12">
      <Connection kind="mcp" title="Asistentes de IA" add="Crear una clave" onAdd={() => setAdding("mcp")}>
        Claude, VS Code, Cursor y cualquier otro asistente compatible con MCP pueden consultar tus proyectos
        para responder con datos al día. Ven lo mismo que tú y no pueden cambiar nada.
      </Connection>
      <Connection
        kind="calendar"
        title="Calendario"
        add="Crear una dirección"
        onAdd={() => setAdding("calendar")}
      >
        Los hitos de tus proyectos y lo que vence a tu nombre, en Google Calendar, Outlook o el calendario de
        Apple. Si una fecha cambia en el plan, cambia también allí.
      </Connection>
      {adding && <NewToken kind={adding} onClose={() => setAdding(null)} />}
    </div>
  );
}

function Connection({
  kind,
  title,
  add,
  onAdd,
  children,
}: {
  kind: TokenKind;
  title: string;
  add: string;
  onAdd: () => void;
  children: ReactNode;
}) {
  const tokens = useQuery(q.tokens());
  return (
    <Section
      title={title}
      actions={
        <Button icon={Plus} onClick={onAdd}>
          {add}
        </Button>
      }
    >
      <p className="max-w-[70ch] text-pretty">{children}</p>
      <Loaded query={tokens} bones={null}>
        {(all) => {
          const own = all.filter((token) => token.kind === kind);
          return (
            own.length > 0 && (
              <ul className="mt-4 border-line border-t">
                {own.map((token) => (
                  <Token key={token.id} token={token} />
                ))}
              </ul>
            )
          );
        }}
      </Loaded>
    </Section>
  );
}

function Token({ token }: { token: TokenOut }) {
  const remove = useAction(() => api.delete("/me/tokens/{token_id}", { path: { token_id: token.id } }), {
    done: "Clave borrada: lo que la usaba deja de funcionar",
    touches: [["tokens"]],
  });
  const isExpired = token.expires_at !== null && Date.parse(token.expires_at) < Date.now();
  const facts = [
    `Termina en ${token.hint}`,
    `Creada el ${shortDate(localDate(token.created_at))}`,
    token.last_used_at ? `Usada ${ago(token.last_used_at)}` : "Sin usar",
    token.expires_at
      ? `${isExpired ? "Caducó" : "Caduca"} el ${shortDate(localDate(token.expires_at))}`
      : "No caduca",
  ];
  return (
    <li className="flex items-center gap-3 border-line border-b py-2">
      <div className="min-w-0 flex-1">
        <p className="truncate font-[560]">{token.name}</p>
        <p className="text-ink-2 text-sm">{facts.join(" · ")}</p>
      </div>
      <IconButton
        icon={Trash2}
        label={`Borrar «${token.name}»`}
        hint="Borrar"
        busy={remove.isPending}
        onClick={async () => {
          const isSure = await confirm({
            title: `¿Borrar «${token.name}»?`,
            text: "La aplicación que la use dejará de ver tus proyectos en el acto.",
            action: "Borrar",
          });
          if (isSure) remove.mutate();
        }}
      />
    </li>
  );
}

// ── Crear ────────────────────────────────────────────────────────────────

const PERIODS = [
  { value: "30", label: "30 días" },
  { value: "90", label: "90 días" },
  { value: "365", label: "Un año" },
  { value: "", label: "Nunca" },
];

function NewToken({ kind, onClose }: { kind: TokenKind; onClose: () => void }) {
  const [made, setMade] = useState<NewTokenOut | null>(null);
  const isCalendar = kind === "calendar";
  const create = useAction(
    (body: { kind: TokenKind; name: string; days: 30 | 90 | 365 | null }) => api.post("/me/tokens", { body }),
    { onDone: setMade, touches: [["tokens"]] },
  );
  return (
    <Dialog
      title={isCalendar ? "Conectar un calendario" : "Conectar un asistente"}
      width="40rem"
      onClose={onClose}
      startsInField={!made}
      footer={made && <DoneButton />}
    >
      {made ? (
        isCalendar ? (
          <CalendarSteps url={made.url} />
        ) : (
          <AssistantSteps made={made} />
        )
      ) : (
        <Form
          className="grid gap-4"
          onSubmit={(values) =>
            create.mutateAsync({
              kind,
              name: values.required("name"),
              days: (Number(values.text("days")) || null) as 30 | 90 | 365 | null,
            })
          }
        >
          <TextField
            name="name"
            label={isCalendar ? "Dónde lo vas a poner" : "Dónde la vas a usar"}
            placeholder={isCalendar ? "Google Calendar" : "Claude Code en el portátil"}
            required
            maxLength={80}
            autoComplete="off"
            missing="Escribe dónde, para reconocerla después."
            hint="Para reconocerla en la lista si algún día quieres borrarla."
          />
          <SelectField
            name="days"
            label="Caduca"
            className="max-w-48"
            defaultValue={isCalendar ? "" : "90"}
            options={PERIODS}
          />
          <Button type="submit" variant="primary" busy={create.isPending} className="justify-self-start">
            {isCalendar ? "Crear la dirección" : "Crear la clave"}
          </Button>
        </Form>
      )}
    </Dialog>
  );
}

const Once = ({ children }: { children: ReactNode }) => (
  <p className="rounded-md bg-accent-soft p-3 text-pretty">{children}</p>
);

function AssistantSteps({ made }: { made: NewTokenOut }) {
  const headers = { Authorization: `Bearer ${made.secret}` };
  const server = { type: "http", url: made.url, headers };
  return (
    <div className="grid gap-5">
      <Once>
        <b className="font-[620]">La clave está lista.</b> Cópiala ahora: por seguridad no se vuelve a
        enseñar. Trátala como una contraseña.
      </Once>
      <CopyBlock
        label="Claude Code: ejecuta esto en una terminal"
        text={`claude mcp add --transport http atalaya ${made.url} --header "Authorization: Bearer ${made.secret}"`}
      />
      <CopyBlock
        label="VS Code, Cursor y otros: añade esto a su configuración de MCP"
        text={JSON.stringify({ mcpServers: { atalaya: server } }, null, 2)}
      />
      <div className="grid gap-3 sm:grid-cols-2">
        <CopyField label="Dirección" text={made.url} />
        <CopyField label="Clave" text={made.secret} isSecret />
      </div>
    </div>
  );
}

const CALENDARS = [
  {
    name: "Google Calendar",
    steps: "En un ordenador, junto a «Otros calendarios», elige «Añadir» y después «Desde URL».",
  },
  { name: "Outlook", steps: "En el calendario, «Agregar calendario» y después «Suscribirse desde web»." },
  { name: "Mac", steps: "En Calendario, «Archivo» y después «Nueva suscripción a calendario»." },
  {
    name: "iPhone y iPad",
    steps: "En Calendario, «Calendarios», «Añadir calendario» y «Añadir suscripción a calendario».",
  },
];

function CalendarSteps({ url }: { url: string }) {
  return (
    <div className="grid gap-5">
      <Once>
        <b className="font-[620]">La dirección está lista.</b> Cópiala ahora: por seguridad no se vuelve a
        enseñar. Quien la tenga puede ver esas fechas.
      </Once>
      <CopyField label="Dirección del calendario" text={url} isSecret />
      <div>
        <h3 className="mb-2 text-base">Pégala en tu calendario</h3>
        <dl className="grid gap-x-6 gap-y-2 sm:grid-cols-[auto_minmax(0,1fr)]">
          {CALENDARS.map(({ name, steps }) => (
            <div key={name} className="contents">
              <dt className="font-[560]">{name}</dt>
              <dd className="text-pretty">{steps}</dd>
            </div>
          ))}
        </dl>
        <p className="mt-3 text-pretty text-ink-2">
          Cada calendario decide cuándo vuelve a mirarla: un cambio puede tardar horas en verse.
        </p>
      </div>
    </div>
  );
}

function DoneButton() {
  const close = useClose();
  return (
    <Button variant="primary" onClick={() => close()}>
      Hecho
    </Button>
  );
}
