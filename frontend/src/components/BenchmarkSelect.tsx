// Swingbench benchmark run by charbench: decides the config XML, the -di names and the connection check.
export const BENCHMARKS: [string, string][] = [
  ["soe", "Order Entry (SOE)"],
  ["stresstest", "Stress Test"],
];

export const BENCHMARK_HINTS: Record<string, string> = {
  soe: "Needs the SOE schema loaded (4 core tables checked)",
  stresstest: "Needs only the schema user: charbench recreates stressTestTable at every start",
};

export function BenchmarkSelect({ value, onChange, id = "ff-benchmark", hint }: {
  value: string; onChange: (v: string) => void; id?: string; hint?: string;
}) {
  return (
    <div className="field">
      <label htmlFor={id}>Benchmark</label>
      <select id={id} value={value || "soe"} onChange={(e) => onChange(e.target.value)}>
        {BENCHMARKS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
      </select>
      <small className="hint">{hint ?? BENCHMARK_HINTS[value || "soe"]}</small>
    </div>
  );
}
