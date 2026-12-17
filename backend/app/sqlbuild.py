"""SQL text sent to sqlplus on stdin. Only whitelisted operations; inputs must be validated first.

Texts that exist in reference/*.sh are reproduced exactly and pinned by golden tests
(tests/test_sqlbuild.py extracts the heredocs from the scripts and compares).
"""
from __future__ import annotations

ENV_CHECK_TOKEN = "ENV_CHECK|"
PDB_TOKEN = "PDB|"
SEG_TOKEN = "SEG|"
SEG_OPEN_TOKEN = "SEGOPEN|"
SOE_CHECK_TOKEN = "SOE_CHECK_OK|"
SOE_IDS_TOKEN = "SOE_IDS|"
SOE_IDS_ERR_TOKEN = "SOE_IDS_ERR|"
SOE_RESOLVE_TOKEN = "SOE_RESOLVE|"
SRC_TOKEN = "SRC|"
SRC_FN_TOKEN = "SRCFN|"
SRC_ERR_TOKEN = "SRC_ERR|"
SRC_INFO_TOKEN = "SRCINFO|"
SB_MISSING_TOKEN = "SB_MISSING|"
SB_INVALID_TOKEN = "SB_INVALID|"
SB_ROWS_TOKEN = "SB_ROWS|"
SRC_LINES_AFTER = 40       # a multi-line INSERT ... VALUES fits
SOE_CORE_TABLES = ("CUSTOMERS", "ORDERS", "ORDER_ITEMS", "PRODUCT_INFORMATION")

_HEADER = """WHENEVER OSERROR EXIT FAILURE
WHENEVER SQLERROR EXIT SQL.SQLCODE
SET DEFINE OFF
SET PAGESIZE 0 FEEDBACK OFF HEADING OFF VERIFY OFF ECHO OFF
SET LINESIZE 400 TRIMSPOOL ON
"""


def env_check_sql() -> str:
    """CDB name, version, instance count, CDB flag, current container, cluster_database."""
    return _HEADER + """
SELECT 'ENV_CHECK|' || d.name || '|' || i.version || '|' ||
       (SELECT COUNT(*) FROM gv$instance) || '|' || d.cdb || '|' ||
       SYS_CONTEXT('USERENV','CON_NAME') || '|' ||
       (SELECT UPPER(value) FROM v$parameter WHERE name = 'cluster_database')
FROM   v$database d, v$instance i;

EXIT
"""


def preflight_sql(prefix: str) -> str:
    """create_swingbench.sh pre-flight: name|con_uid|instances open READ WRITE, by prefix (no IN list)."""
    return f"""WHENEVER OSERROR EXIT FAILURE
WHENEVER SQLERROR EXIT SQL.SQLCODE
SET DEFINE OFF
SET PAGESIZE 0 FEEDBACK OFF HEADING OFF VERIFY OFF ECHO OFF
SET LINESIZE 200 TRIMSPOOL ON

SELECT name || '|' || con_uid || '|' || SUM(CASE WHEN open_mode = 'READ WRITE' THEN 1 ELSE 0 END)
FROM   gv$pdbs
WHERE  name LIKE '{prefix}%'
GROUP  BY name, con_uid
ORDER  BY name;

EXIT
"""


def inventory_sql(prefix: str) -> str:
    """Inventory page: one row per PDB and instance, with the instance name and restricted flag."""
    return _HEADER + f"""
SELECT 'PDB|' || p.name || '|' || p.con_uid || '|' || p.inst_id || '|' || p.open_mode || '|' ||
       i.instance_name || '|' || NVL(p.restricted, 'NO')
FROM   gv$pdbs p
JOIN   gv$instance i ON i.inst_id = p.inst_id
WHERE  p.name LIKE '{prefix}%'
ORDER  BY p.name, p.inst_id;

EXIT
"""


