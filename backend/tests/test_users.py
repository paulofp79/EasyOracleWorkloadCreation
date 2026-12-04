"""Users page: admin / operator roles, user management API, own password change, schema v4 migration, CLI."""
import os
import sqlite3
import subprocess
import sys
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from app.auth import hash_password
from app.config import REPO_ROOT
from app.db import Database
from app.main import create_app

from .test_runs import wait
from .test_workload import fast

PW = "Correct-Horse-41"
PW2 = "Battery-Staple-77"
SOE_PW = "Users-UniquePw-5151"


class Session:
    """One browser: its own cookies and CSRF token, on the shared app."""

    def __init__(self, app, user=None, pw=PW, client=None):
        # Background tasks (runs) need the client that holds the lifespan's event loop: pass it as client.
        self.c = client or TestClient(app)
        self.csrf = ""
        if user:
            r = self.login(user, pw)
            assert r.status_code == 200, r.text

    def login(self, user, pw=PW):
        r = self.c.post("/api/auth/login", json={"username": user, "password": pw})
        if r.status_code == 200:
            self.csrf = r.json()["csrf"]
        return r

    def get(self, path):
        return self.c.get(path)

    def send(self, method, path, body=None):
        return self.c.request(method, path, json=body, headers={"X-CSRF-Token": self.csrf})


@pytest.fixture
def app(sim_settings):
    db = Database(sim_settings.db_path)
    db.set_user("admin", hash_password(PW))
    db.close()
    fast(sim_settings)
    a = create_app(replace(sim_settings, auth=True))
    with TestClient(a) as main:      # runs the lifespan (database, run engine)
        a.state.main_client = main
        yield a


def test_admin_manages_users(app):
    adm = Session(app, "admin")
    assert adm.get("/api/auth/state").json()["role"] == "admin"
    r = adm.send("POST", "/api/users", {"username": "alice", "password": PW, "role": "operator"})
    assert r.status_code == 201, r.text
    users = {u["username"]: u for u in r.json()["users"]}
    assert users["alice"]["role"] == "operator" and users["admin"]["me"] and not users["alice"]["me"]
    assert r.json()["admins"] == 1

    alice = Session(app, "alice")
    assert alice.get("/api/auth/state").json()["role"] == "operator"

    r = adm.send("PUT", "/api/users/alice", {"role": "admin"})
    assert r.status_code == 200 and r.json()["admins"] == 2
    assert alice.get("/api/profiles").status_code == 401                      # role change ends her sessions
    alice = Session(app, "alice")
    assert alice.get("/api/users").status_code == 200                         # now an admin

    assert adm.send("PUT", "/api/users/alice", {"password": PW2}).status_code == 200
    assert alice.get("/api/profiles").status_code == 401                      # reset logs her out
    assert Session(app).login("alice", PW).status_code == 401
    alice = Session(app, "alice", PW2)

    assert adm.send("PUT", "/api/users/alice", {"role": "operator"}).status_code == 200
    r = adm.send("DELETE", "/api/users/alice")
    assert r.status_code == 200 and [u["username"] for u in r.json()["users"]] == ["admin"]
    assert alice.get("/api/profiles").status_code == 401

    audit = adm.get("/api/audit?actor=admin&limit=50").json()["entries"]
    actions = [(e["action"], e["params"].get("user")) for e in reversed(audit) if e["action"] != "login"]
    assert actions == [("user_created", "alice"), ("role_changed", "alice"), ("password_changed", "alice"),
                       ("role_changed", "alice"), ("user_deleted", "alice")]


def test_guards_and_validation(app):
    adm = Session(app, "admin")
    post = lambda **kw: adm.send("POST", "/api/users", {"username": "bob", "password": PW,  # noqa: E731
                                                        "role": "operator", **kw})
    assert post(username="1bad").status_code == 422
    assert post(password="short").status_code == 422
    assert post(role="root").status_code == 422
    assert post().status_code == 201
    assert post().status_code == 409                                          # already exists
    assert adm.send("PUT", "/api/users/bob", {}).status_code == 422
    assert adm.send("PUT", "/api/users/nobody", {"role": "admin"}).status_code == 404
    assert adm.send("DELETE", "/api/users/nobody").status_code == 404
    r = adm.send("DELETE", "/api/users/admin")
    assert r.status_code == 409 and "own login" in r.json()["error"]
    r = adm.send("PUT", "/api/users/admin", {"role": "operator"})
    assert r.status_code == 409 and "last admin" in r.json()["error"]
    # with a second admin, the first may step down (keeping its session) but bob cannot delete it as operator
    assert adm.send("PUT", "/api/users/bob", {"role": "admin"}).status_code == 200
    assert adm.send("PUT", "/api/users/admin", {"role": "operator"}).status_code == 200
    assert adm.get("/api/auth/state").json()["role"] == "operator"
    assert adm.get("/api/users").status_code == 403


