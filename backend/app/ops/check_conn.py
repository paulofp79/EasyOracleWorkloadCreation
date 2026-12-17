"""SOE connection check (run_charbench_all_pdbs.sh step 1), standalone or as phase 1 of a workload."""
from __future__ import annotations

import asyncio
import shlex
from pathlib import Path
from typing import Any

from ..db import utcnow
from ..engine.runner import ToolNotFound
from ..naming import pdb_connect_string, run_as_user, schema_user, workload_login
from ..parsing import IdsResult, parse_check, parse_schema_check, parse_soe_ids
from ..sqlbuild import check_sql, schema_check_sql, soe_ids_sql
from .. import workloads
from .base import Operation, PlanError, SysPasswordMissing
from .inventory import InventoryError, query_preflight

NOLOG = ["sqlplus", "-L", "-s", "/nolog"]
TIMEOUT_GRACE = 5          # timeout -k 5
CONN_DIR = "connection-check"
SHOW_FAILED = 20
IDS_MIN_TIMEOUT = 120      # the customer ID count reads the whole CUSTOMERS primary key

CONNECTION_PARAMS = {"prefix": "prefix", "scan_host": "scan_host", "scan_port": "scan_port",
                     "service_suffix": "service_suffix", "log_dir": "abs_path",
                     "cdb_connect": "cdb_connect", "cdb_service": "cdb_service"}
CHECK_PARAMS = {"check_timeout": "positive_int", "check_parallel": "positive_int"}


def connect_for(params: dict[str, Any], pdb: str) -> str:
    return pdb_connect_string(pdb, params["scan_host"], params["scan_port"], params["service_suffix"])


def login_for(params: dict[str, Any]) -> str:
    """User the check and charbench log in as: the run-as user (e.g. SOE_APP) or the schema owner; for a
    workload with its own schema (Sales History, TPC-H, ...), that schema's user."""
    if workloads.family(params.get("benchmark")) == "schema":
        return schema_owner_for(params)
    return workload_login(params.get("schema_prefix", ""), params.get("run_as_user", ""))


def schema_owner_for(params: dict[str, Any]) -> str:
    """Schema the workload runs on: SOE / <PREFIX>_SOE, or the workload's own schema user."""
    if workloads.family(params.get("benchmark")) == "schema":
        return (params.get("workload_schema") or workloads.spec(params.get("benchmark")).user).upper()
    return schema_user(params.get("schema_prefix", ""))


def run_as_for(params: dict[str, Any]) -> str:
    """The run-as user when it is not the schema owner, else '' (always '' for a workload with its own schema)."""
    if workloads.family(params.get("benchmark")) == "schema":
        return ""
    return run_as_user(params.get("schema_prefix", ""), params.get("run_as_user", ""))


async def soe_ids_check(runner, password: str, connect: str, user: str, log_path: Path, timeout: int,
                        on_start=None) -> IdsResult | None:
    """Customer ID range vs. real customers (see sqlbuild.soe_ids_sql). None when cancelled."""
    timeout = max(timeout, IDS_MIN_TIMEOUT)
    r = await runner.run(NOLOG, stdin_text=soe_ids_sql(password, connect, user), log_path=log_path,
                         timeout=timeout, timeout_grace=TIMEOUT_GRACE, on_start=on_start)
    if r.cancelled:
        return None
    return parse_soe_ids(r.output, r.exit_code, r.timed_out, timeout)


