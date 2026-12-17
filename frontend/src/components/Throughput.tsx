import { useMemo, useState } from "react";
import type { Stats } from "../api/client";
import { useStats } from "../hooks/useStats";
import { clock, column, fmtNum, mean } from "../lib/chart";
import { Kpi, Kpis } from "./Kpi";
import StackChart, { type Layer } from "./StackChart";

type Metric = "tps" | "tpm" | "users" | "errors";
const METRICS: { key: Metric; label: string; title: string }[] = [
  { key: "tps", label: "TPS", title: "Transactions per second" },
  { key: "tpm", label: "TPM", title: "Transactions in the last minute" },
  { key: "users", label: "Users", title: "Active sessions" },
  { key: "errors", label: "Errors", title: "Failed transactions per second" },
];
const UNITS: Record<Metric, string> = { tps: "TPS", tpm: "TPM", users: "Sessions", errors: "Errors/s" };
const SLOTS = 8;                // categorical colours; a 9th PDB and later fold into "Other"

const WINDOWS: { s: number; label: string }[] = [{ s: 0, label: "All" }, { s: 900, label: "15 min" }, { s: 300, label: "5 min" }];
const TABLE_ROWS = 60;

/**
 * Live charts of charbench's per-second table: for the whole run (every PDB added up) or, with `pdb`,
 * for one PDB. Polls once a second while the run is live.
 */
export default function Throughput({ runId, pdb, live, compact = false }: {
  runId: string; pdb?: string; live: boolean; compact?: boolean;
}) {
  const path = pdb ? `/api/runs/${runId}/items/${encodeURIComponent(pdb)}/stats` : `/api/runs/${runId}/stats`;
  const { stats, error } = useStats(path, live);
  const [metric, setMetric] = useState<Metric>("tps");
  const [win, setWin] = useState(0);
  const [table, setTable] = useState(false);

  if (error && !stats) return <section className="card throughput"><p className="text-fail small">Charts: {error}</p></section>;
  if (!stats) return <section className="card throughput"><p className="muted small">Loading throughput…</p></section>;
  if (!stats.available) return null;
  return (
    <section className={`card throughput${compact ? " compact" : ""}`} aria-label={pdb ? `Throughput of ${pdb}` : "Throughput of the run"}>
      <div className="card-head">
        <h2>{pdb ? "Throughput" : "Throughput, all PDBs"}</h2>
        <span className="sub">
          {stats.live ? <span className="live-dot">● live</span> : "from the charbench logs"}
          {!pdb && stats.pdbs ? ` · ${stats.pdbs} PDB(s) reporting` : ""}
        </span>
      </div>
      {stats.points.length === 0 ? (
        <p className="muted small">
          {stats.live ? "Waiting for the first charbench lines (the connection check runs first)…"
            : "No charbench figures in the logs of this run."}
        </p>
      ) : (
        <Body stats={stats} compact={compact} pdb={pdb} metric={metric} setMetric={setMetric} win={win} setWin={setWin}
              table={table} setTable={setTable} />
      )}
    </section>
  );
}

