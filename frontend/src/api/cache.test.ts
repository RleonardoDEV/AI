import { dehydrate, QueryClient } from "@tanstack/react-query";
import { type PersistedClient, persistQueryClientRestore } from "@tanstack/react-query-persist-client";
import { get } from "idb-keyval";
import { expect, it, vi } from "vitest";
import { persistence } from "./cache";

vi.mock("idb-keyval", () => ({ get: vi.fn(), set: vi.fn(), del: vi.fn() }));

it("lo guardado se enseña al abrir, pero se vuelve a pedir aunque sea de hace un segundo", async () => {
  const queryKey = ["portfolio"];
  const before = new QueryClient();
  before.setQueryData(queryKey, "lo de antes");
  const kept: PersistedClient = {
    timestamp: Date.now(),
    buster: persistence.buster ?? "",
    clientState: dehydrate(before),
  };
  vi.mocked(get).mockResolvedValue(kept);
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: 60_000 } } });
  await persistQueryClientRestore({ ...persistence, queryClient: client });
  expect(client.getQueryData(queryKey)).toBe("lo de antes");
  const now = await client.fetchQuery({ queryKey, queryFn: async () => "lo de ahora" });
  expect(now).toBe("lo de ahora");
});
