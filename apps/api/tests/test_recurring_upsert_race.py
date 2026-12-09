"""Phase 8c: concurrent analysis tasks racing to create the same recurring candidate.

Found in the Phase 8c Docker run: two Celery analysis tasks for one user both saw no
row for a merchant and both inserted; the loser hit uq_recurring_candidates_user_merchant
and the whole transaction analysis failed. The race is forced deterministically here by
inserting the competing row from a second session between the repository's SELECT and
INSERT.
"""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import uuid4

from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lumen_api.repositories.insight_repo import SqlAlchemyRecurringRepository
from lumen_api.repositories.models import RecurringCandidateModel, UserModel


def _candidate(user_id: Any, merchant: str, amount_minor: int) -> RecurringCandidateModel:
    now = datetime.now(UTC)
    return RecurringCandidateModel(
        user_id=user_id,
        merchant_norm=merchant,
        interval="monthly",
        amount_minor=amount_minor,
        annualised_cost_minor=amount_minor * 12,
        expected_next_date=date(2026, 7, 1),
        confidence=Decimal("0.7000"),
        is_variable=False,
        occurrence_count=3,
        reason="competing task",
        config_version="1.0",
        status="detected",
        created_at=now,
        updated_at=now,
    )


async def test_upsert_survives_concurrent_insert_and_stays_user_scoped(
    test_app: tuple[FastAPI, async_sessionmaker[AsyncSession]],
) -> None:
    _, session_factory = test_app
    user_a, user_b = uuid4(), uuid4()
    async with session_factory() as s:
        for uid, email in ((user_a, "race_a@example.in"), (user_b, "race_b@example.in")):
            s.add(UserModel(id=uid, email=email, password_hash="x"))
        await s.commit()
        # User B already tracks the same merchant: must not be touched by A's upsert.
        s.add(_candidate(user_b, "netflix monthly", 19_900))
        await s.commit()

    async with session_factory() as session_a:
        real_execute = session_a.execute
        raced = False

        async def execute_then_race(*args: Any, **kwargs: Any) -> Any:
            nonlocal raced
            result = await real_execute(*args, **kwargs)
            if not raced:
                raced = True
                async with session_factory() as session_b:  # the competing Celery task
                    session_b.add(_candidate(user_a, "netflix monthly", 64_900))
                    await session_b.commit()
            return result

        session_a.execute = execute_then_race  # type: ignore[method-assign]
        repo = SqlAlchemyRecurringRepository(session_a)
        out = await repo.upsert_detected_for_user(
            user_id=user_a,
            merchant_norm="netflix monthly",
            interval="monthly",
            amount_minor=64_900,
            annualised_cost_minor=778_800,
            expected_next_date=date(2026, 7, 15),
            confidence=0.855,
            is_variable=False,
            occurrence_count=4,
            reason="this task",
            config_version="1.0",
        )

    assert raced, "the competing insert must have happened between SELECT and INSERT"
    assert out is not None
    assert out.occurrence_count == 4  # the winner's row was updated with this task's values

    async with session_factory() as s:
        rows = (
            (
                await s.execute(
                    select(RecurringCandidateModel).where(
                        RecurringCandidateModel.merchant_norm == "netflix monthly"
                    )
                )
            )
            .scalars()
            .all()
        )
    by_user = {r.user_id: r for r in rows}
    assert len(rows) == 2 and set(by_user) == {user_a, user_b}
    assert by_user[user_a].occurrence_count == 4
    assert by_user[user_a].reason == "this task"
    assert by_user[user_b].amount_minor == 19_900  # isolation: user B untouched
    assert by_user[user_b].reason == "competing task"
