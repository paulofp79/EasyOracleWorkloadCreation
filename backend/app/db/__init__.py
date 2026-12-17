"""SQLite access (stdlib sqlite3, WAL).

One connection, shared by the event loop and FastAPI's threadpool (plain `def` endpoints run there), so
every use of it is serialised: see _LockedConnection."""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 6
SCHEMA_FILE = Path(__file__).with_name("schema.sql")
ROLE_ADMIN, ROLE_OPERATOR = "admin", "operator"
ROLES = (ROLE_ADMIN, ROLE_OPERATOR)


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        raw = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        raw.row_factory = sqlite3.Row
        self.conn = _LockedConnection(raw)
        self.conn.execute("PRAGMA foreign_keys = ON")
        if str(path) != ":memory:":
            self.conn.execute("PRAGMA journal_mode = WAL")
            os.chmod(self.path, 0o600)
        self.migrate()

    def migrate(self) -> None:
        version = self.conn.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            raise RuntimeError(f"Database {self.path} has schema {version}, newer than this program "
                               f"({SCHEMA_VERSION}). Upgrade the program.")
        if version < SCHEMA_VERSION:
            # Creates whatever is missing (new database: final shape; v1 -> v2: the users table).
            # The script is idempotent (IF NOT EXISTS) and executescript commits on its own.
            self.conn.executescript(SCHEMA_FILE.read_text())
            self._migrate_v3()
            self._migrate_v4()
            self._migrate_v5()
            self._migrate_v6()
            self.conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def _columns(self, table: str) -> set[str]:
        return {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}

    def _migrate_v3(self) -> None:
        """v3: several SOE schemas per PDB. Markers are keyed by (pdb, schema_user); existing ones
        become schema SOE. last_checks remembers which schema was checked."""
        if "schema_user" not in self._columns("soe_markers"):
            self.conn.executescript("""
                BEGIN;
                CREATE TABLE soe_markers_v3 (
                  pdb TEXT NOT NULL, schema_user TEXT NOT NULL DEFAULT 'SOE', con_uid TEXT NOT NULL,
                  loaded_at TEXT NOT NULL, run_id TEXT, scale TEXT, tablespace TEXT,
                  PRIMARY KEY (pdb, schema_user));
                INSERT INTO soe_markers_v3(pdb, schema_user, con_uid, loaded_at, run_id, scale, tablespace)
                  SELECT pdb, 'SOE', con_uid, loaded_at, run_id, scale, tablespace FROM soe_markers;
                DROP TABLE soe_markers;
                ALTER TABLE soe_markers_v3 RENAME TO soe_markers;
                COMMIT;
            """)
        if "schema_user" not in self._columns("last_checks"):
            self.conn.execute("ALTER TABLE last_checks ADD COLUMN schema_user TEXT")

    def _migrate_v4(self) -> None:
        """v4: user roles. The login named admin becomes an admin; if there is none, the oldest login
        does, so a database with logins always has an admin."""
        if "role" not in self._columns("users"):
            self.conn.execute("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'operator'")
            self.conn.execute("UPDATE users SET role = 'admin' WHERE username = 'admin'")
            if self.count_admins() == 0:
                self.conn.execute("UPDATE users SET role = 'admin' WHERE username = "
                                  "(SELECT username FROM users ORDER BY created_at, username LIMIT 1)")

    def _migrate_v5(self) -> None:
        """v5: warnings of the SOE customer ID check (sparse IDs make New Order fail with ORA-01403)."""
        if "check_warning" not in self._columns("run_items"):
            self.conn.execute("ALTER TABLE run_items ADD COLUMN check_warning TEXT")
        if "warning" not in self._columns("last_checks"):
            self.conn.execute("ALTER TABLE last_checks ADD COLUMN warning TEXT")

    def _migrate_v6(self) -> None:
        """v6: failed transactions of a workload (charbench Errors column) and where the first one failed."""
        cols = self._columns("run_items")
        if "failed_txns" not in cols:
            self.conn.execute("ALTER TABLE run_items ADD COLUMN failed_txns INTEGER")
        if "error_note" not in cols:
            self.conn.execute("ALTER TABLE run_items ADD COLUMN error_note TEXT")

    def tx(self):
        return _Tx(self.conn)

    def close(self) -> None:
        self.conn.close()

    # ---- profiles -------------------------------------------------------------------------
    @staticmethod
    def _profile(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        return {"id": row["id"], "name": row["name"], "is_active": bool(row["is_active"]),
                "params": json.loads(row["params_json"]),
                "created_at": row["created_at"], "updated_at": row["updated_at"]}

    def list_profiles(self) -> list[dict[str, Any]]:
        rows = self.conn.execute("SELECT * FROM profiles ORDER BY name").fetchall()
        return [self._profile(r) for r in rows]

    def get_profile(self, pid: int) -> dict[str, Any] | None:
        return self._profile(self.conn.execute("SELECT * FROM profiles WHERE id = ?", (pid,)).fetchone())

    def get_profile_by_name(self, name: str) -> dict[str, Any] | None:
        return self._profile(self.conn.execute("SELECT * FROM profiles WHERE name = ?", (name,)).fetchone())

    def active_profile(self) -> dict[str, Any] | None:
        return self._profile(self.conn.execute(
            "SELECT * FROM profiles WHERE is_active = 1 ORDER BY id LIMIT 1").fetchone())

    def create_profile(self, name: str, params: dict[str, Any], active: bool = False) -> dict[str, Any]:
        now = utcnow()
        with self.tx():
            if active:
                self.conn.execute("UPDATE profiles SET is_active = 0")
            cur = self.conn.execute(
                "INSERT INTO profiles(name, is_active, params_json, created_at, updated_at) VALUES (?,?,?,?,?)",
                (name, int(active), json.dumps(params, sort_keys=True), now, now))
        return self.get_profile(cur.lastrowid)

    def update_profile(self, pid: int, name: str, params: dict[str, Any]) -> dict[str, Any] | None:
        self.conn.execute("UPDATE profiles SET name = ?, params_json = ?, updated_at = ? WHERE id = ?",
                          (name, json.dumps(params, sort_keys=True), utcnow(), pid))
        return self.get_profile(pid)

    def activate_profile(self, pid: int) -> dict[str, Any] | None:
        with self.tx():
            if self.conn.execute("SELECT 1 FROM profiles WHERE id = ?", (pid,)).fetchone() is None:
                return None
            self.conn.execute("UPDATE profiles SET is_active = (id = ?)", (pid,))
        return self.get_profile(pid)

    def delete_profile(self, pid: int) -> bool:
        with self.tx():
            row = self.conn.execute("SELECT is_active FROM profiles WHERE id = ?", (pid,)).fetchone()
            if row is None:
                return False
            self.conn.execute("DELETE FROM profiles WHERE id = ?", (pid,))
            if row["is_active"]:
                self.conn.execute(
                    "UPDATE profiles SET is_active = 1 WHERE id = (SELECT MIN(id) FROM profiles)")
        return True

    # ---- runs -----------------------------------------------------------------------------
    @staticmethod
    def _run(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        d = dict(row)
        d["params"] = json.loads(d.pop("params_json"))
        d["summary"] = json.loads(d.pop("summary_json") or "null")
        return d

    def insert_run(self, run: dict[str, Any], pdbs: list[str]) -> None:
        with self.tx():
            self.conn.execute(
                "INSERT INTO runs(id, type, status, phase, profile_id, params_json, run_dir, retry_of, created_at, "
                "started_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (run["id"], run["type"], run["status"], run.get("phase"), run.get("profile_id"),
                 json.dumps(run["params"], sort_keys=True), run.get("run_dir"), run.get("retry_of"),
                 run["created_at"], run.get("started_at")))
            self.conn.executemany("INSERT INTO run_items(run_id, pdb, ord, state) VALUES (?,?,?, 'pending')",
                                  [(run["id"], p, i) for i, p in enumerate(pdbs)])

    RUN_FIELDS = {"status", "phase", "started_at", "ended_at", "summary", "message", "run_dir"}

    def update_run(self, run_id: str, **fields: Any) -> None:
        bad = set(fields) - self.RUN_FIELDS
        if bad:
            raise ValueError(f"unknown run fields {bad}")
        if "summary" in fields:
            fields["summary_json"] = json.dumps(fields.pop("summary"), sort_keys=True)
        cols = ", ".join(f"{k} = ?" for k in fields)
        self.conn.execute(f"UPDATE runs SET {cols} WHERE id = ?", (*fields.values(), run_id))

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        return self._run(self.conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone())

    def list_runs(self, limit: int = 50, type_: str | None = None, status: str | None = None,
                  q: str | None = None, since: str | None = None, until: str | None = None,
                  offset: int = 0) -> tuple[list[dict[str, Any]], int]:
        """Newest first. q matches the run id or any parameter text (e.g. a prefix or users=16)."""
        where, args = [], []
        if type_:
            where.append("type = ?")
            args.append(type_)
        if status:
            where.append("status = ?")
            args.append(status)
        if q:
            where.append("(id LIKE ? OR params_json LIKE ?)")
            args += [f"%{q}%", f"%{q}%"]
        if since:
            where.append("created_at >= ?")
            args.append(since)
        if until:
            where.append("created_at < ?")
            args.append(until)
        clause = f"WHERE {' AND '.join(where)}" if where else ""
        total = self.conn.execute(f"SELECT COUNT(*) FROM runs {clause}", args).fetchone()[0]
        rows = self.conn.execute(f"SELECT * FROM runs {clause} ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?",
                                 (*args, limit, offset)).fetchall()
        return [self._run(r) for r in rows], total

    def item_counts(self, run_id: str) -> dict[str, int]:
        rows = self.conn.execute("SELECT state, COUNT(*) n FROM run_items WHERE run_id = ? GROUP BY state",
                                 (run_id,)).fetchall()
        return {r["state"]: r["n"] for r in rows}

    ITEM_FIELDS = ("state", "con_uid", "check_status", "check_detail", "instance", "pid", "pgid", "proc_starttime",
                   "exit_code", "started_at", "ended_at", "detail", "error_count", "first_error", "check_warning",
                   "failed_txns", "error_note")

    def get_items(self, run_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute("SELECT * FROM run_items WHERE run_id = ? ORDER BY ord", (run_id,)).fetchall()
        return [{k: r[k] for k in r.keys() if k != "run_id"} for r in rows]

    def get_item(self, run_id: str, pdb: str) -> dict[str, Any] | None:
        r = self.conn.execute("SELECT * FROM run_items WHERE run_id = ? AND pdb = ?", (run_id, pdb)).fetchone()
        return None if r is None else {k: r[k] for k in r.keys() if k != "run_id"}

    def update_items(self, run_id: str, items: list[dict[str, Any]]) -> None:
        """Write full item rows (all ITEM_FIELDS) in one transaction."""
        cols = ", ".join(f"{k} = ?" for k in self.ITEM_FIELDS)
        with self.tx():
            self.conn.executemany(
                f"UPDATE run_items SET {cols} WHERE run_id = ? AND pdb = ?",
                [(*(it.get(k) for k in self.ITEM_FIELDS), run_id, it["pdb"]) for it in items])

    def running_run_ids(self) -> list[str]:
        return [r["id"] for r in self.conn.execute("SELECT id FROM runs WHERE status = 'running'").fetchall()]

    def mark_interrupted(self, run_id: str, alive: dict[str, int]) -> None:
        """Startup recovery for a run left 'running' by a previous backend process.

        alive: PDB -> pid of processes that are verifiably still running (they keep state 'running');
        others that were in progress ended while the backend was down, with an unknown result."""
        now = utcnow()
        with self.tx():
            self.conn.execute(
                "UPDATE runs SET status = 'interrupted', ended_at = COALESCE(ended_at, ?), message = ? WHERE id = ?",
                (now, "The backend stopped while this run was in progress"
                      + (f"; {len(alive)} process group(s) are still running." if alive else "."), run_id))
            self.conn.execute("UPDATE run_items SET state = 'not_started' WHERE run_id = ? AND state = 'pending'",
                              (run_id,))
            for pdb, pid in alive.items():
                self.conn.execute(
                    "UPDATE run_items SET state = 'running', detail = ? WHERE run_id = ? AND pdb = ?",
                    (f"still running after the backend restart (pid {pid}); no longer monitored", run_id, pdb))
            rows = self.conn.execute(
                "SELECT pdb, pid FROM run_items WHERE run_id = ? AND state IN ('checking', 'running')",
                (run_id,)).fetchall()
            for r in rows:
                if r["pdb"] in alive:
                    continue
                self.conn.execute(
                    "UPDATE run_items SET state = 'cancelled', ended_at = COALESCE(ended_at, ?), detail = ? "
                    "WHERE run_id = ? AND pdb = ?",
                    (now, "ended while the backend was down; result unknown"
                          + (f" (pid {r['pid']})" if r["pid"] else ""), run_id, r["pdb"]))

    # ---- per-PDB state kept across runs ----------------------------------------------------
    def upsert_last_check(self, pdb: str, status: str, detail: str, instance: str | None, run_id: str,
                          schema_user: str = "SOE", warning: str | None = None) -> None:
        self.conn.execute(
            "INSERT INTO last_checks(pdb, status, detail, instance, checked_at, run_id, schema_user, warning) "
            "VALUES (?,?,?,?,?,?,?,?) "
            "ON CONFLICT(pdb) DO UPDATE SET status = excluded.status, detail = excluded.detail, "
            "instance = excluded.instance, checked_at = excluded.checked_at, run_id = excluded.run_id, "
            "schema_user = excluded.schema_user, warning = excluded.warning",
            (pdb, status, detail, instance, utcnow(), run_id, schema_user, warning))

    def last_checks(self, prefix: str) -> dict[str, dict[str, Any]]:
        rows = self.conn.execute("SELECT * FROM last_checks WHERE pdb LIKE ? || '\\_%' ESCAPE '\\'",
                                 (prefix,)).fetchall()
        return {r["pdb"]: dict(r) for r in rows}

    def set_soe_marker(self, pdb: str, con_uid: str, run_id: str | None, scale: str | None,
                       tablespace: str | None, loaded_at: str | None = None, schema_user: str = "SOE") -> None:
        self.conn.execute(
            "INSERT INTO soe_markers(pdb, schema_user, con_uid, loaded_at, run_id, scale, tablespace) "
            "VALUES (?,?,?,?,?,?,?) "
            "ON CONFLICT(pdb, schema_user) DO UPDATE SET con_uid = excluded.con_uid, "
            "loaded_at = excluded.loaded_at, run_id = excluded.run_id, scale = excluded.scale, "
            "tablespace = excluded.tablespace",
            (pdb, schema_user, con_uid, loaded_at or utcnow(), run_id, scale, tablespace))

    def delete_soe_marker(self, pdb: str) -> None:
        """All schemas of a dropped PDB."""
        self.conn.execute("DELETE FROM soe_markers WHERE pdb = ?", (pdb,))

    def soe_markers(self, prefix: str, schema_user: str = "SOE") -> dict[str, dict[str, Any]]:
        """Markers of one schema: {pdb: marker}."""
        rows = self.conn.execute(
            "SELECT * FROM soe_markers WHERE pdb LIKE ? || '\\_%' ESCAPE '\\' AND schema_user = ?",
            (prefix, schema_user)).fetchall()
        return {r["pdb"]: dict(r) for r in rows}

    def soe_markers_all(self, prefix: str) -> dict[str, list[dict[str, Any]]]:
        """Markers of every schema: {pdb: [marker, ...]} ordered by schema."""
        rows = self.conn.execute(
            "SELECT * FROM soe_markers WHERE pdb LIKE ? || '\\_%' ESCAPE '\\' ORDER BY pdb, schema_user",
            (prefix,)).fetchall()
        out: dict[str, list[dict[str, Any]]] = {}
        for r in rows:
            out.setdefault(r["pdb"], []).append(dict(r))
        return out

    # ---- users ----------------------------------------------------------------------------
    def set_user(self, username: str, password_hash: str, role: str | None = None) -> bool:
        """Create or change the password (and the role, when given); returns True when the user is new.
        A new user without a role is an admin when it is the first login or is named admin, else an operator."""
        now = utcnow()
        new = self.conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone() is None
        if new:
            if role is None:
                first = self.conn.execute("SELECT 1 FROM users LIMIT 1").fetchone() is None
                role = ROLE_ADMIN if first or username == "admin" else ROLE_OPERATOR
            self.conn.execute(
                "INSERT INTO users(username, password_hash, role, created_at, updated_at) VALUES (?,?,?,?,?)",
                (username, password_hash, role or ROLE_OPERATOR, now, now))
        else:
            self.conn.execute("UPDATE users SET password_hash = ?, updated_at = ? WHERE username = ?",
                              (password_hash, now, username))
            if role:
                self.set_role(username, role)
        return new

    def set_role(self, username: str, role: str) -> bool:
        if role not in ROLES:
            raise ValueError(f"role must be one of {', '.join(ROLES)}")
        return self.conn.execute("UPDATE users SET role = ?, updated_at = ? WHERE username = ?",
                                 (role, utcnow(), username)).rowcount > 0

    def user_role(self, username: str) -> str | None:
        r = self.conn.execute("SELECT role FROM users WHERE username = ?", (username,)).fetchone()
        return r["role"] if r else None

    def count_admins(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM users WHERE role = 'admin'").fetchone()[0]

    def user_rows(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute(
            "SELECT username, role, created_at, updated_at FROM users ORDER BY username")]

    def user_hash(self, username: str) -> str | None:
        r = self.conn.execute("SELECT password_hash FROM users WHERE username = ?", (username,)).fetchone()
        return r["password_hash"] if r else None

    def list_users(self) -> list[str]:
        return [r["username"] for r in self.conn.execute("SELECT username FROM users ORDER BY username")]

    def delete_user(self, username: str) -> bool:
        return self.conn.execute("DELETE FROM users WHERE username = ?", (username,)).rowcount > 0

    # ---- audit ----------------------------------------------------------------------------
    def audit_entries(self, limit: int = 100, offset: int = 0, action: str | None = None,
                      actor: str | None = None, run_id: str | None = None) -> tuple[list[dict[str, Any]], int]:
        where, args = [], []
        if action:
            where.append("action = ?")
            args.append(action)
        if actor:
            where.append("actor LIKE ?")
            args.append(f"%{actor}%")
        if run_id:
            where.append("run_id = ?")
            args.append(run_id)
        clause = f"WHERE {' AND '.join(where)}" if where else ""
        total = self.conn.execute(f"SELECT COUNT(*) FROM audit_log {clause}", args).fetchone()[0]
        rows = self.conn.execute(f"SELECT * FROM audit_log {clause} ORDER BY id DESC LIMIT ? OFFSET ?",
                                 (*args, limit, offset)).fetchall()
        return [{"id": r["id"], "ts": r["ts"], "actor": r["actor"], "action": r["action"], "run_id": r["run_id"],
                 "params": json.loads(r["params_json"] or "{}")} for r in rows], total

    def audit_actions(self) -> list[str]:
        return [r[0] for r in self.conn.execute("SELECT DISTINCT action FROM audit_log ORDER BY action")]

    def audit(self, actor: str, action: str, run_id: str | None = None,
              params: dict[str, Any] | None = None) -> None:
        self.conn.execute("INSERT INTO audit_log(ts, actor, action, run_id, params_json) VALUES (?,?,?,?,?)",
                          (utcnow(), actor, action, run_id, json.dumps(params or {}, sort_keys=True)))


class _Result:
    """A statement's rows, fetched in full while the connection lock was held, plus its cursor's metadata."""
    __slots__ = ("_rows", "_next", "lastrowid", "rowcount", "description")

    def __init__(self, cur: sqlite3.Cursor):
        self._rows = cur.fetchall()
        self._next = 0
        self.lastrowid = cur.lastrowid
        self.rowcount = cur.rowcount
        self.description = cur.description

    def fetchone(self) -> Any:
        if self._next >= len(self._rows):
            return None
        self._next += 1
        return self._rows[self._next - 1]

    def fetchall(self) -> list[Any]:
        rows, self._next = self._rows[self._next:], len(self._rows)
        return rows

    def __iter__(self):
        while (row := self.fetchone()) is not None:
            yield row


class _LockedConnection:
    """A sqlite3 connection that several threads can share.

    check_same_thread=False only turns off Python's check: one connection used by two threads at once still
    breaks (InterfaceError "bad parameter or other API misuse", rows read half-way, a BEGIN landing inside
    another thread's transaction). Every statement here runs and is fetched in full under one re-entrant
    lock, and a transaction (Database.tx) holds that lock from BEGIN to COMMIT, so other threads wait for it
    to finish rather than run statements inside it."""

    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn
        self.lock = threading.RLock()

    def execute(self, sql: str, params: Any = ()) -> _Result:
        with self.lock:
            return _Result(self._conn.execute(sql, params))

    def executemany(self, sql: str, seq: Any) -> _Result:
        with self.lock:
            return _Result(self._conn.executemany(sql, seq))

    def executescript(self, script: str) -> _Result:
        with self.lock:
            return _Result(self._conn.executescript(script))

    def close(self) -> None:
        with self.lock:
            self._conn.close()

    def __getattr__(self, name: str) -> Any:     # row_factory, in_transaction, total_changes, ...
        return getattr(self._conn, name)


class _Tx:
    def __init__(self, conn: _LockedConnection):
        self.conn = conn

    def __enter__(self):
        self.conn.lock.acquire()
        try:
            self.conn.execute("BEGIN IMMEDIATE")
        except BaseException:
            self.conn.lock.release()
            raise
        return self.conn

    def __exit__(self, exc_type, exc, tb):
        try:
            if exc_type is None:
                try:
                    self.conn.execute("COMMIT")
                    return False
                except BaseException:
                    # Never leave the shared connection inside a transaction: every later BEGIN would fail.
                    if self.conn.in_transaction:
                        self.conn.execute("ROLLBACK")
                    raise
            self.conn.execute("ROLLBACK")
            return False
        finally:
            self.conn.lock.release()
