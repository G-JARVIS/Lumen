"""``pg_dump`` backup taken before an operator command deletes data (see ``demo_service.py``).

The dump is the whole database in PostgreSQL's custom format, so one file restores either
everything or a single table (``pg_restore``). A backup that cannot be taken or cannot be read back
raises ``BackupError``, and the caller deletes nothing.
"""

from __future__ import annotations

import asyncio
import os
import shutil
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.engine import make_url

from lumen_api.domain.errors import ConflictError

BACKUP_TIMEOUT_SECONDS = 600.0


class BackupError(ConflictError):
    """The backup could not be taken, so the destructive step must not run."""

    def __init__(self, message: str) -> None:
        super().__init__(code="BACKUP_FAILED", message=f"{message} Nothing was deleted.")


@dataclass(frozen=True, slots=True)
class BackupFile:
    path: Path
    bytes: int


#: reason (a short slug used in the file name) -> the verified backup file.
DatabaseBackup = Callable[[str], Awaitable[BackupFile]]


async def _run(args: list[str], env: dict[str, str]) -> None:
    proc = await asyncio.create_subprocess_exec(
        *args,
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        _, stderr = await asyncio.wait_for(proc.communicate(), BACKUP_TIMEOUT_SECONDS)
    except TimeoutError as exc:
        proc.kill()
        await proc.wait()
        raise BackupError(f"{args[0]} did not finish in time.") from exc
    if proc.returncode != 0:
        detail = stderr.decode("utf-8", errors="replace").strip()[-500:]
        raise BackupError(f"{args[0]} exited with code {proc.returncode}: {detail}.")


def pg_dump_backup(database_url: str, directory: Path) -> DatabaseBackup:
    """A backup function writing ``<directory>/<db>-<UTC time>-<reason>.dump``."""

    async def _backup(reason: str) -> BackupFile:
        url = make_url(database_url)
        if url.get_backend_name() != "postgresql" or not url.database:
            raise BackupError("Backups need a PostgreSQL DATABASE_URL.")
        for tool in ("pg_dump", "pg_restore"):
            if shutil.which(tool) is None:
                raise BackupError(
                    f"{tool} is not installed here (run this command in the api container)."
                )
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        target = directory / f"{url.database}-{stamp}-{reason}.dump"
        partial = target.with_suffix(".dump.partial")
        # The password goes through the environment: arguments are visible in the process list.
        env = dict(os.environ)
        if url.password:
            env["PGPASSWORD"] = str(url.password)
        try:
            directory.mkdir(parents=True, exist_ok=True)
            await _run(
                [
                    "pg_dump",
                    "--format=custom",
                    "--no-password",
                    f"--host={url.host or 'localhost'}",
                    f"--port={url.port or 5432}",
                    *([f"--username={url.username}"] if url.username else []),
                    f"--dbname={url.database}",
                    f"--file={partial}",
                ],
                env,
            )
            # Reading the table of contents back proves the archive is complete enough to open.
            await _run(["pg_restore", "--list", str(partial)], env)
            partial.chmod(0o600)  # it holds every account's data
            partial.replace(target)
        except OSError as exc:
            raise BackupError(f"Could not write the backup to {directory}: {exc}.") from exc
        finally:
            partial.unlink(missing_ok=True)
        return BackupFile(path=target, bytes=target.stat().st_size)

    return _backup
