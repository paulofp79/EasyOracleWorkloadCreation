# Operations guide

For installation see [`INSTALL.md`](INSTALL.md). Commands below assume the app lives in
`~oracle/pdb-orchestrator` and runs as `oracle` under systemd.

## Service

| Task | Command |
|---|---|
| Status | `systemctl status pdb-orchestrator` |
| Follow the log | `journalctl -u pdb-orchestrator -f` |
| Start / stop / restart | `systemctl start\|stop\|restart pdb-orchestrator` |
| Change settings | edit `/etc/pdb-orchestrator/orchestrator.env`, then restart |
| Compare settings with a fresh template | `scripts/install-service.sh --dry-run` |
| Remove the service | `systemctl disable --now pdb-orchestrator && rm /etc/systemd/system/pdb-orchestrator.service && systemctl daemon-reload` |

**Stopping or restarting stops a run in progress**: the app sends TERM to every sqlplus / oewizard /
charbench process group of the active run, KILL after 2 s, and marks the run *cancelled*. Restart only
when the dashboard shows no active run. If the app crashes, systemd restarts it after 5 s and the run
it was executing is marked *interrupted*; under systemd the remaining processes of the crashed service
are stopped with it. If the app was killed outside systemd, the run page lists processes that are still
alive and offers **Kill leftovers**.

### Start and stop script

`scripts/appctl.sh` does the same with one command, with or without systemd:

```bash
scripts/appctl.sh status      # running?, URL, health, runs in progress (exit 3 = not running)
scripts/appctl.sh start       # waits until /api/health answers; shows the log if it does not come up
scripts/appctl.sh stop        # refused while a run is in progress (exit 3); --force stops it anyway
scripts/appctl.sh restart     # same check as stop
scripts/appctl.sh logs        # follow the log
```

* With the systemd unit installed it calls `systemctl` (through `sudo` when not root). Without it
  (`--mode process`, or no unit), it starts `python -m app` in the background as the current user
  (never as root), with `app.pid` and `app.log` next to the database (default `~/.pdb-orchestrator/`).
  Settings are read from `/etc/pdb-orchestrator/orchestrator.env` when readable, or from
  `--env-file FILE` (same `KEY=VALUE` format), on top of the current environment.
* Stop sends TERM to the app, which stops a run's processes itself; after `--timeout` seconds
  (default 30) the whole process group is killed, as systemd does.

## Settings (environment)

| Variable | Default | Meaning |
|---|---|---|
| `ORCH_HOST` / `ORCH_PORT` | `127.0.0.1` / `8080` | bind address; a non-loopback address turns on login and HTTPS |
| `ORCH_MAX_RUNS` | `10` | runs active at the same time (1–100); 1 = the old one-run-at-a-time behaviour |
| `ORCH_TLS` | `auto` | `on`, or `off` behind a reverse proxy that terminates HTTPS |
| `ORCH_TLS_CERT` / `ORCH_TLS_KEY` | self-signed in `~/.pdb-orchestrator/tls/` | your certificate and key (PEM) |
| `ORCH_AUTH` | off on localhost | `on` requires login on localhost too |
| `ORCH_DB` | `~/.pdb-orchestrator/orchestrator.db` | SQLite database |
| `PATH`, `LD_LIBRARY_PATH`, `ORACLE_HOME`, `ORACLE_SID` | from the login shell | sqlplus and (local layout) the CDB |

Per-run settings (prefix, SCAN, paths, defaults) live in **Profiles** in the UI.

## Logins (direct access)

**Users** tab (admins only): add a login, reset a password, make a user admin or operator, delete a login.

| Role | Can do |
|---|---|
| Admin | everything, including managing users |
| Operator | everything else: create and drop PDBs, load and increase SOE, check, run workloads, profiles |

Rules: nobody can delete their own login, and the last admin can be neither deleted nor made an operator.
Deleting a user, resetting their password or changing their role signs them out at once. Every user can
change their own password with **Change password** in the top bar; their other sessions are signed out.