def schema_sizes_sql(prefix: str) -> str:
    """PDBs page: bytes per Swingbench schema (SOE or <PREFIX>_SOE) in every PDB of the prefix, one query from root.

    CDB_SEGMENTS only sees PDBs open on this instance; SEGOPEN lines name them, so a PDB with no SOE schema
    can be told apart from one that was not looked at.
    """
    return _HEADER + f"""
SELECT 'SEGOPEN|' || name
FROM   v$pdbs
WHERE  name LIKE '{prefix}%'
AND    open_mode LIKE 'READ%'
ORDER  BY name;

SELECT 'SEG|' || p.name || '|' || s.owner || '|' || SUM(s.bytes)
FROM   cdb_segments s
JOIN   v$pdbs p ON p.con_id = s.con_id
WHERE  p.name LIKE '{prefix}%'
AND    (s.owner = 'SOE' OR s.owner LIKE '%\\_SOE' ESCAPE '\\')
GROUP  BY p.name, s.owner
ORDER  BY p.name, s.owner;

EXIT
"""


STRESS_CHECK_PRIVS = ("CREATE TABLE", "CREATE ANY TABLE")


def check_sql(soe_password: str, connect: str, user: str = "soe", owner: str = "", benchmark: str = "soe") -> str:
    """run_charbench_all_pdbs.sh check_pdb(): SOE login, container and core-table check.

    owner: schema owner when another user (e.g. SOE_APP) logs in. The core tables are then counted among
    the owner's tables that user can see (ALL_TABLES lists only tables it holds a privilege on), and a
    SOE_RESOLVE| line says whether the names Swingbench uses without a schema prefix (CUSTOMERS, then the
    ORDERENTRY package) resolve for it, through synonyms or a CURRENT_SCHEMA set at logon.

    benchmark="stresstest": the last field counts CREATE TABLE privileges instead of SOE tables, because
    the Stress Test drops and creates its own table (stressTestTable) when charbench starts (owner is
    then ignored: the table goes in the login user's schema)."""
    if benchmark == "stresstest":
        privs = ",".join(f"'{t}'" for t in STRESS_CHECK_PRIVS)
        return f"""WHENEVER SQLERROR EXIT FAILURE
SET DEFINE OFF
SET PAGESIZE 0 FEEDBACK OFF HEADING OFF VERIFY OFF ECHO OFF
SET LINESIZE 300 TRIMSPOOL ON
CONNECT {user}/"{soe_password}"@{connect}
SELECT '{SOE_CHECK_TOKEN}' || SYS_CONTEXT('USERENV','CON_NAME') || '|' || SYS_CONTEXT('USERENV','INSTANCE_NAME') || '|' || (SELECT COUNT(*) FROM session_privs WHERE privilege IN ({privs})) FROM dual;
EXIT
"""
    tables = ",".join(f"'{t}'" for t in SOE_CORE_TABLES)
    if not owner:
        return f"""WHENEVER SQLERROR EXIT FAILURE
SET DEFINE OFF
SET PAGESIZE 0 FEEDBACK OFF HEADING OFF VERIFY OFF ECHO OFF
SET LINESIZE 300 TRIMSPOOL ON
CONNECT {user}/"{soe_password}"@{connect}
SELECT 'SOE_CHECK_OK|' || SYS_CONTEXT('USERENV','CON_NAME') || '|' || SYS_CONTEXT('USERENV','INSTANCE_NAME') || '|' || (SELECT COUNT(*) FROM user_tables WHERE table_name IN ({tables})) FROM dual;
EXIT
"""
    return f"""WHENEVER SQLERROR EXIT FAILURE
SET DEFINE OFF
SET PAGESIZE 0 FEEDBACK OFF HEADING OFF VERIFY OFF ECHO OFF
SET LINESIZE 300 TRIMSPOOL ON
SET SERVEROUTPUT ON SIZE UNLIMITED
CONNECT {user}/"{soe_password}"@{connect}
SELECT 'SOE_CHECK_OK|' || SYS_CONTEXT('USERENV','CON_NAME') || '|' || SYS_CONTEXT('USERENV','INSTANCE_NAME') || '|' || (SELECT COUNT(*) FROM all_tables WHERE owner = '{owner}' AND table_name IN ({tables})) FROM dual;
DECLARE
  n NUMBER;
  s VARCHAR2(128);
  a VARCHAR2(128);
  b VARCHAR2(128);
  l VARCHAR2(128);
  pt NUMBER;
  ob NUMBER;
BEGIN
  BEGIN
    EXECUTE IMMEDIATE 'SELECT COUNT(*) FROM customers WHERE ROWNUM = 1' INTO n;
  EXCEPTION WHEN OTHERS THEN
    DBMS_OUTPUT.PUT_LINE('{SOE_RESOLVE_TOKEN}TABLE|' || SUBSTR(SQLERRM, 1, 150));
    RETURN;
  END;
  BEGIN
    DBMS_UTILITY.NAME_RESOLVE('ORDERENTRY', 1, s, a, b, l, pt, ob);
  EXCEPTION WHEN OTHERS THEN
    DBMS_OUTPUT.PUT_LINE('{SOE_RESOLVE_TOKEN}PACKAGE|' || SUBSTR(SQLERRM, 1, 150));
    RETURN;
  END;
  DBMS_OUTPUT.PUT_LINE('{SOE_RESOLVE_TOKEN}OK|');
END;
/
EXIT
"""


