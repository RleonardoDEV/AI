import { FileUp } from "lucide-react";
import { type ReactNode, useId, useRef, useState } from "react";
import { cx } from "@/lib/cx";
import { fileSize } from "@/lib/format";

/** Zona para soltar o elegir un fichero. Toda ella es la etiqueta de un campo de verdad. */
export function FileDrop({
  label,
  hint,
  accept,
  file,
  onFile,
  multiple,
  onFiles,
  compact,
}: {
  label: ReactNode;
  hint?: ReactNode;
  accept: string;
  file?: File | null;
  onFile?: (file: File) => void;
  multiple?: boolean;
  onFiles?: (files: File[]) => void;
  compact?: boolean;
}) {
  const id = useId();
  const input = useRef<HTMLInputElement>(null);
  const [isOver, setOver] = useState(false);
  function take(files: FileList | null | undefined) {
    const list = [...(files ?? [])];
    if (!list.length) return;
    if (multiple) onFiles?.(list);
    else if (list[0]) onFile?.(list[0]);
    if (input.current) input.current.value = "";
  }
  return (
    <label
      htmlFor={id}
      className={cx(
        "flex cursor-pointer items-center gap-3 rounded-md border border-field border-dashed px-4 hover:bg-hover has-focus-visible:outline-2 has-focus-visible:outline-accent has-focus-visible:outline-offset-2",
        compact ? "py-3" : "py-6",
        isOver && "border-accent bg-accent-soft",
      )}
      onDragOver={(event) => {
        event.preventDefault();
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(event) => {
        event.preventDefault();
        setOver(false);
        take(event.dataTransfer.files);
      }}
    >
      <FileUp size={20} strokeWidth={1.75} aria-hidden="true" className="shrink-0 text-ink-2" />
      <span className="min-w-0">
        <span className="block break-words font-[560]">{file ? file.name : label}</span>
        <span className="block text-ink-2 text-sm">
          {file ? `${fileSize(file.size)} · pulsa para elegir otro` : hint}
        </span>
      </span>
      <input
        ref={input}
        id={id}
        type="file"
        accept={accept}
        multiple={multiple}
        className="sr-only"
        onChange={(event) => take(event.target.files)}
      />
    </label>
  );
}
