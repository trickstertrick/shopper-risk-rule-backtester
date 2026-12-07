"""Unit and integration tests for BNPL unit economics, leave-one-out marginal lift, and governance."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from shopper_risk_backtester.backtester import (
    classify_rule_action,
    evaluate_flag_mask,
    run_backtest,
)
from shopper_risk_backtester.config import (
    BNPLEconomics,
    GovernanceThresholds,
    default_pipeline_config,
)
from shopper_risk_backtester.data_generator import generate_bnpl_transactions
from shopper_risk_backtester.sql_engine import SQLRuleEngine

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_bnpl_economics_exact_hand_calculation() -> None:
    econ = BNPLEconomics(
        chargeback_loss_ratio=0.75,
        dispute_fee_usd=20.0,
        merchant_margin_rate=0.055,
        false_decline_ltv_usd=18.0,
    )
    df = pd.DataFrame(
        [
            {"tx_id": "T1", "order_amount_usd": 400.0, "is_fraud": 1, "first_payment_default": 1, "chargeback_amount_usd": 300.0},
            {"tx_id": "T2", "order_amount_usd": 200.0, "is_fraud": 1, "first_payment_default": 0, "chargeback_amount_usd": 150.0},
            {"tx_id": "T3", "order_amount_usd": 100.0, "is_fraud": 0, "first_payment_default": 0, "chargeback_amount_usd": 0.0},
            {"tx_id": "T4", "order_amount_usd": 300.0, "is_fraud": 0, "first_payment_default": 0, "chargeback_amount_usd": 0.0},
        ]
    )
    # Flag T1 (fraud, FPD) and T3 (legit)
    mask = np.array([True, False, True, False])
    m = evaluate_flag_mask(df, mask, econ)

    assert m["hits"] == 2
    assert m["true_positives"] == 1
    assert m["false_declines"] == 1
    assert m["precision"] == pytest.approx(0.5)
    assert m["recall"] == pytest.approx(0.5)
    assert m["fpd_recall"] == pytest.approx(1.0)
    assert m["false_decline_rate"] == pytest.approx(0.5)
    # T1 saved: 300 + 20 = 320.00; T3 FD cost: 100 * 0.055 + 18 = 23.50; Net = 296.50
    assert m["chargeback_saved_usd"] == pytest.approx(320.00)
    assert m["false_decline_cost_usd"] == pytest.approx(23.50)
    assert m["net_economic_value_usd"] == pytest.approx(296.50)


def test_governance_classification_boundaries() -> None:
    thresholds = GovernanceThresholds()

    act_keep, _ = classify_rule_action(
        {"net_economic_value_usd": 15_000.0, "precision": 0.80, "false_decline_rate": 0.002},
        {"marginal_net_value_usd": 10_000.0},
        thresholds,
    )
    assert act_keep == "KEEP"

    act_tune, _ = classify_rule_action(
        {"net_economic_value_usd": 7_500.0, "precision": 0.30, "false_decline_rate": 0.006},
        {"marginal_net_value_usd": 6_200.0},
        thresholds,
    )
    assert act_tune == "TUNE"

    act_retire, _ = classify_rule_action(
        {"net_economic_value_usd": -2_400.0, "precision": 0.06, "false_decline_rate": 0.031},
        {"marginal_net_value_usd": -11_000.0},
        thresholds,
    )
    assert act_retire == "RETIRE"


def test_backtest_marginal_lift_overlap_and_governance_invariants() -> None:
    cfg = default_pipeline_config(base_dir=REPO_ROOT)
    df = generate_bnpl_transactions(split=cfg.split, economics=cfg.economics, seed=cfg.seed)
    with SQLRuleEngine(sql_dir=cfg.sql_dir) as engine:
        engine.load_transactions(df)
        res = run_backtest(engine=engine, config=cfg)

    scorecard_by_id = {r["rule_id"]: r for r in res.rule_scorecard}
    marginal_by_id = {m["rule_id"]: m for m in res.marginal_lift}
    active_net = res.active_stack_metrics["net_economic_value_usd"]

    # Leave-one-out mathematical invariants across all 6 rules
    for rid, sc in scorecard_by_id.items():
        mg = marginal_by_id[rid]
        assert 0 <= mg["unique_hits"] <= sc["hits"]
        assert mg["marginal_chargeback_saved_usd"] <= sc["chargeback_saved_usd"] + 1e-6
        assert mg["marginal_false_decline_cost_usd"] <= sc["false_decline_cost_usd"] + 1e-6
        assert mg["marginal_net_value_usd"] == pytest.approx(
            mg["marginal_chargeback_saved_usd"] - mg["marginal_false_decline_cost_usd"], abs=1e-2
        )
        assert mg["marginal_net_value_usd"] == pytest.approx(
            active_net - mg["stack_net_value_without_rule_usd"], abs=1e-2
        )
        if mg["unique_hits"] == sc["hits"]:
            assert mg["marginal_net_value_usd"] == pytest.approx(sc["net_economic_value_usd"], abs=1e-9)

    # Governance portfolio diversity: KEEP, TUNE, and RETIRE all verified
    actions = {r["rule_id"]: r["action_recommendation"] for r in res.rule_scorecard}
    assert "KEEP" in actions.values()
    assert "TUNE" in actions.values()
    assert "RETIRE" in actions.values()
    assert actions["R06"] == "RETIRE"
    assert scorecard_by_id["R06"]["net_economic_value_usd"] < 0.0
    assert marginal_by_id["R06"]["marginal_net_value_usd"] < 0.0

    # Retiring RETIRE rules strictly increases Net Economic Value by the exact negative marginal value of R06
    assert res.recommended_stack_metrics["net_economic_value_usd"] > active_net
    assert res.recommended_stack_metrics["net_value_lift_vs_active_usd"] == pytest.approx(
        -marginal_by_id["R06"]["marginal_net_value_usd"], abs=1e-2
    )

    # Applying shadow-mode tuning on TUNE rules further increases Net Economic Value
    assert (
        res.tuned_recommended_stack_metrics["net_economic_value_usd"]
        > res.recommended_stack_metrics["net_economic_value_usd"]
    )

    # Pairwise overlap matrix invariants
    rids = res.overlap_matrix["rule_ids"]
    jac = res.overlap_matrix["jaccard"]
    shared = res.overlap_matrix["shared_hits"]
    for a in rids:
        assert jac[a][a] == pytest.approx(1.0)
        assert shared[a][a] == scorecard_by_id[a]["hits"]
        for b in rids:
            assert 0.0 <= jac[a][b] <= 1.0
            assert jac[a][b] == pytest.approx(jac[b][a])
            assert shared[a][b] == shared[b][a]
