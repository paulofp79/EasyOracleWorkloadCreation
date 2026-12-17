"""Compare two workload runs: parameters, outcome metrics and per-PDB results.

The outcome uses what the orchestrator itself measured (exit codes, durations, log error lines) plus
the Overview section of each Swingbench result file when it can be read (TPS, completed and failed
transactions; see sbresults). Full Swingbench reports come from compareresults2pdf / results2txt.
"""
from __future__ import annotations

import statistics
from datetime import datetime
from typing import Any

from ..swingconfig import BENCHMARK_LABELS
from . import sbresults

PARAM_KEYS: list[tuple[str, str]] = [
    ("prefix", "Prefix"), ("first", "First"), ("last", "Last"), ("pdbs", "Selected PDBs"),
    ("benchmark", "Benchmark"), ("schema_prefix", "Schema prefix"), ("run_as_user", "Run as user"),
    ("users", "Users per PDB"), ("runtime", "Runtime"), ("start_delay", "Start delay (s)"),
    ("disable_txns", "Disabled transactions"), ("config_xml", "Config XML"), ("charbench_path", "charbench"),
    ("skip_unreachable", "Skip unreachable"), ("check_timeout", "Check timeout (s)"),
    ("check_parallel", "Check parallelism"), ("scan_host", "SCAN host"), ("scan_port", "SCAN port"),
    ("service_suffix", "Service suffix"),
]


def _dur(it: dict[str, Any]) -> float | None:
    if not it.get("started_at") or not it.get("ended_at"):
        return None
    try:
        return (datetime.fromisoformat(it["ended_at"]) - datetime.fromisoformat(it["started_at"])).total_seconds()
    except ValueError:
        return None


def _workload_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Items whose charbench actually ran (they have a pid and an exit code)."""
    return [it for it in items if it.get("exit_code") is not None and it["state"] in ("ok", "failed", "cancelled")]


def _metrics(run: dict[str, Any], items: list[dict[str, Any]], ov: dict[str, dict[str, Any]]) -> dict[str, Any]:
    ran = _workload_items(items)
    durs = [d for d in (_dur(it) for it in ran) if d is not None]
    s = run.get("summary") or {}
    return {
        "status": run["status"],
        "pdbs": len(items),
        "sessions": len(ran) * int(run["params"].get("users", 0)),
        "started": len(ran),
        "ok": sum(1 for it in ran if it["state"] == "ok"),
        "failed": sum(1 for it in ran if it["state"] == "failed"),
        "skipped": sum(1 for it in items if it["state"] == "skipped"),
        "check_failed": (s.get("check") or {}).get("failed"),
        "with_errors": sum(1 for it in ran if (it.get("error_count") or 0) > 0),
        "error_lines": sum(it.get("error_count") or 0 for it in ran),
        "dur_min": round(min(durs), 1) if durs else None,
        "dur_avg": round(statistics.fmean(durs), 1) if durs else None,
        "dur_max": round(max(durs), 1) if durs else None,
        "elapsed_s": s.get("elapsed_s"),
        **sbresults.overview_metrics(ov),
    }


METRIC_LABELS = [
    ("status", "Status"), ("pdbs", "PDBs in run"), ("started", "Workloads started"), ("sessions", "Sessions (users × started)"),
    ("ok", "Exited 0"), ("failed", "Exited non-zero"), ("skipped", "Skipped (check failed)"),
    ("with_errors", "PDBs with error text"), ("error_lines", "Error lines in logs"),
    ("dur_min", "Workload duration min (s)"), ("dur_avg", "Workload duration avg (s)"),
    ("dur_max", "Workload duration max (s)"), ("elapsed_s", "Run elapsed (s)"),
    ("results_read", "Swingbench result files read"), ("tps_total", "TPS, all PDBs (sum of averages)"),
    ("tps_avg_pdb", "TPS per PDB avg"), ("tps_min_pdb", "TPS per PDB min"), ("tps_max_pdb", "TPS per PDB max"),
    ("txns_completed", "Completed transactions"), ("txns_failed", "Failed transactions"),
]


def _brief(run: dict[str, Any]) -> dict[str, Any]:
    return {k: run.get(k) for k in ("id", "status", "created_at", "started_at", "ended_at", "message")}


def _param(run: dict[str, Any], key: str) -> Any:
    val = run["params"].get(key)
    if key == "pdbs":
        return f"{len(val)} selected" if val else "range"
    if key == "benchmark":
        return BENCHMARK_LABELS.get(val or "soe", val)      # runs before the option existed were SOE
    return val


def compare_runs(a: dict, items_a: list[dict], b: dict, items_b: list[dict]) -> dict[str, Any]:
    ov_a = sbresults.overviews(a, [it["pdb"] for it in _workload_items(items_a)]) if a.get("run_dir") else {}
    ov_b = sbresults.overviews(b, [it["pdb"] for it in _workload_items(items_b)]) if b.get("run_dir") else {}
    ma, mb = _metrics(a, items_a, ov_a), _metrics(b, items_b, ov_b)
    params = [{"key": k, "label": label, "a": _param(a, k), "b": _param(b, k),
               "differs": _param(a, k) != _param(b, k)} for k, label in PARAM_KEYS]
    by_a = {it["pdb"]: it for it in items_a}
    by_b = {it["pdb"]: it for it in items_b}

    def cell(it: dict | None, ov: dict[str, dict[str, Any]]) -> dict | None:
        if it is None:
            return None
        o = ov.get(it["pdb"]) or {}
        return {"state": it["state"], "exit_code": it.get("exit_code"), "error_count": it.get("error_count"),
                "duration_s": round(_dur(it), 1) if _dur(it) is not None and it.get("exit_code") is not None else None,
                "detail": it.get("detail"), "tps": o.get("tps"), "txns_completed": o.get("completed"),
                "txns_failed": o.get("failed")}

    pdbs = []
    for name in sorted(set(by_a) | set(by_b)):
        ca, cb = cell(by_a.get(name), ov_a), cell(by_b.get(name), ov_b)
        differs = (ca is None or cb is None or ca["state"] != cb["state"] or ca["exit_code"] != cb["exit_code"]
                   or bool(ca["error_count"]) != bool(cb["error_count"]))
        pdbs.append({"pdb": name, "a": ca, "b": cb, "differs": differs})
    warnings = []
    if _param(a, "benchmark") != _param(b, "benchmark"):
        warnings.append(f"The runs used different benchmarks ({_param(a, 'benchmark')} and "
                        f"{_param(b, 'benchmark')}): their TPS and transaction counts are not comparable.")
    return {
        "a": _brief(a), "b": _brief(b), "params": params, "warnings": warnings,
        "metrics": [{"key": k, "label": label, "a": ma[k], "b": mb[k]} for k, label in METRIC_LABELS],
        "pdbs": pdbs,
        "swingbench": swingbench_info(a, b, sorted(set(by_a) & set(by_b))),
    }


def swingbench_info(a: dict, b: dict, common: list[str]) -> dict[str, Any]:
    """What the report tools can work on: PDBs with a result file in both runs, tools, earlier reports."""
    if not a.get("run_dir") or not b.get("run_dir"):
        return {"pdbs": [], "tools": {k: None for k in sbresults.REPORT_TOOLS}, "reports": [],
                "max_pdbs": sbresults.MAX_REPORT_PDBS, "report_run": b["id"]}
    return {"pdbs": sbresults.common_result_pdbs(a, b, common), "tools": sbresults.tools_for(a, b),
            "reports": sbresults.existing_reports(a, b), "max_pdbs": sbresults.MAX_REPORT_PDBS,
            "report_run": b["id"]}
