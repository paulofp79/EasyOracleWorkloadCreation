import { useQuery } from "@tanstack/react-query";
import { api, type FailurePhase } from "../api/client";
import { clock } from "../lib/chart";

const PHASE: Record<FailurePhase, string> = {
  logon: "users logging on", run: "steady run", end: "run ending (users stopped)",
};
const ROWS_SHOWN = 30;

/** Where a PDB's failed transactions come from: per transaction type, when, and the error text. */
export default function FailureDetails({ runId, pdb, live, stamp }: {
  runId: string; pdb: string; live: boolean; stamp: string;
}) {
  const { data: d, error, isLoading } = useQuery({
    queryKey: ["failures", runId, pdb, stamp],
    queryFn: () => api.failures(runId, pdb),
    refetchInterval: live ? 5000 : false,
  });
  if (isLoading) return <p className="small muted">Loading failure details…</p>;
  if (error || !d) return <p className="small text-fail">Failure details: {(error as Error)?.message ?? "not available"}</p>;
  if (!d.failed && !d.log.error_lines) return null;
  const failing = d.by_transaction.filter((e) => e.failed > 0);
  const phases = (Object.keys(PHASE) as FailurePhase[]).filter((p) => d.when.phases[p]);
  return (
    <section className="card failures" aria-label="Failure details">
      <div className="card-head"><h2>Failure details</h2>
        <span className="sub">{d.failed.toLocaleString()} failed of {d.transactions.toLocaleString()} transactions</span></div>
      {d.notes.map((n) => <p key={n} className="small">{n}</p>)}

      <h3>By transaction type <span className="sub">from the Swingbench result file</span></h3>
      {failing.length ? (
        <table className="grid-table"><thead><tr><th>Transaction</th><th>Failed</th><th>Of</th></tr></thead>
          <tbody>{failing.map((e) => (
            <tr key={e.name}><td>{e.name}{e.short ? <span className="muted"> ({e.short})</span> : null}</td>
              <td className="mono text-fail">{e.failed.toLocaleString()}</td>
              <td className="mono">{e.transactions != null ? e.transactions.toLocaleString() : "—"}</td></tr>
          ))}</tbody></table>
      ) : <p className="small muted">{d.result_read ? "Not listed in the result file." : "No result file yet."}</p>}
      {d.result_texts.length > 0 && <pre className="cmd">{d.result_texts.join("\n")}</pre>}

      <h3>When <span className="sub">from charbench's per-second table (server clock)</span></h3>
      {phases.length > 0 && (
        <p className="small">{phases.map((p) => `${d.when.phases[p]!.toLocaleString()} while ${PHASE[p]}`).join(" · ")}</p>
      )}
      {d.when.rows.length ? (
        <table className="grid-table"><thead><tr><th>Time</th><th>Failed</th><th>Users</th><th>TPS</th><th>Phase</th></tr></thead>
          <tbody>{d.when.rows.slice(0, ROWS_SHOWN).map((r, i) => (
            <tr key={i}><td className="mono">{clock(r.t, d.utc_offset_s, true)}</td>
              <td className="mono text-fail">{r.errors}</td><td className="mono">{r.users}/{r.users_max}</td>
              <td className="mono">{r.tps}</td><td className="small">{PHASE[r.phase]}</td></tr>
          ))}</tbody></table>
      ) : <p className="small muted">No failures in the per-second table.</p>}
      {d.when.rows.length + d.when.more > ROWS_SHOWN && (
        <p className="small muted">{(d.when.rows.length + d.when.more - ROWS_SHOWN).toLocaleString()} more seconds with failures.</p>
      )}

      <h3>Error text <span className="sub">from {pdb}-charbench.log</span></h3>
      {d.log.blocks.length ? d.log.blocks.map((b) => (
        <pre key={b.line} className="cmd" title={`line ${b.line}`}>{b.text.join("\n")}</pre>
      )) : <p className="small muted">charbench printed no error text.</p>}
      {d.log.truncated && <p className="small muted">More error text in the log below.</p>}
    </section>
  );
}
