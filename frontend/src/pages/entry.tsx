import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router";
import { ApiError, api } from "@/api/client";
import { q } from "@/api/queries";
import type { AppConfigOut } from "@/api/schema";
import { APP_NAME } from "@/lib/brand";
import { isNative, needsHttps, publicUrl, serverUrl, setServerUrl, withScheme } from "@/lib/platform";
import { goToMicrosoft, signInProblem } from "@/lib/signin";
import { useEnter, useMicrosoft } from "@/session";
import { Button } from "@/ui/button";
import { Form, PasswordField, TextField } from "@/ui/form";
import { BrandMark, MicrosoftMark, Spinner } from "@/ui/icons";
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
    document.title = `${title} · ${APP_NAME}`;
  }, [title]);
  return (
    <div className="grid min-h-dvh bg-surface lg:grid-cols-[minmax(26rem,1fr)_minmax(0,1.15fr)]">
      <main className="mx-auto flex w-full max-w-md flex-col justify-center px-6 py-10 lg:px-10">
        <div className="mb-10 flex items-center gap-2.5">
          <BrandMark size={28} />
          <span className="font-[660] text-xl [font-stretch:118%]">{APP_NAME}</span>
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
        <title>{APP_NAME}</title>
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
  const [hasCode, setHasCode] = useState(false);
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
    const { auth, needs_setup } = config.data;
    if (hasCode) return <Code footer={footer} onBack={() => setHasCode(false)} />;
    const Screen =
      auth === "entra"
        ? isNative
          ? FromBrowser
          : needs_setup
            ? MicrosoftSetup
            : MicrosoftLogin
        : needs_setup
          ? Setup
          : Login;
    return <Screen config={config.data} footer={footer} onCode={() => setHasCode(true)} />;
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
  onCode: () => void;
}

