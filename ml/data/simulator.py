from __future__ import annotations

import hashlib
import random
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from ml.data.schema import CategoryMapper


class Persona(StrEnum):
    STUDENT = "student"
    SALARIED = "salaried"
    FREELANCER = "freelancer"
    # Demo households (see ml/data/household.py). BALANCED is the app's default: it saves about
    # 10-25% of its income. STRETCHED spends more than it earns, to show overdrawn wallets.
    # The three personas above feed the published ML evaluations: never change their streams.
    BALANCED = "balanced"
    STRETCHED = "stretched"


@dataclass(frozen=True, slots=True)
class SimulatedTransaction:
    occurred_at: datetime
    amount_minor: int
    txn_type: str  # "income" | "expense"
    merchant_raw: str
    merchant_canonical: str
    category_hint: str
    wallet_type: str  # "bank" | "upi" | "credit_card" | "cash" | "savings"
    description: str
    payment_rail: str  # "UPI" | "POS" | "NEFT" | "IMPS" | "ACH" | "CASH"
    external_id: str
    is_anomaly: bool = False
    anomaly_type: str | None = None


ALL_ANOMALY_TYPES: tuple[str, ...] = (
    "amount_spike",
    "odd_hour",
    "new_merchant_large",
    "duplicate_charge",
    "burst_small",
)


@dataclass(frozen=True, slots=True)
class _MerchantTemplate:
    canonical: str
    raw_variants: tuple[str, ...]
    category_hint: str
    min_paise: int
    max_paise: int
    rails: tuple[str, ...]
    wallets: tuple[str, ...]
    weight: int = 10


_VPA_HANDLES = ("okaxis", "okicici", "ybl", "paytm", "ibl", "axl")
_CITIES = ("MUMBAI", "BENGALURU", "DELHI", "HYDERABAD", "PUNE", "CHENNAI")

_COMMON_MERCHANTS: tuple[_MerchantTemplate, ...] = (
    _MerchantTemplate(
        canonical="Swiggy",
        raw_variants=(
            "SWIGGY",
            "SWIGGY INSTAMART",
            "BUNDL TECHNOLOGIES SWIGGY",
            "Swiggy Food",
        ),
        category_hint="Food & Dining",
        min_paise=15000,
        max_paise=75000,
        rails=("UPI", "POS"),
        wallets=("upi", "credit_card"),
        weight=18,
    ),
    _MerchantTemplate(
        canonical="Zomato",
        raw_variants=("ZOMATO", "ZOMATO MEDIA PVT LTD", "Zomato Order", "ZOMATO*BLR"),
        category_hint="Food & Dining",
        min_paise=18000,
        max_paise=85000,
        rails=("UPI", "POS"),
        wallets=("upi", "credit_card"),
        weight=16,
    ),
    _MerchantTemplate(
        canonical="Blinkit",
        raw_variants=(
            "BLINKIT",
            "GROFERS BLINKIT",
            "BLINKIT GROCERY",
            "Blinkit Express",
        ),
        category_hint="Groceries",
        min_paise=12000,
        max_paise=140000,
        rails=("UPI",),
        wallets=("upi",),
        weight=14,
    ),
    _MerchantTemplate(
        canonical="Zepto",
        raw_variants=("ZEPTO", "KIRANAKART ZEPTO", "ZEPTO NOW"),
        category_hint="Groceries",
        min_paise=11000,
        max_paise=95000,
        rails=("UPI",),
        wallets=("upi",),
        weight=12,
    ),
    _MerchantTemplate(
        canonical="Uber",
        raw_variants=("UBER INDIA", "UBER TRIP", "UBER*RIDE", "Uber Auto"),
        category_hint="Transport",
        min_paise=8500,
        max_paise=55000,
        rails=("UPI", "POS"),
        wallets=("upi", "credit_card"),
        weight=14,
    ),
    _MerchantTemplate(
        canonical="Rapido",
        raw_variants=("RAPIDO BIKE", "ROPPEN RAPIDO", "RAPIDO AUTO"),
        category_hint="Transport",
        min_paise=4500,
        max_paise=18000,
        rails=("UPI",),
        wallets=("upi",),
        weight=10,
    ),
    _MerchantTemplate(
        canonical="Chai Point",
        raw_variants=("CHAI POINT", "CHAI SUTTA BAR", "LOCAL TEA STALL", "CHAIWALA"),
        category_hint="Food & Dining",
        min_paise=2000,
        max_paise=15000,
        rails=("UPI", "CASH"),
        wallets=("upi", "cash"),
        weight=16,
    ),
    _MerchantTemplate(
        canonical="DMart",
        raw_variants=("DMART READY", "AVENUE SUPERMARTS DMART", "D-MART"),
        category_hint="Groceries",
        min_paise=45000,
        max_paise=350000,
        rails=("POS", "UPI"),
        wallets=("credit_card", "bank", "upi"),
        weight=8,
    ),
    _MerchantTemplate(
        canonical="Amazon India",
        raw_variants=("AMAZON PAY INDIA", "AMZN MKTP IN", "AMAZON.IN", "Amazon Retail"),
        category_hint="Shopping",
        min_paise=35000,
        max_paise=450000,
        rails=("UPI", "POS"),
        wallets=("credit_card", "upi", "bank"),
        weight=10,
    ),
    _MerchantTemplate(
        canonical="Apollo Pharmacy",
        raw_variants=("APOLLO PHARMACY", "MEDPLUS PHARMACY", "1MG TATA HEALTH"),
        category_hint="Healthcare",
        min_paise=12000,
        max_paise=160000,
        rails=("UPI", "POS", "CASH"),
        wallets=("upi", "cash", "credit_card"),
        weight=6,
    ),
    _MerchantTemplate(
        canonical="BookMyShow",
        raw_variants=("BOOKMYSHOW", "BIGTREE BOOKMYSHOW", "PVR INOX CINEMAS"),
        category_hint="Entertainment",
        min_paise=25000,
        max_paise=150000,
        rails=("UPI", "POS"),
        wallets=("credit_card", "upi"),
        weight=6,
    ),
    _MerchantTemplate(
        canonical="IndianOil",
        raw_variants=("INDIANOIL PETROL", "HPCL FUEL STATION", "BPCL COCO"),
        category_hint="Transport",
        min_paise=30000,
        max_paise=280000,
        rails=("POS", "UPI", "CASH"),
        wallets=("credit_card", "upi", "cash"),
        weight=6,
    ),
)

