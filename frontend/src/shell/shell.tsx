import { useQuery } from "@tanstack/react-query";
import { EllipsisVertical, LogOut, MessagesSquare, Monitor, Moon, Plus, Search, Sun } from "lucide-react";
import { lazy, type ReactNode, Suspense, useEffect, useState } from "react";
import { NavLink, Outlet, ScrollRestoration, useLocation, useNavigate, useNavigation } from "react-router";
import { isReachable } from "@/api/client";
import { q } from "@/api/queries";
import type { HealthStatus } from "@/api/schema";
import { APP_NAME } from "@/lib/brand";
import { cx } from "@/lib/cx";
import { HEALTH, HEALTH_ORDER } from "@/lib/labels";
import { isApple, showBadge } from "@/lib/platform";
import { setTheme, type Theme, useTheme } from "@/lib/theme";
import { leave, useMe } from "@/session";
import { ConfirmHost, confirm } from "@/ui/dialog";
import { BrandMark, StatusIcon } from "@/ui/icons";
import { Menu, MenuChoice, MenuChoices, MenuDivider, MenuItem } from "@/ui/menu";
import { Avatar } from "@/ui/status";
import { Tip } from "@/ui/tip";
import { Toaster } from "@/ui/toast";
import { More } from "./more";
import { Palette } from "./palette";
import { FOLLOW, HOME, type Place, SETTINGS } from "./places";
import { assistantOpen, paletteOpen, toggleAssistant } from "./ui";

const Assistant = lazy(() => import("@/assistant/panel"));
const MOD = isApple ? "⌘" : "Ctrl";

export function Shell() {
  const isAssistantOpen = assistantOpen.use();
  const { pathname } = useLocation();
  useShortcuts();
  usePhoneAssistant(isAssistantOpen);
  // En su propia pantalla el copiloto ya ocupa todo: el panel sobraría.
  const showsPanel = isAssistantOpen && !pathname.startsWith("/assistant");
  return (
    <>
      <a
        href="#content"
        className="-translate-y-20 fixed start-3 top-3 z-50 rounded-md bg-accent px-3 py-2 text-on-accent focus:translate-y-0"
      >
        Ir al contenido
      </a>
      <Progress />
      <div className="min-h-dvh bg-page sm:grid sm:grid-cols-[4rem_minmax(0,1fr)] lg:grid-cols-[14.5rem_minmax(0,1fr)_auto]">
        <Sidebar />
        <div className="min-w-0 border-line bg-surface sm:border-s">
          {/* En un teléfono con muesca, la página pasa por debajo de la hora y la batería. */}
          <header className="sticky top-0 z-20 bg-surface pt-[env(safe-area-inset-top)]">
            <Offline />
          </header>
          <Banner />
          <main
            id="content"
            tabIndex={-1}
            className="mx-auto min-h-dvh max-w-[92rem] px-4 pt-5 pb-28 outline-none sm:px-6 sm:pt-7 sm:pb-16 xl:px-9"
          >
            <Outlet />
          </main>
        </div>
        {/* El hueco es del armazón: si llegara con el copiloto, la página se estrecharía de golpe. */}
        {showsPanel && (
          <aside
            aria-label="Copiloto"
            className="fixed inset-y-0 end-0 z-30 flex w-[25rem] max-w-full flex-col border-line border-s bg-surface shadow-lg max-sm:hidden xl:sticky xl:top-0 xl:z-auto xl:h-dvh xl:shadow-none"
          >
            <Suspense>
              <Assistant />
            </Suspense>
          </aside>
        )}
      </div>
      <BottomNav />
      <Palette />
      <Toaster isAside={showsPanel} />
      <ConfirmHost />
      <Announcer />
      <ScrollRestoration />
    </>
  );
}

/** En el teléfono no cabe al lado: el copiloto es otra pantalla. */
function usePhoneAssistant(isOpen: boolean) {
  const navigate = useNavigate();
  useEffect(() => {
    if (!isOpen || !matchMedia("(width < 40rem)").matches) return;
    assistantOpen.set(false);
    navigate("/assistant");
  }, [isOpen, navigate]);
}

function useShortcuts() {
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (!(event.metaKey || event.ctrlKey) || event.altKey || event.shiftKey) return;
      if (event.key === "k") paletteOpen.set(true);
      else if (event.key === "j") toggleAssistant();
      else return;
      event.preventDefault();
    }
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, []);
}

