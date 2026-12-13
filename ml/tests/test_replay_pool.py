"""Held-out replay pool: never replays a training row; generator keeps labels and is seeded."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import pytest
import yaml
from ml.data import replay
from ml.data.replay import (
    MANIFEST_PATH,
    POOL_PATH,
    TRAINING_FILES,
    ReplayRow,
    build_pool,
    find_training_overlap,
    generate_replay,
    load_manifest,
    load_pool,
    load_training_keys,
    sha256_file,
)

REPO = Path(__file__).resolve().parents[2]


def test_simulator_mapping_matches_mapping_yaml() -> None:
    cfg = yaml.safe_load((REPO / "ml" / "data" / "mapping.yaml").read_text(encoding="utf-8"))
    mappings = cfg["mappings"]
    for hint, label in replay.SIMULATOR_TO_LUMEN.items():
        assert mappings[hint] == label, hint


def _frame(rows: list[tuple[str, str, str]]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"description": d, "merchant_norm": m, "category": c, "source_dataset": "synthetic"}
            for d, m, c in rows
        ]
    )


def test_build_pool_drops_rows_whose_text_or_merchant_is_in_training(tmp_path: Path) -> None:
    train = tmp_path / "train.parquet"
    _frame(
        [
            ("UPI/123/SWIGGY ORDER/okaxis", "swiggy", "Food & Dining"),
            ("POS CROMA STORE MUMBAI", "croma", "Shopping"),
        ]
    ).to_parquet(train)
    heldout = tmp_path / "heldout.parquet"
    _frame(
        [
            ("upi/123/swiggy order/okaxis", "other merchant", "Food & Dining"),  # same text
            ("NEFT CROMA REFUND", "Croma", "Shopping"),  # same merchant (case-insensitive)
            ("UPI/77/NAMMA YATRI/ybl", "namma yatri", "Transport"),  # clean
            ("UPI/78/NAMMA YATRI/ybl", "namma yatri", "Transport"),  # clean
        ]
    ).to_parquet(heldout)

    manifest = build_pool(
        heldout={"final_test": heldout},
        training_files=[train],
        out_path=tmp_path / "pool.jsonl.gz",
        manifest_path=tmp_path / "pool.manifest.json",
    )
    pool = load_pool(tmp_path / "pool.jsonl.gz")
    assert {r.description for r in pool} == {"UPI/77/NAMMA YATRI/ybl", "UPI/78/NAMMA YATRI/ybl"}
    assert manifest["splits"]["final_test"] == {
        "rows": 4,
        "text_overlap": 1,
        "merchant_overlap": 1,
        "kept": 2,
    }
    assert manifest["pool_sha256"] == sha256_file(tmp_path / "pool.jsonl.gz")


def test_find_training_overlap_flags_text_and_merchant() -> None:
    rows = [
        ReplayRow("a", "final_test", "x", "SWIGGY  ORDER", "zzz", "Food & Dining"),
        ReplayRow("b", "final_test", "x", "fresh text", "Croma", "Shopping"),
        ReplayRow("c", "final_test", "x", "fresh text 2", "clean", "Shopping"),
    ]
    leaked = find_training_overlap(rows, {"swiggy order"}, {"croma"})
    assert [r.row_key for r in leaked] == ["a", "b"]


def _synthetic_pool() -> list[ReplayRow]:
    labels = [
        "Food & Dining",
        "Groceries",
        "Transport",
        "Shopping",
        "Health",
        "Entertainment",
        "Bills & Utilities",
        "Income",
        "Rent",
    ]
    pool: list[ReplayRow] = []
    for i, label in enumerate(labels):
        for j in range(3):
            pool.append(
                ReplayRow(f"{i}r{j}", "merchant_heldout", "s", f"REC {i} #{j}", f"rec {i}", label)
            )
        pool.append(ReplayRow(f"{i}s", "final_test", "s", f"ONE {i}", f"one {i}", label))
    return pool


def test_generator_keeps_true_label_and_is_seeded() -> None:
    pool = _synthetic_pool()
    by_key = {r.row_key: r for r in pool}
    a, skipped = generate_replay(pool, days=30, start_date=date(2026, 1, 1), seed=9)
    b, _ = generate_replay(pool, days=30, start_date=date(2026, 1, 1), seed=9)
    assert a == b and a and not skipped
    for t in a:
        row = by_key[t.row_key]
        assert (t.description, t.true_label, t.split) == (
            row.description,
            row.true_label,
            row.split,
        )
        assert isinstance(t.amount_minor, int) and t.amount_minor > 0
        assert t.txn_type in {"income", "expense"}
    assert {t.wallet_type for t in a} <= {"bank", "upi", "cash", "credit_card"}


_REAL_FILES = [POOL_PATH, MANIFEST_PATH, *TRAINING_FILES]


@pytest.mark.artifacts
@pytest.mark.skipif(
    not all(p.is_file() for p in _REAL_FILES),
    reason="replay pool or training data not built locally (python -m ml.data.replay build)",
)
def test_no_replayed_row_appears_in_the_training_data() -> None:
    """Fails if any pool row's normalised text or merchant occurs in train/val."""
    pool = load_pool()
    texts, merchants = load_training_keys()
    leaked = find_training_overlap(pool, texts, merchants)
    assert leaked == [], f"{len(leaked)} replay rows overlap training, e.g. {leaked[:3]}"
    assert {r.split for r in pool} <= {"final_test", "merchant_heldout"}
    manifest = load_manifest()
    assert manifest["pool_sha256"] == sha256_file(POOL_PATH)
    assert manifest["rows"] == len(pool)
    # The manifest records the training files it was filtered against, and they are unchanged.
    for entry in manifest["excluded_against"]:
        assert sha256_file(REPO / entry["path"]) == entry["sha256"]
