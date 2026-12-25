import { useQuery, useQueryClient } from "@tanstack/react-query";
import { LogOut, MonitorSmartphone } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "@/api/client";
import { q, useAction } from "@/api/queries";
import type { DeviceCodeOut, DeviceOut } from "@/api/schema";
import { ago, clock, localDate, NBSP, shortDate } from "@/lib/format";
import { USER_ROLE } from "@/lib/labels";
import { publicUrl } from "@/lib/platform";
import { setTheme, useTheme } from "@/lib/theme";
import { useMe } from "@/session";
import { Button } from "@/ui/button";
import { CopyButton } from "@/ui/copy";
import { Dialog, useClose } from "@/ui/dialog";
import { Form, PasswordField, Segmented, TextField } from "@/ui/form";
import { StatusIcon } from "@/ui/icons";
import { Loaded, Section } from "@/ui/page";
import { Tag } from "@/ui/status";
import { toast } from "@/ui/toast";

export function Component() {
  const { workspace, has_password } = useMe();
  return (
    <div className="grid max-w-3xl gap-12">
      <Profile />
      <Look />
      {has_password && <Password />}
      <Devices />
      {workspace.is_demo && (
        <p className="rounded-md bg-sunken p-4 text-pretty">
          En la demostración no hay contraseña: la cuenta es de paso y se borra al día siguiente.
        </p>
      )}
    </div>
  );
}

function Profile() {
  const me = useMe();
  const client = useQueryClient();
  const [isBusy, setBusy] = useState(false);
  return (
    <Section title="Tus datos">
      <Form
        // Si el nombre cambia en otro sitio, el formulario empieza de nuevo con él.
        key={me.name}
        className="grid max-w-md gap-4"
        onBusy={setBusy}
        onSubmit={async (values) => {
          const saved = await api.patch("/auth/me", { body: { name: values.required("name") } });
          client.setQueryData(q.me().queryKey, saved);
          toast("Nombre guardado");
        }}
      >
        <TextField
          name="name"
          label="Nombre"
          autoComplete="name"
          defaultValue={me.name}
          required
          maxLength={120}
          missing="Escribe tu nombre."
          hint="Si coincide con el responsable de una tarea, la verás en «Mi trabajo»."
        />
        <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-6 gap-y-1">
          <dt className="text-ink-2">Correo</dt>
          <dd className="truncate">{me.email}</dd>
          <dt className="text-ink-2">Rol</dt>
          <dd>{USER_ROLE[me.role]}</dd>
        </dl>
        <Button type="submit" busy={isBusy} className="justify-self-start">
          Guardar
        </Button>
      </Form>
    </Section>
  );
}

function Look() {
  return (
    <Section title="Aspecto en este dispositivo">
      <Segmented
        label="Tema"
        value={useTheme()}
        onChange={setTheme}
        options={[
          { value: "system", label: "Como el sistema" },
          { value: "light", label: "Claro" },
          { value: "dark", label: "Oscuro" },
        ]}
      />
    </Section>
  );
}

function Password() {
  const me = useMe();
  const client = useQueryClient();
  const [isBusy, setBusy] = useState(false);
  // Al cambiarla, el formulario vuelve a quedar vacío.
  const [round, setRound] = useState(0);
  return (
    <Section title="Contraseña">
      <Form
        key={round}
        className="grid max-w-md gap-4"
        onBusy={setBusy}
        onSubmit={async (values) => {
          const body = {
            current: String(values.data.get("current")),
            new: String(values.data.get("new")),
          };
          const { detail } = await api.post("/auth/password", { body });
          toast(detail);
          setRound((old) => old + 1);
          void client.invalidateQueries({ queryKey: q.sessions().queryKey });
        }}
      >
        {/* Los gestores de contraseñas necesitan saber de quién es la que se cambia. */}
        <input type="email" name="username" autoComplete="username" value={me.email} readOnly hidden />
        <PasswordField
          name="current"
          label="La de ahora"
          autoComplete="current-password"
          required
          missing="Escribe tu contraseña actual."
        />
        <PasswordField
          name="new"
          label="La nueva"
          autoComplete="new-password"
          required
          minLength={10}
          missing="Elige una contraseña."
          hint="Al menos 10 caracteres. Una frase corta funciona bien."
        />
        <Button type="submit" busy={isBusy} className="justify-self-start">
          Cambiar la contraseña
        </Button>
      </Form>
    </Section>
  );
}

