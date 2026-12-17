from __future__ import annotations

import asyncio
import collections
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from .. import charbench_stats as cbs
from .. import failures
from .. import validators as v
from ..engine.events import sse
from ..db import utcnow
from ..engine.leftovers import alive_items, kill_groups
from ..engine.runs import Conflict, RunManager
from ..ops.base import PlanError
from ..sysdba import SysPasswordMissing
from ..ops.registry import OPERATIONS, RETRYABLE
from .deps import actor, db, settings
from .session import session_secrets

router = APIRouter(prefix="/api/runs", tags=["runs"])

SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
LOG_POLL_S = 0.5
MAX_TAIL = 5000


class RunIn(BaseModel):
    type: str
    params: dict[str, Any] = {}
    secrets: dict[str, Any] = {}
    dry_run: bool = False
    profile_id: int | None = None
    retry_of: str | None = None

RETRY_STATES = ("failed", "not_started", "cancelled")


def manager(request: Request) -> RunManager:
    return request.app.state.runs


def _run_or_404(request: Request, run_id: str) -> dict[str, Any]:
    run = manager(request).run_view(run_id)
    if run is None:
        raise HTTPException(404, "run not found")
    return run


@router.post("")
async def create_run(body: RunIn, request: Request):
    op_cls = OPERATIONS.get(body.type)
    if op_cls is None:
        raise v.ValidationError({"type": f"must be one of {', '.join(sorted(OPERATIONS))}"})
    d = db(request)
    params = body.params
    if body.retry_of is not None:
        # Same parameters as the original run, limited to the PDBs that did not finish OK.
        old = d.get_run(body.retry_of)
        if old is None or old["type"] != body.type:
            raise v.ValidationError({"retry_of": "no such run of this type"})
        if body.type not in RETRYABLE:
            raise v.ValidationError({"retry_of": f"{body.type} runs cannot be retried"})
        if old["status"] == "running":
            raise v.ValidationError({"retry_of": "that run is still in progress"})
        retry = [it["pdb"] for it in d.get_items(body.retry_of) if it["state"] in RETRY_STATES]
        if not retry:
            raise v.ValidationError({"retry_of": "nothing to retry: every PDB finished OK or was skipped"})
        params = op_cls.retry_params(old["params"], retry)
        profile = d.active_profile()        # only fills fields that did not exist when the run was made
    else:
        profile = d.get_profile(body.profile_id) if body.profile_id is not None else d.active_profile()
        if body.profile_id is not None and profile is None:
            raise v.ValidationError({"profile_id": "profile not found"})
    op = op_cls.from_request(settings(request), d, params, body.secrets, profile, need_secrets=not body.dry_run,
                             session=session_secrets(request))
    if body.dry_run:
        try:
            return {"plan": await op.plan(), "params": op.params}
        except SysPasswordMissing as exc:
            return JSONResponse({"error": str(exc), "need_sys_password": True}, status_code=428)
        except PlanError as exc:
            raise HTTPException(502, str(exc)) from exc
    try:
        run_id = await manager(request).start(op, actor(request), retry_of=body.retry_of)
    except Conflict as exc:
        return JSONResponse({"error": str(exc), "run_id": exc.run_id}, status_code=409)
    return JSONResponse({"run_id": run_id}, status_code=201)


RUN_STATUSES = {"running", "ok", "failed", "cancelled", "interrupted", "blocked"}


@router.get("")
def list_runs(request: Request, limit: int = 50, offset: int = 0, type: str | None = None,
              status: str | None = None, q: str | None = None, since: str | None = None, until: str | None = None):
    if type is not None and type not in OPERATIONS:
        raise v.ValidationError({"type": f"must be one of {', '.join(sorted(OPERATIONS))}"})
    if status is not None and status not in RUN_STATUSES:
        raise v.ValidationError({"status": f"must be one of {', '.join(sorted(RUN_STATUSES))}"})
    m = manager(request)
    runs, total = db(request).list_runs(min(max(limit, 1), 500), type, status, (q or "").strip()[:100] or None,
                                        since, until, max(offset, 0))
    return {"runs": [m.run_view(r["id"]) for r in runs], "total": total}


@router.get("/active")
def active_run(request: Request):
    m = manager(request)
    runs = [m.run_view(rid) for rid in list(m.active)]
    return {"run": runs[0] if runs else None, "runs": runs, "max_runs": m.settings.max_runs}


