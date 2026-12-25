// Iconos propios. Cada estado tiene una forma distinta además de un color, para que se
// distinga en blanco y negro o por quien confunde el verde y el rojo. Son los mismos que
// dibujan los informes (`backend/app/reports/icons.py`).
import type { HealthStatus } from "@/api/schema";

const DARK = "#191919";
const mark = { fill: "none", strokeWidth: 1.9, strokeLinecap: "round", strokeLinejoin: "round" } as const;
const solid = (color: string) =>
  ({ fill: color, stroke: color, strokeWidth: 1.8, strokeLinejoin: "round" }) as const;

function shape(status: HealthStatus) {
  switch (status) {
    case "GREEN":
      return (
        <>
          <circle cx="8" cy="8" r="8" fill="var(--good)" />
          <path d="M4.6 8.4 7 10.8 11.4 5.6" stroke="#fff" {...mark} />
        </>
      );
    case "YELLOW":
      return (
        <>
          <path d="M8 1.6 14.9 14H1.1Z" {...solid("var(--warning)")} />
          <path d="M8 6v3.6" stroke={DARK} {...mark} />
          <circle cx="8" cy="12" r="1.1" fill={DARK} />
        </>
      );
    case "ORANGE":
      return (
        <>
          <path d="M8 .9 15.1 8 8 15.1.9 8Z" {...solid("var(--serious)")} />
          <path d="M8 4.4v4.2" stroke={DARK} {...mark} />
          <circle cx="8" cy="11.4" r="1.1" fill={DARK} />
        </>
      );
    case "RED":
      return (
        <>
          <path d="M5.05.9h5.9l4.15 4.15v5.9l-4.15 4.15h-5.9L.9 10.95v-5.9Z" {...solid("var(--critical)")} />
          <path d="m5.4 5.4 5.2 5.2m0-5.2-5.2 5.2" stroke="#fff" {...mark} />
        </>
      );
    default:
      return (
        <>
          <circle cx="8" cy="8" r="6.8" fill="none" stroke="var(--line-2)" strokeWidth="1.6" />
          <path d="M5.4 8h5.2" stroke="var(--ink-2)" {...mark} />
        </>
      );
  }
}

/** Decorativo: quien lo usa escribe el nombre del estado al lado o lo pasa en `label`. */
export function StatusIcon({
  status,
  size = 16,
  label,
}: {
  status: HealthStatus;
  size?: number;
  label?: string;
}) {
  return (
    // biome-ignore lint/a11y/noSvgWithoutTitle: el nombre va en `aria-label`; un <title> sacaría su propio rótulo
    <svg
      width={size}
      height={size}
      viewBox="0 0 16 16"
      className="shrink-0"
      {...(label ? { role: "img", "aria-label": label } : { "aria-hidden": true })}
    >
      {shape(status)}
    </svg>
  );
}

/** Una torre vigía que también es un gráfico: tres pisos y su faro. */
export function BrandMark({ size = 24 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="var(--accent)" aria-hidden="true">
      <circle cx="12" cy="3.4" r="2.6" />
      <rect x="7.75" y="8" width="8.5" height="3.8" rx="1.9" />
      <rect x="4.75" y="13.2" width="14.5" height="3.8" rx="1.9" />
      <rect x="1.75" y="18.4" width="20.5" height="3.8" rx="1.9" />
    </svg>
  );
}

/** Sube o baja. El color dice si es bueno; la flecha, hacia dónde. */
export function Arrow({ up, tone }: { up: boolean; tone: string }) {
  return (
    <svg width="8" height="8" viewBox="0 0 8 8" aria-hidden="true" className="shrink-0">
      <path d={up ? "M4 1 8 7H0Z" : "M4 7 8 1H0Z"} fill={tone} />
    </svg>
  );
}

export function Spinner({ size = 16 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 16 16"
      aria-hidden="true"
      className="shrink-0 motion-safe:animate-[turn_.8s_linear_infinite]"
    >
      <circle cx="8" cy="8" r="6.5" fill="none" stroke="currentColor" strokeOpacity=".25" strokeWidth="2" />
      <path
        d="M8 1.5A6.5 6.5 0 0 1 14.5 8"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
      />
    </svg>
  );
}

/** Marca de Microsoft, tal como la publica para los botones de inicio de sesión. */
export function MicrosoftMark({ size = 18 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 21 21" aria-hidden="true">
      <path fill="#f25022" d="M1 1h9v9H1z" />
      <path fill="#7fba00" d="M11 1h9v9h-9z" />
      <path fill="#00a4ef" d="M1 11h9v9H1z" />
      <path fill="#ffb900" d="M11 11h9v9h-9z" />
    </svg>
  );
}
