import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, fileUrl, type CompareCell, type Comparison, type ReportFormat, type RunStatus } from "../api/client";
import { Delta, Kpi, Kpis } from "../components/Kpi";
import { fmtTime, ItemBadge, RunBadge } from "../components/states";
import type { ItemState } from "../api/client";

function show(v: unknown): string {
  if (v === null || v === undefined || v === "") return "—";
  if (typeof v === "boolean") return v ? "yes" : "no";
  return String(v);
}

function delta(a: unknown, b: unknown): string {
  if (typeof a !== "number" || typeof b !== "number") return "";
  const d = Math.round((b - a) * 10) / 10;
  return d === 0 ? "=" : d > 0 ? `+${d}` : String(d);
}

function Cell({ c }: { c: CompareCell | null }) {
  if (!c) return <span className="muted">not in run</span>;
  return (
    <span className="cmp-cell">
      <ItemBadge state={c.state as ItemState} />
      {c.exit_code != null && <span className="mono small">exit {c.exit_code}</span>}
      {c.error_count ? <span className="mono small text-fail">{c.error_count} err</span> : null}
      {c.duration_s != null && <span className="mono small muted">{c.duration_s}s</span>}
      {c.tps != null && <span className="mono small">{c.tps} TPS</span>}
      {c.txns_failed ? <span className="mono small text-fail">{c.txns_failed} failed txns</span> : null}
    </span>
  );
}

function tpsChange(a: CompareCell | null, b: CompareCell | null): string {
  if (a?.tps == null || b?.tps == null) return "";
  const d = Math.round((b.tps - a.tps) * 100) / 100;
  const pct = a.tps ? ` (${d >= 0 ? "+" : ""}${Math.round((d / a.tps) * 1000) / 10}%)` : "";
  return `${d > 0 ? "+" : ""}${d}${pct}`;
}

const TOOL_NAME: Record<ReportFormat, string> = { pdf: "compareresults2pdf", txt: "results2txt" };

