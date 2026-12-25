import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router";
import { ApiError, api } from "@/api/client";
import { q, useAction } from "@/api/queries";
import type { AppConfigOut } from "@/api/schema";
import { isNative, serverUrl, setServerUrl } from "@/lib/platform";
import { useEnter } from "@/session";
import { Button } from "@/ui/button";
import { Form, PasswordField, TextField } from "@/ui/form";
import { BrandMark } from "@/ui/icons";
import { Failure } from "@/ui/page";

const kind = { client: isNative ? "native" : "web" } as const;
const PASSWORD_HINT = "Al menos 10 caracteres. Una frase corta funciona bien.";

function Frame({
  title,
  intro,
  footer,
  children,
}: {
  title: string;
  intro?: ReactNode;
  footer?: ReactNode;
  children: ReactNode;
}) {
  useEffect(() => {
    document.title = `${title} · Atalaya`;
  }, [title]);
  return (
    <div className="grid min-h-dvh bg-surface lg:grid-cols-[minmax(26rem,1fr)_minmax(0,1.15fr)]">
      <main className="mx-auto flex w-full max-w-md flex-col justify-center px-6 py-10 lg:px-10">
        <div className="mb-10 flex items-center gap-2.5">
          <BrandMark size={28} />
          <span className="font-[660] text-xl [font-stretch:118%]">Atalaya</span>
        </div>
        <h1 className="text-xl">{title}</h1>
        {intro && <div className="mt-1.5 text-ink-2">{intro}</div>}
        <div className="mt-6">{children}</div>
        {footer}
      </main>
      <Tower />
    </div>
  );
}

/** El logotipo a gran escala: la torre desde la que se ve venir lo que falta. */
function Tower() {
  return (
    <div aria-hidden="true" className="relative hidden overflow-clip bg-[#0d5c75] lg:block dark:bg-[#0b2f3c]">
      <svg viewBox="0 0 600 800" preserveAspectRatio="xMidYMax slice" className="absolute inset-0 size-full">
        <title>Atalaya</title>
        <circle cx="300" cy="196" r="58" fill="#fbb315" />
        <g fill="#fff">
          <rect x="205" y="300" width="190" height="86" rx="43" opacity=".96" />
          <rect x="138" y="416" width="324" height="86" rx="43" opacity=".72" />
          <rect x="71" y="532" width="458" height="86" rx="43" opacity=".48" />
          <rect x="4" y="648" width="592" height="86" rx="43" opacity=".28" />
          <rect x="-63" y="764" width="726" height="86" rx="43" opacity=".14" />
        </g>
      </svg>
    </div>
  );
}

