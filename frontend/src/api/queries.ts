// Todas las consultas en un sitio: su clave, su ruta y lo que hay que volver a pedir cuando
// algo cambia. Las claves van de lo general a lo concreto para poder invalidar por partes.
import {
  type QueryClient,
  type QueryKey,
  queryOptions,
  type UseMutationResult,
  useMutation,
  useQueryClient,
} from "@tanstack/react-query";
import { isNative, serverUrl } from "@/lib/platform";
import { toast } from "@/ui/toast";
import { ApiError, api, errorText } from "./client";
import type { BatchItemIn, ChartQueryIn, MeOut, ReplanIn } from "./schema";

const MINUTE = 60_000;

export const q = {
  config: () =>
    queryOptions({
      queryKey: ["config"],
      queryFn: ({ signal }) => api.get("/config", { signal }),
      staleTime: MINUTE,
    }),
  /** Quien ha entrado, o `null` si nadie ha entrado todavía. */
  me: () =>
    queryOptions({
      queryKey: ["me"],
      queryFn: async ({ signal }): Promise<MeOut | null> => {
        if (isNative && !serverUrl()) return null;
        try {
          return await api.get("/auth/me", { signal });
        } catch (error) {
          if (error instanceof ApiError && error.status === 401) return null;
          throw error;
        }
      },
      staleTime: 5 * MINUTE,
    }),
  sessions: () => queryOptions({ queryKey: ["sessions"], queryFn: () => api.get("/auth/sessions") }),

  portfolio: () =>
    queryOptions({ queryKey: ["portfolio"], queryFn: ({ signal }) => api.get("/portfolio", { signal }) }),
  projects: (archived = false) =>
    queryOptions({
      queryKey: ["projects", { archived }],
      queryFn: ({ signal }) => api.get("/projects", { query: { archived }, signal }),
    }),
  project: (project_id: string) =>
    queryOptions({
      queryKey: ["project", project_id, "info"],
      queryFn: ({ signal }) => api.get("/projects/{project_id}", { path: { project_id }, signal }),
    }),
  overview: (project_id: string) =>
    queryOptions({
      queryKey: ["project", project_id, "overview"],
      queryFn: ({ signal }) => api.get("/projects/{project_id}/overview", { path: { project_id }, signal }),
    }),
  tasks: (project_id: string) =>
    queryOptions({
      queryKey: ["project", project_id, "tasks"],
      queryFn: ({ signal }) => api.get("/projects/{project_id}/tasks", { path: { project_id }, signal }),
    }),
  schedule: (project_id: string) =>
    queryOptions({
      queryKey: ["project", project_id, "schedule"],
      queryFn: ({ signal }) => api.get("/projects/{project_id}/schedule", { path: { project_id }, signal }),
    }),
  risks: (project_id: string) =>
    queryOptions({
      queryKey: ["project", project_id, "risks"],
      queryFn: ({ signal }) => api.get("/projects/{project_id}/risks", { path: { project_id }, signal }),
    }),
  register: (project_id: string) =>
    queryOptions({
      queryKey: ["project", project_id, "register"],
      queryFn: ({ signal }) => api.get("/projects/{project_id}/register", { path: { project_id }, signal }),
    }),
  resources: (project_id: string) =>
    queryOptions({
      queryKey: ["project", project_id, "resources"],
      queryFn: ({ signal }) => api.get("/projects/{project_id}/resources", { path: { project_id }, signal }),
    }),
  team: (project_id: string, weeks = 12) =>
    queryOptions({
      queryKey: ["project", project_id, "team", weeks],
      queryFn: ({ signal }) =>
        api.get("/projects/{project_id}/team", { path: { project_id }, query: { weeks }, signal }),
    }),
  members: (project_id: string) =>
    queryOptions({
      queryKey: ["project", project_id, "members"],
      queryFn: ({ signal }) => api.get("/projects/{project_id}/members", { path: { project_id }, signal }),
    }),
  budget: (project_id: string) =>
    queryOptions({
      queryKey: ["project", project_id, "budget"],
      queryFn: ({ signal }) => api.get("/projects/{project_id}/budget", { path: { project_id }, signal }),
    }),
  finance: (project_id: string) =>
    queryOptions({
      queryKey: ["project", project_id, "finance"],
      queryFn: ({ signal }) => api.get("/projects/{project_id}/finance", { path: { project_id }, signal }),
    }),
  forecast: (project_id: string) =>
    queryOptions({
      queryKey: ["project", project_id, "forecast"],
      queryFn: ({ signal }) => api.get("/projects/{project_id}/forecast", { path: { project_id }, signal }),
    }),
  trends: (project_id: string) =>
    queryOptions({
      queryKey: ["project", project_id, "trends"],
      queryFn: ({ signal }) => api.get("/projects/{project_id}/trends", { path: { project_id }, signal }),
    }),
  documents: (project_id: string) =>
    queryOptions({
      queryKey: ["project", project_id, "documents"],
      queryFn: ({ signal }) => api.get("/projects/{project_id}/documents", { path: { project_id }, signal }),
    }),
  baselines: (project_id: string) =>
    queryOptions({
      queryKey: ["project", project_id, "baselines"],
      queryFn: ({ signal }) => api.get("/projects/{project_id}/baselines", { path: { project_id }, signal }),
    }),
  comparison: (project_id: string, baseline_id: string) =>
    queryOptions({
      queryKey: ["project", project_id, "baselines", baseline_id],
      queryFn: ({ signal }) =>
        api.get("/projects/{project_id}/baselines/{baseline_id}/comparison", {
          path: { project_id, baseline_id },
          signal,
        }),
    }),
  replan: (project_id: string, body: ReplanIn) =>
    queryOptions({
      queryKey: ["project", project_id, "replan", body],
      queryFn: ({ signal }) =>
        api.post("/projects/{project_id}/replan/preview", { path: { project_id }, body, signal }),
    }),

  alerts: (state = "open", project_id?: string) =>
    queryOptions({
      queryKey: ["alerts", { state, project_id }],
      queryFn: ({ signal }) => api.get("/alerts", { query: { state, project_id } as object, signal }),
    }),
  mutes: () =>
    queryOptions({ queryKey: ["alerts", "mutes"], queryFn: ({ signal }) => api.get("/mutes", { signal }) }),
  work: () => queryOptions({ queryKey: ["work"], queryFn: ({ signal }) => api.get("/me/work", { signal }) }),
  inbox: (state: string) =>
    queryOptions({
      queryKey: ["inbox", state],
      queryFn: ({ signal }) => api.get("/inbox", { query: { state } as object, signal }),
    }),
  unread: () =>
    queryOptions({
      queryKey: ["inbox", "unread"],
      queryFn: ({ signal }) => api.get("/inbox/unread", { signal }),
    }),
  comments: (scope: { project_id: string } | { report_id: string }) =>
    queryOptions({
      queryKey: ["comments", scope],
      queryFn: ({ signal }) => api.get("/comments", { query: scope, signal }),
    }),

  goals: (project_id?: string, closed = false) =>
    queryOptions({
      queryKey: ["goals", { project_id, closed }],
      queryFn: ({ signal }) => api.get("/goals", { query: { project_id, closed } as object, signal }),
    }),
  goal: (goal_id: string) =>
    queryOptions({
      queryKey: ["goals", goal_id],
      queryFn: ({ signal }) => api.get("/goals/{goal_id}", { path: { goal_id }, signal }),
    }),

  reports: (project_id?: string) =>
    queryOptions({
      queryKey: ["reports", "list", project_id ?? null],
      queryFn: ({ signal }) => api.get("/reports", { query: { project_id } as object, signal }),
    }),
  reportCatalog: () =>
    queryOptions({
      queryKey: ["reports", "catalog"],
      queryFn: () => api.get("/reports/catalog"),
      staleTime: 60 * MINUTE,
    }),
  report: (report_id: string) =>
    queryOptions({
      queryKey: ["reports", report_id],
      queryFn: ({ signal }) => api.get("/reports/{report_id}", { path: { report_id }, signal }),
    }),
  shares: (report_id?: string) =>
    queryOptions({
      queryKey: ["reports", "shares", report_id ?? null],
      queryFn: ({ signal }) => api.get("/shares", { query: { report_id } as object, signal }),
    }),

  dashboards: () =>
    queryOptions({ queryKey: ["dashboards"], queryFn: ({ signal }) => api.get("/dashboards", { signal }) }),
  dashboardTemplates: () =>
    queryOptions({
      queryKey: ["dashboard-templates"],
      queryFn: () => api.get("/dashboards/templates"),
      staleTime: 60 * MINUTE,
    }),
  dashboard: (dashboard_id: string) =>
    queryOptions({
      queryKey: ["dashboards", dashboard_id],
      queryFn: ({ signal }) => api.get("/dashboards/{dashboard_id}", { path: { dashboard_id }, signal }),
    }),
  chartCatalog: () =>
    queryOptions({
      queryKey: ["charts", "catalog"],
      queryFn: () => api.get("/charts/catalog"),
      staleTime: 10 * MINUTE,
    }),
  chartLibrary: () =>
    queryOptions({
      queryKey: ["charts", "library"],
      queryFn: () => api.get("/charts/library"),
      staleTime: 60 * MINUTE,
    }),
  chart: (body: ChartQueryIn) =>
    queryOptions({
      queryKey: ["charts", "data", body],
      queryFn: ({ signal }) => api.post("/charts/query", { body, signal }),
    }),

  chartBatch: (items: BatchItemIn[], project_ids: readonly string[]) =>
    queryOptions({
      queryKey: ["charts", "batch", project_ids, items],
      queryFn: ({ signal }) =>
        api.post("/charts/batch", { body: { items, project_ids: [...project_ids] }, signal }),
    }),

  kpiCatalog: () => queryOptions({ queryKey: ["kpis", "catalog"], queryFn: () => api.get("/kpis/catalog") }),
  kpiValues: (project_id?: string) =>
    queryOptions({
      queryKey: ["kpis", "values", project_id ?? null],
      queryFn: ({ signal }) => api.get("/kpis/values", { query: { project_id } as object, signal }),
    }),
  kpiCustom: () => queryOptions({ queryKey: ["kpis", "custom"], queryFn: () => api.get("/kpis/custom") }),
  kpiMetrics: () =>
    queryOptions({
      queryKey: ["kpis", "metrics"],
      queryFn: () => api.get("/kpis/metrics"),
      staleTime: 60 * MINUTE,
    }),

  routines: (project_id?: string) =>
    queryOptions({
      queryKey: ["routines", { project_id }],
      queryFn: ({ signal }) => api.get("/routines", { query: { project_id } as object, signal }),
    }),
  routineTemplates: () =>
    queryOptions({
      queryKey: ["routines", "templates"],
      queryFn: () => api.get("/routines/templates"),
      staleTime: 60 * MINUTE,
    }),
  routineRuns: (routine_id: string) =>
    queryOptions({
      queryKey: ["routines", routine_id, "runs"],
      queryFn: () => api.get("/routines/{routine_id}/runs", { path: { routine_id } }),
    }),

  assistant: (project_id?: string) =>
    queryOptions({
      queryKey: ["assistant", "status", project_id ?? null],
      queryFn: ({ signal }) => api.get("/assistant/status", { query: { project_id } as object, signal }),
      staleTime: 5 * MINUTE,
    }),
  conversations: () =>
    queryOptions({
      queryKey: ["assistant", "conversations"],
      queryFn: () => api.get("/assistant/conversations"),
    }),
  conversation: (conversation_id: string) =>
    queryOptions({
      queryKey: ["assistant", "conversation", conversation_id],
      queryFn: ({ signal }) =>
        api.get("/assistant/conversations/{conversation_id}", { path: { conversation_id }, signal }),
    }),

  search: (text: string) =>
    queryOptions({
      queryKey: ["search", text],
      queryFn: ({ signal }) => api.get("/search", { query: { q: text }, signal }),
      staleTime: 10_000,
    }),
  people: () =>
    queryOptions({ queryKey: ["people"], queryFn: () => api.get("/people"), staleTime: 5 * MINUTE }),
  users: () => queryOptions({ queryKey: ["users"], queryFn: () => api.get("/users") }),
  signIn: () =>
    queryOptions({ queryKey: ["config", "sign-in"], queryFn: () => api.get("/workspace/sign-in") }),
  tokens: () => queryOptions({ queryKey: ["tokens"], queryFn: () => api.get("/me/tokens") }),
  activity: (limit = 100) =>
    queryOptions({
      queryKey: ["activity", limit],
      queryFn: () => api.get("/activity", { query: { limit } }),
    }),
};

