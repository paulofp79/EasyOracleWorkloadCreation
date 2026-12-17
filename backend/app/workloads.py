"""Catalog of the Swingbench workloads (config XMLs in swingbench/configs) and what each one needs.

Every workload is one config XML given to charbench -c. What it needs in the database was read from the
benchmark classes it runs (Swingbench's public source, com.dom.benchmarking.swingbench.benchmarks.*):
the tables, views, sequences and PL/SQL packages their SQL names. The connection check looks for exactly
these objects in the schema charbench logs in to (see sqlbuild.schema_check_sql).

family:
  soe        Order Entry: the SOE schema of Load SOE (schema prefix, run-as user and the SOE checks apply)
  stresstest creates its own table when charbench starts; only the CREATE TABLE privilege is checked
  schema     any other schema, loaded with its Swingbench wizard; its objects are checked by name
status:
  ready        can run on the PDBs of this app
  unsupported  needs a database setup this app does not drive (sharding, True Cache) or is not a workload
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PKG = "com.dom.benchmarking.swingbench.benchmarks."

TPCH_TABLES = ("LINEITEM", "ORDERS", "CUSTOMER", "PART", "PARTSUPP", "SUPPLIER", "NATION", "REGION")
TPCDS_TABLES = ("STORE_SALES", "STORE_RETURNS", "CATALOG_SALES", "CATALOG_RETURNS", "WEB_SALES", "WEB_RETURNS",
                "INVENTORY", "STORE", "CALL_CENTER", "CATALOG_PAGE", "WEB_SITE", "WEB_PAGE", "WAREHOUSE",
                "CUSTOMER", "CUSTOMER_ADDRESS", "CUSTOMER_DEMOGRAPHICS", "DATE_DIM", "HOUSEHOLD_DEMOGRAPHICS",
                "ITEM", "INCOME_BAND", "PROMOTION", "REASON", "SHIP_MODE", "TIME_DIM")


@dataclass(frozen=True)
class WorkloadSpec:
    id: str                         # value of the benchmark parameter
    label: str
    config: str                     # file name in swingbench/configs
    family: str                     # soe | stresstest | schema
    packages: tuple[str, ...]       # class packages of its transactions (tells which XML is which)
    user: str = "SOE"               # schema user the Swingbench wizard creates (the XML's UserName wins)
    objects: tuple[str, ...] = ()   # tables, views, sequences, types and packages it uses
    optional: tuple[str, ...] = ()  # used only in some modes: a warning when missing
    data_table: str = ""            # must have rows (an empty schema means the wizard did not load data)
    setup: str = ""                 # how to create what it needs
    notes: tuple[str, ...] = ()     # shown in the plan as warnings
    status: str = "ready"
    reason: str = ""                # why it is unsupported
    setup_sql: str = field(default="", repr=False)   # SQL this app can show to create the objects

    @property
    def ready(self) -> bool:
        return self.status == "ready"


SOE_SETUP = "Load SOE (oewizard) in this app"

# Stored_Procedure_Stubs.xml calls swingbench.storedprocedureN(min_sleep, max_sleep) and reads back an
# INTEGER_RETURN_ARRAY (DML counts). These stubs only sleep, so the workload measures call overhead.
SP_STUBS_SQL = """CREATE OR REPLACE TYPE integer_return_array IS VARRAY(25) OF INTEGER;
/
CREATE OR REPLACE PACKAGE swingbench AS
  FUNCTION storedprocedure1(min_sleep INTEGER, max_sleep INTEGER) RETURN integer_return_array;
  FUNCTION storedprocedure2(min_sleep INTEGER, max_sleep INTEGER) RETURN integer_return_array;
  FUNCTION storedprocedure3(min_sleep INTEGER, max_sleep INTEGER) RETURN integer_return_array;
  FUNCTION storedprocedure4(min_sleep INTEGER, max_sleep INTEGER) RETURN integer_return_array;
  FUNCTION storedprocedure5(min_sleep INTEGER, max_sleep INTEGER) RETURN integer_return_array;
  FUNCTION storedprocedure6(min_sleep INTEGER, max_sleep INTEGER) RETURN integer_return_array;
