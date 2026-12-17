"""Any Swingbench workload (config XML) on Run workload and Check connections: catalog, checks, plan and runs."""
from fastapi.testclient import TestClient

from app import workloads
from app.main import create_app
from app.parsing import parse_schema_check
from app.sqlbuild import schema_check_sql
from app.swingconfig import read_config

from .test_runs import items, wait
from .test_workload import PW, client, fast, run  # noqa: F401  (client is a fixture)

SH = ("SALES", "TIMES", "PRODUCTS", "CUSTOMERS", "CHANNELS", "COUNTRIES")


# ---- catalog ---------------------------------------------------------------------------------
def test_catalog_covers_every_config_of_swingbench():
    configs = {"SqlBuilder_Template.xml", "SOE_Server_Side_V1.xml", "Sales_History.xml", "JSON_Workload.xml",
               "MovieStream.xml", "TPCH_Like_Workload.xml", "TPCDS_Transactions.xml", "Stress_Test.xml",
               "Stored_Procedure_Stubs.xml", "SOE_Client_Side_TrueCache.xml", "Calling_Circle.xml",
               "TPCDS_Like_Workload.xml", "SOE_Client_JDBC_Sharded.xml", "JSON_Social_Network_Workload.xml",
               "TPCH_Transactions.xml", "SOE_Client_PLSQL_Sharded.xml", "SOE_Server_Side_V2.xml",
               "SOE_Client_Side_AC.xml", "SOE_Client_Side.xml", "TPCC_Transactions.xml"}
    assert {w.config for w in workloads.CATALOG} == configs
    assert len({w.id for w in workloads.CATALOG}) == len(workloads.CATALOG)
    unsupported = {w.config for w in workloads.CATALOG if not w.ready}
    assert unsupported == {"SqlBuilder_Template.xml", "SOE_Client_Side_TrueCache.xml", "SOE_Client_JDBC_Sharded.xml",
                           "SOE_Client_PLSQL_Sharded.xml"}
    for w in workloads.CATALOG:
        if w.ready and w.family == "schema":
            assert w.objects and w.setup, w.id
            assert all(o == o.upper() and o.replace("_", "").isalnum() for o in w.objects + w.optional), w.id


def test_package_detection():
    assert workloads.package_of("com.dom.benchmarking.swingbench.benchmarks.saleshistory.SalesRollup") == "saleshistory"
    assert workloads.package_of("com.mike.CallingCircle.NewCallingCircleProcess") == "CallingCircle"
    assert [w.id for w in workloads.match_packages({"statementrunner"})] == ["tpch_like", "tpcds_like"]
    assert [w.id for w in workloads.match_packages({"orderentryjdbc"})] == ["soe", "soe_client"]


def test_config_path_follows_the_profile_directory():
    prof = {"config_xml": "/opt/sb/configs/SOE_Server_Side_V2.xml", "stress_config_xml": "/x/Stress_Test.xml"}
    assert workloads.config_path("soe", prof) == "/opt/sb/configs/SOE_Server_Side_V2.xml"
    assert workloads.config_path("stresstest", prof) == "/x/Stress_Test.xml"
    assert workloads.config_path("saleshistory", prof) == "/opt/sb/configs/Sales_History.xml"


# ---- check SQL and its decision ---------------------------------------------------------------
def test_schema_check_sql_lists_every_object():
    sql = schema_check_sql("Pw_1", "//scan:1521/pdbpp_001.us", "SH", SH, "SALES")
    assert 'CONNECT SH/"Pw_1"@//scan:1521/pdbpp_001.us' in sql
    assert all(f"SELECT '{t}' n FROM dual" in sql for t in SH)
    assert "SB_MISSING|" in sql and "SB_INVALID|" in sql
    assert "SELECT COUNT(*) FROM SALES WHERE ROWNUM = 1" in sql
    assert "SB_ROWS|" not in schema_check_sql("p", "//x/y", "CC", ("CCAPPPKG",))


def check(output, **kw):
    args = dict(user="SH", label="Sales History", required=SH, data_table="SALES", setup="shwizard")
    args.update(kw)
    return parse_schema_check("PDBPP_001", output, 0, False, 10, **args)


def test_schema_check_decisions():
    ok = check("SOE_CHECK_OK|PDBPP_001|inst1|6\nSB_ROWS|1\n")
    assert ok.status == "OK" and ok.instance == "inst1" and ok.warnings is None
    miss = check("SOE_CHECK_OK|PDBPP_001|inst1|4\nSB_MISSING|SALES\nSB_MISSING|TIMES\nSB_ROWS|ERR ORA-00942\n")
    assert miss.status == "FAIL"
    assert miss.detail == "Sales History: SH lacks 2/6 objects (SALES, TIMES); create it with shwizard"
    empty = check("SOE_CHECK_OK|PDBPP_001|inst1|6\nSB_ROWS|0\n")
    assert empty.status == "OK" and "SALES is empty" in empty.warnings
    bad = check("SOE_CHECK_OK|PDBPP_001|inst1|6\nSB_INVALID|PKG PACKAGE BODY\n")
    assert bad.status == "FAIL" and "invalid in SH: PKG PACKAGE BODY" in bad.detail
    opt = check("SOE_CHECK_OK|PDBPP_001|inst1|4\nSB_MISSING|ARTICLES_DV\n", required=("A",), optional=("ARTICLES_DV",),
                data_table="")
    assert opt.status == "OK" and "ARTICLES_DV not in SH" in opt.warnings
    assert check("SOE_CHECK_OK|CDB$ROOT|inst1|6\n").status == "FAIL"
    assert check("ERROR:\nORA-01017: invalid username/password; logon denied\n").detail.startswith("ORA-01017")
    assert parse_schema_check("PDBPP_001", "", 124, True, 10, "SH", "x", SH).detail == "timed out after 10s"


