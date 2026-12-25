import { useQuery, useQueryClient } from "@tanstack/react-query";
import { LogOut } from "lucide-react";
import { useState } from "react";
import { api } from "@/api/client";
import { q, useAction } from "@/api/queries";
import type { DeviceOut } from "@/api/schema";
import { ago, localDate, shortDate } from "@/lib/format";
import { USER_ROLE } from "@/lib/labels";
import { setTheme, useTheme } from "@/lib/theme";
import { useMe } from "@/session";
import { Button } from "@/ui/button";
import { Form, PasswordField, Segmented, TextField } from "@/ui/form";
import { Loaded, Section } from "@/ui/page";
import { Tag } from "@/ui/status";
import { toast } from "@/ui/toast";

export function Component() {
  const { workspace } = useMe();
  return (
    <div className="grid max-w-3xl gap-12">
      <Profile />
      <Look />
      {workspace.is_demo ? (
        <p className="rounded-md bg-sunken p-4 text-pretty">
          En la demostración no hay contraseña ni sesiones que gestionar: la cuenta es de paso y se borra al
          día siguiente.
        </p>
      ) : (
        <>
          <Password />
          <Devices />
        </>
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
  const devices = useQuery(q.sessions());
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
      note="Si no reconoces alguna, ciérrala y cambia la contraseña."
      actions={
        others.length > 1 && (
          <Button size="sm" busy={closeOthers.isPending} onClick={() => closeOthers.mutate(others)}>
            Cerrar las demás
          </Button>
        )
      }
    >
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
