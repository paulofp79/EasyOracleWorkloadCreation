"""SOE customer ID check: sparse IDs inside the range New Order draws from make it fail with ORA-01403."""
import json

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.parsing import IdsResult, parse_soe_ids
from app.sqlbuild import check_sql, soe_ids_sql

from .test_increase_soe import plan as increase_plan
from .test_increase_soe import start as increase
from .test_runs import items, scenario, start, wait


@pytest.fixture
def client(sim_settings):
    scen = json.loads(sim_settings.sim_scenario.read_text())
    scenario(sim_settings, pdb_scenarios={**scen["pdb_scenarios"], "PDBPP_039": {"ids": "sparse"}})
    with TestClient(create_app(sim_settings)) as c:
        yield c


def test_sql_reads_metadata_and_never_raises():
    sql = soe_ids_sql("Pw_1", "//scan:1521/pdbpp_001", "B1_SOE")
    assert 'CONNECT B1_SOE/"Pw_1"@//scan:1521/pdbpp_001' in sql
    assert "SOE_MIN_CUSTOMER_ID" in sql and "SOE_MAX_CUSTOMER_ID" in sql and "FROM orderentry_metadata" in sql
    assert "'SOE_IDS|'" in sql and "'SOE_IDS_ERR|'" in sql and "SERVEROUTPUT ON" in sql
    assert sql.rstrip().endswith("/\nEXIT")
    assert "SOE_IDS" not in check_sql("Pw_1", "//scan:1521/pdbpp_001")     # the script's check is unchanged


def test_parse_the_reported_case():
    # The numbers of the PDB where New Order failed with ORA-01403 (156k errors).
    r = parse_soe_ids("SOE_IDS|META|1|5306686|1818112\n", 0, False, 120)
    assert r == IdsResult(True, 1, 5306686, 1818112, "META")
    assert r.missing_pct == 65.7
    assert r.warning.startswith("SOE customer IDs sparse: 65.7% of 1..5306686 (ORDERENTRY_METADATA)")
    assert "ORA-01403" in r.warning


@pytest.mark.parametrize("line, pct, warns", [
    ("SOE_IDS|META|1|1000000|1000000", 0.0, False),
    ("SOE_IDS|TABLE|1|100|95", 5.0, False),             # threshold is "more than 5%"
    ("SOE_IDS|META|1|100|94", 6.0, True),
    ("SOE_IDS|META|1|100|200", 0.0, False),              # never negative
])
def test_parse_threshold(line, pct, warns):
    r = parse_soe_ids(line + "\n", 0, False, 120)
    assert r.missing_pct == pct and bool(r.warning) == warns


def test_parse_errors_become_warnings():
    r = parse_soe_ids("SOE_IDS_ERR|ORA-00942: table or view does not exist\n", 0, False, 120)
    assert not r.ok and r.warning == "customer ID check did not run: ORA-00942: table or view does not exist"
    assert parse_soe_ids("", 124, True, 120).warning == "customer ID check did not run: timed out after 120s"
    r = parse_soe_ids("ERROR:\nORA-12514: TNS:listener ...\n", 0, False, 120)
    assert r.error.startswith("ORA-12514")
    assert parse_soe_ids("SOE_IDS|META|x|1|1\n", 0, False, 120).error.startswith("unexpected output")
    assert IdsResult(True, 1, None, 0).missing_pct is None


def test_check_run_warns_without_failing(client):
    rid = start(client, {"pdbs": ["PDBPP_038", "PDBPP_039"]})
    run = wait(client, rid)
    assert run["status"] == "ok" and run["counts"] == {"ok": 2}
    it = items(client, rid)
    assert it["PDBPP_038"]["check_warning"] is None
    assert it["PDBPP_039"]["check_warning"].startswith("SOE customer IDs sparse: 65.7%")
    assert run["summary"]["warned"] == 1 and run["summary"]["warned_pdbs"][0]["pdb"] == "PDBPP_039"
    inv = {p["name"]: p for p in client.get("/api/pdbs").json()["pdbs"]}
    assert inv["PDBPP_039"]["last_check"]["warning"].startswith("SOE customer IDs sparse")
    assert inv["PDBPP_038"]["last_check"]["warning"] is None
    log = client.get(f"/api/runs/{rid}/items/PDBPP_039/log").json()["lines"]
    assert any(ln.startswith("SOE_CHECK_OK|") for ln in log) and any(ln.startswith("SOE_IDS|") for ln in log)
    from pathlib import Path
    runlog = (Path(run["run_dir"]) / "run.log").read_text()
    assert "SOE data warning for 1 PDB(s)" in runlog and "PDBPP_039: SOE customer IDs sparse" in runlog


def test_failed_check_skips_the_id_query(client):
    it = items(client, wait(client, start(client, {"pdbs": ["PDBPP_013"]}))["id"])
    assert it["PDBPP_013"]["check_status"] == "FAIL" and it["PDBPP_013"]["check_warning"] is None


def test_increase_refuses_sparse_schema_unless_allowed(client, sim_settings):
    run = increase(client, {"pdbs": ["PDBPP_038", "PDBPP_039"], "schemas": [""], "dup": 1, "keep_going": True},
                   expect="failed")
    it = items(client, run["id"])
    assert it["PDBPP_038"]["state"] == "ok"
    assert it["PDBPP_039"]["state"] == "failed"
    assert it["PDBPP_039"]["detail"].startswith("not increased: customer IDs already sparse (65.7% of 1..5306686")
    from .test_increase_soe import state
    assert "soe_dup" not in state(sim_settings)["PDBPP_039"]

    # the plan warns once a connection check has seen the gaps
    wait(client, start(client, {"pdbs": ["PDBPP_039"]}))
    p = increase_plan(client, {"pdbs": ["PDBPP_039"], "schemas": [""], "dup": 1})["plan"]
    assert p["sparse"] == ["PDBPP_039:SOE"]
    assert any("will not be increased unless you allow it" in w for w in p["warnings"])
    p = increase_plan(client, {"pdbs": ["PDBPP_039"], "schemas": [""], "dup": 1, "allow_sparse": True})["plan"]
    assert any("will be increased anyway (allowed)" in w for w in p["warnings"])

    run = increase(client, {"pdbs": ["PDBPP_039"], "schemas": [""], "dup": 1, "allow_sparse": True})
    it = items(client, run["id"])
    assert it["PDBPP_039"]["state"] == "ok" and it["PDBPP_039"]["check_warning"].startswith("SOE customer IDs")
    assert state(sim_settings)["PDBPP_039"]["soe_dup"] == {"SOE": 1}
