# Easy Oracle Workload Creation

Web application for Oracle DBAs to create numbered PDBs, load the Swingbench SOE schema into them,
check SOE connections and run one `charbench` workload per PDB at the same time: everything
`reference/*.sh` does, from a browser, with live monitoring, history and safety rails.

**Status: v1 complete (milestones M0–M6).**

| Document | Contents |
|---|---|
| [`docs/INSTALL.md`](docs/INSTALL.md) | installing on Oracle Linux 8/9 (online or offline bundle), service, direct HTTPS access |
| [`docs/OPERATIONS.md`](docs/OPERATIONS.md) | service, logins, backups, disk, upgrades, troubleshooting, security notes |
| [`docs/IT-ARCHITECTURE.md`](docs/IT-ARCHITECTURE.md) | IT architecture with diagrams: context, deployment, network, components, data, runtime, security, resilience |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | design decisions, process management, parity notes with the scripts |
| [`docs/PROJECT_CONTEXT.md`](docs/PROJECT_CONTEXT.md) | original requirements |

## What it does

* **PDBs**: inventory from `gv$pdbs` (open mode per instance, last connection check, SOE loaded,
  size in GB of the `SOE` / `<PREFIX>_SOE` schemas from `CDB_SEGMENTS`), filters, range selection and bulk actions.
* **Create / drop PDBs**: TDE wallet toggle, drop-recreate / skip / abort for existing PDBs, every drop
  confirmed by typing `DELETE` against the exact list. Dropping selected PDBs from the PDBs page has an
  "Include datafiles" checkbox (off by default: `KEEP DATAFILES`, which Oracle allows only for unplugged
  PDBs, ORA-65179 otherwise; on: `INCLUDING DATAFILES`).
* **Load SOE**: pre-flight, parallel loads with a limit, resume keyed by `con_uid`, keep-going, force,
  retry failed, import of `create_swingbench.sh` markers.
* **Increase SOE**: grow existing schemas with `sbutil -soe -dup N -parallel P`, one schema or many
  (SOE, BATCH1_SOE, …) across a PDB range or selection, several sbutil processes at a time.
* **Check connections** and **Run workload**: parallel SOE login check, then one charbench per PDB,
  live 250-tile grid with per-PDB logs, Stop all, log scan for ORA-/TNS-/exception text.
  Workload: any Swingbench config XML (Order Entry variants, Stress Test, Sales History, TPC-H, TPC-DS,
  TPC-C, JSON, MovieStream, Calling Circle, stored procedure stubs). The check verifies, in every PDB, the
  tables, sequences and packages that workload needs; see
  [`docs/OPERATIONS.md`](docs/OPERATIONS.md#choosing-any-swingbench-workload).
* **Run as another user**: Run workload can log in as a separate database user (e.g. `SOE_APP`) that has
  grants on the SOE schema instead of SOE itself. The connection check verifies the user sees the core tables
  and resolves them without the `SOE.` prefix (synonyms or a logon trigger setting `CURRENT_SCHEMA`); the plan
  shows the grant and trigger SQL to run in each PDB.
* **Live throughput charts**: charbench's per-second table (TPS, TPM, users, errors, response time per
  transaction) parsed as it is printed and charted every second, for all PDBs on the run page (TPS stacked
  by PDB, with a dashed 1-minute average) and for one PDB in its drawer; rebuilt from the charbench logs for past runs (`GET /api/runs/{id}/stats`,
  `GET /api/runs/{id}/items/{pdb}/stats`).
* **Runs**: history with filters, downloads (files, zip, CSV), comparison of two workload runs (TPS and
  transaction counts from the Swingbench result files, plus per-PDB Swingbench reports made with
  `compareresults2pdf -f A.xml,B.xml` or `results2txt`), crash recovery with Kill leftovers, audit log.
* **Two layouts**: on a database node (`sqlplus / as sysdba`) or on a separate server (remote SYSDBA,
  SYS password kept in memory per browser session).
* **Access**: localhost + SSH tunnel by default; direct access with login and HTTPS.

SQL and command lines are generated exactly as the reference scripts do (tests compare against the
script text).

## Install (short version)

```bash
# as root
dnf install -y git python3.11 python3.11-pip
# as oracle
git clone -b main https://github.com/paulofp79/EasyOracleWorkloadCreation.git ~/pdb-orchestrator
cd ~/pdb-orchestrator && scripts/install.sh
# as root
~oracle/pdb-orchestrator/scripts/install-service.sh --user oracle
```

The service, folders and database keep their technical name `pdb-orchestrator`.

Then `ssh -N -L 8080:127.0.0.1:8080 <user>@<host>` and open http://localhost:8080. Offline servers:
`scripts/bundle.sh` on a machine with internet, `scripts/install.sh --offline` on the server. Details,
remote layout and direct HTTPS access: [`docs/INSTALL.md`](docs/INSTALL.md).

## Development

```bash
make venv          # python3.11 venv in .venv with backend + test deps
make sim           # simulation mode on http://127.0.0.1:8080 (no Oracle needed)
make test          # pytest (backend) + vitest (frontend)
```

