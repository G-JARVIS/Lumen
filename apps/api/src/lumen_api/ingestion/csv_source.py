import csv
import io
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

from lumen_api.domain.entities import TransactionSource as TransactionSourceKind
from lumen_api.domain.entities import TransactionType
from lumen_api.domain.errors import ValidationError
from lumen_api.ingestion.base import RawTransaction

_CANDIDATE_DELIMITERS = (",", ";", "\t", "|")

_DATE_FORMATS: tuple[str, ...] = (
    "%Y-%m-%d",
    "%d/%m/%Y",
    "%d-%m-%Y",
    "%d/%m/%y",
    "%d-%m-%y",
    "%d %b %Y",
    "%d-%b-%Y",
    "%d %b %y",
    "%d-%b-%y",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
    "%d/%m/%Y %H:%M:%S",
    "%m/%d/%Y",
)

_CURRENCY_CLEAN_RE = re.compile(r"[₹,\s]|INR", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class CsvColumnMapping:
    date_column: str
    description_column: str
    amount_column: str | None = None
    debit_column: str | None = None
    credit_column: str | None = None
    type_column: str | None = None
    merchant_column: str | None = None
    reference_column: str | None = None


@dataclass(frozen=True, slots=True)
class CsvDetectionResult:
    delimiter: str
    date_format: str
    headers: list[str]
    suggested_mapping: CsvColumnMapping
    total_rows: int


def detect_delimiter(content: str) -> str:
    """Auto-detect CSV delimiter from sample lines."""
    lines = [line for line in content.splitlines() if line.strip()][:10]
    if not lines:
        return ","
    sample = "\n".join(lines)
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters="".join(_CANDIDATE_DELIMITERS))
        if dialect.delimiter in _CANDIDATE_DELIMITERS:
            return dialect.delimiter
    except csv.Error:
        pass

    best_delim = ","
    best_score = -1
    for delim in _CANDIDATE_DELIMITERS:
        counts = [line.count(delim) for line in lines]
        if counts[0] > 0 and all(c == counts[0] for c in counts):
            score = counts[0] * 10
        else:
            score = sum(counts)
        if score > best_score:
            best_score = score
            best_delim = delim
    return best_delim


def detect_date_format(date_samples: list[str]) -> str:
    """Auto-detect the most likely date format from non-empty date strings."""
    cleaned = [s.strip() for s in date_samples if s and s.strip()][:25]
    if not cleaned:
        return "%Y-%m-%d"

    best_fmt = "%Y-%m-%d"
    best_hits = -1
    for fmt in _DATE_FORMATS:
        hits = 0
        for sample in cleaned:
            try:
                datetime.strptime(sample, fmt)
                hits += 1
            except ValueError:
                continue
        if hits == len(cleaned):
            return fmt
        if hits > best_hits:
            best_hits = hits
            best_fmt = fmt
    return best_fmt


def _match_header(headers: list[str], candidates: tuple[str, ...]) -> str | None:
    normalized = {h.strip().lower(): h for h in headers}
    for cand in candidates:
        if cand in normalized:
            return normalized[cand]
    for h in headers:
        low = h.strip().lower()
        for cand in candidates:
            if cand in low:
                return h
    return None


def suggest_column_mapping(headers: list[str]) -> CsvColumnMapping:
    """Suggest column mapping from detected CSV headers."""
    date_col = _match_header(
        headers,
        (
            "date",
            "txn date",
            "transaction date",
            "value dt",
            "posting date",
            "occurred_at",
        ),
    ) or (headers[0] if headers else "date")
    desc_col = _match_header(
        headers,
        ("narration", "description", "particulars", "details", "memo", "remarks"),
    ) or (headers[1] if len(headers) > 1 else date_col)
    merchant_col = _match_header(
        headers, ("merchant", "merchant_raw", "payee", "vendor")
    )
    amount_col = _match_header(
        headers, ("amount", "txn amount", "transaction amount", "amt")
    )
    debit_col = _match_header(
        headers,
        ("debit", "withdrawal amt.", "withdrawal amt", "withdrawal", "dr", "paid out"),
    )
    credit_col = _match_header(
        headers,
        ("credit", "deposit amt.", "deposit amt", "deposit", "cr", "paid in"),
    )
    type_col = _match_header(headers, ("type", "txn type", "dr/cr", "cr/dr"))
    ref_col = _match_header(
        headers,
        ("chq./ref.no.", "ref no./cheque no.", "ref no", "utr", "reference", "ref"),
    )

    if debit_col is not None and credit_col is not None:
        amount_col = None

    return CsvColumnMapping(
        date_column=date_col,
        description_column=desc_col,
        amount_column=amount_col,
        debit_column=debit_col,
        credit_column=credit_col,
        type_column=type_col,
        merchant_column=merchant_col,
        reference_column=ref_col,
    )


def _read_csv_rows(
    content: str, delimiter: str
) -> tuple[list[str], list[dict[str, str]]]:
    cleaned_content = content.lstrip("\ufeff")
    reader = csv.DictReader(io.StringIO(cleaned_content), delimiter=delimiter)
    if reader.fieldnames is None:
        raise ValidationError(
            code="CSV_EMPTY_OR_INVALID",
            message="CSV file has no header row.",
        )
    headers = [h.strip() for h in reader.fieldnames if h is not None]
    rows: list[dict[str, str]] = []
    for raw_row in reader:
        normalized_row = {
            (k.strip() if k is not None else ""): (v.strip() if v is not None else "")
            for k, v in raw_row.items()
        }
        if any(normalized_row.values()):
            rows.append(normalized_row)
    return headers, rows


