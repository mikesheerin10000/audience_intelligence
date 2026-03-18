import os
import shutil
import subprocess
import sys
from pathlib import Path

from dotenv import load_dotenv


REQUIRED_BINARIES = ("railway", "pg_dump", "pg_restore", "psql")
DEFAULT_DUMP_PATH = Path(".tmp/railway-prod.dump")


class SyncError(RuntimeError):
    pass


def build_railway_dump_command(dump_path: Path) -> list[str]:
    return [
        "railway",
        "run",
        "--no-local",
        "sh",
        "-lc",
        f'pg_dump --format=custom --no-owner --no-privileges --file "{dump_path}" "$DATABASE_URL"',
    ]


def build_restore_command(dump_path: Path, local_database_url: str) -> list[str]:
    return [
        "pg_restore",
        "--clean",
        "--if-exists",
        "--no-owner",
        "--no-privileges",
        "--dbname",
        local_database_url,
        str(dump_path),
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
        run_checked(
            ["psql", local_database_url, "-c", "SELECT current_database();"],
            "Local database connectivity check",
        )
        run_checked(build_railway_dump_command(dump_path), "Production dump")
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
