import type { LucideIcon } from "lucide-react";
import type { ComponentProps, ReactNode } from "react";
import { Link, type LinkProps } from "react-router";
import { cx } from "@/lib/cx";
import { Spinner } from "./icons";
import { Tip } from "./tip";

type Variant = "primary" | "default" | "quiet" | "danger" | "destructive";
type Size = "md" | "sm";

const BASE =
  "inline-flex shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded-md font-[560] transition-[background-color,border-color,color] duration-100 select-none disabled:cursor-not-allowed disabled:opacity-50 aria-disabled:cursor-not-allowed aria-disabled:opacity-50";
const VARIANT: Record<Variant, string> = {
  primary:
    "bg-accent text-on-accent hover:bg-[color-mix(in_oklab,var(--accent)_88%,var(--ink))] active:bg-[color-mix(in_oklab,var(--accent)_78%,var(--ink))]",
  default:
    "border border-line-2 bg-surface hover:bg-[color-mix(in_oklab,var(--surface)_95%,var(--ink))] active:bg-[color-mix(in_oklab,var(--surface)_90%,var(--ink))] aria-expanded:bg-[color-mix(in_oklab,var(--surface)_92%,var(--ink))]",
  quiet: "hover:bg-hover active:bg-[color-mix(in_oklab,var(--ink)_12%,transparent)] aria-expanded:bg-hover",
  danger: "text-danger hover:bg-critical-soft",
  destructive: "bg-critical text-[#fff] hover:bg-[color-mix(in_oklab,var(--critical)_88%,#000)]",
};
const SIZE: Record<Size, string> = {
  md: "min-h-control px-3",
  sm: "min-h-[max(1.75rem,calc(var(--control)-.375rem))] px-2 text-sm",
};

interface Look {
  variant?: Variant;
  size?: Size;
  icon?: LucideIcon | undefined;
}

export function buttonClass({ variant = "default", size = "md" }: Look = {}, extra?: string): string {
  return cx(BASE, VARIANT[variant], SIZE[size], extra);
}

const iconClass = (variant: Variant, size: Size, extra?: string) =>
  cx(
    BASE,
    VARIANT[variant],
    size === "md" ? "size-(--control)" : "size-[max(1.75rem,calc(var(--control)-.375rem))]",
    extra,
  );

export interface ButtonProps extends ComponentProps<"button">, Look {
  busy?: boolean;
}

export function Button({
  variant,
  size,
  icon: Icon,
  busy,
  children,
  className,
  disabled,
  ...rest
}: ButtonProps) {
  return (
    <button
      type="button"
      className={buttonClass({ variant, size }, className)}
      // Un botón ocupado sigue en su sitio y con el foco: solo deja de responder.
      aria-disabled={busy || undefined}
      aria-busy={busy || undefined}
      disabled={disabled}
      {...rest}
      {...(busy ? { onClick: (event) => event.preventDefault() } : {})}
    >
      {busy ? <Spinner /> : Icon ? <Icon size={16} strokeWidth={1.75} aria-hidden="true" /> : null}
      {children}
    </button>
  );
}

export function ButtonLink({ variant, size, icon: Icon, children, className, ...rest }: LinkProps & Look) {
  return (
    <Link className={buttonClass({ variant, size }, className)} {...rest}>
      {Icon ? <Icon size={16} strokeWidth={1.75} aria-hidden="true" /> : null}
      {children}
    </Link>
  );
}

export interface IconButtonProps extends Omit<ComponentProps<"button">, "children">, Look {
  icon: LucideIcon;
  label: string;
  /** Texto del rótulo flotante cuando dice más que el nombre, como un atajo de teclado. */
  hint?: ReactNode;
  busy?: boolean;
}

export function IconButton({
  icon: Icon,
  label,
  hint,
  variant = "quiet",
  size = "md",
  busy,
  className,
  ...rest
}: IconButtonProps) {
  return (
    <Tip text={hint ?? label}>
      <button
        type="button"
        aria-label={label}
        aria-busy={busy || undefined}
        className={iconClass(variant, size, className)}
        {...rest}
      >
        {busy ? <Spinner /> : <Icon size={size === "md" ? 18 : 16} strokeWidth={1.75} aria-hidden="true" />}
      </button>
    </Tip>
  );
}

/** Un enlace con aspecto de botón de icono: lleva a otra pantalla. */
export function IconLink({
  icon: Icon,
  label,
  hint,
  to,
}: {
  icon: LucideIcon;
  label: string;
  hint?: string;
  to: LinkProps["to"];
}) {
  return (
    <Tip text={hint ?? label}>
      <Link to={to} aria-label={label} className={iconClass("quiet", "md")}>
        <Icon size={18} strokeWidth={1.75} aria-hidden="true" />
      </Link>
    </Tip>
  );
}
