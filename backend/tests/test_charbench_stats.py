"""Throughput charts: charbench table parsing, per-second totals across PDBs, and the stats API."""
import time
from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app import charbench_stats as cbs
from app.logscan import scan_text
from app.main import create_app

from .test_runs import wait
from .test_workload import fast, start

E = "\x1b"
# Real Swingbench 2.7.0.1561 output, as written to <PDB>-charbench.log.
REAL = f"""{E}[33;1mSwingbench {E}[m
{E}[34mAuthor  : {E}[m \t {E}[34;1mDominic Giles {E}[m
{E}[34mVersion : {E}[m \t {E}[34;1m2.7.0.1561 {E}[m

{E}[37;2mExpected Benchmark Runtime is set to 30 minutes. {E}[m

{E}[33;1mTime      Users       TPM      TPS     Errors   NCR    UCD    BP     OP     PO     BO     SQ     WQ     WA
{E}[m{E}[33m09:17:11  {E}[m[0/8]       0        0       0        0      0      0      0      0      0      0      0      0
{E}[31mThe following error has occcured. Further occurences will be supressed {E}[m
{E}[31;1mjava.sql.SQLIntegrityConstraintViolationException: ORA-00001: unique constraint (SOE.ORDER_PK) violated
ORA-06512: at "SOE.ORDERENTRY", line 534

https://docs.oracle.com/error-help/db/ora-00001/ {E}[m
{E}[33m09:17:12  {E}[m[8/8]       130      130     1        43     11     18     56     26     52     0      0      0
{E}[33m09:17:13  {E}[m[8/8]       808      678     0        9      1      4      27     7      7      0      0      0
{E}[33m09:17:14  {E}[m[8/8]       1651     843     0        7      1      3      24     5      7      0      0      0
""".splitlines()


def test_parses_real_charbench_output():
    ref = time.mktime((2026, 12, 8, 9, 17, 0, 0, 0, -1))
    ps = cbs.PdbSeries.from_lines(REAL, ref)
    assert ps.names == ["NCR", "UCD", "BP", "OP", "PO", "BO", "SQ", "WQ", "WA"]
    assert [(s.t - int(ref), s.users, s.users_max, s.tpm, s.tps, s.errors) for s in ps.samples] == [
        (11, 0, 8, 0, 0, 0), (12, 8, 8, 130, 130, 1), (13, 8, 8, 808, 678, 0), (14, 8, 8, 1651, 843, 0)]
    assert ps.samples[1].resp == [43, 11, 18, 56, 26, 52, 0, 0, 0]


def test_parses_text_without_esc_bytes_and_old_plain_user_count():
    pasted = "[33m09:17:13  [m[8/8]       808      678     0        9      1      4      27     7      7      0      0      0"
    assert cbs.parse_row(pasted)[:6] == (9 * 3600 + 17 * 60 + 13, 8, 8, 808, 678, 0)
    assert cbs.parse_row("09:17:13     4      4800       80        0   1  2  3")[:6] == (33433, 4, 4, 4800, 80, 0)
    for junk in ["Completed Run.", "ORA-06512: at line 1", "25:00:00  [8/8]  1 1 0", ""]:
        assert cbs.parse_row(junk) is None


def test_clock_crosses_midnight():
    ref = time.mktime((2026, 12, 8, 23, 59, 58, 0, 0, -1))
    ps = cbs.PdbSeries.from_lines(["23:59:59  [1/1]  60  1  0", "00:00:00  [1/1]  120  2  0",
                                   "00:00:01  [1/1]  180  3  0"], ref)
    assert [s.t - int(ref) for s in ps.samples] == [1, 2, 3]


def test_error_line_is_reported_without_colour_codes():
    assert scan_text(REAL).first_error.startswith("java.sql.SQLIntegrityConstraintViolationException: ORA-00001")


