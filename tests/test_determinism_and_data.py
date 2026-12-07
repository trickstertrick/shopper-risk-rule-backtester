"""Tests for deterministic data generation, BNPL schema integrity, and chronological splits."""

from __future__ import annotations

import numpy as np
import pandas as pd

from shopper_risk_backtester.config import SEED, BNPLEconomics, SplitConfig
from shopper_risk_backtester.data_generator import SCHEMA_COLUMNS, generate_bnpl_transactions


def test_data_generation_is_strictly_deterministic() -> None:
    split = SplitConfig(n_transactions=4_000)
    df1 = generate_bnpl_transactions(split=split, seed=SEED)
    df2 = generate_bnpl_transactions(split=split, seed=SEED)
    pd.testing.assert_frame_equal(df1, df2)


def test_bnpl_schema_and_domain_invariants() -> None:
    split = SplitConfig()
    econ = BNPLEconomics()
    df = generate_bnpl_transactions(split=split, economics=econ, seed=SEED)

    assert tuple(df.columns) == SCHEMA_COLUMNS
    assert len(df) == split.n_transactions
    assert df["tx_id"].is_unique
    assert df["event_ts"].is_monotonic_increasing

    # Strict date bounds across all 75 days
    assert df["event_ts"].min() >= split.calibration_start_ts
    assert df["event_ts"].max() <= split.backtest_end_ts

    # Both chronological splits are populated with realistic fraud volume
    cal = df[df["event_ts"] <= split.calibration_end_ts]
    oot = df[df["event_ts"] >= split.backtest_start_ts]
    assert len(cal) + len(oot) == len(df)
    assert len(cal) > 15_000
    assert len(oot) > 10_000
    assert 0.015 <= oot["is_fraud"].mean() <= 0.08

    # Pay-in-4 chargeback and FPD invariants
    fraud_rows = df[df["is_fraud"] == 1]
    legit_rows = df[df["is_fraud"] == 0]
    expected_cb = np.array(
        [round(float(a) * econ.chargeback_loss_ratio, 2) for a in fraud_rows["order_amount_usd"]]
    )
    np.testing.assert_allclose(fraud_rows["chargeback_amount_usd"], expected_cb, atol=1e-9)
    assert (legit_rows["chargeback_amount_usd"] == 0.0).all()
    assert (df["first_payment_default"] <= df["is_fraud"]).all()

    # All 5 core planted typologies appear in OOT backtest window
    oot_typologies = set(oot.loc[oot["is_fraud"] == 1, "fraud_typology"].unique())
    expected_typologies = {
        "card_testing_burst",
        "fpd_prepaid_high_ticket",
        "velocity_spend_spike",
        "geo_avs_mismatch",
        "shared_device_ring",
    }
    assert expected_typologies.issubset(oot_typologies)
