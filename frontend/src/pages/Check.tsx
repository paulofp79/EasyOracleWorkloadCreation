import { useMutation, useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import FormError from "../components/FormError";
import { api, ApiError, type Plan } from "../api/client";
import { FormField } from "../components/FormField";
import { BenchmarkSelect, useWorkloads, WorkloadRequirements } from "../components/BenchmarkSelect";
import { validateParams } from "../validators";
import { FIELD_INFO, infoFor } from "../fields";

// form field -> [label, rule, profile field, unit?, hint?]
const FIELDS: [string, string, string, string, string?, string?][] = [
  ["prefix", "PDB prefix", "prefix", "prefix"],
  ["first", "First", "pdb_number", "workload_first"],
  ["last", "Last", "pdb_number", "workload_last"],
  ["schema_prefix", "Schema prefix", "schema_prefix", "schema_prefix", undefined, "Empty = SOE; BATCH1 = user BATCH1_SOE"],
  ["scan_host", "SCAN host", "scan_host", "scan_host"],
  ["scan_port", "SCAN port", "scan_port", "scan_port"],
  ["service_suffix", "Service suffix", "service_suffix", "service_suffix", undefined, "e.g. .us.oracle.com"],
  ["check_timeout", "Timeout per PDB", "positive_int", "check_timeout", "s"],
  ["check_parallel", "PDBs checked at the same time", "positive_int", "check_parallel"],
  ["log_dir", "Log / run directory", "abs_path", "log_dir"],
];

export default function Check() {
  const navigate = useNavigate();
  const location = useLocation();
  const selection: string[] | undefined = (location.state as { pdbs?: string[] } | null)?.pdbs;
  const [pdbs, setPdbs] = useState<string[] | undefined>(selection);
  const { data: profiles } = useQuery({ queryKey: ["profiles"], queryFn: api.profiles });
  const profile = profiles?.find((p) => p.is_active);
  const [values, setValues] = useState<Record<string, string> | null>(null);
  const { data: catalog } = useWorkloads();
  const [password, setPassword] = useState("");
  const [serverErrors, setServerErrors] = useState<Record<string, string>>({});
  const [plan, setPlan] = useState<Plan | null>(null);
  const [formError, setFormError] = useState("");

  useEffect(() => {
    if (profile && !values) {
      setValues({ ...Object.fromEntries(FIELDS.map(([f, , , pf]) => [f, String(profile.params[pf] ?? "")])),
                  benchmark: String(profile.params.benchmark ?? "soe"), workload_schema: "" });
    }
  }, [profile, values]);

  const workload = catalog?.workloads.find((w) => w.id === (values?.benchmark || "soe"));
  const ownSchema = workload?.family === "schema";
  const hidden = (f: string) => (pdbs && (f === "first" || f === "last")) || (ownSchema && f === "schema_prefix");
  const spec = useMemo(() => ({
    ...Object.fromEntries(FIELDS.filter(([f]) => !hidden(f)).map(([f, , rule]) => [f, rule])),
    ...(ownSchema ? { workload_schema: "oracle_user" } : {}),
  }), [pdbs, ownSchema]); // eslint-disable-line react-hooks/exhaustive-deps
  const clientErrors = values ? validateParams(values, spec) : {};
  const errors = { ...serverErrors, ...clientErrors };
  const params = (): Record<string, string | string[]> => {
    const { workload_schema, schema_prefix, ...rest } = values!;
    const p: Record<string, string | string[]> = { ...rest, ...(ownSchema ? { workload_schema } : { schema_prefix }) };
    if (pdbs) p.pdbs = pdbs;
    return p;
  };
  const onError = (e: unknown) => {
    if (e instanceof ApiError && Object.keys(e.errors).length) {
      setServerErrors(Object.fromEntries(Object.entries(e.errors).map(([k, v]) => [k.replace(/^secrets\./, ""), v])));
      setFormError("");
    } else setFormError((e as Error).message);
  };
  const planM = useMutation({
    mutationFn: () => api.plan("check", params()),
    onSuccess: (r) => { setPlan(r.plan); setServerErrors({}); setFormError(""); },
    onError,
  });
  const startM = useMutation({
    mutationFn: () => api.startRun("check", params(), { soe_password: password }),
    onSuccess: (r) => { setPassword(""); navigate(`/runs/${r.run_id}`); },
    onError,
  });

  if (!values) return <h1>Check connections</h1>;
  const set = (k: string, v: string) => {
    setValues({ ...values, [k]: v });
    setPlan(null);
    setServerErrors(({ [k]: _x, ...rest }) => rest);
  };
  const hasErrors = Object.keys(clientErrors).length > 0;
  const setBenchmark = (bench: string) => {
    const w = catalog?.workloads.find((x) => x.id === bench);
    setValues({ ...values, benchmark: bench,
                workload_schema: w?.family === "schema" ? (w.xml_user || w.user).toUpperCase() : "" });
    setPlan(null);
  };
  const loginUser = ownSchema ? (values.workload_schema.trim() || workload?.user || "").toUpperCase()
    : values.schema_prefix.trim() ? `${values.schema_prefix.trim().toUpperCase()}_SOE` : "SOE";

  return (
    <>
      <h1>Check connections</h1>
      <p className="muted">
        Logs in to every PDB through <span className="mono">//SCAN:PORT/&lt;pdb service&gt;</span>, checks that the session
        is in that PDB and that what the workload needs is there: for Order Entry the four core SOE tables, for the Stress Test
        the CREATE TABLE privilege, for any other workload every table, sequence and package it uses. Profile <strong>{profile?.name}</strong>.
      </p>
      <form className="card editor" onSubmit={(e) => e.preventDefault()}>
        {pdbs && (
          <div className="selection-note">
            Checking <strong>{pdbs.length}</strong> PDB(s) selected on the PDBs page
            {pdbs.length <= 12 ? <>: <span className="mono small">{pdbs.join(", ")}</span></> : null}.{" "}
            <button type="button" className="linkbtn" onClick={() => { setPdbs(undefined); setPlan(null); }}>Use a range instead</button>
          </div>
        )}
        <fieldset>
          <legend>PDBs and connection</legend>
          <div className="fields">
            <BenchmarkSelect value={values.benchmark} onChange={setBenchmark} />
            <WorkloadRequirements id={values.benchmark} schema={loginUser} />
            {ownSchema && (
              <FormField name="workload_schema" label="Schema user" value={values.workload_schema} error={errors.workload_schema}
                         hint={`Owner of the ${workload?.label} tables`} info={FIELD_INFO.workload_schema}
                         onChange={(v) => set("workload_schema", v)} />
            )}
            {FIELDS.map(([f, label, , , unit, hint]) => hidden(f) ? null : (
              <FormField key={f} name={f} label={label} value={values[f]} error={errors[f]} unit={unit} hint={hint} info={infoFor("check", f)}
                         wide={f === "log_dir" || f === "scan_host"} onChange={(v) => set(f, v)} />
            ))}
          </div>
        </fieldset>
        <fieldset>
          <legend>Credentials</legend>
          <div className="fields">
            <FormField name="soe_password" label={`${loginUser} password`} type="password" value={password}
                       error={errors.soe_password} autoComplete="new-password" info={FIELD_INFO.soe_password_check}
                       hint="Sent once, kept in server memory for this run only, passed to sqlplus on stdin."
                       onChange={(v) => { setPassword(v); setServerErrors(({ soe_password: _x, ...r }) => r); }} />
          </div>
        </fieldset>

        <FormError text={formError} />
        {plan && (
          <div className="plan">
            <h2>Plan</h2>
            <p><strong>{plan.count}</strong> PDB(s): <span className="mono">{plan.pdbs[0]}</span>
              {plan.count > 1 && <> … <span className="mono">{plan.pdbs[plan.count - 1]}</span></>}.
              First connect string <span className="mono">{plan.example_connect}</span>
            </p>
            {plan.warnings.map((w) => <p key={w} className="text-warn">! {w}</p>)}
            {(plan.missing?.length ?? 0) > 0 && <p className="mono small">missing: {plan.missing!.slice(0, 20).join(" ")}{plan.missing!.length > 20 ? " …" : ""}</p>}
            {(plan.not_open?.length ?? 0) > 0 && <p className="mono small">not open: {plan.not_open!.slice(0, 20).join(" ")}{plan.not_open!.length > 20 ? " …" : ""}</p>}
            <div className="field">
              <label>Equivalent command</label>
              <pre className="cmd">{plan.equivalent_command}</pre>
            </div>
          </div>
        )}
        <div className="actions">
          <button type="button" className="btn" disabled={hasErrors || planM.isPending} onClick={() => planM.mutate()}>
            {planM.isPending ? "Planning…" : "Plan / dry run"}
          </button>
          <div className="spacer" />
          <button type="button" className="btn btn-primary" disabled={hasErrors || !password || startM.isPending}
                  onClick={() => startM.mutate()} title={!password ? `Enter the ${loginUser} password` : undefined}>
            {startM.isPending ? "Starting…" : "Start check"}
          </button>
        </div>
      </form>
    </>
  );
}
