"""Deterministic transaction narration normaliser and merchant alias resolver."""

from __future__ import annotations

import re
import unicodedata

# Banking / UPI VPA handles (both @handle and /handle forms)
_VPA_HANDLES = (
    "okaxis",
    "okicici",
    "oksbi",
    "okhdfcbank",
    "ybl",
    "ibl",
    "axl",
    "paytm",
    "upi",
    "apl",
    "axisbank",
    "hdfcbank",
    "icici",
    "sbi",
    "kotak",
    "indus",
    "federal",
    "barodampay",
)
_VPA_AT_RE = re.compile(r"@[a-z0-9._-]+", re.IGNORECASE)
_VPA_SLASH_RE = re.compile(
    r"(?:^|[\s/])(" + "|".join(_VPA_HANDLES) + r")(?=$|[\s/])",
    re.IGNORECASE,
)

# Payment rail & transaction direction prefixes/tokens
_RAIL_TOKENS_RE = re.compile(
    r"\b(?:upi|neft|imps|rtgs|ach|pos|cash|ecs|nach|cr|dr|p2a|p2p|p2m|autopay)\b",
    re.IGNORECASE,
)

# Masked card numbers like 432112XXXXXX1234 or XXXX1234
_CARD_MASK_RE = re.compile(r"\b(?:\d{4,6}x{4,8}\d{2,4}|x{4,8}\d{4})\b", re.IGNORECASE)

# Dates: DD/MM/YYYY, DD-MM-YY, YYYY-MM-DD, DD MMM YYYY
_DATE_RE = re.compile(
    r"\b(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}[/-]\d{1,2}[/-]\d{1,2}"
    r"|\d{1,2}[-\s](?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[-\s]?\d{2,4})\b",
    re.IGNORECASE,
)

# Reference IDs, UTRs, long digit sequences (5+ digits) or alphanumeric ref codes
_REF_CODE_RE = re.compile(
    r"\b(?:ref|utr|txn|id|ord|order)[\s:#-]*[a-z0-9]{4,}\b",
    re.IGNORECASE,
)
_LONG_DIGITS_RE = re.compile(r"\b\d{5,}\b")

# Trailing city tags commonly appended in POS narrations
_CITY_SUFFIX_RE = re.compile(
    r"\b(?:mumbai|bengaluru|bangalore|delhi|new delhi|hyderabad|"
    r"pune|chennai|kolkata|gurgaon|noida)\b",
    re.IGNORECASE,
)

# Corporate suffixes
_CORP_SUFFIX_RE = re.compile(
    r"\b(?:pvt\s+ltd|private\s+limited|ltd|limited|inc|corp|llp|co)\b",
    re.IGNORECASE,
)

# Bracketed simulator tags like [HIGH VALUE]
_BRACKET_TAG_RE = re.compile(r"\[[^\]]+\]")

# Common banking & merchant abbreviations -> expanded canonical words
ABBREVIATIONS: dict[str, str] = {
    "pymt": "payment",
    "pmt": "payment",
    "sal": "salary",
    "sub": "subscription",
    "subs": "subscription",
    "mktp": "marketplace",
    "intl": "international",
    "trf": "transfer",
    "tfr": "transfer",
    "inv": "invoice",
    "chrg": "charge",
    "chg": "charge",
    "rech": "recharge",
    "mob": "mobile",
    "elec": "electricity",
    "med": "medical",
    "pharma": "pharmacy",
    "rest": "restaurant",
    "wdl": "withdrawal",
    "dep": "deposit",
    "txn": "transaction",
    "bil": "bill",
    "bb": "broadband",
}

