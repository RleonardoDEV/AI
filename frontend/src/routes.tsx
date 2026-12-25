import { type RouteObject, useRouteError } from "react-router";
import { Entry, Invitation } from "@/pages/entry";
import { SessionGate } from "@/session";
import { Shell } from "@/shell/shell";
import { ButtonLink } from "@/ui/button";
import { Empty, Failure, PageHeader } from "@/ui/page";

function Root() {
  return (
    <SessionGate entry={<Entry />}>
      <Shell />
    </SessionGate>
  );
}

function Missing() {
  return (
    <>
      <PageHeader title="Esta página no existe" />
      <Empty
        title="Puede que se haya movido o borrado"
        action={<ButtonLink to="/">Ir a la cartera</ButtonLink>}
      >
        Comprueba la dirección o vuelve al principio.
      </Empty>
    </>
  );
}

/** Un fallo de programación en una pantalla no se lleva por delante el resto. */
function Crash() {
  const error = useRouteError();
  console.error(error);
  return (
    <div className="mx-auto max-w-lg pt-10">
      <Failure error={error} retry={() => location.reload()} />
    </div>
  );
}

/** Fuera del marco de la aplicación no hay otro `<main>`. */
function Fatal() {
  return (
    <main className="p-6 pt-14">
      <Crash />
    </main>
  );
}

export const routes: RouteObject[] = [
  { path: "/invitation/:token", Component: Invitation, ErrorBoundary: Fatal },
  {
    path: "/",
    Component: Root,
    ErrorBoundary: Fatal,
    HydrateFallback: () => null,
    children: [
      {
        ErrorBoundary: Crash,
        children: [
          { index: true, lazy: () => import("@/pages/portfolio") },
          {
            path: "projects/:id",
            lazy: () => import("@/pages/project/layout"),
            children: [
              {
                ErrorBoundary: Crash,
                children: [
                  { index: true, lazy: () => import("@/pages/project/overview") },
                  { path: "plan", lazy: () => import("@/pages/project/plan") },
                  { path: "register", lazy: () => import("@/pages/project/register") },
                  { path: "team", lazy: () => import("@/pages/project/team") },
                  { path: "finance", lazy: () => import("@/pages/project/finance") },
                  { path: "forecast", lazy: () => import("@/pages/project/forecast") },
                  { path: "documents", lazy: () => import("@/pages/project/documents") },
                ],
              },
            ],
          },
          { path: "dashboards", lazy: () => import("@/pages/dashboards") },
          { path: "dashboards/:id", lazy: () => import("@/pages/dashboards/dashboard") },
          { path: "kpis", lazy: () => import("@/pages/kpis") },
          { path: "reports", lazy: () => import("@/pages/reports") },
          { path: "reports/:id", lazy: () => import("@/pages/reports/report") },
          { path: "assistant", lazy: () => import("@/pages/assistant") },
          { path: "work", lazy: () => import("@/pages/work") },
          { path: "inbox", lazy: () => import("@/pages/inbox") },
          { path: "alerts", lazy: () => import("@/pages/alerts") },
          { path: "goals", lazy: () => import("@/pages/goals/index") },
          { path: "goals/:id", lazy: () => import("@/pages/goals/goal") },
          { path: "routines", lazy: () => import("@/pages/routines/index") },
          {
            path: "settings",
            lazy: () => import("@/pages/settings/layout"),
            children: [
              {
                ErrorBoundary: Crash,
                children: [
                  { index: true, lazy: () => import("@/pages/settings/account") },
                  { path: "workspace", lazy: () => import("@/pages/settings/workspace") },
                  { path: "people", lazy: () => import("@/pages/settings/people") },
                  { path: "connect", lazy: () => import("@/pages/settings/connect") },
                  { path: "links", lazy: () => import("@/pages/settings/links") },
                  { path: "activity", lazy: () => import("@/pages/settings/activity") },
                ],
              },
            ],
          },
          { path: "*", Component: Missing },
        ],
      },
    ],
  },
];
