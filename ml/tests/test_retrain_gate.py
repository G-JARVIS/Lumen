from dataclasses import replace
from pathlib import Path

import pytest
from ml.models.categorizer import retrain as retrain_module
from ml.models.categorizer.feedback_rule import split_validated_feedback
from ml.models.categorizer.retrain import (
    FeedbackRecord,
    eligible_feedback_groups,
    exact_improvement_p,
    retrain_categorizer,
)
from ml.models.categorizer.tfidf_model import TfidfCategorizer


def test_k_count_rule_needs_k_corrections_of_one_merchant_to_one_label() -> None:
    records = [
        # merchant_a corrected twice: below K=3, left out
        FeedbackRecord("u1", "merchant_a", "UPI/merchant_a", "Groceries"),
        FeedbackRecord("u1", "merchant_a", "UPI/merchant_a 2", "Groceries"),
        # merchant_b corrected three times by ONE user: enough (single tenant)
        FeedbackRecord("u1", "merchant_b", "UPI/merchant_b", "Food & Dining"),
        FeedbackRecord("u1", "Merchant_B ", "UPI/merchant_b 2", "Food & Dining"),
        FeedbackRecord("u1", "merchant_b", "UPI/merchant_b 3", "Food & Dining"),
        # one stray correction of merchant_b to another label is not trained on
        FeedbackRecord("u1", "merchant_b", "UPI/merchant_b 4", "Shopping"),
    ]
    split = split_validated_feedback(records, min_corrections=3)
    texts = [t for t, _ in split.train] + [e.text for e in split.validation]
    assert sorted(texts) == ["UPI/merchant_b", "UPI/merchant_b 2", "UPI/merchant_b 3"]
    assert {lbl for _, lbl in split.train} == {"Food & Dining"}
    assert eligible_feedback_groups(records, min_corrections=3) == {
        "merchant_b": ("Food & Dining", 3)
    }
    # K is configurable.
    assert set(eligible_feedback_groups(records, min_corrections=2)) == {"merchant_a", "merchant_b"}


def test_k_count_rule_drops_a_merchant_tied_between_two_labels() -> None:
    records = [FeedbackRecord("u1", "m", f"m {i}", "Groceries") for i in range(3)] + [
        FeedbackRecord("u1", "m", f"m x{i}", "Shopping") for i in range(3)
    ]
    assert eligible_feedback_groups(records, min_corrections=3) == {}
    split = split_validated_feedback(records, min_corrections=3)
    assert (split.train, split.validation) == ([], [])
    # A clear majority wins.
    records.append(FeedbackRecord("u1", "m", "m y", "Shopping"))
    assert eligible_feedback_groups(records, min_corrections=3) == {"m": ("Shopping", 4)}


def test_k_must_be_positive() -> None:
    with pytest.raises(ValueError):
        eligible_feedback_groups([], min_corrections=0)


# --- the train / held-out split ------------------------------------------------------------------


def _corrections(merchant: str, label: str, n: int, *, same_text: bool = False) -> list:
    return [
        FeedbackRecord(
            "demo",
            merchant,
            f"UPI/{merchant}" if same_text else f"UPI/{100 + i}/{merchant} outlet {i}",
            label,
            txn_id=f"{merchant}-{i}",
        )
        for i in range(n)
    ]


def test_split_is_deterministic_and_keeps_one_on_each_side_per_merchant() -> None:
    records = [r for m in range(40) for r in _corrections(f"shop{m}", "Groceries", 2 + m % 5)]
    split = split_validated_feedback(records, min_corrections=2)
    assert split == split_validated_feedback(list(reversed(records)), min_corrections=2)

    held = {e.text for e in split.validation}
    trained = {t for t, _ in split.train}
    assert held.isdisjoint(trained)  # distinct texts: a transaction is on exactly one side
    assert len(held) + len(trained) == len(records)
    for m in range(40):
        name = f"/shop{m} outlet"
        assert any(name in t for t in held) and any(name in t for t in trained)
    assert 0.25 < len(held) / len(records) < 0.5