/** Línea fina arriba mientras llega una pantalla que todavía no se había descargado. */
function Progress() {
  const isBusy = useNavigation().state !== "idle";
  const [isVisible, setVisible] = useState(false);
  useEffect(() => {
    if (!isBusy) return setVisible(false);
    const timer = setTimeout(() => setVisible(true), 150);
    return () => clearTimeout(timer);
  }, [isBusy]);
  if (!isVisible) return null;
  return <div className="fixed inset-x-0 top-0 z-50 h-0.5 bg-accent motion-safe:animate-pulse" />;
}

/** Quien usa un lector de pantalla oye el nombre de la pantalla a la que ha llegado. */
function Announcer() {
  const { pathname } = useLocation();
  const [text, setText] = useState("");
  // biome-ignore lint/correctness/useExhaustiveDependencies: se anuncia al cambiar de pantalla
  useEffect(() => {
    const timer = setTimeout(() => setText(document.title), 400);
    return () => clearTimeout(timer);
  }, [pathname]);
  return (
    <p aria-live="polite" className="sr-only">
      {text}
    </p>
  );
}

function useCounts(): Record<string, number> {
  const unread = useQuery(q.unread());
  const alerts = useQuery(q.alerts());
  return { "/inbox": unread.data?.priority ?? 0, "/alerts": alerts.data?.length ?? 0 };
}

function Sidebar() {
  const counts = useCounts();
  const unread = counts["/inbox"] ?? 0;
  useEffect(() => showBadge(unread), [unread]);
  return (
    <aside aria-label="Menú" className="sticky top-0 hidden h-dvh flex-col bg-page sm:flex">
      <div className="flex items-center gap-2.5 px-4.5 pt-5 pb-3 max-lg:justify-center max-lg:px-0">
        <BrandMark size={24} />
        <span className="font-[660] text-lg [font-stretch:118%] max-lg:hidden">{APP_NAME}</span>
      </div>
      <div className="grid gap-1 px-3 pb-3 max-lg:justify-items-center max-lg:px-2">
        <SideButton
          icon={<Search size={17} strokeWidth={1.75} />}
          label="Buscar"
          keys={`${MOD} K`}
          onClick={() => paletteOpen.set(true)}
        />
        <AssistantButton />
      </div>
      <nav
        aria-label="Principal"
        className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-3 pb-4 max-lg:px-2 [scrollbar-width:thin]"
      >
        <Places items={HOME} counts={counts} />
        <Projects />
        <h2 className="mt-5 mb-1 px-2.5 font-normal text-ink-2 text-sm [font-stretch:100%] max-lg:sr-only">
          Seguimiento
        </h2>
        <hr className="mx-2 my-3 border-line-2 lg:hidden" />
        <Places items={FOLLOW} counts={counts} />
      </nav>
      <Account />
    </aside>
  );
}

function SideButton({
  icon,
  label,
  keys,
  onClick,
  isOn,
}: {
  icon: ReactNode;
  label: string;
  keys: string;
  onClick: () => void;
  isOn?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={isOn}
      className="flex min-h-control w-full items-center gap-2.5 rounded-md border border-line-2 bg-surface px-2.5 text-start hover:bg-[color-mix(in_oklab,var(--surface)_95%,var(--ink))] aria-pressed:border-accent aria-pressed:bg-accent-soft max-lg:size-10 max-lg:justify-center max-lg:px-0"
    >
      {icon}
      <span className="flex-1 max-lg:sr-only">{label}</span>
      <span
        aria-hidden="true"
        className="text-ink-2 text-xs [font-stretch:92%] max-lg:hidden pointer-coarse:hidden"
      >
        {keys}
      </span>
    </button>
  );
}

function AssistantButton() {
  const isOpen = assistantOpen.use();
  return (
    <SideButton
      icon={<MessagesSquare size={17} strokeWidth={1.75} />}
      label="Copiloto"
      keys={`${MOD} J`}
      isOn={isOpen}
      onClick={toggleAssistant}
    />
  );
}