END swingbench;
/
CREATE OR REPLACE PACKAGE BODY swingbench AS
  FUNCTION stub(min_sleep INTEGER, max_sleep INTEGER) RETURN integer_return_array IS
  BEGIN
    IF max_sleep > 0 THEN
      DBMS_SESSION.SLEEP(DBMS_RANDOM.VALUE(min_sleep, GREATEST(min_sleep, max_sleep)) / 1000);
    END IF;
    RETURN integer_return_array(0, 0, 0, 0, 0, 0, 0);
  END stub;
  FUNCTION storedprocedure1(min_sleep INTEGER, max_sleep INTEGER) RETURN integer_return_array IS
  BEGIN RETURN stub(min_sleep, max_sleep); END;
  FUNCTION storedprocedure2(min_sleep INTEGER, max_sleep INTEGER) RETURN integer_return_array IS
  BEGIN RETURN stub(min_sleep, max_sleep); END;
  FUNCTION storedprocedure3(min_sleep INTEGER, max_sleep INTEGER) RETURN integer_return_array IS
  BEGIN RETURN stub(min_sleep, max_sleep); END;
  FUNCTION storedprocedure4(min_sleep INTEGER, max_sleep INTEGER) RETURN integer_return_array IS
  BEGIN RETURN stub(min_sleep, max_sleep); END;
  FUNCTION storedprocedure5(min_sleep INTEGER, max_sleep INTEGER) RETURN integer_return_array IS
  BEGIN RETURN stub(min_sleep, max_sleep); END;
  FUNCTION storedprocedure6(min_sleep INTEGER, max_sleep INTEGER) RETURN integer_return_array IS
  BEGIN RETURN stub(min_sleep, max_sleep); END;