# Ordered (longest/most-specific patterns first) merchant alias rules.
# Each entry is (compiled_regex, canonical_merchant_name).
_MERCHANT_ALIAS_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:swgy|swiggy|bundl\s+technologies)\b"), "swiggy"),
    (re.compile(r"\b(?:zomato|zmto)\b"), "zomato"),
    (re.compile(r"\b(?:blinkit|grofers)\b"), "blinkit"),
    (re.compile(r"\b(?:zepto|kiranakart)\b"), "zepto"),
    (re.compile(r"\b(?:bigbasket|bbnow)\b"), "bigbasket"),
    (re.compile(r"\b(?:uber|ubr)\b"), "uber"),
    (re.compile(r"\b(?:rapido|roppen)\b"), "rapido"),
    (re.compile(r"\b(?:ola\s*cabs?|olamoney|ani\s+technologies)\b"), "ola"),
    (
        re.compile(r"\b(?:chai\s*point|chai\s*sutta\s*bar|chaiwala|local\s+tea\s+stall)\b"),
        "chai point",
    ),
    (re.compile(r"\b(?:d\s*mart|dmart|avenue\s+supermarts)\b"), "dmart"),
    (re.compile(r"\b(?:amazon\s*prime|amzn\s*prime)\b"), "amazon prime"),
    (re.compile(r"\b(?:amazon|amzn)\b"), "amazon"),
    (re.compile(r"\b(?:flipkart|fkrt)\b"), "flipkart"),
    (re.compile(r"\b(?:myntra)\b"), "myntra"),
    (re.compile(r"\b(?:nykaa)\b"), "nykaa"),
    (re.compile(r"\b(?:apollo\s*pharmacy)\b"), "apollo pharmacy"),
    (re.compile(r"\b(?:medplus)\b"), "medplus"),
    (re.compile(r"\b(?:1mg|tata\s*health)\b"), "1mg"),
    (re.compile(r"\b(?:max\s*healthcare|max\s*hospital)\b"), "max healthcare"),
    (re.compile(r"\b(?:bookmyshow|bigtree|bms)\b"), "bookmyshow"),
    (re.compile(r"\b(?:pvr|inox)\b"), "pvr inox"),
    (re.compile(r"\b(?:indianoil|indian\s*oil|iocl)\b"), "indianoil"),
    (re.compile(r"\b(?:hpcl|hindustan\s*petroleum)\b"), "hpcl"),
    (re.compile(r"\b(?:bpcl|bharat\s*petroleum)\b"), "bpcl"),
    (re.compile(r"\b(?:netflix|nflx)\b"), "netflix"),
    (re.compile(r"\b(?:spotify)\b"), "spotify"),
    (re.compile(r"\b(?:youtube|yt\s*premium)\b"), "youtube"),
    (re.compile(r"\b(?:airtel|bharti\s*airtel)\b"), "airtel"),
    (re.compile(r"\b(?:jio|reliance\s*jio)\b"), "jio"),
    (re.compile(r"\b(?:cult\s*fit|curefit)\b"), "cult.fit"),
    (re.compile(r"\b(?:aws|amazon\s*web\s*services)\b"), "aws"),
    (re.compile(r"\b(?:adobe)\b"), "adobe"),
    (re.compile(r"\b(?:figma)\b"), "figma"),
    (re.compile(r"\b(?:blue\s*tokai)\b"), "blue tokai"),
    (re.compile(r"\b(?:apple\s*bkc|apple\s*india|apple\s*store)\b"), "apple"),
    (re.compile(r"\b(?:makemytrip|mmt)\b"), "makemytrip"),
    (re.compile(r"\b(?:irctc)\b"), "irctc"),
    (re.compile(r"\b(?:stanza\s*living|stnza\s*living)\b"), "stanza living"),
    (re.compile(r"\b(?:wework)\b"), "wework"),
)

_PUNCT_TO_SPACE_RE = re.compile(r"[/\\*|_.,:;~`\"'!?()-]+")
_MULTI_SPACE_RE = re.compile(r"\s+")


def normalize_text(raw: str) -> str:
    """Normalise a raw transaction narration into clean, lowercase tokens.

    Steps:
    1. Unicode NFKC normalisation & lowercasing
    2. Strip bracketed tags, dates, masked card numbers, UPI VPA handles, and ref IDs
    3. Strip payment rail tokens (UPI/NEFT/IMPS/POS/ACH/etc.) and corporate suffixes
    4. Replace separators/punctuation with spaces and expand banking abbreviations
    5. Collapse whitespace
    """
    if not raw:
        return ""

    text = unicodedata.normalize("NFKC", raw).lower().strip()
    text = _BRACKET_TAG_RE.sub(" ", text)
    text = _VPA_AT_RE.sub(" ", text)
    text = _DATE_RE.sub(" ", text)
    text = _CARD_MASK_RE.sub(" ", text)
    text = _REF_CODE_RE.sub(" ", text)
    text = _VPA_SLASH_RE.sub(" ", text)
    text = _PUNCT_TO_SPACE_RE.sub(" ", text)
    text = _LONG_DIGITS_RE.sub(" ", text)
    text = _RAIL_TOKENS_RE.sub(" ", text)
    text = _CORP_SUFFIX_RE.sub(" ", text)
    text = _CITY_SUFFIX_RE.sub(" ", text)

    tokens = [ABBREVIATIONS.get(tok, tok) for tok in text.split()]
    # Remove single-character stray tokens (except digits/meaningful single letters if needed)
    cleaned = [tok for tok in tokens if len(tok) > 1 or tok.isalnum()]
    return _MULTI_SPACE_RE.sub(" ", " ".join(cleaned)).strip()


def extract_merchant(raw: str) -> str:
    """Resolve a raw transaction narration to a canonical lowercase merchant name."""
    normalized = normalize_text(raw)
    if not normalized:
        return "unknown"

    for pattern, canonical in _MERCHANT_ALIAS_RULES:
        if pattern.search(normalized):
            return canonical

    return normalized
