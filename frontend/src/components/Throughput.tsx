import { useMemo, useState } from "react";
import type { Stats } from "../api/client";
import { useStats } from "../hooks/useStats";
import { clock, column, fmtNum, mean } from "../lib/chart";
import { Kpi, Kpis } from "./Kpi";
import LineChart from "./LineChart";

type Metric = "tps" | "tpm" | "users" | "errors";
const METRICS: { key: Metric; label: string; title: string }[] = [
  { key: "tps", label: "TPS", title: "Transactions per second" },
  { key: "tpm", label: "TPM", title: "Transactions in the last minute" },
  { key: "users", label: "Users", title: "Active sessions" },
  { key: "errors", label: "Errors", title: "Failed transactions per second" },
];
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
          <div className="chart-title small muted">{m.title}{pdb ? "" : ", all PDBs added up"}</div>
          <LineChart data={col(metric)} label={m.label} offset={off} domain={domain} height={compact ? 150 : 200}
                     kind={metric === "errors" ? "bars" : "line"} color={metric === "errors" ? "var(--critical)" : "var(--s1)"} />
          {resp.length > 0 && (
            <>
              <div className="chart-title small muted" style={{ marginTop: 10 }}>
                Average response time by transaction (ms){pdb ? "" : ", weighted by each PDB's TPS"}
              </div>
              <div className="multiples">
                {resp.map((n) => {
                  const series = col(n);
                  const latest = series.length ? series[series.length - 1][1] : 0;
                  return (
                    <div key={n} className="multiple">
                      <div className="multiple-head">
                        <span title={stats.labels[n] ?? n}><strong>{n}</strong> <span className="muted">{stats.labels[n] ?? ""}</span></span>
                        <span className="mono">{fmtNum(latest)} ms</span>
                      </div>
                      <LineChart data={series} label={`${n} response time`} unit=" ms" offset={off} domain={domain}
                                 height={56} compact />
                    </div>
                  );
                })}
              </div>
              {idle.length > 0 && <p className="muted small">No transactions of {idle.join(", ")} (disabled in this run).</p>}
            </>
          )}
        </>
      )}
    </>
  );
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
