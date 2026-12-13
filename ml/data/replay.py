"""Held-out replay: evaluation text (simulator + public) and true labels, dates simulated.

Two parts:

1. **Pool builder** (offline, needs pandas): takes rows from the HELD-OUT splits only
   (``final_test`` and ``merchant_heldout``; never train or val) and drops every row whose
   normalised text or merchant appears in any training or validation file. The result is a gzipped
   JSONL pool plus a manifest with input hashes, written under ``ml/data/replay/`` (gitignored,
   like the processed datasets it comes from).
2. **Generator** (dependency-free, imported by ``apps/api``): runs the simulator for its timeline
   (timestamps, amounts, wallets and direction per category) and swaps each simulated row's text for
   a pool row with the same true label. The true label travels with the row so the API can store it
   for evaluation, out of the product's sight.

Run ``python -m ml.data.replay build`` to (re)build the pool.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import random
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from ml.data.simulator import generate_transactions
from ml.features.text import normalize_text

REPO_ROOT = Path(__file__).resolve().parents[2]
REPLAY_DIR = REPO_ROOT / "ml" / "data" / "replay"
POOL_PATH = REPLAY_DIR / "heldout_pool.jsonl.gz"
MANIFEST_PATH = REPLAY_DIR / "heldout_pool.manifest.json"

#: The only splits a replay may draw from.
HELDOUT_SPLITS: dict[str, Path] = {
    "final_test": REPO_ROOT / "ml" / "data" / "frozen" / "final_test.parquet",
    "merchant_heldout": REPO_ROOT / "ml" / "data" / "processed" / "test_merchant_heldout.parquet",
}
#: Every file the categoriser was fitted or calibrated on. A replayed row must match none of them.
TRAINING_FILES: tuple[Path, ...] = tuple(
    REPO_ROOT / "ml" / "data" / "processed" / f"{name}.parquet"
    for name in ("train", "val", "train_rebalanced", "val_rebalanced")
)

#: Simulator category hints -> Lumen labels (the simulator subset of ml/data/mapping.yaml; a test
#: keeps the two in step).
SIMULATOR_TO_LUMEN: dict[str, str] = {
    "Food & Dining": "Food & Dining",
    "Groceries": "Groceries",
    "Transport": "Transport",
    "Shopping": "Shopping",
    "Bills & Utilities": "Bills & Utilities",
    "Rent": "Rent",
    "Housing & Rent": "Rent",
    "Subscriptions": "Bills & Utilities",
    "Entertainment": "Entertainment",
    "Health": "Health",
    "Healthcare": "Health",
    "Education": "Education",
    "Travel": "Travel",
    "Investments": "Investments",
    "Income": "Income",
    "Salary": "Income",
    "Freelance": "Income",
    "Transfers": "Transfers",
    "Others": "Others",
}


@dataclass(frozen=True, slots=True)
class ReplayRow:
    """One held-out dataset row: its text and its true label."""

    row_key: str
    split: str
    source_dataset: str
    description: str
    merchant_norm: str
    true_label: str


@dataclass(frozen=True, slots=True)
class ReplayTransaction:
    """A replayed transaction: simulator timeline + held-out text and true label."""

    occurred_at: datetime
    amount_minor: int
    txn_type: str  # "income" | "expense"
    description: str
    wallet_type: str
    external_id: str
    row_key: str
    true_label: str
    split: str
    source_dataset: str


def normalise_merchant(value: str) -> str:
    return " ".join(str(value).strip().lower().split())


def text_key(value: str) -> str:
    return normalize_text(str(value))


def row_key_for(split: str, description: str) -> str:
    return hashlib.sha256(f"{split}|{text_key(description)}".encode()).hexdigest()[:24]


def _rel(path: Path) -> str:
    """Repo-relative POSIX path (absolute for files outside the repo, e.g. in tests)."""
    try:
        return path.resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


# --- Pool I/O (stdlib only) -------------------------------------------------------------------


def load_pool(path: Path = POOL_PATH) -> list[ReplayRow]:
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        return [ReplayRow(**json.loads(line)) for line in fh if line.strip()]


def load_manifest(path: Path = MANIFEST_PATH) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return loaded


def find_training_overlap(
    rows: Iterable[ReplayRow],
    training_texts: set[str],
    training_merchants: set[str],
) -> list[ReplayRow]:
    """Rows whose normalised text OR normalised merchant occurs in the training data."""
    return [
        r
        for r in rows
        if text_key(r.description) in training_texts
        or normalise_merchant(r.merchant_norm) in training_merchants
    ]


# --- Pool builder (offline; pandas imported lazily) -----------------------------------------------


def _training_keys(paths: Sequence[Path]) -> tuple[set[str], set[str]]:
    import pandas as pd

    texts: set[str] = set()
    merchants: set[str] = set()
    for p in paths:
        df = pd.read_parquet(p, columns=["description", "merchant_norm"])
        texts.update(df["description"].astype(str).map(text_key))
        merchants.update(df["merchant_norm"].astype(str).map(normalise_merchant))
    return texts, merchants


def load_training_keys() -> tuple[set[str], set[str]]:
    """Normalised texts and merchants of every training/validation file (for leakage checks)."""
    return _training_keys(TRAINING_FILES)


def build_pool(
    *,
    heldout: dict[str, Path] | None = None,
    training_files: Sequence[Path] = TRAINING_FILES,
    out_path: Path = POOL_PATH,
    manifest_path: Path = MANIFEST_PATH,
) -> dict[str, Any]:
    """Filter the held-out splits against the training data and write the pool + manifest."""
    import pandas as pd
    import yaml

    from ml.models.categorizer.prepare_data import apply_mapping_conventions

    splits = heldout or HELDOUT_SPLITS
    mapping_path = REPO_ROOT / "ml" / "config" / "mapping.yaml"
    mapping_cfg = yaml.safe_load(mapping_path.read_text(encoding="utf-8"))
    train_texts, train_merchants = _training_keys(training_files)

    rows: list[ReplayRow] = []
    per_split: dict[str, dict[str, int]] = {}
    for split, path in splits.items():
        # Labels as the evaluation scripts score them (harmonised conventions).
        df = apply_mapping_conventions(pd.read_parquet(path), mapping_cfg)
        stats = {"rows": int(len(df)), "text_overlap": 0, "merchant_overlap": 0, "kept": 0}
        seen: set[str] = set()
        for rec in df.itertuples(index=False):
            description = str(rec.description).strip()
            merchant = normalise_merchant(str(rec.merchant_norm))
            tkey = text_key(description)
            if not description or not merchant:
                continue
            if tkey in train_texts:
                stats["text_overlap"] += 1
                continue
            if merchant in train_merchants:
                stats["merchant_overlap"] += 1
                continue
            if tkey in seen:
                continue
            seen.add(tkey)
            rows.append(
                ReplayRow(
                    row_key=row_key_for(split, description),
                    split=split,
                    source_dataset=str(rec.source_dataset),
                    description=description,
                    merchant_norm=merchant,
                    true_label=str(rec.category),
                )
            )
            stats["kept"] += 1
        per_split[split] = stats

    leaked = find_training_overlap(rows, train_texts, train_merchants)
    if leaked:  # cannot happen given the filter above; refuse to write if it ever does
        raise RuntimeError(f"{len(leaked)} pool rows overlap the training data")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(out_path, "wt", encoding="utf-8", newline="\n") as fh:
        for r in sorted(rows, key=lambda x: x.row_key):
            fh.write(json.dumps(asdict(r), ensure_ascii=False, sort_keys=True) + "\n")

    labels: dict[str, int] = defaultdict(int)
    for r in rows:
        labels[r.true_label] += 1
    manifest: dict[str, Any] = {
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "pool_file": out_path.name,
        "pool_sha256": sha256_file(out_path),
        "rows": len(rows),
        "merchants": len({r.merchant_norm for r in rows}),
        "labels": dict(sorted(labels.items())),
        "splits": per_split,
        "heldout_inputs": {
            name: {"path": _rel(p), "sha256": sha256_file(p)} for name, p in splits.items()
        },
        "excluded_against": [{"path": _rel(p), "sha256": sha256_file(p)} for p in training_files],
        "rule": "keep a held-out row only if neither its normalised text nor its merchant occurs "
        "in any train/val file",
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


# --- Generator (dependency-free) ------------------------------------------------------------------


@dataclass(slots=True)
class _LabelPool:
    recurring: list[list[ReplayRow]]  # groups of rows sharing a merchant, in seeded order
    singles: list[ReplayRow]


def _index_pool(pool: Sequence[ReplayRow], rng: random.Random) -> dict[str, _LabelPool]:
    by_label_merchant: dict[str, dict[str, list[ReplayRow]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for r in pool:
        by_label_merchant[r.true_label][r.merchant_norm].append(r)
    index: dict[str, _LabelPool] = {}
    for label, groups in sorted(by_label_merchant.items()):
        recurring = [
            sorted(g, key=lambda x: x.row_key) for _, g in sorted(groups.items()) if len(g) > 1
        ]
        singles = sorted(
            (g[0] for _, g in sorted(groups.items()) if len(g) == 1), key=lambda x: x.row_key
        )
        rng.shuffle(recurring)
        index[label] = _LabelPool(recurring=recurring, singles=singles)
    return index


def generate_replay(
    pool: Sequence[ReplayRow],
    *,
    days: int,
    start_date: date | None = None,
    seed: int = 42,
    persona: str = "salaried",
    recurring_share: float = 0.75,
    inject_anomalies: bool = True,
) -> tuple[list[ReplayTransaction], dict[str, int]]:
    """Simulated timeline, held-out text. Returns the transactions and per-label skip counts.

    Merchants recur the way they do in real spending: a few merchants per label take most rows
    (Zipf weights over a seeded order), the rest are one-off rows from ``final_test``.
    """
    rng = random.Random(seed)
    index = _index_pool(pool, rng)
    skeleton = generate_transactions(
        persona=persona,
        days=days,
        start_date=start_date,
        seed=seed,
        inject_anomalies=inject_anomalies,
    )
    out: list[ReplayTransaction] = []
    skipped: dict[str, int] = defaultdict(int)
    for i, sim in enumerate(skeleton):
        label = SIMULATOR_TO_LUMEN.get(sim.category_hint, "Others")
        lp = index.get(label)
        if lp is None or (not lp.recurring and not lp.singles):
            skipped[label] += 1
            continue
        if lp.recurring and (not lp.singles or rng.random() < recurring_share):
            weights = [1.0 / (rank + 1) for rank in range(len(lp.recurring))]
            group = rng.choices(lp.recurring, weights=weights, k=1)[0]
            row = rng.choice(group)
        else:
            row = rng.choice(lp.singles)
        out.append(
            ReplayTransaction(
                occurred_at=sim.occurred_at,
                amount_minor=sim.amount_minor,
                txn_type=sim.txn_type,
                description=row.description,
                wallet_type=sim.wallet_type,
                external_id=f"replay:{seed}:{i}:{row.row_key}",
                row_key=row.row_key,
                true_label=row.true_label,
                split=row.split,
                source_dataset=row.source_dataset,
            )
        )
    return out, dict(skipped)


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Held-out replay pool")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("build", help="Build ml/data/replay/heldout_pool.jsonl.gz and its manifest")
    sub.add_parser("check", help="Verify the pool against the training data and its manifest")
    args = parser.parse_args(argv)
    if args.command == "build":
        print(json.dumps(build_pool(), indent=2))
        return
    manifest = load_manifest()
    rows = load_pool()
    texts, merchants = load_training_keys()
    leaked = find_training_overlap(rows, texts, merchants)
    result = {
        "rows": len(rows),
        "pool_sha256_matches_manifest": sha256_file(POOL_PATH) == manifest["pool_sha256"],
        "rows_overlapping_training": len(leaked),
        "splits": sorted({r.split for r in rows}),
    }
    print(json.dumps(result, indent=2))
    if leaked or not result["pool_sha256_matches_manifest"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
