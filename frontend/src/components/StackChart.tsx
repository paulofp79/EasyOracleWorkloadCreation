import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { clock, fmtNum, niceMax, timeTicks } from "../lib/chart";

export interface Layer {
  key: string;
  label: string;
  color: string;
  values: number[];             // one value per entry of `t`
}

const FULL = { top: 22, right: 12, bottom: 22, left: 46 };
const MINI = { top: 6, right: 4, bottom: 4, left: 34 };
const GAP_S = 5;                // a sample more than this many seconds after the previous one starts a new run

/**
 * Stacked areas over time (the first layer at the bottom), in the HotBlocks style: solid layered fills split by a
 * thin surface line, a legend of dots above the plot (click to hide or show a layer), the unit over the y axis
 * and an optional dashed `overlay` line in the text colour, on the same axis. Hover or arrow keys move a
 * crosshair; the tooltip lists every layer, the total and the overlay.
 *
 * `mini` draws a small multiple: no legend, unit or time axis, and only the top of the y axis labelled. `suffix`
 * follows values in the tooltip.
 */
export default function StackChart({ t, layers, overlay, unit, label, offset, domain, height = 230, mini = false,
  suffix = "" }: {
  t: number[]; layers: Layer[]; overlay?: { label: string; values: number[] }; unit: string; label: string;
  offset: number; domain?: [number, number]; height?: number; mini?: boolean; suffix?: string;
}) {
  const M = mini ? MINI : FULL;
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(600);
  const [hover, setHover] = useState<number | null>(null);
  const [hidden, setHidden] = useState<Set<string>>(new Set());

  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    setWidth(el.clientWidth || 600);
    const ro = new ResizeObserver(() => setWidth(el.clientWidth || 600));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  useEffect(() => { if (hover !== null && hover >= t.length) setHover(null); }, [t.length, hover]);

  const shown = useMemo(() => layers.filter((l) => !hidden.has(l.key)), [layers, hidden]);
  const w = Math.max(40, width - M.left - M.right);
  const h = Math.max(20, height - M.top - M.bottom);
  const t0 = domain?.[0] ?? t[0] ?? 0;
  const t1 = Math.max(t0 + 1, domain?.[1] ?? t[t.length - 1] ?? 1);

  // Cumulative tops of the shown layers, averaged down to at most ~1 drawn sample per 2 px.
  const drawn = useMemo(() => {
    const per = Math.max(1, Math.ceil(t.length / (w / 2)));
    const ts: number[] = [];
    const tops: number[][] = shown.map(() => []);
    const over: number[] = [];
    for (let i = 0; i < t.length; i += per) {
      const end = Math.min(t.length, i + per);
      ts.push(t[end - 1]);
      let acc = 0;
      shown.forEach((l, k) => {
        let s = 0;
        for (let j = i; j < end; j++) s += l.values[j] ?? 0;
        acc += s / (end - i);
        tops[k].push(acc);
      });
      if (overlay) {
        let s = 0;
        for (let j = i; j < end; j++) s += overlay.values[j] ?? 0;
        over.push(s / (end - i));
      }
    }
    return { ts, tops, over, gap: GAP_S * per };
  }, [t, shown, overlay, w]);

  const peak = useMemo(() => {     // from the raw samples, so the hover markers stay inside the axis
    let p = 0;
    for (let i = 0; i < t.length; i++) {
      let s = 0;
      for (const l of shown) s += l.values[i] ?? 0;
      p = Math.max(p, s, overlay?.values[i] ?? 0);
    }
    return p;
  }, [t, shown, overlay]);
  const ymax = niceMax(peak);
  const x = (v: number) => M.left + ((v - t0) / (t1 - t0)) * w;
  const y = (v: number) => M.top + h - (v / ymax.max) * h;

  // Runs of consecutive samples (a gap of more than GAP_S seconds breaks the areas and the overlay).
  const runs = useMemo(() => {
    const out: [number, number][] = [];
    let s = 0;
    for (let i = 1; i <= drawn.ts.length; i++) {
      if (i === drawn.ts.length || drawn.ts[i] - drawn.ts[i - 1] > drawn.gap) { out.push([s, i]); s = i; }
    }
    return out;
  }, [drawn]);

  const pts = (vals: number[], a: number, b: number, rev = false) => {
    const idx = Array.from({ length: b - a }, (_, k) => (rev ? b - 1 - k : a + k));
    return idx.map((i) => `${x(drawn.ts[i]).toFixed(1)},${y(vals[i]).toFixed(1)}`).join("L");
  };
  const areaPath = (k: number) => runs.map(([a, b]) => {
    const top = pts(drawn.tops[k], a, b);
    const bottom = k === 0
      ? `${x(drawn.ts[b - 1]).toFixed(1)},${y(0)}L${x(drawn.ts[a]).toFixed(1)},${y(0)}`
      : pts(drawn.tops[k - 1], a, b, true);
    return `M${top}L${bottom}Z`;
  }).join("");
  const linePath = (vals: number[]) => runs.map(([a, b]) => `M${pts(vals, a, b)}`).join("");

  const nearest = (v: number) => {
    let lo = 0, hi = t.length - 1;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (t[mid] < v) lo = mid + 1; else hi = mid;
    }
    if (lo > 0 && Math.abs(t[lo - 1] - v) <= Math.abs(t[lo] - v)) lo -= 1;
    return lo;
  };
  const onMove = (e: React.PointerEvent<SVGSVGElement>) => {
    if (!t.length) return;
    const r = e.currentTarget.getBoundingClientRect();
    setHover(nearest(t0 + ((e.clientX - r.left - M.left) / w) * (t1 - t0)));
  };
  const onKey = (e: React.KeyboardEvent) => {
    if (!t.length) return;
    const step = e.shiftKey ? 10 : 1;
    if (e.key === "ArrowLeft") setHover((i) => Math.max(0, (i ?? t.length - 1) - step));
    else if (e.key === "ArrowRight") setHover((i) => Math.min(t.length - 1, (i ?? t.length - 1) + step));
    else if (e.key === "Home") setHover(0);
    else if (e.key === "End") setHover(t.length - 1);
    else if (e.key === "Escape") setHover(null);
    else return;
    e.preventDefault();
  };
  const toggle = (key: string) => setHidden((s) => {
    const n = new Set(s);
    if (n.has(key)) n.delete(key); else if (n.size < layers.length - 1) n.add(key);   // keep one layer
    return n;
  });

  const ticks = mini ? [] : timeTicks(t0, t1, offset, Math.max(2, Math.floor(w / 95)));
  const yTicks = mini ? [0, ymax.max] : ymax.ticks;
  const total = (i: number) => shown.reduce((s, l) => s + (l.values[i] ?? 0), 0);
  const hx = hover !== null ? x(t[hover]) : 0;
  const last = t.length - 1;
  const tipLeft = hx > M.left + w * 0.62;

  return (
    <div className="stack-chart">
      {!mini && (layers.length > 1 || overlay) && (
        <div className="chart-legend" role="group" aria-label={`${label} series`}>
          {layers.map((l) => (
            <button key={l.key} type="button" className={hidden.has(l.key) ? "off" : ""} aria-pressed={!hidden.has(l.key)}
                    disabled={layers.length < 2} title={layers.length > 1 ? "Show or hide" : undefined} onClick={() => toggle(l.key)}>
              <i className="dot" style={{ background: l.color }} />{l.label}
            </button>
          ))}
          {overlay && <span className="legend-overlay"><i className="dash" />{overlay.label}</span>}
        </div>
      )}
      <div className="chart" ref={box} style={{ height }}>
        <svg width={width} height={height} role="img" tabIndex={0}
             aria-label={`${label}: ${t.length} samples${last >= 0 ? `, latest ${fmtNum(total(last))} ${unit} at ${clock(t[last], offset)}` : ""}, peak ${fmtNum(peak)} ${unit}`}
             onPointerMove={onMove} onPointerLeave={() => setHover(null)} onKeyDown={onKey} onBlur={() => setHover(null)}>
          {!mini && <text x={2} y={10} className="chart-unit">{unit}</text>}
          {yTicks.map((v) => (
            <g key={v}>
              <line x1={M.left} x2={M.left + w} y1={y(v)} y2={y(v)} className={v === 0 ? "chart-axis" : "chart-grid"} />
              {(!mini || v > 0) && (
                <text x={M.left - (mini ? 5 : 8)} y={y(v)} dy={mini ? "0.7em" : "0.32em"} textAnchor="end"
                      className="chart-tick">{fmtNum(v)}</text>
              )}
            </g>
          ))}
          {ticks.map((v) => (
            <text key={v} x={x(v)} y={height - 5} textAnchor="middle" className="chart-tick">{clock(v, offset, t1 - t0 < 600)}</text>
          ))}
          {shown.map((l, k) => (
            <path key={l.key} d={areaPath(k)} fill={l.color} className={`stack-area${shown.length === 1 ? " single" : ""}`} />
          ))}
          {shown.length > 0 && (
            <path d={linePath(drawn.tops[shown.length - 1])} fill="none" stroke={shown[shown.length - 1].color}
                  className="stack-edge" />
          )}
          {overlay && <path d={linePath(drawn.over)} fill="none" className="chart-overlay" />}
          {hover !== null && (
            <g pointerEvents="none">
              <line x1={hx} x2={hx} y1={M.top} y2={M.top + h} className="chart-crosshair" />
              {shown.map((l, k) => {
                const top = shown.slice(0, k + 1).reduce((s, m) => s + (m.values[hover] ?? 0), 0);
                return <circle key={l.key} cx={hx} cy={y(top)} r={mini ? 3.5 : 4} fill={l.color} stroke="var(--surface)" strokeWidth={2} />;
              })}
            </g>
          )}
        </svg>
        {hover !== null && (
          <div className={`chart-tip stack-tip${mini ? " mini" : ""}`} role="status"
               style={{ left: tipLeft ? undefined : hx + 12, right: tipLeft ? width - hx + 12 : undefined, top: M.top }}>
            <div className="tip-time mono">{clock(t[hover], offset, true)}</div>
            {[...shown].reverse().map((l) => (
              <div key={l.key} className="tip-row"><i className="dot" style={{ background: l.color }} />
                <span className="tip-label">{l.label}</span><strong>{fmtNum(l.values[hover] ?? 0)}{suffix}</strong></div>
            ))}
            {shown.length > 1 && (
              <div className="tip-row tip-total"><span className="tip-label">Total</span><strong>{fmtNum(total(hover))}{suffix}</strong></div>
            )}
            {overlay && (
              <div className="tip-row"><i className="dash" /><span className="tip-label">{overlay.label}</span>
                <strong>{fmtNum(overlay.values[hover] ?? 0)}{suffix}</strong></div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
