import { useQueryClient } from "@tanstack/react-query";
import { Maximize2, SquarePen, X } from "lucide-react";
import { assistantOpen } from "@/shell/ui";
import { IconButton, IconLink } from "@/ui/button";
import { HistoryButton } from "./history";
import { openConversation, openTalk } from "./talk";
import { Thread } from "./thread";

/** El copiloto al lado de lo que se está mirando. */
export default function AssistantPanel() {
  const client = useQueryClient();
  const hasTalk = openTalk.use() !== null;
  return (
    <aside
      aria-label="Copiloto"
      className="fixed inset-y-0 end-0 z-30 flex w-[25rem] max-w-full flex-col border-line border-s bg-surface shadow-lg max-sm:hidden xl:sticky xl:top-0 xl:z-auto xl:h-dvh xl:shadow-none"
    >
      <header className="flex items-center gap-0.5 border-line border-b py-2 ps-4 pe-2">
        <h2 className="flex-1 text-md">Copiloto</h2>
        {hasTalk && (
          <IconButton
            icon={SquarePen}
            label="Nueva conversación"
            onClick={() => openConversation(client, null)}
          />
        )}
        <HistoryButton />
        <IconLink
          icon={Maximize2}
          to="/assistant"
          label="Abrir el copiloto a pantalla completa"
          hint="A pantalla completa"
        />
        <IconButton
          icon={X}
          label="Cerrar el copiloto"
          hint="Cerrar"
          onClick={() => assistantOpen.set(false)}
        />
      </header>
      <Thread />
    </aside>
  );
}
