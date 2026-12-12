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
from lumen_api.services.factories import build_demo_service, build_model_lifecycle_service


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


async def _retrain(wait_seconds: float) -> dict[str, object]:
    settings = get_settings()
    engine, session_factory = create_isolated_session_factory()
    try:
        async with session_factory() as session:
            lifecycle = build_model_lifecycle_service(session, settings)
            req = await lifecycle.request_retrain(requested_by="cli")
            out: dict[str, object] = {
                "task_id": req.task_id,
                "min_corrections": req.min_corrections,
                "feedback_rows": req.feedback_rows,
                "eligible_merchants": [
                    {"merchant": e.merchant, "label": e.label, "corrections": e.corrections}
                    for e in req.eligible
                ],
            }
            deadline = time.monotonic() + wait_seconds
            state = lifecycle.task_state(req.task_id)
            while state.state not in ("SUCCESS", "FAILURE") and time.monotonic() < deadline:
                await asyncio.sleep(2)
                state = lifecycle.task_state(req.task_id)
            out["state"] = state.state
            out["result"] = state.result
            out["error"] = state.error
            return out
    finally:
        await engine.dispose()


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="lumen_api.cli", description="Lumen operator commands")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("seed-demo", help="Create the demo user (if needed) and seed its data")
    sub.add_parser("reset-demo", help="Restore the demo user to its seeded state")
    retrain = sub.add_parser("retrain", help="Queue a categoriser retrain on the trainer service")
    retrain.add_argument("--wait", type=float, default=0.0, help="Seconds to wait for the result")
    args = parser.parse_args(argv)

    started = time.perf_counter()
    if args.command in ("seed-demo", "reset-demo"):
        # Seeding is idempotent: reset and seed both purge, then rebuild the same state.
        summary = asyncio.run(_seed_demo())
    elif args.command == "retrain":
        summary = asyncio.run(_retrain(args.wait))
    else:  # pragma: no cover - argparse rejects unknown commands
        parser.error(f"unknown command {args.command}")
    summary["command"] = args.command
    summary["seconds"] = round(time.perf_counter() - started, 3)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
