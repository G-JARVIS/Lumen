"""Generate a data quality report across all raw datasets in ml/data/raw/."""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from ml.data.schema import CategoryMapper
from ml.features.text import normalize_text
from ml.output_guard import OutputGuard, add_output_args, ensure_utf8_stdout

DEFAULT_RAW_DIR = Path(__file__).resolve().parent / "raw"
DEFAULT_REPORT_PATH = Path(__file__).resolve().parent.parent / "reports" / "data_quality.md"


def _load_raw_sources(raw_dir: Path) -> dict[str, pd.DataFrame]:
    sources: dict[str, pd.DataFrame] = {}

    mitul = raw_dir / "mitulshah_transaction_categorization_100k.parquet"
    if mitul.exists():
        sources["mitulshah"] = pd.read_parquet(mitul)

    exp = raw_dir / "expense_tracker_002.parquet"
    if exp.exists():
        sources["expense_tracker_002"] = pd.read_parquet(exp)

    arun = raw_dir / "arunagirinathan_transaction_dataset.parquet"
    if arun.exists():
        sources["arunagirinathan"] = pd.read_parquet(arun)

    for cc_sub in ("creditcard/creditcard.csv", "kaggle_creditcardfraud/creditcard.csv"):
        cc = raw_dir / cc_sub
        if cc.exists():
            sources["creditcard"] = pd.read_csv(cc)
            break

    return sources


def _resolve_columns(name: str, df: pd.DataFrame) -> tuple[str | None, str | None]:
    """Return (description_col, category_col) for a raw source."""
    if name == "mitulshah":
        return "transaction_description", "category"
    if name == "expense_tracker_002":
        return "note", "categories"
    if name == "arunagirinathan":
        return "description", "category"
    if name == "creditcard":
        return None, "Class"
    desc_col = next(
        (c for c in ("description", "transaction_description", "note") if c in df), None
    )
    cat_col = next((c for c in ("category", "categories", "Class") if c in df), None)
    return desc_col, cat_col


def generate_quality_report(
    *,
    raw_dir: Path = DEFAULT_RAW_DIR,
    report_path: Path = DEFAULT_REPORT_PATH,
    seed: int = 42,
) -> Path:
    """Inspect all raw datasets and write a markdown quality report."""
    sources = _load_raw_sources(raw_dir)
    mapper = CategoryMapper.from_yaml()
    unmapped_rows: list[tuple[str, str, int]] = []

    lines: list[str] = [
        "# Lumen ML Raw Data Quality Report",
        "",
        f"Raw directory: `{raw_dir}`",
        f"Sources found: {', '.join(sources.keys()) if sources else 'None'}",
        "",
    ]

    for name, df in sources.items():
        lines.append(f"## Source: `{name}`")
        lines.append("")
        lines.append(f"- **Row count**: {len(df):,}")
        lines.append(f"- **Columns**: {', '.join(f'`{c}`' for c in df.columns)}")

        desc_col, cat_col = _resolve_columns(name, df)

        if cat_col and cat_col in df.columns:
            vc = df[cat_col].fillna("<NULL>").astype(str).value_counts()
            lines.append("")
            lines.append("### Category Distribution")
            lines.append("")
            lines.append("| Raw Category | Count | % |")
            lines.append("| --- | ---: | ---: |")
            for cat_val, cnt in vc.items():
                pct = (cnt / len(df)) * 100.0 if len(df) else 0.0
                lines.append(f"| {cat_val} | {cnt:,} | {pct:.2f}% |")
                if name != "creditcard":
                    key = str(cat_val).strip().lower()
                    in_map = key in mapper.mappings or any(
                        c.lower() == key for c in mapper.canonical_categories
                    )
                    if not in_map:
                        unmapped_rows.append((name, str(cat_val), int(cnt)))

        if "country" in df.columns:
            lines.append("")
            lines.append("### Country Split")
            lines.append("")
            lines.append("| Country | Count | % |")
            lines.append("| --- | ---: | ---: |")
            for val, cnt in (
                df["country"].fillna("<NULL>").astype(str).value_counts().head(15).items()
            ):
                lines.append(f"| {val} | {cnt:,} | {cnt / len(df) * 100:.2f}% |")

        if "currency" in df.columns:
            lines.append("")
            lines.append("### Currency Split")
            lines.append("")
            lines.append("| Currency | Count | % |")
            lines.append("| --- | ---: | ---: |")
            for val, cnt in (
                df["currency"].fillna("<NULL>").astype(str).value_counts().head(15).items()
            ):
                lines.append(f"| {val} | {cnt:,} | {cnt / len(df) * 100:.2f}% |")

        if desc_col and desc_col in df.columns:
            descs = df[desc_col].fillna("").astype(str)
            lens = descs.str.len()
            exact_dup_rate = float(descs.duplicated().mean()) * 100.0
            normed = descs.map(normalize_text)
            near_dup_rate = float(normed.duplicated().mean()) * 100.0
            lines.append("")
            lines.append("### Description & Duplicate Stats")
            lines.append("")
            lines.append(
                f"- **Length (chars)**: min={int(lens.min())}, "
                f"median={float(lens.median()):.1f}, mean={float(lens.mean()):.1f}, "
                f"max={int(lens.max())}"
            )
            lines.append(f"- **Exact-duplicate rate**: {exact_dup_rate:.2f}%")
            lines.append(f"- **Near-duplicate rate (normalised text)**: {near_dup_rate:.2f}%")

        lines.append("")
        lines.append("### 10 Random Samples")
        lines.append("")
        sample_df = df.sample(n=min(10, len(df)), random_state=seed)
        if name == "creditcard":
            sample_df = sample_df[["Time", "Amount", "Class"]]
        headers = [str(c) for c in sample_df.columns]
        lines.append("| " + " | ".join(headers) + " |")
        lines.append("| " + " | ".join("---" for _ in headers) + " |")
        for row in sample_df.itertuples(index=False, name=None):
            cells = [str(v).replace("|", "\\|").replace("\n", " ") for v in row]
            lines.append("| " + " | ".join(cells) + " |")
        lines.append("")

    lines.append("## Unmapped Source Categories (Missing from `mapping.yaml`)")
    lines.append("")
    if unmapped_rows:
        lines.append("| Source | Raw Category | Affected Rows |")
        lines.append("| --- | --- | ---: |")
        for src, raw_cat, cnt in sorted(unmapped_rows, key=lambda x: -x[2]):
            lines.append(f"| {src} | {raw_cat} | {cnt:,} |")
    else:
        lines.append("All source categories are mapped in `mapping.yaml`.")
    lines.append("")

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"[quality] Wrote {report_path}")
    return report_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate raw data quality report.")
    parser.add_argument("--raw-dir", type=Path, default=DEFAULT_RAW_DIR)
    parser.add_argument("--output", type=Path, default=DEFAULT_REPORT_PATH)
    parser.add_argument("--seed", type=int, default=42)
    add_output_args(parser)
    args = parser.parse_args(argv)
    ensure_utf8_stdout()
    guard = OutputGuard.from_args("data_quality", args)
    generate_quality_report(
        raw_dir=args.raw_dir, report_path=guard.path(args.output), seed=args.seed
    )
    guard.finalize()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