function Server({ onDone }: { onDone: () => void }) {
  const client = useQueryClient();
  return (
    <Frame
      title={`¿Dónde está tu ${APP_NAME}?`}
      intro="Escribe la dirección del servidor de tu organización."
    >
      <Form
        className="grid gap-4"
        onSubmit={async (values) => {
          const address = withScheme(values.required("server"));
          const previous = serverUrl();
          setServerUrl(address);
          try {
            // Una dirección que no lleva a ninguna parte puede tardar minutos en darse por perdida.
            const signal = AbortSignal.timeout(15_000);
            client.setQueryData(q.config().queryKey, await api.get("/config", { signal }));
          } catch (error) {
            setServerUrl(previous);
            if (error instanceof ApiError && error.isOffline) {
              const reason = needsHttps(address);
              throw reason ? new ApiError(reason, 0, "insecure") : error;
            }
            // Contesta algo que no es esta aplicación: el error del servidor no ayudaría.
            throw new ApiError(`En esa dirección no hay un servidor de ${APP_NAME}.`, 404, "not_found");
          }
          onDone();
        }}
      >
        <TextField
          name="server"
          label="Dirección del servidor"
          // No es de tipo «url»: el navegador daría por mala una dirección sin su principio.
          inputMode="url"
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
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

function Login({ config, footer, onCode }: ScreenProps) {
  const enter = useEnter();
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
      <CodeHint onCode={onCode} />
      {config.demo_enabled && <Demo />}
    </Frame>
  );
}

function CodeHint({ onCode }: { onCode: () => void }) {
  return (
    <p className="mt-2 text-ink-2 text-sm">
      ¿Ya has entrado en otro dispositivo?{" "}
      <button type="button" className="text-accent underline" onClick={onCode}>
        Entra con un código
      </button>
    </p>
  );
}

/** Entrar con el código que da otro dispositivo en el que la sesión ya está abierta. */
function Code({ footer, onBack }: { footer: ReactNode; onBack: () => void }) {
  return (
    <Frame
      title="Entrar con un código"
      intro="En el dispositivo donde ya has entrado, abre Ajustes y pulsa «Entrar en otro dispositivo»."
      footer={footer}
    >
      <CodeForm isFirst>
        <Button onClick={onBack}>Volver</Button>
      </CodeForm>
    </Frame>
  );
}

function CodeForm({ isFirst = false, children }: { isFirst?: boolean; children?: ReactNode }) {
  const enter = useEnter();
  const [isBusy, setBusy] = useState(false);
  return (
    <Form
      className="grid gap-4"
      onBusy={setBusy}
      onSubmit={async (values) => {
        const body = { ...kind, code: values.required("code") };
        await enter(await api.post("/auth/device-code/redeem", { body }));
      }}
    >
      <TextField
        name="code"
        label="Código"
        // Se ha pedido entrar así y esta pantalla solo tiene un campo.
        autoFocus={isFirst}
        autoComplete="one-time-code"
        autoCapitalize="characters"
        autoCorrect="off"
        spellCheck={false}
        enterKeyHint="go"
        maxLength={40}
        required
        missing="Escribe el código."
      />
      <div className="flex gap-2">
        <Button type="submit" variant="primary" busy={isBusy} className="flex-1">
          Entrar
        </Button>
        {children}
      </div>
    </Form>
  );
}

/** Como lo pide Microsoft: su marca sin tocar y estas palabras. */
function MicrosoftForm({
  start,
  children,
}: {
  start?: (setup: SetupValues) => object;
  children?: ReactNode;
}) {
  const [isBusy, setBusy] = useState(false);
  return (
    <Form
      className="grid gap-4"
      onBusy={setBusy}
      onSubmit={(values) =>
        goToMicrosoft(
          start?.({
            workspace: values.required("workspace"),
            setup_code: values.text("setup_code") ?? "",
          }),
        )
      }
    >
      {children}
      <button
        type="submit"
        aria-busy={isBusy || undefined}
        className="inline-flex min-h-11 items-center justify-center gap-3 rounded-md border border-[#8c8c8c] bg-[#fff] px-3 font-[600] text-[#3b3b3b] hover:bg-[#f3f3f3] dark:border-[#5e5e5e] dark:bg-[#2f2f2f] dark:text-[#fff] dark:hover:bg-[#3b3b3b]"
      >
        {isBusy ? <Spinner /> : <MicrosoftMark />}
        Iniciar sesión con Microsoft
      </button>
    </Form>
  );
}

interface SetupValues {
  workspace: string;
  setup_code: string;
}

function Problem() {
  const problem = signInProblem();
  return problem && <p className="mb-5 rounded-md bg-warning-soft px-3 py-2 text-pretty">{problem}</p>;
}

function MicrosoftLogin({ config, footer, onCode }: ScreenProps) {
  return (
    <Frame title="Entrar" intro="Con tu cuenta profesional o educativa." footer={footer}>
      <Problem />
      <MicrosoftForm />
      <CodeHint onCode={onCode} />
      {config.demo_enabled && <Demo />}
    </Frame>
  );
}

function MicrosoftSetup({ config, footer }: ScreenProps) {
  return (
    <Frame
      title="Crear tu espacio de trabajo"
      intro="La cuenta con la que entres ahora, profesional o educativa, será la que administre el espacio."
      footer={footer}
    >
      <Problem />
      <MicrosoftForm start={(values) => values}>
        <SetupCode config={config} />
        <WorkspaceName />
      </MicrosoftForm>
      {config.demo_enabled && <Demo />}
    </Frame>
  );
}

/** La aplicación instalada no puede recoger la respuesta de Microsoft: la recoge el navegador. */
function FromBrowser({ config, footer }: ScreenProps) {
  return (
    <Frame
      title="Entrar"
      intro={
        <>
          Tu organización entra con Microsoft.{" "}
          <a href={publicUrl("/settings")} target="_blank" rel="noreferrer" className="text-accent underline">
            Ábrelo en el navegador
          </a>
          , entra allí y pulsa «Entrar en otro dispositivo». Te dará un código.
        </>
      }
      footer={footer}
    >
      <CodeForm />
      {config.demo_enabled && <Demo />}
    </Frame>
  );
}

function Demo() {
  const enter = useEnter();
  const [isBusy, setBusy] = useState(false);
  return (
    <section className="mt-8 border-line border-t pt-6">
      <h2 className="text-md">Verlo funcionando</h2>
      <p className="mt-1 text-ink-2">
        Siete proyectos inventados con meses de historia. Puedes tocar lo que quieras: nadie más lo ve.
      </p>
      <Form
        className="mt-3"
        onBusy={setBusy}
        onSubmit={async () => enter(await api.post("/auth/demo", { body: kind }))}
      >
        <Button type="submit" icon={ArrowRight} busy={isBusy}>
          {isBusy ? "Preparando los datos…" : "Abrir la demostración"}
        </Button>
      </Form>
    </section>
  );
}

function SetupCode({ config }: { config: AppConfigOut }) {
  return (
    config.needs_setup_code && (
      <TextField
        name="setup_code"
        label="Código de instalación"
        hint="Está en el registro del servidor, escrito al arrancar."
        autoCapitalize="none"
        spellCheck={false}
        required
        missing="Copia el código que ha escrito el servidor al arrancar."
      />
    )
  );
}

function WorkspaceName() {
  return (
    <TextField
      name="workspace"
      label="Nombre de la organización o del equipo"
      autoComplete="organization"
      maxLength={120}
      required
      missing="Escribe el nombre del equipo."
    />
  );
}

function Setup({ config, footer }: ScreenProps) {
  const enter = useEnter();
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
        <SetupCode config={config} />
        <WorkspaceName />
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
      {config.demo_enabled && <Demo />}
    </Frame>
  );
}

export function Invitation() {
  const { token = "" } = useParams();
  const enter = useEnter();
  const usesMicrosoft = useMicrosoft();
  const config = useQuery(q.config());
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
  if (!invitation.data || config.isPending) return <div aria-busy="true" />;
  const { name, email, workspace } = invitation.data;
  if (usesMicrosoft) {
    return (
      <Frame
        title={`Hola, ${name.split(" ")[0]}`}
        intro={
          <>
            Te han invitado a <strong className="font-[600] text-ink">{workspace}</strong>. Entra con tu
            cuenta profesional o educativa para aceptar.
          </>
        }
      >
        <MicrosoftForm start={() => ({ invitation: token })} />
      </Frame>
    );
  }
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