_PERSONA_CONFIG: dict[Persona, dict[str, object]] = {
    Persona.STUDENT: {
        "salary_day": 5,
        "salary_min_paise": 1500000,
        "salary_max_paise": 2500000,
        "salary_raw": "NEFT/CR/PARENT ALLOWANCE",
        "rent_day": 2,
        "rent_min_paise": 750000,
        "rent_max_paise": 1150000,
        "rent_raw": "STNZA LIVING PG HOSTEL",
        "weekday_min": 2,
        "weekday_max": 4,
        "weekend_min": 4,
        "weekend_max": 6,
        "amount_scale_num": 65,
        "amount_scale_den": 100,
        "subscriptions": (
            (10, "Spotify India", "ACH/DR/SPOTIFY INDIA/SUB", 11900),
            (15, "Jio Prepaid", "UPI/JIO PREPAID RECHARGE", 29900),
            (22, "YouTube Premium", "ACH/DR/GOOGLE YOUTUBE/SUB", 14900),
        ),
        "allowed_wallets": ("upi", "bank", "cash"),
    },
    Persona.SALARIED: {
        "salary_day": 1,
        "salary_min_paise": 7500000,
        "salary_max_paise": 14000000,
        "salary_raw": "NEFT/CR/ACME TECH INDIA PVT LTD SAL",
        "rent_day": 3,
        "rent_min_paise": 1800000,
        "rent_max_paise": 3200000,
        "rent_raw": "LANDLORD RENT MUMBAI",
        "weekday_min": 3,
        "weekday_max": 4,
        "weekend_min": 4,
        "weekend_max": 7,
        "amount_scale_num": 100,
        "amount_scale_den": 100,
        "subscriptions": (
            (5, "Netflix India", "ACH/DR/NETFLIX INDIA/AUTOPAY", 64900),
            (10, "Airtel Fiber", "UPI/AIRTEL BROADBAND/BILL", 99900),
            (15, "Cult.fit", "ACH/DR/CUREFIT HEALTH/SUB", 149900),
            (20, "Amazon Prime", "ACH/DR/AMAZON PRIME/AUTOPAY", 29900),
        ),
        "allowed_wallets": ("bank", "upi", "credit_card", "cash"),
    },
    Persona.FREELANCER: {
        "salary_day": 7,
        "salary_min_paise": 3200000,
        "salary_max_paise": 8500000,
        "salary_raw": "NEFT/INVOICE/CLIENT STUDIO PAYOUT",
        "rent_day": 4,
        "rent_min_paise": 1400000,
        "rent_max_paise": 2600000,
        "rent_raw": "WEWORK COWORKING & STUDIO RENT",
        "weekday_min": 3,
        "weekday_max": 4,
        "weekend_min": 4,
        "weekend_max": 6,
        "amount_scale_num": 110,
        "amount_scale_den": 100,
        "subscriptions": (
            (6, "AWS India", "POS/AWS CLOUD BILLING/MUMBAI", 249900),
            (12, "Adobe Creative", "ACH/DR/ADOBE SYSTEMS/SUB", 169900),
            (18, "Figma", "POS/FIGMA INC/INTL", 125000),
            (24, "Blue Tokai", "UPI/BLUE TOKAI COFFEE/SUB", 55000),
        ),
        "allowed_wallets": ("bank", "upi", "credit_card", "savings"),
    },
    Persona.BALANCED: {
        "salary_day": 1,
        "salary_min_paise": 10800000,
        "salary_max_paise": 11200000,
        "salary_raw": "NEFT/CR/ACME TECH INDIA PVT LTD SAL",
        "rent_day": 3,
        "rent_min_paise": 2400000,
        "rent_max_paise": 2400000,
        "rent_raw": "LANDLORD RENT MUMBAI",
        "weekday_min": 2,
        "weekday_max": 4,
        "weekend_min": 3,
        "weekend_max": 5,
        "amount_scale_num": 76,
        "amount_scale_den": 100,
        "festival_extra": (0, 1),
        "festival_bump": (100, 115),
        "anomaly_scale": (30, 100),
        "subscriptions": (
            (5, "Netflix India", "ACH/DR/NETFLIX INDIA/AUTOPAY", 64900),
            (10, "Airtel Fiber", "UPI/AIRTEL BROADBAND/BILL", 99900),
            (15, "Cult.fit", "ACH/DR/CUREFIT HEALTH/SUB", 149900),
            (20, "Amazon Prime", "ACH/DR/AMAZON PRIME/AUTOPAY", 29900),
        ),
        "allowed_wallets": ("bank", "upi", "credit_card", "cash"),
    },
    Persona.STRETCHED: {
        "salary_day": 1,
        "salary_min_paise": 6400000,
        "salary_max_paise": 6800000,
        "salary_raw": "NEFT/CR/NIMBUS RETAIL PVT LTD SAL",
        "rent_day": 3,
        "rent_min_paise": 2000000,
        "rent_max_paise": 2000000,
        "rent_raw": "LANDLORD RENT MUMBAI",
        "weekday_min": 2,
        "weekday_max": 4,
        "weekend_min": 3,
        "weekend_max": 5,
        "amount_scale_num": 68,
        "amount_scale_den": 100,
        "festival_extra": (0, 1),
        "festival_bump": (100, 115),
        "anomaly_scale": (30, 100),
        "subscriptions": (
            (5, "Netflix India", "ACH/DR/NETFLIX INDIA/AUTOPAY", 64900),
            (10, "Airtel Fiber", "UPI/AIRTEL BROADBAND/BILL", 99900),
            (15, "Cult.fit", "ACH/DR/CUREFIT HEALTH/SUB", 149900),
            (20, "Amazon Prime", "ACH/DR/AMAZON PRIME/AUTOPAY", 29900),
        ),
        "allowed_wallets": ("bank", "upi", "credit_card", "cash"),
    },
}

