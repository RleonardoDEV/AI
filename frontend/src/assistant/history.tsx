import { useQuery, useQueryClient } from "@tanstack/react-query";
import { History, Trash2 } from "lucide-react";
import { api } from "@/api/client";
import { q, useAction } from "@/api/queries";
import type { ConversationOut } from "@/api/schema";
import { cx } from "@/lib/cx";
import { ago } from "@/lib/format";
import { IconButton } from "@/ui/button";
import { confirm } from "@/ui/dialog";
import { Popover } from "@/ui/menu";
import { Bones, Loaded } from "@/ui/page";
import { openConversation, openTalk } from "./talk";

/** Las conversaciones anteriores, que solo ve quien las tuvo. */
export function Talks({ onPick }: { onPick?: () => void }) {
  const talks = useQuery(q.conversations());
  return (
    <Loaded query={talks} bones={<Bones rows={4} />}>
      {(items) =>
        items.length ? (
          <ul className="-mx-2 grid grid-cols-1 gap-px">
            {items.map((item) => (
              <Talk key={item.id} item={item} onPick={onPick} />
            ))}
          </ul>
        ) : (
          <p className="text-ink-2">Aún no hay ninguna.</p>
        )
      }
    </Loaded>
  );
}

function Talk({ item, onPick }: { item: ConversationOut; onPick: (() => void) | undefined }) {
  const client = useQueryClient();
  const isOpen = openTalk.use() === item.id;
  const remove = useAction(
    () => api.delete("/assistant/conversations/{conversation_id}", { path: { conversation_id: item.id } }),
    {
      done: "Conversación borrada",
      touches: [q.conversations().queryKey],
      onDone: () => {
        if (isOpen) openConversation(client, null);
        client.removeQueries({ queryKey: q.conversation(item.id).queryKey });
      },
    },
  );
  return (
    <li
      className={cx(
        "group/talk flex items-center rounded-md hover:bg-hover",
        isOpen && "bg-[color-mix(in_oklab,var(--ink)_9%,transparent)]",
      )}
    >
      <button
        type="button"
        aria-current={isOpen || undefined}
        className="min-w-0 flex-1 rounded-md px-2 py-1.5 text-start"
        onClick={() => {
          openConversation(client, item.id);
          onPick?.();
        }}
      >
        <span className="block truncate">{item.title}</span>
        <span className="block text-ink-2 text-xs">{ago(item.updated_at)}</span>
      </button>
      <IconButton
        icon={Trash2}
        size="sm"
        label={`Borrar «${item.title}»`}
        hint="Borrar"
        busy={remove.isPending}
        className="me-1 opacity-0 focus-visible:opacity-100 group-hover/talk:opacity-100 pointer-coarse:opacity-100"
        onClick={async () => {
          const isSure = await confirm({
            title: "¿Borrar esta conversación?",
            text: "Lo que se haya aplicado en los proyectos se queda como está.",
            action: "Borrar",
          });
          if (isSure) remove.mutate();
        }}
      />
    </li>
  );
}

export function HistoryButton({ className }: { className?: string }) {
  return (
    <Popover
      label="Conversaciones anteriores"
      align="end"
      trigger={
        <IconButton icon={History} label="Conversaciones anteriores" {...(className ? { className } : {})} />
      }
    >
      {(close) => (
        <div className="max-h-96 w-72 overflow-y-auto overscroll-contain px-1">
          <Talks onPick={close} />
        </div>
      )}
    </Popover>
  );
}
