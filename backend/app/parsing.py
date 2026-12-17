"""Parsers for sqlplus output. Success is judged by explicit tokens, never by exit code alone."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .sqlbuild import (PDB_TOKEN, SB_INVALID_TOKEN, SB_MISSING_TOKEN, SB_ROWS_TOKEN, SEG_OPEN_TOKEN, SEG_TOKEN,
                       SOE_CHECK_TOKEN, SOE_IDS_ERR_TOKEN, SOE_IDS_TOKEN,
                       SOE_RESOLVE_TOKEN, SRC_ERR_TOKEN, SRC_FN_TOKEN, SRC_INFO_TOKEN, SRC_TOKEN)

ORA_LINE = re.compile(r"(ORA|TNS|SP2)-[0-9]+")
TIMEOUT_CODES = (124, 137)          # GNU timeout / SIGKILL, as the script checks
DETAIL_MAX = 200


def first_error(output: str) -> str:
    """First line containing ORA-/TNS-/SP2-, else the first non-blank line (as `grep -m1` would)."""
    lines = output.splitlines()
    for line in lines:
        if ORA_LINE.search(line):
            return line.strip()
    for line in lines:
        if line.strip():
            return line.strip()
    return ""


def _clean(detail: str) -> str:
    return detail.replace("\t", " ")[:DETAIL_MAX]


@dataclass
class CheckResult:
    status: str            # OK | FAIL
    detail: str            # instance name when OK, reason when FAIL
    instance: str | None = None
    ids: "IdsResult | None" = field(default=None, compare=False)   # customer ID check, when it ran
    warning: str | None = field(default=None, compare=False)       # run-as user: ORDERENTRY not resolved

    @property
    def warnings(self) -> str | None:
        """Every warning of the check (run-as access, customer IDs), or None."""
        parts = [w for w in (self.warning, self.ids.warning if self.ids is not None else None) if w]
        return _clean("; ".join(parts)) if parts else None


def parse_check(pdb: str, output: str, exit_code: int | None, timed_out: bool, timeout_s: int,
                run_as: str = "", owner: str = "SOE", benchmark: str = "soe") -> CheckResult:
    """Same decision as check_pdb() in run_charbench_all_pdbs.sh.

    run_as: the user that logged in when it is not the schema owner (see sqlbuild.check_sql): it must see
    the owner's core tables and resolve CUSTOMERS without a schema prefix; not resolving the ORDERENTRY
    package only gives a warning, because client-side configurations do not call it.

    benchmark="stresstest": the last field counts CREATE TABLE privileges instead of SOE tables."""
    lines = output.splitlines()
    line = next((ln for ln in lines if ln.startswith(SOE_CHECK_TOKEN)), None)
    if line is not None:
        parts = line.split("|")
        parts += [""] * (4 - len(parts))
        con, inst, ntab = (re.sub(r"\s", "", p) for p in parts[1:4])
        if con.upper() != pdb.upper():
            return CheckResult("FAIL", _clean(f"connected to container {con}, expected {pdb}"))
        if benchmark == "stresstest":
            if not ntab.isdigit() or ntab == "0":
                who = run_as or "user"
                return CheckResult("FAIL", _clean(f"{who} cannot create tables (the Stress Test creates stressTestTable)"))
            return CheckResult("OK", _clean(inst), inst)
        if ntab != "4":
            if run_as:
                return CheckResult("FAIL", _clean(f"{run_as} sees {ntab}/4 core tables of {owner}: {owner} is not "
                                                  f"loaded or {run_as} lacks grants on its tables"))
            return CheckResult("FAIL", _clean(f"SOE schema missing or incomplete ({ntab}/4 core tables)"))
        warning = None
        if run_as:
            res = next((ln for ln in lines if ln.startswith(SOE_RESOLVE_TOKEN)), None)
            if res is None:
                reason = first_error(output) or f"no access check result (exit code {exit_code})"
                return CheckResult("FAIL", _clean(f"{run_as} access check did not finish: {reason}"))
            what, _, err = res[len(SOE_RESOLVE_TOKEN):].partition("|")
            err = err.strip()
            if what == "TABLE":
                return CheckResult("FAIL", _clean(f"{run_as} cannot use CUSTOMERS without the {owner}. prefix "
                                                  f"({err}): create synonyms or a logon trigger that sets "
                                                  f"CURRENT_SCHEMA = {owner}"))
            if what == "PACKAGE":
                warning = _clean(f"{run_as} cannot execute {owner}.ORDERENTRY ({err}): server-side "
                                 f"configs fail; grant EXECUTE and make it resolve")
        return CheckResult("OK", _clean(inst), inst, warning=warning)
    if timed_out or exit_code in TIMEOUT_CODES:
        return CheckResult("FAIL", f"timed out after {timeout_s}s")
    reason = first_error(output) or f"no output from sqlplus (exit code {exit_code})"
    return CheckResult("FAIL", _clean(reason))


def parse_schema_check(pdb: str, output: str, exit_code: int | None, timed_out: bool, timeout_s: int,
                       user: str, label: str, required: list[str] | tuple[str, ...],
                       optional: list[str] | tuple[str, ...] = (), data_table: str = "",
                       setup: str = "") -> CheckResult:
    """Decision for sqlbuild.schema_check_sql: FAIL when a required object is missing or does not compile;
    a warning when an optional object is missing or the data table is empty."""
    lines = output.splitlines()
    line = next((ln for ln in lines if ln.startswith(SOE_CHECK_TOKEN)), None)
    if line is None:
        if timed_out or exit_code in TIMEOUT_CODES:
            return CheckResult("FAIL", f"timed out after {timeout_s}s")
        reason = first_error(output) or f"no output from sqlplus (exit code {exit_code})"
        return CheckResult("FAIL", _clean(reason))
    parts = line.split("|") + ["", "", ""]
    con, inst = (re.sub(r"\s", "", x) for x in parts[1:3])
    if con.upper() != pdb.upper():
        return CheckResult("FAIL", _clean(f"connected to container {con}, expected {pdb}"))
    missing = [ln[len(SB_MISSING_TOKEN):].strip() for ln in lines if ln.startswith(SB_MISSING_TOKEN)]
    invalid = [ln[len(SB_INVALID_TOKEN):].strip() for ln in lines if ln.startswith(SB_INVALID_TOKEN)]
    req = {x.upper() for x in required}
    missing_req = [m for m in missing if m.upper() in req]
    missing_opt = [m for m in missing if m.upper() not in req]
    if missing_req:
        shown = ", ".join(missing_req[:6]) + (f" and {len(missing_req) - 6} more" if len(missing_req) > 6 else "")
        how = f"; create it with {setup}" if setup else ""
        return CheckResult("FAIL", _clean(f"{label}: {user} lacks {len(missing_req)}/{len(req)} objects ({shown}){how}"))
    if invalid:
        return CheckResult("FAIL", _clean(f"{label}: invalid in {user}: {', '.join(invalid[:4])} (recompile it)"))
    warnings = []
    if missing_opt:
        warnings.append(f"{', '.join(missing_opt)} not in {user} (only some modes use it)")
    if data_table:
        rows = next((ln[len(SB_ROWS_TOKEN):].strip() for ln in lines if ln.startswith(SB_ROWS_TOKEN)), None)
        if rows == "0":
            warnings.append(f"{data_table} is empty: the {label} schema has no data loaded")
        elif rows is not None and rows != "1":
            warnings.append(f"could not read {data_table}: {rows[4:] or rows}")
    return CheckResult("OK", _clean(inst), inst, warning=_clean("; ".join(warnings)) if warnings else None)


SPARSE_IDS_WARN_PCT = 5.0       # warn when more than this share of the customer ID range has no row


@dataclass
class IdsResult:
    ok: bool                    # the query ran and returned a range
    lo: int | None = None
    hi: int | None = None
    found: int | None = None
    source: str = ""            # META (ORDERENTRY_METADATA) | TABLE (min/max of CUSTOMERS)
    error: str = ""

    @property
    def missing_pct(self) -> float | None:
        if not self.ok or self.lo is None or self.hi is None or self.found is None or self.hi < self.lo:
            return None
        size = self.hi - self.lo + 1
        return round(100.0 * (size - min(self.found, size)) / size, 1)

    @property
    def warning(self) -> str | None:
        """Text for the PDB when the workload would hit missing customers, or the ID check failed."""
        if not self.ok:
            return _clean(f"customer ID check did not run: {self.error}")
        pct = self.missing_pct
        if pct is None:
            return _clean(f"customer ID range is empty ({self.lo}..{self.hi})")
        if pct <= SPARSE_IDS_WARN_PCT:
            return None
        where = "ORDERENTRY_METADATA" if self.source == "META" else "CUSTOMERS min/max"
        return _clean(f"SOE customer IDs sparse: {pct}% of {self.lo}..{self.hi} ({where}) have no customer; "
                      f"New Order fails with ORA-01403 on about that share")


def parse_soe_ids(output: str, exit_code: int | None, timed_out: bool, timeout_s: int) -> IdsResult:
    for ln in output.splitlines():
        if ln.startswith(SOE_IDS_TOKEN):
            parts = [p.strip() for p in ln[len(SOE_IDS_TOKEN):].split("|")]
            try:
                src, lo, hi, found = parts[0], int(parts[1]), int(parts[2]), int(parts[3])
            except (IndexError, ValueError):
                return IdsResult(False, error=f"unexpected output: {ln.strip()}")
            return IdsResult(True, lo, hi, found, src)
        if ln.startswith(SOE_IDS_ERR_TOKEN):
            return IdsResult(False, error=ln[len(SOE_IDS_ERR_TOKEN):].strip() or "unknown error")
    if timed_out or exit_code in TIMEOUT_CODES:
        return IdsResult(False, error=f"timed out after {timeout_s}s")
    return IdsResult(False, error=first_error(output) or f"no output from sqlplus (exit code {exit_code})")


STATEMENT_MAX = 1000
STATEMENT_LINES = 60
FN_HEADER = re.compile(r"^\s*(FUNCTION|PROCEDURE)\s+([A-Za-z0-9_$#\"]+)", re.I)
BARE_RAISE = re.compile(r"^raise\s*;$", re.I)


@dataclass
class SourceResult:
    """The PL/SQL statement that raised a workload error (see sqlbuild.plsql_source_sql)."""
    ok: bool
    statement: str = ""                                          # from the failing line to its ';'
    functions: dict[int, str] = field(default_factory=dict)     # frame line -> subprogram name
    error: str = ""
    raised_at: int | None = None                                 # frame line of the failing statement
    reraised: list[int] = field(default_factory=list)            # frames that are a bare RAISE;


def statement_at(lines: dict[int, str], start: int) -> str:
    """Code from `start` to the first ';' (comments after -- dropped), whitespace collapsed."""
    parts = []
    for ln in range(start, start + STATEMENT_LINES):
        if ln not in lines:
            break
        code = lines[ln].split("--", 1)[0].strip()
        if code:
            parts.append(code)
        if ";" in code:
            break
    return " ".join(" ".join(parts).split())


def parse_plsql_source(output: str, exit_code: int | None, timed_out: bool, timeout_s: int,
                       frames: list[int] | tuple[int, ...] = (), obj: str = "the package",
                       user: str = "") -> SourceResult:
    """frames: the ORA-06512 line numbers in this package, innermost first. The first one that is not a
    bare RAISE (an exception handler re-raising) is where the error happened. obj (OWNER.NAME) and
    user only word the errors: wrapped, missing or too short body."""
    src: dict[int, str] = {}
    fns: dict[int, str] = {}
    info: tuple[int, bool] | None = None
    for ln in output.splitlines():
        if ln.startswith(SRC_ERR_TOKEN):
            return SourceResult(False, error=_clean(ln[len(SRC_ERR_TOKEN):].strip() or "unknown error"))
        if ln.startswith(SRC_INFO_TOKEN):
            num, _, wrapped = ln[len(SRC_INFO_TOKEN):].strip().partition("|")
            if num.isdigit():
                info = (int(num), wrapped.strip().upper() == "Y")
            continue
        for token in (SRC_FN_TOKEN, SRC_TOKEN):      # SRCFN| first: SRC| is its prefix
            if ln.startswith(token):
                num, _, text = ln[len(token):].partition("|")
                if num.strip().isdigit():
                    if token == SRC_FN_TOKEN:
                        m = FN_HEADER.match(text)
                        if m:
                            fns[int(num)] = m[2].strip('"').lower()
                    else:
                        src[int(num)] = text
                break
    first = frames[0] if frames else None
    if info is not None:
        max_line, wrapped = info
        line = f"line {first}" if first else "the failing line"
        if wrapped:
            return SourceResult(False, error=_clean(f"package body {obj} is wrapped (installed obfuscated); "
                                                    f"the source of {line} cannot be read"))
        if max_line == 0:
            who = f" to {user.upper()}" if user else ""
            return SourceResult(False, error=_clean(f"no package body {obj} visible{who}"))
        if frames and max_line < max(frames):
            return SourceResult(False, error=_clean(f"package body {obj} has only {max_line} lines, fewer than "
                                                    f"{max(frames)}: it was replaced since the run"))
    if src or fns:
        start = first if first is not None else min(src, default=0)
        reraised = [f for f in frames if BARE_RAISE.match(statement_at(src, f))]
        raised_at = next((f for f in frames if f not in reraised), start)
        return SourceResult(True, statement_at(src, raised_at)[:STATEMENT_MAX], fns,
                            raised_at=raised_at if frames else None, reraised=reraised)
    if timed_out or exit_code in TIMEOUT_CODES:
        return SourceResult(False, error=f"timed out after {timeout_s}s")
    return SourceResult(False, error=_clean(first_error(output) or "package source not found (no SRC| lines)"))


@dataclass
class PdbRow:
    name: str
    con_uid: str
    rw_instances: int = 0
    restricted: bool = False
    instances: list[dict] = field(default_factory=list)   # {inst_id, instance, open_mode, restricted}


def parse_inventory(output: str) -> dict[str, PdbRow]:
    pdbs: dict[str, PdbRow] = {}
    for line in output.splitlines():
        if not line.startswith(PDB_TOKEN):
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) < 7 or not parts[3].isdigit():
            continue
        _, name, con_uid, inst_id, mode, inst_name, restricted = parts[:7]
        row = pdbs.setdefault(name, PdbRow(name, con_uid))
        row.instances.append({"inst_id": int(inst_id), "instance": inst_name, "open_mode": mode,
                              "restricted": restricted.upper() == "YES"})
        if mode == "READ WRITE":
            row.rw_instances += 1
        row.restricted = row.restricted or restricted.upper() == "YES"
    return pdbs


def parse_schema_sizes(output: str) -> tuple[dict[str, dict[str, int]], set[str]]:
    """SEG|pdb|owner|bytes and SEGOPEN|pdb lines -> ({pdb: {owner: bytes}}, {pdbs that were looked at})."""
    sizes: dict[str, dict[str, int]] = {}
    opened: set[str] = set()
    for line in output.splitlines():
        if line.startswith(SEG_OPEN_TOKEN):
            name = line[len(SEG_OPEN_TOKEN):].strip()
            if name:
                opened.add(name)
            continue
        if not line.startswith(SEG_TOKEN):
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) != 4 or not parts[1] or not parts[2] or not parts[3].isdigit():
            continue
        per = sizes.setdefault(parts[1], {})
        per[parts[2]] = per.get(parts[2], 0) + int(parts[3])
    return sizes, opened


def parse_preflight(output: str) -> dict[str, tuple[str, int]]:
    """name|con_uid|rw lines -> {name: (con_uid, rw)}; malformed lines are skipped like the script does."""
    out: dict[str, tuple[str, int]] = {}
    for line in output.splitlines():
        parts = [re.sub(r"\s", "", p) for p in line.split("|")]
        if len(parts) == 3 and parts[0] and parts[1] and parts[2].isdigit():
            out[parts[0]] = (parts[1], int(parts[2]))
    return out
