"""Operator commands: ``python -m lumen_api.cli <command>``.

Run inside the API container, for example ``docker compose exec api python -m lumen_api.cli
seed-demo``. Demo credentials come from DEMO_USER_EMAIL and DEMO_USER_PASSWORD (.env).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from collections.abc import Sequence

from lumen_api.core.config import get_settings
from lumen_api.core.database import create_isolated_session_factory
from lumen_api.services.factories import build_demo_service


async def _seed_demo() -> dict[str, object]:
    settings = get_settings()
    engine, session_factory = create_isolated_session_factory()
    try:
        async with session_factory() as session:
            result = await build_demo_service(session, settings).seed()
    finally:
        await engine.dispose()
    return {
        "user_id": str(result.user_id),
        "created_user": result.created_user,
        "purged_rows": result.purged_rows,
        "wallets": result.wallets,
        "budgets": result.budgets,
        "goals": result.goals,
    }


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="lumen_api.cli", description="Lumen operator commands")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("seed-demo", help="Create the demo user (if needed) and seed its data")
    sub.add_parser("reset-demo", help="Restore the demo user to its seeded state")
    args = parser.parse_args(argv)

    started = time.perf_counter()
    if args.command in ("seed-demo", "reset-demo"):
        # Seeding is idempotent: reset and seed both purge, then rebuild the same state.
        summary = asyncio.run(_seed_demo())
    else:  # pragma: no cover - argparse rejects unknown commands
        parser.error(f"unknown command {args.command}")
    summary["command"] = args.command
    summary["seconds"] = round(time.perf_counter() - started, 3)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
