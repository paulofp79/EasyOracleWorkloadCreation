"""Run one charbench per PDB at the same time (run_charbench_all_pdbs.sh).

Phase 1  connection check of every PDB (abort on any failure, or skip unreachable PDBs).
Phase 2  launch every charbench before waiting for any (optional start delay between launches),
         each in its own session/process group; report each workload as it ends.
Phase 3  scan every charbench log for error text (exit code 0 does not prove there were none), count
         the failed transactions (Errors column) and, for a PL/SQL error, read the statement that
         raised it from the package source.
"""
from __future__ import annotations

import asyncio
import os
import shlex
import time
from pathlib import Path
from typing import Any

from ..charbench_stats import RunStats
from ..cmdbuild import charbench_argv, display
from ..naming import schema_user
from ..db import utcnow
from ..engine.runner import ToolNotFound
from ..logscan import ScanResult, LogScanner, scan_file
from ..parsing import SourceResult, parse_plsql_source
from ..redact import MASK
from ..sqlbuild import plsql_source_sql, run_as_setup_sql
from .. import workloads
from ..swingconfig import BENCHMARK_LABELS, ConfigError, read_config, unknown_disabled
from .base import Operation, PlanError, SysPasswordMissing
from .check_conn import (CHECK_PARAMS, CONN_DIR, CONNECTION_PARAMS, NOLOG, TIMEOUT_GRACE, check_summary, connect_for,
                         log_warnings, login_for, requirements, run_as_for, run_checks, schema_owner_for)
from .inventory import InventoryError, query_preflight

HEARTBEAT_LOG_S = 60
SHOW = 20
HEAVY_SESSIONS = 1000
HEAVY_PDBS_NO_DELAY = 100
SOURCE_DIR = "error-source"
SOURCE_MAX_PDBS = 5        # PDBs whose failing PL/SQL statement is looked up after the run
SOURCE_MIN_TIMEOUT = 30
NOTE_MAX = 400
NOTE_STATEMENT = 160    # the full statement is in the summary (error_pdbs[].statement)


def runtime_seconds(rt: str) -> int:
    parts = [int(x) for x in rt.split(":")]
    h, m, s = (parts + [0])[:3]
    return h * 3600 + m * 60 + s


def fmt_time(s: float) -> str:
    s = int(s)
    return f"{s // 60}m{s % 60:02d}s"


def exit_status(rc: int | None) -> int | None:
    """Python reports a signal as -N; bash `wait` (and the script's status.tsv) shows 128+N."""
    return 128 - rc if rc is not None and rc < 0 else rc


