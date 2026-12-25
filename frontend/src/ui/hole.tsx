import type { ComponentProps } from "react";
import { cx } from "@/lib/cx";
import { inputClass } from "./form";

/** Hueco en una frase: del ancho de lo que se escribe, y con su nombre en `aria-label`. */
export function Hole({
  width = "auto",
  className,
  ...rest
}: Omit<ComponentProps<"input">, "width"> & { width?: string }) {
  return (
    <input
      autoComplete="off"
      className={cx(inputClass, "max-w-full", className)}
      style={{ inlineSize: width }}
      {...rest}
    />
  );
}

export function Choice({ className, ...rest }: ComponentProps<"select">) {
  return (
    <select
      className={cx(inputClass, "w-auto! max-w-full cursor-pointer pe-7 [appearance:auto]", className)}
      {...rest}
    />
  );
}