def test_same_corrections_give_the_same_split_whatever_their_transaction_ids() -> None:
    first = [
        r
        for m in range(20)
        for r in _corrections(f"shop{m}", "Groceries", 2 + m % 5, same_text=m % 2 == 0)
    ]
    replayed = [replace(r, txn_id=f"new-{i}") for i, r in enumerate(reversed(first))]
    assert split_validated_feedback(replayed, min_corrections=2) == split_validated_feedback(
        first, min_corrections=2
    )


def test_split_side_is_stable_when_corrections_are_added() -> None:
    before = split_validated_feedback(_corrections("shop", "Groceries", 12), min_corrections=2)
    after = split_validated_feedback(_corrections("shop", "Groceries", 20), min_corrections=2)
    assert {e.text for e in before.validation} <= {e.text for e in after.validation}


def test_identical_held_out_texts_count_once_and_are_marked_as_seen() -> None:
    split = split_validated_feedback(
        _corrections("shop", "Groceries", 12, same_text=True), min_corrections=3
    )
    (example,) = split.validation
    assert example.transactions >= 1 and example.seen_in_training is True
    assert example.transactions + len(split.train) == 12


def test_one_correction_is_never_held_out() -> None:
    split = split_validated_feedback(_corrections("shop", "Groceries", 1), min_corrections=1)
    assert len(split.train) == 1 and split.validation == []


# --- the exact test -------------------------------------------------------------------------------


def test_exact_improvement_p_matches_the_binomial_tail() -> None:
    assert exact_improvement_p(0, 0) == 1.0
    assert exact_improvement_p(4, 0) == 0.0625  # four merchants can never reach 0.05
    assert exact_improvement_p(5, 0) == 0.03125
    assert exact_improvement_p(9, 1) == pytest.approx(11 / 1024)
    assert exact_improvement_p(3, 3) > 0.5
    assert exact_improvement_p(0, 6) == 1.0


# --- the gate -------------------------------------------------------------------------------------

TRAIN = {
    "Food & Dining": ["swiggy food order", "zomato dinner"],
    "Groceries": ["blinkit grocery", "zepto vegetables"],
    "Transport": ["uber cab ride", "ola auto trip"],
    "Entertainment": ["netflix monthly", "spotify subscription"],
}
VAL = {
    "Food & Dining": ["swiggy lunch", "zomato order"],
    "Groceries": ["blinkit milk", "zepto fruits"],
    "Transport": ["uber airport", "ola ride"],
    "Entertainment": ["netflix plan", "spotify premium"],
}
MERCHANTS = ("kaveri tiffin", "malgudi mess", "udupi sagar", "annapurna bhojan", "rayar kadai")


def _flat(data: dict[str, list[str]], times: int) -> tuple[list[str], list[str]]:
    pairs = [(t, lbl) for lbl, texts in data.items() for t in texts] * times
    return [t for t, _ in pairs], [lbl for _, lbl in pairs]


@pytest.fixture
def production(tmp_path: Path) -> Path:
    """Knows the base merchants, and has learned that the corrected merchants are Transport."""
    texts, labels = _flat(TRAIN, 3)
    wrong = [f"{m} outlet" for m in MERCHANTS] * 3
    model = TfidfCategorizer(classifier_type="lr", use_rules=False, random_state=42)
    model.fit(texts + wrong, labels + ["Transport"] * len(wrong))
    path = tmp_path / "production.joblib"
    model.save(path)
    return path


def _retrain(tmp_path: Path, production: Path, feedback: list, version: str, **kw) -> dict:
    train_texts, train_labels = _flat(TRAIN, 3)
    val_texts, val_labels = _flat(VAL, 6)
    return retrain_categorizer(
        train_texts=train_texts,
        train_labels=train_labels,
        val_texts=val_texts,
        val_labels=val_labels,
        feedback_samples=feedback,
        min_corrections=3,
        current_artifact_path=production,
        output_dir=tmp_path,
        candidate_version=version,
        **kw,
    )