def inspect_csv(content: str) -> CsvDetectionResult:
    """Inspect a CSV file and return detected delimiter, date format, headers, and mapping."""
    delimiter = detect_delimiter(content)
    headers, rows = _read_csv_rows(content, delimiter)
    suggested = suggest_column_mapping(headers)
    date_samples = [r.get(suggested.date_column, "") for r in rows[:25]]
    date_format = detect_date_format(date_samples)
    return CsvDetectionResult(
        delimiter=delimiter,
        date_format=date_format,
        headers=headers,
        suggested_mapping=suggested,
        total_rows=len(rows),
    )


def parse_amount_minor(raw: str | None) -> int | None:
    """Parse an amount string into signed integer minor units (paise) using Decimal."""
    if raw is None:
        return None
    text = raw.strip()
    if not text or text in ("-", "--", "N/A", "na"):
        return None

    negative = False
    if text.startswith("(") and text.endswith(")"):
        negative = True
        text = text[1:-1].strip()

    cleaned = _CURRENCY_CLEAN_RE.sub("", text)
    if not cleaned:
        return None
    try:
        dec = Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValidationError(
            code="CSV_INVALID_AMOUNT",
            message=f"Invalid monetary amount in CSV: {raw!r}",
        ) from exc
    if negative:
        dec = -abs(dec)
    return int((dec * 100).to_integral_value())


def parse_csv_date(raw: str, date_format: str) -> datetime:
    """Parse a CSV date string into a timezone-aware UTC datetime."""
    text = raw.strip()
    for fmt in (date_format, *_DATE_FORMATS):
        try:
            dt = datetime.strptime(text, fmt)
            if dt.tzinfo is None:
                return dt.replace(tzinfo=UTC)
            return dt.astimezone(UTC)
        except ValueError:
            continue
    raise ValidationError(
        code="CSV_INVALID_DATE",
        message=f"Could not parse date {raw!r} with format {date_format!r}.",
    )


class CsvStatementSource:
    """Adapter that parses CSV bank statements into RawTransaction items."""

    source_type = TransactionSourceKind.CSV

    def __init__(
        self,
        *,
        content: str,
        mapping: CsvColumnMapping,
        delimiter: str | None = None,
        date_format: str | None = None,
    ) -> None:
        self._content = content
        self._mapping = mapping
        self._delimiter = delimiter or detect_delimiter(content)
        self._date_format = date_format

    def fetch(self) -> Iterable[RawTransaction]:
        headers, rows = _read_csv_rows(self._content, self._delimiter)
        if self._mapping.date_column not in headers:
            raise ValidationError(
                code="CSV_MISSING_COLUMN",
                message=f"Mapped date column {self._mapping.date_column!r} not found in CSV.",
            )
        if self._mapping.description_column not in headers:
            raise ValidationError(
                code="CSV_MISSING_COLUMN",
                message=(
                    f"Mapped description column {self._mapping.description_column!r} "
                    "not found in CSV."
                ),
            )
        if not self._mapping.amount_column and not (
            self._mapping.debit_column or self._mapping.credit_column
        ):
            raise ValidationError(
                code="CSV_MISSING_AMOUNT_MAPPING",
                message="Either amount_column or debit_column/credit_column must be mapped.",
            )

        effective_date_fmt = self._date_format or detect_date_format(
            [r.get(self._mapping.date_column, "") for r in rows[:25]]
        )

        for row in rows:
            raw_date = row.get(self._mapping.date_column, "")
            if not raw_date:
                continue

            occurred_at = parse_csv_date(raw_date, effective_date_fmt)
            description = row.get(self._mapping.description_column, "") or None
            merchant_raw = (
                row.get(self._mapping.merchant_column, "")
                if self._mapping.merchant_column
                else None
            ) or description
            external_id = (
                row.get(self._mapping.reference_column, "") or None
                if self._mapping.reference_column
                else None
            )

            amount_minor, txn_type = self._extract_amount_and_type(row)
            if amount_minor is None or amount_minor <= 0:
                continue

            yield RawTransaction(
                occurred_at=occurred_at,
                amount_minor=amount_minor,
                txn_type=txn_type,
                merchant_raw=merchant_raw,
                description=description,
                external_id=external_id,
            )

    def _extract_amount_and_type(
        self, row: dict[str, str]
    ) -> tuple[int | None, TransactionType]:
        if self._mapping.amount_column is not None:
            signed_minor = parse_amount_minor(row.get(self._mapping.amount_column))
            if signed_minor is None or signed_minor == 0:
                return None, TransactionType.EXPENSE

            if self._mapping.type_column is not None:
                raw_type = row.get(self._mapping.type_column, "").strip().lower()
                if raw_type in ("cr", "credit", "income", "inflow"):
                    return abs(signed_minor), TransactionType.INCOME
                if raw_type in ("dr", "debit", "expense", "outflow"):
                    return abs(signed_minor), TransactionType.EXPENSE

            if signed_minor < 0:
                return abs(signed_minor), TransactionType.EXPENSE
            return signed_minor, TransactionType.INCOME

        debit_minor = (
            parse_amount_minor(row.get(self._mapping.debit_column))
            if self._mapping.debit_column
            else None
        )
        credit_minor = (
            parse_amount_minor(row.get(self._mapping.credit_column))
            if self._mapping.credit_column
            else None
        )
        if debit_minor is not None and abs(debit_minor) > 0:
            return abs(debit_minor), TransactionType.EXPENSE
        if credit_minor is not None and abs(credit_minor) > 0:
            return abs(credit_minor), TransactionType.INCOME
        return None, TransactionType.EXPENSE
