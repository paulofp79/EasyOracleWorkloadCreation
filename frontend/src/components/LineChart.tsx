import { useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import { clock, fmtNum, niceMax, timeTicks } from "../lib/chart";

export type Series = [number, number][];          // [epoch seconds, value]

const M = { top: 8, right: 10, bottom: 20, left: 46 };

/**
 * One series over time, as an SVG line (or bars, for counts like errors). The y axis starts at 0.
 * Hover or arrow keys move a crosshair that snaps to the nearest sample; the tooltip shows its value and
 * the server clock (`offset`: the server's UTC offset in seconds, the clock charbench prints).
 */
export default function LineChart({ data, label, unit = "", color = "var(--s1)", height = 180, offset, kind = "line",
  compact = false, domain }: {
  data: Series; label: string; unit?: string; color?: string; height?: number; offset: number;
  kind?: "line" | "bars"; compact?: boolean; domain?: [number, number];
}) {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(600);
  const [hover, setHover] = useState<number | null>(null);
  const fade = `fade${useId().replace(/:/g, "")}`;

  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    setWidth(el.clientWidth || 600);
    const ro = new ResizeObserver(() => setWidth(el.clientWidth || 600));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const m = compact ? { top: 4, right: 4, bottom: 4, left: 4 } : M;
  const w = Math.max(40, width - m.left - m.right);
  const h = Math.max(20, height - m.top - m.bottom);
  const t0 = domain?.[0] ?? data[0]?.[0] ?? 0;
  const t1 = Math.max(t0 + 1, domain?.[1] ?? data[data.length - 1]?.[0] ?? 1);
  const ymax = useMemo(() => niceMax(data.reduce((mx, p) => Math.max(mx, p[1]), 0)), [data]);
  const x = (t: number) => m.left + ((t - t0) / (t1 - t0)) * w;
  const y = (v: number) => m.top + h - (v / ymax.max) * h;

  // At most ~2 drawn samples per pixel: average for lines, sum for bars (the tooltip uses raw samples).
  const drawn = useMemo(() => {
    const per = Math.max(1, Math.ceil(data.length / (w * 2)));
    if (per === 1) return data;
    const out: Series = [];
    for (let i = 0; i < data.length; i += per) {
      const chunk = data.slice(i, i + per);
      const sum = chunk.reduce((s, p) => s + p[1], 0);
      out.push([chunk[chunk.length - 1][0], kind === "bars" ? sum : sum / chunk.length]);
    }
    return out;
  }, [data, w, kind]);

  const path = useMemo(() => {
    if (kind !== "line" || !drawn.length) return { line: "", area: "" };
    let line = "";
    let prev: number | null = null;
    for (const [t, v] of drawn) {             // break the line where samples are missing for > 5 s
      line += `${prev === null || t - prev > 5 ? "M" : "L"}${x(t).toFixed(1)},${y(v).toFixed(1)}`;
      prev = t;
    }
    const area = drawn.length > 1 && !/.M/.test(line)       // one unbroken run: fill under it
      ? `${line}L${x(drawn[drawn.length - 1][0]).toFixed(1)},${y(0)}L${x(drawn[0][0]).toFixed(1)},${y(0)}Z`
      : "";
    return { line, area };
  }, [drawn, kind, t0, t1, w, h, ymax.max]);   // eslint-disable-line react-hooks/exhaustive-deps

  const nearest = (t: number) => {
    let lo = 0, hi = data.length - 1;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (data[mid][0] < t) lo = mid + 1; else hi = mid;
    }
    if (lo > 0 && Math.abs(data[lo - 1][0] - t) <= Math.abs(data[lo][0] - t)) lo -= 1;
    return lo;
  };
  const onMove = (e: React.PointerEvent<SVGSVGElement>) => {
    if (!data.length) return;
    const r = e.currentTarget.getBoundingClientRect();
    const t = t0 + ((e.clientX - r.left - m.left) / w) * (t1 - t0);
    setHover(nearest(t));
  };
  const onKey = (e: React.KeyboardEvent) => {
    if (!data.length) return;
    const step = e.shiftKey ? 10 : 1;
    if (e.key === "ArrowLeft") setHover((i) => Math.max(0, (i ?? data.length - 1) - step));
    else if (e.key === "ArrowRight") setHover((i) => Math.min(data.length - 1, (i ?? data.length - 1) + step));
    else if (e.key === "Home") setHover(0);
    else if (e.key === "End") setHover(data.length - 1);
    else if (e.key === "Escape") setHover(null);
    else return;
    e.preventDefault();
  };
  useEffect(() => { if (hover !== null && hover >= data.length) setHover(null); }, [data.length, hover]);

  const hp = hover !== null ? data[hover] : null;
  const ticks = compact ? [] : timeTicks(t0, t1, offset, Math.max(2, Math.floor(w / 90)));
  const barW = kind === "bars" && drawn.length > 1 ? Math.max(1, (w / ((t1 - t0) || 1)) * (drawn[1][0] - drawn[0][0]) - 1) : 2;
  const last = data[data.length - 1];

  return (
    <div className="chart" ref={box} style={{ height }}>
      <svg width={width} height={height} role="img" tabIndex={0}
           aria-label={`${label}: ${data.length} samples${last ? `, latest ${fmtNum(last[1])}${unit} at ${clock(last[0], offset)}` : ""}, peak ${fmtNum(ymax.peak)}${unit}`}
           onPointerMove={onMove} onPointerLeave={() => setHover(null)} onKeyDown={onKey} onBlur={() => setHover(null)}>
        {!compact && ymax.ticks.map((v) => (
          <g key={v}>
            <line x1={m.left} x2={m.left + w} y1={y(v)} y2={y(v)} className={v === 0 ? "chart-axis" : "chart-grid"} />
            <text x={m.left - 6} y={y(v)} dy="0.32em" textAnchor="end" className="chart-tick">{fmtNum(v)}</text>
          </g>
        ))}
        {compact && <line x1={m.left} x2={m.left + w} y1={y(0)} y2={y(0)} className="chart-axis" />}
        {ticks.map((t) => (
          <text key={t} x={x(t)} y={height - 5} textAnchor="middle" className="chart-tick">{clock(t, offset, t1 - t0 < 600)}</text>
        ))}
        {kind === "line" ? (
          <>
            <defs>
              <linearGradient id={fade} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={color} stopOpacity={compact ? 0.32 : 0.45} />
                <stop offset="100%" stopColor={color} stopOpacity={0.04} />
              </linearGradient>
            </defs>
            {path.area && <path d={path.area} fill={`url(#${fade})`} />}
            <path d={path.line} fill="none" stroke={color} strokeWidth={compact ? 1.5 : 2} strokeLinejoin="round" strokeLinecap="round" />
          </>
        ) : (
          drawn.filter((p) => p[1] > 0).map(([t, v]) => (
            <rect key={t} x={x(t) - barW / 2} y={y(v)} width={barW} height={Math.max(1, y(0) - y(v))} rx={Math.min(2, barW / 2)} fill={color} />
          ))
        )}
        {hp && (
          <g pointerEvents="none">
            <line x1={x(hp[0])} x2={x(hp[0])} y1={m.top} y2={m.top + h} className="chart-crosshair" />
            <circle cx={x(hp[0])} cy={y(hp[1])} r={4} fill={color} stroke="var(--surface)" strokeWidth={2} />
          </g>
        )}
      </svg>
      {hp && (
        <div className="chart-tip" role="status"
             style={{ left: Math.min(Math.max(x(hp[0]), 60), width - 60), top: compact ? 0 : m.top }}>
          <strong>{fmtNum(hp[1])}{unit}</strong> <span className="muted">{label}</span>
          <div className="muted mono">{clock(hp[0], offset, true)}</div>
        </div>
      )}
    </div>
  );
}
