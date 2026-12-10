"""SOE schema sizes per PDB: SQL text, parser and /api/pdbs/sizes against the simulated CDB."""
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.parsing import parse_schema_sizes
from app.sqlbuild import schema_sizes_sql

from .test_pdb_admin import plan, run

GIB = 1024 ** 3


@pytest.fixture
def client(sim_settings):
    with TestClient(create_app(sim_settings)) as c:
        yield c


def test_sql_reads_cdb_segments_for_soe_and_prefixed_schemas():
    sql = schema_sizes_sql("PDBPP")
    assert "FROM   cdb_segments s" in sql and "p.name LIKE 'PDBPP%'" in sql
    assert "s.owner = 'SOE' OR s.owner LIKE '%\\_SOE' ESCAPE '\\'" in sql
    assert "SUM(s.bytes)" in sql and sql.rstrip().endswith("EXIT")


def test_parser_sums_per_owner_and_tracks_open_pdbs():
    out = "\n".join([
        "SEGOPEN|PDBPP_001", "SEGOPEN|PDBPP_002",
        f"SEG|PDBPP_001|SOE|{2 * GIB}", f"SEG|PDBPP_001|BATCH1_SOE|{GIB}",
        "SEG|PDBPP_001|SOE|not-a-number", "SEG|broken", "ORA-00942: table or view does not exist", "",
    ])
    sizes, opened = parse_schema_sizes(out)
    assert sizes == {"PDBPP_001": {"SOE": 2 * GIB, "BATCH1_SOE": GIB}}
    assert opened == {"PDBPP_001", "PDBPP_002"}


def test_sizes_endpoint(client):
    r = client.get("/api/pdbs/sizes")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["prefix"] == "PDBPP" and body["fetched_at"]
    pdbs = body["pdbs"]
    one = pdbs["PDBPP_001"]
    assert [s["schema_user"] for s in one["schemas"]] == ["SOE"]
    assert 1 <= one["total_gb"] <= 4 and one["total_gb"] == one["schemas"][0]["gb"]
    assert "PDBPP_029" not in pdbs                      # mounted: CDB_SEGMENTS cannot see it


def test_sizes_open_pdb_without_schema_and_after_drop(client):
    run(client, "create", {"first": 41, "last": 41, "use_wallet": False})
    pdbs = client.get("/api/pdbs/sizes").json()["pdbs"]
    assert pdbs["PDBPP_041"] == {"total_gb": 0, "schemas": []}
    p = plan(client, "drop", {"pdbs": ["PDBPP_041"], "include_datafiles": True})
    run(client, "drop", {"pdbs": ["PDBPP_041"], "include_datafiles": True, "confirm_text": "DELETE",
                         "confirm_token": p["drop_token"]}, secrets={})
    assert "PDBPP_041" not in client.get("/api/pdbs/sizes").json()["pdbs"]