Simulation (`ORCH_MODE=simulate`) puts stub `sqlplus`, `oewizard` and `charbench` (`tools/stubs/`)
first in the child processes' `PATH`. They emulate a 2-instance RAC CDB `SIMCDB` with
`PDBPP_001`…`PDBPP_250`; per-PDB behaviour (ORA-12514, hang, wrong container, missing schema, load
failure, workload errors, exit codes) is set in `tools/stubs/scenario.json`. `make sim-reset` starts
over.

The built UI (`frontend/dist`) is committed so servers need no Node.js. After changing UI source run
`make frontend` (Node 20+) and commit `frontend/dist`; a frontend test fails if it is stale.
Live-reload development: `make dev-backend` and `make dev-frontend`, then http://127.0.0.1:5173.
`shared/validation-vectors.json` keeps browser and server validation identical.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `ORCH_HOST` / `ORCH_PORT` | `127.0.0.1` / `8080` | bind address; a non-loopback address (e.g. `0.0.0.0`) turns on login and HTTPS |
| `ORCH_TLS` | `auto` | HTTPS on network addresses; `on`, or `off` behind a TLS reverse proxy |
| `ORCH_TLS_CERT` / `ORCH_TLS_KEY` | self-signed in `<db dir>/tls/` | your own certificate and key (PEM) |
| `ORCH_AUTH` | off on 127.0.0.1 | `on` requires login also on localhost |
| `ORCH_DB` | `~/.pdb-orchestrator/orchestrator.db` | SQLite database |
| `ORCH_MODE` | `real` | `simulate` uses the stubs in `tools/stubs` |
| `ORCH_HOME` | source checkout | directory holding `frontend/dist` and `tools/stubs` (installed-wheel layouts only) |
| `ORCH_SIM_SCENARIO` | `tools/stubs/scenario.json` | simulation scenario |

## Querying the database

Everything the app keeps (profiles, logins, run history, SOE-loaded markers, last connection checks,
audit log) is in one SQLite file, owned by the user the service runs as (normally `oracle`):

```
~/.pdb-orchestrator/orchestrator.db      # or the path in ORCH_DB (/etc/pdb-orchestrator/orchestrator.env)
```

`var/sim/orchestrator.db` in the checkout holds the data of simulation mode. Do not delete, move or copy
the `orchestrator.db-wal` and `orchestrator.db-shm` files next to it on their own: SQLite uses them while
the app runs.

Install the `sqlite3` command once as root (the package is `sqlite`; add
`--disablerepo=<repo>` if an unreachable repository makes yum fail):

```bash
dnf install -y sqlite
```

Then, as `oracle`:

```bash
sqlite3 -header -column ~/.pdb-orchestrator/orchestrator.db
```

```sql
.tables                -- audit_log  last_checks  profiles  run_items  runs  soe_markers  users
.schema soe_markers    -- columns of one table
.quit
```

| Table | Contents |
|---|---|
| `profiles` | saved profiles (parameters only, never passwords) |
| `runs` | one row per run: `type` (create, drop, load, increase, check, workload), `status`, times, summary |
| `run_items` | one row per PDB in a run: state, instance, exit code, error count, first error |
| `soe_markers` | SOE schemas known to be loaded: PDB, schema user, `con_uid`, time, run, scale, tablespace |
| `last_checks` | last connection check per PDB |
| `audit_log` | logins, starts, stops, drops, Kill leftovers, profile, password and user changes |
| `users` | web logins with role; passwords only as scrypt hashes |

Query examples (one-shot from the shell; drop the quotes to type them at the `sqlite>` prompt):

```bash
DB=~/.pdb-orchestrator/orchestrator.db

# last 10 runs
sqlite3 -header -column $DB "SELECT id, type, status, created_at, ended_at, message FROM runs ORDER BY created_at DESC LIMIT 10;"

# SOE schemas loaded, and how many PDBs have each
sqlite3 -header -column $DB "SELECT * FROM soe_markers ORDER BY pdb, schema_user;"
sqlite3 -header -column $DB "SELECT schema_user, COUNT(*) AS pdbs FROM soe_markers GROUP BY schema_user;"

# per-PDB result of one run (replace the id)
sqlite3 -header -column $DB "SELECT pdb, state, instance, exit_code, error_count, first_error FROM run_items WHERE run_id = '<run id>' ORDER BY ord;"

# PDBs whose last connection check did not succeed
sqlite3 -header -column $DB "SELECT pdb, status, detail, checked_at FROM last_checks WHERE status <> 'OK' ORDER BY pdb;"

# latest audit entries
sqlite3 -header -column $DB "SELECT ts, actor, action, run_id FROM audit_log ORDER BY id DESC LIMIT 20;"

# export a query to CSV
sqlite3 -header -csv $DB "SELECT * FROM runs ORDER BY created_at;" > runs.csv
```

Without the `sqlite3` command, Python's built-in module does the same:

```bash
python3 -c "import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); [print(r) for r in c.execute(sys.argv[2])]" \
  ~/.pdb-orchestrator/orchestrator.db "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
```

Only read (`SELECT`) while the app is running: reads are safe next to it (WAL mode), but hand-made
changes can break run history or SOE markers. To experiment, query a copy made with the backup command
in [`docs/OPERATIONS.md`](docs/OPERATIONS.md#data-and-backups).