END swingbench;
/
"""

CATALOG: tuple[WorkloadSpec, ...] = (
    # "soe" runs the profile's Order Entry config (SOE_Server_Side_V2.xml by default, or any SOE XML set there).
    WorkloadSpec("soe", "Order Entry (SOE)", "SOE_Server_Side_V2.xml", "soe",
                 ("orderentryplsql", "orderentryjdbc", "orderentryjdbcac"), setup=SOE_SETUP),
    WorkloadSpec("soe_v1", "Order Entry, PL/SQL V1", "SOE_Server_Side_V1.xml", "soe", ("orderentryplsql",),
                 setup=SOE_SETUP),
    WorkloadSpec("soe_client", "Order Entry, JDBC (client side SQL)", "SOE_Client_Side.xml", "soe",
                 ("orderentryjdbc",), setup=SOE_SETUP),
    WorkloadSpec("soe_client_ac", "Order Entry, JDBC with Application Continuity", "SOE_Client_Side_AC.xml", "soe",
                 ("orderentryjdbcac",), setup=SOE_SETUP,
                 notes=("Application Continuity only replays transactions when the PDB service has "
                        "failover_type TRANSACTION (or AUTO) and commit_outcome TRUE; otherwise it runs like the "
                        "JDBC client-side workload",)),
    WorkloadSpec("stresstest", "Stress Test", "Stress_Test.xml", "stresstest", ("stresstest",),
                 objects=(), setup="Nothing: charbench drops and recreates stressTestTable at every start"),
    WorkloadSpec("saleshistory", "Sales History (SH, analytic queries)", "Sales_History.xml", "schema",
                 ("saleshistory",), user="SH",
                 objects=("SALES", "TIMES", "PRODUCTS", "CUSTOMERS", "CHANNELS", "COUNTRIES"),
                 data_table="SALES", setup="shwizard (creates and loads the SH schema)"),
    WorkloadSpec("tpch_like", "TPC-H like queries", "TPCH_Like_Workload.xml", "schema", ("statementrunner",),
                 user="TPCH", objects=TPCH_TABLES, data_table="LINEITEM",
                 setup="tpchwizard (creates and loads the TPC-H schema); the queries are in tpch_queries.xml",
                 notes=("The queries are read from tpch_queries.xml (STATEMENTS_CONFIG_FILE in the XML), "
                        "relative to swingbench/bin",)),
    WorkloadSpec("tpch_tx", "TPC-H transactions", "TPCH_Transactions.xml", "schema", ("tpchtransactions",),
                 user="TPCH", objects=("CUSTOMER", "ORDERS", "CUSTOMER_SEQ", "ORDERS_SEQ"), data_table="ORDERS",
                 setup="tpchwizard (creates and loads the TPC-H schema)"),
    WorkloadSpec("tpcds_like", "TPC-DS like queries", "TPCDS_Like_Workload.xml", "schema", ("statementrunner",),
                 user="TPCDS", objects=TPCDS_TABLES, data_table="STORE_SALES",
                 setup="tpcdswizard (creates and loads the TPC-DS schema); the queries are in tpcds_statements.xml",
                 notes=("The queries are read from tpcds_statements.xml (STATEMENTS_CONFIG_FILE in the XML), "
                        "relative to swingbench/bin",)),
    WorkloadSpec("tpcds_tx", "TPC-DS transactions", "TPCDS_Transactions.xml", "schema", ("tpcdstransactions",),
                 user="TPCDS",
                 objects=("PKG_TPCDS_TRANSACTIONS", "STORE_SALES", "STORE_RETURNS", "CATALOG_SALES",
                          "CATALOG_RETURNS", "WEB_SALES", "WEB_RETURNS", "INVENTORY"),
                 data_table="STORE_SALES",
                 setup="tpcdswizard (creates the TPC-DS schema and package PKG_TPCDS_TRANSACTIONS)"),
    WorkloadSpec("tpcc", "TPC-C like transactions", "TPCC_Transactions.xml", "schema", ("tpcctransactions",),
                 user="TPCC",
                 objects=("WAREHOUSE", "DISTRICT", "CUSTOMER", "HISTORY", "NEW_ORDER", "ORDERS", "ORDER_LINE",
                          "ITEM", "STOCK"),
                 data_table="WAREHOUSE", setup="the Swingbench TPC-C wizard in swingbench/bin"),
    WorkloadSpec("json", "JSON (SODA passenger documents)", "JSON_Workload.xml", "schema", ("JSON",),
                 user="SOE", objects=("PASSENGERCOLLECTION", "PASSENGER_METADATA"),
                 data_table="PASSENGERCOLLECTION", setup="jsonwizard (creates the SODA collection PASSENGERCOLLECTION)",
                 notes=("The user needs the SODA_APP role",)),
    WorkloadSpec("json_social", "JSON Social Network", "JSON_Social_Network_Workload.xml", "schema",
                 ("jsonsocialnetwork",), user="SN",
                 objects=("ARTICLES", "PEOPLE", "PEOPLE_ARTICLES_ASSOCIATION", "ARTICLES_METADATA"),
                 optional=("ARTICLES_DV",), data_table="ARTICLES",
                 setup="the Swingbench JSON social network wizard in swingbench/bin (23ai for the duality view)"),
    WorkloadSpec("moviestream", "MovieStream", "MovieStream.xml", "schema", ("moviestream",), user="MOVIESTREAM",
                 objects=("MOVIE", "MOVIE_METADATA", "CUSTOMER_CONTACT", "CUSTOMER_DEVICE",
                          "CUSTOMER_PAYMENT_INFORMATION", "CUSTOMER_REVIEW", "CUSTOMER_SALES_TRANSACTION",
                          "CUSTOMER_FRIENDS_AND_FAMILY", "CUST_CONTACT_SEQ", "CUST_DEVICE_SEQ",
                          "CUST_PAYMENT_INFO_SEQ", "CUST_REVIEW_SEQ", "CUST_SALES_TX_SEQ"),
                 data_table="MOVIE", setup="the Swingbench MovieStream wizard in swingbench/bin (also creates the "
                                           "Oracle Text indexes the searches use)"),
    WorkloadSpec("callingcircle", "Calling Circle", "Calling_Circle.xml", "schema", ("CallingCircle",), user="CC",
                 objects=("CCAPPPKG",), setup="ccwizard (creates the CC schema and its input data files)",
                 notes=("Calling Circle reads input files that ccwizard generates on this host and each run uses "
                        "them up: generate them again with ccwizard before every run",)),
    WorkloadSpec("sp_stubs", "Stored procedure stubs", "Stored_Procedure_Stubs.xml", "schema",
                 ("storedprocedures",), user="SOE", objects=("SWINGBENCH", "INTEGER_RETURN_ARRAY"),
                 setup="package SWINGBENCH and type INTEGER_RETURN_ARRAY in the schema (SQL below)",
                 notes=("The stubs only sleep between min and max think time: the workload measures call "
                        "overhead, not SQL",),
                 setup_sql=SP_STUBS_SQL),
    WorkloadSpec("soe_truecache", "Order Entry, True Cache", "SOE_Client_Side_TrueCache.xml", "soe",
                 ("orderentrytruecache",), status="unsupported",
                 reason="needs an Oracle True Cache instance in front of the database"),
    WorkloadSpec("soe_sharded_jdbc", "Order Entry, sharded JDBC", "SOE_Client_JDBC_Sharded.xml", "soe",
                 ("shardedjdbctransactions",), status="unsupported",
                 reason="needs an Oracle Sharding catalog and shard directors (GSM), not PDBs"),
    WorkloadSpec("soe_sharded_plsql", "Order Entry, sharded PL/SQL", "SOE_Client_PLSQL_Sharded.xml", "soe",
                 ("shardedplsqltransactions",), status="unsupported",
                 reason="needs an Oracle Sharding catalog and shard directors (GSM), not PDBs"),
    WorkloadSpec("sqlbuilder", "SQL Builder template", "SqlBuilder_Template.xml", "schema", (),
                 status="unsupported", reason="a template to write your own workload, not a workload"),
)

BY_ID: dict[str, WorkloadSpec] = {w.id: w for w in CATALOG}
READY_IDS: tuple[str, ...] = tuple(w.id for w in CATALOG if w.ready)
LABELS: dict[str, str] = {w.id: w.label for w in CATALOG}


def spec(benchmark: str | None) -> WorkloadSpec:
    return BY_ID.get(benchmark or "soe", BY_ID["soe"])


def family(benchmark: str | None) -> str:
    return spec(benchmark).family


def label(benchmark: str | None) -> str:
    return LABELS.get(benchmark or "soe", benchmark or "soe")


def package_of(class_name: str) -> str:
    """'orderentryplsql' for com.dom.benchmarking.swingbench.benchmarks.orderentryplsql.NewOrderProcess,
    'CallingCircle' for com.mike.CallingCircle.X."""
    if PKG in class_name:
        return class_name.split(PKG, 1)[1].split(".", 1)[0]
    parts = class_name.split(".")
    return parts[-2] if len(parts) >= 2 else ""


def match_packages(packages: set[str]) -> list[WorkloadSpec]:
    """Workloads whose transactions come from these class packages."""
    return [w for w in CATALOG if w.packages and packages and packages <= set(w.packages)]


def config_path(benchmark: str, profile: dict[str, Any]) -> str:
    """Config XML for a workload: the profile's own field for SOE V2 and the Stress Test, else the file of the
    catalog in the directory of the profile's Order Entry config (swingbench/configs)."""
    if benchmark == "soe":
        return str(profile.get("config_xml", ""))
    if benchmark == "stresstest" and profile.get("stress_config_xml"):
        return str(profile["stress_config_xml"])
    base = Path(str(profile.get("config_xml") or "/home/oracle/swingbench/configs/x.xml")).parent
    return str(base / spec(benchmark).config)


def public(w: WorkloadSpec) -> dict[str, Any]:
    return {"id": w.id, "label": w.label, "config": w.config, "family": w.family, "user": w.user,
            "objects": list(w.objects), "optional": list(w.optional), "data_table": w.data_table,
            "setup": w.setup, "notes": list(w.notes), "status": w.status, "reason": w.reason,
            "setup_sql": w.setup_sql or None}
