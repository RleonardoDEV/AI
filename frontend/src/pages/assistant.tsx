import { useQuery, useQueryClient } from "@tanstack/react-query";
import { SquarePen } from "lucide-react";
import { api } from "@/api/client";
import { q, saver, useAction } from "@/api/queries";
import { HistoryButton, Talks } from "@/assistant/history";
import { openConversation, openTalk } from "@/assistant/talk";
import { Thread } from "@/assistant/thread";
import { Button } from "@/ui/button";
import { EditArea } from "@/ui/edit";
import { PageHeader } from "@/ui/page";

/** El copiloto a pantalla completa, con las conversaciones anteriores a mano. */
export function Component() {
  const client = useQueryClient();
  const id = openTalk.use();
  const talk = useQuery({ ...q.conversation(id ?? ""), enabled: Boolean(id) }).data;
  const rename = useAction(
    (title: string) =>
      api.patch("/assistant/conversations/{conversation_id}", {
        path: { conversation_id: id ?? "" },
        body: { title },
      }),
    { touches: () => [q.conversations().queryKey, q.conversation(id ?? "").queryKey] },
  );
  return (
    <div className="@container -mb-14 sm:-mb-16">
      <div className="flex min-h-[calc(100dvh-7rem)] flex-col sm:min-h-[calc(100dvh-4rem)]">
        <PageHeader
          tabTitle={talk?.title ?? "Copiloto"}
          title={
            talk ? (
              <EditArea
                key={talk.id}
                aria-label="Título de la conversación"
                value={talk.title}
                isLine
                isRequired
                maxLength={160}
                className="wide -mx-2 leading-[1.15]!"
                onSave={(title) => saver(rename)(title ?? talk.title)}
              />
            ) : (
              "Copiloto"
            )
          }
          actions={
            <>
              <Button icon={SquarePen} onClick={() => openConversation(client, null)}>
                Nueva
              </Button>
              <HistoryButton className="@4xl:hidden" />
            </>
          }
        />
        <div className="flex flex-1 gap-12">
          <div className="flex min-w-0 max-w-3xl flex-1 flex-col">
            <Thread isPage />
          </div>
          <aside aria-label="Conversaciones" className="w-64 shrink-0 @max-4xl:hidden">
            <h2 className="mb-1 text-base">Conversaciones</h2>
            <Talks />
          </aside>
        </div>
      </div>
    </div>
  );
}
