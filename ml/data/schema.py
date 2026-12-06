"""Unified ML transaction dataset schema and category mapping utilities."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

DEFAULT_MAPPING_PATH = Path(__file__).resolve().parent / "mapping.yaml"

REQUIRED_COLUMNS: tuple[str, ...] = (
    "description",
    "merchant_norm",
    "amount_minor",
    "category",
    "occurred_at",
    "source_dataset",
)

OPTIONAL_COLUMNS: tuple[str, ...] = (
    "is_anomaly",
    "is_label_noisy",
    "raw_category",
    "txn_type",
)


@dataclass(frozen=True, slots=True)
class CategoryMapper:
    """Maps raw source categories to Lumen's canonical category tree."""

    canonical_categories: frozenset[str]
    mappings: dict[str, str]
    default_category: str = "Others"

    @classmethod
    def from_yaml(cls, path: Path | None = None) -> CategoryMapper:
        target = path or DEFAULT_MAPPING_PATH
        with target.open("r", encoding="utf-8") as fh:
            data: dict[str, Any] = yaml.safe_load(fh)

        canonical = frozenset(str(c) for c in data["canonical_categories"])
        default_cat = str(data.get("default_category", "Others"))
        if default_cat not in canonical:
            raise ValueError(f"default_category {default_cat!r} is not in canonical_categories")

        raw_mappings: dict[str, str] = {}
        for src, dst in data.get("mappings", {}).items():
            dst_str = str(dst)
            if dst_str not in canonical:
                raise ValueError(
                    f"Mapping target {dst_str!r} for {src!r} is not in canonical_categories"
                )
            raw_mappings[str(src).strip().lower()] = dst_str

        return cls(
            canonical_categories=canonical,
            mappings=raw_mappings,
            default_category=default_cat,
        )

    def map_category(self, raw_category: str | None) -> str:
        """Map a raw category string to a canonical Lumen category."""
        if raw_category is None:
            return self.default_category
        key = str(raw_category).strip().lower()
        if not key:
            return self.default_category
        if key in self.mappings:
            return self.mappings[key]
        # Exact case-insensitive match against canonical categories
        for cat in self.canonical_categories:
            if cat.lower() == key:
                return cat
        return self.default_category


def validate_unified_dataframe(
    df: pd.DataFrame,
    *,
    mapper: CategoryMapper | None = None,
) -> pd.DataFrame:
    """Validate and enforce dtypes on a unified transaction DataFrame.

    Raises ValueError if required columns are missing, amount_minor is non-integer
    or negative, or categories are outside the canonical category tree.
    """
    missing = [col for col in REQUIRED_COLUMNS if col not in df.columns]
    if missing:
        raise ValueError(f"Missing required columns: {missing}")

    out = df.copy()
    out["description"] = out["description"].fillna("").astype(str)
    out["merchant_norm"] = out["merchant_norm"].fillna("").astype(str)
    out["source_dataset"] = out["source_dataset"].fillna("").astype(str)

    if pd.api.types.is_float_dtype(out["amount_minor"]):
        raise ValueError("amount_minor must be integer minor units, not float")

    if "text_only" in out.columns:
        out["text_only"] = out["text_only"].fillna(False).astype(bool)
    else:
        out["text_only"] = False

    non_text_only = ~out["text_only"]
    if out.loc[non_text_only, "amount_minor"].isna().any():
        raise ValueError("amount_minor cannot contain null values for non-text_only rows")

    out["amount_minor"] = out["amount_minor"].astype("Int64")
    non_null_amts = out["amount_minor"].dropna()
    if (non_null_amts < 0).any():
        raise ValueError("amount_minor must be non-negative")

    out["occurred_at"] = pd.to_datetime(out["occurred_at"], utc=True)

    active_mapper = mapper or CategoryMapper.from_yaml()
    unknown_cats = set(out["category"].dropna().astype(str)) - active_mapper.canonical_categories
    if unknown_cats:
        raise ValueError(f"Non-canonical categories found: {sorted(unknown_cats)}")

    if "is_anomaly" in out.columns:
        out["is_anomaly"] = out["is_anomaly"].fillna(False).astype(bool)
    if "is_label_noisy" in out.columns:
        out["is_label_noisy"] = out["is_label_noisy"].fillna(False).astype(bool)
    if "is_india_like" in out.columns:
        out["is_india_like"] = out["is_india_like"].fillna(False).astype(bool)
    if "country" in out.columns:
        out["country"] = out["country"].astype("string")

    return out


def make_unified_record(
    *,
    description: str,
    merchant_norm: str,
    amount_minor: int,
    category: str,
    occurred_at: datetime,
    source_dataset: str,
    is_anomaly: bool = False,
    is_label_noisy: bool = False,
    raw_category: str | None = None,
) -> dict[str, Any]:
    """Create a validated single record dict in the unified schema."""
    if not isinstance(amount_minor, int) or isinstance(amount_minor, bool):
        raise TypeError("amount_minor must be an int")
    if amount_minor < 0:
        raise ValueError("amount_minor must be non-negative")
    return {
        "description": description,
        "merchant_norm": merchant_norm,
        "amount_minor": amount_minor,
        "category": category,
        "occurred_at": occurred_at,
        "source_dataset": source_dataset,
        "is_anomaly": is_anomaly,
        "is_label_noisy": is_label_noisy,
        "raw_category": raw_category or category,
    }
