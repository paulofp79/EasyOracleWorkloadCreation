/** Small helpers for the throughput charts (no chart library: the UI ships prebuilt and offline). */

const NUM = new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 });

export function fmtNum(v: number): string {
  if (Math.abs(v) >= 100_000) return `${NUM.format(Math.round(v / 1000))}k`;
  return NUM.format(Math.abs(v) >= 100 ? Math.round(v) : v);
}

/** Server wall clock (the time charbench prints): epoch seconds + the server's UTC offset. */
export function clock(t: number, offset: number, seconds = false): string {
  return new Date((t + offset) * 1000).toISOString().slice(11, seconds ? 19 : 16);
}

/** A round top for the y axis and 3–5 grid values from 0. */
export function niceMax(peak: number): { max: number; ticks: number[]; peak: number } {
  if (!(peak > 0)) return { max: 1, ticks: [0, 1], peak: 0 };
  const raw = peak / 4;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((f) => f * mag).find((s) => s >= raw) ?? 10 * mag;
  const max = Math.ceil((peak * 1.05) / step) * step;
  const ticks: number[] = [];
  for (let v = 0; v <= max + step / 2; v += step) ticks.push(Math.round(v * 1000) / 1000);
  return { max, ticks, peak };
}

const STEPS = [5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 14400, 21600, 43200, 86400];

/** Time ticks on round server-clock values, at most `count` of them. */
export function timeTicks(t0: number, t1: number, offset: number, count: number): number[] {
  const span = Math.max(1, t1 - t0);
  const step = STEPS.find((s) => span / s <= count) ?? 86400;
  const out: number[] = [];
  for (let t = Math.ceil((t0 + offset) / step) * step - offset; t <= t1; t += step) out.push(t);
  return out;
}

/** Column `name` of stats rows as [t, value] pairs. */
export function column(columns: string[], points: number[][], name: string): [number, number][] {
  const i = columns.indexOf(name);
  return i < 0 ? [] : points.map((p) => [p[0], p[i] ?? 0]);
}

export function mean(values: number[]): number {
  return values.length ? values.reduce((a, b) => a + b, 0) / values.length : 0;
}