@router.get("/compare")
def compare(request: Request, a: str, b: str):
    """Side by side comparison of two workload runs."""
    from ..ops.compare import compare_runs   # local import keeps the router module light

    d = db(request)
    ra, rb = d.get_run(a), d.get_run(b)
    if ra is None or rb is None:
        raise HTTPException(404, "run not found")
    if ra["type"] != "workload" or rb["type"] != "workload":
        raise v.ValidationError({"b": "both runs must be workload runs"})
    return compare_runs(manager(request).run_view(a), d.get_items(a), manager(request).run_view(b), d.get_items(b))


class ReportIn(BaseModel):
    a: str
    b: str
    pdbs: list[str]
    format: str = "pdf"


@router.post("/compare/report")
async def compare_report(body: ReportIn, request: Request):
    """Swingbench comparison report (compareresults2pdf or results2txt) of run A and run B, per PDB,
    from the <PDB>-results.xml files the two runs wrote."""
    from ..ops import sbresults
    from ..engine.runner import ToolNotFound

    d = db(request)
    ra, rb = d.get_run(body.a), d.get_run(body.b)
    if ra is None or rb is None:
        raise HTTPException(404, "run not found")
    if ra["type"] != "workload" or rb["type"] != "workload":
        raise v.ValidationError({"b": "both runs must be workload runs"})
    if body.a == body.b:
        raise v.ValidationError({"b": "pick two different runs"})
    for r in (ra, rb):
        if r["status"] == "running":
            raise v.ValidationError({"b": f"run {r['id']} is still in progress"})
        if not r["run_dir"] or not Path(r["run_dir"]).is_dir():
            raise HTTPException(404, f"the directory of run {r['id']} no longer exists")
    if body.format not in sbresults.REPORT_TOOLS:
        raise v.ValidationError({"format": f"must be one of {', '.join(sbresults.REPORT_TOOLS)}"})
    pdbs = list(dict.fromkeys(body.pdbs))
    if not pdbs:
        raise v.ValidationError({"pdbs": "pick at least one PDB"})
    if len(pdbs) > sbresults.MAX_REPORT_PDBS:
        raise v.ValidationError({"pdbs": f"at most {sbresults.MAX_REPORT_PDBS} PDBs per report request"})
    in_both = {it["pdb"] for it in d.get_items(body.a)} & {it["pdb"] for it in d.get_items(body.b)}
    usable = set(sbresults.common_result_pdbs(ra, rb, sorted(in_both)))
    missing = [p for p in pdbs if p not in usable]
    if missing:
        raise v.ValidationError({"pdbs": "no Swingbench result file in both runs for " + ", ".join(missing[:10])})
    try:
        result = await sbresults.make_reports(settings(request), ra, rb, pdbs, body.format)
    except ToolNotFound as exc:
        raise HTTPException(424, str(exc)) from exc
    d.audit(actor(request), "compare_report", body.b,
            {"a": body.a, "b": body.b, "format": body.format, "pdbs": pdbs,
             "ok": sum(1 for x in result["reports"] if x["ok"])})
    return {**result, "run_id": body.b}


@router.get("/{run_id}")
def get_run(run_id: str, request: Request):
    run = _run_or_404(request, run_id)
    if run["status"] == "interrupted":
        run["leftovers"] = len(_leftovers(request, run_id))
    return run


def _leftovers(request: Request, run_id: str) -> dict[str, dict[str, Any]]:
    """Recorded processes of an interrupted run that are still alive. Items whose process has ended
    since the restart are updated, so the run page stops showing them as running."""
    d = db(request)
    items = [it for it in d.get_items(run_id) if it["state"] == "running"]
    alive = alive_items(items)
    gone = [dict(it, state="cancelled", ended_at=utcnow(), detail="ended after the backend restart; result unknown")
            for it in items if it["pdb"] not in alive]
    if gone:
        d.update_items(run_id, gone)
    return alive


@router.get("/{run_id}/leftovers")
def leftovers(run_id: str, request: Request):
    run = _run_or_404(request, run_id)
    if run["status"] != "interrupted":
        return {"processes": []}
    return {"processes": [{"pdb": k, **val} for k, val in sorted(_leftovers(request, run_id).items())]}


@router.post("/{run_id}/kill-leftovers")
async def kill_leftovers(run_id: str, request: Request):
    run = _run_or_404(request, run_id)
    if run["status"] != "interrupted":
        raise HTTPException(409, "only interrupted runs can have leftover processes")
    d = db(request)
    alive = _leftovers(request, run_id)
    items = [it for it in d.get_items(run_id) if it["pdb"] in alive]
    result = await kill_groups(alive, items)
    stopped = [dict(it, state="cancelled", ended_at=utcnow(), detail="stopped with Kill leftovers")
               for it in items if it["pdb"] in result["stopped"]]
    if stopped:
        d.update_items(run_id, stopped)
    d.audit(actor(request), "kill_leftovers", run_id, {"stopped": result["stopped"], "still_alive": result["still_alive"]})
    return result


