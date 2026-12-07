"""Strict temporal leakage tests verifying future rows never alter historical SQL rule flags."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

from shopper_risk_backtester.config import SEED, SplitConfig, default_rules
from shopper_risk_backtester.data_generator import generate_bnpl_transactions
from shopper_risk_backtester.sql_engine import SQLRuleEngine

SQL_DIR = Path(__file__).resolve().parents[1] / "src" / "shopper_risk_backtester" / "sql"


def test_future_insertions_and_mutations_cause_zero_historical_leakage() -> None:
    """Inserting or mutating transactions strictly after cutoff_ts must not alter any rule flag <= cutoff_ts."""
    split = SplitConfig(n_transactions=6_000)
    df_base = generate_bnpl_transactions(split=split, seed=SEED)
    rules = default_rules()

    eval_start = split.backtest_start_ts
    # Mid-OOT cutoff (Day 60) so Days 61-75 are strictly in the future
    cutoff_dt = datetime.strptime(split.start_date, "%Y-%m-%d") + timedelta(days=60) - timedelta(seconds=1)
    cutoff_ts = cutoff_dt.strftime("%Y-%m-%d %H:%M:%S")

    # Baseline execution on [eval_start, cutoff_ts]
    with SQLRuleEngine(sql_dir=SQL_DIR) as engine_base:
        engine_base.load_transactions(df_base)
        baseline_flags = {
            r.rule_id: engine_base.execute_rule(r, eval_start, cutoff_ts)
            for r in rules
        }

    # Build a mutated copy: drastically alter future rows (> cutoff_ts) AND inject adversarial future events
    # for shoppers and devices that appeared inside [eval_start, cutoff_ts].
    df_mut = df_base.copy()
    future_mask = df_mut["event_ts"] > cutoff_ts
    assert future_mask.sum() > 200
    df_mut.loc[future_mask, "order_amount_usd"] = 9_999.99
    df_mut.loc[future_mask, "card_type"] = "prepaid"
    df_mut.loc[future_mask, "avs_match"] = 0
    df_mut.loc[future_mask, "shipping_billing_dist_km"] = 4_500.0

    # Inject future bursts & multi-account device events 10 seconds AFTER cutoff_ts for existing OOT shoppers/devices
    oot_slice = df_base[(df_base["event_ts"] >= eval_start) & (df_base["event_ts"] <= cutoff_ts)]
    sample_rows = oot_slice.tail(15).copy()
    injected = []
    for idx, row in enumerate(sample_rows.itertuples(index=False), start=1):
        fut_ts = (cutoff_dt + timedelta(seconds=10 + idx * 5)).strftime("%Y-%m-%d %H:%M:%S")
        rec = row._asdict()
        rec["tx_id"] = f"TX_FUT_INJ_{idx:04d}"
        rec["event_ts"] = fut_ts
        rec["shopper_id"] = f"SHP_FUT_RING_{idx:04d}" if idx % 2 == 0 else row.shopper_id
        rec["merchant_id"] = f"MCH_FUT_{idx:03d}"
        rec["order_amount_usd"] = 25.0 if idx % 3 == 0 else 2_500.0
        injected.append(rec)

    df_mut = pd.concat([df_mut, pd.DataFrame(injected)], ignore_index=True)

    with SQLRuleEngine(sql_dir=SQL_DIR) as engine_mut:
        engine_mut.load_transactions(df_mut)
        mutated_flags = {
            r.rule_id: engine_mut.execute_rule(r, eval_start, cutoff_ts)
            for r in rules
        }

    for rule in rules:
        assert mutated_flags[rule.rule_id] == baseline_flags[rule.rule_id], (
            f"Temporal leakage detected in {rule.rule_id} ({rule.sql_file})!"
        )


def test_same_window_later_event_never_leaks_backward_into_earlier_tx() -> None:
    """Even within the same evaluation window, a transaction at T+5s must never trigger a flag on a tx at T."""
    t0 = "2026-02-20 12:00:00"
    t1 = "2026-02-20 12:00:05"
    t2 = "2026-02-20 12:00:10"
    t3 = "2026-02-20 12:00:15"

    base_row = {
        "shopper_id": "SHP_TEST_1",
        "merchant_id": "MCH_001",
        "installment_plan": "pay_in_4",
        "merchant_category": "electronics",
        "card_type": "debit",
        "device_id": "DEV_TEST_1",
        "ip_subnet": "198.51.100.0/24",
        "billing_zip": "55401",
        "shipping_zip": "55401",
        "shipping_billing_dist_km": 0.0,
        "email_domain": "gmail.com",
        "account_age_days": 5,
        "avs_match": 1,
        "cvv_match": 1,
        "is_fraud": 0,
        "first_payment_default": 0,
        "chargeback_amount_usd": 0.0,
        "fraud_typology": "none",
    }

    # Transaction TX_FIRST occurs at t0; 3 later transactions occur at t1, t2, t3 on same shopper/device
    rows = [
        {**base_row, "tx_id": "TX_FIRST", "event_ts": t0, "order_amount_usd": 20.0, "merchant_id": "MCH_001"},
        {**base_row, "tx_id": "TX_LATER_1", "event_ts": t1, "order_amount_usd": 20.0, "merchant_id": "MCH_002", "shopper_id": "SHP_TEST_1"},
        {**base_row, "tx_id": "TX_LATER_2", "event_ts": t2, "order_amount_usd": 20.0, "merchant_id": "MCH_003", "shopper_id": "SHP_TEST_1"},
        {**base_row, "tx_id": "TX_LATER_3", "event_ts": t3, "order_amount_usd": 20.0, "merchant_id": "MCH_004", "shopper_id": "SHP_TEST_1"},
        # Also 2 later distinct shoppers on the same device
        {**base_row, "tx_id": "TX_DEV_2", "event_ts": "2026-02-20 13:00:00", "order_amount_usd": 300.0, "shopper_id": "SHP_TEST_2"},
        {**base_row, "tx_id": "TX_DEV_3", "event_ts": "2026-02-20 14:00:00", "order_amount_usd": 300.0, "shopper_id": "SHP_TEST_3"},
    ]
    df = pd.DataFrame(rows)
    rules = {r.rule_id: r for r in default_rules()}

    with SQLRuleEngine(sql_dir=SQL_DIR) as engine:
        engine.load_transactions(df)
        r01_flags = engine.execute_rule(rules["R01"], "2026-02-20 00:00:00", "2026-02-20 23:59:59")
        r05_flags = engine.execute_rule(rules["R05"], "2026-02-20 00:00:00", "2026-02-20 23:59:59")

    # TX_FIRST has 0 prior transactions -> MUST NOT be flagged by R01 or R05; only the 4th / 3rd later events trigger!
    assert "TX_FIRST" not in r01_flags
    assert "TX_LATER_3" in r01_flags
    assert "TX_FIRST" not in r05_flags
    assert "TX_DEV_2" not in r05_flags
    assert "TX_DEV_3" in r05_flags