def run_as_setup_sql(user: str, owner: str) -> str:
    """What a DBA runs in each PDB (as SYSDBA) so that user can run the Swingbench workload on owner's schema.
    Shown on the Run workload plan; the app never runs it."""
    return f"""-- In each PDB, as SYSDBA. {user} must exist (CREATE USER {user} IDENTIFIED BY "..."; GRANT CREATE SESSION TO {user};)
BEGIN
  FOR t IN (SELECT table_name FROM dba_tables WHERE owner = '{owner}') LOOP
    EXECUTE IMMEDIATE 'GRANT SELECT, INSERT, UPDATE, DELETE ON {owner}."' || t.table_name || '" TO {user}';
  END LOOP;
  FOR s IN (SELECT sequence_name FROM dba_sequences WHERE sequence_owner = '{owner}') LOOP
    EXECUTE IMMEDIATE 'GRANT SELECT ON {owner}."' || s.sequence_name || '" TO {user}';
  END LOOP;
  FOR p IN (SELECT object_name FROM dba_objects WHERE owner = '{owner}' AND object_type = 'PACKAGE') LOOP
    EXECUTE IMMEDIATE 'GRANT EXECUTE ON {owner}."' || p.object_name || '" TO {user}';
  END LOOP;
END;
/
-- Swingbench names tables and the ORDERENTRY package without a schema: resolve them to {owner} at logon.
CREATE OR REPLACE TRIGGER {user}.set_{owner.lower()}_schema AFTER LOGON ON {user}.SCHEMA
BEGIN
  EXECUTE IMMEDIATE 'ALTER SESSION SET CURRENT_SCHEMA = {owner}';
END;
/
"""