def test_operator_cannot_manage_users_but_runs_workloads(app):
    adm = Session(app, "admin")
    adm.send("POST", "/api/users", {"username": "op", "password": PW, "role": "operator"})
    op = Session(app, "op", client=app.state.main_client)
    for method, path, body in [("GET", "/api/users", None),
                               ("POST", "/api/users", {"username": "x", "password": PW, "role": "admin"}),
                               ("PUT", "/api/users/admin", {"password": PW2}),
                               ("DELETE", "/api/users/admin", None)]:
        r = op.send(method, path, body)
        assert r.status_code == 403 and "only admins" in r.json()["error"], (method, path)
    r = op.send("POST", "/api/runs", {"type": "workload", "params": {"first": 18, "last": 19, "users": 2,
                                                                       "runtime": "00:00:01"},
                                      "secrets": {"soe_password": SOE_PW}})
    assert r.status_code == 201, r.text
    run = wait(op.c, r.json()["run_id"])
    assert run["status"] == "ok", run
    started = op.get(f"/api/audit?run_id={run['id']}").json()["entries"]
    assert started and all(e["actor"] == "op" for e in started)


def test_change_own_password(app):
    me = Session(app, "admin")
    other = Session(app, "admin")                                              # second browser
    r = me.send("POST", "/api/auth/password", {"current": "wrong-password", "new": PW2})
    assert r.status_code == 401
    r = me.send("POST", "/api/auth/password", {"current": PW, "new": "short"})
    assert r.status_code == 422
    r = me.send("POST", "/api/auth/password", {"current": PW, "new": PW2})
    assert r.status_code == 200 and r.json()["other_sessions_ended"] == 1
    assert me.get("/api/profiles").status_code == 200                         # this session stays
    assert other.get("/api/profiles").status_code == 401
    assert Session(app).login("admin", PW).status_code == 401
    assert Session(app).login("admin", PW2).status_code == 200
    assert any(e["action"] == "password_change_failed" for e in me.get("/api/audit").json()["entries"])


def test_login_off_means_local_admin(sim_settings):
    with TestClient(create_app(sim_settings)) as c:
        assert c.get("/api/auth/state").json()["role"] == "admin"
        r = c.post("/api/users", json={"username": "carol", "password": PW, "role": "operator"})
        assert r.status_code == 201 and r.json()["users"][0]["role"] == "operator"   # first login, role given
        assert c.post("/api/auth/password", json={"current": PW, "new": PW2}).status_code == 400
        assert c.get("/api/audit?action=user_created").json()["entries"][0]["actor"] == "local"


def make_v3(path, users):
    """A schema-3 database: the current schema without users.role."""
    Database(path).close()
    con = sqlite3.connect(path)
    con.executescript("""
        DROP TABLE users;
        CREATE TABLE users (username TEXT PRIMARY KEY, password_hash TEXT NOT NULL,
                            created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
        PRAGMA user_version = 3;""")
    con.executemany("INSERT INTO users VALUES (?, 'x', ?, ?)", [(u, t, t) for u, t in users])
    con.commit()
    con.close()


@pytest.mark.parametrize("users,admins", [
    ([("zed", "2026-01-01"), ("admin", "2026-02-01"), ("bea", "2026-03-01")], ["admin"]),
    ([("zed", "2026-02-01"), ("amy", "2026-01-01")], ["amy"]),                 # no 'admin': oldest login
    ([], []),
])
def test_migration_v4(tmp_path, users, admins):
    path = tmp_path / "old.db"
    make_v3(path, users)
    db = Database(path)
    rows = db.user_rows()
    assert [r["username"] for r in rows if r["role"] == "admin"] == admins
    assert all(r["role"] == "operator" for r in rows if r["username"] not in admins)
    assert db.conn.execute("PRAGMA user_version").fetchone()[0] == 4
    db.close()


def cli(args, db_path, stdin=""):
    env = {**os.environ, "ORCH_MODE": "simulate", "ORCH_DB": str(db_path)}
    return subprocess.run([sys.executable, "-m", "app", *args], cwd=REPO_ROOT / "backend", env=env,
                          input=stdin, capture_output=True, text=True, timeout=60)


def test_cli_roles(tmp_path):
    db = tmp_path / "cli.db"
    r = cli(["set-password", "--user", "dba"], db, PW + "\n")
    assert r.returncode == 0 and "(admin)" in r.stdout                         # the first login is an admin
    assert "(operator)" in cli(["set-password", "--user", "eve"], db, PW + "\n").stdout
    assert "(admin)" in cli(["set-password", "--user", "eve", "--role", "admin"], db, PW + "\n").stdout
    assert cli(["set-password", "--user", "dba", "--role", "operator"], db, PW + "\n").returncode == 0
    r = cli(["set-password", "--user", "eve", "--role", "operator"], db, PW + "\n")
    assert r.returncode == 2 and "last admin" in r.stderr
    r = cli(["delete-user", "eve"], db)
    assert r.returncode == 2 and "last admin" in r.stderr
    assert cli(["delete-user", "dba"], db).returncode == 0
    assert cli(["users"], db).stdout.split() == ["eve", "admin"]
