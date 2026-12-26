import { useQuery } from "@tanstack/react-query";
import { Ellipsis, KeyRound, Pencil, UserPlus, UserRoundCheck, UserRoundX } from "lucide-react";
import { useState } from "react";
import { api } from "@/api/client";
import { q, useAction } from "@/api/queries";
import type { InvitedOut, UserOut, UserRole } from "@/api/schema";
import { daysBetween, today } from "@/lib/dates";
import { ago, localDate, NBSP, plural, shortDate } from "@/lib/format";
import { USER_ROLE } from "@/lib/labels";
import { publicUrl } from "@/lib/platform";
import { useMe, useMicrosoft } from "@/session";
import { Button, IconButton } from "@/ui/button";
import { CopyField } from "@/ui/copy";
import { confirm, Dialog, useClose } from "@/ui/dialog";
import { FormDialog, RadioField, TextField } from "@/ui/form";
import { Menu, MenuDivider, MenuItem } from "@/ui/menu";
import { Loaded, Section } from "@/ui/page";
import { Avatar, Tag } from "@/ui/status";
import { type Column, DataTable } from "@/ui/table";
import { AdminOnly, State } from "./parts";

const ROLES: readonly { value: UserRole; label: string; hint: string }[] = [
  {
    value: "MEMBER",
    label: USER_ROLE.MEMBER,
    hint: "Crea proyectos y trabaja en los que le compartan.",
  },
  { value: "VIEWER", label: USER_ROLE.VIEWER, hint: "Consulta lo que le compartan, sin cambiar nada." },
  {
    value: "ADMIN",
    label: USER_ROLE.ADMIN,
    hint: "Ve todos los proyectos y gestiona personas y ajustes.",
  },
];

export function Component() {
  return (
    <AdminOnly>
      <div className="grid gap-12">
        <People />
        {useMicrosoft() && <Certificate />}
      </div>
    </AdminOnly>
  );
}

/** Si caduca, nadie puede entrar: tampoco quien tendría que venir aquí a mirarlo. */
function Certificate() {
  const expires = useQuery(q.signIn()).data?.certificate_expires;
  if (!expires) return null;
  const left = daysBetween(today(), expires);
  return (
    <Section title="Entrar con Microsoft">
      {left < 0 ? (
        <State status="RED" label="Caducado:">
          El certificado de este servidor caducó el {shortDate(expires)}: nadie puede volver a entrar hasta
          que se cambie.
        </State>
      ) : (
        <State status={left > 30 ? "GREEN" : "YELLOW"} label={left > 30 ? "En orden:" : "Caduca pronto:"}>
          El certificado de este servidor vale hasta el {shortDate(expires)}. Quienes administran el espacio
          reciben un aviso un mes antes de que caduque.
        </State>
      )}
    </Section>
  );
}

function People() {
  const me = useMe();
  const users = useQuery(q.users());
  const [isInviting, setInviting] = useState(false);
  const [editing, setEditing] = useState<UserOut | null>(null);
  const [invited, setInvited] = useState<InvitedOut | null>(null);
  const canManage = !me.workspace.is_demo;

  const columns: Column<UserOut>[] = [
    {
      key: "name",
      label: "Persona",
      // En estrecho, el correo se corta antes que sacar el rol de la pantalla.
      className: "@max-2xl:w-full @max-2xl:max-w-0",
      sort: (user) => user.name,
      cell: (user) => (
        <span className="flex min-w-0 items-center gap-2.5 py-1.5">
          <Avatar name={user.name} size={28} />
          <span className="min-w-0">
            <span className="block truncate font-[560]">
              {user.name}
              {user.id === me.id && <span className="font-normal text-ink-2"> (tú)</span>}
            </span>
            <span className="block truncate text-ink-2 text-sm">{user.email}</span>
          </span>
        </span>
      ),
    },
    { key: "role", label: "Rol", sort: (user) => USER_ROLE[user.role], cell: (user) => USER_ROLE[user.role] },
    {
      key: "state",
      label: "Acceso",
      from: "sm",
      sort: (user) => stateOf(user).text,
      cell: (user) => {
        const state = stateOf(user);
        return state.tone ? <Tag tone={state.tone}>{state.text}</Tag> : state.text;
      },
    },
    {
      key: "last",
      label: "Última entrada",
      from: "md",
      sort: (user) => user.last_login_at,
      cell: (user) => (user.last_login_at ? ago(user.last_login_at) : "—"),
    },
    ...(canManage
      ? [
          {
            key: "menu",
            label: "Opciones",
            isQuiet: true,
            className: "w-12",
            cell: (user: UserOut) =>
              user.id === me.id ? null : (
                <PersonMenu user={user} onEdit={() => setEditing(user)} onInvited={setInvited} />
              ),
          },
        ]
      : []),
  ];

  return (
    <Section
      title="Personas"
      note={
        users.data && plural(users.data.filter((user) => user.is_active).length, "con acceso", "con acceso")
      }
      actions={
        canManage && (
          <Button variant="primary" icon={UserPlus} onClick={() => setInviting(true)}>
            Invitar
          </Button>
        )
      }
    >
      {!canManage && (
        <p className="mb-4 rounded-md bg-sunken p-4 text-pretty">
          En la demostración no se pueden invitar ni cambiar cuentas. En tu propio espacio, sí.
        </p>
      )}
      <Loaded query={users}>
        {(all) => (
          <DataTable
            label="Personas del espacio"
            rows={all}
            columns={columns}
            rowKey={(user) => user.id}
            initial={{ key: "name", down: false }}
          />
        )}
      </Loaded>
      {isInviting && <PersonDialog onClose={() => setInviting(false)} onInvited={setInvited} />}
      {editing && <PersonDialog user={editing} onClose={() => setEditing(null)} onInvited={setInvited} />}
      {invited && <InvitedDialog invited={invited} onClose={() => setInvited(null)} />}
    </Section>
  );
}