/** Puerta de entrada: primera cuenta, acceso o demostración, según cómo esté el servidor. */
export function Entry() {
  const [hasServer, setHasServer] = useState(!isNative || Boolean(serverUrl()));
  const config = useQuery({ ...q.config(), enabled: hasServer });
  if (!hasServer) return <Server onDone={() => setHasServer(true)} />;
  const footer = isNative && (
    <p className="mt-8 text-ink-2 text-sm">
      Servidor: {serverUrl().replace(/^https?:\/\//, "")}{" "}
      <button type="button" className="text-accent underline" onClick={() => setHasServer(false)}>
        Cambiar
      </button>
    </p>
  );
  if (config.data) {
    const Screen = config.data.needs_setup ? Setup : Login;
    return <Screen config={config.data} footer={footer} />;
  }
  if (config.isError) {
    return (
      <Frame title="No se puede conectar" footer={footer}>
        <Failure error={config.error} retry={() => void config.refetch()} />
      </Frame>
    );
  }
  return <div aria-busy="true" />;
}

interface ScreenProps {
  config: AppConfigOut;
  footer: ReactNode;
}

function Server({ onDone }: { onDone: () => void }) {
  const client = useQueryClient();
  return (
    <Frame title="¿Dónde está tu Atalaya?" intro="Escribe la dirección del servidor de tu organización.">
      <Form
        className="grid gap-4"
        onSubmit={async (values) => {
          const typed = values.required("server");
          const previous = serverUrl();
          setServerUrl(/^https?:\/\//.test(typed) ? typed : `https://${typed}`);
          try {
            client.setQueryData(q.config().queryKey, await api.get("/config"));
          } catch (error) {
            setServerUrl(previous);
            // Contesta algo que no es esta aplicación: el error del servidor no ayudaría.
            throw error instanceof ApiError && error.isOffline
              ? error
              : new ApiError("En esa dirección no hay un servidor de Atalaya.", 404, "not_found");
          }
          onDone();
        }}
      >
        <TextField
          name="server"
          label="Dirección del servidor"
          type="url"
          inputMode="url"
          autoCapitalize="none"
          placeholder="https://proyectos.empresa.com"
          defaultValue={serverUrl()}
          required
          missing="Escribe la dirección del servidor."
        />
        <Button type="submit" variant="primary">
          Conectar
        </Button>
      </Form>
    </Frame>
  );
}

function Login({ config, footer }: ScreenProps) {
  const enter = useEnter();
  const demo = useAction(() => api.post("/auth/demo", { body: kind }), { onDone: enter });
  return (
    <Frame title="Entrar" footer={footer}>
      <Form
        className="grid gap-4"
        onSubmit={async (values) =>
          enter(
            await api.post("/auth/login", {
              body: {
                ...kind,
                email: values.required("email"),
                password: String(values.data.get("password")),
              },
            }),
          )
        }
      >
        <TextField
          name="email"
          label="Correo"
          type="email"
          autoComplete="username"
          spellCheck={false}
          enterKeyHint="next"
          required
          missing="Escribe tu correo."
        />
        <PasswordField
          name="password"
          label="Contraseña"
          autoComplete="current-password"
          enterKeyHint="go"
          missing="Escribe tu contraseña."
        />
        <Button type="submit" variant="primary" className="mt-1">
          Entrar
        </Button>
      </Form>
      <p className="mt-4 text-ink-2 text-sm">
        ¿Has olvidado la contraseña? Pide a quien administra tu espacio que te envíe una invitación nueva.
      </p>
      {config.demo_enabled && <Demo busy={demo.isPending} open={() => demo.mutate()} />}
    </Frame>
  );
}

function Demo({ busy, open }: { busy: boolean; open: () => void }) {
  return (
    <section className="mt-8 border-line border-t pt-6">
      <h2 className="text-md">Verlo funcionando</h2>
      <p className="mt-1 text-ink-2">
        Siete proyectos inventados con meses de historia. Puedes tocar lo que quieras: nadie más lo ve.
      </p>
      <Button className="mt-3" icon={ArrowRight} busy={busy} onClick={open}>
        {busy ? "Preparando los datos…" : "Abrir la demostración"}
      </Button>
    </section>
  );
}

function Setup({ config, footer }: ScreenProps) {
  const enter = useEnter();
  const demo = useAction(() => api.post("/auth/demo", { body: kind }), { onDone: enter });
  return (
    <Frame
      title="Crear tu espacio de trabajo"
      intro="Esta primera cuenta será la que administre el espacio."
      footer={footer}
    >
      <Form
        className="grid gap-4"
        onSubmit={async (values) =>
          enter(
            await api.post("/auth/setup", {
              body: {
                ...kind,
                workspace: values.required("workspace"),
                name: values.required("name"),
                email: values.required("email"),
                password: String(values.data.get("password")),
                setup_code: values.text("setup_code") ?? "",
              },
            }),
          )
        }
      >
        {config.needs_setup_code && (
          <TextField
            name="setup_code"
            label="Código de instalación"
            hint="Está en el registro del servidor, escrito al arrancar."
            autoCapitalize="none"
            spellCheck={false}
            required
            missing="Copia el código que ha escrito el servidor al arrancar."
          />
        )}
        <TextField
          name="workspace"
          label="Nombre de la organización o del equipo"
          autoComplete="organization"
          required
          missing="Escribe el nombre del equipo."
        />
        <TextField name="name" label="Tu nombre" autoComplete="name" required missing="Escribe tu nombre." />
        <TextField
          name="email"
          label="Correo"
          type="email"
          autoComplete="username"
          spellCheck={false}
          required
          missing="Escribe tu correo."
        />
        <PasswordField
          name="password"
          label="Contraseña"
          autoComplete="new-password"
          minLength={10}
          hint={PASSWORD_HINT}
          missing="Elige una contraseña."
        />
        <Button type="submit" variant="primary" className="mt-1">
          Crear el espacio
        </Button>
      </Form>
      {config.demo_enabled && <Demo busy={demo.isPending} open={() => demo.mutate()} />}
    </Frame>
  );
}

export function Invitation() {
  const { token = "" } = useParams();
  const enter = useEnter();
  const navigate = useNavigate();
  const invitation = useQuery({
    queryKey: ["invitation", token],
    queryFn: () => api.get("/auth/invitations/{token}", { path: { token } }),
    retry: false,
  });
  if (invitation.isError) {
    return (
      <Frame title="Esta invitación no sirve">
        <Failure error={invitation.error} />
        <Button className="mt-4" onClick={() => void navigate("/")}>
          Ir a la entrada
        </Button>
      </Frame>
    );
  }
  if (!invitation.data) return <div aria-busy="true" />;
  const { name, email, workspace } = invitation.data;
  return (
    <Frame
      title={`Hola, ${name.split(" ")[0]}`}
      intro={
        <>
          Te han invitado a <strong className="font-[600] text-ink">{workspace}</strong>. Elige una contraseña
          para entrar.
        </>
      }
    >
      <Form
        className="grid gap-4"
        onSubmit={async (values) => {
          const body = { ...kind, token, password: String(values.data.get("password")) };
          await enter(await api.post("/auth/invitations/accept", { body }));
          await navigate("/", { replace: true });
        }}
      >
        <TextField name="email" label="Correo" type="email" autoComplete="username" value={email} readOnly />
        <PasswordField
          name="password"
          label="Contraseña nueva"
          autoComplete="new-password"
          minLength={10}
          hint={PASSWORD_HINT}
          missing="Elige una contraseña."
        />
        <Button type="submit" variant="primary">
          Entrar
        </Button>
      </Form>
    </Frame>
  );
}
