import type { SeriesPoint } from "@/api/schema";

/** La forma de las últimas semanas, sin ejes: acompaña a una cifra que ya está escrita. */
export function Spark({
  series,
  width = 72,
  height = 26,
}: {
  series: readonly Pick<SeriesPoint, "value">[];
  width?: number;
  height?: number;
}) {
  const values = series.map((point) => point.value ?? null);
  const known = values.filter((value) => value !== null);
  if (known.length < 2) return null;
  const [low, high] = [Math.min(...known), Math.max(...known)];
  const x = (index: number) => 4 + (index / (values.length - 1)) * (width - 8);
  const y = (value: number) =>
    high === low ? height / 2 : 4 + (1 - (value - low) / (high - low)) * (height - 8);
  let path = "";
  let last: [number, number] | null = null;
  values.forEach((value, index) => {
    if (value === null) {
      last = null;
      return;
    }
    const point: [number, number] = [x(index), y(value)];
    path += `${last ? "L" : "M"}${point[0].toFixed(1)} ${point[1].toFixed(1)}`;
    last = point;
  });
  const end = last as [number, number] | null;
  return (
    <svg width={width} height={height} aria-hidden="true" className="shrink-0 overflow-visible">
      <path
        d={path}
        fill="none"
        stroke="var(--line-2)"
        strokeWidth="1.75"
        strokeLinejoin="round"
        strokeLinecap="round"
      />
      {end && (
        <circle
          cx={end[0]}
          cy={end[1]}
          r="3"
          fill="var(--accent)"
          stroke="var(--surface)"
          strokeWidth="1.5"
        />
      )}
    </svg>
  );
}
