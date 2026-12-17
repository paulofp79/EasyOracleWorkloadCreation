"""Time series from charbench's per-second table, for the live throughput charts.

charbench (Swingbench 2.7) prints, once per second (ANSI colour codes removed):

    Time      Users       TPM      TPS     Errors   NCR    UCD    BP     OP     PO     BO     SQ     WQ     WA
    09:17:12  [8/8]       130      130     1        43     11     18     56     26     52     0      0      0

TPM is the transactions of the last minute, TPS those of the last second, Errors the failed transactions
of the interval, and the columns after Errors the average response time (ms) of each transaction type
(the header names them). Older builds print the users as a plain number.

`PdbSeries` keeps one PDB's samples. `RunStats` adds the PDBs up second by second: each PDB counts with
its latest sample of at most HOLD_S seconds before, so a PDB whose line lands a little late, or skips a
second, does not make the total jump. Errors are counted once, in the second their sample is consumed.
Response times are averaged across PDBs, weighted by each PDB's TPS. Each PDB's share of the TPS total is
kept too (`by_pdb`), for the stacked TPS chart.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

# ESC[..m colour codes; also the same codes when the ESC byte was lost on the way (copy and paste).
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\[[0-9;]*m")
HEADER = re.compile(r"^\s*Time\s+Users\s+TPM\s+TPS\s+Errors((?:\s+\S+)*)\s*$")
ROW = re.compile(r"^\s*(\d{1,2}):(\d{2}):(\d{2})\s+(?:\[(\d+)/(\d+)\]|(\d+))\s+(\d+)\s+(\d+)\s+(\d+)"
                 r"((?:\s+\d+(?:\.\d+)?)*)\s*$")
DEFAULT_NAMES = ["NCR", "UCD", "BP", "OP", "PO", "BO", "SQ", "WQ", "WA"]
TXN_LABELS = {"NCR": "New customer", "UCD": "Update customer", "BP": "Browse products", "OP": "Order products",
              "PO": "Process orders", "BO": "Browse orders", "SQ": "Sales query", "WQ": "Warehouse query",
              "WA": "Warehouse activity",
              # Stress Test (Stress_Test.xml)
              "I": "Insert", "S": "Select", "U": "Update", "D": "Delete"}
STARTUP_GRACE = 2     # rows after all users are logged on that still count as start-up
HOLD_S = 3          # a PDB's last sample still counts this many seconds later
LAG_S = 2           # live: seconds not totalled yet, so lines that arrive a little late are in
MAX_NAMES = 16
DAY = 86400


def strip_ansi(text: str) -> str:
    return ANSI.sub("", text)


def utc_offset_s(at: float | None = None) -> int:
    """Offset of this server's local time (the clock charbench prints) from UTC."""
    at = time.time() if at is None else at
    return int(datetime.fromtimestamp(at).astimezone().utcoffset().total_seconds())


def to_epoch(seconds_of_day: int, ref: float) -> int:
    """Local wall-clock seconds of day -> epoch seconds, on the day that puts it closest to `ref`."""
    lt = time.localtime(ref)
    midnight = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))
    t = midnight + seconds_of_day
    if t - ref > DAY / 2:
        t -= DAY
    elif ref - t > DAY / 2:
        t += DAY
    return int(t)


@dataclass
class Sample:
    t: int                     # epoch seconds
    users: int                 # active sessions
    users_max: int
    tpm: int
    tps: int
    errors: int
    resp: list[float]


def parse_row(line: str) -> tuple[int, int, int, int, int, int, list[float]] | None:
    """(seconds of day, users, users max, TPM, TPS, errors, response times) of a table row, else None."""
    m = ROW.match(strip_ansi(line))
    if not m:
        return None
    hh, mm, ss = int(m[1]), int(m[2]), int(m[3])
    if hh > 23 or mm > 59 or ss > 59:
        return None
    users = int(m[4] if m[4] is not None else m[6])
    users_max = int(m[5]) if m[5] is not None else users
    resp = [float(x) for x in m[10].split()] if m[10] else []
    return hh * 3600 + mm * 60 + ss, users, users_max, int(m[7]), int(m[8]), int(m[9]), resp


def parse_header(line: str) -> list[str] | None:
    m = HEADER.match(strip_ansi(line))
    return m[1].split()[:MAX_NAMES] if m else None


