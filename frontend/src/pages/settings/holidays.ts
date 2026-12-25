// Festivos: se pegan de cualquier sitio (un correo, el calendario laboral, una hoja) y se
// reconocen las fechas; lo demás se ignora.
import { fromDay, toDay } from "@/lib/dates";
import { fold } from "@/lib/format";

const MONTHS = "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre";
const MONTH_KEYS = MONTHS.split(" ").map((name) => name.slice(0, 3));
const ANY = new RegExp(
  [
    String.raw`(?<iso>\d{4}-\d{1,2}-\d{1,2})`,
    String.raw`(?<day>\d{1,2})[/.-](?<month>\d{1,2})[/.-](?<year>\d{4}|\d{2})(?!\d)`,
    String.raw`(?<named>\d{1,2})\s+(?:de\s+)?(?<name>[a-z]{3,10})\.?(?:\s+(?:de\s+|del\s+)?(?<of>\d{4}))?`,
  ]
    .map((one) => `(?:${one})`)
    .join("|"),
  "g",
);

function dayOf(year: number, month: number, day: number): string | null {
  const pad = (value: number) => String(value).padStart(2, "0");
  const iso = `${year}-${pad(month)}-${pad(day)}`;
  if (month < 1 || month > 12 || day < 1 || day > 31 || year < 2000 || year > 2100) return null;
  // El 31 de abril acaba en mayo: no era una fecha.
  return fromDay(toDay(iso)) === iso ? iso : null;
}

/**
 * Las fechas que hay en un texto, sin repetir y en orden. Las que no dicen el año son de `year`
 * o del que se acabe de nombrar: «Festivos de 2027: 1 de enero, 6 de enero».
 */
export function daysIn(text: string, year: number): string[] {
  const found = new Set<string>();
  const plain = fold(text);
  let current = year;
  let last = 0;
  for (const match of plain.matchAll(ANY)) {
    const between = plain.slice(last, match.index).match(/\b(20\d{2})\b/g);
    if (between) current = Number(between.at(-1));
    last = match.index + match[0].length;
    const { iso, day, month, year: own, named, name, of } = match.groups ?? {};
    let value: string | null = null;
    if (iso) {
      const [y = 0, m = 0, d = 0] = iso.split("-").map(Number);
      value = dayOf(y, m, d);
    } else if (day) {
      value = dayOf(Number(own) + (own?.length === 2 ? 2000 : 0), Number(month), Number(day));
    } else {
      const index = MONTH_KEYS.indexOf(name?.slice(0, 3) ?? "");
      if (index >= 0 && MONTHS.includes(name ?? "?")) {
        if (of) current = Number(of);
        value = dayOf(current, index + 1, Number(named));
      }
    }
    if (value) found.add(value);
  }
  return [...found].sort();
}