function Devices() {
  const { workspace, has_password } = useMe();
  const devices = useQuery(q.sessions());
  const [code, setCode] = useState<DeviceCodeOut | null>(null);
  const makeCode = useAction(() => api.post("/auth/device-code"), { onDone: setCode });
  const closeOthers = useAction(
    (others: readonly DeviceOut[]) =>
      Promise.all(
        others.map(({ id }) => api.delete("/auth/sessions/{session_id}", { path: { session_id: id } })),
      ),
    { done: "Las demás sesiones se han cerrado", touches: [["sessions"]] },
  );
  const others = devices.data?.filter((device) => !device.is_current) ?? [];
  return (
    <Section
      title="Sesiones abiertas"
      note={
        workspace.is_demo
          ? null
          : has_password
            ? "Si no reconoces alguna, ciérrala y cambia la contraseña."
            : "Si no reconoces alguna, ciérrala y avisa a quien lleva las cuentas de Microsoft."
      }
      actions={
        devices.data && (
          <>
            {others.length > 1 && (
              <Button size="sm" busy={closeOthers.isPending} onClick={() => closeOthers.mutate(others)}>
                Cerrar las demás
              </Button>
            )}
            <Button
              size="sm"
              icon={MonitorSmartphone}
              busy={makeCode.isPending}
              onClick={() => makeCode.mutate()}
            >
              Entrar en otro dispositivo
            </Button>
          </>
        )
      }
    >
      {code && devices.data && (
        <DeviceCode
          key={code.code}
          code={code}
          before={devices.data}
          renew={() => makeCode.mutate()}
          onClose={() => setCode(null)}
        />
      )}
      <Loaded query={devices}>
        {(all) => (
          <ul className="border-line border-t">
            {all.map((device) => (
              <Device key={device.id} device={device} />
            ))}
          </ul>
        )}
      </Loaded>
    </Section>
  );
}

const nameOf = (device: DeviceOut) =>
  device.device ?? (device.client === "native" ? "la aplicación" : "un navegador");

/** El código para entrar en otro sitio. En cuanto alguien lo usa, aquí se dice dónde. */
function DeviceCode({
  code,
  before,
  renew,
  onClose,
}: {
  code: DeviceCodeOut;
  before: readonly DeviceOut[];
  renew: () => void;
  onClose: () => void;
}) {
  const [known] = useState(() => new Set(before.map(({ id }) => id)));
  const entered = useQuery({ ...q.sessions(), refetchInterval: 3000 }).data?.find(({ id }) => !known.has(id));
  const [isOver, setOver] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setOver(true), new Date(code.expires_at).getTime() - Date.now());
    return () => clearTimeout(timer);
  }, [code]);

  const address = publicUrl("").replace(/^https?:\/\//, "");
  return (
    <Dialog title="Entrar en otro dispositivo" width="30rem" onClose={onClose} footer={<Done />}>
      <div role="status">
        {entered && (
          <p className="flex items-start gap-2.5 text-pretty">
            <span className="mt-0.5 shrink-0">
              <StatusIcon status="GREEN" size={18} label="Hecho:" />
            </span>
            <span>
              Sesión abierta en <strong className="font-[600]">{nameOf(entered)}</strong>. Si no has sido tú,
              ciérrala en la lista.
            </span>
          </p>
        )}
        {!entered && isOver && <p>El código ha caducado sin que nadie lo use.</p>}
      </div>
      {!entered && isOver && (
        <Button className="mt-4" onClick={renew}>
          Crear otro
        </Button>
      )}
      {!entered && !isOver && (
        <>
          <ol className="grid list-decimal gap-1.5 ps-5 marker:text-ink-2">
            <li>
              Allí, abre la aplicación o <strong className="font-[600]">{address}</strong> en el navegador.
            </li>
            <li>Pulsa «Entra con un código».</li>
            <li>Escribe este:</li>
          </ol>
          <div className="mt-4 flex flex-wrap items-center gap-x-5 gap-y-3 rounded-md bg-sunken px-4 py-3">
            <output className="font-[620] font-mono text-2xl tracking-[.08em]">{code.code}</output>
            <CopyButton text={code.code} size="sm" />
          </div>
          <p className="mt-4 text-pretty text-ink-2">
            Sirve una vez, hasta las{NBSP}
            {clock(code.expires_at)}. No se lo des a nadie: quien lo escriba entra con tu cuenta.
          </p>
        </>
      )}
    </Dialog>
  );
}

function Done() {
  const close = useClose();
  return (
    <Button variant="primary" onClick={() => close()}>
      Cerrar
    </Button>
  );
}

function Device({ device }: { device: DeviceOut }) {
  const close = useAction(
    () => api.delete("/auth/sessions/{session_id}", { path: { session_id: device.id } }),
    { done: "Sesión cerrada", touches: [["sessions"]] },
  );
  const name = device.device ?? (device.client === "native" ? "Aplicación" : "Navegador");
  return (
    <li className="flex min-h-12 items-center gap-3 border-line border-b py-2">
      <div className="min-w-0 flex-1">
        <p className="flex flex-wrap items-center gap-2 font-[560]">
          {name}
          {device.is_current && <Tag tone="accent">Esta</Tag>}
        </p>
        <p className="text-ink-2 text-sm">
          Abierta el {shortDate(localDate(device.created_at))}
          {!device.is_current && ` · Usada ${ago(device.last_seen_at)}`}
        </p>
      </div>
      {!device.is_current && (
        <Button
          size="sm"
          icon={LogOut}
          busy={close.isPending}
          aria-label={`Cerrar la sesión de ${name}, usada ${ago(device.last_seen_at)}`}
          onClick={() => close.mutate()}
        >
          Cerrar
        </Button>
      )}
    </li>
  );
}
