from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import sync_prod_db


def test_build_railway_dump_command_uses_linked_environment(tmp_path: Path):
    dump_path = tmp_path / "railway-prod.dump"

    assert sync_prod_db.build_railway_dump_command(dump_path) == [
        "railway",
        "run",
        "--no-local",
        "sh",
        "-lc",
        f'pg_dump --format=custom --no-owner --no-privileges --file "{dump_path}" "$DATABASE_URL"',
    ]


def test_ensure_required_binaries_reports_missing_tool(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        sync_prod_db.shutil,
        "which",
        lambda name: None if name == "railway" else f"/usr/bin/{name}",
    )

    with pytest.raises(sync_prod_db.SyncError, match="railway"):
        sync_prod_db.ensure_required_binaries()


def test_get_local_database_url_requires_explicit_env(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)

    with pytest.raises(sync_prod_db.SyncError, match="DATABASE_URL"):
        sync_prod_db.get_local_database_url()


def test_sync_production_to_local_runs_expected_commands_and_cleans_dump(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    dump_path = tmp_path / "railway-prod.dump"
    local_database_url = "postgresql://fandom:fandom@localhost:5432/fandom_radar"
    commands: list[list[str]] = []

    def fake_run(cmd, check, **kwargs):
        commands.append(cmd)
        if cmd == sync_prod_db.build_railway_dump_command(dump_path):
            dump_path.write_text("dump")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(sync_prod_db.subprocess, "run", fake_run)

    sync_prod_db.sync_production_to_local(local_database_url, dump_path)

    assert commands == [
        ["railway", "status"],
        ["psql", local_database_url, "-c", "SELECT current_database();"],
        sync_prod_db.build_railway_dump_command(dump_path),
        sync_prod_db.build_restore_command(dump_path, local_database_url),
    ]
    assert not dump_path.exists()


def test_sync_production_to_local_removes_dump_after_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    dump_path = tmp_path / "railway-prod.dump"
    local_database_url = "postgresql://fandom:fandom@localhost:5432/fandom_radar"

    def fake_run(cmd, check, **kwargs):
        if cmd == sync_prod_db.build_railway_dump_command(dump_path):
            dump_path.write_text("dump")
            return SimpleNamespace(returncode=0)
        if cmd == sync_prod_db.build_restore_command(dump_path, local_database_url):
            return SimpleNamespace(returncode=2)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(sync_prod_db.subprocess, "run", fake_run)

    with pytest.raises(sync_prod_db.SyncError, match="restore"):
        sync_prod_db.sync_production_to_local(local_database_url, dump_path)

    assert not dump_path.exists()