_ANOMALY_TEMPLATES: tuple[tuple[str, str, str, int, int], ...] = (
    (
        "Apple India Store",
        "POS/APPLE BKC MUMBAI/ELECTRONICS",
        "Shopping",
        4500000,
        9500000,
    ),
    ("MakeMyTrip Flight", "POS/MAKEMYTRIP/FLIGHT BOOKING", "Travel", 1200000, 3800000),
    ("Max Healthcare", "POS/MAX HOSPITAL/EMERGENCY", "Healthcare", 1500000, 4200000),
    (
        "Unknown International POS",
        "POS/INTL-MERCHANT-9921/SUSPICIOUS",
        "Shopping",
        1800000,
        5200000,
    ),
)


def _is_festival_day(d: date) -> bool:
    """Return True for major Indian festival/holiday shopping windows."""
    m, day = d.month, d.day
    if m == 10 and 18 <= day <= 31:
        return True
    if m == 11 and 1 <= day <= 15:
        return True
    if m == 12 and 22 <= day <= 31:
        return True
    if m == 3 and 10 <= day <= 18:
        return True
    return m == 8 and 13 <= day <= 16


def _add_noise(rng: random.Random, text: str) -> str:
    """Inject realistic banking narration noise (casing, spacing, suffixes)."""
    roll = rng.random()
    if roll < 0.25:
        return f"  {text.lower()}  "
    if roll < 0.50:
        return text.replace(" ", "  ")
    if roll < 0.70:
        return f"{text} PVT LTD"
    return text


