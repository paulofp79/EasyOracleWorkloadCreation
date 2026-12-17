"""The Database is shared by the event loop and FastAPI's threadpool (plain `def` endpoints), so it must
be safe to use from several threads at once: a run page fires run, items and stats requests together."""
import threading

from app.db import Database, utcnow

THREADS = 8
ROUNDS = 200


def _seed(db: Database, n_runs: int = 3, n_items: int = 40) -> list[str]:
    ids = []
    for i in range(n_runs):
        run_id = f"run-{i}"
        db.insert_run({"id": run_id, "type": "check", "status": "running", "params": {"users": 16, "i": i},
                       "created_at": utcnow()}, [f"PDBPP_{n:03d}" for n in range(1, n_items + 1)])
        db.update_run(run_id, summary={"ok": i})
        ids.append(run_id)
    return ids


def _hammer(workers, rounds: int = ROUNDS) -> list[BaseException]:
    errors: list[BaseException] = []
    start = threading.Barrier(len(workers))

    def wrap(fn):
        def run():
            start.wait()
            try:
                for _ in range(rounds):
                    fn()
            except BaseException as e:      # noqa: BLE001 - every failure is the finding
                errors.append(e)
        return run

    threads = [threading.Thread(target=wrap(fn)) for fn in workers]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=120)
    assert not any(t.is_alive() for t in threads), "a worker hung (deadlock?)"
    return errors


def test_concurrent_reads_of_runs_and_items(tmp_path):
    db = Database(tmp_path / "orch.db")
    ids = _seed(db)

    def reader(k):
        def fn():
            run_id = ids[k % len(ids)]
            run = db.get_run(run_id)
            assert run is not None and run["params"]["i"] == k % len(ids) and run["summary"] == {"ok": k % len(ids)}
            items = db.get_items(run_id)
            assert len(items) == 40 and items[0]["pdb"] == "PDBPP_001"
            assert sum(db.item_counts(run_id).values()) == 40
            assert db.user_role("nobody") is None
        return fn

    errors = _hammer([reader(k) for k in range(THREADS)])
    db.close()
    assert not errors, f"{len(errors)} worker(s) failed, first: {errors[0]!r}"


def test_concurrent_reads_while_writing(tmp_path):
    """Readers alongside a writer that updates items in transactions and logs audit entries."""
    db = Database(tmp_path / "orch.db")
    ids = _seed(db)
    counter = iter(range(10**9))

    def writer():
        n = next(counter)
        db.update_items(ids[0], [{"pdb": f"PDBPP_{p:03d}", "state": "running", "detail": f"tick {n}"}
                                 for p in range(1, 41)])
        db.update_run(ids[1], phase=f"phase {n}")
        db.audit("tester", "tick", ids[0], {"n": n})

    def reader():
        for run_id in ids:
            assert db.get_run(run_id)["id"] == run_id
            assert len(db.get_items(run_id)) == 40
        db.audit_entries(limit=5)

    errors = _hammer([writer, writer] + [reader] * (THREADS - 2))
    try:
        assert not errors, f"{len(errors)} worker(s) failed, first: {errors[0]!r}"
        # Every write landed: nothing was lost to an interleaved transaction.
        assert db.audit_entries(limit=1, action="tick")[1] == 2 * ROUNDS
        assert all(i["state"] == "running" for i in db.get_items(ids[0]))
    finally:
        db.close()


def test_run_page_requests_in_parallel(sim_settings):
    """What the run page does on load, repeatedly and from several threads, while a run is going."""
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app(sim_settings)) as c:
        r = c.post("/api/runs", json={"type": "check", "params": {},
                                      "secrets": {"soe_password": "Zq9-UniqueSecret-77"}})
        assert r.status_code == 201, r.text
        run_id = r.json()["run_id"]
        statuses: list[tuple[str, int, str]] = []

        def page():
            for path in (f"/api/runs/{run_id}", f"/api/runs/{run_id}/items", f"/api/runs/{run_id}/stats",
                         "/api/runs?limit=5"):
                resp = c.get(path)
                if resp.status_code != 200:
                    statuses.append((path, resp.status_code, resp.text[:200]))

        errors = _hammer([page] * THREADS, rounds=25)
        assert not errors, f"{len(errors)} worker(s) failed, first: {errors[0]!r}"
        assert not statuses, statuses[:3]
