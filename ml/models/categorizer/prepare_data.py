"""Prepare harmonised, diverse (>=150 merchants, >=3k unique texts) dataset and sealed clean final_test."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml
from ml.features.text import normalize_text
from ml.output_guard import standard_guard

# 168 distinct Indian merchants (12 per category x 14 categories) with aliases
SIMULATOR_MERCHANTS: dict[str, list[tuple[str, list[str]]]] = {
    "Food & Dining": [
        ("swiggy", ["BUNDL TECHNOLOGIES SWIGGY", "SWIGGY FOOD", "SWIGGY ORDER"]),
        ("zomato", ["ZOMATO MEDIA", "ZOMATO ORDER", "ZOMATO PRO"]),
        ("chaayos", ["CHAAYOS CAFE", "SUNSHINE TEAHOUSE CHAAYOS"]),
        ("haldiram", ["HALDIRAMS SNACKS", "HALDIRAM RESTAURANT"]),
        ("barbeque nation", ["BARBEQUE NATION HOSPITALITY", "BBQ NATION"]),
        ("dominos", ["JUBILANT FOODWORKS DOMINOS", "DOMINOS PIZZA"]),
        ("starbucks", ["TATA STARBUCKS", "STARBUCKS COFFEE"]),
        ("saravana bhavan", ["HOTEL SARAVANA BHAVAN", "SARAVANA BHAVAN"]),
        ("behrouz biryani", ["REBEL FOODS BEHROUZ", "BEHROUZ BIRYANI"]),
        ("wow momo", ["WOW MOMO FOODS", "WOW CHINA MOMO"]),
        ("third wave coffee", ["THIRD WAVE COFFEE ROASTERS", "3RD WAVE CAFE"]),
        ("bikanervala", ["BIKANERVALA FOODS", "BIKANERVALA SWEETS"]),
    ],
    "Groceries": [
        ("zepto", ["KIRANAKART ZEPTO", "ZEPTO EXPRESS", "ZEPTO GROCERY"]),
        ("blinkit", ["GROFERS BLINKIT", "BLINKIT EXPRESS", "BLINKIT GROCERY"]),
        ("instamart", ["SWIGGY INSTAMART", "INSTAMART GROCERY"]),
        ("bigbasket", ["SUPERMARKET GROCERY BIGBASKET", "BB DAILY", "BIGBASKET"]),
        ("dmart", ["AVENUE SUPERMARTS DMART", "DMART READY"]),
        ("jiomart", ["RELIANCE JIOMART", "JIOMART GROCERY"]),
        ("natures basket", ["GODREJ NATURES BASKET", "NATURES BASKET"]),
        ("more supermarket", ["MORE RETAIL", "MORE MEGASTORE"]),
        ("spencers", ["SPENCERS RETAIL", "SPENCERS HYPER"]),
        ("star bazaar", ["TRENT HYPERMARKET STAR", "STAR BAZAAR"]),
        ("licious", ["DELIGHTFUL GOURMET LICIOUS", "LICIOUS FRESH"]),
        ("country delight", ["COUNTRY DELIGHT MILK", "COUNTRY DELIGHT DAIRY"]),
    ],
    "Transport": [
        ("uber", ["UBER INDIA SYSTEMS", "UBER AUTO", "UBER MOTO"]),
        ("ola", ["ANI TECHNOLOGIES OLA", "OLA CABS", "OLA ELECTRIC"]),
        ("rapido", ["ROPPEN TRANSPORTATION RAPIDO", "RAPIDO BIKE", "RAPIDO AUTO"]),
        ("namma yatri", ["JUSPAY NAMMA YATRI", "NAMMA YATRI AUTO"]),
        ("dmrc", ["DELHI METRO RAIL", "DMRC SMART CARD"]),
        ("bmrcl", ["BANGALORE METRO BMRCL", "NAMMA METRO"]),
        ("indianoil", ["INDIANOIL PETROL", "IOCL FUEL STATION"]),
        ("hpcl", ["HINDUSTAN PETROLEUM HPCL", "HP PAY FUEL"]),
        ("bpcl", ["BHARAT PETROLEUM BPCL", "SMARTFLEET BPCL"]),
        ("fastag", ["NHAI FASTAG TOLL", "FASTAG RECHARGE"]),
        ("blusmart", ["BLUSMART MOBILITY", "BLUSMART EV CAB"]),
        ("parkplus", ["PARVIOM TECH PARKPLUS", "PARKPLUS PARKING"]),
    ],
    "Bills & Utilities": [
        ("airtel", ["BHARTI AIRTEL", "AIRTEL POSTPAID", "AIRTEL BROADBAND"]),
        ("jio", ["RELIANCE JIO INFOCOMM", "JIO FIBER", "JIO PREPAID"]),
        ("bescom", ["BANGALORE ELECTRICITY BESCOM", "BESCOM BILL"]),
        ("tatapower", ["TATA POWER DDL", "TATA POWER MUMBAI"]),
        ("adani electricity", ["ADANI ELECTRICITY MUMBAI", "AEML BILL"]),
        ("mahavitaran", ["MSEDCL MAHAVITARAN", "MAHADISCOM BILL"]),
        ("mahanagar gas", ["MAHANAGAR GAS LTD", "MGL PIPED GAS"]),
        ("indane gas", ["IOCL INDANE LPG", "INDANE GAS BOOKING"]),
        ("act fibernet", ["ATRIA CONVERGENCE ACT", "ACT FIBERNET"]),
        ("vi postpaid", ["VODAFONE IDEA VI", "VI TELECOM BILL"]),
        ("bwssb", ["BANGALORE WATER BWSSB", "BWSSB WATER BILL"]),
        ("hathway", ["HATHWAY CABLE BROADBAND", "HATHWAY INTERNET"]),
    ],
    "Entertainment": [
        ("netflix", ["NETFLIX ENTERTAINMENT", "NETFLIX INDIA"]),
        ("spotify", ["SPOTIFY INDIA", "SPOTIFY PREMIUM"]),
        ("bookmyshow", ["BIGTREE BOOKMYSHOW", "BOOKMYSHOW TICKETS"]),
        ("pvr inox", ["PVR INOX CINEMAS", "PVR MULTIPLEX"]),
        ("hotstar", ["NOVI DIGITAL HOTSTAR", "DISNEY HOTSTAR"]),
        ("youtube", ["GOOGLE YOUTUBE PREMIUM", "YOUTUBE MUSIC"]),
        ("sonyliv", ["CULVER MAX SONYLIV", "SONYLIV SUBSCRIPTION"]),
        ("zee5", ["ZEE ENTERTAINMENT ZEE5", "ZEE5 PREMIUM"]),
        ("jiocinema", ["VIACOM18 JIOCINEMA", "JIOCINEMA PREMIUM"]),
        ("cinepolis", ["CINEPOLIS INDIA", "CINEPOLIS MULTIPLEX"]),
        ("steam", ["VALVE STEAM GAMES", "STEAM STORE"]),
        ("playstation", ["SONY PLAYSTATION NETWORK", "PSN STORE"]),
    ],
    "Shopping": [
        ("myntra", ["MYNTRA DESIGNS", "MYNTRA FASHION"]),
        ("ajio", ["RELIANCE AJIO", "AJIO LUXE"]),
        ("nykaa", ["FSN ECOMMERCE NYKAA", "NYKAA FASHION"]),
        ("meesho", ["FASHNEAR MEESHO", "MEESHO ONLINE"]),
        ("croma", ["INFINITI RETAIL CROMA", "CROMA ELECTRONICS"]),
        ("reliance digital", ["RELIANCE DIGITAL", "RESQ DIGITAL"]),
        ("decathlon", ["DECATHLON SPORTS INDIA", "DECATHLON STORE"]),
        ("zara", ["INDITEX TRENT ZARA", "ZARA FASHION"]),
        ("uniqlo", ["FAST RETAILING UNIQLO", "UNIQLO INDIA"]),
        ("lenskart", ["VALYOO LENSKART", "LENSKART SOLUTIONS"]),
        ("pepperfry", ["TRENDSUTRA PEPPERFRY", "PEPPERFRY FURNITURE"]),
        ("ikea", ["IKEA INDIA", "IKEA HOME FURNISHING"]),
    ],
    "Health": [
        ("apollo pharmacy", ["APOLLO HOSPITALS PHARMACY", "APOLLO 247"]),
        ("pharmeasy", ["API HOLDINGS PHARMEASY", "PHARMEASY MEDS"]),
        ("1mg", ["TATA 1MG HEALTHCARE", "1MG LABS"]),
        ("netmeds", ["DADHA PHARMA NETMEDS", "NETMEDS ORDER"]),
        ("practo", ["PRACTO TECHNOLOGIES", "PRACTO CONSULT"]),
        ("medplus", ["MEDPLUS HEALTH SERVICES", "MEDPLUS PHARMACY"]),
        ("thyrocare", ["THYROCARE TECHNOLOGIES", "THYROCARE LABS"]),
        ("lal pathlabs", ["DR LAL PATHLABS", "LAL PATH DIAGNOSTICS"]),
        ("manipal hospital", ["MANIPAL HEALTH ENTERPRISES", "MANIPAL CLINIC"]),
        ("fortis", ["FORTIS HEALTHCARE", "FORTIS HOSPITAL"]),
        ("cultfit", ["CUREFIT HEALTH", "CULTFIT WELLNESS"]),
        ("max healthcare", ["MAX SUPER SPECIALTY", "MAX LABS"]),
    ],
    "Travel": [
        ("irctc", ["IRCTC RAILWAYS", "IRCTC ETICKETING"]),
        ("indigo", ["INTERGLOBE AVIATION INDIGO", "INDIGO AIRLINES"]),
        ("air india", ["AIR INDIA LIMITED", "AIR INDIA EXPRESS"]),
        ("vistara", ["TATA SIA VISTARA", "VISTARA AIRLINES"]),
        ("makemytrip", ["MAKEMYTRIP INDIA", "MMT FLIGHTS HOTELS"]),
        ("goibibo", ["IBIBO GROUP GOIBIBO", "GOIBIBO BOOKING"]),
        ("cleartrip", ["CLEARTRIP TRAVEL", "CLEARTRIP HOTELS"]),
        ("redbus", ["IBIBO REDBUS", "REDBUS TICKETS"]),
        ("oyo", ["ORAVEL STAYS OYO", "OYO ROOMS"]),
        ("treebo", ["TREEBO HOTELS", "TREEBO TREND"]),
        ("akasa air", ["SNV AVIATION AKASA", "AKASA AIR"]),
        ("yatra", ["YATRA ONLINE", "YATRA TRAVEL"]),
    ],
    "Education": [
        ("coursera", ["COURSERA INC", "COURSERA COURSE"]),
        ("udemy", ["UDEMY ONLINE COURSES", "UDEMY INDIA"]),
        ("upgrad", ["UPGRAD EDUCATION", "UPGRAD TECH"]),
        ("unacademy", ["SORTING HAT UNACADEMY", "UNACADEMY PLUS"]),
        ("byjus", ["THINK AND LEARN BYJUS", "BYJUS CLASSES"]),
        ("crossword", ["CROSSWORD BOOKSTORES", "CROSSWORD BOOKS"]),
        ("sapna book house", ["SAPNA BOOK HOUSE", "SAPNA BOOKS"]),
        ("vedantu", ["VEDANTU INNOVATIONS", "VEDANTU TUITION"]),
        ("scaler", ["INTERVIEWBIT SCALER", "SCALER ACADEMY"]),
        ("physicswallah", ["PW PHYSICSWALLAH", "PW SKILLS"]),
        ("kindle", ["KINDLE EBOOKS", "KINDLE UNLIMITED"]),
        ("british council", ["BRITISH COUNCIL EXAM", "IELTS REGISTRATION"]),
    ],
    "Rent": [
        ("nobroker", ["NOBROKER TECHNOLOGIES", "NOBROKER RENT"]),
        ("stanza living", ["STANZA LIVING PG", "DTwelve SPACES STANZA"]),
        ("zolo stays", ["ZOLOSTAYS PROPERTY", "ZOLO PG RENT"]),
        ("nestaway", ["NESTAWAY TECHNOLOGIES", "NESTAWAY RENT"]),
        ("cred rentpay", ["CRED RENTPAY", "DREAMPLUG RENT"]),
        ("mygate", ["VIVISH TECH MYGATE", "MYGATE SOCIETY"]),
        ("adda", ["3FIVE8 TECH ADDA", "ADDA MAINTENANCE"]),
        ("magicbricks", ["MAGICBRICKS RENT", "TBSL MAGICBRICKS"]),
        ("colive", ["COLIVE PROPERTY", "COLIVE RENT"]),
        ("yourspace", ["YOURSPACE HOSTEL", "YOURSPACE PG"]),
        ("commonfloor", ["COMMONFLOOR SOCIETY", "CF MAINTENANCE"]),
        ("housr", ["HOUSR TECHNOLOGIES", "HOUSR COLIVING"]),
    ],
    "Investments": [
        ("zerodha", ["ZERODHA BROKING", "ZERODHA COIN SIP"]),
        ("groww", ["NEXTBILLION TECH GROWW", "GROWW MUTUAL FUND"]),
        ("kuvera", ["AREVUK ADVISORY KUVERA", "KUVERA SIP"]),
        ("upstox", ["RKSV SECURITIES UPSTOX", "UPSTOX TRADING"]),
        ("angel one", ["ANGEL ONE BROKING", "ANGEL BROKING"]),
        ("smallcase", ["SMALLCASE TECHNOLOGIES", "SMALLCASE INVEST"]),
        ("indmoney", ["INDWEALTH TECH INDMONEY", "INDMONEY SIP"]),
        ("et money", ["TIMES INTERNET ETMONEY", "ETMONEY NPS"]),
        ("icici direct", ["ICICI SECURITIES", "ICICIDIRECT"]),
        ("hdfc sec", ["HDFC SECURITIES", "HDFC SKY"]),
        ("coin by zerodha", ["ZERODHA AMC", "COIN SIP"]),
        ("paytm money", ["PAYTM MONEY LTD", "PAYTM MONEY SIP"]),
    ],
    "Income": [
        ("tcs payroll", ["TATA CONSULTANCY SALARY", "TCS PAYROLL CREDIT"]),
        ("infosys payroll", ["INFOSYS LTD SALARY", "INFOSYS PAYROLL"]),
        ("wipro payroll", ["WIPRO TECHNOLOGIES SALARY", "WIPRO PAYROLL"]),
        ("accenture payroll", ["ACCENTURE SOLUTIONS SALARY", "ACCENTURE PAY"]),
        ("razorpay payout", ["RAZORPAYX PAYOUT", "CLIENT PAYOUT RAZORPAY"]),
        ("cashfree payout", ["CASHFREE PAYMENTS", "FREELANCE PAYOUT"]),
        ("stripe payout", ["STRIPE INDIA PAYOUT", "STRIPE SETTLEMENT"]),
        ("upwork", ["UPWORK ESCROW", "UPWORK REMITTANCE"]),
        ("deel", ["DEEL INC PAYROLL", "DEEL CONTRACTOR PAY"]),
        ("hdfc interest", ["HDFC BANK INT CREDIT", "SAVINGS INTEREST"]),
        ("sbi dividend", ["SBI MUTUAL DIVIDEND", "EQUITY DIVIDEND CR"]),
        ("tax refund", ["INCOME TAX REFUND", "CBDT CPC REFUND"]),
    ],
    "Transfers": [
        ("neft self", ["NEFT SELF TRANSFER", "NEFT OWN ACCOUNT"]),
        ("imps family", ["IMPS FAMILY TRANSFER", "IMPS P2A HOME"]),
        ("rtgs transfer", ["RTGS FUND TRANSFER", "RTGS INTERBANK"]),
        ("upi p2p", ["UPI P2P TRANSFER", "UPI FAMILY SEND"]),
        ("splitwise", ["SPLITWISE SETTLEMENT", "SPLITWISE PAY"]),
        ("slice pay", ["GARAGEPRENEURS SLICE", "SLICE REPAYMENT"]),
        ("simpl pay", ["ONE SIGMA SIMPL", "SIMPL PAY LATER"]),
        ("lazypay", ["PAYU LAZYPAY", "LAZYPAY SETTLEMENT"]),
        ("cred cardpay", ["CRED CC BILLPAY", "CRED CARD SETTLEMENT"]),
        ("cheq pay", ["CHEQ TECHNOLOGIES", "CHEQ CC PAYMENT"]),
        ("paytm wallet", ["PAYTM WALLET LOAD", "ONE97 WALLET TOPUP"]),
        ("phonepe wallet", ["PHONEPE WALLET", "PHONEPE P2P"]),
    ],
    "Others": [
        ("local kirana", ["SHRI GANESH STORE", "BALAJI TRADERS"]),
        ("xerox center", ["SHARMA XEROX PRINT", "QUICK PRINT SHOP"]),
        ("laundry mart", ["UCLEAN LAUNDRY", "TUMBLEDDRY SERVICES"]),
        ("urban company", ["URBANCLAP TECHNOLOGIES", "URBAN COMPANY"]),
        ("tailor shop", ["MODERN TAILORS", "RAYMOND TAILORING"]),
        ("petrol misc", ["HIGHWAY SERVICE STN", "LOCAL AUTO GARAGE"]),
        ("courier desk", ["DTDC COURIER", "BLUEDART EXPRESS"]),
        ("india post", ["DEPARTMENT OF POSTS", "SPEED POST INDIA"]),
        ("notary public", ["LEGAL NOTARY STAMP", "AFFIDAVIT CENTER"]),
        ("donation trust", ["AKSHAYA PATRA", "CRY INDIA DONATION"]),
        ("parking booth", ["MALL PARKING FEE", "AIRPORT PARKING"]),
        ("atm cash", ["ATM CASH WITHDRAWAL", "NFS ATM WDL"]),
    ],
}

_SUFFIXES = [
    "BLR",
    "MUMBAI",
    "DELHI",
    "HYDERABAD",
    "PUNE",
    "CHENNAI",
    "ONLINE",
    "STORE",
    "EXPRESS",
    "CORP",
    "BRANCH",
    "IN",
]
_UPI_HANDLES = ["okicici", "ybl", "paytm", "axl", "ibl", "okaxis"]


def _inject_typo(s: str, rng: np.random.Generator) -> str:
    if len(s) < 5:
        return s
    idx = int(rng.integers(1, len(s) - 1))
    op = int(rng.integers(0, 3))
    if op == 0:
        return s[:idx] + s[idx + 1 :]  # drop char
    if op == 1:
        return s[:idx] + s[idx] + s[idx:]  # duplicate char
    return s[:idx] + s[idx + 1] + s[idx] + s[idx + 2 :]  # swap


def generate_diverse_simulator(
    n_rows: int = 35_000,
    seed: int = 42,
    label_noise_rate: float = 0.0,
    typo_rate: float = 0.15,
) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    all_categories = sorted(SIMULATOR_MERCHANTS.keys())
    rows_per_cat = n_rows // len(all_categories)
    start_dt = datetime(2024, 1, 1, tzinfo=UTC)
    records: list[dict[str, Any]] = []

    for cat in all_categories:
        merchants = SIMULATOR_MERCHANTS[cat]
        for i in range(rows_per_cat):
            m_norm, aliases = merchants[i % len(merchants)]
            alias = aliases[int(rng.integers(0, len(aliases)))]
            if rng.random() < typo_rate:
                alias = _inject_typo(alias, rng)
            suffix = _SUFFIXES[int(rng.integers(0, len(_SUFFIXES)))]
            handle = _UPI_HANDLES[int(rng.integers(0, len(_UPI_HANDLES)))]
            ref = int(rng.integers(100_000_000, 999_999_999))
            fmt = int(rng.integers(0, 5))
            if fmt == 0:
                desc = f"UPI/{ref}/{alias} {suffix}/{handle}"
            elif fmt == 1:
                desc = f"POS/4321XXXXXX{ref % 10000:04d}/{alias}/{suffix}"
            elif fmt == 2:
                desc = f"IMPS/P2A/{ref}/{alias} {suffix}"
            elif fmt == 3:
                desc = f"NEFT/{ref}/{alias} {suffix}"
            else:
                desc = f"ACH/DR/{alias}/{suffix}"

            is_noisy = False
            final_cat = cat
            if label_noise_rate > 0.0 and rng.random() < label_noise_rate:
                other_cats = [c for c in all_categories if c != cat]
                final_cat = other_cats[int(rng.integers(0, len(other_cats)))]
                is_noisy = True

            records.append(
                {
                    "description": desc,
                    "merchant_norm": m_norm,
                    "amount_minor": int(rng.integers(5000, 500_000)),
                    "category": final_cat,
                    "occurred_at": start_dt + timedelta(minutes=len(records) * 3),
                    "source_dataset": "lumen_simulator",
                    "is_anomaly": False,
                    "is_label_noisy": is_noisy,
                    "raw_category": cat,
                    "country": "IN",
                    "is_india_like": True,
                    "text_only": False,
                }
            )
    df = pd.DataFrame(records)
    # Shuffle so all 14 categories are evenly distributed across time (train/val/test)
    df = df.sample(frac=1.0, random_state=seed).reset_index(drop=True)
    df["occurred_at"] = [start_dt + timedelta(minutes=i * 3) for i in range(len(df))]
    return df


def apply_mapping_conventions(df: pd.DataFrame, mapping_cfg: dict[str, Any]) -> pd.DataFrame:
    """Apply documented merchant_conventions from mapping.yaml consistently."""
    df = df.copy()
    conventions: dict[str, str] = mapping_cfg.get("merchant_conventions", {})
    norm_col = df["description"].astype(str).map(normalize_text)
    for keyword, target_cat in conventions.items():
        mask = norm_col.str.contains(rf"\b{keyword}\b", regex=True, na=False)
        df.loc[mask, "category"] = target_cat
    return df


def main(argv: list[str] | None = None) -> None:
    guard = standard_guard("categorizer_prepare_data", argv, __doc__ or "")
    mapping_cfg = yaml.safe_load(Path("ml/config/mapping.yaml").read_text(encoding="utf-8"))
    out_dir = Path("ml/data/processed")

    train_orig = pd.read_parquet(out_dir / "train.parquet")
    val_orig = pd.read_parquet(out_dir / "val.parquet")
    test_orig = pd.read_parquet(out_dir / "test.parquet")

    non_sim_train = train_orig[train_orig["source_dataset"] != "lumen_simulator"].copy()
    non_sim_val = val_orig[val_orig["source_dataset"] != "lumen_simulator"].copy()
    non_sim_test = test_orig[test_orig["source_dataset"] != "lumen_simulator"].copy()

    for df in (non_sim_train, non_sim_val, non_sim_test):
        mask = (df["source_dataset"] == "expense_tracker_002") & (
            df["raw_category"] == "Food & Drink"
        )
        df.loc[mask, "category"] = "Food & Dining"

    # Generate 35k diverse simulator rows (train has 3% noise; val/test clean)
    sim_full = generate_diverse_simulator(
        n_rows=35_000, seed=42, label_noise_rate=0.0, typo_rate=0.15
    )
    all_merchants = sorted(sim_full["merchant_norm"].unique())
    rng = np.random.default_rng(42)
    n_holdout = max(45, int(0.30 * len(all_merchants)))  # >= 30% (>= 40)
    heldout_merchants = set(rng.choice(all_merchants, size=n_holdout, replace=False).tolist())

    heldout_df = (
        sim_full[sim_full["merchant_norm"].isin(heldout_merchants)].copy().reset_index(drop=True)
    )
    sim_in = (
        sim_full[~sim_full["merchant_norm"].isin(heldout_merchants)]
        .sort_values("occurred_at")
        .reset_index(drop=True)
    )

    n_in = len(sim_in)
    i1, i2 = int(0.70 * n_in), int(0.85 * n_in)
    sim_train = sim_in.iloc[:i1].copy()
    sim_val = sim_in.iloc[i1:i2].copy()
    sim_test = sim_in.iloc[i2:].copy()

    # Inject 3% label noise in train simulator ONLY
    all_cats = sorted(SIMULATOR_MERCHANTS.keys())
    noise_mask = rng.random(len(sim_train)) < 0.03
    for idx in np.where(noise_mask)[0]:
        cur = sim_train.iloc[idx]["category"]
        others = [c for c in all_cats if c != cur]
        sim_train.iat[idx, sim_train.columns.get_loc("category")] = others[
            int(rng.integers(0, len(others)))
        ]
        sim_train.iat[idx, sim_train.columns.get_loc("is_label_noisy")] = True

    train_df = apply_mapping_conventions(
        pd.concat([non_sim_train, sim_train], ignore_index=True), mapping_cfg
    )
    val_df = apply_mapping_conventions(
        pd.concat([non_sim_val, sim_val], ignore_index=True), mapping_cfg
    )
    test_df = apply_mapping_conventions(
        pd.concat([non_sim_test, sim_test], ignore_index=True), mapping_cfg
    )
    heldout_df = apply_mapping_conventions(heldout_df, mapping_cfg)

    train_df.to_parquet(out_dir / "train_rebalanced.parquet", index=False)
    val_df.to_parquet(out_dir / "val_rebalanced.parquet", index=False)
    test_df.to_parquet(out_dir / "test_rebalanced.parquet", index=False)
    heldout_df.to_parquet(out_dir / "test_merchant_heldout.parquet", index=False)

    # Sealed clean final_test.parquet (seed=999, 0% noise, 10k simulator + non_sim_test)
    # Sealed test set is committed: write to scratch, promote only with --promote
    frozen_dir = guard.scratch_dir("ml/data/frozen")
    frozen_dir.mkdir(parents=True, exist_ok=True)
    clean_sim = generate_diverse_simulator(
        n_rows=10_500, seed=999, label_noise_rate=0.0, typo_rate=0.15
    )
    clean_sim = clean_sim[~clean_sim["merchant_norm"].isin(heldout_merchants)].reset_index(
        drop=True
    )
    final_test_df = apply_mapping_conventions(
        pd.concat([non_sim_test, clean_sim], ignore_index=True), mapping_cfg
    )
    final_test_path = frozen_dir / "final_test.parquet"
    final_test_df.to_parquet(final_test_path, index=False)
    sha256 = hashlib.sha256(final_test_path.read_bytes()).hexdigest()
    (frozen_dir / "final_test.sha256").write_text(
        f"{sha256}  final_test.parquet\n"
        "# Updated: 0% simulator label noise + mapping.yaml label conventions + 168-merchant diverse simulator\n",
        encoding="utf-8",
    )

    print(
        f"Total simulator merchants: {len(all_merchants)} | Held-out merchants: {len(heldout_merchants)} ({100*len(heldout_merchants)/len(all_merchants):.1f}%)"
    )
    for name, df in [
        ("train", train_df),
        ("val", val_df),
        ("final_test", final_test_df),
        ("merchant_heldout", heldout_df),
    ]:
        u_cnt = df["description"].astype(str).map(normalize_text).nunique()
        print(f"  {name}: rows={len(df)}, unique_norm_texts={u_cnt}")
    sim_u = sim_full["description"].astype(str).map(normalize_text).nunique()
    print(f"  simulator unique_norm_texts={sim_u} (target >= 3000)")
    print(f"Updated sealed final_test.sha256={sha256[:16]}...")
    guard.finalize()


if __name__ == "__main__":
    main()