def plural(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def where_of(scan: ScanResult, src: SourceResult | None) -> str:
    if src is not None and src.ok:
        return scan.where(src.functions, src.raised_at, src.reraised)
    return scan.where()


def error_note(failed: int | None, total: int, startup_only: bool, scan: ScanResult,
               src: SourceResult | None = None) -> str | None:
    """One line on a PDB's errors: how many transactions failed, when, and where the first one did."""
    if not failed and not scan.error_lines:
        return None
    parts = []
    if failed is not None and (failed or total):
        text = plural(failed, "failed transaction")
        if total:
            text += f" of {total:,}"
        if startup_only:
            text += ", all while the users were logging on"
        parts.append(text)
    where = where_of(scan, src)
    if where:
        if src is not None and src.ok and src.statement:
            stmt = src.statement
            where += ": " + (stmt if len(stmt) <= NOTE_STATEMENT else stmt[:NOTE_STATEMENT - 1] + "…")
        parts.append(where)
    elif scan.first_error:
        parts.append(scan.first_error)
    return "; ".join(parts)[:NOTE_MAX] or None


class Workload(Operation):
    type = "workload"
    PARAMS = {**CONNECTION_PARAMS, **CHECK_PARAMS, "first": "pdb_number", "last": "pdb_number",
              "skip_unreachable": "boolean", "users": "positive_int", "runtime": "runtime",
              "charbench_path": "abs_path", "config_xml": "abs_path", "disable_txns": "disable_txns",
              "start_delay": "start_delay"}
    OPTIONAL = {"pdbs": "pdb_names", "schema_prefix": "schema_prefix", "run_as_user": "oracle_user",
                "benchmark": "benchmark", "workload_schema": "oracle_user"}
    PROFILE_DEFAULTS = {"prefix": "prefix", "first": "workload_first", "last": "workload_last",
                        "schema_prefix": "schema_prefix", "run_as_user": "workload_user", "benchmark": "benchmark",
                        "scan_host": "scan_host", "scan_port": "scan_port", "service_suffix": "service_suffix",
                        "check_timeout": "check_timeout", "check_parallel": "check_parallel",
                        "skip_unreachable": "skip_unreachable", "users": "users", "runtime": "runtime",
                        "charbench_path": "charbench_path", "config_xml": "config_xml",
                        "disable_txns": "disable_txns", "start_delay": "start_delay", "log_dir": "log_dir",
                        "cdb_connect": "cdb_connect", "cdb_service": "cdb_service"}
    SECRETS = {"soe_password": "quoted_password", "sys_password": "password"}

    @classmethod
    def secret_spec(cls, params):
        return {"soe_password": "quoted_password"}

    def argv(self, run_dir: Path, pdb: str, password: str) -> list[str]:
        p = self.params
        return charbench_argv(p["charbench_path"], connect_for(p, pdb), password, p["config_xml"], p["users"],
                              p["disable_txns"], p["runtime"], str(run_dir / f"{pdb}-results.xml"),
                              login_for(p))

    def tool_problems(self) -> list[str]:
        p = self.params
        problems = []
        cb = Path(p["charbench_path"])
        if not (cb.is_file() and os.access(cb, os.X_OK)):
            problems.append(f"Not executable: {cb}")
        cfg = Path(p["config_xml"])
        if not (cfg.is_file() and os.access(cfg, os.R_OK)):
            problems.append(f"Cannot read config: {cfg}")
        else:
            problems += self.config_problems()
        return problems

    @property
    def benchmark(self) -> str:
        return self.params.get("benchmark", "soe")

    @property
    def family(self) -> str:
        return workloads.family(self.benchmark)

    def resolve_schema(self) -> None:
        """Workload with its own schema and no schema user given: the UserName of its config XML, else the
        user its Swingbench wizard creates."""
        p = self.params
        if self.family != "schema" or p.get("workload_schema"):
            return
        try:
            user = read_config(p["config_xml"]).user_name
        except (ConfigError, KeyError):
            user = ""
        p["workload_schema"] = (user if user and user.replace("_", "").replace("$", "").replace("#", "").isalnum()
                                else workloads.spec(self.benchmark).user).upper()

    def config_problems(self) -> list[str]:
        """The config XML must match the chosen workload, and every -di name must be one of its transactions."""
        p = self.params
        try:
            cfg = read_config(p["config_xml"])
        except ConfigError as exc:
            return [f"Config XML: {exc}"]
        problems = []
        if not cfg.matches(self.benchmark):
            found = cfg.detected()
            what = (f"a {BENCHMARK_LABELS[found[0]]} config" if found
                    else f"a config with classes from {', '.join(sorted(cfg.packages))}")
            problems.append(f"{Path(p['config_xml']).name} is {what}, but the workload is "
                            f"{BENCHMARK_LABELS[self.benchmark]}: choose the matching workload or XML")
        unknown = unknown_disabled(cfg, p["disable_txns"])
        if unknown:
            problems.append(f"Disabled transactions {','.join(unknown)} are not in {Path(p['config_xml']).name} "
                            f"(it has {','.join(cfg.short_names)})")
        return problems

    def load_estimate(self, n: int) -> dict[str, Any]:
        p = self.params
        sessions = n * p["users"]
        heavy = sessions >= HEAVY_SESSIONS or (n >= HEAVY_PDBS_NO_DELAY and p["start_delay"] == 0)
        return {"processes": n, "sessions": sessions, "heavy": heavy,
                "message": f"{n} concurrent charbench Java processes and {sessions} database sessions"
                           + (" with no start delay" if p["start_delay"] == 0 and n > 1 else "")}

    def equivalent_command(self) -> str:
        p = self.params
        cmd = ["run_charbench_all_pdbs.sh", "-f", str(p["first"]), "-l", str(p["last"]), "-p", p["prefix"],
               "--scan-host", p["scan_host"], "--scan-port", str(p["scan_port"])]
        if p["service_suffix"]:
            cmd += ["--service-suffix", p["service_suffix"]]
        cmd += ["-u", str(p["users"]), "-r", p["runtime"], "-c", p["config_xml"], "-b", p["charbench_path"],
                "-d", p["disable_txns"]]
        if p["start_delay"]:
            cmd += ["--start-delay", f"{p['start_delay']:g}"]
        cmd += ["--connect-timeout", str(p["check_timeout"]), "--connect-parallel", str(p["check_parallel"])]
        if p["skip_unreachable"]:
            cmd.append("--skip-unreachable")
        cmd += ["-L", p["log_dir"]]
        text = f"SOE_PASSWORD='{MASK}' " + " ".join(shlex.quote(c) for c in cmd)
        if p.get("pdbs"):
            text += f"   # app: only the {len(p['pdbs'])} selected PDBs"
        if p.get("schema_prefix"):
            text += f"   # app: schema {schema_user(p['schema_prefix'])} (the script always uses SOE)"
        if run_as_for(p):
            text += f"   # app: logs in as {run_as_for(p)} (the script always logs in as the schema owner)"
        if self.benchmark == "stresstest":
            text += "   # app: Stress Test (the script's connection check expects SOE tables)"
        elif self.family == "schema":
            text += (f"   # app: {BENCHMARK_LABELS[self.benchmark]} as {schema_owner_for(p)} (the script logs in "
                     "as SOE and checks SOE tables)")
        return text

    async def plan(self) -> dict[str, Any]:
        self.resolve_schema()
        pdbs = self.targets()
        problems = self.tool_problems()
        warnings = list(problems)
        wl = workloads.spec(self.benchmark)
        if self.benchmark == "stresstest" and not problems:
            warnings.append(f"Stress Test: charbench drops and recreates stressTestTable in "
                            f"{login_for(self.params).upper()} in every PDB when it starts; "
                            "the SOE tables are not used")
        if self.family == "schema" and not problems:
            if self.params.get("schema_prefix") or self.params.get("run_as_user"):
                warnings.append(f"Schema prefix and Run as user only apply to Order Entry: {wl.label} logs in as "
                                f"{schema_owner_for(self.params)}")
        warnings += list(wl.notes)
        try:
            live = await query_preflight(self.settings, self.params["prefix"], self.sysdba())
        except SysPasswordMissing:
            live = None
            warnings.append("PDB existence not verified: no SYS password in this browser session.")
        except (InventoryError, ToolNotFound) as exc:
            raise PlanError(f"Could not read gv$pdbs: {exc}") from exc
        missing = [x for x in pdbs if live is not None and x not in live]
        not_open = [x for x in pdbs if live is not None and x in live and live[x][1] < 1]
        bad = len(missing) + len(not_open)
        if bad:
            policy = ("they will be skipped (skip unreachable)" if self.params["skip_unreachable"]
                      else "the connection check will fail and no workload will start")
            warnings.append(f"{bad} PDB(s) are missing or not open READ WRITE: {policy}")
        est = self.load_estimate(len(pdbs) - (bad if self.params["skip_unreachable"] else 0))
        run_s = runtime_seconds(self.params["runtime"])
        return {
            "type": self.type, "pdbs": pdbs, "count": len(pdbs), "missing": missing, "not_open": not_open,
            "blocked": bool(problems), "warnings": warnings, "load": est,
            "runtime_s": run_s, "launch_s": round(self.params["start_delay"] * max(0, est["processes"] - 1), 1),
            "example_connect": connect_for(self.params, pdbs[0]),
            "schema_user": schema_owner_for(self.params),
            "login_user": login_for(self.params).upper(),
            "requirements": requirements(self.params),
            "run_as_user": run_as_for(self.params) or None,
            "run_as_sql": (run_as_setup_sql(run_as_for(self.params), schema_user(self.params.get("schema_prefix", "")))
                           if run_as_for(self.params) else None),
            "benchmark": self.benchmark,
            "command_preview": display(self.argv(Path(self.params["log_dir"]) / "run-<id>", pdbs[0], MASK)),
            "equivalent_command": self.equivalent_command(),
        }

    # ---- execution ------------------------------------------------------------------------
    async def execute(self, ctx) -> tuple[str, dict[str, Any]]:
        p = self.params
        self.resolve_schema()
        pdbs = self.targets()
        summary: dict[str, Any] = {}
        problems = self.tool_problems()
        if problems:
            ctx.update_run(message="; ".join(problems) + ". Nothing was started.")
            return "blocked", summary

        # ---- phase 1: connection check
        ctx.update_run(phase="check")
        if run_as_for(p):
            ctx.log(f"logging in as {run_as_for(p)} to run the workload on schema "
                    f"{schema_user(p.get('schema_prefix', ''))}")
        what = BENCHMARK_LABELS[self.benchmark]
        if self.family == "schema":
            ctx.log(f"{what}: logging in as {schema_owner_for(p)}; checking {len(workloads.spec(self.benchmark).objects)}"
                    " objects it needs in every PDB")
        ctx.log(f"checking {what} connections to {len(pdbs)} PDBs ({pdbs[0]} .. {pdbs[-1]}), "
                f"{p['check_parallel']} at a time, timeout {p['check_timeout']}s")
        t0 = time.monotonic()
        fail_state = "skipped" if p["skip_unreachable"] else "failed"
        results = await run_checks(ctx, pdbs, ok_state="pending", fail_state=fail_state)
        cs = check_summary(pdbs, results)
        summary["check"] = cs
        good = [x for x in pdbs if x in results and results[x].status == "OK"]
        bad = [x for x in pdbs if x in results and results[x].status != "OK"]
        ctx.log(f"connection check finished in {fmt_time(time.monotonic() - t0)}: {len(good)} OK, {len(bad)} failed")
        log_warnings(ctx, cs)
        if ctx.cancelled:
            return "cancelled", summary
        if bad and not p["skip_unreachable"]:
            ctx.update_run(message=f"Not starting any workload because {len(bad)} PDB(s) failed the connection "
                                   f"check. Fix them, or turn on 'skip unreachable' to run on the {len(good)} "
                                   "that passed.")
            return "blocked", summary
        if not good:
            ctx.update_run(message="No PDB passed the connection check; nothing to run.")
            return "blocked", summary
        if bad:
            ctx.log(f"continuing with the {len(good)} PDB(s) that passed (skip unreachable)")
        for x in bad:
            ctx.set_item(x, detail=f"connection check failed: {results[x].detail}")

        # ---- phase 2: launch everything, then wait
        ctx.update_run(phase="launch")
        bin_dir = os.path.dirname(p["charbench_path"])
        password = self.secrets["soe_password"]
        ctx.write_artifact("processes.tsv", "pdb\tpid\tservice\n")
        ctx.write_artifact("status.tsv", "pdb\texit_code\tseconds\n")
        status_rows: list[tuple[str, int | None, int]] = []
        ctx.log(f"starting {len(good)} {BENCHMARK_LABELS[self.benchmark]} workloads: {p['users']} users per PDB, "
                f"runtime {p['runtime']}")
        stats = ctx.stats = RunStats()              # live throughput charts (GET /api/runs/{id}/stats)
        launched = time.monotonic()

        scanners: dict[str, LogScanner] = {}

        async def run_one(pdb: str, started: asyncio.Event) -> None:
            t_start = time.monotonic()
            scanner = scanners[pdb] = LogScanner()
            failed = {"n": 0}

            def on_start(res) -> None:
                nonlocal t_start
                t_start = time.monotonic()
                ctx.set_item(pdb, state="running", started_at=utcnow(), pid=res.pid, pgid=res.pgid,
                             proc_starttime=res.starttime, detail=None, error_count=0)
                with open(ctx.run_dir / "processes.tsv", "a") as fh:
                    fh.write(f"{pdb}\t{res.pid}\t{connect_for(p, pdb)}\n")
                started.set()

            def on_line(line: str) -> None:            # live error flag and chart samples
                sample = stats.feed(pdb, line)
                if sample is not None:
                    if sample.errors:
                        failed["n"] += sample.errors
                        ctx.set_item(pdb, failed_txns=failed["n"],
                                     error_note=error_note(failed["n"], 0, False, scanner.result()))
                    return
                before = scanner.count
                scanner.feed(line)
                if scanner.count != before:
                    res = scanner.result()
                    ctx.set_item(pdb, error_count=res.error_lines, first_error=res.first_error or None,
                                 error_note=error_note(failed["n"] or None, 0, False, res))

            try:
                r = await ctx.runner.run(self.argv(ctx.run_dir, pdb, password), cwd=bin_dir,
                                         log_path=ctx.run_dir / f"{pdb}-charbench.log", on_start=on_start,
                                         on_line=on_line)
            except ToolNotFound as exc:
                ctx.set_item(pdb, state="failed", detail=str(exc), ended_at=utcnow())
                return
            finally:
                started.set()
            if r.pid is None:                           # stop requested before it could start
                return
            rc = exit_status(r.exit_code)
            dur = int(time.monotonic() - t_start)
            status_rows.append((pdb, rc, dur))
            with open(ctx.run_dir / "status.tsv", "a") as fh:
                fh.write(f"{pdb}\t{rc}\t{dur}\n")
            if r.cancelled:
                ctx.set_item(pdb, state="cancelled", exit_code=rc, ended_at=utcnow(), detail="stopped by the user")
                ctx.log(f"stopped {pdb} after {fmt_time(dur)}")
            elif rc == 0:
                ctx.set_item(pdb, state="ok", exit_code=0, ended_at=utcnow(), detail=f"finished in {fmt_time(dur)}")
                ctx.log(f"finished {pdb} in {fmt_time(dur)}")
            else:
                ctx.set_item(pdb, state="failed", exit_code=rc, ended_at=utcnow(),
                             detail=f"charbench exited with {rc} after {fmt_time(dur)}")
                ctx.log(f"FAILED: {pdb}, exit {rc}; see {pdb}-charbench.log")

        tasks: list[asyncio.Task] = []
        delay = p["start_delay"]
        for idx, pdb in enumerate(good):
            if ctx.cancelled:
                break
            started = asyncio.Event()
            tasks.append(asyncio.create_task(run_one(pdb, started)))
            await started.wait()                        # its process exists before the next one starts
            if idx < len(good) - 1 and delay > 0:
                end = time.monotonic() + delay
                while not ctx.cancelled and time.monotonic() < end:
                    await asyncio.sleep(min(0.2, end - time.monotonic()))
        ctx.log(f"all {len(tasks)} workloads launched in {fmt_time(time.monotonic() - launched)}; "
                "waiting for completion")
        ctx.update_run(phase="run")

        async def heartbeat() -> None:
            while True:
                await asyncio.sleep(HEARTBEAT_LOG_S)
                running = sum(1 for t in tasks if not t.done())
                ctx.log(f"... {running} of {len(tasks)} workloads still running "
                        f"({fmt_time(time.monotonic() - launched)} elapsed)")

        beat = asyncio.create_task(heartbeat())
        try:
            await asyncio.gather(*tasks)
        finally:
            beat.cancel()

        # ---- phase 3: summary with the log scan
        ctx.update_run(phase="summary")
        lines = ["pdb\texit_code\terror_lines\tfailed_txns\tstartup_only\tfirst_error\terror_note"]
        with_errors = []
        scans: dict[str, tuple[ScanResult, int | None, int, bool]] = {}
        for pdb, rc, _ in status_rows:
            res = scan_file(ctx.run_dir / f"{pdb}-charbench.log")
            series = stats.pdbs.get(pdb)
            has_table = series is not None and bool(series.samples)
            failed_n = series.errors_total if has_table else None
            total = series.transactions_total if has_table else 0
            startup = series.errors_at_startup_only() if has_table else False
            scans[pdb] = (res, failed_n, total, startup)
        sources = await self.resolve_sources(ctx, scans, password)
        for pdb, rc, _ in status_rows:
            res, failed_n, total, startup = scans[pdb]
            note = error_note(failed_n, total, startup, res, sources.get(pdb))
            ctx.set_item(pdb, error_count=res.error_lines, first_error=res.first_error or None,
                         failed_txns=failed_n, error_note=note)
            lines.append(f"{pdb}\t{rc}\t{res.error_lines}\t{'' if failed_n is None else failed_n}\t"
                         f"{'yes' if startup else 'no'}\t{res.first_error}\t{note or ''}")
            if res.error_lines or failed_n:
                src = sources.get(pdb)
                with_errors.append({"pdb": pdb, "lines": res.error_lines, "first": res.first_error,
                                    "failed": failed_n, "transactions": total, "startup_only": startup,
                                    "where": where_of(res, src), "note": note,
                                    "statement": src.statement if src is not None and src.ok else None})
                ctx.log(f"{pdb}: {note}")
        ctx.write_artifact("summary.tsv", "\n".join(lines) + "\n")
        failed = [r for r in status_rows if r[1] != 0]
        summary.update({
            "started": len(status_rows), "ok": len(status_rows) - len(failed), "failed": len(failed),
            "skipped": len(bad), "with_errors": len(with_errors), "error_pdbs": with_errors[:SHOW],
            "error_more": max(0, len(with_errors) - SHOW),
            "failed_txns": sum(e["failed"] or 0 for e in with_errors),
            "startup_only": sum(1 for e in with_errors if e["startup_only"]),
            "failed_pdbs": [{"pdb": x, "detail": ctx.items[x]["detail"]} for x, _, _ in failed][:SHOW],
            "failed_more": max(0, len(failed) - SHOW),
            "users": p["users"], "runtime": p["runtime"],
        })
        ctx.log(f"finished: {summary['ok']} workloads exited normally, {len(failed)} failed")
        if with_errors:
            ctx.log(f"errors in the charbench logs of {len(with_errors)} PDB(s), "
                    f"{plural(summary['failed_txns'], 'failed transaction')} in all"
                    + (f"; {summary['startup_only']} of them only while the users were logging on"
                       if summary["startup_only"] else ""))
        else:
            ctx.log("no error text found in the charbench logs")
        if failed or ctx.cancelled:
            return "failed", summary
        return "ok", summary

    async def resolve_sources(self, ctx, scans: dict[str, tuple[ScanResult, int | None, int, bool]],
                              password: str) -> dict[str, SourceResult]:
        """Read the PL/SQL statement that raised the first error, for the first SOURCE_MAX_PDBS PDBs
        whose error has an ORA-06512 stack. One sqlplus call per PDB as the schema user."""
        p = self.params
        todo = [pdb for pdb, (res, _, _, _) in scans.items() if res.stack][:SOURCE_MAX_PDBS]
        if not todo or ctx.cancelled:
            return {}
        src_dir = ctx.run_dir / SOURCE_DIR
        src_dir.mkdir(mode=0o700, exist_ok=True)
        timeout = max(p["check_timeout"], SOURCE_MIN_TIMEOUT)
        user = login_for(p)          # the run-as user (e.g. SOE_APP) when set: the password is its own
        out: dict[str, SourceResult] = {}

        async def one(pdb: str) -> None:
            stack = scans[pdb][0].stack
            top = stack[0]
            frames = list(dict.fromkeys(f.line for f in stack if (f.owner, f.name) == (top.owner, top.name)))
            sql = plsql_source_sql(password, connect_for(p, pdb), user, top.owner, top.name, frames)
            try:
                r = await ctx.runner.run(NOLOG, stdin_text=sql, log_path=src_dir / f"{pdb}.log",
                                         timeout=timeout, timeout_grace=TIMEOUT_GRACE)
            except ToolNotFound as exc:
                out[pdb] = SourceResult(False, error=str(exc))
                return
            if r.cancelled:
                return
            out[pdb] = parse_plsql_source(r.output, r.exit_code, r.timed_out, timeout,
                                          frames=frames, obj=f"{top.owner}.{top.name}", user=user)
            if not out[pdb].ok:
                ctx.log(f"{pdb}: could not read the source of {top}: {out[pdb].error}")

        sem = asyncio.Semaphore(max(1, p["check_parallel"]))

        async def limited(pdb: str) -> None:
            async with sem:
                await one(pdb)

        await asyncio.gather(*(limited(x) for x in todo))
        return out

    @staticmethod
    def log_files(run_dir: Path, pdb: str) -> list[tuple[str, Path]]:
        return [("charbench", run_dir / f"{pdb}-charbench.log"),
                ("connection check", run_dir / CONN_DIR / f"{pdb}.log"),
                ("failing PL/SQL source", run_dir / SOURCE_DIR / f"{pdb}.log")]
