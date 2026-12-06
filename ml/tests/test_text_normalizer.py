"""Unit tests for ml.features.text (30+ cases)."""

from __future__ import annotations

import pytest
from ml.features.text import extract_merchant, normalize_text


@pytest.mark.parametrize(
    ("raw", "expected_merchant"),
    [
        ("SWGY", "swiggy"),
        ("SWIGGY*ORDER", "swiggy"),
        ("UPI/492817364/BUNDL TECHNOLOGIES SWIGGY/okaxis", "swiggy"),
        ("Swiggy Instamart", "swiggy"),
        ("ZOMATO MEDIA PVT LTD", "zomato"),
        ("UPI/918273645/ZOMATO*BLR/ybl", "zomato"),
        ("ZMTO*ORDER 123456", "zomato"),
        ("GROFERS BLINKIT", "blinkit"),
        ("UPI/112233445/BLINKIT GROCERY/paytm", "blinkit"),
        ("KIRANAKART ZEPTO", "zepto"),
        ("ZEPTO NOW", "zepto"),
        ("BBNow BigBasket", "bigbasket"),
        ("POS/432112XXXXXX9876/UBER INDIA/MUMBAI", "uber"),
        ("UBER*RIDE 998877", "uber"),
        ("ROPPEN RAPIDO AUTO", "rapido"),
        ("OLA CABS", "ola"),
        ("ANI TECHNOLOGIES OLA", "ola"),
        ("UPI/556677889/CHAI SUTTA BAR/axl", "chai point"),
        ("LOCAL TEA STALL", "chai point"),
        ("AVENUE SUPERMARTS DMART", "dmart"),
        ("D-MART READY", "dmart"),
        ("AMZN MKTP IN", "amazon"),
        ("AMAZON PAY INDIA", "amazon"),
        ("ACH/DR/AMAZON PRIME/AUTOPAY", "amazon prime"),
        ("FKRT*FLIPKART", "flipkart"),
        ("MYNTRA DESIGNS PVT LTD", "myntra"),
        ("NYKAA FASHION", "nykaa"),
        ("APOLLO PHARMACY", "apollo pharmacy"),
        ("MEDPLUS PHARMACY", "medplus"),
        ("1MG TATA HEALTH", "1mg"),
        ("BIGTREE BOOKMYSHOW", "bookmyshow"),
        ("PVR INOX CINEMAS", "pvr inox"),
        ("INDIANOIL PETROL", "indianoil"),
        ("HPCL FUEL STATION", "hpcl"),
        ("BPCL COCO", "bpcl"),
        ("ACH/DR/NETFLIX INDIA/AUTOPAY", "netflix"),
        ("ACH/DR/SPOTIFY INDIA/SUB", "spotify"),
        ("ACH/DR/GOOGLE YOUTUBE/SUB", "youtube"),
        ("UPI/AIRTEL BROADBAND/BILL", "airtel"),
        ("UPI/JIO PREPAID RECHARGE", "jio"),
        ("ACH/DR/CUREFIT HEALTH/SUB", "cult.fit"),
        ("POS/AWS CLOUD BILLING/MUMBAI", "aws"),
        ("ACH/DR/ADOBE SYSTEMS/SUB", "adobe"),
        ("POS/FIGMA INC/INTL", "figma"),
        ("UPI/BLUE TOKAI COFFEE/SUB", "blue tokai"),
        ("POS/APPLE BKC MUMBAI/ELECTRONICS", "apple"),
        ("POS/MAKEMYTRIP/FLIGHT BOOKING", "makemytrip"),
        ("IRCTC RAIL TICKET", "irctc"),
        ("POS/MAX HOSPITAL/EMERGENCY", "max healthcare"),
    ],
)
def test_extract_merchant_aliases(raw: str, expected_merchant: str) -> None:
    assert extract_merchant(raw) == expected_merchant


@pytest.mark.parametrize(
    ("raw", "expected_tokens"),
    [
        ("", ""),
        ("   ", ""),
        ("12/05/2025 UPI/123456789/COFFEE@okicici", "coffee"),
        ("2025-11-01 NEFT/CR/99887766/ACME SAL", "acme salary"),
        ("IMPS/P2A/77665544/LANDLORD PYMT", "landlord payment"),
        ("ACH/DR/11223344/CLOUD SUB", "cloud subscription"),
        ("POS/432112XXXXXX1234/INTL TRF/BENGALURU", "international transfer"),
        ("REF:ABC12345 MOB RECH CHRG", "mobile recharge charge"),
    ],
)
def test_normalize_text_cleaning_and_abbreviations(raw: str, expected_tokens: str) -> None:
    assert normalize_text(raw) == expected_tokens
