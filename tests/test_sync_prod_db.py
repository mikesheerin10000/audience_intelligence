import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import sync_prod_db


def test_build_railway_dump_command_uses_public_database_url_and_docker(
    tmp_path: Path,
):
    dump_path = tmp_path / "railway-prod.dump"
    production_database_url = (
        "postgresql://prod:secret@public.railway.app:5432/railway"
    )
    dump_dir = dump_path.parent.resolve()

    assert sync_prod_db.build_railway_dump_command(
        dump_path, production_database_url
    ) == [
        "docker",
        "run",
        "--rm",
        f"--add-host={sync_prod_db.DOCKER_HOST_GATEWAY}:host-gateway",
        "--volume",
        f"{dump_dir}:/dump",
        sync_prod_db.POSTGRES_CLIENT_IMAGE,
        "pg_dump",
        "--format=custom",
        "--no-owner",
        "--no-privileges",
        "--file",
        f"/dump/{dump_path.name}",
        "--dbname",
        production_database_url,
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


def test_get_production_database_url_reads_public_url_from_db_service(
    monkeypatch: pytest.MonkeyPatch,
):
    production_database_url = (
        "postgresql://prod:secret@public.railway.app:5432/railway"
    )

    def fake_run(cmd, check, capture_output=False, text=False, **kwargs):
        assert cmd == [
            "railway",
            "variable",
            "list",
            "--service",
            sync_prod_db.DATABASE_SERVICE_NAME,
            "--environment",
            "production",
            "--json",
        ]
        assert capture_output is True
        assert text is True
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps(
                {sync_prod_db.DATABASE_PUBLIC_URL_KEY: production_database_url}
            ),
        )

    monkeypatch.setattr(sync_prod_db.subprocess, "run", fake_run)

    assert sync_prod_db.get_production_database_url() == production_database_url


def test_rewrite_database_url_for_docker_rewrites_localhost():
    local_database_url = "postgresql://fandom:fandom@localhost:5432/fandom_radar"

    assert sync_prod_db.rewrite_database_url_for_docker(local_database_url) == (
        "postgresql://fandom:fandom@host.docker.internal:5432/fandom_radar"
    )


def test_build_restore_command_filters_transaction_timeout(tmp_path: Path):
    dump_path = tmp_path / "railway-prod.dump"
    dump_dir = dump_path.parent.resolve()
    local_database_url = "postgresql://fandom:fandom@localhost:5432/fandom_radar"
    docker_database_url = (
        "postgresql://fandom:fandom@host.docker.internal:5432/fandom_radar"
    )
    restore_script = (
        "set -euo pipefail; "
        f'pg_restore --clean --if-exists --no-owner --no-privileges --file - "/dump/{dump_path.name}" '
        "| sed '/^SET transaction_timeout = 0;$/d' "
        '| psql --dbname "$LOCAL_DATABASE_URL" -v ON_ERROR_STOP=1'
    )

    assert sync_prod_db.build_restore_command(dump_path, local_database_url) == [
        "docker",
        "run",
        "--rm",
        f"--add-host={sync_prod_db.DOCKER_HOST_GATEWAY}:host-gateway",
        "--volume",
        f"{dump_dir}:/dump",
        "--env",
        f"LOCAL_DATABASE_URL={docker_database_url}",
        sync_prod_db.POSTGRES_CLIENT_IMAGE,
        "bash",
        "-lc",
        restore_script,
    ]


def test_sync_production_to_local_runs_expected_commands_and_cleans_dump(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    dump_path = tmp_path / "railway-prod.dump"
    local_database_url = "postgresql://fandom:fandom@localhost:5432/fandom_radar"
    production_database_url = (
        "postgresql://prod:secret@public.railway.app:5432/railway"
    )
    commands: list[list[str]] = []

    def fake_run(cmd, check, capture_output=False, text=False, **kwargs):
        commands.append(cmd)
        if cmd == [
            "railway",
            "variable",
            "list",
            "--service",
            sync_prod_db.DATABASE_SERVICE_NAME,
            "--environment",
            "production",
            "--json",
        ]:
            return SimpleNamespace(
                returncode=0,
                stdout=json.dumps(
                    {sync_prod_db.DATABASE_PUBLIC_URL_KEY: production_database_url}
                ),
            )
        if cmd == sync_prod_db.build_railway_dump_command(
            dump_path, production_database_url
        ):
            dump_path.write_text("dump")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(sync_prod_db.subprocess, "run", fake_run)

    sync_prod_db.sync_production_to_local(local_database_url, dump_path)

    assert commands == [
        ["railway", "status"],
        [
            "railway",
            "variable",
            "list",
            "--service",
            sync_prod_db.DATABASE_SERVICE_NAME,
            "--environment",
            "production",
            "--json",
        ],
        ["psql", local_database_url, "-c", "SELECT current_database();"],
        sync_prod_db.build_railway_dump_command(dump_path, production_database_url),
        sync_prod_db.build_restore_command(dump_path, local_database_url),
    ]
    assert not dump_path.exists()


def test_sync_production_to_local_removes_dump_after_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    dump_path = tmp_path / "railway-prod.dump"
    local_database_url = "postgresql://fandom:fandom@localhost:5432/fandom_radar"
    production_database_url = (
        "postgresql://prod:secret@public.railway.app:5432/railway"
    )

    def fake_run(cmd, check, capture_output=False, text=False, **kwargs):
        if cmd == [
            "railway",
            "variable",
            "list",
            "--service",
            sync_prod_db.DATABASE_SERVICE_NAME,
            "--environment",
            "production",
            "--json",
        ]:
            return SimpleNamespace(
                returncode=0,
                stdout=json.dumps(
                    {sync_prod_db.DATABASE_PUBLIC_URL_KEY: production_database_url}
                ),
            )
        if cmd == sync_prod_db.build_railway_dump_command(
            dump_path, production_database_url
        ):
            dump_path.write_text("dump")
            return SimpleNamespace(returncode=0)
        if cmd == sync_prod_db.build_restore_command(dump_path, local_database_url):
            return SimpleNamespace(returncode=2)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(sync_prod_db.subprocess, "run", fake_run)

    with pytest.raises(sync_prod_db.SyncError, match="restore"):
        sync_prod_db.sync_production_to_local(local_database_url, dump_path)

    assert not dump_path.exists()