async def run_checks(ctx, pdbs: list[str], *, ok_state: str = "ok", fail_state: str = "failed") -> dict[str, Any]:
    """Check every PDB, at most check_parallel at a time. Returns {pdb: CheckResult} plus writes
    connection-check/<PDB>.log, connections.tsv and the per-PDB last check."""
    p = ctx.params
    conn_dir = ctx.run_dir / CONN_DIR
    conn_dir.mkdir(mode=0o700, exist_ok=True)
    sem = asyncio.Semaphore(p["check_parallel"])
    password = ctx.op.secrets["soe_password"]
    user, run_as, owner = login_for(p), run_as_for(p), schema_user(p.get("schema_prefix", ""))
    benchmark = p.get("benchmark", "soe")
    fam, wl = workloads.family(benchmark), workloads.spec(benchmark)
    if fam == "schema":
        owner = schema_owner_for(p)
    results: dict[str, Any] = {}

    def check_text(pdb: str) -> str:
        if fam == "schema":
            return schema_check_sql(password, connect_for(p, pdb), user, wl.objects + wl.optional, wl.data_table)
        return check_sql(password, connect_for(p, pdb), user, owner if run_as else "", benchmark)

    def decide(pdb: str, r) -> Any:
        if fam == "schema":
            return parse_schema_check(pdb, r.output, r.exit_code, r.timed_out, p["check_timeout"], owner, wl.label,
                                      wl.objects, wl.optional, wl.data_table, wl.setup)
        return parse_check(pdb, r.output, r.exit_code, r.timed_out, p["check_timeout"], run_as, owner, benchmark)

    async def one(pdb: str) -> None:
        async with sem:
            if ctx.cancelled:
                return
            ctx.set_item(pdb, state="checking", started_at=utcnow())
            r = await ctx.runner.run(
                NOLOG, stdin_text=check_text(pdb),
                log_path=conn_dir / f"{pdb}.log",
                timeout=p["check_timeout"], timeout_grace=TIMEOUT_GRACE,
                on_start=lambda res: ctx.set_item(pdb, pid=res.pid, pgid=res.pgid, proc_starttime=res.starttime))
            if r.cancelled:
                ctx.set_item(pdb, state="cancelled", ended_at=utcnow(), detail="stopped by the user",
                             exit_code=r.exit_code)
                return
            res = decide(pdb, r)
            warning = res.warnings
            if res.status == "OK" and fam == "soe":
                # Data check: random customer IDs that have no row make New Order fail with ORA-01403.
                ids = await soe_ids_check(
                    ctx.runner, password, connect_for(p, pdb), user,
                    conn_dir / f"{pdb}.log", p["check_timeout"],
                    on_start=lambda res_: ctx.set_item(pdb, pid=res_.pid, pgid=res_.pgid,
                                                       proc_starttime=res_.starttime))
                if ids is None:
                    ctx.set_item(pdb, state="cancelled", ended_at=utcnow(), detail="stopped by the user")
                    return
                res.ids = ids
                warning = res.warnings
            results[pdb] = res
            ctx.set_item(pdb, state=ok_state if res.status == "OK" else fail_state, check_status=res.status,
                         check_detail=res.detail, instance=res.instance, exit_code=r.exit_code,
                         ended_at=utcnow(), detail=None if res.status == "OK" else res.detail,
                         check_warning=warning)
            ctx.db.upsert_last_check(pdb, res.status, res.detail, res.instance, ctx.run_id,
                                     owner, warning=warning)

    await asyncio.gather(*(one(pdb) for pdb in pdbs))

    lines = ["pdb\tstatus\tdetail"]
    for pdb in pdbs:
        if pdb in results:
            lines.append(f"{pdb}\t{results[pdb].status}\t{results[pdb].detail}")
        else:
            lines.append(f"{pdb}\t{'CANCELLED' if ctx.cancelled else 'FAIL'}\t"
                         f"{'stopped before the check finished' if ctx.cancelled else 'no result recorded'}")
    ctx.write_artifact("connections.tsv", "\n".join(lines) + "\n")
    return results


def check_summary(pdbs: list[str], results: dict[str, Any]) -> dict[str, Any]:
    failed = [(p, results[p].detail) for p in pdbs if p in results and results[p].status != "OK"]
    warned = [(p, results[p].warnings) for p in pdbs if p in results and results[p].warnings]
    return {"checked": len(results), "ok": sum(1 for r in results.values() if r.status == "OK"),
            "failed": len(failed), "failed_pdbs": [{"pdb": p, "detail": d} for p, d in failed[:SHOW_FAILED]],
            "failed_more": max(0, len(failed) - SHOW_FAILED),
            "warned": len(warned), "warned_pdbs": [{"pdb": p, "detail": d} for p, d in warned[:SHOW_FAILED]],
            "warned_more": max(0, len(warned) - SHOW_FAILED)}


def requirements(params: dict[str, Any]) -> dict[str, Any]:
    """What the chosen workload needs in each PDB, for the plan."""
    wl = workloads.spec(params.get("benchmark"))
    return {"label": wl.label, "family": wl.family, "schema": schema_owner_for(params), "objects": list(wl.objects),
            "optional": list(wl.optional), "data_table": wl.data_table, "setup": wl.setup,
            "setup_sql": wl.setup_sql or None}


def log_warnings(ctx, summary: dict[str, Any]) -> None:
    if not summary["warned"]:
        return
    what = "SOE data" if workloads.family(ctx.params.get("benchmark")) == "soe" else "schema"
    ctx.log(f"{what} warning for {summary['warned']} PDB(s) (the workload still runs):")
    for w in summary["warned_pdbs"]:
        ctx.log(f"  {w['pdb']}: {w['detail']}")
    if summary["warned_more"]:
        ctx.log(f"  ... and {summary['warned_more']} more")


