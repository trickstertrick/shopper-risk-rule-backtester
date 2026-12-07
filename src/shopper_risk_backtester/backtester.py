"""BNPL fraud rule backtester: standalone economics, leave-one-out marginal lift, overlap, and sweeps."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from shopper_risk_backtester.config import (
    BNPLEconomics,
    GovernanceThresholds,
    PipelineConfig,
    RuleDefinition,
)
from shopper_risk_backtester.sql_engine import SQLRuleEngine


@dataclass
class BacktestResult:
    """Complete structured output from chronological BNPL fraud rule backtesting."""

    metadata: dict[str, Any]
    dataset_summary: dict[str, Any]
    rule_scorecard: list[dict[str, Any]]
    active_stack_metrics: dict[str, Any]
    recommended_stack_metrics: dict[str, Any]
    tuned_recommended_stack_metrics: dict[str, Any]
    marginal_lift: list[dict[str, Any]]
    overlap_matrix: dict[str, Any]
    threshold_sensitivity: list[dict[str, Any]]
    flagged_case_sample: list[dict[str, Any]]
    calibration_reference: list[dict[str, Any]]

    def to_metrics_dict(self) -> dict[str, Any]:
        return {
            "metadata": self.metadata,
            "dataset_summary": self.dataset_summary,
            "active_stack": self.active_stack_metrics,
            "recommended_stack": self.recommended_stack_metrics,
            "tuned_recommended_stack": self.tuned_recommended_stack_metrics,
            "rule_scorecard": self.rule_scorecard,
            "marginal_lift": self.marginal_lift,
            "overlap_matrix": self.overlap_matrix,
            "threshold_sensitivity": self.threshold_sensitivity,
            "calibration_reference": self.calibration_reference,
            "flagged_case_sample_count": len(self.flagged_case_sample),
        }


def evaluate_flag_mask(
    df_eval: pd.DataFrame,
    flagged_mask: np.ndarray,
    economics: BNPLEconomics,
) -> dict[str, Any]:
    """Compute precision, recall, FPD recall, false-decline rate, and BNPL unit economics."""
    mask = np.asarray(flagged_mask, dtype=bool)
    n_total = len(df_eval)
    if n_total == 0:
        raise ValueError("Evaluation DataFrame is empty.")

    is_fraud = df_eval["is_fraud"].to_numpy(dtype=int) == 1
    is_legit = ~is_fraud
    is_fpd = df_eval["first_payment_default"].to_numpy(dtype=int) == 1
    order_amt = df_eval["order_amount_usd"].to_numpy(dtype=float)
    cb_amt = df_eval["chargeback_amount_usd"].to_numpy(dtype=float)

    n_fraud = int(is_fraud.sum())
    n_legit = int(is_legit.sum())
    n_fpd = int(is_fpd.sum())

    tp_mask = mask & is_fraud
    fp_mask = mask & is_legit
    fpd_mask = mask & is_fpd

    hits = int(mask.sum())
    tp = int(tp_mask.sum())
    fp = int(fp_mask.sum())
    fpd_caught = int(fpd_mask.sum())

    hit_rate = hits / n_total
    precision = (tp / hits) if hits > 0 else 0.0
    recall = (tp / n_fraud) if n_fraud > 0 else 0.0
    fpd_recall = (fpd_caught / n_fpd) if n_fpd > 0 else 0.0
    false_decline_rate = (fp / n_legit) if n_legit > 0 else 0.0

    chargeback_saved = float((cb_amt[tp_mask] + economics.dispute_fee_usd).sum()) if tp > 0 else 0.0
    false_decline_cost = (
        float(
            np.round(
                order_amt[fp_mask] * economics.merchant_margin_rate + economics.false_decline_ltv_usd, 2
            ).sum()
        )
        if fp > 0
        else 0.0
    )
    net_value = chargeback_saved - false_decline_cost
    blocked_gmv = float(order_amt[mask].sum()) if hits > 0 else 0.0
    false_decline_gmv = float(order_amt[fp_mask].sum()) if fp > 0 else 0.0

    return {
        "hits": hits,
        "hit_rate": round(hit_rate, 6),
        "true_positives": tp,
        "false_declines": fp,
        "precision": round(precision, 6),
        "recall": round(recall, 6),
        "fpd_caught": fpd_caught,
        "fpd_recall": round(fpd_recall, 6),
        "false_decline_rate": round(false_decline_rate, 6),
        "chargeback_saved_usd": round(chargeback_saved, 2),
        "false_decline_cost_usd": round(false_decline_cost, 2),
        "net_economic_value_usd": round(net_value, 2),
        "blocked_gmv_usd": round(blocked_gmv, 2),
        "false_decline_gmv_usd": round(false_decline_gmv, 2),
    }


def classify_rule_action(
    standalone_metrics: dict[str, Any],
    marginal_metrics: dict[str, Any],
    thresholds: GovernanceThresholds,
) -> tuple[str, str]:
    """Classify a fraud rule into KEEP, TUNE, or RETIRE with an auditable rationale."""
    net_val = float(standalone_metrics["net_economic_value_usd"])
    marg_val = float(marginal_metrics["marginal_net_value_usd"])
    prec = float(standalone_metrics["precision"])
    fdr = float(standalone_metrics["false_decline_rate"])

    if net_val <= 0.0:
        return (
            "RETIRE",
            f"Negative standalone net value (${net_val:,.2f}) and marginal value (${marg_val:,.2f}) "
            f"driven by {fdr:.2%} false-decline rate ({prec:.1%} precision).",
        )
    if fdr > thresholds.max_retire_false_decline_rate:
        return (
            "RETIRE",
            f"Excessive false-decline rate ({fdr:.2%} > {thresholds.max_retire_false_decline_rate:.2%} cap) "
            f"with low precision ({prec:.1%}).",
        )
    if marg_val <= 0.0 and prec < thresholds.retire_precision_floor:
        return (
            "RETIRE",
            f"Non-accretive marginal lift (${marg_val:,.2f}) and precision ({prec:.1%}) below floor "
            f"({thresholds.retire_precision_floor:.0%}).",
        )

    tune_reasons: list[str] = []
    if prec < thresholds.min_keep_precision:
        tune_reasons.append(f"precision {prec:.1%} < {thresholds.min_keep_precision:.0%} target")
    if fdr > thresholds.max_keep_false_decline_rate:
        tune_reasons.append(f"false-decline rate {fdr:.2%} > {thresholds.max_keep_false_decline_rate:.2%} target")
    if marg_val < thresholds.min_keep_marginal_value_usd:
        tune_reasons.append(
            f"marginal lift ${marg_val:,.2f} < ${thresholds.min_keep_marginal_value_usd:,.0f} target"
        )

    if tune_reasons:
        return (
            "TUNE",
            "Net-positive rule ("
            f"+${net_val:,.2f} standalone, +${marg_val:,.2f} marginal) requiring threshold tightening: "
            + "; ".join(tune_reasons)
            + ".",
        )

    return (
        "KEEP",
        f"High-value accretive rule (+${net_val:,.2f} standalone, +${marg_val:,.2f} marginal) "
        f"at {prec:.1%} precision and {fdr:.2%} false-decline rate.",
    )


def compute_leave_one_out_marginal_lift(
    df_eval: pd.DataFrame,
    rule_masks: dict[str, np.ndarray],
    rules: tuple[RuleDefinition, ...],
    economics: BNPLEconomics,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Compute active stack metrics and exact leave-one-out marginal lift for every rule."""
    n = len(df_eval)
    active_mask = np.zeros(n, dtype=bool)
    for r in rules:
        active_mask |= rule_masks[r.rule_id]

    active_metrics = evaluate_flag_mask(df_eval, active_mask, economics)
    marginal_rows: list[dict[str, Any]] = []

    for r in rules:
        other_mask = np.zeros(n, dtype=bool)
        for other in rules:
            if other.rule_id != r.rule_id:
                other_mask |= rule_masks[other.rule_id]

        without_metrics = evaluate_flag_mask(df_eval, other_mask, economics)
        standalone_hits = int(rule_masks[r.rule_id].sum())
        unique_hits = active_metrics["hits"] - without_metrics["hits"]
        unique_share = (unique_hits / standalone_hits) if standalone_hits > 0 else 0.0

        marg_cb_saved = round(
            active_metrics["chargeback_saved_usd"] - without_metrics["chargeback_saved_usd"], 2
        )
        marg_fd_cost = round(
            active_metrics["false_decline_cost_usd"] - without_metrics["false_decline_cost_usd"], 2
        )
        marg_net_val = round(
            active_metrics["net_economic_value_usd"] - without_metrics["net_economic_value_usd"], 2
        )

        marginal_rows.append(
            {
                "rule_id": r.rule_id,
                "rule_name": r.name,
                "standalone_hits": standalone_hits,
                "unique_hits": int(unique_hits),
                "unique_hit_share": round(unique_share, 6),
                "marginal_fraud_caught": int(
                    active_metrics["true_positives"] - without_metrics["true_positives"]
                ),
                "marginal_false_declines": int(
                    active_metrics["false_declines"] - without_metrics["false_declines"]
                ),
                "marginal_chargeback_saved_usd": marg_cb_saved,
                "marginal_false_decline_cost_usd": marg_fd_cost,
                "marginal_net_value_usd": marg_net_val,
                "stack_net_value_without_rule_usd": without_metrics["net_economic_value_usd"],
            }
        )

    return active_metrics, marginal_rows


