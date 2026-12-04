"""Swingbench results in the run comparison: Overview metrics from the result XML files, and the
compareresults2pdf / results2txt reports (simulated tools in tools/stubs)."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.ops import sbresults

from .test_runs import wait
from .test_workload import fast

PW = "Sbres-UniquePw-5150"
NS = "http://www.dominicgiles.com/swingbench/results"


def two_runs(c, first=18, last=21):
    ids = []
    for users in (4, 8):
        r = c.post("/api/runs", json={"type": "workload", "params": {"first": first, "last": last, "users": users,
                                                                       "runtime": "00:00:01"},
                                      "secrets": {"soe_password": PW}})
        assert r.status_code == 201, r.text
        ids.append(wait(c, r.json()["run_id"])["id"])
    return ids


@pytest.fixture
def runs(sim_settings):
    fast(sim_settings)
    with TestClient(create_app(sim_settings)) as c:
        yield c, two_runs(c)


def test_compare_reads_swingbench_overview(runs):
    c, (a, b) = runs
    cmp = c.get(f"/api/runs/compare?a={a}&b={b}").json()
    m = {x["key"]: x for x in cmp["metrics"]}
    assert m["results_read"]["a"] == m["results_read"]["b"] == 4
    assert m["tps_total"]["a"] > 0 and m["tps_total"]["b"] > m["tps_total"]["a"]      # 8 users vs 4
    assert m["txns_completed"]["b"] > 0 and m["txns_failed"]["a"] >= 1               # PDBPP_019 has errors
    row = next(p for p in cmp["pdbs"] if p["pdb"] == "PDBPP_018")
    assert row["a"]["tps"] > 0 and row["b"]["txns_completed"] > 0
    sb = cmp["swingbench"]
    assert sb["pdbs"] == ["PDBPP_018", "PDBPP_019", "PDBPP_020", "PDBPP_021"]
    assert sb["tools"]["pdf"].endswith("/compareresults2pdf") and sb["tools"]["txt"].endswith("/results2txt")
    assert sb["reports"] == [] and sb["report_run"] == b


def test_text_and_pdf_reports(runs):
    c, (a, b) = runs
    r = c.post("/api/runs/compare/report", json={"a": a, "b": b, "pdbs": ["PDBPP_018", "PDBPP_020"], "format": "txt"})
    assert r.status_code == 200, r.text
    reps = r.json()["reports"]
    assert [x["pdb"] for x in reps] == ["PDBPP_018", "PDBPP_020"] and all(x["ok"] for x in reps)
    assert "Avg TPS" in reps[0]["text"] and f"A-{a}-PDBPP_018.xml" in reps[0]["text"]
    assert reps[0]["file"] == f"compare/vs-{a}/PDBPP_018-comparison.txt"

    r = c.post("/api/runs/compare/report", json={"a": a, "b": b, "pdbs": ["PDBPP_019"], "format": "pdf"})
    assert r.status_code == 200, r.text
    rep = r.json()["reports"][0]
    assert rep["ok"], rep
    dl = c.get(f"/api/runs/{b}/files/{rep['file']}")
    assert dl.status_code == 200 and dl.headers["content-type"] == "application/pdf"
    assert dl.content.startswith(b"%PDF") and "inline" in dl.headers["content-disposition"]

    cmp = c.get(f"/api/runs/compare?a={a}&b={b}").json()
    assert {(x["pdb"], x["format"]) for x in cmp["swingbench"]["reports"]} == {
        ("PDBPP_018", "txt"), ("PDBPP_020", "txt"), ("PDBPP_019", "pdf")}
    kinds = {f["path"]: f["kind"] for f in c.get(f"/api/runs/{b}/artifacts").json()["files"]}
    assert kinds[f"compare/vs-{a}/PDBPP_019-comparison.pdf"] == "report"
    run_dir = Path(c.get(f"/api/runs/{b}").json()["run_dir"])
    assert not list((run_dir / "compare" / f"vs-{a}").glob(".work-*"))           # cleaned after success
    audit = c.get("/api/audit?action=compare_report").json()["entries"]
    assert len(audit) == 2 and audit[0]["params"]["a"] == a


def test_report_validation(runs):
    c, (a, b) = runs
    post = lambda **kw: c.post("/api/runs/compare/report", json={"a": a, "b": b, "pdbs": ["PDBPP_018"], **kw})  # noqa: E731
    assert post(format="doc").status_code == 422
    assert post(pdbs=[]).status_code == 422
    assert post(pdbs=["PDBPP_001"]).status_code == 422                           # not in either run
    assert post(pdbs=[f"PDBPP_{i:03d}" for i in range(1, 30)]).status_code == 422
    assert post(b=a).status_code == 422
    assert post(b="nope").status_code == 404


def test_report_tool_missing(runs, tmp_path, monkeypatch):
    c, (a, b) = runs
    monkeypatch.setattr(sbresults, "REPORT_TOOLS", {**sbresults.REPORT_TOOLS, "pdf": ("no-such-tool",)})
    r = c.post("/api/runs/compare/report", json={"a": a, "b": b, "pdbs": ["PDBPP_018"], "format": "pdf"})
    assert r.status_code == 424 and "JDK 17" in r.json()["error"]


def test_report_tool_failure_is_reported(runs):
    c, (a, b) = runs
    run_dir = Path(c.get(f"/api/runs/{a}").json()["run_dir"])
    (run_dir / "PDBPP_021-results.xml").write_text("not xml at all")
    r = c.post("/api/runs/compare/report", json={"a": a, "b": b, "pdbs": ["PDBPP_021"], "format": "txt"})
    rep = r.json()["reports"][0]
    assert r.status_code == 200 and not rep["ok"] and "exited with code" in rep["error"]
    cmp = c.get(f"/api/runs/compare?a={a}&b={b}").json()
    assert {x["key"]: x for x in cmp["metrics"]}["results_read"]["a"] == 3        # unreadable file is skipped


@pytest.mark.parametrize("body,expect", [
    (f'<Results xmlns="{NS}"><Overview><AverageTransactionsPerSecond>1,904.5</AverageTransactionsPerSecond>'
     '<TotalCompletedTransactions>38089</TotalCompletedTransactions><TotalFailedTransactions>0'
     '</TotalFailedTransactions><BenchmarkName>"Order Entry (PLSQL) V2"</BenchmarkName></Overview></Results>',
     {"tps": 1904.5, "completed": 38089.0, "failed": 0.0, "benchmark": "Order Entry (PLSQL) V2"}),
    ("<Results><Overview><AverageTransactionsPerSecond>12</AverageTransactionsPerSecond></Overview></Results>",
     {"tps": 12.0}),
    ("<Results><Overview><Comment>x</Comment></Overview></Results>", None),
    ('<Results simulated="true" pdb="X"/>', None),
    ("<Results><Overview>", None),
    ("", None),
])
def test_read_overview(tmp_path, body, expect):
    f = tmp_path / "r.xml"
    f.write_text(body)
    assert sbresults.read_overview(f) == expect
