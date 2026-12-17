"""Details of failed transactions: per transaction type, when, and the error text."""
from pathlib import Path

from fastapi.testclient import TestClient

from app.charbench_stats import PdbSeries
from app.failures import error_text, error_timeline, read_result_failures
from app.main import create_app

from .test_runs import items
from .test_workload import fast, run

NS = "http://www.dominicgiles.com/swingbench/results"


def test_result_file_failures_per_transaction(tmp_path: Path):
    f = tmp_path / "r.xml"
    f.write_text(f"""<?xml version="1.0"?><Results xmlns="{NS}"><Overview><TotalFailedTransactions>8</TotalFailedTransactions>
      </Overview><TransactionResults>
      <Result id="Order Products"><TransactionCount>1,000</TransactionCount><FailedTransactionCount>5</FailedTransactionCount></Result>
      <Result id="Process Orders"><TransactionCount>900</TransactionCount><FailedTransactionCount>3</FailedTransactionCount></Result>
      <Result id="Browse Products"><TransactionCount>800</TransactionCount><FailedTransactionCount>0</FailedTransactionCount></Result>
      </TransactionResults><ErrorMessage>ORA-00060: deadlock detected</ErrorMessage></Results>""")
    r = read_result_failures(f)
    assert [(e["name"], e["short"], e["failed"], e["transactions"]) for e in r["by_transaction"]] == [
        ("Order Products", "OP", 5, 1000), ("Process Orders", "PO", 3, 900), ("Browse Products", "BP", 0, 800)]
    assert r["texts"] == ["ErrorMessage: ORA-00060: deadlock detected"]
    assert read_result_failures(tmp_path / "none.xml") is None
    (tmp_path / "bad.xml").write_text("<Results")
    assert read_result_failures(tmp_path / "bad.xml") is None


def row(t, users, errors, tps=100):
    return f"10:00:{t:02d}  [{users}/8]  6000  {tps}  {errors}  1 1 1 1 1 1 0 0 0"


def test_timeline_tells_logon_run_and_end():
    lines = [row(0, 2, 1), row(1, 8, 0), row(2, 8, 0), row(3, 8, 0), row(4, 8, 0), row(5, 8, 2),
             row(6, 8, 0), row(7, 8, 0), row(8, 4, 3), row(9, 2, 0)]
    tl = error_timeline(PdbSeries.from_lines(lines, 0))
    assert tl["phases"] == {"logon": 1, "run": 2, "end": 3}
    assert [r["phase"] for r in tl["rows"]] == ["logon", "run", "end"]


def test_error_text_keeps_the_stack_and_notes_suppression(tmp_path: Path):
    log = tmp_path / "x.log"
    log.write_text("\n".join([row(0, 8, 0),
                              "\x1b[31mThe following error has occcured. Further occurences will be supressed",
                              "java.sql.SQLException: ORA-01403: no data found",
                              'ORA-06512: at "SOE.ORDERENTRY", line 534', "", row(1, 8, 1)]) + "\n")
    t = error_text(log)
    assert t["suppressed"] and t["error_lines"] == 2
    assert t["blocks"] == [{"line": 2, "text": ["The following error has occcured. Further occurences will be supressed",
                                                 "java.sql.SQLException: ORA-01403: no data found",
                                                 'ORA-06512: at "SOE.ORDERENTRY", line 534']}]


def test_failures_api_for_silent_errors_at_the_end(sim_settings):
    fast(sim_settings, PDBPP_016={"workload": "silent_errors"})
    with TestClient(create_app(sim_settings)) as c:
        r = run(c, {"first": 15, "last": 16, "users": 8, "runtime": "00:00:03"})
        it = items(c, r["id"])
        d = c.get(f"/api/runs/{r['id']}/items/PDBPP_016/failures").json()
        ok = c.get(f"/api/runs/{r['id']}/items/PDBPP_015/failures").json()
        missing = c.get(f"/api/runs/{r['id']}/items/PDBPP_099/failures")
    assert r["status"] == "ok", r["message"]
    assert it["PDBPP_016"]["failed_txns"] == d["failed"] > 0 and it["PDBPP_016"]["error_count"] == 0
    assert d["when"]["phases"]["end"] == d["failed"]
    assert d["log"]["error_lines"] == 0 and d["log"]["blocks"] == []
    po = next(e for e in d["by_transaction"] if e["name"] == "Process Orders")
    assert po["failed"] == d["failed"] and po["short"] == "PO"
    assert any("while the run was ending" in n for n in d["notes"])
    assert any("printed no error text" in n for n in d["notes"])
    assert ok["failed"] == 0 and ok["notes"] == [] and all(e["failed"] == 0 for e in ok["by_transaction"])
    assert missing.status_code == 404