def compute_pairwise_overlap(
    rule_masks: dict[str, np.ndarray],
    rules: tuple[RuleDefinition, ...],
) -> dict[str, Any]:
    """Compute pairwise Jaccard index, shared hit count, and directional containment matrices."""
    rule_ids = [r.rule_id for r in rules]
    jaccard: dict[str, dict[str, float]] = {}
    shared_hits: dict[str, dict[str, int]] = {}
    containment: dict[str, dict[str, float]] = {}

    for rid_a in rule_ids:
        jaccard[rid_a] = {}
        shared_hits[rid_a] = {}
        containment[rid_a] = {}
        mask_a = rule_masks[rid_a]
        count_a = int(mask_a.sum())
        for rid_b in rule_ids:
            mask_b = rule_masks[rid_b]
            inter = int((mask_a & mask_b).sum())
            union = int((mask_a | mask_b).sum())
            shared_hits[rid_a][rid_b] = inter
            jaccard[rid_a][rid_b] = round((inter / union) if union > 0 else 0.0, 6)
            containment[rid_a][rid_b] = round((inter / count_a) if count_a > 0 else 0.0, 6)

    return {
        "rule_ids": rule_ids,
        "jaccard": jaccard,
        "shared_hits": shared_hits,
        "containment": containment,
    }


