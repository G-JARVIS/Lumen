"""Direction-aware categorisation: credits never get an expense label, debits never get Income.

Uses the shipped model artifact (model_a_v3) with realistic Indian bank narrations.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import numpy as np
import pytest
from ml.models.categorizer.direction import (
    CREDIT_LABELS,
    Direction,
    as_direction,
    is_allowed,
    restrict_row,
)
from ml.models.categorizer.interface import (
    ConfidenceBand,
    assign_confidence_band,
    load_categorizer_thresholds,
)
from ml.models.categorizer.rules import RulesCategorizer
from ml.models.categorizer.tfidf_model import TfidfCategorizer

MODEL = Path(__file__).resolve().parents[1] / "artifacts" / "categorizer" / "model_a_v3.joblib"


@lru_cache(maxsize=1)
def model() -> TfidfCategorizer:
    return TfidfCategorizer.load(MODEL)


SALARY_CREDITS = [
    "NEFT/CR/ACME TECH INDIA PVT LTD SAL",
    "SALARY CREDIT FOR NOV 2026",
    "BY TRANSFER-NEFT*HDFC0000123*PAYROLL INFOSYS",
    "IMPS/CR/STIPEND IIT BOMBAY",
]
INTEREST_CREDITS = [
    "INT.CR FOR QTR ENDED 30-09-2026",
    "SB INTEREST CREDIT",
    "DIVIDEND HDFC BANK LTD FY26 INTERIM",
]
REFUND_CASHBACK_CREDITS = [
    "UPI/REFUND/SWIGGY ORDER 88123/ybl",
    "AMAZON PAY CASHBACK",
    "REVERSAL OF FAILED UPI TXN 512399",
    "IRCTC TICKET CANCELLATION REFUND",
]
SALARY_MENTIONING_DEBITS = [
    "SALARY ADVANCE LOAN EMI DEBIT",
    "UPI/PAID SALARY TO MAID RAMA/okaxis",
    "ACH/DR/SALARY ACCOUNT CHARGES",
    "NEFT/DR/STAFF SALARY PAYMENT SHOP",
]


@pytest.mark.artifacts
@pytest.mark.parametrize("text", SALARY_CREDITS + INTEREST_CREDITS)
def test_salary_and_interest_credits_are_income(text: str) -> None:
    (pred,) = model().predict_detailed([text], directions=[Direction.CREDIT])
    assert pred.label == "Income"
    assert pred.top_features and pred.top_features[0].startswith("rule:")


@pytest.mark.artifacts
@pytest.mark.parametrize("text", REFUND_CASHBACK_CREDITS)
def test_refund_and_cashback_credits_stay_in_the_credit_labels(text: str) -> None:
    (pred,) = model().predict_detailed([text], directions=[Direction.CREDIT])
    assert pred.label in CREDIT_LABELS


@pytest.mark.artifacts
@pytest.mark.parametrize("text", SALARY_MENTIONING_DEBITS)
def test_debits_that_mention_salary_are_never_income(text: str) -> None:
    (pred,) = model().predict_detailed([text], directions=[Direction.DEBIT])
    assert pred.label != "Income"
    assert not (pred.top_features and pred.top_features[0] == "rule:salary")


def test_api_transaction_types_map_to_directions() -> None:
    assert as_direction("income") is Direction.CREDIT
    assert as_direction("expense") is Direction.DEBIT
    assert as_direction(None) is None
    with pytest.raises(ValueError):
        as_direction("transfer")


@pytest.mark.artifacts
def test_no_direction_reproduces_the_unrestricted_prediction() -> None:
    texts = (
        SALARY_CREDITS
        + REFUND_CASHBACK_CREDITS
        + SALARY_MENTIONING_DEBITS
        + [
            "UPI/123/ZOMATO ORDER/okicici",
            "ACH/DR/NETFLIX INDIA/SUB",
            "NEFT/909/RANDOM VENDOR XYZ",
        ]
    )
    m = model()
    probs = m.predict_proba_calibrated(texts)
    for i, pred in enumerate(m.predict_detailed(texts)):
        if pred.top_features and pred.top_features[0].startswith("rule:"):
            continue
        assert pred.label == str(m.classes_[int(np.argmax(probs[i]))])
        assert pred.confidence == pytest.approx(float(np.max(probs[i])))
        assert not pred.direction_conflict
    assert m.predict(texts) == [p.as_tuple() for p in m.predict_detailed(texts)]


@pytest.mark.artifacts
def test_credit_whose_text_looks_like_spend_is_a_conflict_and_never_auto_applied() -> None:
    # Without a direction, a merchant-looking credit is categorised as spend.
    m = model()
    text = "UPI/CR/ZOMATO MEDIA PVT LTD/okicici"
    (free,) = m.predict_detailed([text])
    (restricted,) = m.predict_detailed([text], directions=[Direction.CREDIT])
    assert restricted.label in CREDIT_LABELS
    assert not is_allowed(free.label, Direction.CREDIT)  # the case this test is about
    # The model has no credit opinion here: neutral label, too unsure to apply.
    assert restricted.label == "Others"
    assert (
        assign_confidence_band(restricted.confidence, margin=restricted.margin)
        is ConfidenceBand.SUGGEST_ONLY
    )
    if not is_allowed(free.label, Direction.CREDIT):
        assert restricted.direction_conflict
        band = assign_confidence_band(
            1.0, margin=1.0, direction_conflict=restricted.direction_conflict
        )
        assert band is not ConfidenceBand.AUTO_APPLY


def test_restrict_row_renormalises_over_the_allowed_labels() -> None:
    classes = ["Food & Dining", "Income", "Others", "Transfers"]
    r = restrict_row(np.array([0.7, 0.1, 0.15, 0.05]), classes, Direction.CREDIT)
    assert r.probs.sum() == pytest.approx(1.0)
    assert r.probs[0] == 0.0
    assert classes[r.label_idx] == "Others"
    assert classes[r.unrestricted_idx] == "Food & Dining"
    assert r.allowed_mass == pytest.approx(0.3)
    assert r.probs[2] == pytest.approx(0.5) and r.margin == pytest.approx(0.5 - 1 / 3)

    debit = restrict_row(np.array([0.2, 0.7, 0.05, 0.05]), classes, Direction.DEBIT)
    assert classes[debit.label_idx] == "Food & Dining" and debit.probs[1] == 0.0

    # No mass on any allowed label: an even, low-confidence spread labelled Others (the neutral
    # fallback), not whichever allowed label sorts first.
    empty = restrict_row(np.array([1.0, 0.0, 0.0, 0.0]), classes, Direction.CREDIT)
    assert empty.probs.sum() == pytest.approx(1.0)
    assert classes[empty.label_idx] == "Others"
    assert empty.probs[empty.label_idx] == pytest.approx(1 / 3, abs=1e-5)
    assert empty.margin == pytest.approx(0.0, abs=1e-5)


def test_rules_honour_direction() -> None:
    rules = RulesCategorizer()
    # A merchant rule the direction rules out does not fire on a credit.
    assert rules.match("UPI/SWIGGY REFUND/ybl", Direction.CREDIT) is None
    assert rules.match("UPI/SWIGGY ORDER/ybl", Direction.DEBIT) is not None
    # Credit-only rules never fire on debits, and are off without a direction.
    assert rules.match("SALARY CREDIT FOR NOV", Direction.DEBIT) is None
    assert rules.match("SALARY CREDIT FOR NOV", None) is None
    hit = rules.match("SALARY CREDIT FOR NOV", Direction.CREDIT)
    assert hit is not None and hit[0] == "Income"


def test_direction_conflict_blocks_auto_apply_by_policy() -> None:
    cfg = load_categorizer_thresholds()
    assert cfg.block_direction_conflict_auto is True
    assert (
        assign_confidence_band(0.99, margin=0.99, direction_conflict=True, thresholds=cfg)
        is ConfidenceBand.REVIEW
    )
    assert (
        assign_confidence_band(0.99, margin=0.99, direction_conflict=False, thresholds=cfg)
        is ConfidenceBand.AUTO_APPLY
    )