def schema_check_sql(password: str, connect: str, user: str, objects: tuple[str, ...] | list[str],
                     data_table: str = "") -> str:
    """Connection check for a workload that is not Order Entry (workloads.CATALOG, family 'schema').

    Logs in as the workload's schema user and looks for every object its transactions use, by name, among the
    user's own objects (tables, views, sequences, types, packages, synonyms):
      SOE_CHECK_OK|<container>|<instance>|<objects found>
      SB_MISSING|<name>        one line per object that does not exist
      SB_INVALID|<name> <type> one line per package or type that does not compile
      SB_ROWS|<0 or 1>         whether data_table has a row (ERR text when it cannot be read)
    Object names come from the catalog (upper-case identifiers), never from user input."""
    names = [o.upper() for o in objects]
    in_list = ",".join(f"'{n}'" for n in names) or "NULL"
    wanted = " UNION ALL ".join(f"SELECT '{n}' n FROM dual" for n in names) or "SELECT NULL n FROM dual WHERE 1 = 0"
    rows = ""
    if data_table:
        rows = f"""SET SERVEROUTPUT ON SIZE UNLIMITED
DECLARE
  n NUMBER;
BEGIN
  EXECUTE IMMEDIATE 'SELECT COUNT(*) FROM {data_table.upper()} WHERE ROWNUM = 1' INTO n;
  DBMS_OUTPUT.PUT_LINE('{SB_ROWS_TOKEN}' || n);
EXCEPTION WHEN OTHERS THEN
  DBMS_OUTPUT.PUT_LINE('{SB_ROWS_TOKEN}ERR ' || SUBSTR(SQLERRM, 1, 150));
END;
/
"""
    return f"""WHENEVER SQLERROR EXIT FAILURE
SET DEFINE OFF
SET PAGESIZE 0 FEEDBACK OFF HEADING OFF VERIFY OFF ECHO OFF
SET LINESIZE 300 TRIMSPOOL ON
CONNECT {user}/"{password}"@{connect}
SELECT '{SOE_CHECK_TOKEN}' || SYS_CONTEXT('USERENV','CON_NAME') || '|' || SYS_CONTEXT('USERENV','INSTANCE_NAME') || '|' || (SELECT COUNT(DISTINCT object_name) FROM user_objects WHERE object_name IN ({in_list}) AND object_type IN ('TABLE','VIEW','SEQUENCE','TYPE','PACKAGE','SYNONYM','MATERIALIZED VIEW')) FROM dual;
SELECT '{SB_MISSING_TOKEN}' || w.n FROM ({wanted}) w WHERE w.n NOT IN (SELECT object_name FROM user_objects WHERE object_type IN ('TABLE','VIEW','SEQUENCE','TYPE','PACKAGE','SYNONYM','MATERIALIZED VIEW'));
SELECT '{SB_INVALID_TOKEN}' || object_name || ' ' || object_type FROM user_objects WHERE object_name IN ({in_list}) AND object_type IN ('PACKAGE','PACKAGE BODY','TYPE','VIEW') AND status <> 'VALID';
{rows}EXIT
"""


def soe_ids_sql(soe_password: str, connect: str, user: str = "soe") -> str:
    """Customer ID range the SOE workload draws from, and how many customers really exist in it.

    Swingbench's New Order transaction picks a random customer ID between SOE_MIN_CUSTOMER_ID and
    SOE_MAX_CUSTOMER_ID of ORDERENTRY_METADATA (or min/max(customer_id) when that table does not
    exist) and fails with ORA-01403 when that ID has no CUSTOMERS row. Never raises: any error is
    reported on a SOE_IDS_ERR| line so the caller can treat it as a warning."""
    return f"""WHENEVER SQLERROR EXIT FAILURE
SET DEFINE OFF
SET PAGESIZE 0 FEEDBACK OFF HEADING OFF VERIFY OFF ECHO OFF
SET LINESIZE 300 TRIMSPOOL ON
SET SERVEROUTPUT ON SIZE UNLIMITED
CONNECT {user}/"{soe_password}"@{connect}
DECLARE
  lo NUMBER;
  hi NUMBER;
  found NUMBER;
  src VARCHAR2(5) := 'META';
BEGIN
  BEGIN
    EXECUTE IMMEDIATE q'[SELECT MAX(CASE WHEN metadata_key = 'SOE_MIN_CUSTOMER_ID' THEN TO_NUMBER(metadata_value) END), MAX(CASE WHEN metadata_key = 'SOE_MAX_CUSTOMER_ID' THEN TO_NUMBER(metadata_value) END) FROM orderentry_metadata]' INTO lo, hi;
  EXCEPTION WHEN OTHERS THEN
    lo := NULL;
    hi := NULL;
  END;
  IF lo IS NULL OR hi IS NULL THEN
    src := 'TABLE';
    SELECT MIN(customer_id), MAX(customer_id) INTO lo, hi FROM customers;
  END IF;
  SELECT COUNT(*) INTO found FROM customers WHERE customer_id BETWEEN lo AND hi;
  DBMS_OUTPUT.PUT_LINE('{SOE_IDS_TOKEN}' || src || '|' || lo || '|' || hi || '|' || found);
EXCEPTION WHEN OTHERS THEN
  DBMS_OUTPUT.PUT_LINE('{SOE_IDS_ERR_TOKEN}' || SUBSTR(SQLERRM, 1, 150));
END;
/
EXIT
"""


