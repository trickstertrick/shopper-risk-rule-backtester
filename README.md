# Shopper Risk Rule Backtester (BNPL Pay-in-4)

[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![SQLite SQL](https://img.shields.io/badge/SQL-SQLite-003B57?logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![Excel openpyxl](https://img.shields.io/badge/Excel-openpyxl-217346)](reports/shopper_risk_rule_audit.xlsx)
[![pytest 8/8 passing](https://img.shields.io/badge/pytest-8%2F8%20passing-2EA043?logo=pytest&logoColor=white)](tests/)
[![Deterministic SEED=42](https://img.shields.io/badge/Deterministic-SEED%3D42-6E40C9)](reports/metrics.json)

A deterministic **SQL + Python BNPL Fraud Rule Backtester & Automated Excel Decision Report Generator** built for Shopper Risk Operations teams. Using versioned, strictly past-only SQLite rule queries (`CTE`s, window functions, and temporal self-joins), the pipeline audits a production BNPL fraud rule stack out-of-time, quantifies **Leave-One-Out Marginal Dollar Lift**, runs **shadow-mode parameter sensitivity sweeps**, classifies rules into `KEEP` / `TUNE` / `RETIRE`, and outputs an executive-ready 5-sheet Excel audit workbook ([reports/shopper_risk_rule_audit.xlsx](reports/shopper_risk_rule_audit.xlsx)).

---

## Executive Summary (Out-of-Time Days 46–75, `SEED=42`)

Across **32,000** simulated BNPL transactions spanning 75 days (`2026-01-01` to `2026-03-16`), rules are evaluated strictly out-of-time on **Days 46–75** (`2026-02-15` to `2026-03-16`: **12,811** orders, **$2,117,297.62** GMV, **480** confirmed fraud orders at **3.75%** fraud rate, **306** First-Payment Default cases, and **$146,443.14** / **691.65 bps** baseline fraud loss).

| Stack Configuration | Hits | Precision | Fraud Recall | FPD Recall | False-Decline Rate | Chargeback Saved ($) | False-Decline Cost ($) | Net Economic Value ($) | Lift vs. Active ($) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Current Active Stack (`R01`–`R06`)** | 859 | 35.51% | 63.54% | 65.36% | 4.49% | $106,187.53 | $21,978.13 | **$84,209.40** | — |
| **Post-Retirement (`R01`–`R05`, Drop `R06`)** | 453 | 66.89% | 63.12% | 64.71% | 1.22% | $105,528.71 | $4,988.04 | **$100,540.67** | **+$16,331.27** |
| **Post-Governance (Drop `R06` + Tune `R03` -> $1,100)** | 362 | 83.70% | 63.12% | 64.71% | 0.48% | $105,528.71 | $1,758.30 | **$103,770.41** | **+$19,561.01** |

**Key Operational Findings:**
1. **Retire `R06` (Legacy Late-Night High-Ticket):** While `R06` fires 438 times out-of-time, **26 of its 28 true fraud catches are already covered by `R02`–`R05`**. It contributes only **2 unique fraud catches ($658.82)** while inflicting **404 unique false declines ($16,990.09 cost)** — destroying **-$16,331.27** in marginal value. Retiring `R06` alone cuts false declines by **72.9%** (554 -> 150) while sacrificing just 0.42 pp of fraud recall.
2. **Tune `R03` (24h Velocity Spend Spike):** At the current `$750` threshold, `R03` clips legitimate weekend shopping sprees (24.17% precision, 91 false declines). Shadow-mode sweeps show raising `min_24h_spend_usd` from **`$750` -> `$1,100`** eliminates all **91** false declines with **zero loss in fraud recall**, adding **+$3,229.74** in standalone net value and lifting precision to **100.00%**.
3. **Keep `R01`, `R02`, `R04`, `R05`:** All four targeted behavioral/identity rules achieve **78.70%–86.96% precision**, **<= 0.19% false-decline rate**, and strong positive leave-one-out marginal lift.

---

## BNPL Pay-in-4 Unit Economics & Governance Methodology

Every rule and stack configuration is evaluated in dollars rather than raw hit counts:

- **Avoided Fraud Loss (True Positive):**
  $$\text{Chargeback Saved}_i = \text{chargeback\_amount\_usd}_i + \$20.00 = (0.75 \times \text{order\_amount\_usd}_i) + \$20.00$$
  Reflecting Pay-in-4 exposure where 3 unpaid installments (`75%` loss ratio) plus a `$20.00` dispute/operations fee are avoided when fraud is blocked.
- **False-Decline Cost (False Positive):**
  $$\text{FD Cost}_i = (0.055 \times \text{order\_amount\_usd}_i) + \$18.00$$
  Capturing lost merchant discount margin (`5.5%` MDR) plus expected insulted-shopper LTV churn (`$18.00`), rounded to exact cents per transaction.
- **Net Economic Value:** $\text{Net Value} = \sum \text{Chargeback Saved} - \sum \text{FD Cost}$.
- **Leave-One-Out Marginal Lift:** For each rule $r$ in stack $S$, $\Delta \text{Net}(r) = \text{Net}(S) - \text{Net}(S \setminus \{r\})$, isolating each rule's unique dollar contribution after accounting for overlap with peer rules.
- **Governance Policy:**
  - `RETIRE`: Standalone net value $\le \$0$, OR false-decline rate $> 2.50\%$, OR non-accretive marginal lift ($\le \$0$) with precision $< 15\%$.
  - `TUNE`: Net-positive rule failing any `KEEP` guardrail (precision $< 50\%$, FD rate $> 0.80\%$, or marginal lift $< \$1,500$).
  - `KEEP`: Net-positive, precision $\ge 50\%$, FD rate $\le 0.80\%$, and marginal lift $\ge \$1,500$.

---

## Versioned SQL Rule Catalog (Zero Future Leakage)

All 6 rules live in [`src/shopper_risk_backtester/sql/`](src/shopper_risk_backtester/sql/) and execute directly in SQLite (`sqlite3`) using CTEs, `RANGE BETWEEN ... PRECEDING AND 1 PRECEDING` window frames over `unixepoch(event_ts)`, and strictly past-only temporal joins (`p.event_ts < t.event_ts`). Rolling lookbacks may read prior calibration history (Days 1–45) when scoring Day 46+, but **never** future timestamps (`>= t.event_ts`).

| Rule ID | Rule Name | SQL File | Temporal Mechanism | Default Parameters |
| :--- | :--- | :--- | :--- | :--- |
| **R01** | Card-Testing Burst (60m) | `r01_card_testing_burst.sql` | Past-only self-join (`p.event_ts < tc.event_ts`) | `max_ticket=$35`, `window=60m`, `min_prior=3`, `min_merchants=2` |
| **R02** | FPD Prepaid High-Ticket | `r02_fpd_prepaid_high_ticket.sql` | Past-only `COUNT(*) OVER (RANGE ... 1 PRECEDING)` | `acct_age<=14d`, `prepaid`, `amt>=$250`, `prior_tx<=2` |
| **R03** | 24h Velocity Spend Spike | `r03_velocity_spend_spike.sql` | Past-only `SUM/COUNT OVER (RANGE 86400..1 PRECEDING)` | `min_24h_spend=$750`, `min_prior_tx=2` |
| **R04** | Young Acct Geo/AVS Mismatch | `r04_geo_avs_mismatch_new_acct.sql` | Past-only `COUNT(*) OVER (RANGE ... 1 PRECEDING)` | `acct_age<=21d`, `avs=0`, `dist>=250km`, `amt>=$120` |
| **R05** | Shared Device Multi-Account (7d) | `r05_shared_device_multi_account.sql` | Past-only 7d self-join (`COUNT(DISTINCT shopper_id)`) | `lookback=7d`, `min_shoppers=3`, `amt>=$100` |
| **R06** | Legacy Late-Night High-Ticket | `r06_broad_late_night_high_ticket.sql` | Overnight hour filter (`23:00–04:59`) | `amt>=$200`, mainstream retail categories |

---

## Rule Scorecard (OOT Days 46–75)

Matches [reports/metrics.json](reports/metrics.json) exactly:

| Rule ID | Rule Name | Hits | Hit Rate | Precision | Recall | FPD Recall | FD Rate | CB Saved ($) | FD Cost ($) | Net Value ($) | Action |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| **R01** | Card-Testing Burst (60m) | 69 | 0.54% | 86.96% | 12.50% | 4.25% | 0.07% | $2,416.51 | $173.49 | $2,243.02 | **KEEP** |
| **R02** | FPD Prepaid High-Ticket | 122 | 0.95% | 83.61% | 21.25% | 31.37% | 0.16% | $46,939.14 | $707.17 | $46,231.97 | **KEEP** |
| **R03** | 24h Velocity Spend Spike | 120 | 0.94% | 24.17% | 6.04% | 8.82% | 0.74% | $12,198.21 | $3,229.74 | $8,968.47 | **TUNE** |
| **R04** | Young Acct Geo/AVS Mismatch | 108 | 0.84% | 78.70% | 17.71% | 15.36% | 0.19% | $36,167.03 | $692.81 | $35,474.22 | **KEEP** |
| **R05** | Shared Device Multi-Account (7d) | 53 | 0.41% | 86.79% | 9.58% | 10.13% | 0.06% | $16,529.95 | $184.83 | $16,345.12 | **KEEP** |
| **R06** | Legacy Late-Night High-Ticket | 438 | 3.42% | 6.39% | 5.83% | 8.50% | 3.33% | $11,835.44 | $17,204.66 | -$5,369.22 | **RETIRE** |

![Rule Net Value Scorecard](reports/figures/rule_net_value_scorecard.png)

---

## Leave-One-Out Marginal Lift & Overlap Diagnostics

| Rule ID | Standalone Hits | Unique Hits | Unique Share | Marginal Fraud Caught | Marginal False Declines | Marginal CB Saved ($) | Marginal FD Cost ($) | Marginal Net Value ($) | Stack Net w/o Rule ($) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **R01** | 69 | 69 | 100.00% | 60 | 9 | $2,416.51 | $173.49 | **$2,243.02** | $81,966.38 |
| **R02** | 122 | 92 | 75.41% | 72 | 20 | $33,099.73 | $707.17 | **$32,392.56** | $51,816.84 |
| **R03** | 120 | 112 | 93.33% | 27 | 85 | $11,303.25 | $3,015.17 | **$8,288.08** | $75,921.32 |
| **R04** | 108 | 91 | 84.26% | 68 | 23 | $27,757.30 | $692.81 | **$27,064.49** | $57,144.91 |
| **R05** | 53 | 40 | 75.47% | 33 | 7 | $11,885.82 | $184.83 | **$11,700.99** | $72,508.41 |
| **R06** | 438 | 406 | 92.69% | 2 | 404 | $658.82 | $16,990.09 | **-$16,331.27** | $100,540.67 |

![Marginal Lift and Pairwise Rule Overlap](reports/figures/marginal_lift_and_overlap.png)

---

## Shadow-Mode Threshold Sensitivity Frontier

Shadow sweeps evaluate candidate parameter values without altering live production decisions. For **`R03` (`min_24h_spend_usd`)**, raising the threshold from `$750` to `$1,100` eliminates 91 false declines while preserving all 29 fraud catches (`+$3,229.74` net value gain). For **`R02`** (`$250`) and **`R04`** (`250 km`), production defaults sit at the economic optimum. For **`R06`**, precision remains below `13.3%` even at `$650`, confirming full retirement is superior to tuning.

![Shadow-Mode Threshold Sensitivity Frontier](reports/figures/threshold_sensitivity_frontier.png)

---

## Automated Excel Decision Report Tour

Download or inspect the generated 5-sheet workbook directly: **[reports/shopper_risk_rule_audit.xlsx](reports/shopper_risk_rule_audit.xlsx)**

Generated automatically with `openpyxl`, formatted for direct review by Fraud Operations leadership:

1. **`Executive Summary`**: Styled 6-card KPI banner (OOT GMV, Baseline Fraud Loss, Active Stack Savings, Net Economic Value, Active FD Rate, Post-Governance Net Value), governance action table with color-coded badges, stack comparison table, and an embedded clustered **BarChart** comparing Standalone vs. Leave-One-Out Marginal Net Value.
2. **`Rule Scorecard`**: All 6 rules plus `ACTIVE`, `REC_STACK`, and `TUNED_REC` summary rows with currency/percentage formats, conditional green (`KEEP`) / amber (`TUNE`) / red (`RETIRE`) badges, frozen header row, and auto-fitted columns.
3. **`Marginal Lift & Overlap`**: Leave-one-out incremental value table paired with a color-scaled **Pairwise Jaccard Heatmap** and a **Shared Hit Count** matrix.
4. **`Threshold Sensitivity`**: Complete shadow-mode sweep grid across `R02`, `R03`, `R04`, and `R06` with highlighted production defaults plus embedded **BarChart** (Net Value `$`) and **LineChart** (False-Decline Rate `%`) for `R03`.
5. **`Flagged Case Sample`**: Top **50** highest-exposure flagged OOT transactions with triggered rule lists, auto-filter enabled, frozen header row, and blank analyst QA columns (`Analyst_Disposition`, `Review_Notes`).

---

## Repository Structure

```text
shopper-risk-rule-backtester/
├── pyproject.toml
├── run_pipeline.py
├── README.md
├── src/shopper_risk_backtester/
│   ├── config.py
│   ├── data_generator.py
│   ├── sql_engine.py
│   ├── backtester.py
│   ├── excel_reporter.py
│   ├── reporting.py
│   ├── pipeline.py
│   └── sql/
│       ├── r01_card_testing_burst.sql
│       ├── r02_fpd_prepaid_high_ticket.sql
│       ├── r03_velocity_spend_spike.sql
│       ├── r04_geo_avs_mismatch_new_acct.sql
│       ├── r05_shared_device_multi_account.sql
│       └── r06_broad_late_night_high_ticket.sql
├── reports/
│   ├── metrics.json
│   ├── shopper_risk_rule_audit.xlsx
│   └── figures/
│       ├── rule_net_value_scorecard.png
│       ├── marginal_lift_and_overlap.png
│       └── threshold_sensitivity_frontier.png
└── tests/
    ├── test_determinism_and_data.py
    ├── test_sql_leakage.py
    ├── test_economics_and_governance.py
    └── test_excel_and_pipeline.py
```

---

## Quickstart

Zero binary database dependencies — runs entirely on Python stdlib `sqlite3` plus `numpy`, `pandas`, `matplotlib`, and `openpyxl`.

```bash
# 1. Clone the repository
git clone https://github.com/trickstertrick/shopper-risk-rule-backtester.git
cd shopper-risk-rule-backtester

# 2. Install package and test dependencies
pip install -e ".[dev]"

# 3. Run the deterministic end-to-end backtest & report generator (SEED=42)
python run_pipeline.py

# 4. Execute the full verification test suite (determinism, zero SQL leakage, economics, Excel QA)
pytest -v
```

---

## BNPL Fraud & Shopper Risk Portfolio Suite

Part of a 3-project end-to-end BNPL Fraud & Shopper Risk engineering portfolio:

| Repository | Focus Area |
| :--- | :--- |
| **[`bnpl-fraud-triage-engine`](https://github.com/trickstertrick/bnpl-fraud-triage-engine)** | Real-Time BNPL Fraud Scoring, Cost-Sensitive Thresholding & Triage Queue Optimization |
| **[`bnpl-ato-graph-detector`](https://github.com/trickstertrick/bnpl-ato-graph-detector)** | Account Takeover (ATO) & Fraud Ring Detection via Entity-Resolution Graphs |
| **[`shopper-risk-rule-backtester`](https://github.com/trickstertrick/shopper-risk-rule-backtester)** *(this repo)* | SQL Rule Backtesting, Leave-One-Out Marginal Lift & Automated Excel Audit Report |

---

## Author

**Yusuf Ercan** — B.S. Statistics, Yıldız Technical University  
GitHub: [https://github.com/trickstertrick](https://github.com/trickstertrick)