class CheckConnections(Operation):
    type = "check"
    PARAMS = {**CONNECTION_PARAMS, **CHECK_PARAMS, "first": "pdb_number", "last": "pdb_number"}
    OPTIONAL = {"pdbs": "pdb_names", "schema_prefix": "schema_prefix", "benchmark": "benchmark",
                "workload_schema": "oracle_user"}
    PROFILE_DEFAULTS = {"prefix": "prefix", "first": "workload_first", "last": "workload_last",
                        "schema_prefix": "schema_prefix", "benchmark": "benchmark",
                        "scan_host": "scan_host", "scan_port": "scan_port", "service_suffix": "service_suffix",
                        "check_timeout": "check_timeout", "check_parallel": "check_parallel", "log_dir": "log_dir",
                        "cdb_connect": "cdb_connect", "cdb_service": "cdb_service"}
    # SYS is only used by the plan (existence pre-check); the check itself logs in as SOE.
    SECRETS = {"soe_password": "quoted_password", "sys_password": "password"}

    @classmethod
    def secret_spec(cls, params):
        return {"soe_password": "quoted_password"}

    def equivalent_command(self) -> str:
        p = self.params
        cmd = ["run_charbench_all_pdbs.sh", "--check-only", "-f", str(p["first"]), "-l", str(p["last"]),
               "-p", p["prefix"], "--scan-host", p["scan_host"], "--scan-port", str(p["scan_port"])]
        if p["service_suffix"]:
            cmd += ["--service-suffix", p["service_suffix"]]
        cmd += ["--connect-timeout", str(p["check_timeout"]), "--connect-parallel", str(p["check_parallel"]),
                "-L", p["log_dir"]]
        text = "SOE_PASSWORD='********' " + " ".join(shlex.quote(c) for c in cmd)
        if p.get("pdbs"):
            text += f"   # app: only the {len(p['pdbs'])} selected PDBs"
        if p.get("schema_prefix"):
            text += f"   # app: schema {schema_user(p['schema_prefix'])} (the script always uses SOE)"
        if p.get("benchmark") == "stresstest":
            text += "   # app: Stress Test check (CREATE TABLE privilege; the script checks SOE tables)"
        elif workloads.family(p.get("benchmark")) == "schema":
            text += (f"   # app: {workloads.label(p.get('benchmark'))} check of schema {schema_owner_for(p)} "
                     "(the script checks SOE tables)")
        return text

    async def plan(self) -> dict[str, Any]:
        pdbs = self.targets()
        unverified = None
        try:
            live = await query_preflight(self.settings, self.params["prefix"], self.sysdba())
        except SysPasswordMissing:
            live, unverified = None, "PDB existence not verified: no SYS password in this browser session."
        except (InventoryError, ToolNotFound) as exc:
            raise PlanError(f"Could not read gv$pdbs: {exc}") from exc
        missing = [p for p in pdbs if live is not None and p not in live]
        not_open = [p for p in pdbs if live is not None and p in live and live[p][1] < 1]
        return {
            "type": self.type, "pdbs": pdbs, "count": len(pdbs),
            "missing": missing, "not_open": not_open,
            "warnings": ([unverified] if unverified else []) +
                        ([f"{len(missing)} PDB(s) do not exist and will fail the check"] if missing else []) +
                        ([f"{len(not_open)} PDB(s) are not open READ WRITE and will fail the check"]
                         if not_open else []),
            "example_connect": connect_for(self.params, pdbs[0]),
            "schema_user": schema_owner_for(self.params),
            "benchmark": self.params.get("benchmark", "soe"),
            "requirements": requirements(self.params),
            "equivalent_command": self.equivalent_command(),
        }

    async def execute(self, ctx) -> tuple[str, dict[str, Any]]:
        pdbs = self.targets()
        ctx.update_run(phase="check")
        what = workloads.label(self.params.get("benchmark"))
        ctx.log(f"checking {what} connections to {len(pdbs)} PDB(s), {self.params['check_parallel']} at a time, "
                f"timeout {self.params['check_timeout']}s")
        try:
            results = await run_checks(ctx, pdbs)
        except ToolNotFound as exc:
            ctx.update_run(message=str(exc))
            return "failed", {"error": str(exc)}
        summary = check_summary(pdbs, results)
        ctx.log(f"connection check finished: {summary['ok']} OK, {summary['failed']} failed")
        log_warnings(ctx, summary)
        status = "ok" if summary["failed"] == 0 and summary["checked"] == len(pdbs) else "failed"
        return status, summary

    @staticmethod
    def log_files(run_dir: Path, pdb: str) -> list[tuple[str, Path]]:
        return [("connection check", run_dir / CONN_DIR / f"{pdb}.log")]
