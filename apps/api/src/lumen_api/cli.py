"""Operator commands: ``python -m lumen_api.cli <command>``.

Run inside the API container, for example ``docker compose exec api python -m lumen_api.cli
seed-demo``. Demo credentials come from DEMO_USER_EMAIL and DEMO_USER_PASSWORD (.env).

``seed-demo`` and ``reset-demo`` only touch an account flagged ``is_demo``. When it has data, they
print the rows they would delete, need ``--yes`` (or the account's email typed at the prompt), and
write a ``pg_dump`` backup before deleting anything. Progress goes to stderr, the JSON summary to
stdout; a refused command exits with code 1.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from collections.abc import Sequence

from lumen_api.core.config import get_settings
from lumen_api.core.database import create_isolated_session_factory
from lumen_api.domain.errors import ConflictError, DomainError
from lumen_api.services.database_backup import BackupFile
from lumen_api.services.demo_service import DemoPlan
from lumen_api.services.factories import (
    build_demo_service,
    build_model_lifecycle_service,
    build_replay_service,
)


def _say(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _print_rows(plan: DemoPlan) -> None:
    width = max((len(name) for name in plan.rows), default=0)
    for table, count in plan.rows.items():
        _say(f"  {table:<{width}}  {count:>8}")
    _say(f"  {'total':<{width}}  {plan.total_rows:>8}")


def _confirm(email: str, *, assume_yes: bool) -> None:
    """Require ``--yes``, or the account's email typed at an interactive prompt."""
    if assume_yes:
        return
    if not sys.stdin.isatty():
        raise ConflictError(
            code="NOT_CONFIRMED",
            message="Not confirmed, nothing was changed. Re-run with --yes to go ahead.",
        )
    _say(f"Type {email} to confirm, or anything else to cancel:")
    if input().strip().lower() != email:
        raise ConflictError(code="NOT_CONFIRMED", message="Cancelled. Nothing was changed.")


def _backup_done(backup: BackupFile) -> None:
    _say(f"Backup written to {backup.path} ({backup.bytes} bytes). Deleting and rebuilding...")


async def _seed_demo(*, assume_yes: bool, replay_days: int = 0) -> dict[str, object]:
    settings = get_settings()
    engine, session_factory = create_isolated_session_factory()
    try:
        async with session_factory() as session:
            service = build_demo_service(session, settings)
            plan = await service.plan()
            if plan.rows:
                _say(f"This permanently deletes the data of the demo account {plan.email}:")
                _print_rows(plan)
                _confirm(plan.email, assume_yes=assume_yes)
            result = await service.seed(confirmed=True, on_backup=_backup_done)
            replayed = 0
            if replay_days:
                user = (await service.plan()).user
                assert user is not None
                run = await build_replay_service(session, settings).replay_days(
                    user, days=replay_days
                )
                replayed = run.labels_stored
    finally:
        await engine.dispose()
    return {
        "user_id": str(result.user_id),
        "created_user": result.created_user,
        "backup": str(result.backup.path) if result.backup is not None else None,
        "purged_rows": result.purged_rows,
        "wallets": result.wallets,
        "budgets": result.budgets,
        "goals": result.goals,
        "replayed_rows": replayed,
    }


async def _mark_demo(*, assume_yes: bool) -> dict[str, object]:
    settings = get_settings()
    engine, session_factory = create_isolated_session_factory()
    try:
        async with session_factory() as session:
            service = build_demo_service(session, settings)
            plan = await service.adoption_plan()
            already = plan.user is not None and plan.user.is_demo
            if not already:
                _say(
                    f"This flags {plan.email} as the demo account. Nothing is deleted now, but "
                    "anyone can then enter it without a password (DEMO_MODE_ENABLED) and "
                    "reset-demo may erase its data:"
                )
                _print_rows(plan)
                _confirm(plan.email, assume_yes=assume_yes)
                await service.mark_demo()
    finally:
        await engine.dispose()
    return {"email": plan.email, "already_flagged": already, "is_demo": True, "rows": plan.rows}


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
                "min_merchants": req.min_merchants,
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
    for name, text in (
        ("seed-demo", "Create the demo user (if needed) and seed its data"),
        ("reset-demo", "Restore the demo user to its seeded state"),
        ("mark-demo", "Flag the existing DEMO_USER_EMAIL account as the demo user"),
    ):
        command = sub.add_parser(name, help=text)
        command.add_argument("--yes", action="store_true", help="Confirm without a prompt")
        if name != "mark-demo":
            command.add_argument(
                "--replay-days",
                type=int,
                choices=range(0, 366),
                default=0,
                metavar="N",
                help="Then import N days of held-out transactions (needs ml.registry.setup)",
            )
    retrain = sub.add_parser("retrain", help="Queue a categoriser retrain on the trainer service")
    retrain.add_argument("--wait", type=float, default=0.0, help="Seconds to wait for the result")
    args = parser.parse_args(argv)

    started = time.perf_counter()
    try:
        if args.command in ("seed-demo", "reset-demo"):
            # Seeding is idempotent: reset and seed both purge, then rebuild the same state.
            summary = asyncio.run(_seed_demo(assume_yes=args.yes, replay_days=args.replay_days))
        elif args.command == "mark-demo":
            summary = asyncio.run(_mark_demo(assume_yes=args.yes))
        elif args.command == "retrain":
            summary = asyncio.run(_retrain(args.wait))
        else:  # pragma: no cover - argparse rejects unknown commands
            parser.error(f"unknown command {args.command}")
    except DomainError as exc:
        _say(f"{exc.code}: {exc.message}")
        raise SystemExit(1) from exc
    summary["command"] = args.command
    summary["seconds"] = round(time.perf_counter() - started, 3)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
