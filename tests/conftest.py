from __future__ import annotations

import copy
import json
import socket
from pathlib import Path
from types import SimpleNamespace

import pytest

from almanac import build, db, snapshot

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "fixtures" / "sample_season.json"


@pytest.fixture(autouse=True)
def block_network(monkeypatch):
    """No test may touch the network, even accidentally."""

    def deny(*args, **kwargs):  # pragma: no cover - only invoked on failure
        raise AssertionError("tests must not open network connections")

    monkeypatch.setattr(socket, "create_connection", deny)
    monkeypatch.setattr(socket.socket, "connect", deny)


@pytest.fixture
def snapshot_data() -> dict:
    with FIXTURE.open(encoding="utf-8") as handle:
        return json.load(handle)


@pytest.fixture
def db_conn(tmp_path):
    conn = db.init_db(tmp_path / "dev.db")
    yield conn
    conn.close()


@pytest.fixture
def ingested(db_conn, snapshot_data):
    stats = snapshot.ingest_snapshot(
        db_conn, snapshot_data, source="fixture", target=str(FIXTURE)
    )
    return SimpleNamespace(
        conn=db_conn,
        data=copy.deepcopy(snapshot_data),
        stats=stats,
        db_path=Path(db_conn.execute("PRAGMA database_list").fetchone()[2]),
    )


@pytest.fixture
def site(tmp_path, ingested):
    out = tmp_path / "dist"
    result = build.build_site(ingested.db_path, out, base_url="http://127.0.0.1:8091")
    return SimpleNamespace(dist=out, result=result, conn=ingested.conn)