@dataclass
class PdbSeries:
    names: list[str] = field(default_factory=lambda: list(DEFAULT_NAMES))
    samples: list[Sample] = field(default_factory=list)

    def feed(self, line: str, ref: float) -> Sample | None:
        """One output line; `ref` is a time near the line's (arrival time, or the previous sample)."""
        if "Time" in line:
            names = parse_header(line)
            if names is not None:
                self.names = names
                return None
        row = parse_row(line)
        if row is None:
            return None
        sod, users, users_max, tpm, tps, errors, resp = row
        s = Sample(to_epoch(sod, ref), users, users_max, tpm, tps, errors, resp)
        self.samples.append(s)
        return s

    @classmethod
    def from_lines(cls, lines: Iterable[str], start: float) -> "PdbSeries":
        ps = cls()
        ref = start
        for line in lines:
            s = ps.feed(line, ref)
            if s is not None:
                ref = s.t
        return ps

    @classmethod
    def from_file(cls, path: Path, start: float) -> "PdbSeries":
        if not path.is_file():
            return cls()
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            return cls.from_lines(fh, start)

    @property
    def errors_total(self) -> int:
        """Failed transactions: the Errors column is per interval, so they add up."""
        return sum(s.errors for s in self.samples)

    @property
    def transactions_total(self) -> int:
        return sum(s.tps for s in self.samples)

    def errors_at_startup_only(self) -> bool:
        """True when every failed transaction was counted while the users were logging on.

        charbench counts an error in the row after it printed it, so the rows up to STARTUP_GRACE
        after the first one with all users logged on still belong to the start-up. The target is the
        largest user count of the run: Swingbench 2.7 prints it on every row ([8/8]), older builds print
        only the current count, so there it is the highest count the run reached."""
        if not self.errors_total:
            return False
        target = max(s.users_max for s in self.samples)
        full = next((i for i, s in enumerate(self.samples) if s.users >= target > 0), None)
        if full is None:
            return False
        last_err = max(i for i, s in enumerate(self.samples) if s.errors)
        return last_err <= full + STARTUP_GRACE and len(self.samples) > full + STARTUP_GRACE

    def view(self, after: int | None = None) -> dict[str, Any]:
        rows = [[s.t, s.tps, s.tpm, s.errors, s.users, *s.resp] for s in self.samples
                if after is None or s.t > after]
        return {"names": self.names, "columns": ["t", "tps", "tpm", "errors", "users", *self.names], "points": rows}


class RunStats:
    """Per-PDB series plus their per-second total, built up incrementally."""

    def __init__(self) -> None:
        self.pdbs: dict[str, PdbSeries] = {}
        self.points: list[list[float]] = []     # [t, tps, tpm, errors, users, pdbs, resp...]
        self.pdb_points: list[list[float]] = []  # [t, tps of each PDB in self.pdbs order]; a row has no
        # value for a PDB added after it (the client reads that as 0)
        self._next_t: int | None = None
        self._cursor: dict[str, int] = {}
        self._current: dict[str, Sample] = {}

    def series(self, pdb: str) -> PdbSeries:
        ps = self.pdbs.get(pdb)
        if ps is None:
            ps = self.pdbs[pdb] = PdbSeries()
        return ps

    def feed(self, pdb: str, line: str, ref: float | None = None) -> Sample | None:
        return self.series(pdb).feed(line, time.time() if ref is None else ref)

    @property
    def names(self) -> list[str]:
        for ps in self.pdbs.values():
            if ps.samples:
                return ps.names
        return list(DEFAULT_NAMES)

    def last_t(self) -> int | None:
        ts = [ps.samples[-1].t for ps in self.pdbs.values() if ps.samples]
        return max(ts) if ts else None

    def total_until(self, end: int) -> None:
        """Add the totals of every second up to `end` that is not totalled yet."""
        if self._next_t is None:
            firsts = [ps.samples[0].t for ps in self.pdbs.values() if ps.samples]
            if not firsts:
                return
            self._next_t = min(firsts)
        n = len(self.names)
        for t in range(self._next_t, end + 1):
            tps = tpm = errors = users = count = 0
            wsum = [0.0] * n
            plain = [0.0] * n
            shares: list[float] = []
            for pdb, ps in self.pdbs.items():
                shares.append(0)
                i = self._cursor.get(pdb, 0)
                samples = ps.samples
                while i < len(samples) and samples[i].t <= t:
                    self._current[pdb] = samples[i]
                    errors += samples[i].errors
                    i += 1
                self._cursor[pdb] = i
                cur = self._current.get(pdb)
                if cur is None or t - cur.t >= HOLD_S:
                    continue
                count += 1
                tps += cur.tps
                shares[-1] = cur.tps
                tpm += cur.tpm
                users += cur.users
                for k, r in enumerate(cur.resp[:n]):
                    wsum[k] += r * cur.tps
                    plain[k] += r
            if tps:
                resp = [round(w / tps, 1) for w in wsum]
            else:
                resp = [round(p / count, 1) if count else 0.0 for p in plain]
            self.points.append([t, tps, tpm, errors, users, count, *resp])
            self.pdb_points.append([t, *shares])
        self._next_t = max(self._next_t, end + 1)

    def view(self, after: int | None = None, live: bool = False) -> dict[str, Any]:
        last = self.last_t()
        if last is not None:
            self.total_until(min(int(time.time()) - LAG_S, last) if live else last)
        names = self.names
        pts = self.points if after is None else [p for p in self.points if p[0] > after]
        by = self.pdb_points if after is None else [p for p in self.pdb_points if p[0] > after]
        return {"names": names, "labels": {k: TXN_LABELS.get(k, k) for k in names},
                "columns": ["t", "tps", "tpm", "errors", "users", "pdbs", *names], "points": pts,
                "pdbs": sum(1 for ps in self.pdbs.values() if ps.samples),
                "by_pdb": {"names": list(self.pdbs), "points": by}}


def from_run_dir(run_dir: Path, items: list[dict[str, Any]]) -> RunStats:
    """Rebuild the series of a finished run from its charbench logs."""
    rs = RunStats()
    for it in items:
        start = it.get("started_at")
        if not start:
            continue
        ref = datetime.fromisoformat(start.replace("Z", "+00:00")).timestamp()
        ps = PdbSeries.from_file(run_dir / f"{it['pdb']}-charbench.log", ref)
        if ps.samples:
            rs.pdbs[it["pdb"]] = ps
    return rs
