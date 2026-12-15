"""PostgreSQL pg_dump backup utility keeping 7 rolling copies in data_lake/backups/."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BACKUP_DIR = REPO_ROOT / "data_lake" / "backups"


@dataclass(frozen=True)
class BackupResult:
    backup_file: Path
    size_bytes: int
    pruned_files: list[str]
    kept_count: int


def prune_rolling_backups(backup_dir: Path, *, keep: int = 7) -> list[str]:
    """Delete oldest `urjax_*.dump` / `urjax_*.sql*` backups beyond `keep` newest files."""
    if not backup_dir.exists() or keep < 1:
        return []
    files = sorted(
        (
            p
            for p in backup_dir.iterdir()
            if p.is_file() and (p.name.endswith(".dump") or ".sql" in p.name)
        ),
        key=lambda p: (p.stat().st_mtime, p.name),
        reverse=True,
    )
    removed: list[str] = []
    for old in files[keep:]:
        old.unlink(missing_ok=True)
        removed.append(old.name)
    return removed


def run_pg_backup(
    *,
    backup_dir: Path = DEFAULT_BACKUP_DIR,
    keep: int = 7,
    container_name: str = "urjax-postgis",
) -> BackupResult:
    """Run pg_dump into data_lake/backups/ and enforce `keep` rolling copies."""
    load_dotenv(REPO_ROOT / ".env", override=False)
    backup_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(UTC).strftime("%Y%m%d_%H%M%S_%f")
    out_file = backup_dir / f"urjax_{ts}.dump"

    db_url = os.environ.get(
        "DATABASE_URL",
        "postgresql+psycopg://urjax:urjax_dev_change_me@localhost:5432/urjax",
    )
    libpq_url = db_url.replace("postgresql+psycopg://", "postgresql://")

    pg_dump_bin = shutil.which("pg_dump")
    if pg_dump_bin:
        cmd = [pg_dump_bin, "-Fc", "--no-owner", "--no-acl", "-f", str(out_file), libpq_url]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            out_file.unlink(missing_ok=True)
            raise RuntimeError(f"pg_dump failed ({proc.returncode}): {proc.stderr.strip()}")
    else:
        docker_bin = shutil.which("docker")
        if not docker_bin:
            raise RuntimeError("Neither `pg_dump` nor `docker` CLI found in PATH.")
        parsed = urlparse(libpq_url)
        pg_user = parsed.username or os.environ.get("POSTGRES_USER", "urjax")
        pg_db = (parsed.path or "/urjax").lstrip("/") or os.environ.get("POSTGRES_DB", "urjax")
        cmd = [
            docker_bin,
            "exec",
            container_name,
            "pg_dump",
            "-U",
            pg_user,
            "-d",
            pg_db,
            "-Fc",
            "--no-owner",
            "--no-acl",
        ]
        proc_bytes = subprocess.run(cmd, capture_output=True, check=False)
        if proc_bytes.returncode != 0:
            raise RuntimeError(
                f"docker exec pg_dump failed ({proc_bytes.returncode}): "
                f"{proc_bytes.stderr.decode('utf-8', errors='replace').strip()}"
            )
        out_file.write_bytes(proc_bytes.stdout)

    size_bytes = out_file.stat().st_size
    if size_bytes <= 0:
        out_file.unlink(missing_ok=True)
        raise RuntimeError(f"Generated backup file is empty: {out_file}")

    pruned = prune_rolling_backups(backup_dir, keep=keep)
    kept_count = len(
        [
            p
            for p in backup_dir.iterdir()
            if p.is_file() and (p.name.endswith(".dump") or ".sql" in p.name)
        ]
    )
    return BackupResult(
        backup_file=out_file,
        size_bytes=size_bytes,
        pruned_files=pruned,
        kept_count=kept_count,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create rolling PostgreSQL pg_dump backups.")
    parser.add_argument(
        "--dir",
        default=str(DEFAULT_BACKUP_DIR),
        help="Backup output directory (default: data_lake/backups).",
    )
    parser.add_argument(
        "--keep",
        type=int,
        default=7,
        help="Number of rolling backup files to retain (default: 7).",
    )
    args = parser.parse_args(argv)
    res = run_pg_backup(backup_dir=Path(args.dir), keep=args.keep)
    print(
        f"Backup created: {res.backup_file} ({res.size_bytes} bytes), "
        f"kept={res.kept_count}, pruned={res.pruned_files}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