def _format_rail_string(
    rng: random.Random,
    *,
    rail: str,
    merchant_raw: str,
) -> tuple[str, str]:
    """Return (formatted_raw_narration, external_id)."""
    ref = str(rng.randint(100000000, 999999999))
    noisy = _add_noise(rng, merchant_raw).strip()
    if rail == "UPI":
        vpa = rng.choice(_VPA_HANDLES)
        return f"UPI/{ref}/{noisy}/{vpa}", f"UPI-{ref}"
    if rail == "POS":
        city = rng.choice(_CITIES)
        card = f"4321{rng.randint(10, 99)}XXXXXX{rng.randint(1000, 9999)}"
        return f"POS/{card}/{noisy}/{city}", f"POS-{ref}"
    if rail == "NEFT":
        return f"NEFT/CR/{ref}/{noisy}", f"NEFT-{ref}"
    if rail == "IMPS":
        return f"IMPS/P2A/{ref}/{noisy}", f"IMPS-{ref}"
    if rail == "ACH":
        return f"ACH/DR/{ref}/{noisy}", f"ACH-{ref}"
    return f"CASH/{ref}/{noisy}", f"CASH-{ref}"


def _make_external_id(seed: int, seq: int, prefix: str) -> str:
    digest = hashlib.sha256(f"{seed}:{seq}:{prefix}".encode()).hexdigest()[:12]
    return f"sim-{prefix.lower()}-{digest}"


_PERSONA_HOUR_WEIGHTS: dict[Persona, tuple[int, ...]] = {
    # Hours 0..23: daytime/evening peaks per persona, near-zero in 01:00-04:59
    Persona.STUDENT: (
        1,
        0,
        0,
        0,
        0,
        0,
        1,
        2,
        4,
        6,
        8,
        10,
        14,
        14,
        10,
        8,
        9,
        11,
        14,
        16,
        15,
        12,
        8,
        3,
    ),
    Persona.SALARIED: (
        0,
        0,
        0,
        0,
        0,
        0,
        1,
        3,
        7,
        10,
        9,
        8,
        14,
        14,
        8,
        6,
        7,
        10,
        15,
        18,
        16,
        11,
        5,
        1,
    ),
    Persona.FREELANCER: (
        1,
        0,
        0,
        0,
        0,
        0,
        1,
        2,
        5,
        8,
        11,
        12,
        13,
        12,
        11,
        10,
        11,
        12,
        14,
        15,
        13,
        9,
        4,
        2,
    ),
}
_HOURS_24 = tuple(range(24))


def _pick_normal_hour(rng: random.Random, persona_enum: Persona) -> int:
    weights = _PERSONA_HOUR_WEIGHTS.get(persona_enum, _PERSONA_HOUR_WEIGHTS[Persona.SALARIED])
    return rng.choices(_HOURS_24, weights=weights, k=1)[0]


def _pick_wallet(
    rng: random.Random,
    candidates: tuple[str, ...],
    allowed: tuple[str, ...],
) -> str:
    intersection = [w for w in candidates if w in allowed]
    if intersection:
        return rng.choice(intersection)
    return rng.choice(allowed)


