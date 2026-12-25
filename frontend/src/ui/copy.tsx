import { Check, Copy, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { cx } from "@/lib/cx";
import { Button } from "./button";

/** Copia un texto y lo dice en el mismo sitio, a la vista y en voz alta. */
export function CopyButton({
  text,
  children = "Copiar",
  variant = "default",
  size = "md",
}: {
  text: string;
  children?: string;
  variant?: "primary" | "default" | "quiet";
  size?: "md" | "sm";
}) {
  const [result, setResult] = useState<"done" | "failed" | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);

  async function copy() {
    clearTimeout(timer.current);
    try {
      await navigator.clipboard.writeText(text);
      setResult("done");
    } catch {
      setResult("failed");
    }
    timer.current = setTimeout(() => setResult(null), 2500);
  }
  return (
    <span className="relative inline-flex">
      <Button
        icon={result === "done" ? Check : result === "failed" ? X : Copy}
        variant={variant}
        size={size}
        onClick={copy}
      >
        {children}
      </Button>
      {/* Fuera del botón: lo que hay dentro de uno no se anuncia al cambiar. */}
      <span
        role="status"
        className={cx(
          "-translate-x-1/2 pointer-events-none absolute start-1/2 bottom-full mb-1 whitespace-nowrap rounded-sm bg-ink px-2 py-0.5 text-sm text-surface transition-opacity",
          result ? "opacity-100" : "opacity-0",
        )}
      >
        {result === "done" ? "Copiado" : result === "failed" ? "No se ha podido copiar" : ""}
      </span>
    </span>
  );
}

/** Un texto largo que hay que llevarse entero: se ve, se selecciona y se copia. */
export function CopyField({ label, text, isSecret }: { label: string; text: string; isSecret?: boolean }) {
  return (
    <div className="grid gap-1">
      <span className="font-[560]">{label}</span>
      <div className="flex gap-2">
        <input
          readOnly
          aria-label={label}
          value={text}
          spellCheck={false}
          autoComplete="off"
          className={cx(
            "min-h-control w-full min-w-0 flex-1 rounded-md border border-field bg-sunken px-2.5",
            isSecret && "font-mono text-sm",
          )}
          onFocus={(event) => event.currentTarget.select()}
        />
        <CopyButton text={text} />
      </div>
    </div>
  );
}

/** Un trozo de configuración para pegar en otro sitio, con sus saltos de línea. */
export function CopyBlock({ label, text }: { label: string; text: string }) {
  return (
    <figure className="grid min-w-0 gap-1.5">
      <figcaption className="flex items-end justify-between gap-3">
        <span className="font-[560]">{label}</span>
        <CopyButton text={text} size="sm" />
      </figcaption>
      <pre className="max-h-64 overflow-y-auto whitespace-pre-wrap rounded-md bg-sunken p-3 font-mono text-sm [overflow-wrap:anywhere]">
        {text}
      </pre>
    </figure>
  );
}