def plsql_source_sql(soe_password: str, connect: str, user: str, owner: str, name: str, lines: list[int]) -> str:
    """Source around each ORA-06512 frame of one PL/SQL package body, and the subprogram of each frame.

    owner/name come from an ORA-06512 line of a charbench log and must match [A-Z0-9_$#]+ (the caller
    checks; logscan.STACK_LINE only accepts those characters). lines: the frames' line numbers, innermost
    first. Prints SRCINFO|max line|Y or N first: the size of the package body visible to this user (0:
    none) and whether it is wrapped (obfuscated, so its line numbers point into encoded text). Then
    SRC|line|text for SRC_LINES_AFTER lines from each frame on (the first frame is often a bare RAISE
    in an exception handler; the statement that failed is at a later frame), and SRCFN|line|text with
    the nearest FUNCTION/PROCEDURE header at or above each frame. Never raises: errors come back on a
    SRC_ERR| line."""
    ranges = " OR ".join(f"line BETWEEN {ln} AND {ln + SRC_LINES_AFTER}" for ln in lines)
    fn_rows = "\n".join(
        f"""  SELECT MAX(line) INTO fl FROM all_source WHERE owner = '{owner}' AND name = '{name}' AND type = 'PACKAGE BODY'
    AND line <= {ln} AND REGEXP_LIKE(text, '^\\s*(FUNCTION|PROCEDURE)\\s', 'i');
  IF fl IS NOT NULL THEN
    SELECT text INTO t FROM all_source WHERE owner = '{owner}' AND name = '{name}' AND type = 'PACKAGE BODY' AND line = fl;
    DBMS_OUTPUT.PUT_LINE('{SRC_FN_TOKEN}{ln}|' || REPLACE(REPLACE(t, CHR(10)), CHR(13)));
  END IF;""" for ln in lines)
    return f"""WHENEVER SQLERROR EXIT FAILURE
SET DEFINE OFF
SET PAGESIZE 0 FEEDBACK OFF HEADING OFF VERIFY OFF ECHO OFF
SET LINESIZE 1000 TRIMSPOOL ON
SET SERVEROUTPUT ON SIZE UNLIMITED
CONNECT {user}/"{soe_password}"@{connect}
DECLARE
  fl NUMBER;
  t  VARCHAR2(4000);
  ml NUMBER;
  w  VARCHAR2(1);
BEGIN
  SELECT NVL(MAX(line), 0),
         NVL(MAX(CASE WHEN line = 1 AND REGEXP_LIKE(text, '^\\s*package\\s+body\\s+\\S+\\s+wrapped', 'i') THEN 'Y' END), 'N')
  INTO ml, w FROM all_source WHERE owner = '{owner}' AND name = '{name}' AND type = 'PACKAGE BODY';
  DBMS_OUTPUT.PUT_LINE('{SRC_INFO_TOKEN}' || ml || '|' || w);
  FOR r IN (SELECT line, text FROM all_source WHERE owner = '{owner}' AND name = '{name}' AND type = 'PACKAGE BODY'
            AND ({ranges}) ORDER BY line) LOOP
    DBMS_OUTPUT.PUT_LINE('{SRC_TOKEN}' || r.line || '|' || REPLACE(REPLACE(r.text, CHR(10)), CHR(13)));
  END LOOP;
{fn_rows}
EXCEPTION WHEN OTHERS THEN
  DBMS_OUTPUT.PUT_LINE('{SRC_ERR_TOKEN}' || SUBSTR(SQLERRM, 1, 150));
END;
/
EXIT
"""