def _summarize_window(df: pd.DataFrame, economics: BNPLEconomics) -> dict[str, Any]:
    is_fraud = df["is_fraud"].to_numpy(dtype=int) == 1
    n_tx = len(df)
    n_fraud = int(is_fraud.sum())
    n_fpd = int((df["first_payment_default"].to_numpy(dtype=int) == 1).sum())
    gmv = float(df["order_amount_usd"].sum())
    baseline_loss = (
        float((df.loc[is_fraud, "chargeback_amount_usd"] + economics.dispute_fee_usd).sum())
        if n_fraud > 0
        else 0.0
    )
    typology_counts = {
        str(k): int(v) for k, v in df.loc[is_fraud, "fraud_typology"].value_counts().sort_index().items()
    }
    return {
        "transactions": n_tx,
        "fraud_transactions": n_fraud,
        "legit_transactions": n_tx - n_fraud,
        "fpd_transactions": n_fpd,
        "fraud_rate": round(n_fraud / n_tx, 6) if n_tx > 0 else 0.0,
        "gmv_usd": round(gmv, 2),
        "baseline_fraud_loss_usd": round(baseline_loss, 2),
        "fraud_loss_bps_of_gmv": round((baseline_loss / gmv) * 10_000.0, 2) if gmv > 0 else 0.0,
        "typology_counts": typology_counts,
    }


