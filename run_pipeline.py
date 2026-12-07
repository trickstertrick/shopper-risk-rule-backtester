"""One-command deterministic entry point for the BNPL Fraud Rule Backtester."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from shopper_risk_backtester.config import default_pipeline_config
from shopper_risk_backtester.pipeline import run_pipeline


def main() -> None:
    cfg = default_pipeline_config(base_dir=ROOT)
    artifacts = run_pipeline(cfg)
    res = artifacts.result
    oot = res.dataset_summary["backtest_oot"]
    active = res.active_stack_metrics
    rec = res.recommended_stack_metrics
    tuned = res.tuned_recommended_stack_metrics

    print("=" * 78)
    print("BNPL Shopper Risk Fraud Rule Backtester — Run Complete (SEED=42)")
    print("=" * 78)
    print(
        f"Total Tx: {res.dataset_summary['total_transactions']:,} | "
        f"OOT Tx (Days 46-75): {oot['transactions']:,} | "
        f"OOT GMV: ${oot['gmv_usd']:,.2f} | "
        f"OOT Fraud: {oot['fraud_transactions']:,} ({oot['fraud_rate']:.2%})"
    )
    print(
        f"Active Stack Net Value: ${active['net_economic_value_usd']:,.2f} "
        f"(Saved: ${active['chargeback_saved_usd']:,.2f}, FD Cost: ${active['false_decline_cost_usd']:,.2f}, "
        f"FD Rate: {active['false_decline_rate']:.2%})"
    )
    print(
        f"Post-Retirement Net Value: ${rec['net_economic_value_usd']:,.2f} "
        f"(Lift: +${rec['net_value_lift_vs_active_usd']:,.2f}, FD Eliminated: {rec['false_declines_eliminated']:,})"
    )
    print(
        f"Post-Governance (Retire+Tune) Net Value: ${tuned['net_economic_value_usd']:,.2f} "
        f"(Lift: +${tuned['net_value_lift_vs_active_usd']:,.2f}, FD Eliminated: {tuned['false_declines_eliminated']:,})"
    )
    print("-" * 78)
    for r in res.rule_scorecard:
        print(
            f"{r['rule_id']} | {r['action_recommendation']:<6} | "
            f"Hits={r['hits']:>4} | Prec={r['precision']:>6.1%} | Rec={r['recall']:>5.1%} | "
            f"FD={r['false_decline_rate']:>5.2%} | Net=${r['net_economic_value_usd']:>10,.2f} | "
            f"Marg=${r['marginal_net_value_usd']:>10,.2f}"
        )
    print("-" * 78)
    print(f"Metrics JSON : {artifacts.metrics_json}")
    print(f"Excel Report : {artifacts.excel_workbook}")
    print(f"Figures      : {artifacts.fig_scorecard.parent}")


if __name__ == "__main__":
    main()