def iter_transactions(
    *,
    persona: Persona | str = Persona.SALARIED,
    days: int = 30,
    start_date: date | None = None,
    seed: int = 42,
    inject_anomalies: bool = True,
    anomaly_types: tuple[str, ...] | None = None,
    anomaly_rate: float = 0.025,
) -> Iterator[SimulatedTransaction]:
    """Deterministically generate realistic Indian transactions day-by-day."""
    if days <= 0:
        return

    resolved_persona = Persona(persona)
    cfg = _PERSONA_CONFIG[resolved_persona]
    rng = random.Random(seed)

    base_date = start_date or (datetime.now(UTC).date() - timedelta(days=days - 1))
    allowed_wallets: tuple[str, ...] = cfg["allowed_wallets"]  # type: ignore[assignment]
    scale_num: int = cfg["amount_scale_num"]  # type: ignore[assignment]
    scale_den: int = cfg["amount_scale_den"]  # type: ignore[assignment]
    subscriptions: tuple[tuple[int, str, str, int], ...] = cfg["subscriptions"]  # type: ignore[assignment]
    festival_extra = cast(tuple[int, int], cfg.get("festival_extra", (1, 3)))
    festival_bump = cast(tuple[int, int], cfg.get("festival_bump", (125, 175)))
    anomaly_num, anomaly_den = cast(tuple[int, int], cfg.get("anomaly_scale", (1, 1)))
    weights = [m.weight for m in _COMMON_MERCHANTS]
    seq = 0

    for day_offset in range(days):
        cur_date = base_date + timedelta(days=day_offset)
        is_weekend = cur_date.weekday() >= 5
        is_festival = _is_festival_day(cur_date)

        # 1. Fixed salary / allowance / freelancer invoice payouts
        salary_day: int = cfg["salary_day"]  # type: ignore[assignment]
        is_salary_day = cur_date.day == salary_day
        is_freelancer_payout = resolved_persona == Persona.FREELANCER and cur_date.day in (
            7,
            17,
            26,
        )
        if is_salary_day or is_freelancer_payout:
            sal_min: int = cfg["salary_min_paise"]  # type: ignore[assignment]
            sal_max: int = cfg["salary_max_paise"]  # type: ignore[assignment]
            amount = rng.randint(sal_min, sal_max)
            raw_str, _ = _format_rail_string(rng, rail="NEFT", merchant_raw=str(cfg["salary_raw"]))
            seq += 1
            yield SimulatedTransaction(
                occurred_at=datetime.combine(cur_date, time(10, rng.randint(0, 45)), tzinfo=UTC),
                amount_minor=amount,
                txn_type="income",
                merchant_raw=raw_str,
                merchant_canonical=(
                    "Salary Credit" if resolved_persona != Persona.FREELANCER else "Client Invoice"
                ),
                category_hint=("Salary" if resolved_persona != Persona.FREELANCER else "Freelance"),
                wallet_type="bank",
                description=raw_str,
                payment_rail="NEFT",
                external_id=_make_external_id(seed, seq, "NEFT"),
                is_anomaly=False,
            )

        # 2. Fixed rent day
        if cur_date.day == cfg["rent_day"]:
            rent_min: int = cfg["rent_min_paise"]  # type: ignore[assignment]
            rent_max: int = cfg["rent_max_paise"]  # type: ignore[assignment]
            amount = rng.randint(rent_min, rent_max)
            raw_str, _ = _format_rail_string(rng, rail="IMPS", merchant_raw=str(cfg["rent_raw"]))
            seq += 1
            yield SimulatedTransaction(
                occurred_at=datetime.combine(cur_date, time(11, rng.randint(0, 50)), tzinfo=UTC),
                amount_minor=amount,
                txn_type="expense",
                merchant_raw=raw_str,
                merchant_canonical="Rent",
                category_hint="Housing & Rent",
                wallet_type="bank" if "bank" in allowed_wallets else allowed_wallets[0],
                description=raw_str,
                payment_rail="IMPS",
                external_id=_make_external_id(seed, seq, "IMPS"),
                is_anomaly=False,
            )

        # 3. Fixed-day subscriptions
        for sub_day, canonical, sub_raw, sub_amount in subscriptions:
            if cur_date.day == sub_day:
                seq += 1
                wallet = "credit_card" if "credit_card" in allowed_wallets else "upi"
                yield SimulatedTransaction(
                    occurred_at=datetime.combine(cur_date, time(8, rng.randint(0, 30)), tzinfo=UTC),
                    amount_minor=sub_amount,
                    txn_type="expense",
                    merchant_raw=sub_raw,
                    merchant_canonical=canonical,
                    category_hint="Subscriptions",
                    wallet_type=(wallet if wallet in allowed_wallets else allowed_wallets[0]),
                    description=sub_raw,
                    payment_rail="ACH",
                    external_id=_make_external_id(seed, seq, "ACH"),
                    is_anomaly=False,
                )

        # 4. Daily discretionary transactions (with weekend & festival spikes)
        day_normal_txns: list[SimulatedTransaction] = []
        if is_weekend:
            base_count = rng.randint(
                cast(int, cfg["weekend_min"]),
                cast(int, cfg["weekend_max"]),
            )
        else:
            base_count = rng.randint(
                cast(int, cfg["weekday_min"]),
                cast(int, cfg["weekday_max"]),
            )

        if is_festival:
            base_count += rng.randint(*festival_extra)

        for _ in range(base_count):
            tmpl = rng.choices(_COMMON_MERCHANTS, weights=weights, k=1)[0]
            raw_variant = rng.choice(tmpl.raw_variants)
            rail = rng.choice(tmpl.rails)
            wallet = _pick_wallet(rng, tmpl.wallets, allowed_wallets)
            raw_str, _ = _format_rail_string(rng, rail=rail, merchant_raw=raw_variant)

            base_amt = rng.randint(tmpl.min_paise, tmpl.max_paise)
            amount = max(100, (base_amt * scale_num) // scale_den)
            if is_weekend and tmpl.category_hint in (
                "Food & Dining",
                "Entertainment",
                "Shopping",
            ):
                amount = (amount * rng.randint(115, 145)) // 100
            if is_festival:
                amount = (amount * rng.randint(*festival_bump)) // 100

            hour = _pick_normal_hour(rng, resolved_persona)
            minute = rng.randint(0, 59)
            seq += 1
            norm_txn = SimulatedTransaction(
                occurred_at=datetime.combine(cur_date, time(hour, minute), tzinfo=UTC),
                amount_minor=amount,
                txn_type="expense",
                merchant_raw=raw_str,
                merchant_canonical=tmpl.canonical,
                category_hint=tmpl.category_hint,
                wallet_type=wallet,
                description=raw_str,
                payment_rail=rail,
                external_id=_make_external_id(seed, seq, rail),
                is_anomaly=False,
                anomaly_type=None,
            )
            day_normal_txns.append(norm_txn)
            yield norm_txn

        # 5. Occasional injected anomalies (configurable types for train/test split)
        active_types = anomaly_types if anomaly_types is not None else ALL_ANOMALY_TYPES
        if inject_anomalies and active_types and rng.random() < anomaly_rate:
            chosen_type = rng.choice(active_types)
            wallet = "credit_card" if "credit_card" in allowed_wallets else allowed_wallets[0]

            if chosen_type == "amount_spike":
                tmpl = rng.choices(_COMMON_MERCHANTS, weights=weights, k=1)[0]
                raw_variant = rng.choice(tmpl.raw_variants)
                amount = max(
                    100, (int(tmpl.max_paise * rng.uniform(5.0, 9.0)) * scale_num) // scale_den
                )
                amount = max(100, (amount * anomaly_num) // anomaly_den)
                seq += 1
                yield SimulatedTransaction(
                    occurred_at=datetime.combine(
                        cur_date, time(rng.randint(10, 21), rng.randint(0, 59)), tzinfo=UTC
                    ),
                    amount_minor=amount,
                    txn_type="expense",
                    merchant_raw=raw_variant,
                    merchant_canonical=tmpl.canonical,
                    category_hint=tmpl.category_hint,
                    wallet_type=wallet,
                    description=f"{raw_variant} [SPIKE]",
                    payment_rail="POS",
                    external_id=_make_external_id(seed, seq, "ANOM"),
                    is_anomaly=True,
                    anomaly_type="amount_spike",
                )
            elif chosen_type == "odd_hour":
                tmpl = rng.choices(_COMMON_MERCHANTS, weights=weights, k=1)[0]
                raw_variant = rng.choice(tmpl.raw_variants)
                amount = max(
                    100, (rng.randint(tmpl.min_paise, tmpl.max_paise) * scale_num) // scale_den
                )
                seq += 1
                yield SimulatedTransaction(
                    occurred_at=datetime.combine(
                        cur_date, time(rng.randint(1, 4), rng.randint(0, 59)), tzinfo=UTC
                    ),
                    amount_minor=amount,
                    txn_type="expense",
                    merchant_raw=raw_variant,
                    merchant_canonical=tmpl.canonical,
                    category_hint=tmpl.category_hint,
                    wallet_type=wallet,
                    description=f"{raw_variant} [ODD_HOUR]",
                    payment_rail="POS",
                    external_id=_make_external_id(seed, seq, "ANOM"),
                    is_anomaly=True,
                    anomaly_type="odd_hour",
                )
            elif chosen_type == "duplicate_charge" and day_normal_txns:
                src_txn = rng.choice(day_normal_txns)
                dup_occ = src_txn.occurred_at + timedelta(minutes=rng.randint(5, 90))
                seq += 1
                yield SimulatedTransaction(
                    occurred_at=dup_occ,
                    amount_minor=src_txn.amount_minor,
                    txn_type="expense",
                    merchant_raw=src_txn.merchant_raw,
                    merchant_canonical=src_txn.merchant_canonical,
                    category_hint=src_txn.category_hint,
                    wallet_type=src_txn.wallet_type,
                    description=f"{src_txn.description} [DUP]",
                    payment_rail=src_txn.payment_rail,
                    external_id=_make_external_id(seed, seq, "ANOM"),
                    is_anomaly=True,
                    anomaly_type="duplicate_charge",
                )
            elif chosen_type == "burst_small":
                tmpl = rng.choices(_COMMON_MERCHANTS, weights=weights, k=1)[0]
                raw_variant = rng.choice(tmpl.raw_variants)
                burst_start = datetime.combine(
                    cur_date, time(rng.randint(11, 20), rng.randint(0, 30)), tzinfo=UTC
                )
                for b_idx in range(4):
                    seq += 1
                    yield SimulatedTransaction(
                        occurred_at=burst_start + timedelta(minutes=b_idx * 4),
                        amount_minor=rng.randint(15_000, 40_000),
                        txn_type="expense",
                        merchant_raw=raw_variant,
                        merchant_canonical=tmpl.canonical,
                        category_hint=tmpl.category_hint,
                        wallet_type=wallet,
                        description=f"{raw_variant} [BURST]",
                        payment_rail="UPI",
                        external_id=_make_external_id(seed, seq, "ANOM"),
                        is_anomaly=True,
                        anomaly_type="burst_small",
                    )
            else:
                canonical, raw_tmpl, cat_hint, min_p, max_p = rng.choice(_ANOMALY_TEMPLATES)
                amount = (rng.randint(min_p, max_p) * anomaly_num) // anomaly_den
                seq += 1
                yield SimulatedTransaction(
                    occurred_at=datetime.combine(
                        cur_date, time(rng.randint(10, 22), rng.randint(0, 59)), tzinfo=UTC
                    ),
                    amount_minor=amount,
                    txn_type="expense",
                    merchant_raw=raw_tmpl,
                    merchant_canonical=canonical,
                    category_hint=cat_hint,
                    wallet_type=wallet,
                    description=f"{raw_tmpl} [HIGH VALUE]",
                    payment_rail="POS",
                    external_id=_make_external_id(seed, seq, "ANOM"),
                    is_anomaly=True,
                    anomaly_type="new_merchant_large",
                )


def generate_transactions(
    *,
    persona: Persona | str = Persona.SALARIED,
    days: int = 30,
    start_date: date | None = None,
    seed: int = 42,
    inject_anomalies: bool = True,
    anomaly_types: tuple[str, ...] | None = None,
    anomaly_rate: float = 0.025,
) -> list[SimulatedTransaction]:
    """Generate a deterministic list of simulated Indian transactions."""
    txns = list(
        iter_transactions(
            persona=persona,
            days=days,
            start_date=start_date,
            seed=seed,
            inject_anomalies=inject_anomalies,
            anomaly_types=anomaly_types,
            anomaly_rate=anomaly_rate,
        )
    )
    txns.sort(key=lambda t: t.occurred_at)
    return txns


_EXTRA_CATEGORY_MERCHANTS: tuple[_MerchantTemplate, ...] = (
    _MerchantTemplate(
        canonical="Udemy",
        raw_variants=(
            "UDEMY ONLINE COURSES",
            "UDEMY*COURSE",
            "COURSERA INC",
            "CROSSWORD BOOKSTORE",
        ),
        category_hint="Education",
        min_paise=49900,
        max_paise=499900,
        rails=("POS", "UPI"),
        wallets=("credit_card", "upi"),
        weight=4,
    ),
    _MerchantTemplate(
        canonical="Zerodha",
        raw_variants=("ZERODHA BROKING", "GROWW SIP AUTOPAY", "HDFC MUTUAL FUND SIP", "ICCL MF"),
        category_hint="Investments",
        min_paise=100000,
        max_paise=2500000,
        rails=("ACH", "UPI"),
        wallets=("bank", "upi"),
        weight=5,
    ),
    _MerchantTemplate(
        canonical="BESCOM",
        raw_variants=("BESCOM ELECTRICITY BILL", "TATA POWER BILL", "MAHANAGAR GAS", "BWSSB WATER"),
        category_hint="Bills & Utilities",
        min_paise=45000,
        max_paise=450000,
        rails=("UPI", "ACH"),
        wallets=("upi", "bank"),
        weight=6,
    ),
    _MerchantTemplate(
        canonical="IndiGo",
        raw_variants=("INDIGO AIRLINES", "IRCTC RAIL TICKET", "MAKEMYTRIP HOTELS", "OYO ROOMS"),
        category_hint="Travel",
        min_paise=85000,
        max_paise=1450000,
        rails=("POS", "UPI"),
        wallets=("credit_card", "upi"),
        weight=4,
    ),
    _MerchantTemplate(
        canonical="Self Transfer",
        raw_variants=("UPI P2P TRANSFER", "SELF TRF SAVINGS", "CRED CLUB CC PYMT", "HDFC CC BILL"),
        category_hint="Transfers",
        min_paise=100000,
        max_paise=1500000,
        rails=("UPI", "IMPS", "NEFT"),
        wallets=("bank", "upi"),
        weight=5,
    ),
    _MerchantTemplate(
        canonical="Miscellaneous",
        raw_variants=("CRY INDIA DONATION", "BANK SMS CHRG", "ATM WDL FEE", "LOCAL SERVICE"),
        category_hint="Others",
        min_paise=5000,
        max_paise=200000,
        rails=("UPI", "ACH", "CASH"),
        wallets=("bank", "upi", "cash"),
        weight=3,
    ),
)


def _inject_typo(rng: random.Random, text: str) -> str:
    """Inject realistic OCR/banking narration typos into a merchant string."""
    words = text.split()
    if not words:
        return text
    idx = rng.randrange(len(words))
    word = words[idx]
    if len(word) < 4 or not word.isalpha():
        return text

    op = rng.random()
    pos = rng.randint(1, len(word) - 2)
    if op < 0.35:
        # Adjacent character swap
        chars = list(word)
        chars[pos], chars[pos + 1] = chars[pos + 1], chars[pos]
        words[idx] = "".join(chars)
    elif op < 0.65:
        # Drop character
        words[idx] = word[:pos] + word[pos + 1 :]
    elif op < 0.85:
        # Duplicate character
        words[idx] = word[:pos] + word[pos] + word[pos:]
    else:
        # Replace separator/space with asterisk or hyphen
        return text.replace(" ", rng.choice(("*", "-")), 1)
    return " ".join(words)


def generate_labelled_dataset(
    *,
    target_rows: int = 55_000,
    seed: int = 42,
    start_date: date = date(2024, 1, 1),
    end_date: date = date(2025, 12, 31),
    label_noise_rate: float = 0.03,
    typo_rate: float = 0.12,
    anomaly_rate: float = 0.025,
    mapper: CategoryMapper | None = None,
) -> list[dict[str, Any]]:
    """Generate 50k+ seeded, labelled synthetic transactions in the unified schema.

    Includes realistic banking narration noise, typos, ~3% label noise, and
    ground-truth anomaly flags across all 14 canonical Lumen categories.
    """
    if target_rows <= 0:
        raise ValueError("target_rows must be positive")
    if not (0.0 <= label_noise_rate <= 1.0):
        raise ValueError("label_noise_rate must be in [0, 1]")

    from ml.data.schema import CategoryMapper, make_unified_record
    from ml.features.text import extract_merchant

    rng = random.Random(seed)
    active_mapper = mapper or CategoryMapper.from_yaml()
    canonical_list = sorted(active_mapper.canonical_categories)
    total_days = (end_date - start_date).days + 1
    if total_days <= 0:
        raise ValueError("end_date must be >= start_date")

    all_merchants = _COMMON_MERCHANTS + _EXTRA_CATEGORY_MERCHANTS
    weights = [m.weight for m in all_merchants]
    personas = (Persona.STUDENT, Persona.SALARIED, Persona.FREELANCER)

    # First collect deterministic persona-based baseline transactions across multiple
    # synthetic user seeds until we reach target_rows, then top up if needed.
    records: list[dict[str, Any]] = []
    user_idx = 0
    while len(records) < target_rows:
        persona = personas[user_idx % len(personas)]
        user_seed = seed + user_idx * 1009
        for txn in iter_transactions(
            persona=persona,
            days=total_days,
            start_date=start_date,
            seed=user_seed,
        ):
            desc = txn.description
            if rng.random() < typo_rate:
                desc = _inject_typo(rng, desc)
            # Occasionally prepend date prefix like real bank statements
            if rng.random() < 0.15:
                desc = f"{txn.occurred_at.strftime('%d/%m/%Y')} {desc}"

            clean_cat = active_mapper.map_category(txn.category_hint)
            is_noisy = False
            assigned_cat = clean_cat
            if rng.random() < label_noise_rate:
                alternatives = [c for c in canonical_list if c != clean_cat]
                assigned_cat = rng.choice(alternatives)
                is_noisy = True

            records.append(
                make_unified_record(
                    description=desc,
                    merchant_norm=extract_merchant(desc),
                    amount_minor=txn.amount_minor,
                    category=assigned_cat,
                    occurred_at=txn.occurred_at,
                    source_dataset="lumen_simulator",
                    is_anomaly=txn.is_anomaly,
                    is_label_noisy=is_noisy,
                    raw_category=txn.category_hint,
                )
            )
            if len(records) >= target_rows:
                break

        # Also sprinkle extra category merchants so all 14 categories are well-represented
        extra_count = min(250, max(0, target_rows - len(records)))
        for _ in range(extra_count):
            tmpl = rng.choices(all_merchants, weights=weights, k=1)[0]
            raw_variant = rng.choice(tmpl.raw_variants)
            if rng.random() < typo_rate:
                raw_variant = _inject_typo(rng, raw_variant)
            rail = rng.choice(tmpl.rails)
            desc, _ = _format_rail_string(rng, rail=rail, merchant_raw=raw_variant)
            day_offset = rng.randrange(total_days)
            occ = datetime.combine(
                start_date + timedelta(days=day_offset),
                time(rng.randint(7, 23), rng.randint(0, 59)),
                tzinfo=UTC,
            )
            is_anom = rng.random() < anomaly_rate
            amount = rng.randint(tmpl.min_paise, tmpl.max_paise)
            if is_anom:
                amount *= rng.randint(6, 15)
                desc = f"{desc} [HIGH VALUE]"

            clean_cat = active_mapper.map_category(tmpl.category_hint)
            is_noisy = False
            assigned_cat = clean_cat
            if rng.random() < label_noise_rate:
                alternatives = [c for c in canonical_list if c != clean_cat]
                assigned_cat = rng.choice(alternatives)
                is_noisy = True

            records.append(
                make_unified_record(
                    description=desc,
                    merchant_norm=extract_merchant(desc),
                    amount_minor=amount,
                    category=assigned_cat,
                    occurred_at=occ,
                    source_dataset="lumen_simulator",
                    is_anomaly=is_anom,
                    is_label_noisy=is_noisy,
                    raw_category=tmpl.category_hint,
                )
            )
            if len(records) >= target_rows:
                break

        user_idx += 1

    records.sort(key=lambda r: r["occurred_at"])
    return records
