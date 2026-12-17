"""Run workload as another database user (e.g. SOE_APP) that has grants on the SOE schema."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import validators as v
from app.main import create_app
from app.naming import run_as_user, workload_login
from app.parsing import parse_check
from app.sqlbuild import check_sql, run_as_setup_sql

from .test_runs import items, scenario, wait

PW = "RunAs-UniquePw-5150"


@pytest.fixture
def client(sim_settings):
    js = json.loads(sim_settings.sim_scenario.read_text())
    scenario(sim_settings, charbench={"seconds_per_minute": 60, "line_interval": 0.2},
             pdb_scenarios={**js["pdb_scenarios"], "PDBPP_031": {"run_as": "no_grants"},
                            "PDBPP_032": {"run_as": "no_resolve"}, "PDBPP_033": {"run_as": "no_package"}})
    with TestClient(create_app(sim_settings)) as c:
        yield c


def plan(c, params):
    r = c.post("/api/runs", json={"type": "workload", "params": params, "dry_run": True})
    assert r.status_code == 200, r.text
    return r.json()["plan"]


def start(c, params):
    r = c.post("/api/runs", json={"type": "workload",
                                  "params": {"runtime": "00:00:01", "check_timeout": 2, **params},
                                  "secrets": {"soe_password": PW}})
    assert r.status_code == 201, r.text
    return wait(c, r.json()["run_id"], 60)


def test_naming_and_validation():
    assert run_as_user("", "soe_app") == "SOE_APP" and workload_login("", "soe_app") == "SOE_APP"
    assert run_as_user("", "soe") == "" and workload_login("", "") == "soe"       # the owner itself
    assert run_as_user("batch1", "BATCH1_SOE") == "" and workload_login("batch1", "") == "BATCH1_SOE"
    assert v.oracle_user("soe_app") == "SOE_APP" and v.oracle_user("") == ""
    for bad in ("1APP", "APP'X", 'A"B', "A B", "A;B"):
        with pytest.raises(v.RuleError):
            v.oracle_user(bad)


def test_check_sql_and_parse():
    own = check_sql("pw", "//h:1521/pdbpp_001", "soe")
    assert "user_tables" in own and "SOE_RESOLVE" not in own                    # unchanged for the owner
    sql = check_sql("pw", "//h:1521/pdbpp_001", "SOE_APP", "SOE")
    assert 'CONNECT SOE_APP/"pw"@//h:1521/pdbpp_001' in sql
    assert "FROM all_tables WHERE owner = 'SOE'" in sql and "NAME_RESOLVE('ORDERENTRY'" in sql
    ok = "SOE_CHECK_OK|PDBPP_001|i1|4\nSOE_RESOLVE|OK|"
    r = parse_check("PDBPP_001", ok, 0, False, 30, "SOE_APP", "SOE")
    assert r.status == "OK" and r.warning is None
    r = parse_check("PDBPP_001", "SOE_CHECK_OK|PDBPP_001|i1|2\nSOE_RESOLVE|OK|", 0, False, 30, "SOE_APP", "SOE")
    assert r.status == "FAIL" and r.detail.startswith("SOE_APP sees 2/4 core tables of SOE")
    r = parse_check("PDBPP_001", "SOE_CHECK_OK|PDBPP_001|i1|4\nSOE_RESOLVE|TABLE|ORA-00942: table or view does not exist",
                    0, False, 30, "SOE_APP", "SOE")
    assert r.status == "FAIL" and "without the SOE. prefix" in r.detail and "CURRENT_SCHEMA = SOE" in r.detail
    r = parse_check("PDBPP_001", "SOE_CHECK_OK|PDBPP_001|i1|4\nSOE_RESOLVE|PACKAGE|ORA-06564: x", 0, False, 30,
                    "SOE_APP", "SOE")
    assert r.status == "OK" and r.warning.startswith("SOE_APP cannot execute SOE.ORDERENTRY")
    r = parse_check("PDBPP_001", "SOE_CHECK_OK|PDBPP_001|i1|4", 1, False, 30, "SOE_APP", "SOE")
    assert r.status == "FAIL" and "access check did not finish" in r.detail
    setup = run_as_setup_sql("SOE_APP", "BATCH1_SOE")
    assert "TO SOE_APP" in setup and "CURRENT_SCHEMA = BATCH1_SOE" in setup and "SOE_APP.SCHEMA" in setup


def test_plan_shows_login_user_and_setup_sql(client):
    p = plan(client, {"first": 1, "last": 2, "run_as_user": "soe_app"})
    assert p["login_user"] == "SOE_APP" and p["run_as_user"] == "SOE_APP" and p["schema_user"] == "SOE"
    assert "-u SOE_APP" in p["command_preview"] and "logs in as SOE_APP" in p["equivalent_command"]
    assert "GRANT SELECT, INSERT, UPDATE, DELETE ON SOE." in p["run_as_sql"]
    p = plan(client, {"first": 1, "last": 2, "run_as_user": ""})
    assert p["login_user"] == "SOE" and p["run_as_user"] is None and p["run_as_sql"] is None
    assert "-u soe" in p["command_preview"]
    r = client.post("/api/runs", json={"type": "workload", "params": {"run_as_user": "bad user"}, "dry_run": True})
    assert r.status_code == 422 and "run_as_user" in r.json()["errors"]


def test_workload_runs_as_the_other_user(client, sim_settings):
    run = start(client, {"first": 14, "last": 15, "run_as_user": "soe_app"})
    assert run["status"] == "ok", run["message"]
    rec = json.loads((Path(sim_settings.sim_state).parent / "charbench-args" / "PDBPP_014.json").read_text())
    assert rec["argv"][rec["argv"].index("-u") + 1] == "SOE_APP"
    log = (Path(run["run_dir"]) / "connection-check" / "PDBPP_014.log").read_text()
    assert "SOE_RESOLVE|OK|" in log
    runlog = (Path(run["run_dir"]) / "run.log").read_text()
    assert "logging in as SOE_APP to run the workload on schema SOE" in runlog
    assert PW not in runlog


def test_missing_access_fails_the_check(client):
    run = start(client, {"first": 31, "last": 33, "run_as_user": "SOE_APP", "skip_unreachable": True})
    it = items(client, run["id"])
    assert it["PDBPP_031"]["state"] == "skipped" and "sees 0/4 core tables of SOE" in it["PDBPP_031"]["check_detail"]
    assert it["PDBPP_032"]["state"] == "skipped" and "without the SOE. prefix" in it["PDBPP_032"]["check_detail"]
    assert it["PDBPP_033"]["state"] == "ok"
    assert it["PDBPP_033"]["check_warning"].startswith("SOE_APP cannot execute SOE.ORDERENTRY")
    assert run["summary"]["check"]["warned"] == 1


def test_profile_remembers_the_user(client):
    prof = client.get("/api/profiles/active").json()
    assert prof["params"]["workload_user"] == ""
    assert v.profile_params({"params": {"workload_user": "soe_app"}})["workload_user"] == "soe_app"


def test_stress_test_as_the_other_user_skips_the_soe_checks(client):
    """The Stress Test makes its own table in the login schema: no SOE grants, synonyms or ID check needed."""
    prof = client.get("/api/profiles/active").json()["params"]
    stress = {"benchmark": "stresstest", "config_xml": prof["stress_config_xml"],
              "disable_txns": prof["stress_disable_txns"], "run_as_user": "SOE_APP"}
    p = plan(client, {"first": 31, "last": 31, **stress})
    assert any("stressTestTable in SOE_APP" in w for w in p["warnings"])
    run = start(client, {"first": 31, "last": 31, **stress})
    assert run["status"] == "ok", run["message"]
    log = (Path(run["run_dir"]) / "connection-check" / "PDBPP_031.log").read_text()
    assert log.startswith("SOE_CHECK_OK|PDBPP_031|") and "SOE_RESOLVE" not in log and "SOE_IDS" not in log