On the server, as the service user (same database), the CLI does the same and is the way back in if no
admin can sign in:

```bash
cd ~/pdb-orchestrator/backend
../venv/bin/python -m app set-password --user <name> [--role admin|operator]   # create, or change a password/role
../venv/bin/python -m app users                                                 # list with roles
../venv/bin/python -m app delete-user <name>                                    # remove (never the last admin)
```

A new login is an operator unless it is the first login or is named `admin`. When upgrading from a
version without roles, `admin` becomes an admin (or, without one, the oldest login) and the others operators.

Passwords: at least 10 characters, stored as scrypt hashes. Sessions end after 8 h idle, 24 h at most,
and on restart. Five wrong passwords from one address lock it out for 60 s. The **Audit log** page lists
logins, failed logins, starts, stops, drops, Kill leftovers, profile and password changes, and user
changes (created, deleted, role changed).

## Data and backups

| What | Where | Back up? |
|---|---|---|
| Profiles, logins, run history, SOE-loaded markers, audit log | `~/.pdb-orchestrator/orchestrator.db` (+ `-wal`) | yes |
| Run artifacts (logs, TSVs, `*-results.xml`) | `<log dir>/run-<id>/`, newest at `<log dir>/latest` | as needed |
| HTTPS certificate | `~/.pdb-orchestrator/tls/` | optional (regenerated if missing) |

Consistent backup of the database while the app runs:

```bash
~/pdb-orchestrator/venv/bin/python -c "import sqlite3,sys; s=sqlite3.connect(sys.argv[1]); d=sqlite3.connect(sys.argv[2]); s.backup(d)" \
  ~/.pdb-orchestrator/orchestrator.db /backup/orchestrator-$(date +%F).db
```

(`sqlite3 <db> ".backup '<file>'"` does the same if the sqlite CLI is installed; or stop the service and
copy the file). Secrets are never stored, so the backup holds none.

**Disk**: a workload run writes one charbench log and one results file per PDB; logs grow with the
runtime. Remove old run directories you no longer need (the run history keeps its entries; downloads of
removed runs then report "the run directory no longer exists"):

```bash
find /home/oracle/charbench-logs -maxdepth 1 -name 'run-*' -mtime +30 -exec rm -rf {} +
```

## Upgrading

```bash
cd ~/pdb-orchestrator && git pull && scripts/install.sh
sudo systemctl restart pdb-orchestrator
```

Offline: unpack the new bundle over the directory and run `scripts/install.sh --offline`. The database
schema is migrated on start; a newer database refuses to open with an older program.

## Several SOE schemas in one PDB

Load SOE → **Schema prefix** `BATCH1` creates and loads user `BATCH1_SOE` next to `SOE` (empty = `SOE`).
"Own tablespace for this schema" (default on) uses `BATCH1_SOETBS`; untick it to share `SOETBS`. Use the
same prefix on Check connections and Run workload to drive that schema. The PDBs page lists the schemas
loaded in each PDB.

## Schema sizes on the PDBs page

The **SOE size (GB)** column is the sum of `bytes` in `CDB_SEGMENTS` for every `SOE` and `<PREFIX>_SOE`
schema in the PDB (also schemas this tool did not load); the tooltip shows each schema. It is one query from
the root, run when the page opens and again on **Refresh** (not on auto-refresh). `CDB_SEGMENTS` only sees
PDBs open on the instance the query runs on: a PDB that is mounted, or open only on another RAC instance,
shows `n/a`. `—` means the PDB is open and has no SOE schema.

## Stress Test workload

