"""SQLite rule execution engine with strict chronological windowing and parameter binding."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pandas as pd

from shopper_risk_backtester.config import RuleDefinition
from shopper_risk_backtester.data_generator import SCHEMA_COLUMNS

CREATE_TRANSACTIONS_DDL = """
CREATE TABLE transactions (
    tx_id TEXT PRIMARY KEY,
    shopper_id TEXT NOT NULL,
    merchant_id TEXT NOT NULL,
    event_ts TEXT NOT NULL,
    order_amount_usd REAL NOT NULL,
    installment_plan TEXT NOT NULL,
    merchant_category TEXT NOT NULL,
    card_type TEXT NOT NULL,
    device_id TEXT NOT NULL,
    ip_subnet TEXT NOT NULL,
    billing_zip TEXT NOT NULL,
    shipping_zip TEXT NOT NULL,
    shipping_billing_dist_km REAL NOT NULL,
    email_domain TEXT NOT NULL,
    account_age_days INTEGER NOT NULL,
    avs_match INTEGER NOT NULL,
    cvv_match INTEGER NOT NULL,
    is_fraud INTEGER NOT NULL,
    first_payment_default INTEGER NOT NULL,
    chargeback_amount_usd REAL NOT NULL,
    fraud_typology TEXT NOT NULL
);
"""

INDEX_DDL: tuple[str, ...] = (
    "CREATE INDEX idx_tx_event_ts ON transactions (event_ts);",
    "CREATE INDEX idx_tx_shopper_ts ON transactions (shopper_id, event_ts);",
    "CREATE INDEX idx_tx_device_ts ON transactions (device_id, event_ts);",
    "CREATE INDEX idx_tx_cat_ts ON transactions (merchant_category, event_ts);",
)


class SQLRuleEngine:
    """Loads BNPL transactions into SQLite and executes versioned parameterized `.sql` rules."""

    def __init__(self, sql_dir: Path, db_path: str | Path = ":memory:") -> None:
        self.sql_dir = Path(sql_dir)
        self.db_path = str(db_path)
        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row
        self._sql_cache: dict[str, str] = {}

    def __enter__(self) -> SQLRuleEngine:
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()

    def close(self) -> None:
        if self.conn is not None:
            self.conn.close()
            self.conn = None  # type: ignore[assignment]

    def load_transactions(self, df: pd.DataFrame) -> int:
        """Load transactions DataFrame into SQLite and build temporal indexes."""
        missing = [c for c in SCHEMA_COLUMNS if c not in df.columns]
        if missing:
            raise ValueError(f"Transactions DataFrame missing required columns: {missing}")

        ordered = df.loc[:, list(SCHEMA_COLUMNS)]
        cur = self.conn.cursor()
        cur.execute("DROP TABLE IF EXISTS transactions;")
        cur.execute(CREATE_TRANSACTIONS_DDL)

        placeholders = ", ".join(["?"] * len(SCHEMA_COLUMNS))
        insert_sql = f"INSERT INTO transactions ({', '.join(SCHEMA_COLUMNS)}) VALUES ({placeholders});"
        cur.executemany(insert_sql, ordered.itertuples(index=False, name=None))

        for ddl in INDEX_DDL:
            cur.execute(ddl)

        self.conn.commit()
        return len(ordered)

    def load_rule_sql(self, rule: RuleDefinition) -> str:
        """Read and cache the versioned SQL text for a rule."""
        if rule.sql_file not in self._sql_cache:
            sql_path = self.sql_dir / rule.sql_file
            if not sql_path.exists():
                raise FileNotFoundError(f"SQL rule file not found: {sql_path}")
            self._sql_cache[rule.sql_file] = sql_path.read_text(encoding="utf-8")
        return self._sql_cache[rule.sql_file]

    def execute_rule(
        self,
        rule: RuleDefinition,
        eval_start_ts: str,
        eval_end_ts: str,
        param_overrides: dict[str, int | float | str] | None = None,
    ) -> set[str]:
        """Execute a versioned SQL rule on [eval_start_ts, eval_end_ts] and return flagged tx_ids."""
        sql_text = self.load_rule_sql(rule)
        params: dict[str, int | float | str] = dict(rule.default_params)
        if param_overrides:
            params.update(param_overrides)
        params["eval_start_ts"] = eval_start_ts
        params["eval_end_ts"] = eval_end_ts

        cur = self.conn.cursor()
        cur.execute(sql_text, params)
        return {str(row[0]) for row in cur.fetchall()}

    def fetch_window_df(self, eval_start_ts: str, eval_end_ts: str) -> pd.DataFrame:
        """Fetch transactions strictly inside [eval_start_ts, eval_end_ts] ordered chronologically."""
        query = """
            SELECT *
            FROM transactions
            WHERE event_ts >= :eval_start_ts
              AND event_ts <= :eval_end_ts
            ORDER BY event_ts ASC, tx_id ASC;
        """
        return pd.read_sql_query(
            query,
            self.conn,
            params={"eval_start_ts": eval_start_ts, "eval_end_ts": eval_end_ts},
        )
