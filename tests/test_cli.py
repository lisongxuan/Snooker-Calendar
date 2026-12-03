from __future__ import annotations

from pathlib import Path

import pytest

from almanac import cli

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "sample_season.json"


def test_cli_ingest_build_doctor_smoke(tmp_path, capsys):
    db_path = tmp_path / "dev.db"
    out = tmp_path / "dist"

    assert cli.main(
        ["ingest", "--fixture", str(FIXTURE), "--db", str(db_path)]
    ) == 0
    captured = capsys.readouterr()
    assert "players: 6" in captured.out
    assert "matches: 8 inserted" in captured.out

    assert cli.main(
        [
            "build",
            "--db",
            str(db_path),
            "--out",
            str(out),
            "--base-url",
            "https://snookeralmanac.example",
        ]
    ) == 0
    captured = capsys.readouterr()
    assert "built" in captured.out
    assert "8 ICS feeds" in captured.out
    assert (out / "index.html").is_file()
    assert "https://snookeralmanac.example" in (out / "sitemap.xml").read_text()

    assert cli.main(["doctor", "--db", str(db_path)]) == 0
    captured = capsys.readouterr()
    assert "Result: OK" in captured.out
    assert "feeds:" in captured.out


def test_cli_snapshot_import_alias(tmp_path, capsys):
    db_path = tmp_path / "snapshot.db"
    assert cli.main(
        ["snapshot", "import", "--fixture", str(FIXTURE), "--db", str(db_path)]
    ) == 0
    captured = capsys.readouterr()
    assert "source=snapshot" in captured.out
    assert db_path.exists()


def test_ingest_requires_fixture(tmp_path, capsys):
    assert cli.main(["ingest", "--db", str(tmp_path / "x.db")]) == 2
    captured = capsys.readouterr()
    assert "--fixture is required" in captured.err


def test_build_missing_db_returns_error(tmp_path, capsys):
    assert cli.main(
        ["build", "--db", str(tmp_path / "missing.db"), "--out", str(tmp_path / "dist")]
    ) == 2
    captured = capsys.readouterr()
    assert "database not found" in captured.err


def test_serve_missing_dir_returns_error(tmp_path, capsys):
    assert cli.main(["serve", "--dir", str(tmp_path / "nope")]) == 2
    captured = capsys.readouterr()
    assert "directory not found" in captured.err


def test_serve_dir_without_index_returns_error(tmp_path, capsys):
    (tmp_path / "empty").mkdir()
    assert cli.main(["serve", "--dir", str(tmp_path / "empty")]) == 2
    captured = capsys.readouterr()
    assert "no index.html" in captured.err


def test_doctor_without_db_fails(tmp_path, capsys):
    assert cli.main(["doctor", "--db", str(tmp_path / "none.db")]) == 1
    captured = capsys.readouterr()
    assert "[FAIL] database" in captured.out
    assert "Result: FAILED" in captured.out


def test_live_requires_snooker_live_env(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("SNOOKER_LIVE", raising=False)
    monkeypatch.delenv("SNOOKER_REQUESTED_BY", raising=False)
    assert cli.main(["ingest", "--live", "--db", str(tmp_path / "x.db")]) == 2
    captured = capsys.readouterr()
    assert "SNOOKER_LIVE=1" in captured.err
    assert not (tmp_path / "x.db").exists()


def test_live_requires_requested_by(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("SNOOKER_LIVE", "1")
    monkeypatch.delenv("SNOOKER_REQUESTED_BY", raising=False)
    assert cli.main(["ingest", "--live", "--db", str(tmp_path / "x.db")]) == 2
    captured = capsys.readouterr()
    assert "SNOOKER_REQUESTED_BY" in captured.err


def test_environment_flag_alone_does_not_enable_live(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("SNOOKER_LIVE", "1")
    monkeypatch.delenv("SNOOKER_REQUESTED_BY", raising=False)
    db_path = tmp_path / "fixture.db"
    assert cli.main(
        ["ingest", "--fixture", str(FIXTURE), "--db", str(db_path)]
    ) == 0
    captured = capsys.readouterr()
    assert "source=fixture" in captured.out


def test_ingest_live_and_fixture_are_mutually_exclusive(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("SNOOKER_LIVE", "1")
    monkeypatch.setenv("SNOOKER_REQUESTED_BY", "test")
    assert cli.main(
        [
            "ingest",
            "--live",
            "--fixture",
            str(FIXTURE),
            "--db",
            str(tmp_path / "x.db"),
        ]
    ) == 2
    captured = capsys.readouterr()
    assert "mutually exclusive" in captured.err
