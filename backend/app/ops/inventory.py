"""PDB inventory: live gv$pdbs (via sqlplus / as sysdba) merged with what this tool remembers per PDB."""
from __future__ import annotations

import re
from typing import Any

from ..config import Settings
from ..db import Database, utcnow
from ..engine.runner import ProcessRunner, ToolNotFound
from ..parsing import PdbRow, first_error, parse_inventory, parse_preflight, parse_schema_sizes
from ..redact import Redactor
from ..sqlbuild import PDB_TOKEN, inventory_sql, preflight_sql, schema_sizes_sql
from ..sysdba import SysdbaConn

QUERY_TIMEOUT = 120
SIZE_TIMEOUT = 300          # CDB_SEGMENTS visits every open PDB
GIB = 1024 ** 3
FULL_OUTPUT = 1_000_000      # keep every line: 999 PDBs x many instances must not be cut to the tail


class InventoryError(Exception):
    pass


def numbered(prefix: str) -> re.Pattern[str]:
    """Exact PDB names of this tool: PREFIX_NNN (LIKE 'PREFIX%' also matches PREFIXX_001 or PREFIX_ABC)."""
    return re.compile(rf"{re.escape(prefix.upper())}_[0-9]{{3}}")


def _runner(settings: Settings, conn: SysdbaConn) -> ProcessRunner:
    return ProcessRunner(settings.tool_env(), Redactor([conn.password] if conn.password else []))


async def query_inventory(settings: Settings, prefix: str, conn: SysdbaConn) -> dict[str, PdbRow]:
    runner = _runner(settings, conn)
    try:
        r = await runner.run(conn.argv(), stdin_text=conn.stdin(inventory_sql(prefix)), timeout=QUERY_TIMEOUT,
                             tail_lines=FULL_OUTPUT)
    except ToolNotFound as exc:
        raise InventoryError(str(exc)) from exc
    if r.timed_out:
        raise InventoryError(f"inventory query timed out after {QUERY_TIMEOUT}s")
    if (why := conn.logon_failure(r.output)):
        raise InventoryError(why)
    if r.exit_code != 0 and not any(ln.startswith(PDB_TOKEN) for ln in r.tail):
        raise InventoryError(first_error(r.output) or f"sqlplus exited with code {r.exit_code}")
    rx = numbered(prefix)
    return {k: v for k, v in parse_inventory(r.output).items() if rx.fullmatch(k)}


async def query_preflight(settings: Settings, prefix: str, conn: SysdbaConn,
                          runner: ProcessRunner | None = None) -> dict[str, tuple[str, int]]:
    """The scripts' pre-flight query: {name: (con_uid, instances open READ WRITE)}."""
    runner = runner or _runner(settings, conn)
    try:
        r = await runner.run(conn.argv(), stdin_text=conn.stdin(preflight_sql(prefix)), timeout=QUERY_TIMEOUT,
                             tail_lines=FULL_OUTPUT)
    except ToolNotFound as exc:
        raise InventoryError(str(exc)) from exc
    if r.timed_out:
        raise InventoryError(f"pre-flight query timed out after {QUERY_TIMEOUT}s")
    if (why := conn.logon_failure(r.output)):
        raise InventoryError(why)
    if r.exit_code != 0:
        raise InventoryError(first_error(r.output) or f"sqlplus exited with code {r.exit_code}")
    rx = numbered(prefix)
    return {k: v for k, v in parse_preflight(r.output).items() if rx.fullmatch(k)}


async def query_schema_sizes(settings: Settings, prefix: str, conn: SysdbaConn) -> dict[str, Any]:
    """Size in GB of every SOE / <PREFIX>_SOE schema per PDB (CDB_SEGMENTS from root, one sqlplus call).

    A PDB missing from the result was not open on the instance the query ran on, so CDB_SEGMENTS could not see it;
    an open PDB without a Swingbench schema is listed with total_gb 0 and no schemas.
    """
    runner = _runner(settings, conn)
    try:
        r = await runner.run(conn.argv(), stdin_text=conn.stdin(schema_sizes_sql(prefix)), timeout=SIZE_TIMEOUT,
                             tail_lines=FULL_OUTPUT)
    except ToolNotFound as exc:
        raise InventoryError(str(exc)) from exc
    if r.timed_out:
        raise InventoryError(f"schema size query timed out after {SIZE_TIMEOUT}s")
    if (why := conn.logon_failure(r.output)):
        raise InventoryError(why)
    if r.exit_code != 0:          # partial sizes would be misleading
        raise InventoryError(first_error(r.output) or f"sqlplus exited with code {r.exit_code}")
    sizes, opened = parse_schema_sizes(r.output)
    rx = numbered(prefix)
    pdbs: dict[str, Any] = {}
    for name in sorted(opened | set(sizes)):
        if not rx.fullmatch(name):
            continue
        per = sizes.get(name, {})
        schemas = [{"schema_user": o, "gb": round(b / GIB, 2)}
                   for o, b in sorted(per.items(), key=lambda kv: (kv[0] != "SOE", kv[0]))]
        pdbs[name] = {"total_gb": round(sum(per.values()) / GIB, 2), "schemas": schemas}
    return {"prefix": prefix, "fetched_at": utcnow(), "pdbs": pdbs}


async def inventory(settings: Settings, db: Database, prefix: str, conn: SysdbaConn) -> dict[str, Any]:
    live = await query_inventory(settings, prefix, conn)
    checks = db.last_checks(prefix)
    markers = db.soe_markers_all(prefix)
    instances: dict[int, str] = {}
    pdbs = []
    for name in sorted(live):
        row = live[name]
        for inst in row.instances:
            instances[inst["inst_id"]] = inst["instance"]
        pdb_markers = markers.get(name, [])
        valid = [m for m in pdb_markers if m["con_uid"] == row.con_uid]
        stale = [m for m in pdb_markers if m["con_uid"] != row.con_uid]
        marker = next((m for m in valid if m["schema_user"] == "SOE"), None)
        pdbs.append({
            "name": name,
            "number": int(name[-3:]),
            "con_uid": row.con_uid,
            "rw_instances": row.rw_instances,
            "n_instances": len(row.instances),
            "restricted": row.restricted,
            "instances": row.instances,
            # A marker for an older incarnation (different con_uid) does not count (gotcha 7).
            "soe_loaded": marker,
            "soe_schemas": [{"schema_user": m["schema_user"], "loaded_at": m["loaded_at"],
                             "tablespace": m.get("tablespace"), "run_id": m.get("run_id")} for m in valid],
            "soe_marker_stale": bool(stale),
            "soe_stale_schemas": [m["schema_user"] for m in stale],
            "last_check": checks.get(name),
        })
    return {"prefix": prefix, "fetched_at": utcnow(),
            "instances": [{"inst_id": k, "instance": v} for k, v in sorted(instances.items())],
            "pdbs": pdbs}
