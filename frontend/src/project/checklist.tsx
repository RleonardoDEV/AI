import { Plus, X } from "lucide-react";
import type { TaskOut } from "@/api/schema";
import { afterPress } from "@/lib/press";
import { IconButton } from "@/ui/button";
import { EditText } from "@/ui/edit";

type Items = TaskOut["checklist"];

/** Los pasos de una tarea. No tienen fechas ni persona: si las necesitan, son otra tarea. */
export function Checklist({
  items,
  onSave,
  isLocked,
}: {
  items: Items;
  /** Contesta `false` si no se ha podido guardar. */
  onSave: (items: Items) => unknown;
  isLocked: boolean;
}) {
  const change = (index: number, next: Partial<Items[number]>) =>
    onSave(items.map((item, at) => (at === index ? { ...item, ...next } : item)));

  async function add(field: HTMLInputElement) {
    const text = field.value.trim();
    if (!text) return;
    field.value = "";
    const isLost = (await onSave([...items, { text, done: false }])) === false;
    if (isLost && !field.value) field.value = text;
  }

  return (
    <div>
      <ul>
        {items.map((item, index) => (
          <li
            // biome-ignore lint/suspicious/noArrayIndexKey: el texto se puede repetir; la posición es su identidad
            key={index}
            className="group flex items-center gap-1"
          >
            <input
              type="checkbox"
              checked={item.done ?? false}
              disabled={isLocked}
              aria-label={`Hecho: ${item.text}`}
              className="ms-2 size-4 shrink-0 accent-accent"
              onChange={(event) => change(index, { done: event.target.checked })}
            />
            <div className="min-w-0 flex-1">
              <EditText
                aria-label={`Paso ${index + 1}`}
                value={item.text}
                isRequired
                maxLength={240}
                isLocked={isLocked}
                className={item.done ? "text-ink-2 line-through" : undefined}
                onSave={(text) => text && change(index, { text })}
              />
            </div>
            {!isLocked && (
              <IconButton
                icon={X}
                size="sm"
                label={`Quitar «${item.text}»`}
                className="opacity-0 focus-visible:opacity-100 group-hover:opacity-100 pointer-coarse:opacity-100"
                onClick={() => onSave(items.filter((_, at) => at !== index))}
              />
            )}
          </li>
        ))}
      </ul>
      {!isLocked && items.length < 50 && (
        <div className="flex items-center gap-1">
          <Plus size={16} strokeWidth={1.75} aria-hidden="true" className="ms-2 shrink-0 text-ink-2" />
          <input
            type="text"
            aria-label="Añadir un paso"
            placeholder="Añadir un paso"
            autoComplete="off"
            maxLength={240}
            className="min-h-control min-w-0 flex-1 rounded-md bg-transparent px-2 placeholder:text-ink-2"
            onBlur={(event) => {
              const field = event.currentTarget;
              afterPress(() => void add(field));
            }}
            onKeyDown={(event) => {
              if (event.key !== "Enter" || event.nativeEvent.isComposing) return;
              event.preventDefault();
              void add(event.currentTarget);
            }}
          />
        </div>
      )}
    </div>
  );
}
