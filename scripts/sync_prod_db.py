import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from dotenv import load_dotenv

REQUIRED_BINARIES = ("docker", "railway", "psql")
DEFAULT_DUMP_PATH = Path(".tmp/railway-prod.dump")
DATABASE_SERVICE_NAME = os.getenv("RAILWAY_DATABASE_SERVICE", "Postgres")
DATABASE_PUBLIC_URL_KEY = "DATABASE_PUBLIC_URL"
DOCKER_HOST_GATEWAY = "host.docker.internal"
POSTGRES_CLIENT_IMAGE = "postgres:17"


class SyncError(RuntimeError):
    pass


def build_railway_dump_command(
    dump_path: Path, production_database_url: str
) -> list[str]:
    dump_dir = dump_path.parent.resolve()
    return [
        "docker",
        "run",
        "--rm",
        f"--add-host={DOCKER_HOST_GATEWAY}:host-gateway",
        "--volume",
        f"{dump_dir}:/dump",
        POSTGRES_CLIENT_IMAGE,
        "pg_dump",
        "--format=custom",
        "--no-owner",
        "--no-privileges",
        "--file",
        f"/dump/{dump_path.name}",
        "--dbname",
        production_database_url,
    ]


def rewrite_database_url_for_docker(database_url: str) -> str:
    parts = urlsplit(database_url)
    if parts.hostname not in {"localhost", "127.0.0.1"}:
        return database_url

    auth = ""
    if parts.username:
        auth = parts.username
        if parts.password:
            auth += f":{parts.password}"
        auth += "@"

    port = f":{parts.port}" if parts.port else ""
    netloc = f"{auth}{DOCKER_HOST_GATEWAY}{port}"
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


def build_restore_command(dump_path: Path, local_database_url: str) -> list[str]:
    dump_dir = dump_path.parent.resolve()
    docker_database_url = rewrite_database_url_for_docker(local_database_url)
    # pg_restore 17 emits `SET transaction_timeout = 0;`, which Postgres 16 rejects.
    restore_script = (
        "set -euo pipefail; "
        f'pg_restore --clean --if-exists --no-owner --no-privileges --file - "/dump/{dump_path.name}" '
        "| sed '/^SET transaction_timeout = 0;$/d' "
        '| psql --dbname "$LOCAL_DATABASE_URL" -v ON_ERROR_STOP=1'
    )
    return [
        "docker",
        "run",
        "--rm",
        f"--add-host={DOCKER_HOST_GATEWAY}:host-gateway",
        "--volume",
        f"{dump_dir}:/dump",
        "--env",
        f"LOCAL_DATABASE_URL={docker_database_url}",
        POSTGRES_CLIENT_IMAGE,
        "bash",
        "-lc",
        restore_script,
    ]


def ensure_required_binaries() -> None:
    missing = [name for name in REQUIRED_BINARIES if shutil.which(name) is None]
    if missing:
        raise SyncError(f"Missing required tools: {', '.join(missing)}")


def get_local_database_url() -> str:
    local_database_url = os.getenv("DATABASE_URL")
    if not local_database_url:
        raise SyncError(
            "DATABASE_URL must be set locally before syncing production data."
        )
    return local_database_url


def get_production_database_url() -> str:
    result = subprocess.run(
        [
            "railway",
            "variable",
            "list",
            "--service",
            DATABASE_SERVICE_NAME,
            "--environment",
            "production",
            "--json",
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise SyncError(
            f"Failed to load Railway variables for {DATABASE_SERVICE_NAME} with exit code {result.returncode}."
        )

    try:
        variables = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise SyncError("Failed to parse Railway database service variables.") from exc

    if isinstance(variables, list):
        variables = {
            item.get("name"): item.get("value")
            for item in variables
            if isinstance(item, dict)
        }

    production_database_url = variables.get(DATABASE_PUBLIC_URL_KEY)
    if not production_database_url:
        raise SyncError(
            f"{DATABASE_PUBLIC_URL_KEY} is missing from the Railway {DATABASE_SERVICE_NAME} service."
        )
    return production_database_url


def run_checked(command: list[str], label: str) -> None:
    result = subprocess.run(command, check=False)
    if result.returncode != 0:
        raise SyncError(f"{label} failed with exit code {result.returncode}.")


def sync_production_to_local(
    local_database_url: str, dump_path: Path = DEFAULT_DUMP_PATH
) -> None:
    dump_path.parent.mkdir(parents=True, exist_ok=True)
    dump_path.unlink(missing_ok=True)

    try:
        print("Warning: replacing local database with Railway production data.")
        run_checked(["railway", "status"], "Railway status")
        production_database_url = get_production_database_url()
        run_checked(
            ["psql", local_database_url, "-c", "SELECT current_database();"],
            "Local database connectivity check",
        )
        run_checked(
            build_railway_dump_command(dump_path, production_database_url),
            "Production dump",
        )
        if not dump_path.exists():
            raise SyncError("Production dump did not produce a local dump file.")
        run_checked(
            build_restore_command(dump_path, local_database_url),
            "Local database restore",
        )
    finally:
        dump_path.unlink(missing_ok=True)


def main() -> None:
    load_dotenv()

    try:
        ensure_required_binaries()
        local_database_url = get_local_database_url()
        sync_production_to_local(local_database_url)
    except SyncError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
