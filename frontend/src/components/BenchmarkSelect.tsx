// Swingbench workload run by charbench (one config XML in swingbench/configs): decides the config XML, the -di
// names, the schema user and the connection check. The list and what each workload needs come from
// GET /api/workloads (backend/app/workloads.py).
import type { ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, type WorkloadInfo } from "../api/client";

export const BENCHMARK_HINTS: Record<string, string> = {
  soe: "Needs the SOE schema loaded (4 core tables checked)",
  stresstest: "Needs only the schema user: charbench recreates stressTestTable at every start",
};

export function useWorkloads() {
  return useQuery({ queryKey: ["workloads"], queryFn: api.workloads, staleTime: 60_000 });
}

export function workloadHint(w: WorkloadInfo | undefined): string {
  if (!w) return "";
  if (BENCHMARK_HINTS[w.id]) return BENCHMARK_HINTS[w.id];
  return `Needs schema ${w.xml_user?.toUpperCase() || w.user} with ${w.objects.length} object(s): ${w.setup}`;
}

export function BenchmarkSelect({ value, onChange, id = "ff-benchmark", hint }: {
  value: string; onChange: (v: string) => void; id?: string; hint?: string;
}) {
  const { data } = useWorkloads();
  const list = data?.workloads ?? [];
  const ready = list.filter((w) => w.status === "ready");
  const other = list.filter((w) => w.status !== "ready");
  const current = list.find((w) => w.id === (value || "soe"));
  return (
    <div className="field field-wide">
      <label htmlFor={id}>Workload (Swingbench config)</label>
      <select id={id} value={value || "soe"} onChange={(e) => onChange(e.target.value)}>
        {!list.length && <option value={value || "soe"}>{value || "soe"}</option>}
        {ready.map((w) => (
          <option key={w.id} value={w.id}>
            {w.label} ({w.config}){w.present ? "" : " (XML not found)"}
          </option>
        ))}
        {other.length > 0 && (
          <optgroup label="Not supported by this app">
            {other.map((w) => <option key={w.id} value={w.id} disabled>{w.label} ({w.config}): {w.reason}</option>)}
          </optgroup>
        )}
      </select>
      <small className="hint">{hint ?? workloadHint(current)}</small>
    </div>
  );
}

/** What the chosen workload needs in each PDB, and how to create it. */
export function WorkloadRequirements({ id, schema }: { id: string; schema?: string }) {
  const { data } = useWorkloads();
  const w = data?.workloads.find((x) => x.id === (id || "soe"));
  if (!w || w.family === "soe") return null;
  const user = (schema || w.xml_user || w.user).toUpperCase();
  return (
    <div className="field field-wide requirements">
      <label>What {w.label} needs in every PDB</label>
      {w.family === "stresstest" ? (
        <p className="hint">Only a user that may create tables: {w.setup}.</p>
      ) : (
        <>
          <p className="hint">
            Schema <strong className="mono">{user}</strong> with{" "}
            {w.objects.map((o) => <span key={o} className="tag mono">{o}</span>).reduce<ReactNode[]>(
              (acc, el, i) => (i ? [...acc, " ", el] : [el]), [])}
            {w.optional.length > 0 && <> (and, for some modes, {w.optional.join(", ")})</>}
            {w.data_table && <>; <span className="mono">{w.data_table}</span> must have rows</>}.
            The connection check looks for each of them before any charbench starts.
          </p>
          <p className="hint">
            Create it with: {w.setup}.
            {data && (data.wizards.length
              ? <> Wizards in <span className="mono">{data.bin_dir}</span>: {data.wizards.join(", ")}.</>
              : <> No wizard found in <span className="mono">{data.bin_dir}</span>.</>)}
          </p>
          {w.setup_sql && (
            <details>
              <summary>SQL that creates them (run it as {user} in each PDB)</summary>
              <pre className="cmd">{w.setup_sql}</pre>
            </details>
          )}
        </>
      )}
      {!w.present && <p className="text-warn small">{w.config} was not found at {w.path}.</p>}
      {w.xml_matches === false && <p className="text-warn small">{w.path} does not contain {w.label} transactions.</p>}
      {w.notes.map((n) => <p key={n} className="text-warn small">! {n}</p>)}
    </div>
  );
}