function SwingbenchReports({ a, b, sb }: { a: string; b: string; sb: Comparison["swingbench"] }) {
  const qc = useQueryClient();
  const [filter, setFilter] = useState("");
  const [picked, setPicked] = useState<string[]>(() => sb.pdbs.slice(0, 1));
  const shown = useMemo(() => sb.pdbs.filter((p) => p.toLowerCase().includes(filter.trim().toLowerCase())), [sb.pdbs, filter]);
  const reportM = useMutation({
    mutationFn: (format: ReportFormat) => api.compareReport(a, b, picked, format),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["compare", a, b] }),
  });
  const toggle = (p: string) => setPicked((cur) => (cur.includes(p) ? cur.filter((x) => x !== p) : [...cur, p]));
  const tooMany = picked.length > sb.max_pdbs;
  const missingTools = (Object.keys(TOOL_NAME) as ReportFormat[]).filter((f) => !sb.tools[f]);

  return (
    <section className="card" style={{ marginTop: "1rem" }}>
      <div className="page-head">
        <h2>Swingbench comparison report</h2>
      </div>
      <p className="muted small">
        Runs Swingbench's own <span className="mono">compareresults2pdf</span> or <span className="mono">results2txt</span>
        {" "}on the result files of run A and run B, one report per PDB
        (<span className="mono">-f A.xml,B.xml</span>; the same results charbench stores in <span className="mono">BENCHMARK_RESULTS</span>).
        Reports are kept in run B's directory under <span className="mono">compare/</span>.
      </p>
      {missingTools.length > 0 && (
        <p className="small text-warn">
          {missingTools.map((f) => TOOL_NAME[f]).join(" and ")} not found next to charbench. They ship with Swingbench 2.7
          (2025 builds) and later, and need JDK 17.
        </p>
      )}
      {sb.pdbs.length === 0 ? (
        <p className="muted">No PDB has a Swingbench result file in both runs.</p>
      ) : (
        <>
          <div className="bulkbar">
            <input placeholder="Filter PDBs" value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Filter PDBs" />
            <button className="btn btn-ghost-inline" type="button"
              onClick={() => setPicked(Array.from(new Set([...picked, ...shown])).slice(0, sb.max_pdbs))}>
              Pick shown (max {sb.max_pdbs})
            </button>
            <button className="btn btn-ghost-inline" type="button" onClick={() => setPicked([])}>Clear</button>
            <span className={`small ${tooMany ? "text-fail" : "muted"}`}>{picked.length} of {sb.pdbs.length} PDBs picked
              {tooMany && ` (at most ${sb.max_pdbs} per report)`}</span>
          </div>
          <div className="schema-picks" style={{ maxHeight: "12rem", overflow: "auto", marginBottom: ".75rem" }}>
            {shown.map((p) => (
              <label key={p} className="schema-pick mono small">
                <input type="checkbox" checked={picked.includes(p)} onChange={() => toggle(p)} /> {p}
              </label>
            ))}
          </div>
          <div className="bulkbar">
            {(["pdf", "txt"] as ReportFormat[]).map((f) => (
              <button key={f} className={`btn ${f === "pdf" ? "btn-primary" : ""}`} type="button"
                disabled={!picked.length || tooMany || !sb.tools[f] || reportM.isPending}
                onClick={() => reportM.mutate(f)}>
                {f === "pdf" ? "PDF report" : "Text report"} ({TOOL_NAME[f]})
              </button>
            ))}
            {reportM.isPending && <span className="muted small">Running {picked.length > 1 ? `${picked.length} reports, one after another` : "the report"}…</span>}
          </div>
        </>
      )}
      {reportM.error && <div className="error-box">{(reportM.error as Error).message}</div>}
      {reportM.data?.reports.map((r) => (
        <div key={`${r.pdb}-${r.format}`} style={{ marginTop: ".75rem" }}>
          <p className="small">
            <span className="mono">{r.pdb}</span>{" "}
            {r.ok ? <span className="text-ok">✓</span> : <span className="text-fail">✗ {r.error}</span>}{" "}
            {r.file && <a href={fileUrl(reportM.data.run_id, r.file)} target="_blank" rel="noreferrer">
              {r.format === "pdf" ? "Open PDF" : "Download text"}</a>}{" "}
            <a className="small muted" href={fileUrl(reportM.data.run_id, r.log)} target="_blank" rel="noreferrer">tool output</a>
          </p>
          {r.text && <pre className="log" style={{ minHeight: 0 }}>{r.text}</pre>}
        </div>
      ))}
      {sb.reports.length > 0 && (
        <details style={{ marginTop: ".75rem" }}>
          <summary>Saved reports ({sb.reports.length})</summary>
          <ul className="filelist">
            {sb.reports.map((r) => (
              <li key={r.file}>
                <a className="mono small" href={fileUrl(sb.report_run, r.file)} target="_blank" rel="noreferrer">
                  {r.pdb} ({r.format.toUpperCase()})</a>{" "}
                <span className="muted small">{fmtTime(new Date(r.mtime * 1000).toISOString())}</span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

function CompareKpis({ metrics }: { metrics: Comparison["metrics"] }) {
  const m = Object.fromEntries(metrics.map((x) => [x.key, x])) as Record<string, { a: unknown; b: unknown }>;
  const n = (k: string, side: "a" | "b") => (typeof m[k]?.[side] === "number" ? (m[k][side] as number) : null);
  const fmt = (v: number | null) => (v == null ? "—" : v.toLocaleString(undefined, { maximumFractionDigits: 1 }));
  const tile = (k: string, label: string, lowerIsBetter = false) => (
    <Kpi key={k} label={`${label}  A → B`} value={`${fmt(n(k, "a"))} → ${fmt(n(k, "b"))}`} small
      detail={<Delta a={n(k, "a")} b={n(k, "b")} lowerIsBetter={lowerIsBetter} pct={!lowerIsBetter} />} />
  );
  return (
    <Kpis>
      {tile("tps_total", "TPS, all PDBs")}
      {tile("txns_completed", "Completed transactions")}
      {tile("txns_failed", "Failed transactions", true)}
      {tile("sessions", "Sessions")}
      {tile("failed", "Exited non-zero", true)}
    </Kpis>
  );
}

export default function Compare() {
  const [sp] = useSearchParams();
  const a = sp.get("a") ?? "", b = sp.get("b") ?? "";
  const { data, error } = useQuery({ queryKey: ["compare", a, b], queryFn: () => api.compare(a, b), enabled: !!a && !!b });
  const [onlyDiffParams, setOnlyDiffParams] = useState(false);
  const [onlyDiffPdbs, setOnlyDiffPdbs] = useState(true);
  if (error) return <div className="card error-box">{(error as Error).message}</div>;
  if (!data) return <p className="muted">Loading comparison…</p>;
  const params = data.params.filter((p) => !onlyDiffParams || p.differs);
  const pdbs = data.pdbs.filter((p) => !onlyDiffPdbs || p.differs);

  return (
    <>
      <h1>Compare workload runs</h1>
      <div className="cards">
        {(["a", "b"] as const).map((k) => (
          <section className="card" key={k}>
            <h2>{k.toUpperCase()}: <Link className="mono" to={`/runs/${data[k].id}`}>{data[k].id}</Link></h2>
            <p><RunBadge status={data[k].status as RunStatus} /> started {fmtTime(data[k].started_at)}</p>
          </section>
        ))}
      </div>
      {data.warnings?.map((w) => <p key={w} className="text-warn">! {w}</p>)}
      <CompareKpis metrics={data.metrics} />
      <p className="muted small">
        Outcome and per-PDB rows use exit codes, durations and error lines from the charbench logs, plus TPS and
        transaction counts from the Overview of each Swingbench result file when it can be read. For response times
        and per-transaction figures, make a Swingbench comparison report below.
      </p>

      <section className="card">
        <div className="page-head">
          <h2>Outcome</h2>
        </div>
        <table className="grid-table dense">
          <thead><tr><th>Metric</th><th className="num">A</th><th className="num">B</th><th className="num">B − A</th></tr></thead>
          <tbody>
            {data.metrics.map((m) => (
              <tr key={m.key}><td>{m.label}</td><td className="num">{show(m.a)}</td><td className="num">{show(m.b)}</td>
                <td className="num">{delta(m.a, m.b)}</td></tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="card" style={{ marginTop: "1rem" }}>
        <div className="page-head">
          <h2>Parameters</h2>
          <label className="small"><input type="checkbox" checked={onlyDiffParams} onChange={(e) => setOnlyDiffParams(e.target.checked)} /> only differences</label>
        </div>
        <table className="grid-table dense">
          <thead><tr><th>Parameter</th><th>A</th><th>B</th></tr></thead>
          <tbody>
            {params.map((p) => (
              <tr key={p.key} className={p.differs ? "row-diff" : undefined}>
                <td>{p.label}{p.differs && <span className="text-warn small"> ≠</span>}</td>
                <td className="mono small">{show(p.a)}</td><td className="mono small">{show(p.b)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="card" style={{ marginTop: "1rem" }}>
        <div className="page-head">
          <h2>Per PDB ({pdbs.length} of {data.pdbs.length})</h2>
          <label className="small"><input type="checkbox" checked={onlyDiffPdbs} onChange={(e) => setOnlyDiffPdbs(e.target.checked)} /> only PDBs whose outcome differs</label>
        </div>
        {pdbs.length === 0 ? <p className="muted">Every PDB had the same outcome in both runs.</p> : (
          <table className="grid-table dense">
            <thead><tr><th>PDB</th><th>A</th><th>B</th><th className="num">TPS B − A</th></tr></thead>
            <tbody>
              {pdbs.map((p) => (
                <tr key={p.pdb}><td className="mono">{p.pdb}</td><td><Cell c={p.a} /></td><td><Cell c={p.b} /></td>
                  <td className="num">{tpsChange(p.a, p.b)}</td></tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <SwingbenchReports key={`${a}-${b}`} a={a} b={b} sb={data.swingbench} />
    </>
  );
}