Run workload and Check connections have a **Benchmark** choice: *Order Entry (SOE)* (default) or
*Stress Test* (Swingbench's `Stress_Test.xml`, classes `benchmarks.stresstest.*`).

* The Stress Test does not use the SOE data. When each charbench starts, it **drops and recreates
  `stressTestTable`** (and index `stbtidx`) in the login schema, then runs inserts, selects, updates
  and deletes on it. Any PDB where the schema user exists can run it; loading SOE data isn't needed.
  The table is emptied at every run.
* The connection check logs in and checks that the user may create tables (`session_privs`), instead
  of looking for the four SOE tables. Load SOE grants DBA, so a user it created passes.
* Choosing the benchmark fills **Config XML** and **Disabled transactions** from the profile fields
  `stress_config_xml` (default `/home/oracle/swingbench/configs/Stress_Test.xml`) and
  `stress_disable_txns` (default empty). The Stress Test transactions are `I`, `S`, `U` and `D`. The
  SOE names `SQ,WQ,WA` don't exist there.
* The plan reads the chosen XML. It blocks the run when a disabled name isn't in the XML, or when
  the XML doesn't match the chosen benchmark.
* Compare shows the benchmark of each run and warns when two runs used different benchmarks.
* With **Run as user** (e.g. `SOE_APP`), the table is created in that user's schema, so the check
  looks for its CREATE TABLE privilege and skips the SOE table, synonym and customer ID checks.

## Choosing any Swingbench workload

The **Workload** choice on Run workload and Check connections lists every config XML of
`swingbench/configs`. The list, and what each workload needs, is in `backend/app/workloads.py`; the
objects were read from the Swingbench benchmark classes each XML runs. `GET /api/workloads` shows the
list with what this host has: whether the XML exists, its `UserName`, its transaction short names and
the `*wizard` tools found next to charbench.

| Workload (XML) | Schema user (default) | Needs in every PDB | Created by |
| --- | --- | --- | --- |
| Order Entry (`SOE_Server_Side_V2.xml`, `_V1`, `SOE_Client_Side.xml`, `_AC`) | SOE / `<PREFIX>_SOE` | SOE schema (4 core tables checked, customer ID check); V1/V2 also the ORDERENTRY package | Load SOE (oewizard) |
| Stress Test (`Stress_Test.xml`) | SOE | CREATE TABLE privilege | nothing (charbench recreates `stressTestTable`) |
| Sales History (`Sales_History.xml`) | SH | SALES, TIMES, PRODUCTS, CUSTOMERS, CHANNELS, COUNTRIES; SALES has rows | shwizard |
| TPC-H like queries (`TPCH_Like_Workload.xml`) | TPCH | LINEITEM, ORDERS, CUSTOMER, PART, PARTSUPP, SUPPLIER, NATION, REGION | tpchwizard |
| TPC-H transactions (`TPCH_Transactions.xml`) | TPCH | CUSTOMER, ORDERS, sequences CUSTOMER_SEQ, ORDERS_SEQ | tpchwizard |
| TPC-DS like queries (`TPCDS_Like_Workload.xml`) | TPCDS | the 24 TPC-DS tables | tpcdswizard |
| TPC-DS transactions (`TPCDS_Transactions.xml`) | TPCDS | PKG_TPCDS_TRANSACTIONS and the 7 sales/returns/inventory tables | tpcdswizard |
| TPC-C like (`TPCC_Transactions.xml`) | TPCC | WAREHOUSE, DISTRICT, CUSTOMER, HISTORY, NEW_ORDER, ORDERS, ORDER_LINE, ITEM, STOCK | the TPC-C wizard |
| JSON (`JSON_Workload.xml`) | from the XML | SODA collection PASSENGERCOLLECTION, PASSENGER_METADATA (SODA_APP role) | jsonwizard |
| JSON Social Network (`JSON_Social_Network_Workload.xml`) | from the XML | ARTICLES, PEOPLE, PEOPLE_ARTICLES_ASSOCIATION, ARTICLES_METADATA (ARTICLES_DV optional, 23ai) | its wizard |
| MovieStream (`MovieStream.xml`) | from the XML | MOVIE, MOVIE_METADATA, 6 CUSTOMER_* tables, 5 sequences, Oracle Text indexes | its wizard |
| Calling Circle (`Calling_Circle.xml`) | CC | package CCAPPPKG, plus input files ccwizard generates; regenerate them before every run | ccwizard |
| Stored procedure stubs (`Stored_Procedure_Stubs.xml`) | from the XML | package SWINGBENCH, type INTEGER_RETURN_ARRAY (the page shows SQL that creates both) | that SQL |

Not offered: `SOE_Client_Side_TrueCache.xml` (needs a True Cache instance), the two `*_Sharded.xml`
(need an Oracle Sharding catalog and shard directors) and `SqlBuilder_Template.xml` (a template).

* For a workload with its own schema, charbench and the connection check log in as **Schema user**
  (filled from the XML's `UserName`; the password field is that user's). Schema prefix and Run as user
  only apply to Order Entry.
* The connection check logs in to every PDB and looks for each object by name among the user's objects.
  A missing object or a package that does not compile fails the PDB (with the list and the wizard to run);
  an empty data table or a missing optional object is a warning.
* Picking a workload fills **Config XML** with the XML of the same name in the directory of the profile's
  Order Entry config XML, and empties **Disabled transactions** (its hint lists the XML's short names).
  The plan blocks the run when the XML's transaction classes belong to another workload.
* The app does not run the other wizards: load those schemas into the PDBs first (the wizard names in
  the table are the usual ones; the page lists the wizards it finds in `swingbench/bin`).

## Increasing existing SOE schemas

**Increase SOE** runs, for every picked schema in every PDB of the range (or the PDBs selected on the
PDBs page):

    sbutil -u <schema> -p <password> -cs //<scan>:<port>/<pdb service> -soe -parallel <P> -dup <N>

* **Schemas**: tick one or several (the list shows the schemas this tool loaded, always SOE) and/or type
  others, e.g. `BATCH3_SOE`. All picked schemas use the same password.
* **Duplicate (-dup)** and **sbutil parallel (-parallel)** go to sbutil unchanged; profile defaults 2 and 32.
* **Schemas at the same time**: how many sbutil processes run at once (profile default 1). The plan
  shows the resulting sessions on the CDB (processes × -parallel).
* Each schema is first checked (login and core tables, as Check connections does); a schema that does
  not exist fails without running sbutil. sbutil output with `ORA-nnnnn`/`SQLException` counts as a
  failure even when sbutil exits 0.
* `-dup` is not idempotent: every run grows the schema again. **Retry failed** runs only the schemas
  that failed or did not start. A failed sbutil may have duplicated part of the tables; look at its log
  before retrying.
* The SYS password is only needed in remote mode (the pre-flight check that the PDBs are open).
* Each schema's customer IDs are checked before sbutil runs. `sbutil -dup` copies CUSTOMERS with an offset of
  `max(customer_id)`, gaps included, and then widens `ORDERENTRY_METADATA` to the new range. A schema where
  more than 5% of that range has no customer is not increased unless "Allow sparse customer IDs" is ticked:
  reload it instead (see Troubleshooting, ORA-01403).

## Troubleshooting

| Symptom | Meaning / fix |
|---|---|
| Browser: *connection refused* | App listens on 127.0.0.1 only: use the SSH tunnel, or direct access (`ORCH_HOST=0.0.0.0`, firewall port open). |
| `error while attempting to bind ... address already in use` | Another instance (or program) uses the port: `ss -ltnp \| grep :8080`. |
| Service exits: *Login is required ... no login exists yet* | Run `python -m app set-password` as the service user. |
| Environment check: *sqlplus not found in PATH* | Fix `PATH` in the env file (Instant Client or `$ORACLE_HOME/bin`). |
| `ORA-01017` in the SYS password box or a run | Wrong SYS password, or the password file does not allow remote SYSDBA. |
| `ORA-12514` | Wrong service name (CDB root service for SYS; `service suffix` for PDBs). |
| *session is in X, expected CDB$ROOT* | The configured CDB service points at a PDB; use the CDB root service. |
| Load blocked: *not open READ WRITE* | Open the listed PDBs (`ALTER PLUGGABLE DATABASE ... OPEN INSTANCES=ALL`) or adjust the range. |
| Workload blocked by the connection check | Fix the listed PDBs or tick "Skip unreachable PDBs". |
| Many failed transactions, charbench shows `ORA-01403: no data found` once | New Order picked customer IDs that have no row. The connection check warns "SOE customer IDs sparse: N% …" for these PDBs (PDBs page: filter "Last check warned"). Swingbench draws IDs uniformly from `SOE_MIN/MAX_CUSTOMER_ID` in `ORDERENTRY_METADATA`; gaps come from `customer_seq` (`cache 100000`, lost on instance restart, one block per RAC instance) and are copied into that range by Increase SOE. Fixing the metadata does not help when the gaps are inside the range: reload the schema, and run Increase SOE right after the load, before any workload. |
| A tile shows `!` with `ORA-01403` (or `ORA-00001 ... ORDER_PK`) at `SOE.ORDERENTRY` line 534, "1 failed transaction of N, all while the users were logging on" | charbench prints only the first error in full: the exception and its `ORA-06512` stack are several matching lines but one failed transaction (the Errors column counts the rest). In Swingbench 2.7's `SOE.ORDERENTRY`, line 534 is `newOrder`'s handler re-raising (`exception when others then ... raise;`); the next frame, line 441, is the statement that failed: the `INSERT INTO orders`. Its values read `customerArray(1)`, the result of `getCustomerDetails(cust_id)`; when that customer does not exist the array is empty and reading element 1 raises ORA-01403. On a schema whose connection check shows no sparse IDs, the customer ID comes from Swingbench's client: its PL/SQL New Order does not load the customer ID range itself and uses shared fields that start at 0 until Browse Products / Browse Orders fill them, so an order placed while the users log on can ask for customer 0. (`ORA-00001 ... ORDER_PK` on the same INSERT comes from `orders_seq.NEXTVAL + inst_id`: on RAC, two instances can produce the same order ID.) The app reads it from the package source ("Failing statement" in the errors card, `error-source/<PDB>.log`). One failure while the users log on does not affect the results; errors that keep growing after start-up need action. To read the source yourself, query `DBA_SOURCE` with `owner = 'SOE'`: `USER_SOURCE` is empty unless you are connected as SOE. |
| Words like `soe` appear as `********` in logs | The password equals that word; masking errs on the safe side. Use a stronger password. |
| Run *interrupted* after a restart | The app stopped mid-run; logs are kept. Use **Kill leftovers** if processes are still listed. |

## Security notes

* Runs as the Oracle software owner, never root; binds to localhost unless direct access is configured,
  which requires a login and HTTPS (or a TLS proxy).
* Secrets are typed per run (or once per browser session for SYS), kept in memory only, passed to
  sqlplus on stdin and masked in every log and response. A test pushes unique passwords through every
  operation and searches all files, the database and all API responses for them.
* `oewizard` and `charbench` accept passwords only as command-line arguments: they are visible in `ps`
  on the app host while those processes run. Limit who can log in to that host.
* Every value that reaches SQL or a command line is validated server-side; commands are argument lists
  (no shell); there is no endpoint that runs arbitrary SQL.

## Runs at the same time

Several runs can be active at once (up to `ORCH_MAX_RUNS`, default 10). A run is refused, naming the
run that blocks it, only when it would clash on a PDB:

| New run \ active run on the same PDB | Check | Workload (schema S) | Load (schema S) | Create / Drop |
|---|---|---|---|---|
| Check | ok | ok | ok | refused |
| Workload on S | ok | ok | refused | refused |
| Load of S | ok | refused | refused | refused |
| Create / Drop | refused | refused | refused | refused |

Loads or workloads on *different* schemas (e.g. SOE and BATCH1_SOE) of the same PDB may overlap. Every
run keeps its own log directory, live view and Stop button; the dashboard lists all active runs.