function Body({ stats, compact, pdb, metric, setMetric, win, setWin, table, setTable }: {
  stats: Stats; compact: boolean; pdb?: string; metric: Metric; setMetric: (m: Metric) => void;
  win: number; setWin: (s: number) => void; table: boolean; setTable: (b: boolean) => void;
}) {
  const { columns, points, utc_offset_s: off } = stats;
  const lastT = points[points.length - 1][0];
  const shown = useMemo(() => (win ? points.filter((p) => p[0] > lastT - win) : points), [points, win, lastT]);
  const domain: [number, number] = [win ? Math.max(points[0][0], lastT - win) : points[0][0], lastT];
  const col = (name: string, rows = shown) => column(columns, rows, name);

  const tps = column(columns, points, "tps").map((p) => p[1]);
  const now = points[points.length - 1];
  const at = (name: string) => now[columns.indexOf(name)] ?? 0;
  const active = tps.filter((v) => v > 0);
  const errorsTotal = column(columns, points, "errors").reduce((s, p) => s + p[1], 0);
  const resp = stats.names.filter((n) => points.some((p) => (p[columns.indexOf(n)] ?? 0) > 0));
  const idle = stats.names.filter((n) => !resp.includes(n));
  const m = METRICS.find((x) => x.key === metric)!;
  const t = useMemo(() => shown.map((p) => p[0]), [shown]);
  const layers = useMemo(() => chartLayers(stats, shown, metric, !pdb), [stats, shown, metric, pdb]);
  const overlay = useMemo(() => metric === "tps"
    ? { label: "1-min average", values: trailingMean(column(columns, points, "tps"), 60).slice(points.length - shown.length) }
    : undefined, [metric, columns, points, shown.length]);
  // One colour per transaction (its place in charbench's header, so it never changes); each its own ms scale,
  // labelled at the top, so a fast transaction's trend is not flattened by a slow one.
  const respLayers: Layer[] = useMemo(() => resp.map((n) => {
    const k = stats.names.indexOf(n);
    return { key: n, label: n, color: k < SLOTS ? `var(--s${k + 1})` : "var(--other)", values: col(n).map((p) => p[1]) };
  }), [resp.join(), stats.names, shown]);   // eslint-disable-line react-hooks/exhaustive-deps
  const values = col(metric).map((p) => p[1]);
  const busy = values.filter((v) => v > 0);
  const meta = [
    `peak ${fmtNum(Math.max(0, ...values))}`,
    `average ${fmtNum(mean(busy))}${metric === "errors" ? "" : " while running"}`,
    layers.length > 1 ? `stacked by PDB${layers.length === SLOTS && (stats.by_pdb?.names.length ?? 0) > SLOTS ? ", 8th and later as Other" : ""}`
      : pdb ? "" : "all PDBs added up",
    "1-s samples",
  ].filter(Boolean).join(" · ");

  return (
    <>
      <Kpis>
        <Kpi label="TPS now" value={fmtNum(at("tps"))} tone="accent" detail={`at ${clock(now[0], off, true)}`} />
        <Kpi label="Peak TPS" value={fmtNum(Math.max(0, ...tps))} detail={`average ${fmtNum(mean(active))}`} />
        <Kpi label="TPM now" value={fmtNum(at("tpm"))} detail={`${fmtNum(tps.reduce((a, b) => a + b, 0))} transactions`} />
        {!compact && <Kpi label="Users" value={fmtNum(at("users"))} detail={pdb ? "active sessions" : `in ${at("pdbs")} PDB(s)`} />}
        <Kpi label="Errors" value={fmtNum(errorsTotal)} tone={errorsTotal ? "fail" : undefined} detail="failed transactions" />
      </Kpis>

      <div className="chart-bar">
        <div className="seg" role="group" aria-label="Measure">
          {METRICS.map((x) => (
            <button key={x.key} className={metric === x.key ? "on" : ""} aria-pressed={metric === x.key} title={x.title}
                    onClick={() => setMetric(x.key)}>{x.label}</button>
          ))}
        </div>
        <div className="seg" role="group" aria-label="Time window">
          {WINDOWS.map((x) => (
            <button key={x.s} className={win === x.s ? "on" : ""} aria-pressed={win === x.s} onClick={() => setWin(x.s)}>{x.label}</button>
          ))}
        </div>
        <span className="spacer" />
        <button className="linkbtn small" onClick={() => setTable(!table)} aria-expanded={table}>{table ? "Chart" : "Table"}</button>
      </div>

      {table ? (
        <StatsTable stats={stats} names={resp} />
      ) : (
        <>
          <div className="chart-head">
            <h3>{m.title}</h3>
            <span className="sub">{meta}</span>
          </div>
          <StackChart t={t} layers={layers} overlay={overlay} unit={UNITS[metric]} label={m.title} offset={off}
                      domain={domain} height={compact ? 190 : 240} />
          {resp.length > 0 && (
            <>
              <div className="chart-head" style={{ marginTop: 14 }}>
                <h3>Average response time by transaction</h3>
                <span className="sub">ms{pdb ? "" : " · weighted by each PDB's TPS"}</span>
              </div>
              <div className="multiples">
                {respLayers.map((l) => (
                  <div key={l.key} className="multiple">
                    <div className="multiple-head">
                      <span title={stats.labels[l.key] ?? l.key}>
                        <i className="dot" style={{ background: l.color }} /><strong>{l.key}</strong>{" "}
                        <span className="muted">{stats.labels[l.key] ?? ""}</span>
                      </span>
                      <span className="mono">{fmtNum(l.values[l.values.length - 1] ?? 0)} ms</span>
                    </div>
                    <StackChart t={t} layers={[l]} unit="ms" suffix=" ms" label={`${l.key} response time`} offset={off}
                                domain={domain} height={72} mini />
                  </div>
                ))}
              </div>
              {idle.length > 0 && <p className="muted small">No transactions of {idle.join(", ")} (disabled in this run).</p>}
            </>
          )}
        </>
      )}
    </>
  );
}

