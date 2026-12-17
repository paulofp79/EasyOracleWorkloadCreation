"""Error text in charbench logs: exit code 0 does not prove the database had no errors.

charbench prints the first error of a run in full and then only counts the rest ("Further occurences
will be supressed but the error count will be incremented"). One printed error is several matching
lines: the exception (`java.sql.SQLException: ORA-01403: no data found`) and its PL/SQL call stack
(`ORA-06512: at "SOE.ORDERENTRY", line 534`, ...). The failed transactions are counted in the Errors
column of the per-second table (see charbench_stats).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .charbench_stats import strip_ansi

# Same pattern as run_charbench_all_pdbs.sh (grep -E).
ERR_REGEX = re.compile(r"ORA-[0-9]{5}|TNS-[0-9]{5}|SQLException|Exception|Connection refused|Connection reset")
FIRST_MAX = 150
# ORA-06512: at "SOE.ORDERENTRY", line 534   (anonymous blocks: ORA-06512: at line 1)
STACK_LINE = re.compile(r'ORA-06512: at "([A-Za-z0-9_$#]+)\.([A-Za-z0-9_$#]+)", line (\d+)')
ORA_CODE = re.compile(r"ORA-[0-9]{5}")
STACK_MAX = 10


@dataclass(frozen=True)
class PlsqlFrame:
    owner: str
    name: str
    line: int

    def __str__(self) -> str:
        return f"{self.owner}.{self.name} line {self.line}"


@dataclass
class ScanResult:
    error_lines: int
    first_error: str
    # PL/SQL stack of the first error as printed: innermost first, a re-raise before the line it
    # re-raises.
    stack: list[PlsqlFrame] = field(default_factory=list)

    @property
    def error_code(self) -> str:
        m = ORA_CODE.search(self.first_error)
        return m[0] if m else ""

    def where(self, functions: dict[int, str] | None = None, raised_at: int | None = None,
              reraised: list[int] | tuple[int, ...] = ()) -> str:
        """Where the first error happened, or '' without a PL/SQL stack.

        Without the source (raised_at None) the frames are only listed: the first one is often a bare
        RAISE in an exception handler, not the statement that failed:
            'ORA-01403 in SOE.ORDERENTRY, stack: line 534, line 441'
        With it (see parsing.parse_plsql_source):
            'ORA-01403 at SOE.ORDERENTRY line 441 (neworder), re-raised at line 534 (neworder)'
        functions: subprogram per frame line of the package, shown after the line."""
        if not self.stack:
            return ""
        fns = functions or {}
        top = self.stack[0]
        code = self.error_code or "error"

        def frame(f: PlsqlFrame) -> str:
            same = (f.owner, f.name) == (top.owner, top.name)
            text = f"line {f.line}" if same else str(f)
            return text + (f" ({fns[f.line]})" if same and f.line in fns else "")

        if raised_at is None:
            return f"{code} in {top.owner}.{top.name}, stack: " + ", ".join(frame(f) for f in self.stack)
        idx = next((i for i, f in enumerate(self.stack)
                    if f.line == raised_at and (f.owner, f.name) == (top.owner, top.name)), 0)
        main = self.stack[idx]
        text = f"{code} at {main.owner}.{main.name} {frame(main)}"
        callers = [frame(f) for f in self.stack[idx + 1:] if f.line not in reraised]
        if callers:
            text += " (called from " + ", ".join(callers) + ")"
        again = [frame(f) for f in self.stack if f.line in reraised and f is not main]
        if again:
            text += ", re-raised at " + ", ".join(again)
        return text


class LogScanner:
    def __init__(self) -> None:
        self.count = 0
        self.first = ""
        self.stack: list[PlsqlFrame] = []
        self._in_first = False          # reading the call stack that follows the first error

    def feed(self, line: str) -> None:
        if not ERR_REGEX.search(line):
            self._in_first = False
            return
        self.count += 1
        clean = strip_ansi(line.rstrip("\n")).replace("\t", " ")
        if not self.first:
            self.first = clean[:FIRST_MAX]
            self._in_first = True
            return
        if self._in_first:
            m = STACK_LINE.search(clean)
            if m and len(self.stack) < STACK_MAX:
                self.stack.append(PlsqlFrame(m[1].upper(), m[2].upper(), int(m[3])))

    def result(self) -> ScanResult:
        return ScanResult(self.count, self.first, list(self.stack))


def scan_text(lines) -> ScanResult:
    sc = LogScanner()
    for line in lines:
        sc.feed(line)
    return sc.result()


def scan_file(path: Path) -> ScanResult:
    if not path.is_file():
        return ScanResult(0, "")
    with path.open("r", encoding="utf-8", errors="replace") as fh:
        return scan_text(fh)