def test_totals_add_pdbs_and_hold_a_late_or_missing_second():
    rs = cbs.RunStats()
    a = rs.series("A")
    b = rs.series("B")
    for line in ["10:00:00  [2/2]  600  10  0  4", "10:00:01  [2/2]  1200  10  1  6",
                 "10:00:02  [2/2]  1800  10  0  8"]:
        a.feed(line, time.mktime((2026, 12, 8, 10, 0, 0, 0, 0, -1)))
    for line in ["10:00:00  [2/2]  1800  30  0  2", "10:00:02  [2/2]  3600  30  2  2"]:   # skips 10:00:01
        b.feed(line, time.mktime((2026, 12, 8, 10, 0, 0, 0, 0, -1)))
    v = rs.view()
    assert v["columns"][:6] == ["t", "tps", "tpm", "errors", "users", "pdbs"]
    rows = [p[1:7] for p in v["points"]]
    #           tps tpm   err users pdbs resp(weighted by TPS)
    assert rows == [[40, 2400, 0, 4, 2, 2.5], [40, 3000, 1, 4, 2, 3.0], [40, 5400, 2, 4, 2, 3.5]]
    assert rs.view(after=v["points"][1][0])["points"] == v["points"][2:]
    # each PDB's share of the TPS, in the same seconds (B's held sample still counts at 10:00:01)
    assert v["by_pdb"]["names"] == ["A", "B"]
    assert [p[1:] for p in v["by_pdb"]["points"]] == [[10, 30], [10, 30], [10, 30]]
    assert [p[0] for p in v["by_pdb"]["points"]] == [p[0] for p in v["points"]]
    assert rs.view(after=v["points"][1][0])["by_pdb"]["points"] == v["by_pdb"]["points"][2:]


def test_stats_api_live_and_after_the_run(sim_settings):
    fast(sim_settings)
    with TestClient(create_app(sim_settings)) as c:
        rid = start(c, {"first": 14, "last": 16, "users": 4, "runtime": "00:00:05"})
        live = None
        deadline = time.time() + 30
        while time.time() < deadline:
            s = c.get(f"/api/runs/{rid}/stats").json()
            if s["live"] and s["points"]:
                live = s
                break
            time.sleep(0.3)
        assert live is not None, "no live points while the workloads ran"
        assert live["available"] and live["names"][:3] == ["NCR", "UCD", "BP"]
        r = wait(c, rid, 60)
        assert r["status"] == "ok", r["message"]
        done = c.get(f"/api/runs/{rid}/stats").json()
        assert not done["live"] and done["pdbs"] == 3
        peak = max(p[1] for p in done["points"])
        assert peak > 4 * 60 and max(p[5] for p in done["points"]) == 3     # three PDBs of 4 users add up
        newer = c.get(f"/api/runs/{rid}/stats", params={"after": done["points"][-2][0]}).json()
        assert newer["points"] == done["points"][-1:]
        one = c.get(f"/api/runs/{rid}/items/PDBPP_015/stats").json()
        assert one["points"] and one["columns"][:5] == ["t", "tps", "tpm", "errors", "users"]
        assert all(p[4] <= 4 for p in one["points"])

        # Rebuilt from the log files once the run is no longer in memory (e.g. after a restart).
        app_runs = c.app.state.runs
        app_runs.contexts.pop(rid, None)
        disk = c.get(f"/api/runs/{rid}/stats").json()
        assert disk["points"] == done["points"]
        disk_one = c.get(f"/api/runs/{rid}/items/PDBPP_015/stats").json()
        assert disk_one["points"] == one["points"]


def test_stats_of_other_run_types_are_empty(sim_settings):
    with TestClient(create_app(sim_settings)) as c:
        r = c.post("/api/runs", json={"type": "check", "params": {"first": 1, "last": 2},
                                      "secrets": {"soe_password": "x"}})
        assert r.status_code == 201, r.text
        rid = r.json()["run_id"]
        wait(c, rid, 30)
        s = c.get(f"/api/runs/{rid}/stats").json()
    assert s["available"] is False and s["points"] == []


def test_utc_offset_matches_local_clock():
    now = time.time()
    local = datetime.fromtimestamp(now)
    utc = datetime.fromtimestamp(now, timezone.utc).replace(tzinfo=None)
    assert abs((local - utc).total_seconds() - cbs.utc_offset_s(now)) < 2


def test_ui_index_is_revalidated_and_hashed_assets_are_cached(sim_settings):
    with TestClient(create_app(sim_settings)) as c:
        index = c.get("/runs/some-run")
        assert index.status_code == 200 and index.headers["cache-control"] == "no-cache"
        asset = next(p for p in index.text.split('"') if p.startswith("/assets/") and p.endswith(".js"))
        r = c.get(asset)
        assert r.status_code == 200 and "immutable" in r.headers["cache-control"]
