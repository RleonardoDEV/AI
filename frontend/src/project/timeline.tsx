import { Link } from "react-router";
import type { MilestoneOut, ProjectSummaryOut } from "@/api/schema";
import { cx } from "@/lib/cx";
import { addMonths, startOfMonth, toDay } from "@/lib/dates";
import { chance, dayMonth, monthName, NBSP, shortDate } from "@/lib/format";
import { TASK_STATUS } from "@/lib/labels";
import { Tip } from "@/ui/tip";

const present = (date: string | null | undefined): date is string => Boolean(date);

/** Hacia dónde ancla un rótulo para no salirse por los bordes. */
const anchor = (at: number) => (at > 86 ? "-translate-x-full" : at > 10 ? "-translate-x-1/2" : "");

/**
 * El proyecto entero en una línea: lo recorrido, los hitos, la fecha comprometida y el
 * tramo en el que caerá el final. La misma lectura que el horizonte de la cartera.
 */
export function ProjectTimeline({
  summary,
  milestones,
  today,
}: {
  summary: ProjectSummaryOut;
  milestones: readonly MilestoneOut[];
  today: string;
}) {
  const { start_date, target_end, projected_finish, finish_p80 } = summary;
  const dated = milestones.flatMap((item) => {
    const date = item.planned ?? item.projected;
    return date ? [{ ...item, date }] : [];
  });
  const all = [start_date, target_end, projected_finish, finish_p80, today, ...dated.map((m) => m.date)]
    .filter(present)
    .map(toDay);
  if (all.length < 2 || !projected_finish) return null;
  const first = Math.min(...all);
  const last = Math.max(...all);
  const end = last + (last - first) * 0.04;
  const at = (iso: string) => ((toDay(iso) - first) / (end - first || 1)) * 100;

  const months: { iso: string; label: string }[] = [];
  const step = Math.max(1, Math.ceil((end - first) / 30.4 / 9));
  for (
    let month = addMonths(startOfMonth(start_date ?? today), 1);
    at(month) < 100;
    month = addMonths(month, 1)
  ) {
    if (at(month) < 0 || (Number(month.slice(5, 7)) - 1) % step) continue;
    const isYear = month.slice(5, 7) === "01";
    months.push({ iso: month, label: isYear ? month.slice(0, 4) : monthName(month).slice(0, 3) });
  }

  const from = start_date ? at(start_date) : 0;
  const planned = target_end ?? projected_finish;
  const done = from + ((at(planned) - from) * (summary.progress_pct ?? 0)) / 100;
  const isLate = Boolean(target_end && projected_finish > target_end);
  const tone = isLate
    ? "bg-critical"
    : finish_p80 && target_end && finish_p80 > target_end
      ? "bg-warning"
      : "bg-good";
  const p80 = finish_p80 && finish_p80 > projected_finish ? finish_p80 : null;

  return (
    <div className="relative h-36 select-none">
      <div role="img" aria-label={describe(summary)} className="absolute inset-0">
        {months.map((month) => (
          <span
            key={month.iso}
            className="absolute inset-y-0 whitespace-nowrap border-line border-s ps-1.5 text-ink-2 text-xs"
            style={{ insetInlineStart: `${at(month.iso)}%` }}
          >
            {/* Al final no cabe el nombre: se saldría por la derecha. */}
            {at(month.iso) < 91 && month.label}
          </span>
        ))}

        {/* Hoy, en su propio renglón: junto a los meses taparía el que toque. */}
        <span
          className="absolute top-5 bottom-0 w-px bg-accent"
          style={{ insetInlineStart: `${at(today)}%` }}
        >
          <span className="-translate-x-1/2 absolute top-0 whitespace-nowrap rounded-sm bg-accent px-1.5 font-[560] text-on-accent text-xs">
            Hoy
          </span>
        </span>

        {/* Lo planificado y lo avanzado */}
        <span
          className="absolute top-18 h-2 rounded-full bg-muted opacity-60"
          style={{ insetInlineStart: `${from}%`, inlineSize: `${Math.max(at(planned) - from, 0)}%` }}
        />
        <span
          className="absolute top-18 h-2 rounded-full bg-accent"
          style={{ insetInlineStart: `${from}%`, inlineSize: `${Math.max(done - from, 0)}%` }}
        />

        {/* El tramo previsto */}
        {p80 && (
          <span
            className={cx("absolute top-[4.6875rem] h-0.5", tone)}
            style={{
              insetInlineStart: `${at(projected_finish)}%`,
              inlineSize: `${at(p80) - at(projected_finish)}%`,
            }}
          />
        )}
        {p80 && (
          <span
            className={cx("absolute top-[4.375rem] h-3 w-0.5", tone)}
            style={{ insetInlineStart: `${at(p80)}%` }}
          >
            <span
              className={cx(
                "absolute top-5 whitespace-nowrap text-ink-2 text-xs",
                at(p80) > 90 ? "end-0" : "-translate-x-1/2",
              )}
            >
              {dayMonth(p80)}
            </span>
          </span>
        )}
        <span
          className={cx(
            "-translate-x-1/2 absolute top-[4.25rem] size-4 rounded-full border-2 border-surface",
            tone,
          )}
          style={{ insetInlineStart: `${at(projected_finish)}%` }}
        />
        <span
          className={cx(
            "absolute top-[5.625rem] whitespace-nowrap font-[600] text-xs",
            anchor(at(projected_finish)),
          )}
          style={{ insetInlineStart: `${at(projected_finish)}%` }}
        >
          {dayMonth(projected_finish)}
        </span>

        {/* La fecha comprometida */}
        {target_end && (
          <span
            className="absolute top-10 h-10 w-0.5 bg-ink"
            style={{ insetInlineStart: `${at(target_end)}%` }}
          >
            <svg
              width="11"
              height="8"
              viewBox="0 0 11 8"
              className="absolute start-0.5 top-0"
              aria-hidden="true"
            >
              <path d="M0 0h11L8 4l3 4H0Z" fill="var(--ink)" />
            </svg>
            <span className="absolute end-1.5 top-0 whitespace-nowrap text-xs">{dayMonth(target_end)}</span>
          </span>
        )}
      </div>

      {/* Los hitos */}
      {dated.map((item) => (
        <Tip key={item.key} text={milestoneText(item, today)}>
          <Link
            to={`/projects/${summary.id}/plan?item=${item.key}`}
            aria-label={item.title}
            className="-translate-x-1/2 absolute top-28 grid size-6 place-items-center rounded-full hover:bg-hover"
            style={{ insetInlineStart: `${at(item.date)}%` }}
          >
            <i
              className={cx(
                "size-2.5 rotate-45 rounded-[2px] border-2",
                item.status === "DONE"
                  ? "border-good bg-good"
                  : item.date < today
                    ? "border-critical bg-critical"
                    : "border-ink bg-surface",
              )}
            />
          </Link>
        </Tip>
      ))}
    </div>
  );
}

function milestoneText({ date, ...item }: MilestoneOut & { date: string }, today: string): string {
  if (item.status === "DONE") return `${item.title}: cumplido (previsto el ${dayMonth(date)})`;
  const late = date < today ? `debía estar el ${dayMonth(date)}` : dayMonth(date);
  const risk =
    item.delay_probability === null ? "" : `, probabilidad de retraso: ${chance(item.delay_probability)}`;
  return `${item.title}: ${TASK_STATUS[item.status].toLowerCase()}, ${late}${risk}`;
}

function describe(summary: ProjectSummaryOut): string {
  const parts = [
    summary.start_date && `Empezó el ${shortDate(summary.start_date)}`,
    summary.target_end && `comprometido para el ${shortDate(summary.target_end)}`,
    summary.projected_finish && `previsto para el ${shortDate(summary.projected_finish)}`,
    summary.finish_p80 && `con un 80${NBSP}% de confianza antes del ${shortDate(summary.finish_p80)}`,
  ];
  return parts.filter(Boolean).join(", ");
}