const LINK =
  "flex min-h-[max(2rem,calc(var(--control)-.125rem))] items-center gap-2.5 rounded-md px-2.5 hover:bg-hover aria-[current=page]:bg-[color-mix(in_oklab,var(--ink)_9%,transparent)] aria-[current=page]:font-[600] max-lg:size-10 max-lg:justify-center max-lg:px-0";

function Places({ items, counts }: { items: readonly Place[]; counts: Record<string, number> }) {
  return (
    <ul className="grid gap-px max-lg:justify-items-center">
      {items.map(({ to, label, icon: Icon, end }) => {
        const count = counts[to] ?? 0;
        return (
          <li key={to} className="lg:w-full">
            <NavLink to={to} end={end ?? false} className={cx(LINK, "relative")}>
              <Icon size={17} strokeWidth={1.75} aria-hidden="true" className="shrink-0 text-ink-2" />
              <span className="flex-1 max-lg:sr-only">{label}</span>
              {count > 0 && (
                <span className="tnum whitespace-nowrap rounded-full bg-[color-mix(in_oklab,var(--ink)_10%,transparent)] px-1.5 text-xs max-lg:absolute max-lg:-end-0.5 max-lg:-top-0.5 max-lg:bg-accent max-lg:text-on-accent">
                  {count > 99 ? "99+" : count}
                  <span className="sr-only"> pendientes</span>
                </span>
              )}
            </NavLink>
          </li>
        );
      })}
    </ul>
  );
}

const rank = (status: HealthStatus) => HEALTH_ORDER.indexOf(status);

function Projects() {
  const me = useMe();
  const portfolio = useQuery(q.portfolio());
  const projects = [...(portfolio.data?.projects ?? [])]
    .filter((item) => item.status !== "CLOSED")
    .sort((a, b) => rank(a.health) - rank(b.health) || a.name.localeCompare(b.name, "es"))
    .slice(0, 9);
  // Se guarda el sitio de unos cuantos: si no, todo lo que va debajo salta cuando llegan.
  const holes = portfolio.isLoading ? 6 : 0;
  if (!projects.length && !holes && !me.can_write) return null;
  return (
    <>
      <div className="mt-5 mb-1 flex items-center justify-between ps-2.5 max-lg:hidden">
        <h2 className="font-normal text-ink-2 text-sm [font-stretch:100%]">Proyectos</h2>
        {me.can_write && (
          <Tip text="Nuevo proyecto">
            <NavLink
              to="/?new=blank"
              aria-label="Nuevo proyecto"
              className="grid size-7 place-items-center rounded-md hover:bg-hover"
            >
              <Plus size={16} strokeWidth={1.75} aria-hidden="true" />
            </NavLink>
          </Tip>
        )}
      </div>
      <hr className="mx-2 my-3 border-line-2 lg:hidden" />
      <ul className="grid gap-px max-lg:justify-items-center">
        {projects.map((project) => (
          <li key={project.id} className="min-w-0 lg:w-full">
            <NavLink to={`/projects/${project.id}`} className={LINK}>
              <StatusIcon status={project.health} size={15} label={HEALTH[project.health]} />
              <span className="min-w-0 flex-1 truncate max-lg:sr-only">{project.name}</span>
            </NavLink>
          </li>
        ))}
        {Array.from({ length: holes }, (_, index) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: huecos idénticos y sin estado
          <li key={index} aria-hidden="true" className={cx(LINK, "hover:bg-transparent")}>
            <span className="bone size-3.75 rounded-full" />
            <span className="bone h-3 w-32 max-lg:hidden" />
          </li>
        ))}
      </ul>
    </>
  );
}

const THEMES: readonly { value: Theme; label: string; icon: ReactNode }[] = [
  { value: "system", label: "Como el sistema", icon: <Monitor size={16} strokeWidth={1.75} /> },
  { value: "light", label: "Claro", icon: <Sun size={16} strokeWidth={1.75} /> },
  { value: "dark", label: "Oscuro", icon: <Moon size={16} strokeWidth={1.75} /> },
];

export async function signOut() {
  if (
    await confirm({
      title: "¿Cerrar la sesión?",
      text: "También se borra lo guardado en este dispositivo para leer sin conexión.",
      action: "Cerrar sesión",
      isSafe: true,
    })
  ) {
    await leave();
  }
}