/** Lo que depende de los datos de los proyectos y hay que volver a pedir si cambian. */
const DERIVED = ["portfolio", "projects", "work", "kpis", "charts", "goals", "alerts"];

/** Qué consultas deja viejas cada aviso del servidor. */
export function touched(event: string, project_id: string | null): QueryKey[] {
  switch (event) {
    case "project":
      return [...DERIVED.map((key) => [key]), project_id ? ["project", project_id] : ["project"]];
    case "alerts":
      return [["alerts"], ["portfolio"], project_id ? ["project", project_id, "overview"] : ["project"]];
    case "inbox":
    case "comments":
    case "goals":
    case "reports":
    case "dashboards":
      return [[event]];
    case "workspace":
      // La moneda, los festivos y el margen cambian los cálculos de todos los proyectos.
      return [
        ["me"],
        ["users"],
        ["people"],
        ["activity"],
        ["reports", "shares"],
        ["project"],
        ...DERIVED.map((key) => [key]),
      ];
    default:
      // «resync» o algo que esta versión todavía no conoce: se vuelve a pedir todo.
      return [[]];
  }
}

export function refresh(client: QueryClient, ...keys: QueryKey[]): Promise<unknown> {
  return Promise.all(keys.map((queryKey) => client.invalidateQueries({ queryKey })));
}

