"""End-to-end deterministic BNPL fraud rule backtester & reporting pipeline."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from shopper_risk_backtester.backtester import BacktestResult, run_backtest
from shopper_risk_backtester.config import PipelineConfig, default_pipeline_config
from shopper_risk_backtester.data_generator import generate_bnpl_transactions
from shopper_risk_backtester.excel_reporter import generate_excel_report
from shopper_risk_backtester.reporting import generate_all_reports
from shopper_risk_backtester.sql_engine import SQLRuleEngine


@dataclass
class PipelineArtifacts:
    """Paths and structured results produced by a full pipeline run."""

    result: BacktestResult
    metrics_json: Path
    excel_workbook: Path
    fig_scorecard: Path
    fig_marginal_overlap: Path
    fig_sensitivity: Path


def run_pipeline(config: PipelineConfig | None = None) -> PipelineArtifacts:
    """Execute the deterministic end-to-end BNPL rule backtester and generate all deliverables."""
    cfg = config or default_pipeline_config()
    df_tx = generate_bnpl_transactions(split=cfg.split, economics=cfg.economics, seed=cfg.seed)

    with SQLRuleEngine(sql_dir=cfg.sql_dir) as engine:
        engine.load_transactions(df_tx)
        result = run_backtest(engine=engine, config=cfg)

    report_paths = generate_all_reports(
        result=result,
        reports_dir=cfg.reports_dir,
        figures_dir=cfg.figures_dir,
    )
    excel_path = generate_excel_report(
        result=result,
        output_path=cfg.reports_dir / "shopper_risk_rule_audit.xlsx",
    )

    return PipelineArtifacts(
        result=result,
        metrics_json=report_paths["metrics_json"],
        excel_workbook=excel_path,
        fig_scorecard=report_paths["fig_scorecard"],
        fig_marginal_overlap=report_paths["fig_marginal_overlap"],
        fig_sensitivity=report_paths["fig_sensitivity"],
    )
