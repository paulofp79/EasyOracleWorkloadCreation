"""Swingbench results of workload runs: overview metrics from the result XML files, and the
Swingbench report tools run on the result files of two runs.

Every charbench writes `<run dir>/<PDB>-results.xml` (-r). Swingbench's own README documents the
result document as Results/Overview/{AverageTransactionsPerSecond, TotalCompletedTransactions,
TotalFailedTransactions, TotalRunTime, BenchmarkName, TimeOfRun, ...}, in the namespace
http://www.dominicgiles.com/swingbench/results. Only those Overview fields are read, by local name,
and any file that does not parse simply has no metrics (PROJECT_CONTEXT gotcha 10).

The comparison reports come from the tools Swingbench ships next to charbench (JDK 17 needed):

    compareresults2pdf -f a.xml,b.xml   -> "PDF written to: <dir>/results_comparison.pdf"
    results2txt        -f a.xml,b.xml   -> text tables on stdout

They also accept --ids for runs stored in the BENCHMARK_RESULTS table; the files of the run directory
hold the same results per PDB, so no schema password is needed here.
"""
from __future__ import annotations

import asyncio
import os
import re
import shutil
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from ..config import Settings
from ..engine.runner import ProcessRunner, ToolNotFound
from ..redact import Redactor

OVERVIEW_FIELDS = {
    "AverageTransactionsPerSecond": "tps",
    "TotalCompletedTransactions": "completed",
    "TotalFailedTransactions": "failed",
    "TotalRunTime": "run_time",
    "BenchmarkName": "benchmark",
    "TimeOfRun": "time_of_run",
}
NUMERIC = {"tps", "completed", "failed"}
MAX_XML_BYTES = 256 << 20

REPORT_TOOLS: dict[str, tuple[str, ...]] = {"pdf": ("compareresults2pdf",), "txt": ("results2txt", "results2text")}
MAX_REPORT_PDBS = 20
REPORT_TIMEOUT = 300
PDF_WRITTEN = re.compile(r"PDF written to:\s*(\S.*?\.pdf)\s*$", re.IGNORECASE | re.MULTILINE)
PDF_DEFAULT_NAME = "results_comparison.pdf"
REPORT_SUBDIR = "compare"

_cache: dict[tuple[str, int, int], dict[str, Any] | None] = {}
_report_lock = asyncio.Lock()          # the tools may all write the same results_comparison.pdf


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _number(text: str) -> float | None:
    try:
        return float(text.replace(",", "").strip())
    except ValueError:
        return None


def read_overview(path: Path) -> dict[str, Any] | None:
    """The Overview section of a Swingbench result file, or None if there is none we can read."""
    try:
        st = path.stat()
    except OSError:
        return None
    if not path.is_file() or st.st_size == 0 or st.st_size > MAX_XML_BYTES:
        return None
    key = (str(path), st.st_mtime_ns, st.st_size)
    if key in _cache:
        return _cache[key]
    found: dict[str, Any] | None = None
    try:
        for _, el in ET.iterparse(str(path), events=("end",)):
            if _local(el.tag) == "Overview":
                found = {}
                for child in el:
                    name = OVERVIEW_FIELDS.get(_local(child.tag))
                    if name is None or child.text is None:
                        continue
                    found[name] = _number(child.text) if name in NUMERIC else child.text.strip().strip('"')
                break
    except (ET.ParseError, OSError, ValueError):
        found = None
    if found is not None and found.get("tps") is None and found.get("completed") is None:
        found = None
    if len(_cache) > 5000:
        _cache.clear()
    _cache[key] = found
    return found


def result_file(run: dict[str, Any], pdb: str) -> Path:
    return Path(run["run_dir"] or "") / f"{pdb}-results.xml"


def overviews(run: dict[str, Any], pdbs: list[str]) -> dict[str, dict[str, Any]]:
    out = {}
    for pdb in pdbs:
        ov = read_overview(result_file(run, pdb))
        if ov is not None:
            out[pdb] = ov
    return out


def overview_metrics(ov: dict[str, dict[str, Any]]) -> dict[str, Any]:
    tps = [o["tps"] for o in ov.values() if o.get("tps") is not None]
    done = [o["completed"] for o in ov.values() if o.get("completed") is not None]
    failed = [o["failed"] for o in ov.values() if o.get("failed") is not None]
    return {
        "results_read": len(ov),
        "tps_total": round(sum(tps), 2) if tps else None,
        "tps_avg_pdb": round(sum(tps) / len(tps), 2) if tps else None,
        "tps_min_pdb": round(min(tps), 2) if tps else None,
        "tps_max_pdb": round(max(tps), 2) if tps else None,
        "txns_completed": int(sum(done)) if done else None,
        "txns_failed": int(sum(failed)) if failed else None,
    }


# ---- report tools --------------------------------------------------------------------------------

def find_tool(run: dict[str, Any], kind: str) -> Path | None:
    """The tool in the Swingbench bin directory of the run (the directory holding its charbench)."""
    cb = (run.get("params") or {}).get("charbench_path")
    if not cb:
        return None
    bin_dir = Path(cb).parent
    for name in REPORT_TOOLS[kind]:
        p = bin_dir / name
        if p.is_file() and os.access(p, os.X_OK):
            return p
    return None


