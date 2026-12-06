import re
from collections.abc import Iterable
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

from lumen_api.domain.entities import TransactionSource as TransactionSourceKind
from lumen_api.domain.entities import TransactionType
from lumen_api.domain.errors import ValidationError
from lumen_api.ingestion.base import RawTransaction

_AMOUNT_RE = re.compile(
    r"(?:Rs\.?|INR|₹)\s*([\d,]+(?:\.\d{1,2})?)|(?:debited|credited)\s+(?:by|with)\s+(?:Rs\.?|INR|₹)?\s*([\d,]+(?:\.\d{1,2})?)",
    re.IGNORECASE,
)

_DIRECTION_DEBIT_RE = re.compile(
    r"\b(?:debited|spent|paid|withdrawn|dr|sent)\b",
    re.IGNORECASE,
)
_DIRECTION_CREDIT_RE = re.compile(
    r"\b(?:credited|received|deposited|cr|refund)\b",
    re.IGNORECASE,
)

_VPA_MERCHANT_RE = re.compile(
    r"(?:to\s+VPA\s+|VPA\s+)([a-zA-Z0-9._-]+@[a-zA-Z0-9]+)",
    re.IGNORECASE,
)
_TO_AT_MERCHANT_RE = re.compile(
    r"\b(?:at|to|trf\s+to|towards)\s+([A-Za-z0-9*&._ -]{2,40}?)"
    r"(?=\s+(?:on|Ref|UPI|via|Avl|Bal|\(|$)|[.\n]|$)",
    re.IGNORECASE,
)
_REF_RE = re.compile(
    r"(?:UPI\s*Ref(?:\s*No)?|Ref(?:\s*No)?|UTR|Refno)\s*[:#-]?\s*([A-Za-z0-9]{6,24})",
    re.IGNORECASE,
)
_DATE_RE = re.compile(
    r"\b(\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}:\d{2})?|"
    r"\d{2}[-/]\d{2}[-/]\d{2,4}|\d{2}[A-Za-z]{3}\d{2,4})\b"
)

_SMS_DATE_FORMATS: tuple[str, ...] = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d",
    "%d-%m-%Y",
    "%d/%m/%Y",
    "%d-%m-%y",
    "%d/%m/%y",
    "%d%b%y",
    "%d%b%Y",
)


def _parse_sms_amount(text: str) -> int:
    match = _AMOUNT_RE.search(text)
    if match is None:
        raise ValidationError(
            code="SMS_PARSE_FAILED",
            message="Could not extract transaction amount from SMS alert.",
        )
    raw_num = (match.group(1) or match.group(2) or "").replace(",", "").strip()
    try:
        dec = Decimal(raw_num)
    except InvalidOperation as exc:
        raise ValidationError(
            code="SMS_PARSE_FAILED",
            message="Invalid amount format in SMS alert.",
        ) from exc
    amount_minor = int((dec * 100).to_integral_value())
    if amount_minor <= 0:
        raise ValidationError(
            code="SMS_PARSE_FAILED",
            message="Parsed SMS amount must be positive.",
        )
    return amount_minor


def _parse_sms_type(text: str) -> TransactionType:
    has_credit = bool(_DIRECTION_CREDIT_RE.search(text))
    has_debit = bool(_DIRECTION_DEBIT_RE.search(text))
    if has_credit and not has_debit:
        return TransactionType.INCOME
    if has_debit:
        return TransactionType.EXPENSE
    raise ValidationError(
        code="SMS_PARSE_FAILED",
        message="Could not determine debit/credit direction from SMS alert.",
    )


def _parse_sms_date(text: str) -> datetime:
    match = _DATE_RE.search(text)
    if match is not None:
        raw_dt = match.group(1).strip()
        for fmt in _SMS_DATE_FORMATS:
            try:
                return datetime.strptime(raw_dt, fmt).replace(tzinfo=UTC)
            except ValueError:
                continue
    return datetime.now(UTC)


def _parse_sms_merchant(text: str) -> str | None:
    vpa_match = _VPA_MERCHANT_RE.search(text)
    if vpa_match is not None:
        vpa = vpa_match.group(1)
        return vpa.split("@", 1)[0].upper()
    to_match = _TO_AT_MERCHANT_RE.search(text)
    if to_match is not None:
        candidate = " ".join(to_match.group(1).split()).strip(" -.,")
        if candidate:
            return candidate
    return None


class SmsAlertSource:
    """Single-item TransactionSource adapter wrapping a parsed SMS alert."""

    source_type = TransactionSourceKind.MANUAL

    def __init__(self, raw_txn: RawTransaction) -> None:
        self._raw_txn = raw_txn

    def fetch(self) -> Iterable[RawTransaction]:
        yield self._raw_txn


class SmsAlertParser:
    """Regex-based parser converting Indian UPI/bank SMS alerts into RawTransaction."""

    def parse(self, text: str) -> RawTransaction:
        cleaned = " ".join(text.strip().split())
        if not cleaned:
            raise ValidationError(
                code="SMS_PARSE_FAILED",
                message="SMS alert text cannot be empty.",
            )

        amount_minor = _parse_sms_amount(cleaned)
        txn_type = _parse_sms_type(cleaned)
        occurred_at = _parse_sms_date(cleaned)
        merchant = _parse_sms_merchant(cleaned)
        ref_match = _REF_RE.search(cleaned)
        external_id = ref_match.group(1) if ref_match is not None else None

        return RawTransaction(
            occurred_at=occurred_at,
            amount_minor=amount_minor,
            txn_type=txn_type,
            merchant_raw=merchant,
            description=cleaned,
            external_id=external_id,
            tags=("sms",),
        )

    def to_source(self, text: str) -> SmsAlertSource:
        return SmsAlertSource(self.parse(text))