export function AccountMenu({ trigger }: { trigger: Parameters<typeof Menu>[0]["trigger"] }) {
  const theme = useTheme();
  return (
    <Menu trigger={trigger} align="up">
      <MenuItem icon={SETTINGS.icon} to={SETTINGS.to}>
        {SETTINGS.label}
      </MenuItem>
      <MenuDivider />
      <MenuChoices label="Tema">
        {THEMES.map((item) => (
          <MenuChoice key={item.value} checked={item.value === theme} onSelect={() => setTheme(item.value)}>
            {item.label}
          </MenuChoice>
        ))}
      </MenuChoices>
      <MenuDivider />
      <MenuItem icon={LogOut} onSelect={() => void signOut()}>
        Cerrar sesión
      </MenuItem>
    </Menu>
  );
}

function Account() {
  const me = useMe();
  return (
    <div className="border-line border-t p-3 max-lg:px-2">
      <AccountMenu
        trigger={
          <button
            type="button"
            className="flex w-full items-center gap-2.5 rounded-md px-1.5 py-1.5 text-start hover:bg-hover aria-expanded:bg-hover max-lg:justify-center"
          >
            <Avatar name={me.name} size={28} />
            <span className="min-w-0 flex-1 max-lg:sr-only">
              <span className="block truncate font-[560]">{me.name}</span>
              <span className="block truncate text-ink-2 text-sm">{me.workspace.name}</span>
            </span>
            <EllipsisVertical size={16} aria-hidden="true" className="text-ink-2 max-lg:hidden" />
          </button>
        }
      />
    </div>
  );
}

/** Sin conexión se puede leer lo último que se vio. Se dice, para que nadie lo tome por actual. */
function Offline() {
  const isOnline = isReachable.use();
  return (
    <div role="status">
      {!isOnline && (
        <p className="border-line border-b bg-warning-soft px-4 py-1.5 text-pretty text-sm sm:px-6 xl:px-9">
          <strong className="font-[620]">Sin conexión.</strong> Ves lo último que se guardó en este
          dispositivo. Hasta que vuelva no se pueden hacer cambios.
        </p>
      )}
    </div>
  );
}

function Banner() {
  const me = useMe();
  if (!me.workspace.is_demo) return null;
  return (
    <section
      aria-label="Demostración"
      className="flex flex-wrap items-center gap-x-2 border-line border-b bg-sunken px-4 py-1.5 text-sm sm:px-6 xl:px-9"
    >
      <strong className="font-[620]">Demostración</strong>
      <span className="text-ink-2">
        Datos inventados<span className="max-sm:hidden">: puedes tocarlo todo</span>. Has entrado como{" "}
        {me.name}.
      </span>
      <button type="button" className="ms-auto text-accent underline" onClick={() => void signOut()}>
        Salir
      </button>
    </section>
  );
}

/** Con el teléfono en la mano, lo de todos los días queda al alcance del pulgar. */
function BottomNav() {
  const counts = useCounts();
  const [isMoreOpen, setMoreOpen] = useState(false);
  const link =
    "relative flex min-h-14 flex-1 flex-col items-center justify-center gap-0.5 text-ink-2 text-xs aria-[current=page]:font-[620] aria-[current=page]:text-accent";
  return (
    <>
      <nav
        aria-label="Principal"
        className="fixed inset-x-0 bottom-0 z-30 flex border-line border-t bg-surface pb-[env(safe-area-inset-bottom)] sm:hidden"
      >
        {[...HOME, { to: "/assistant", label: "Copiloto", icon: MessagesSquare, end: false } as Place].map(
          ({ to, label, icon: Icon, end }) => (
            <NavLink key={to} to={to} end={end ?? false} className={link}>
              <Icon size={21} strokeWidth={1.75} aria-hidden="true" />
              {label}
              {(counts[to] ?? 0) > 0 && (
                <span className="tnum absolute start-1/2 top-1 ms-1.5 whitespace-nowrap rounded-full bg-accent px-1.5 text-on-accent">
                  {counts[to]}
                </span>
              )}
            </NavLink>
          ),
        )}
        <button type="button" className={link} onClick={() => setMoreOpen(true)}>
          <EllipsisVertical size={21} strokeWidth={1.75} aria-hidden="true" />
          Más
        </button>
      </nav>
      {isMoreOpen && <More counts={counts} onClose={() => setMoreOpen(false)} />}
    </>
  );
}
