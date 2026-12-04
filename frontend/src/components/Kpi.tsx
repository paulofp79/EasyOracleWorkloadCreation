import type { ReactNode } from "react";

export type KpiTone = "ok" | "fail" | "warn" | "accent";

/** HotBlocks-style KPI tile: small grey label, big value, one grey detail line. */
export function Kpi({ label, value, detail, tone, small, title }: {
  label: string; value: ReactNode; detail?: ReactNode; tone?: KpiTone; small?: boolean; title?: string;
}) {
  return (
    <div className="kpi" title={title}>
      <div className="k">{label}</div>
      <div className={["v", small ? "small" : "", tone ?? ""].filter(Boolean).join(" ")}>{value}</div>
      {detail !== undefined && <div className="d">{detail}</div>}
    </div>
  );
}

export function Kpis({ children }: { children: ReactNode }) {
  return <div className="kpis">{children}</div>;
}

/** "+12.3%" style change from a to b, coloured: higher is good unless lowerIsBetter. */
export function Delta({ a, b, lowerIsBetter = false, pct = true }: {
  a: number | null | undefined; b: number | null | undefined; lowerIsBetter?: boolean; pct?: boolean;
}) {
  if (a == null || b == null) return <span>—</span>;
  const d = b - a;
  if (d === 0) return <span>no change</span>;
  const good = lowerIsBetter ? d < 0 : d > 0;
  const round = (x: number) => (Math.abs(x) >= 100 ? Math.round(x) : Math.round(x * 10) / 10);
  const text = pct && a !== 0 ? `${d > 0 ? "+" : ""}${round((d / Math.abs(a)) * 100)}%` : `${d > 0 ? "+" : ""}${round(d)}`;
  return <span className={good ? "ok" : "fail"}>{text}</span>;
}
