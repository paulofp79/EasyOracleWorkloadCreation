"""Details of one PDB's failed transactions, for the run detail drawer.

The Failed transactions figure comes from the Errors column of charbench's per-second table, and that
column is all charbench reports about most failures: it prints the first error of a run in full and
only counts the rest, and some failures (a session cut off while the run stops, a timeout) print
nothing at all. So the details are gathered from every place that holds a piece of them:

* the Swingbench result file (`<PDB>-results.xml`): which transaction types failed, read from every
  element with an `id` attribute (the per-transaction results) that has a child named like
  `*Fail*` (FailedTransactionCount); also any error text the file holds;
* the per-second table of the charbench log: when the failures happened, and whether that was while
  the users were logging on, during the steady run, or while the users were being stopped at the end;
* the charbench log text: every error line with the lines around it.

Everything is read by local name and is optional, so a result file of another Swingbench version, or
none, only leaves that part out.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from .charbench_stats import STARTUP_GRACE, TXN_LABELS, PdbSeries, strip_ansi
from .logscan import ERR_REGEX

MAX_XML_BYTES = 256 << 20
MAX_WHEN = 200              # error rows listed
MAX_LINES = 120             # error text lines returned
CONTEXT_BEFORE = 1
CONTEXT_AFTER = 6           # an error's PL/SQL stack follows it
TEXT_MAX = 400
FAIL_TAG = re.compile(r"fail", re.IGNORECASE)
COUNT_TAG = re.compile(r"^(Total)?TransactionCount$|^TotalTransactions$|^Count$", re.IGNORECASE)
ERROR_TEXT_TAG = re.compile(r"error|exception", re.IGNORECASE)
SUPPRESSED = re.compile(r"Further occurr?ences will be supp?ressed", re.IGNORECASE)

# Long names of the SOE transactions as Swingbench writes them -> the short code of the charbench table.
SHORT = {v.lower(): k for k, v in TXN_LABELS.items()}
SHORT.update({"customer registration": "NCR", "update customer details": "UCD",
              "order products": "OP", "process orders": "PO", "browse and update orders": "BO",
              "browse orders": "BO", "sales rep query": "SQ", "warehouse query": "WQ",
              "warehouse activity query": "WA", "browse products": "BP"})


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _int(text: str | None) -> int | None:
    if text is None:
        return None
    try:
        return int(float(text.replace(",", "").strip()))
    except ValueError:
        return None


def read_result_failures(path: Path) -> dict[str, Any] | None:
    """Failed transactions per transaction type, and error text, from a Swingbench result file.

    None when there is no file we can read."""
    try:
        st = path.stat()
    except OSError:
        return None
    if not path.is_file() or st.st_size == 0 or st.st_size > MAX_XML_BYTES:
        return None
    try:
        root = ET.parse(str(path)).getroot()
    except (ET.ParseError, OSError, ValueError):
        return None
    by_txn: dict[str, dict[str, Any]] = {}
    texts: list[str] = []
    for el in root.iter():
        ident = el.get("id") or el.get("name")
        if ident:
            failed = total = None
            for child in el:
                name = _local(child.tag)
                if failed is None and FAIL_TAG.search(name):
                    failed = _int(child.text)
                elif total is None and COUNT_TAG.match(name):
                    total = _int(child.text)
            if failed is not None:
                key = ident.strip()
                entry = by_txn.setdefault(key, {"name": key, "short": SHORT.get(key.lower()),
                                                "failed": 0, "transactions": None})
                entry["failed"] += failed
                if total is not None:
                    entry["transactions"] = total
        name = _local(el.tag)
        text = (el.text or "").strip()
        if text and ERROR_TEXT_TAG.search(name) and _int(text) is None and len(texts) < 20:
            texts.append(f"{name}: {text[:TEXT_MAX]}")
    txns = sorted(by_txn.values(), key=lambda e: (-e["failed"], e["name"]))
    return {"by_transaction": txns, "texts": texts}


def phase_of(samples, i: int, full: int | None, target: int) -> str:
    """logon (users still logging on), end (users being stopped) or run."""
    s = samples[i]
    if full is None or i <= full + STARTUP_GRACE:
        return "logon"
    if s.users < target or i >= len(samples) - 2:
        return "end"
    return "run"


def error_timeline(series: PdbSeries) -> dict[str, Any]:
    samples = series.samples
    if not samples:
        return {"rows": [], "phases": {}, "more": 0, "first_t": None, "last_t": None}
    target = max(s.users_max for s in samples)
    full = next((i for i, s in enumerate(samples) if s.users >= target > 0), None)
    rows = []
    phases = {"logon": 0, "run": 0, "end": 0}
    for i, s in enumerate(samples):
        if not s.errors:
            continue
        ph = phase_of(samples, i, full, target)
        phases[ph] += s.errors
        rows.append({"t": s.t, "errors": s.errors, "users": s.users, "users_max": s.users_max,
                     "tps": s.tps, "phase": ph})
    return {"rows": rows[:MAX_WHEN], "more": max(0, len(rows) - MAX_WHEN), "phases": phases,
            "first_t": samples[0].t, "last_t": samples[-1].t}


def error_text(path: Path) -> dict[str, Any]:
    """Every error line of the charbench log with the lines around it, as blocks."""
    if not path.is_file():
        return {"blocks": [], "error_lines": 0, "suppressed": False, "truncated": False}
    with path.open("r", encoding="utf-8", errors="replace") as fh:
        lines = [strip_ansi(ln.rstrip("\n")) for ln in fh]
    keep: list[tuple[int, int]] = []
    count = 0
    suppressed = False
    for i, ln in enumerate(lines):
        if SUPPRESSED.search(ln):
            suppressed = True
            keep.append((i, i))
        if ERR_REGEX.search(ln):
            count += 1
            lo, hi = max(0, i - CONTEXT_BEFORE), min(len(lines) - 1, i + CONTEXT_AFTER)
            # the stack ends at the first blank line
            for j in range(i + 1, hi + 1):
                if not lines[j].strip():
                    hi = j - 1
                    break
            keep.append((lo, hi))
    merged: list[list[int]] = []
    for lo, hi in sorted(keep):
        if merged and lo <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], hi)
        else:
            merged.append([lo, hi])
    blocks, used, truncated = [], 0, False
    for lo, hi in merged:
        if used >= MAX_LINES:
            truncated = True
            break
        take = lines[lo:hi + 1][:MAX_LINES - used]
        used += len(take)
        blocks.append({"line": lo + 1, "text": [t[:TEXT_MAX] for t in take]})
    return {"blocks": blocks, "error_lines": count, "suppressed": suppressed, "truncated": truncated}


def explain(failed: int, timeline: dict[str, Any], text: dict[str, Any],
            result: dict[str, Any] | None) -> list[str]:
    """Plain sentences on what the details say."""
    out = []
    ph = timeline.get("phases") or {}
    if failed:
        if ph.get("end") and ph["end"] == failed:
            out.append("Every failure was counted while the run was ending, as charbench stopped the users. "
                       "Transactions cut off by the stop count as failed; this is usually not a database problem.")
        elif ph.get("logon") and ph["logon"] == failed:
            out.append("Every failure was counted while the users were logging on.")
        elif ph.get("run"):
            out.append(f"{ph['run']:,} of the failures happened during the steady part of the run.")
    if failed and not text["error_lines"]:
        out.append("charbench printed no error text for these failures, so the log cannot say which "
                   "ORA- error it was. The transaction types and times below show where to look in the "
                   "database (alert log, AWR or ASH for that time).")
    elif text["suppressed"]:
        out.append("charbench prints only the first error in full and counts the rest; the text below is "
                   "that first error, the others may differ.")
    if result is None:
        out.append("The Swingbench result file could not be read, so the failures per transaction type are "
                   "not known.")
    elif failed and not any(e["failed"] for e in result["by_transaction"]):
        out.append("The Swingbench result file does not list failures per transaction type.")
    return out


def failure_details(run_dir: Path, pdb: str, started: float) -> dict[str, Any]:
    log = run_dir / f"{pdb}-charbench.log"
    series = PdbSeries.from_file(log, started)
    timeline = error_timeline(series)
    text = error_text(log)
    result = read_result_failures(run_dir / f"{pdb}-results.xml")
    failed = series.errors_total
    return {"pdb": pdb, "failed": failed, "transactions": series.transactions_total,
            "names": {k: TXN_LABELS.get(k, k) for k in series.names},
            "by_transaction": result["by_transaction"] if result else [],
            "result_texts": result["texts"] if result else [],
            "result_read": result is not None,
            "when": timeline, "log": text, "notes": explain(failed, timeline, text, result)}