def tools_for(a: dict[str, Any], b: dict[str, Any]) -> dict[str, str | None]:
    out = {}
    for kind in REPORT_TOOLS:
        p = find_tool(b, kind) or find_tool(a, kind)
        out[kind] = str(p) if p else None
    return out


def common_result_pdbs(a: dict[str, Any], b: dict[str, Any], pdbs: list[str]) -> list[str]:
    def has(run: dict[str, Any], pdb: str) -> bool:
        f = result_file(run, pdb)
        return f.is_file() and f.stat().st_size > 0
    return [p for p in pdbs if has(a, p) and has(b, p)]


def report_dir(b: dict[str, Any], a_id: str) -> Path:
    """Reports live in the newer run's directory, so they show up in its artifacts and zip."""
    return Path(b["run_dir"]) / REPORT_SUBDIR / f"vs-{a_id}"


def existing_reports(a: dict[str, Any], b: dict[str, Any]) -> list[dict[str, Any]]:
    base = Path(b["run_dir"] or "")
    d = report_dir(b, a["id"]) if b.get("run_dir") else None
    if d is None or not d.is_dir():
        return []
    out = []
    for p in sorted(d.iterdir()):
        m = re.fullmatch(r"(.+)-comparison\.(pdf|txt)", p.name)
        if m and p.is_file():
            out.append({"pdb": m.group(1), "format": m.group(2), "file": p.relative_to(base).as_posix(),
                        "size": p.stat().st_size, "mtime": int(p.stat().st_mtime)})
    return out


def _fresh_pdf(candidates: list[Path], since: float) -> Path | None:
    for c in candidates:
        try:
            if c.is_file() and c.stat().st_mtime >= since - 1:
                return c
        except OSError:
            continue
    return None


async def _one_report(runner: ProcessRunner, tool: Path, kind: str, a: dict[str, Any], b: dict[str, Any],
                      pdb: str, out_dir: Path) -> dict[str, Any]:
    base = Path(b["run_dir"])
    work = out_dir / f".work-{pdb}"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(mode=0o700, parents=True)
    # The tools label each column with the file name: make the two names say which run they are.
    fa, fb = work / f"A-{a['id']}-{pdb}.xml", work / f"B-{b['id']}-{pdb}.xml"
    shutil.copyfile(result_file(a, pdb), fa)
    shutil.copyfile(result_file(b, pdb), fb)
    argv = [str(tool), "-f", f"{fa},{fb}"]
    log = out_dir / f"{pdb}-{tool.name}.log"
    log.unlink(missing_ok=True)
    started = time.time()
    entry: dict[str, Any] = {"pdb": pdb, "format": kind, "ok": False, "file": None, "error": None,
                             "command": f"{tool.name} -f A-{a['id']}-{pdb}.xml,B-{b['id']}-{pdb}.xml",
                             "log": log.relative_to(base).as_posix()}
    try:
        r = await runner.run(argv, log_path=log, cwd=work, timeout=REPORT_TIMEOUT, tail_lines=5000)
    except ToolNotFound as exc:
        entry["error"] = str(exc)
        return entry
    out_text = r.output
    if r.timed_out:
        entry["error"] = f"{tool.name} did not finish in {REPORT_TIMEOUT} s"
    elif r.exit_code != 0:
        last = next((ln.strip() for ln in reversed(out_text.splitlines()) if ln.strip()), "")
        entry["error"] = f"{tool.name} exited with code {r.exit_code}" + (f": {last[:300]}" if last else "")
    elif kind == "txt":
        target = out_dir / f"{pdb}-comparison.txt"
        fd = os.open(str(target), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(out_text + "\n")
        entry.update(ok=True, file=target.relative_to(base).as_posix(), text=out_text)
    else:
        m = PDF_WRITTEN.search(out_text)
        candidates = ([Path(m.group(1).strip())] if m else []) + [work / PDF_DEFAULT_NAME,
                                                                  tool.parent / PDF_DEFAULT_NAME]
        pdf = _fresh_pdf(candidates, started)
        if pdf is None:
            entry["error"] = f"{tool.name} finished but no PDF was found" + (f" at {m.group(1)}" if m else "")
        else:
            target = out_dir / f"{pdb}-comparison.pdf"
            shutil.move(str(pdf), target)
            os.chmod(target, 0o600)
            entry.update(ok=True, file=target.relative_to(base).as_posix())
    if entry["ok"]:
        shutil.rmtree(work, ignore_errors=True)
    return entry


async def make_reports(settings: Settings, a: dict[str, Any], b: dict[str, Any], pdbs: list[str],
                       kind: str) -> dict[str, Any]:
    tool = find_tool(b, kind) or find_tool(a, kind)
    if tool is None:
        names = " or ".join(REPORT_TOOLS[kind])
        raise ToolNotFound(f"{names} not found next to charbench ({(b.get('params') or {}).get('charbench_path')}); "
                           "it ships with Swingbench 2.7 (2025) and later and needs JDK 17")
    out_dir = report_dir(b, a["id"])
    out_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    runner = ProcessRunner(settings.tool_env(), Redactor())
    reports = []
    async with _report_lock:
        for pdb in pdbs:
            reports.append(await _one_report(runner, tool, kind, a, b, pdb, out_dir))
    return {"tool": str(tool), "reports": reports}