def run_backtest(
    engine: SQLRuleEngine,
    config: PipelineConfig,
) -> BacktestResult:
    """Execute full chronological OOT backtest, marginal lift, overlap, and shadow sweeps."""
    split = config.split
    economics = config.economics
    rules = config.rules

    df_cal = engine.fetch_window_df(split.calibration_start_ts, split.calibration_end_ts)
    df_oot = engine.fetch_window_df(split.backtest_start_ts, split.backtest_end_ts)
    oot_tx_ids = df_oot["tx_id"].to_numpy(dtype=str)
    cal_tx_ids = df_cal["tx_id"].to_numpy(dtype=str)

    # 1. Execute all rules strictly on OOT (Days 46-75) and reference calibration (Days 1-45)
    oot_rule_sets: dict[str, set[str]] = {}
    oot_rule_masks: dict[str, np.ndarray] = {}
    cal_reference: list[dict[str, Any]] = []

    for rule in rules:
        flagged_oot = engine.execute_rule(rule, split.backtest_start_ts, split.backtest_end_ts)
        oot_rule_sets[rule.rule_id] = flagged_oot
        oot_rule_masks[rule.rule_id] = np.isin(oot_tx_ids, list(flagged_oot))

        flagged_cal = engine.execute_rule(rule, split.calibration_start_ts, split.calibration_end_ts)
        cal_mask = np.isin(cal_tx_ids, list(flagged_cal))
        cal_m = evaluate_flag_mask(df_cal, cal_mask, economics)
        cal_reference.append(
            {
                "rule_id": rule.rule_id,
                "rule_name": rule.name,
                "hits": cal_m["hits"],
                "precision": cal_m["precision"],
                "recall": cal_m["recall"],
                "false_decline_rate": cal_m["false_decline_rate"],
                "net_economic_value_usd": cal_m["net_economic_value_usd"],
            }
        )

    # 2. Active stack & Leave-One-Out Marginal Lift
    active_stack_metrics, marginal_lift = compute_leave_one_out_marginal_lift(
        df_oot, oot_rule_masks, rules, economics
    )
    marginal_by_id = {m["rule_id"]: m for m in marginal_lift}

    # 3. Rule Scorecard + Governance Recommendations
    scorecard: list[dict[str, Any]] = []
    for rule in rules:
        standalone = evaluate_flag_mask(df_oot, oot_rule_masks[rule.rule_id], economics)
        marg = marginal_by_id[rule.rule_id]
        action, rationale = classify_rule_action(standalone, marg, config.governance)
        scorecard.append(
            {
                "rule_id": rule.rule_id,
                "rule_name": rule.name,
                "category": rule.category,
                "sql_file": rule.sql_file,
                "default_params": dict(rule.default_params),
                **standalone,
                "unique_hits": marg["unique_hits"],
                "marginal_chargeback_saved_usd": marg["marginal_chargeback_saved_usd"],
                "marginal_false_decline_cost_usd": marg["marginal_false_decline_cost_usd"],
                "marginal_net_value_usd": marg["marginal_net_value_usd"],
                "action_recommendation": action,
                "rationale": rationale,
            }
        )

    # 4. Pairwise Rule Overlap Matrix
    overlap_matrix = compute_pairwise_overlap(oot_rule_masks, rules)

    # 5. Shadow-Mode Threshold Sensitivity Sweeps
    sensitivity_rows: list[dict[str, Any]] = []
    best_tuned_masks: dict[str, np.ndarray] = dict(oot_rule_masks)
    best_tuned_params: dict[str, dict[str, Any]] = {}

    for rule in rules:
        if not rule.sweep_param or not rule.sweep_values:
            continue
        default_val = rule.default_params[rule.sweep_param]
        default_net = next(s["net_economic_value_usd"] for s in scorecard if s["rule_id"] == rule.rule_id)

        best_val = default_val
        best_net = default_net
        best_mask = oot_rule_masks[rule.rule_id]

        for val in rule.sweep_values:
            flagged = engine.execute_rule(
                rule,
                split.backtest_start_ts,
                split.backtest_end_ts,
                param_overrides={rule.sweep_param: val},
            )
            mask = np.isin(oot_tx_ids, list(flagged))
            m = evaluate_flag_mask(df_oot, mask, economics)
            is_default = bool(float(val) == float(default_val))
            delta_vs_default = round(m["net_economic_value_usd"] - default_net, 2)
            sensitivity_rows.append(
                {
                    "rule_id": rule.rule_id,
                    "rule_name": rule.name,
                    "sweep_param": rule.sweep_param,
                    "sweep_label": rule.sweep_label,
                    "param_value": float(val),
                    "is_default": is_default,
                    "hits": m["hits"],
                    "precision": m["precision"],
                    "recall": m["recall"],
                    "fpd_recall": m["fpd_recall"],
                    "false_declines": m["false_declines"],
                    "false_decline_rate": m["false_decline_rate"],
                    "chargeback_saved_usd": m["chargeback_saved_usd"],
                    "false_decline_cost_usd": m["false_decline_cost_usd"],
                    "net_economic_value_usd": m["net_economic_value_usd"],
                    "delta_net_value_vs_default_usd": delta_vs_default,
                }
            )
            if m["net_economic_value_usd"] > best_net:
                best_net = m["net_economic_value_usd"]
                best_val = val
                best_mask = mask

        best_tuned_masks[rule.rule_id] = best_mask
        best_tuned_params[rule.rule_id] = {
            "param": rule.sweep_param,
            "default_value": float(default_val),
            "optimal_value": float(best_val),
            "net_value_gain_usd": round(best_net - default_net, 2),
        }

    # 6. Recommended Stack (retire RETIRE rules) & Tuned Recommended Stack (retire RETIRE + tune TUNE)
    n_oot = len(df_oot)
    keep_or_tune_ids = [s["rule_id"] for s in scorecard if s["action_recommendation"] != "RETIRE"]
    retired_ids = [s["rule_id"] for s in scorecard if s["action_recommendation"] == "RETIRE"]
    tuned_ids = [s["rule_id"] for s in scorecard if s["action_recommendation"] == "TUNE"]

    rec_mask = np.zeros(n_oot, dtype=bool)
    for rid in keep_or_tune_ids:
        rec_mask |= oot_rule_masks[rid]
    rec_metrics = evaluate_flag_mask(df_oot, rec_mask, economics)
    rec_metrics["included_rules"] = keep_or_tune_ids
    rec_metrics["retired_rules"] = retired_ids
    rec_metrics["net_value_lift_vs_active_usd"] = round(
        rec_metrics["net_economic_value_usd"] - active_stack_metrics["net_economic_value_usd"], 2
    )
    rec_metrics["false_declines_eliminated"] = int(
        active_stack_metrics["false_declines"] - rec_metrics["false_declines"]
    )

    tuned_rec_mask = np.zeros(n_oot, dtype=bool)
    applied_tuning: dict[str, Any] = {}
    for rid in keep_or_tune_ids:
        if rid in tuned_ids and rid in best_tuned_params:
            tuned_rec_mask |= best_tuned_masks[rid]
            applied_tuning[rid] = best_tuned_params[rid]
        else:
            tuned_rec_mask |= oot_rule_masks[rid]
    tuned_rec_metrics = evaluate_flag_mask(df_oot, tuned_rec_mask, economics)
    tuned_rec_metrics["included_rules"] = keep_or_tune_ids
    tuned_rec_metrics["retired_rules"] = retired_ids
    tuned_rec_metrics["applied_tuning"] = applied_tuning
    tuned_rec_metrics["net_value_lift_vs_active_usd"] = round(
        tuned_rec_metrics["net_economic_value_usd"] - active_stack_metrics["net_economic_value_usd"], 2
    )
    tuned_rec_metrics["false_declines_eliminated"] = int(
        active_stack_metrics["false_declines"] - tuned_rec_metrics["false_declines"]
    )

    # 7. Flagged Case Sample (Top N highest-exposure flagged OOT transactions)
    triggered_lists: list[list[str]] = [[] for _ in range(n_oot)]
    for rule in rules:
        indices = np.flatnonzero(oot_rule_masks[rule.rule_id])
        for idx in indices:
            triggered_lists[int(idx)].append(rule.rule_id)

    df_flagged = df_oot.copy()
    df_flagged["triggered_rules"] = [", ".join(rlist) for rlist in triggered_lists]
    df_flagged["rule_count"] = [len(rlist) for rlist in triggered_lists]
    df_flagged = df_flagged.loc[df_flagged["rule_count"] > 0].sort_values(
        ["order_amount_usd", "rule_count", "event_ts", "tx_id"],
        ascending=[False, False, True, True],
        kind="mergesort",
    )

    sample_df = df_flagged.head(config.flagged_sample_size)
    flagged_sample: list[dict[str, Any]] = []
    for row in sample_df.itertuples(index=False):
        flagged_sample.append(
            {
                "tx_id": str(row.tx_id),
                "event_ts": str(row.event_ts),
                "shopper_id": str(row.shopper_id),
                "merchant_id": str(row.merchant_id),
                "merchant_category": str(row.merchant_category),
                "card_type": str(row.card_type),
                "order_amount_usd": round(float(row.order_amount_usd), 2),
                "account_age_days": int(row.account_age_days),
                "avs_match": int(row.avs_match),
                "shipping_billing_dist_km": round(float(row.shipping_billing_dist_km), 1),
                "triggered_rules": str(row.triggered_rules),
                "rule_count": int(row.rule_count),
                "is_fraud": int(row.is_fraud),
                "first_payment_default": int(row.first_payment_default),
                "chargeback_amount_usd": round(float(row.chargeback_amount_usd), 2),
                "fraud_typology": str(row.fraud_typology),
                "Analyst_Disposition": "",
                "Review_Notes": "",
            }
        )

    dataset_summary = {
        "total_transactions": int(len(df_cal) + len(df_oot)),
        "calibration": _summarize_window(df_cal, economics),
        "backtest_oot": _summarize_window(df_oot, economics),
    }

    return BacktestResult(
        metadata=config.to_metadata_dict(),
        dataset_summary=dataset_summary,
        rule_scorecard=scorecard,
        active_stack_metrics=active_stack_metrics,
        recommended_stack_metrics=rec_metrics,
        tuned_recommended_stack_metrics=tuned_rec_metrics,
        marginal_lift=marginal_lift,
        overlap_matrix=overlap_matrix,
        threshold_sensitivity=sensitivity_rows,
        flagged_case_sample=flagged_sample,
        calibration_reference=cal_reference,
    )