@router.get("/{run_id}/items")
def get_items(run_id: str, request: Request):
    run = _run_or_404(request, run_id)
    ctx = manager(request).contexts.get(run_id)
    items = [dict(it) for it in sorted(ctx.items.values(), key=lambda i: i["ord"])] if ctx \
        else db(request).get_items(run_id)
    return {"items": items, "event_seq": run["event_seq"]}


@router.get("/{run_id}/events")
async def events(run_id: str, request: Request, last_id: int | None = None,
                 last_event_id: str | None = Header(default=None)):
    _run_or_404(request, run_id)
    if last_event_id and last_event_id.isdigit():
        last_id = int(last_event_id)            # browser reconnect wins over the query parameter
    bus = manager(request).buses.get(run_id)

    async def gen():
        if bus is None:                          # finished before this backend started: REST has everything
            yield sse(None, "end", {"seq": None})
            return
        async for chunk in bus.stream(last_id):
            if await request.is_disconnected():
                return
            yield chunk

    return StreamingResponse(gen(), media_type="text/event-stream", headers=SSE_HEADERS)


@router.post("/{run_id}/cancel", status_code=202)
async def cancel(run_id: str, request: Request):
    _run_or_404(request, run_id)
    if not await manager(request).cancel(run_id, actor(request)):
        raise HTTPException(409, "run is not in progress")
    return {"cancelling": True}


# ---- logs -------------------------------------------------------------------------------------

def _log_files(request: Request, run_id: str, pdb: str) -> tuple[dict, list[tuple[str, Path]]]:
    run = _run_or_404(request, run_id)
    if db(request).get_item(run_id, pdb) is None:          # also prevents any path games
        raise HTTPException(404, "PDB is not part of this run")
    op_cls = OPERATIONS.get(run["type"])
    files = op_cls.log_files(Path(run["run_dir"]), pdb) if op_cls else []
    return run, files


def _tail(path: Path, n: int) -> list[str]:
    if not path.is_file():
        return []
    with path.open("r", encoding="utf-8", errors="replace") as fh:
        return [ln.rstrip("\n") for ln in collections.deque(fh, maxlen=n)]


def _file_info(files: list[tuple[str, Path]]) -> list[dict[str, Any]]:
    return [{"index": i, "label": label, "name": p.name, "exists": p.is_file(),
             "size": p.stat().st_size if p.is_file() else 0} for i, (label, p) in enumerate(files)]


@router.get("/{run_id}/items/{pdb}/log")
def item_log(run_id: str, pdb: str, request: Request, tail: int = 500, file: int = 0):
    _, files = _log_files(request, run_id, pdb)
    if not files:
        return {"files": [], "lines": []}
    if not 0 <= file < len(files):
        raise HTTPException(404, "no such log file")
    return {"files": _file_info(files), "file": file, "lines": _tail(files[file][1], min(max(tail, 1), MAX_TAIL))}


@router.get("/{run_id}/items/{pdb}/log/stream")
async def item_log_stream(run_id: str, pdb: str, request: Request, file: int = 0, tail: int = 200):
    _, files = _log_files(request, run_id, pdb)
    if not 0 <= file < len(files):
        raise HTTPException(404, "no such log file")
    path = files[file][1]
    m = manager(request)

    async def gen():
        pos = 0
        if path.is_file():
            lines = _tail(path, min(max(tail, 1), MAX_TAIL))
            pos = path.stat().st_size
            yield sse(None, "lines", {"lines": lines, "reset": True})
        idle = 0
        while True:
            if await request.is_disconnected():
                return
            size = path.stat().st_size if path.is_file() else 0
            if size > pos:
                with path.open("r", encoding="utf-8", errors="replace") as fh:
                    fh.seek(pos)
                    chunk = fh.read(size - pos)
                pos = size
                complete, _, _ = chunk.rpartition("\n")
                if complete:
                    yield sse(None, "lines", {"lines": complete.split("\n")})
                    pos -= len(chunk) - len(complete) - 1
                idle = 0
            else:
                idle += 1
                if run_id not in m.active and idle > 2:
                    yield sse(None, "end", {})
                    return
                if idle % 30 == 0:
                    yield ": keepalive\n\n"
            await asyncio.sleep(LOG_POLL_S)

    return StreamingResponse(gen(), media_type="text/event-stream", headers=SSE_HEADERS)


# ---- throughput charts (charbench's per-second table) ------------------------------------------