def test_gate_promotes_a_candidate_that_learned_the_corrections(
    tmp_path: Path, production: Path
) -> None:
    feedback = [r for m in MERCHANTS for r in _corrections(m, "Food & Dining", 4)]
    res = _retrain(tmp_path, production, feedback, "v1")
    fb = res["feedback_validation"]
    assert res["promoted"] is True and res["reasons"] == []
    assert (fb["production_accuracy"], fb["candidate_accuracy"]) == (0.0, 1.0)
    assert (
        fb["examples"] == fb["candidate_only_correct"] >= 5 and fb["production_only_correct"] == 0
    )
    assert fb["p_value"] == pytest.approx(0.5 ** fb["examples"], abs=1e-6) and fb["p_value"] < 0.05
    assert fb["examples_seen_in_training"] == 0
    assert res["delta_macro_f1"] >= -res["bootstrap_noise_se"]
    held_out = {e["text"] for e in res["feedback_examples"]}
    assert len(held_out) + res["feedback_train_rows"] == len(feedback) == 20

    # The same corrections against the promoted model: nothing left to learn, so no promotion.
    again = _retrain(tmp_path, Path(res["candidate_artifact_path"]), feedback, "v2")
    assert again["promoted"] is False
    assert again["reasons"] == ["no significant improvement on held-out feedback"]
    assert again["feedback_validation"]["p_value"] == 1.0
    assert again["candidate_artifact_path"] is None


def test_same_corrections_give_the_same_decision_whatever_their_transaction_ids(
    tmp_path: Path, production: Path
) -> None:
    feedback = [r for m in MERCHANTS for r in _corrections(m, "Food & Dining", 4)]
    replayed = [replace(r, txn_id=f"new-{i}") for i, r in enumerate(reversed(feedback))]
    first = _retrain(tmp_path / "a", production, feedback, "v1")
    second = _retrain(tmp_path / "b", production, replayed, "v1")
    for result in (first, second):
        result.pop("candidate_artifact_path")  # the only difference: where the file was written
    assert first == second


def test_gate_rejects_when_the_improvement_is_not_significant(
    tmp_path: Path, production: Path
) -> None:
    # Four merchants production gets wrong (one held-out text each) and one it already gets right.
    feedback = [
        r for m in MERCHANTS[:4] for r in _corrections(m, "Food & Dining", 3, same_text=True)
    ]
    feedback += [
        FeedbackRecord("demo", "zomato", "zomato dinner", "Food & Dining", txn_id=f"z{i}")
        for i in range(3)
    ]
    res = _retrain(tmp_path, production, feedback, "v1")
    fb = res["feedback_validation"]
    assert fb["candidate_accuracy"] > fb["production_accuracy"]
    assert fb["candidate_only_correct"] == 4 and fb["p_value"] == 0.0625
    assert res["promoted"] is False
    assert res["reasons"] == ["no significant improvement on held-out feedback"]


def test_gate_rejects_a_global_regression_even_when_feedback_improves(
    tmp_path: Path, production: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = retrain_module._evaluate_model

    def _candidate_loses_transport(model, texts, labels):
        macro, weighted, per_class, preds = real(model, texts, labels)
        if model.classifier_type == "svc":  # the candidate; production is the "lr" model
            per_class = {**per_class, "Transport": per_class["Transport"] - 0.04}
            macro -= 0.01
        return macro, weighted, per_class, preds

    monkeypatch.setattr(retrain_module, "_evaluate_model", _candidate_loses_transport)
    feedback = [r for m in MERCHANTS for r in _corrections(m, "Food & Dining", 4)]
    res = _retrain(tmp_path, production, feedback, "v1")
    assert res["feedback_validation"]["passed"] is True
    assert res["promoted"] is False
    assert res["reasons"] == [
        "global validation macro-F1 fell by more than bootstrap noise",
        "a class dropped more than 3 points on global validation",
    ]


def test_too_few_merchants_is_rejected_without_training(
    tmp_path: Path, production: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _no_fit(*_a: object, **_k: object) -> None:
        raise AssertionError("must not train")

    monkeypatch.setattr(TfidfCategorizer, "fit", _no_fit)
    feedback = [r for m in MERCHANTS[:4] for r in _corrections(m, "Food & Dining", 9)]
    feedback += _corrections("rayar kadai", "Food & Dining", 2)  # corrected, but below K
    res = _retrain(tmp_path, production, feedback, "v1", always_save=True)
    assert res["promoted"] is False and res["reasons"] == ["insufficient feedback"]
    assert (res["eligible_merchants"], res["min_merchants"]) == (4, 5)
    assert res["candidate_artifact_path"] is None
