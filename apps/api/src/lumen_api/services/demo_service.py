"""Single-tenant demo account: seed it, and reset it to the seeded state.

A reset deletes data, so it is never silent (ADR-0016):

1. only an account flagged ``is_demo`` is touched; any other account with the demo email is refused;
2. without an explicit confirmation the call stops and reports the rows it would remove;
3. a database backup is taken and verified first; if it fails, nothing is deleted.

The demo account is an ordinary user row. Everything it owns is created through the normal
services, so ledger rules (integer paise, ledger-derived balances) and user scoping apply to it
exactly as to any other account.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from lumen_api.core.config import Settings
from lumen_api.domain.audit import AuditAction, AuditActor
from lumen_api.domain.entities import User, WalletType
from lumen_api.domain.errors import ConflictError, ValidationError
from lumen_api.domain.repositories import CategoryRepository, UserDataRepository, UserRepository
from lumen_api.services.audit_service import AuditTrail
from lumen_api.services.budget_service import BudgetService
from lumen_api.services.database_backup import BackupFile, DatabaseBackup
from lumen_api.services.demo_wallets import demo_wallets
from lumen_api.services.goal_service import GoalService
from lumen_api.services.security import hash_password, verify_password
from lumen_api.services.wallet_service import WalletService

#: Monthly limits in paise, by system category name.
DEMO_BUDGETS: tuple[tuple[str, int], ...] = (
    ("Food & Dining", 900_000),
    ("Groceries", 700_000),
    ("Transport", 400_000),
    ("Shopping", 800_000),
    ("Entertainment", 300_000),
    ("Bills & Utilities", 600_000),
)

#: (name, target in paise, target date as (years ahead, month, day) or None, seed contribution)
DEMO_GOALS: tuple[tuple[str, int, tuple[int, int, int] | None, int], ...] = (
    ("Emergency fund", 30_000_000, None, 4_500_000),
    ("Goa trip", 6_000_000, (1, 3, 1), 1_000_000),
)


@dataclass(frozen=True, slots=True)
class DemoPlan:
    """What a seed would do to the account behind ``DEMO_USER_EMAIL``."""

    email: str
    user: User | None
    rows: dict[str, int]

    @property
    def total_rows(self) -> int:
        return sum(self.rows.values())


@dataclass(slots=True)
class DemoSeedResult:
    user_id: UUID
    created_user: bool
    purged_rows: dict[str, int] = field(default_factory=dict)
    wallets: int = 0
    budgets: int = 0
    goals: int = 0
    backup: BackupFile | None = None


def _month_key(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def _previous_month(d: date) -> date:
    return date(d.year - 1, 12, 1) if d.month == 1 else date(d.year, d.month - 1, 1)


class DemoService:
    """Creates the demo user if needed, then rebuilds its wallets, budgets and goals."""

    def __init__(
        self,
        *,
        settings: Settings,
        user_repo: UserRepository,
        user_data_repo: UserDataRepository,
        category_repo: CategoryRepository,
        wallet_service: WalletService,
        budget_service: BudgetService,
        goal_service: GoalService,
        backup: DatabaseBackup,
        audit: AuditTrail | None = None,
    ) -> None:
        self._audit = audit
        self._settings = settings
        self._users = user_repo
        self._user_data = user_data_repo
        self._categories = category_repo
        self._wallets = wallet_service
        self._budgets = budget_service
        self._goals = goal_service
        self._backup = backup

    def _credentials(self) -> tuple[str, str]:
        email = self._settings.demo_email_normalized
        secret = self._settings.demo_user_password
        password = secret.get_secret_value() if secret is not None else ""
        if not email or len(password) < 8:
            raise ValidationError(
                code="DEMO_CREDENTIALS_MISSING",
                message="Set DEMO_USER_EMAIL and DEMO_USER_PASSWORD (8+ characters) in .env.",
            )
        return email, password

    async def _account_rows(self) -> DemoPlan:
        email, _ = self._credentials()
        user = await self._users.get_by_email(email)
        rows = await self._user_data.count_user_data(user.id) if user is not None else {}
        return DemoPlan(email=email, user=user, rows=rows)

    async def plan(self) -> DemoPlan:
        """The rows a seed would remove. Refuses an existing account that is not flagged."""
        plan = await self._account_rows()
        if plan.user is not None and not plan.user.is_demo:
            raise ConflictError(
                code="DEMO_ACCOUNT_NOT_FLAGGED",
                message=(
                    f"Refusing to touch {plan.email}: an account with this email already exists "
                    f"and is not flagged as a demo account (it owns {plan.total_rows} rows). "
                    "Use another DEMO_USER_EMAIL, or run mark-demo if this account is disposable."
                ),
                details={"rows": plan.rows},
            )
        return plan

    async def adoption_plan(self) -> DemoPlan:
        """The existing account that ``mark_demo`` would flag, and the rows it owns."""
        plan = await self._account_rows()
        if plan.user is None:
            raise ConflictError(
                code="DEMO_ACCOUNT_MISSING",
                message=f"No account with the email {plan.email} exists. Run seed-demo instead.",
            )
        return plan

    async def mark_demo(self) -> DemoPlan:
        """Flag the existing account as the demo account. Deletes and changes nothing else."""
        plan = await self.adoption_plan()
        if plan.user is not None and not plan.user.is_demo:
            await self._users.mark_demo(plan.user.id)
        return plan

    async def seed(
        self,
        *,
        confirmed: bool = False,
        today: date | None = None,
        on_backup: Callable[[BackupFile], None] | None = None,
    ) -> DemoSeedResult:
        """Create the demo account, or rebuild it after a confirmed, backed-up purge.

        Idempotent: the result is the same seeded state however often it runs. ``confirmed`` is
        needed only when there are rows to delete.
        """
        _, password = self._credentials()
        plan = await self.plan()
        if plan.rows and not confirmed:
            listed = ", ".join(f"{table} {n}" for table, n in plan.rows.items())
            raise ConflictError(
                code="DEMO_RESET_NOT_CONFIRMED",
                message=(
                    f"This would delete {plan.total_rows} rows of {plan.email} ({listed}). "
                    "Nothing was deleted: confirm explicitly to continue."
                ),
                details={"rows": plan.rows},
            )
        backup: BackupFile | None = None
        if plan.rows:
            backup = await self._backup("before-demo-reset")
            if on_backup is not None:
                on_backup(backup)

        user = plan.user
        created = user is None
        if user is None:
            user = await self._users.create(
                email=plan.email,
                password_hash=hash_password(password),
                full_name=self._settings.demo_user_full_name,
                is_demo=True,
            )
        elif not verify_password(user.password_hash, password):
            # .env is the source of truth for the demo password.
            await self._users.update_password_hash(user.id, hash_password(password))

        result = DemoSeedResult(user_id=user.id, created_user=created, backup=backup)
        if plan.rows:
            result.purged_rows = await self._user_data.purge_demo_data(user.id)

        local_today = today or datetime.now(ZoneInfo(user.timezone)).date()
        wallet_ids: dict[WalletType, UUID] = {}
        for spec in demo_wallets():
            wallet = await self._wallets.create_wallet(
                user_id=user.id,
                name=spec.name,
                wallet_type=spec.type,
                opening_balance_minor=spec.opening_balance_minor,
                credit_limit_minor=spec.credit_limit_minor,
                account_last4=spec.account_last4,
            )
            wallet_ids[spec.type] = wallet.id
            result.wallets += 1

        categories = {c.name: c.id for c in await self._categories.list_for_user(user.id)}
        for cat_name, _amount in DEMO_BUDGETS:
            if cat_name not in categories:
                # Migration 0001 seeds these as system categories; a bare schema (create_all)
                # lacks them, so the demo owns its own copy rather than silently skipping.
                created_cat = await self._categories.create_for_user(user_id=user.id, name=cat_name)
                categories[cat_name] = created_cat.id
        for month in (_previous_month(local_today), local_today):
            for cat_name, amount in DEMO_BUDGETS:
                cat_id = categories[cat_name]
                await self._budgets.create_budget(
                    user_id=user.id,
                    category_id=cat_id,
                    month=_month_key(month),
                    amount_minor=amount,
                )
                result.budgets += 1

        for goal_name, target, when, contribution in DEMO_GOALS:
            target_date = (
                date(local_today.year + when[0], when[1], when[2]) if when is not None else None
            )
            goal = await self._goals.create_goal(
                user_id=user.id,
                name=goal_name,
                target_amount_minor=target,
                target_date=target_date,
            )
            if contribution:
                await self._goals.add_contribution(
                    user_id=user.id,
                    goal_id=goal.id,
                    wallet_id=wallet_ids[WalletType.BANK],
                    amount_minor=contribution,
                    contributed_at=datetime.now(UTC),
                    note="Seeded with the demo account",
                )
            result.goals += 1
        if self._audit is not None:
            await self._audit.record(
                AuditAction.DEMO_RESET if plan.rows else AuditAction.DEMO_SEEDED,
                actor=AuditActor.OPERATOR,
                target_type="account",
                target_id=user.id,
                user_id=user.id,
                metadata={"deleted_rows": sum(result.purged_rows.values())},
            )
        return result