def test_read_config_user_and_packages(sim_settings):
    from app.main import STUB_DIR
    cfg = read_config(STUB_DIR / "sim-swingbench" / "configs" / "Sales_History.xml")
    assert cfg.user_name == "sh" and cfg.packages == {"saleshistory"}
    assert cfg.matches("saleshistory") and not cfg.matches("tpch_tx") and cfg.benchmark == "saleshistory"
    assert read_config(STUB_DIR / "sim-swingbench" / "configs" / "Stress_Test.xml").user_name == "soe"


# ---- API ------------------------------------------------------------------------------------
def params_for(c, bench, **extra):
    w = next(x for x in c.get("/api/workloads").json()["workloads"] if x["id"] == bench)
    return {"benchmark": bench, "config_xml": w["path"], "disable_txns": "", **extra}


def test_workloads_endpoint(client):
    data = client.get("/api/workloads").json()
    by = {w["id"]: w for w in data["workloads"]}
    assert by["saleshistory"]["present"] and by["saleshistory"]["xml_user"] == "sh"
    assert by["saleshistory"]["short_names"] == ["SRMC", "PSA", "CSQ"] and by["saleshistory"]["xml_matches"]
    assert by["saleshistory"]["path"].endswith("/sim-swingbench/configs/Sales_History.xml")
    assert not by["moviestream"]["present"]
    assert by["soe_truecache"]["status"] == "unsupported" and "True Cache" in by["soe_truecache"]["reason"]
    assert by["sp_stubs"]["setup_sql"].count("CREATE OR REPLACE") == 3
    assert "wizards" in data and data["bin_dir"]


def test_plan_for_sales_history(client):
    def plan(**p):
        r = client.post("/api/runs", json={"type": "workload", "params": {"first": 1, "last": 2, **p}, "dry_run": True})
        assert r.status_code == 200, r.text
        return r.json()["plan"]
    ok = plan(**params_for(client, "saleshistory"))
    assert not ok["blocked"], ok["warnings"]
    assert ok["login_user"] == "SH" and ok["schema_user"] == "SH" and ok["run_as_user"] is None
    assert " -u SH " in ok["command_preview"] and "Sales_History.xml" in ok["command_preview"]
    assert ok["requirements"]["objects"] == list(SH) and ok["requirements"]["data_table"] == "SALES"
    assert "# app: Sales History" in ok["equivalent_command"]
    other = plan(**params_for(client, "saleshistory", workload_schema="sh_big"))
    assert other["login_user"] == "SH_BIG"
    soe_only = plan(**params_for(client, "saleshistory", schema_prefix="B1", run_as_user="APP"))
    assert any("only apply to Order Entry" in w for w in soe_only["warnings"])
    mismatch = plan(**{**params_for(client, "saleshistory"), "config_xml": params_for(client, "tpch_tx")["config_xml"]})
    assert mismatch["blocked"]
    assert any("TPCH_Transactions.xml is a TPC-H transactions config, but the workload is Sales History" in w
               for w in mismatch["warnings"])
    bad_di = plan(**params_for(client, "saleshistory", disable_txns="SQ"))
    assert bad_di["blocked"] and any("(it has SRMC,PSA,CSQ)" in w for w in bad_di["warnings"])
    assert client.post("/api/runs", json={"type": "workload", "params": {"first": 1, "last": 2,
                                                                         "benchmark": "soe_truecache"},
                                          "dry_run": True}).status_code == 422


def test_sales_history_runs_and_tpcds_is_reported_missing(sim_settings):
    """The simulated PDBs have SH (default workload_schemas) but no TPC-DS schema."""
    fast(sim_settings)
    with TestClient(create_app(sim_settings)) as c:
        sh = run(c, {"first": 1, "last": 2, **params_for(c, "saleshistory")})
        sh_items = items(c, sh["id"])
        ds = run(c, {"first": 1, "last": 2, **params_for(c, "tpcds_tx")})
        ds_items = items(c, ds["id"])
        log = c.get(f"/api/runs/{sh['id']}/log").text
    assert sh["status"] == "ok", sh["message"]
    assert all(i["state"] == "ok" and i["check_status"] == "OK" for i in sh_items.values())
    assert "Sales History (SH, analytic queries): logging in as SH" in log
    assert ds["status"] == "blocked"
    assert ds_items["PDBPP_001"]["check_detail"].startswith("TPC-DS transactions: TPCDS lacks 8/8 objects "
                                                           "(PKG_TPCDS_TRANSACTIONS, STORE_SALES")


def test_check_connections_for_a_schema_workload(sim_settings):
    fast(sim_settings, PDBPP_002={"schema": "empty"})
    with TestClient(create_app(sim_settings)) as c:
        r = c.post("/api/runs", json={"type": "check", "params": {"first": 1, "last": 2, "check_timeout": 1,
                                                                   "benchmark": "tpch_tx"},
                                      "secrets": {"soe_password": PW}})
        assert r.status_code == 201, r.text
        res = wait(c, r.json()["run_id"])
        it = items(c, res["id"])
        log = c.get(f"/api/runs/{res['id']}/log").text
    assert res["status"] == "ok", res["message"]
    assert it["PDBPP_001"]["check_warning"] is None
    assert it["PDBPP_002"]["check_warning"] == "ORDERS is empty: the TPC-H transactions schema has no data loaded"
    assert "schema warning for 1 PDB(s)" in log