def create_pdb_sql(pdb: str, admin_password: str, rac: bool, wallet_password: str | None) -> str:
    """create_pdbs.sh per-PDB block. wallet_password=None means 'Use TDE wallet' is off: no TDE statements."""
    if rac:
        open_sql = f"ALTER PLUGGABLE DATABASE {pdb} OPEN INSTANCES=ALL;"
        save_sql = ""
    else:
        open_sql = f"ALTER PLUGGABLE DATABASE {pdb} OPEN;"
        save_sql = f"ALTER PLUGGABLE DATABASE {pdb} SAVE STATE;"
    if wallet_password is not None:
        tde_sql = (f"ALTER SESSION SET CONTAINER = {pdb};\n\n"
                   "ADMINISTER KEY MANAGEMENT SET KEY\n"
                   "  FORCE KEYSTORE\n"
                   f'  IDENTIFIED BY "{wallet_password}"\n'
                   "  WITH BACKUP\n"
                   "  CONTAINER = CURRENT;")
    else:
        tde_sql = ""
    return f"""WHENEVER OSERROR EXIT FAILURE
WHENEVER SQLERROR EXIT SQL.SQLCODE
SET DEFINE OFF

CREATE PLUGGABLE DATABASE {pdb}
  ADMIN USER pdbadmin IDENTIFIED BY "{admin_password}";

{open_sql}
{save_sql}

ALTER SYSTEM REGISTER;

{tde_sql}

EXIT
"""


def drop_pdb_block(pdb: str, rac: bool, include_datafiles: bool = True) -> str:
    """create_pdbs.sh drop block: close the PDB where it is open, then drop it including (or keeping) datafiles."""
    files = "INCLUDING DATAFILES" if include_datafiles else "KEEP DATAFILES"
    close = f"ALTER PLUGGABLE DATABASE {pdb} CLOSE IMMEDIATE INSTANCES=ALL" if rac else \
        f"ALTER PLUGGABLE DATABASE {pdb} CLOSE IMMEDIATE"
    return f"""DECLARE
  l_open_instances PLS_INTEGER;
BEGIN
  SELECT COUNT(*)
  INTO   l_open_instances
  FROM   gv$pdbs
  WHERE  name = '{pdb}'
  AND    open_mode <> 'MOUNTED';

  IF l_open_instances > 0 THEN
    EXECUTE IMMEDIATE
      '{close}';
  END IF;
END;
/

DROP PLUGGABLE DATABASE {pdb} {files};

"""


def drop_pdb_sql(pdb: str, rac: bool, include_datafiles: bool = True) -> str:
    """One PDB per sqlplus session (the script batches them in one file; same statements)."""
    return "WHENEVER OSERROR EXIT FAILURE\nWHENEVER SQLERROR EXIT SQL.SQLCODE\n" + drop_pdb_block(pdb, rac, include_datafiles) + "EXIT\n"


def soe_setup_sql(pdb: str, soe_password: str, user: str = "soe") -> str:
    """create_swingbench.sh step 1: create the schema user if missing, or reset its password."""
    return f"""WHENEVER OSERROR EXIT FAILURE
WHENEVER SQLERROR EXIT SQL.SQLCODE
SET DEFINE OFF
SET ECHO OFF
ALTER SESSION SET CONTAINER = {pdb};
GRANT DBA TO {user} IDENTIFIED BY "{soe_password}";
EXIT SUCCESS
"""