function stateOf(user: UserOut): { text: string; tone?: "warning" | "outline" } {
  if (!user.is_active) return { text: "Desactivada", tone: "outline" };
  if (user.is_pending) return { text: "Invitación sin aceptar", tone: "warning" };
  return { text: "Activa" };
}

function PersonMenu({
  user,
  onEdit,
  onInvited,
}: {
  user: UserOut;
  onEdit: () => void;
  onInvited: (invited: InvitedOut) => void;
}) {
  const path = { user_id: user.id };
  const usesMicrosoft = useMicrosoft();
  const link = useAction(() => api.post("/users/{user_id}/invitation", { path }), { onDone: onInvited });
  const activate = useAction(
    (is_active: boolean) => api.patch("/users/{user_id}", { path, body: { is_active } }),
    {
      done: (saved) =>
        saved.is_active ? `${user.name} vuelve a tener acceso` : `${user.name} ya no puede entrar`,
      touches: [["users"], ["people"]],
    },
  );

  async function deactivate() {
    const isSure = await confirm({
      title: `¿Desactivar la cuenta de ${user.name}?`,
      text: "Sale de todas sus sesiones y no puede volver a entrar. Su trabajo se conserva y la cuenta se puede reactivar.",
      action: "Desactivar",
    });
    if (isSure) activate.mutate(false);
  }

  return (
    <Menu
      align="end"
      trigger={<IconButton icon={Ellipsis} label={`Opciones de ${user.name}`} hint="Opciones" />}
    >
      <MenuItem icon={Pencil} onSelect={onEdit}>
        Cambiar nombre o rol…
      </MenuItem>
      {user.is_active && (
        <MenuItem icon={KeyRound} onSelect={() => link.mutate()}>
          {user.is_pending
            ? "Nuevo enlace de invitación"
            : usesMicrosoft
              ? "Enlace para usar otra cuenta de Microsoft"
              : "Enlace para cambiar la contraseña"}
        </MenuItem>
      )}
      <MenuDivider />
      {user.is_active ? (
        <MenuItem icon={UserRoundX} danger onSelect={() => void deactivate()}>
          Desactivar…
        </MenuItem>
      ) : (
        <MenuItem icon={UserRoundCheck} onSelect={() => activate.mutate(true)}>
          Reactivar
        </MenuItem>
      )}
    </Menu>
  );
}

function PersonDialog({
  user,
  onClose,
  onInvited,
}: {
  user?: UserOut;
  onClose: () => void;
  onInvited: (invited: InvitedOut) => void;
}) {
  const usesMicrosoft = useMicrosoft();
  const save = useAction(
    (body: { name: string; role: UserRole }) =>
      api.patch("/users/{user_id}", { path: { user_id: user?.id ?? "" }, body }),
    { done: "Cuenta guardada", touches: [["users"], ["people"]] },
  );
  const invite = useAction(
    (body: { name: string; email: string; role: UserRole }) => api.post("/users", { body }),
    {
      onDone: onInvited,
      touches: [["users"], ["people"]],
    },
  );
  return (
    <FormDialog
      title={user ? `Cuenta de ${user.name}` : "Invitar a una persona"}
      submit={user ? "Guardar" : "Crear la invitación"}
      width="32rem"
      onClose={onClose}
      onSubmit={(values) => {
        const name = values.required("name");
        const role = values.choice<UserRole>("role") ?? "MEMBER";
        return user
          ? save.mutateAsync({ name, role })
          : invite.mutateAsync({ name, email: values.required("email"), role });
      }}
    >
      <TextField
        name="name"
        label="Nombre"
        required
        maxLength={120}
        autoComplete="off"
        defaultValue={user?.name}
        missing="Escribe su nombre."
        hint="Escríbelo como aparece en los planes, para que vea lo que tiene a su nombre."
      />
      {!user && (
        <TextField
          name="email"
          label="Correo"
          type="email"
          required
          autoComplete="off"
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
          missing="Escribe su correo."
          hint={`${usesMicrosoft ? "Para reconocerle en la lista." : "Será su usuario."} No se le envía nada: el enlace se lo das tú.`}
        />
      )}
      <RadioField name="role" label="Rol" defaultValue={user?.role ?? "MEMBER"} options={ROLES} />
      {usesMicrosoft && (
        <p className="text-pretty text-ink-2 text-sm">
          Si en Entra ID tiene asignado un rol de esta aplicación, vale aquel: se aplica cada vez que entra.
        </p>
      )}
    </FormDialog>
  );
}

function InvitedDialog({ invited, onClose }: { invited: InvitedOut; onClose: () => void }) {
  const { user, token, expires_at } = invited;
  const usesMicrosoft = useMicrosoft();
  const first = user.name.split(" ")[0];
  const other = usesMicrosoft ? "Otra cuenta de Microsoft" : "Contraseña nueva";
  const what = usesMicrosoft ? "entra con su cuenta de Microsoft" : "elige su contraseña";
  return (
    <Dialog
      title={`${user.is_pending ? "Invitación" : other} para ${first}`}
      description={`Envíale este enlace por donde habléis. Al abrirlo ${what}. Sirve hasta el${NBSP}${shortDate(localDate(expires_at))}.`}
      width="34rem"
      onClose={onClose}
      footer={<DoneButton />}
    >
      <CopyField label="Enlace" text={publicUrl(`/invitation/${token}`)} />
      <p className="mt-3 text-pretty text-ink-2">
        Guárdalo ahora: por seguridad no se vuelve a enseñar. Si se pierde, crea otro desde el menú de la
        persona.
      </p>
    </Dialog>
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
