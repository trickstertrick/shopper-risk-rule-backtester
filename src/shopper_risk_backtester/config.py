"""Configuration dataclasses, BNPL unit economics, rule definitions, and governance thresholds."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SEED: int = 42


@dataclass(frozen=True)
class SplitConfig:
    """Chronological split preventing data leakage between calibration and backtest windows."""

    start_date: str = "2026-01-01"
    total_days: int = 75
    calibration_days: int = 45
    n_transactions: int = 32_000

    @property
    def backtest_days(self) -> int:
        return self.total_days - self.calibration_days

    @property
    def calibration_start_ts(self) -> str:
        return f"{self.start_date} 00:00:00"

    @property
    def calibration_end_ts(self) -> str:
        from datetime import datetime, timedelta

        start = datetime.strptime(self.start_date, "%Y-%m-%d")
        end = start + timedelta(days=self.calibration_days) - timedelta(seconds=1)
        return end.strftime("%Y-%m-%d %H:%M:%S")

    @property
    def backtest_start_ts(self) -> str:
        from datetime import datetime, timedelta

        start = datetime.strptime(self.start_date, "%Y-%m-%d")
        oot_start = start + timedelta(days=self.calibration_days)
        return oot_start.strftime("%Y-%m-%d %H:%M:%S")

    @property
    def backtest_end_ts(self) -> str:
        from datetime import datetime, timedelta

        start = datetime.strptime(self.start_date, "%Y-%m-%d")
        end = start + timedelta(days=self.total_days) - timedelta(seconds=1)
        return end.strftime("%Y-%m-%d %H:%M:%S")


@dataclass(frozen=True)
class BNPLEconomics:
    """Pay-in-4 BNPL unit economics for rule net-value evaluation."""

    chargeback_loss_ratio: float = 0.75
    dispute_fee_usd: float = 20.0
    merchant_margin_rate: float = 0.055
    false_decline_ltv_usd: float = 18.0

    def fraud_loss_per_tx(self, order_amount_usd: float, chargeback_amount_usd: float | None = None) -> float:
        """Avoided fraud loss when a confirmed fraudulent transaction is blocked."""
        cb = (
            float(chargeback_amount_usd)
            if chargeback_amount_usd is not None
            else round(float(order_amount_usd) * self.chargeback_loss_ratio, 2)
        )
        return cb + self.dispute_fee_usd

    def false_decline_cost_per_tx(self, order_amount_usd: float) -> float:
        """Expected economic cost of wrongly blocking a legitimate BNPL shopper (exact cents)."""
        return round(float(order_amount_usd) * self.merchant_margin_rate + self.false_decline_ltv_usd, 2)


@dataclass(frozen=True)
class GovernanceThresholds:
    """Policy thresholds mapping rule performance to KEEP / TUNE / RETIRE decisions."""

    min_keep_precision: float = 0.50
    max_keep_false_decline_rate: float = 0.008
    min_keep_marginal_value_usd: float = 1_500.0
    retire_precision_floor: float = 0.15
    max_retire_false_decline_rate: float = 0.025


@dataclass(frozen=True)
class RuleDefinition:
    """Metadata, SQL path, production defaults, and shadow-mode sensitivity grid for a fraud rule."""

    rule_id: str
    name: str
    sql_file: str
    category: str
    description: str
    default_params: dict[str, int | float | str] = field(default_factory=dict)
    sweep_param: str | None = None
    sweep_values: tuple[int | float, ...] = ()
    sweep_label: str = ""


def default_rules() -> tuple[RuleDefinition, ...]:
    """Return the 6 versioned BNPL fraud rules evaluated in the backtester."""
    return (
        RuleDefinition(
            rule_id="R01",
            name="Card-Testing Burst (60m)",
            sql_file="r01_card_testing_burst.sql",
            category="Card Testing",
            description=(
                "Flags small-ticket attempts (<= $35) when the same shopper has >= 3 prior "
                "small-ticket attempts across >= 2 distinct merchants within the preceding 60 minutes."
            ),
            default_params={
                "max_ticket": 35.0,
                "window_minutes": 60,
                "min_prior_small_tx": 3,
                "min_distinct_merchants": 2,
            },
            sweep_param=None,
            sweep_values=(),
            sweep_label="",
        ),
        RuleDefinition(
            rule_id="R02",
            name="FPD Prepaid High-Ticket",
            sql_file="r02_fpd_prepaid_high_ticket.sql",
            category="First-Payment Default",
            description=(
                "Flags newly created accounts (<= 14d, <= 2 prior orders) using prepaid cards on "
                "high-ticket electronics, digital goods, or luxury accessories."
            ),
            default_params={
                "max_account_age_days": 14,
                "min_order_amount": 250.0,
                "max_prior_tx": 2,
            },
            sweep_param="min_order_amount",
            sweep_values=(150.0, 200.0, 250.0, 300.0, 400.0, 500.0),
            sweep_label="Min Order Amount ($)",
        ),
        RuleDefinition(
            rule_id="R03",
            name="24h Velocity Spend Spike",
            sql_file="r03_velocity_spend_spike.sql",
            category="Spend Velocity",
            description=(
                "Flags shoppers whose trailing 24-hour cumulative spend (strictly prior orders plus "
                "current order) exceeds the threshold with >= 2 prior orders in 24h."
            ),
            default_params={
                "min_24h_spend_usd": 750.0,
                "min_prior_tx_count": 2,
            },
            sweep_param="min_24h_spend_usd",
            sweep_values=(600.0, 750.0, 900.0, 1100.0, 1300.0, 1600.0),
            sweep_label="Min 24h Cumulative Spend ($)",
        ),
        RuleDefinition(
            rule_id="R04",
            name="Young Acct Geo/AVS Mismatch",
            sql_file="r04_geo_avs_mismatch_new_acct.sql",
            category="Identity / Geo",
            description=(
                "Flags young accounts (<= 21d, <= 2 prior orders) with AVS failure, elevated "
                "shipping-to-billing distance, and order amount >= $120."
            ),
            default_params={
                "max_account_age_days": 21,
                "min_dist_km": 250.0,
                "min_order_amount": 120.0,
                "max_prior_tx": 2,
            },
            sweep_param="min_dist_km",
            sweep_values=(100.0, 150.0, 250.0, 400.0, 600.0, 800.0),
            sweep_label="Min Shipping-Billing Distance (km)",
        ),
        RuleDefinition(
            rule_id="R05",
            name="Shared Device Multi-Account (7d)",
            sql_file="r05_shared_device_multi_account.sql",
            category="Fraud Ring",
            description=(
                "Flags orders >= $100 when the same device_id was linked to >= 3 distinct shoppers "
                "(including current shopper) over the strictly prior 7 days."
            ),
            default_params={
                "lookback_days": 7,
                "min_distinct_shoppers": 3,
                "min_order_amount": 100.0,
            },
            sweep_param=None,
            sweep_values=(),
            sweep_label="",
        ),
        RuleDefinition(
            rule_id="R06",
            name="Legacy Late-Night High-Ticket",
            sql_file="r06_broad_late_night_high_ticket.sql",
            category="Legacy Broad",
            description=(
                "Over-broad legacy heuristic blocking overnight orders (23:00-04:59) >= $200 "
                "across apparel, home goods, beauty, and electronics without corroborating risk signals."
            ),
            default_params={
                "min_order_amount": 200.0,
            },
            sweep_param="min_order_amount",
            sweep_values=(150.0, 200.0, 300.0, 400.0, 500.0, 650.0),
            sweep_label="Min Order Amount ($)",
        ),
    )


@dataclass(frozen=True)
class PipelineConfig:
    """Top-level pipeline configuration bundling paths, seed, split, economics, and rules."""

    seed: int = SEED
    split: SplitConfig = field(default_factory=SplitConfig)
    economics: BNPLEconomics = field(default_factory=BNPLEconomics)
    governance: GovernanceThresholds = field(default_factory=GovernanceThresholds)
    rules: tuple[RuleDefinition, ...] = field(default_factory=default_rules)
    reports_dir: Path = Path("reports")
    figures_dir: Path = Path("reports/figures")
    sql_dir: Path = field(default_factory=lambda: Path(__file__).resolve().parent / "sql")
    flagged_sample_size: int = 50

    def to_metadata_dict(self) -> dict[str, Any]:
        return {
            "seed": self.seed,
            "split": {
                "start_date": self.split.start_date,
                "total_days": self.split.total_days,
                "calibration_days": self.split.calibration_days,
                "backtest_days": self.split.backtest_days,
                "calibration_window": [self.split.calibration_start_ts, self.split.calibration_end_ts],
                "backtest_window": [self.split.backtest_start_ts, self.split.backtest_end_ts],
                "target_transactions": self.split.n_transactions,
            },
            "economics": {
                "chargeback_loss_ratio": self.economics.chargeback_loss_ratio,
                "dispute_fee_usd": self.economics.dispute_fee_usd,
                "merchant_margin_rate": self.economics.merchant_margin_rate,
                "false_decline_ltv_usd": self.economics.false_decline_ltv_usd,
            },
            "governance": {
                "min_keep_precision": self.governance.min_keep_precision,
                "max_keep_false_decline_rate": self.governance.max_keep_false_decline_rate,
                "min_keep_marginal_value_usd": self.governance.min_keep_marginal_value_usd,
                "retire_precision_floor": self.governance.retire_precision_floor,
                "max_retire_false_decline_rate": self.governance.max_retire_false_decline_rate,
            },
        }


def default_pipeline_config(base_dir: Path | None = None) -> PipelineConfig:
    """Build default PipelineConfig anchored at base_dir (or current working directory)."""
    root = Path(base_dir) if base_dir is not None else Path.cwd()
    return PipelineConfig(
        reports_dir=root / "reports",
        figures_dir=root / "reports" / "figures",
    )
