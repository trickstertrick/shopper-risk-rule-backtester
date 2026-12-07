"""Deterministic domain-realistic BNPL transaction simulator with planted fraud typologies."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd

from shopper_risk_backtester.config import SEED, BNPLEconomics, SplitConfig

SCHEMA_COLUMNS: tuple[str, ...] = (
    "tx_id",
    "shopper_id",
    "merchant_id",
    "event_ts",
    "order_amount_usd",
    "installment_plan",
    "merchant_category",
    "card_type",
    "device_id",
    "ip_subnet",
    "billing_zip",
    "shipping_zip",
    "shipping_billing_dist_km",
    "email_domain",
    "account_age_days",
    "avs_match",
    "cvv_match",
    "is_fraud",
    "first_payment_default",
    "chargeback_amount_usd",
    "fraud_typology",
)

MERCHANT_CATEGORIES: tuple[str, ...] = (
    "apparel",
    "beauty",
    "home_goods",
    "electronics",
    "digital_goods",
    "footwear",
    "sporting_goods",
    "luxury_accessories",
    "pets_and_kids",
)

CATEGORY_WEIGHTS: np.ndarray = np.array(
    [0.24, 0.14, 0.16, 0.11, 0.06, 0.10, 0.08, 0.05, 0.06], dtype=float
)

CATEGORY_TICKET_MULT: dict[str, float] = {
    "apparel": 0.95,
    "beauty": 0.72,
    "home_goods": 1.35,
    "electronics": 1.65,
    "digital_goods": 1.15,
    "footwear": 1.00,
    "sporting_goods": 1.20,
    "luxury_accessories": 1.85,
    "pets_and_kids": 0.78,
}

EMAIL_DOMAINS: tuple[str, ...] = (
    "gmail.com",
    "icloud.com",
    "yahoo.com",
    "outlook.com",
    "hotmail.com",
    "proton.me",
    "fastmail.com",
)
EMAIL_WEIGHTS: np.ndarray = np.array([0.48, 0.18, 0.13, 0.11, 0.05, 0.03, 0.02], dtype=float)
FRAUD_EMAIL_DOMAINS: tuple[str, ...] = (
    "gmail.com",
    "outlook.com",
    "proton.me",
    "tempmail-zone.net",
    "quickinbox.io",
)

INSTALLMENT_PLANS: tuple[str, ...] = ("pay_in_4", "pay_in_2", "pay_monthly")
INSTALLMENT_WEIGHTS: np.ndarray = np.array([0.88, 0.08, 0.04], dtype=float)

# Realistic daytime-weighted hour distribution (0..23)
HOUR_WEIGHTS: np.ndarray = np.array(
    [
        0.015, 0.010, 0.008, 0.007, 0.008, 0.012,
        0.020, 0.032, 0.045, 0.055, 0.065, 0.070,
        0.072, 0.068, 0.064, 0.062, 0.064, 0.068,
        0.070, 0.065, 0.052, 0.035, 0.022, 0.011,
    ],
    dtype=float,
)
HOUR_WEIGHTS = HOUR_WEIGHTS / HOUR_WEIGHTS.sum()


def _make_zip_pool(rng: np.random.Generator, n: int = 250) -> np.ndarray:
    prefixes = rng.integers(10001, 99500, size=n)
    return np.array([f"{z:05d}" for z in prefixes], dtype=object)


def _make_subnet(rng: np.random.Generator) -> str:
    a = int(rng.choice([24, 45, 64, 71, 73, 98, 104, 172, 198, 207]))
    b = int(rng.integers(10, 240))
    c = int(rng.integers(1, 250))
    return f"{a}.{b}.{c}.0/24"


def _make_timestamp(start_dt: datetime, day_offset: float, hour: int | None, rng: np.random.Generator) -> datetime:
    day_int = int(day_offset)
    if hour is None:
        h = int(rng.choice(24, p=HOUR_WEIGHTS))
    else:
        h = int(hour) % 24
    minute = int(rng.integers(0, 60))
    second = int(rng.integers(0, 60))
    return start_dt + timedelta(days=day_int, hours=h, minutes=minute, seconds=second)


def _build_row(
    *,
    shopper_id: str,
    merchant_id: str,
    event_dt: datetime,
    order_amount_usd: float,
    installment_plan: str,
    merchant_category: str,
    card_type: str,
    device_id: str,
    ip_subnet: str,
    billing_zip: str,
    shipping_zip: str,
    shipping_billing_dist_km: float,
    email_domain: str,
    account_age_days: int,
    avs_match: int,
    cvv_match: int,
    is_fraud: int,
    first_payment_default: int,
    fraud_typology: str,
    economics: BNPLEconomics,
) -> dict[str, Any]:
    amt = round(float(max(5.0, order_amount_usd)), 2)
    cb = round(amt * economics.chargeback_loss_ratio, 2) if is_fraud == 1 else 0.0
    return {
        "tx_id": "",
        "shopper_id": shopper_id,
        "merchant_id": merchant_id,
        "event_ts": event_dt.strftime("%Y-%m-%d %H:%M:%S"),
        "order_amount_usd": amt,
        "installment_plan": installment_plan,
        "merchant_category": merchant_category,
        "card_type": card_type,
        "device_id": device_id,
        "ip_subnet": ip_subnet,
        "billing_zip": billing_zip,
        "shipping_zip": shipping_zip,
        "shipping_billing_dist_km": round(float(max(0.0, shipping_billing_dist_km)), 1),
        "email_domain": email_domain,
        "account_age_days": int(max(0, account_age_days)),
        "avs_match": int(avs_match),
        "cvv_match": int(cvv_match),
        "is_fraud": int(is_fraud),
        "first_payment_default": int(first_payment_default),
        "chargeback_amount_usd": cb,
        "fraud_typology": fraud_typology,
    }


def generate_bnpl_transactions(
    split: SplitConfig | None = None,
    economics: BNPLEconomics | None = None,
    seed: int = SEED,
) -> pd.DataFrame:
    """Generate a deterministic, domain-realistic BNPL transaction dataset (~32,000 rows over 75 days)."""
    split = split or SplitConfig()
    economics = economics or BNPLEconomics()
    rng = np.random.default_rng(seed)
    start_dt = datetime.strptime(split.start_date, "%Y-%m-%d")
    total_days = split.total_days

    zip_pool = _make_zip_pool(rng, n=300)
    merchant_ids = [f"MCH_{i:03d}" for i in range(1, 181)]
    merchants_by_cat: dict[str, list[str]] = {cat: [] for cat in MERCHANT_CATEGORIES}
    for idx, mid in enumerate(merchant_ids):
        cat = MERCHANT_CATEGORIES[idx % len(MERCHANT_CATEGORIES)]
        merchants_by_cat[cat].append(mid)

    def pick_merchant(cat: str) -> str:
        pool = merchants_by_cat[cat]
        return pool[int(rng.integers(0, len(pool)))]

    rows: list[dict[str, Any]] = []
    # Scale pattern counts proportionally if caller requests smaller synthetic dataset in unit tests
    scale = split.n_transactions / 32_000.0
    n_count = lambda base: max(1, int(round(base * scale)))

    # ------------------------------------------------------------------
    # 1. PLANTED FRAUD TYPOLOGIES
    # ------------------------------------------------------------------
    fraud_shopper_seq = 1
    fraud_device_seq = 1

    # 1a. Card-Testing Bursts (triggers R01 on attempts 4+)
    for _ in range(n_count(58)):
        shopper_id = f"SHP_FCT_{fraud_shopper_seq:05d}"
        device_id = f"DEV_FCT_{fraud_device_seq:05d}"
        fraud_shopper_seq += 1
        fraud_device_seq += 1

        day_idx = int(rng.integers(1, total_days - 1))
        base_dt = _make_timestamp(start_dt, day_idx, None, rng)
        bzip = str(rng.choice(zip_pool))
        subnet = _make_subnet(rng)
        email = str(rng.choice(FRAUD_EMAIL_DOMAINS))
        acct_age = int(rng.integers(0, 25))
        card = str(rng.choice(["debit", "credit", "prepaid"], p=[0.45, 0.35, 0.20]))
        burst_len = int(rng.integers(5, 8))  # 5 to 7 rapid small attempts -> 2 to 4 caught by R01
        cats = list(rng.choice(["apparel", "beauty", "digital_goods", "footwear", "pets_and_kids"], size=burst_len))
        chosen_merchants = [pick_merchant(c) for c in cats]
        # Ensure at least 3 distinct merchants in the burst
        if len(set(chosen_merchants)) < 3:
            chosen_merchants[1] = pick_merchant("beauty")
            chosen_merchants[2] = pick_merchant("digital_goods")

        elapsed_sec = 0
        for step in range(burst_len):
            if step > 0:
                elapsed_sec += int(rng.integers(90, 420))
            ev_dt = base_dt + timedelta(seconds=elapsed_sec)
            amt = float(rng.uniform(18.0, 34.5))
            rows.append(
                _build_row(
                    shopper_id=shopper_id,
                    merchant_id=chosen_merchants[step],
                    event_dt=ev_dt,
                    order_amount_usd=amt,
                    installment_plan="pay_in_4",
                    merchant_category=cats[step],
                    card_type=card,
                    device_id=device_id,
                    ip_subnet=subnet,
                    billing_zip=bzip,
                    shipping_zip=bzip,
                    shipping_billing_dist_km=0.0,
                    email_domain=email,
                    account_age_days=acct_age,
                    avs_match=int(rng.choice([0, 1], p=[0.4, 0.6])),
                    cvv_match=int(rng.choice([0, 1], p=[0.35, 0.65])),
                    is_fraud=1,
                    first_payment_default=int(rng.random() < 0.20),
                    fraud_typology="card_testing_burst",
                    economics=economics,
                )
            )

    # 1b. FPD Prepaid High-Ticket Electronics/Digital (triggers R02; ~18% overlap R06, ~14% overlap R04)
    for _ in range(n_count(220)):
        shopper_id = f"SHP_FPD_{fraud_shopper_seq:05d}"
        device_id = f"DEV_FPD_{fraud_device_seq:05d}"
        fraud_shopper_seq += 1
        fraud_device_seq += 1

        day_idx = int(rng.integers(0, total_days))
        late_night = rng.random() < 0.18
        hour = int(rng.choice([23, 0, 1, 2, 3, 4])) if late_night else None
        ev_dt = _make_timestamp(start_dt, day_idx, hour, rng)
        cat = str(rng.choice(["electronics", "digital_goods", "luxury_accessories"], p=[0.55, 0.28, 0.17]))
        amt = float(rng.uniform(265.0, 920.0))
        bzip = str(rng.choice(zip_pool))
        overlap_geo = rng.random() < 0.14
        if overlap_geo:
            szip = str(rng.choice(zip_pool))
            dist = float(rng.uniform(320.0, 1800.0))
            avs = 0
        else:
            szip = bzip
            dist = 0.0
            avs = int(rng.choice([0, 1], p=[0.20, 0.80]))

        rows.append(
            _build_row(
                shopper_id=shopper_id,
                merchant_id=pick_merchant(cat),
                event_dt=ev_dt,
                order_amount_usd=amt,
                installment_plan="pay_in_4",
                merchant_category=cat,
                card_type="prepaid",
                device_id=device_id,
                ip_subnet=_make_subnet(rng),
                billing_zip=bzip,
                shipping_zip=szip,
                shipping_billing_dist_km=dist,
                email_domain=str(rng.choice(FRAUD_EMAIL_DOMAINS)),
                account_age_days=int(rng.integers(0, 13)),
                avs_match=avs,
                cvv_match=int(rng.choice([0, 1], p=[0.15, 0.85])),
                is_fraud=1,
                first_payment_default=1,
                fraud_typology="fpd_prepaid_high_ticket",
                economics=economics,
            )
        )

    # 1c. 24h Velocity Spend Spike (triggers R03 on orders 3 & 4; cumulative spend $1,150-$2,600)
    for _ in range(n_count(62)):
        shopper_id = f"SHP_FVL_{fraud_shopper_seq:05d}"
        device_id = f"DEV_FVL_{fraud_device_seq:05d}"
        fraud_shopper_seq += 1
        fraud_device_seq += 1

        day_idx = int(rng.integers(1, total_days - 1))
        base_dt = _make_timestamp(start_dt, day_idx, int(rng.integers(8, 22)), rng)
        bzip = str(rng.choice(zip_pool))
        subnet = _make_subnet(rng)
        email = str(rng.choice(FRAUD_EMAIL_DOMAINS))
        acct_age = int(rng.integers(15, 95))
        card = str(rng.choice(["debit", "credit"], p=[0.60, 0.40]))
        chain_len = int(rng.integers(3, 5))  # 3 or 4 orders within 14 hours
        elapsed_sec = 0
        for step in range(chain_len):
            if step > 0:
                elapsed_sec += int(rng.integers(1800, 14400))
            ev_dt = base_dt + timedelta(seconds=elapsed_sec)
            if ev_dt >= start_dt + timedelta(days=total_days):
                break
            cat = str(rng.choice(["electronics", "apparel", "footwear", "home_goods", "sporting_goods"]))
            amt = float(rng.uniform(380.0, 680.0))
            rows.append(
                _build_row(
                    shopper_id=shopper_id,
                    merchant_id=pick_merchant(cat),
                    event_dt=ev_dt,
                    order_amount_usd=amt,
                    installment_plan="pay_in_4",
                    merchant_category=cat,
                    card_type=card,
                    device_id=device_id,
                    ip_subnet=subnet,
                    billing_zip=bzip,
                    shipping_zip=bzip,
                    shipping_billing_dist_km=0.0,
                    email_domain=email,
                    account_age_days=acct_age,
                    avs_match=1,
                    cvv_match=1,
                    is_fraud=1,
                    first_payment_default=int(rng.random() < 0.78),
                    fraud_typology="velocity_spend_spike",
                    economics=economics,
                )
            )

    # 1d. Young Account Geo / AVS Mismatch (triggers R04)
    for _ in range(n_count(185)):
        shopper_id = f"SHP_FGO_{fraud_shopper_seq:05d}"
        device_id = f"DEV_FGO_{fraud_device_seq:05d}"
        fraud_shopper_seq += 1
        fraud_device_seq += 1

        day_idx = int(rng.integers(0, total_days))
        late_night = rng.random() < 0.16
        hour = int(rng.choice([23, 0, 1, 2, 3, 4])) if late_night else None
        ev_dt = _make_timestamp(start_dt, day_idx, hour, rng)
        cat = str(rng.choice(["electronics", "apparel", "footwear", "luxury_accessories", "home_goods"]))
        bzip = str(rng.choice(zip_pool))
        szip = str(rng.choice(zip_pool))
        while szip == bzip:
            szip = str(rng.choice(zip_pool))
        dist = float(rng.uniform(300.0, 2400.0))
        amt = float(rng.uniform(195.0, 790.0))
        rows.append(
            _build_row(
                shopper_id=shopper_id,
                merchant_id=pick_merchant(cat),
                event_dt=ev_dt,
                order_amount_usd=amt,
                installment_plan="pay_in_4",
                merchant_category=cat,
                card_type=str(rng.choice(["debit", "credit"], p=[0.55, 0.45])),
                device_id=device_id,
                ip_subnet=_make_subnet(rng),
                billing_zip=bzip,
                shipping_zip=szip,
                shipping_billing_dist_km=dist,
                email_domain=str(rng.choice(FRAUD_EMAIL_DOMAINS)),
                account_age_days=int(rng.integers(0, 19)),
                avs_match=0,
                cvv_match=int(rng.choice([0, 1], p=[0.25, 0.75])),
                is_fraud=1,
                first_payment_default=int(rng.random() < 0.62),
                fraud_typology="geo_avs_mismatch",
                economics=economics,
            )
        )

    # 1e. Shared-Device Multi-Account Fraud Rings (triggers R05 on shoppers #3, #4, #5)
    for _ in range(n_count(46)):
        device_id = f"DEV_FRG_{fraud_device_seq:05d}"
        fraud_device_seq += 1
        subnet = _make_subnet(rng)
        day_idx = int(rng.integers(1, total_days - 5))
        base_dt = _make_timestamp(start_dt, day_idx, None, rng)
        ring_size = int(rng.integers(4, 6))  # 4 or 5 distinct accounts in 4 days -> 2 or 3 caught by R05
        elapsed_sec = 0
        for member in range(ring_size):
            shopper_id = f"SHP_FRG_{fraud_shopper_seq:05d}"
            fraud_shopper_seq += 1
            if member > 0:
                elapsed_sec += int(rng.integers(5400, 72000))
            ev_dt = base_dt + timedelta(seconds=elapsed_sec)
            if ev_dt >= start_dt + timedelta(days=total_days):
                break
            overlap_r02 = rng.random() < 0.16
            if overlap_r02:
                cat = str(rng.choice(["electronics", "digital_goods"]))
                card = "prepaid"
                acct_age = int(rng.integers(0, 10))
            else:
                cat = str(rng.choice(["apparel", "footwear", "sporting_goods", "home_goods", "electronics"]))
                card = str(rng.choice(["debit", "credit"], p=[0.65, 0.35]))
                acct_age = int(rng.integers(15, 65))
            bzip = str(rng.choice(zip_pool))
            amt = float(rng.uniform(240.0, 690.0))
            rows.append(
                _build_row(
                    shopper_id=shopper_id,
                    merchant_id=pick_merchant(cat),
                    event_dt=ev_dt,
                    order_amount_usd=amt,
                    installment_plan="pay_in_4",
                    merchant_category=cat,
                    card_type=card,
                    device_id=device_id,
                    ip_subnet=subnet,
                    billing_zip=bzip,
                    shipping_zip=bzip,
                    shipping_billing_dist_km=0.0,
                    email_domain=str(rng.choice(FRAUD_EMAIL_DOMAINS)),
                    account_age_days=acct_age,
                    avs_match=1,
                    cvv_match=1,
                    is_fraud=1,
                    first_payment_default=int(rng.random() < 0.72),
                    fraud_typology="shared_device_ring",
                    economics=economics,
                )
            )

    # 1f. Opportunistic / Stealth FPD Fraud (mostly evades static rules -> realistic recall ceiling)
    for _ in range(n_count(130)):
        shopper_id = f"SHP_FOP_{fraud_shopper_seq:05d}"
        device_id = f"DEV_FOP_{fraud_device_seq:05d}"
        fraud_shopper_seq += 1
        fraud_device_seq += 1

        day_idx = int(rng.integers(0, total_days))
        ev_dt = _make_timestamp(start_dt, day_idx, int(rng.integers(8, 22)), rng)
        cat = str(rng.choice(["apparel", "home_goods", "footwear", "sporting_goods", "beauty"]))
        bzip = str(rng.choice(zip_pool))
        rows.append(
            _build_row(
                shopper_id=shopper_id,
                merchant_id=pick_merchant(cat),
                event_dt=ev_dt,
                order_amount_usd=float(rng.uniform(135.0, 410.0)),
                installment_plan="pay_in_4",
                merchant_category=cat,
                card_type=str(rng.choice(["debit", "credit"], p=[0.70, 0.30])),
                device_id=device_id,
                ip_subnet=_make_subnet(rng),
                billing_zip=bzip,
                shipping_zip=bzip,
                shipping_billing_dist_km=0.0,
                email_domain=str(rng.choice(EMAIL_DOMAINS, p=EMAIL_WEIGHTS)),
                account_age_days=int(rng.integers(25, 180)),
                avs_match=1,
                cvv_match=1,
                is_fraud=1,
                first_payment_default=int(rng.random() < 0.85),
                fraud_typology="opportunistic_fpd",
                economics=economics,
            )
        )

    # ------------------------------------------------------------------
    # 2. REALISTIC LEGITIMATE LOOKALIKE SPIKES (creates real FP/FD trade-offs)
    # ------------------------------------------------------------------
    lookalike_shopper_seq = 1
    lookalike_device_seq = 1

    # 2a. Legitimate Late-Night High-Ticket Shoppers (exposes over-broad legacy R06 -> RETIRE)
    for _ in range(n_count(760)):
        shopper_id = f"SHP_LLN_{lookalike_shopper_seq:05d}"
        device_id = f"DEV_LLN_{lookalike_device_seq:05d}"
        lookalike_shopper_seq += 1
        lookalike_device_seq += 1

        day_idx = int(rng.integers(0, total_days))
        hour = int(rng.choice([23, 0, 1, 2, 3, 4], p=[0.30, 0.25, 0.16, 0.11, 0.09, 0.09]))
        ev_dt = _make_timestamp(start_dt, day_idx, hour, rng)
        cat = str(rng.choice(["apparel", "home_goods", "beauty", "electronics"], p=[0.35, 0.30, 0.18, 0.17]))
        amt = float(rng.uniform(210.0, 740.0))
        bzip = str(rng.choice(zip_pool))
        rows.append(
            _build_row(
                shopper_id=shopper_id,
                merchant_id=pick_merchant(cat),
                event_dt=ev_dt,
                order_amount_usd=amt,
                installment_plan=str(rng.choice(INSTALLMENT_PLANS, p=INSTALLMENT_WEIGHTS)),
                merchant_category=cat,
                card_type=str(rng.choice(["debit", "credit"], p=[0.68, 0.32])),
                device_id=device_id,
                ip_subnet=_make_subnet(rng),
                billing_zip=bzip,
                shipping_zip=bzip,
                shipping_billing_dist_km=0.0,
                email_domain=str(rng.choice(EMAIL_DOMAINS, p=EMAIL_WEIGHTS)),
                account_age_days=int(rng.integers(45, 420)),
                avs_match=1,
                cvv_match=1,
                is_fraud=0,
                first_payment_default=0,
                fraud_typology="none",
                economics=economics,
            )
        )

    # 2b. Legitimate Weekend Shopping Sprees (3 orders in 10h totaling $760-$1,040 -> makes R03 earn TUNE!)
    for _ in range(n_count(210)):
        shopper_id = f"SHP_LSP_{lookalike_shopper_seq:05d}"
        device_id = f"DEV_LSP_{lookalike_device_seq:05d}"
        lookalike_shopper_seq += 1
        lookalike_device_seq += 1

        day_idx = int(rng.integers(1, total_days - 1))
        base_dt = _make_timestamp(start_dt, day_idx, int(rng.integers(9, 19)), rng)
        bzip = str(rng.choice(zip_pool))
        subnet = _make_subnet(rng)
        email = str(rng.choice(EMAIL_DOMAINS, p=EMAIL_WEIGHTS))
        acct_age = int(rng.integers(60, 480))
        card = str(rng.choice(["debit", "credit"], p=[0.65, 0.35]))

        # 3 orders totaling ~$780-$1,030 so default $750 flags order #3, but tuning to $1,100 clears them!
        o1 = float(rng.uniform(240.0, 320.0))
        o2 = float(rng.uniform(260.0, 340.0))
        o3 = float(rng.uniform(270.0, 355.0))
        elapsed_sec = 0
        for step, amt in enumerate((o1, o2, o3)):
            if step > 0:
                elapsed_sec += int(rng.integers(2400, 12600))
            ev_dt = base_dt + timedelta(seconds=elapsed_sec)
            if ev_dt >= start_dt + timedelta(days=total_days):
                break
            cat = str(rng.choice(["apparel", "home_goods", "beauty", "footwear", "sporting_goods"]))
            rows.append(
                _build_row(
                    shopper_id=shopper_id,
                    merchant_id=pick_merchant(cat),
                    event_dt=ev_dt,
                    order_amount_usd=amt,
                    installment_plan="pay_in_4",
                    merchant_category=cat,
                    card_type=card,
                    device_id=device_id,
                    ip_subnet=subnet,
                    billing_zip=bzip,
                    shipping_zip=bzip,
                    shipping_billing_dist_km=0.0,
                    email_domain=email,
                    account_age_days=acct_age,
                    avs_match=1,
                    cvv_match=1,
                    is_fraud=0,
                    first_payment_default=0,
                    fraud_typology="none",
                    economics=economics,
                )
            )

    # 2c. Legitimate Gift / College Geo-AVS Edge Cases (realistic FP noise for R04)
    for _ in range(n_count(65)):
        shopper_id = f"SHP_LGO_{lookalike_shopper_seq:05d}"
        device_id = f"DEV_LGO_{lookalike_device_seq:05d}"
        lookalike_shopper_seq += 1
        lookalike_device_seq += 1

        day_idx = int(rng.integers(0, total_days))
        ev_dt = _make_timestamp(start_dt, day_idx, int(rng.integers(9, 21)), rng)
        cat = str(rng.choice(["apparel", "beauty", "home_goods", "pets_and_kids", "footwear"]))
        bzip = str(rng.choice(zip_pool))
        szip = str(rng.choice(zip_pool))
        while szip == bzip:
            szip = str(rng.choice(zip_pool))
        rows.append(
            _build_row(
                shopper_id=shopper_id,
                merchant_id=pick_merchant(cat),
                event_dt=ev_dt,
                order_amount_usd=float(rng.uniform(125.0, 290.0)),
                installment_plan="pay_in_4",
                merchant_category=cat,
                card_type=str(rng.choice(["debit", "credit"], p=[0.65, 0.35])),
                device_id=device_id,
                ip_subnet=_make_subnet(rng),
                billing_zip=bzip,
                shipping_zip=szip,
                shipping_billing_dist_km=float(rng.uniform(130.0, 480.0)),
                email_domain=str(rng.choice(EMAIL_DOMAINS, p=EMAIL_WEIGHTS)),
                account_age_days=int(rng.integers(2, 20)),
                avs_match=0,
                cvv_match=1,
                is_fraud=0,
                first_payment_default=0,
                fraud_typology="none",
                economics=economics,
            )
        )

    # 2d. Legitimate Family Shared Devices (realistic FP noise for R05)
    for _ in range(n_count(22)):
        device_id = f"DEV_LFAM_{lookalike_device_seq:05d}"
        lookalike_device_seq += 1
        subnet = _make_subnet(rng)
        bzip = str(rng.choice(zip_pool))
        day_idx = int(rng.integers(1, total_days - 5))
        base_dt = _make_timestamp(start_dt, day_idx, int(rng.integers(10, 20)), rng)
        elapsed_sec = 0
        for member in range(3):
            shopper_id = f"SHP_LFAM_{lookalike_shopper_seq:05d}"
            lookalike_shopper_seq += 1
            if member > 0:
                elapsed_sec += int(rng.integers(14400, 90000))
            ev_dt = base_dt + timedelta(seconds=elapsed_sec)
            if ev_dt >= start_dt + timedelta(days=total_days):
                break
            cat = str(rng.choice(["apparel", "home_goods", "beauty", "pets_and_kids"]))
            rows.append(
                _build_row(
                    shopper_id=shopper_id,
                    merchant_id=pick_merchant(cat),
                    event_dt=ev_dt,
                    order_amount_usd=float(rng.uniform(105.0, 240.0)),
                    installment_plan="pay_in_4",
                    merchant_category=cat,
                    card_type="debit",
                    device_id=device_id,
                    ip_subnet=subnet,
                    billing_zip=bzip,
                    shipping_zip=bzip,
                    shipping_billing_dist_km=0.0,
                    email_domain=str(rng.choice(EMAIL_DOMAINS, p=EMAIL_WEIGHTS)),
                    account_age_days=int(rng.integers(40, 320)),
                    avs_match=1,
                    cvv_match=1,
                    is_fraud=0,
                    first_payment_default=0,
                    fraud_typology="none",
                    economics=economics,
                )
            )

    # 2e. Legitimate Small-Ticket Multi-Merchant Errands (realistic FP noise for R01)
    for _ in range(n_count(18)):
        shopper_id = f"SHP_LCT_{lookalike_shopper_seq:05d}"
        device_id = f"DEV_LCT_{lookalike_device_seq:05d}"
        lookalike_shopper_seq += 1
        lookalike_device_seq += 1

        day_idx = int(rng.integers(1, total_days - 1))
        base_dt = _make_timestamp(start_dt, day_idx, int(rng.integers(11, 20)), rng)
        bzip = str(rng.choice(zip_pool))
        subnet = _make_subnet(rng)
        email = str(rng.choice(EMAIL_DOMAINS, p=EMAIL_WEIGHTS))
        acct_age = int(rng.integers(50, 380))
        elapsed_sec = 0
        cats = ["beauty", "apparel", "pets_and_kids", "footwear"]
        for step in range(4):
            if step > 0:
                elapsed_sec += int(rng.integers(240, 720))
            ev_dt = base_dt + timedelta(seconds=elapsed_sec)
            rows.append(
                _build_row(
                    shopper_id=shopper_id,
                    merchant_id=pick_merchant(cats[step]),
                    event_dt=ev_dt,
                    order_amount_usd=float(rng.uniform(16.0, 33.0)),
                    installment_plan="pay_in_4",
                    merchant_category=cats[step],
                    card_type="debit",
                    device_id=device_id,
                    ip_subnet=subnet,
                    billing_zip=bzip,
                    shipping_zip=bzip,
                    shipping_billing_dist_km=0.0,
                    email_domain=email,
                    account_age_days=acct_age,
                    avs_match=1,
                    cvv_match=1,
                    is_fraud=0,
                    first_payment_default=0,
                    fraud_typology="none",
                    economics=economics,
                )
            )

    # 2f. Legitimate Prepaid Electronics / Digital Buyers (realistic FP noise for R02)
    for _ in range(n_count(72)):
        shopper_id = f"SHP_LPP_{lookalike_shopper_seq:05d}"
        device_id = f"DEV_LPP_{lookalike_device_seq:05d}"
        lookalike_shopper_seq += 1
        lookalike_device_seq += 1

        day_idx = int(rng.integers(0, total_days))
        ev_dt = _make_timestamp(start_dt, day_idx, int(rng.integers(9, 21)), rng)
        cat = str(rng.choice(["electronics", "digital_goods", "luxury_accessories"], p=[0.50, 0.35, 0.15]))
        bzip = str(rng.choice(zip_pool))
        rows.append(
            _build_row(
                shopper_id=shopper_id,
                merchant_id=pick_merchant(cat),
                event_dt=ev_dt,
                order_amount_usd=float(rng.uniform(175.0, 375.0)),
                installment_plan="pay_in_4",
                merchant_category=cat,
                card_type="prepaid",
                device_id=device_id,
                ip_subnet=_make_subnet(rng),
                billing_zip=bzip,
                shipping_zip=bzip,
                shipping_billing_dist_km=0.0,
                email_domain=str(rng.choice(EMAIL_DOMAINS, p=EMAIL_WEIGHTS)),
                account_age_days=int(rng.integers(2, 14)),
                avs_match=1,
                cvv_match=1,
                is_fraud=0,
                first_payment_default=0,
                fraud_typology="none",
                economics=economics,
            )
        )

    # ------------------------------------------------------------------
    # 3. BASELINE LEGITIMATE BNPL TRANSACTIONS (fill up to target n_transactions)
    # ------------------------------------------------------------------
    n_baseline = max(0, split.n_transactions - len(rows))
    if n_baseline > 0:
        n_shoppers = max(200, int(n_baseline / 3.1))
        shopper_ids = np.array([f"SHP_{i:05d}" for i in range(1, n_shoppers + 1)], dtype=object)
        shopper_devices = np.array([f"DEV_{i:05d}" for i in range(1, n_shoppers + 1)], dtype=object)
        shopper_zips = rng.choice(zip_pool, size=n_shoppers)
        shopper_subnets = np.array([_make_subnet(rng) for _ in range(n_shoppers)], dtype=object)
        shopper_emails = rng.choice(EMAIL_DOMAINS, size=n_shoppers, p=EMAIL_WEIGHTS)
        shopper_cards = rng.choice(["debit", "credit", "prepaid"], size=n_shoppers, p=[0.71, 0.25, 0.04])
        # Account creation offset in days relative to start_date (negative = pre-existing)
        shopper_created_day = rng.integers(-480, total_days - 2, size=n_shoppers)

        s_idx = rng.integers(0, n_shoppers, size=n_baseline)
        day_offsets = rng.integers(0, total_days, size=n_baseline)
        hours = rng.choice(24, size=n_baseline, p=HOUR_WEIGHTS)
        minutes = rng.integers(0, 60, size=n_baseline)
        seconds = rng.integers(0, 60, size=n_baseline)
        cats = rng.choice(MERCHANT_CATEGORIES, size=n_baseline, p=CATEGORY_WEIGHTS)
        plans = rng.choice(INSTALLMENT_PLANS, size=n_baseline, p=INSTALLMENT_WEIGHTS)
        base_amts = np.clip(rng.lognormal(mean=4.72, sigma=0.52, size=n_baseline), 18.0, 680.0)
        avs_flags = (rng.random(n_baseline) >= 0.025).astype(int)
        cvv_flags = (rng.random(n_baseline) >= 0.015).astype(int)
        diff_ship = rng.random(n_baseline) < 0.06
        alt_zips = rng.choice(zip_pool, size=n_baseline)
        alt_dists = rng.uniform(12.0, 210.0, size=n_baseline)

        for i in range(n_baseline):
            si = int(s_idx[i])
            d = int(day_offsets[i])
            acct_age = max(0, d - int(shopper_created_day[si]))
            cat = str(cats[i])
            amt = float(np.clip(base_amts[i] * CATEGORY_TICKET_MULT[cat], 18.0, 740.0))
            # Avoid accidentally synthesizing high-ticket prepaid new-account or late-night clones beyond controlled rates
            card = str(shopper_cards[si])
            if card == "prepaid" and acct_age <= 14 and cat in ("electronics", "digital_goods", "luxury_accessories"):
                amt = min(amt, 145.0)

            bzip = str(shopper_zips[si])
            if diff_ship[i]:
                szip = str(alt_zips[i])
                dist = float(alt_dists[i]) if szip != bzip else 0.0
            else:
                szip = bzip
                dist = 0.0

            ev_dt = start_dt + timedelta(
                days=d,
                hours=int(hours[i]),
                minutes=int(minutes[i]),
                seconds=int(seconds[i]),
            )
            rows.append(
                _build_row(
                    shopper_id=str(shopper_ids[si]),
                    merchant_id=pick_merchant(cat),
                    event_dt=ev_dt,
                    order_amount_usd=amt,
                    installment_plan=str(plans[i]),
                    merchant_category=cat,
                    card_type=card,
                    device_id=str(shopper_devices[si]),
                    ip_subnet=str(shopper_subnets[si]),
                    billing_zip=bzip,
                    shipping_zip=szip,
                    shipping_billing_dist_km=dist,
                    email_domain=str(shopper_emails[si]),
                    account_age_days=acct_age,
                    avs_match=int(avs_flags[i]),
                    cvv_match=int(cvv_flags[i]),
                    is_fraud=0,
                    first_payment_default=0,
                    fraud_typology="none",
                    economics=economics,
                )
            )

    df = pd.DataFrame(rows, columns=list(SCHEMA_COLUMNS))
    # Sort chronologically and assign deterministic sequential tx_id
    df = df.sort_values(["event_ts", "shopper_id", "merchant_id", "order_amount_usd"], kind="mergesort").reset_index(
        drop=True
    )

    # Guarantee strictly distinct timestamps per shopper_id and per device_id for unambiguous < comparisons
    max_ts = start_dt + timedelta(days=total_days) - timedelta(seconds=1)
    seen_shopper_ts: dict[str, str] = {}
    seen_device_ts: dict[str, str] = {}
    ts_list = df["event_ts"].tolist()
    shopper_list = df["shopper_id"].tolist()
    device_list = df["device_id"].tolist()
    adjusted = False
    for idx in range(len(ts_list)):
        ts_str = ts_list[idx]
        sid = shopper_list[idx]
        did = device_list[idx]
        if seen_shopper_ts.get(sid) == ts_str or seen_device_ts.get(did) == ts_str:
            dt = datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S")
            while (
                seen_shopper_ts.get(sid) == dt.strftime("%Y-%m-%d %H:%M:%S")
                or seen_device_ts.get(did) == dt.strftime("%Y-%m-%d %H:%M:%S")
            ):
                dt = min(dt + timedelta(seconds=1), max_ts)
                if dt == max_ts:
                    break
            ts_str = dt.strftime("%Y-%m-%d %H:%M:%S")
            ts_list[idx] = ts_str
            adjusted = True
        seen_shopper_ts[sid] = ts_str
        seen_device_ts[did] = ts_str

    if adjusted:
        df["event_ts"] = ts_list
        df = df.sort_values(["event_ts", "shopper_id", "merchant_id", "order_amount_usd"], kind="mergesort").reset_index(
            drop=True
        )

    df["tx_id"] = [f"TX_{i:06d}" for i in range(1, len(df) + 1)]
    return df