STATS_CACHE: collections.OrderedDict[str, tuple[tuple, cbs.RunStats]] = collections.OrderedDict()
STATS_CACHE_SIZE = 8


def _logs_signature(run_dir: Path) -> tuple:
    files = [p.stat() for p in run_dir.glob("*-charbench.log")]
    return len(files), sum(f.st_size for f in files), max((f.st_mtime_ns for f in files), default=0)


def _stats_from_disk(run_id: str, run_dir: Path, items: list[dict[str, Any]]) -> cbs.RunStats:
    sig = _logs_signature(run_dir)
    hit = STATS_CACHE.get(run_id)
    if hit and hit[0] == sig:
        STATS_CACHE.move_to_end(run_id)
        return hit[1]
    rs = cbs.from_run_dir(run_dir, items)
    rs.view()                                   # total every second once, outside the event loop
    STATS_CACHE[run_id] = (sig, rs)
    while len(STATS_CACHE) > STATS_CACHE_SIZE:
        STATS_CACHE.popitem(last=False)
    return rs


async def _run_stats(request: Request, run_id: str) -> tuple[dict, cbs.RunStats | None, bool]:
    run = _run_or_404(request, run_id)
    if run["type"] != "workload":
        return run, None, False
    m = manager(request)
    ctx = m.contexts.get(run_id)
    if ctx is not None and ctx.stats is not None:
        return run, ctx.stats, run_id in m.active
    run_dir = Path(run["run_dir"] or "")
    if run_id in m.active or not run["run_dir"] or not run_dir.is_dir():   # still checking connections
        return run, None, run_id in m.active
    items = db(request).get_items(run_id)
    return run, await run_in_threadpool(_stats_from_disk, run_id, run_dir, items), False


@router.get("/{run_id}/stats")
async def run_stats(run_id: str, request: Request, after: int | None = None):
    """Per-second totals over every PDB: TPS, TPM, errors, users, PDBs reporting, response times (ms).
    `after` (epoch seconds) returns only newer points, for polling while the run is live."""
    run, rs, live = await _run_stats(request, run_id)
    view = rs.view(after, live) if rs else {"names": [], "labels": {}, "columns": [], "points": [], "pdbs": 0}
    return {**view, "available": run["type"] == "workload", "live": live, "utc_offset_s": cbs.utc_offset_s()}


@router.get("/{run_id}/items/{pdb}/stats")
async def item_stats(run_id: str, pdb: str, request: Request, after: int | None = None):
    """The per-second samples of one PDB's charbench."""
    run, files = _log_files(request, run_id, pdb)
    m = manager(request)
    ctx = m.contexts.get(run_id)
    live = run_id in m.active
    if run["type"] != "workload":
        view = {"names": [], "columns": [], "points": []}
    elif ctx is not None and ctx.stats is not None:
        view = ctx.stats.series(pdb).view(after) if pdb in ctx.stats.pdbs else cbs.PdbSeries().view()
    else:
        item = db(request).get_item(run_id, pdb) or {}
        start = item.get("started_at")
        ref = cbs.datetime.fromisoformat(start).timestamp() if start else 0.0
        ps = await run_in_threadpool(cbs.PdbSeries.from_file, files[0][1], ref) if start else cbs.PdbSeries()
        view = ps.view(after)
    return {**view, "labels": {k: cbs.TXN_LABELS.get(k, k) for k in view["names"]},
            "available": run["type"] == "workload", "live": live, "utc_offset_s": cbs.utc_offset_s()}


@router.get("/{run_id}/items/{pdb}/failures")
async def item_failures(run_id: str, pdb: str, request: Request):
    """Details of one PDB's failed transactions: per transaction type (result file), when (per-second
    table) and the error text of the charbench log. Read from disk, so older runs have them too."""
    run, _ = _log_files(request, run_id, pdb)
    if run["type"] != "workload" or not run["run_dir"]:
        raise HTTPException(404, "only workload runs have failed transactions")
    item = db(request).get_item(run_id, pdb) or {}
    start = item.get("started_at")
    ref = cbs.datetime.fromisoformat(start).timestamp() if start else 0.0
    out = await run_in_threadpool(failures.failure_details, Path(run["run_dir"]), pdb, ref)
    return {**out, "live": run_id in manager(request).active, "utc_offset_s": cbs.utc_offset_s()}


@router.get("/{run_id}/log")
def run_log(run_id: str, request: Request, tail: int = 500):
    run = _run_or_404(request, run_id)
    return {"lines": _tail(Path(run["run_dir"]) / "run.log", min(max(tail, 1), MAX_TAIL))}