export function useProjectChanged(project_id: string): () => Promise<unknown> {
  const client = useQueryClient();
  return () => refresh(client, ...touched("project", project_id));
}

/**
 * Para los campos que se guardan solos: manda el cambio y contesta si se ha podido. El motivo de
 * que no ya lo dice el propio cambio.
 */
export const saver =
  <I>(change: { mutateAsync: (input: I) => Promise<unknown> }) =>
  (input: I): Promise<boolean> =>
    change.mutateAsync(input).then(
      () => true,
      () => false,
    );

interface ActionOptions<I, O> {
  /** Aviso cuando sale bien. */
  done?: string | ((result: O, input: I) => string | null);
  onDone?: (result: O, input: I) => unknown;
  /** Claves que quedan viejas. */
  touches?: QueryKey[] | ((result: O, input: I) => QueryKey[]);
}

/** Una orden suelta: un botón que hace algo y avisa del resultado, bueno o malo. */
export function useAction<I = void, O = unknown>(
  run: (input: I) => Promise<O>,
  { done, onDone, touches }: ActionOptions<I, O> = {},
): UseMutationResult<O, Error, I> {
  const client = useQueryClient();
  return useMutation({
    mutationFn: run,
    onSuccess: async (result, input) => {
      const keys = typeof touches === "function" ? touches(result, input) : (touches ?? []);
      const text = typeof done === "function" ? done(result, input) : done;
      if (text) toast(text);
      await Promise.all([onDone?.(result, input), refresh(client, ...keys)]);
    },
    onError: (error) => toast(errorText(error), { isError: true }),
  });
}
