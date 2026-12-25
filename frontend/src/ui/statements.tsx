// Lo que afirma un informe o el copiloto: frases con su tipo, sus dudas y sus fuentes.
import { ArrowRight } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";
import type { CitationOut, ClaimType } from "@/api/schema";
import { cx } from "@/lib/cx";
import { Claim, Tag } from "@/ui/status";
import { Tip } from "@/ui/tip";

export interface Said {
  text: string;
  claim_type: ClaimType;
  evidence_ids?: string[];
  /** Cifras que no aparecen en sus fuentes. */
  unverified?: string[];
  edited?: boolean;
}

/** La primera frase es la idea; las demás, una lista. Lo que no es un hecho lo dice. */
export function StatementList<T extends Said>({
  items,
  evidence = [],
  isLead,
  keyOf = (_, index) => index,
  isWritten,
  children,
}: {
  items: readonly T[];
  evidence?: readonly CitationOut[] | undefined;
  isLead?: boolean;
  keyOf?: (item: T, index: number) => string | number;
  /** Cada frase es un campo: tiene su propio aire alrededor. */
  isWritten?: boolean;
  /** Cómo se enseña cada una, si no basta con leerla. */
  children?: (item: T, index: number, className: string) => ReactNode;
}) {
  const [first, ...rest] = items;
  if (!first) return null;
  const show = (item: T, index: number) => {
    const size = index === 0 && isLead ? "text-md leading-6" : "";
    return children ? (
      children(item, index, size)
    ) : (
      <span className={cx("min-w-0 max-w-prose text-pretty [overflow-wrap:anywhere]", size)}>
        {item.text} <Marks item={item} />
      </span>
    );
  };
  return (
    <div className="grid gap-2">
      <div key={keyOf(first, 0)} className="flex">
        {show(first, 0)}
      </div>
      {rest.length > 0 && (
        <ul className="grid gap-1.5">
          {rest.map((item, index) => (
            <li key={keyOf(item, index + 1)} className="flex items-start gap-2.5">
              <span
                aria-hidden="true"
                className={cx("grid h-5 w-3.5 shrink-0 place-items-center text-ink-2", isWritten && "mt-0.5")}
              >
                {item.claim_type === "RECOMMENDATION" ? (
                  <ArrowRight size={14} strokeWidth={1.9} />
                ) : (
                  <i className="size-1 rounded-full bg-ink-2" />
                )}
              </span>
              {show(item, index + 1)}
            </li>
          ))}
        </ul>
      )}
      <Sources items={items} evidence={evidence} />
    </div>
  );
}

/** Distintivos de una frase: solo si hay algo que advertir. */
export function Marks({ item }: { item: Said }) {
  const unverified = item.unverified ?? [];
  if (item.claim_type === "FACT" && !unverified.length && !item.edited) return null;
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5 align-baseline">
      <Claim type={item.claim_type} />
      {unverified.length > 0 && (
        <Tip text="Esta cifra no aparece en las fuentes de la frase. Compruébala antes de usarla.">
          {/* biome-ignore lint/a11y/noNoninteractiveTabindex: se llega con el teclado para leer la aclaración */}
          <span tabIndex={0} className="cursor-help rounded-sm">
            <Tag tone="warning">Sin contrastar: {unverified.join(", ")}</Tag>
          </span>
        </Tip>
      )}
      {item.edited && !unverified.length && <span className="text-ink-2 text-xs">Retocada</span>}
    </span>
  );
}

/** De dónde sale lo que se dice, con un enlace a cada sitio. */
function Sources({ items, evidence }: { items: readonly Said[]; evidence: readonly CitationOut[] }) {
  const cited = new Set(items.flatMap((item) => item.evidence_ids ?? []));
  const sources = new Map(
    evidence.filter((item) => cited.has(item.evidence_id)).map((item) => [item.citation, item.link]),
  );
  if (!sources.size) return null;
  return (
    <details className="text-ink-2 text-sm print:hidden">
      <summary className="w-fit rounded-sm hover:text-ink">
        {sources.size === 1 ? "Fuente" : `Fuentes (${sources.size})`}
      </summary>
      <ul className="mt-1 grid gap-0.5 ps-4">
        {[...sources].map(([citation, link]) => (
          <li key={citation}>
            {link?.startsWith("/") ? (
              <Link to={link} className="underline decoration-line-2 underline-offset-3 hover:text-ink">
                {citation}
              </Link>
            ) : (
              citation
            )}
          </li>
        ))}
      </ul>
    </details>
  );
}