/** Mean of the samples of the last `span` seconds at each sample (fewer at the start of the run, not zeros). */
function trailingMean(series: [number, number][], span: number): number[] {
  const out: number[] = [];
  let lo = 0, sum = 0;
  for (let i = 0; i < series.length; i++) {
    sum += series[i][1];
    while (series[lo][0] <= series[i][0] - span) sum -= series[lo++][1];
    out.push(sum / (i - lo + 1));
  }
  return out;
}

/**
 * The layers of the main chart: for the whole run's TPS with two or more PDBs, one layer per PDB (in the order the
 * PDBs started, so a PDB keeps its colour while the run goes on; the 8th and later add up into "Other"); otherwise
 * the one measure.
 */
function chartLayers(stats: Stats, shown: number[][], metric: Metric, wholeRun: boolean): Layer[] {
  const by = stats.by_pdb;
  if (metric === "tps" && wholeRun && by && by.names.length > 1 && by.points.length) {
    const rows = new Map(by.points.map((r) => [r[0], r]));
    const own = by.names.length > SLOTS ? SLOTS - 1 : by.names.length;
    const layers: Layer[] = by.names.slice(0, own).map((n, k) => ({
      key: n, label: n, color: `var(--s${k + 1})`, values: shown.map((p) => rows.get(p[0])?.[k + 1] ?? 0),
    }));
    if (by.names.length > own) {
      layers.push({
        key: "__other", label: `Other (${by.names.length - own} PDBs)`, color: "var(--other)",
        values: shown.map((p) => (rows.get(p[0]) ?? []).slice(own + 1).reduce((a, b) => a + b, 0)),
      });
    }
    return layers;
  }
  const i = stats.columns.indexOf(metric);
  return [{ key: metric, label: METRICS.find((x) => x.key === metric)!.label,
            color: metric === "errors" ? "var(--critical)" : "var(--s1)", values: shown.map((p) => p[i] ?? 0) }];
}

function StatsTable({ stats, names }: { stats: Stats; names: string[] }) {
  const { columns, points, utc_offset_s: off } = stats;
  const cols = ["tps", "tpm", "errors", "users", ...(columns.includes("pdbs") ? ["pdbs"] : []), ...names];
  const rows = points.slice(-TABLE_ROWS).reverse();
  return (
    <div className="stats-table">
      <table className="grid-table dense">
        <thead><tr><th>Time</th>{cols.map((c) => <th key={c} className="num">{c.toUpperCase()}</th>)}</tr></thead>
        <tbody>
          {rows.map((p) => (
            <tr key={p[0]}>
              <td className="mono">{clock(p[0], off, true)}</td>
              {cols.map((c) => <td key={c} className="mono num">{fmtNum(p[columns.indexOf(c)] ?? 0)}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted small">Latest {rows.length} of {points.length} seconds; the full figures are in the charbench logs.</p>
    </div>
  );
}
