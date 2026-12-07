-- Rule R02: First-Payment Default (FPD) — New Account + Prepaid Card + High-Ticket Electronics/Digital
-- Uses a strictly past-only SQLite window frame (RANGE BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING)
-- over unixepoch(event_ts) to ensure zero future leakage.
WITH shopper_history AS (
    SELECT
        t.tx_id,
        t.event_ts,
        t.account_age_days,
        t.card_type,
        t.order_amount_usd,
        t.merchant_category,
        COUNT(*) OVER (
            PARTITION BY t.shopper_id
            ORDER BY unixepoch(t.event_ts)
            RANGE BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
        ) AS prior_tx_count
    FROM transactions AS t
    WHERE t.event_ts <= :eval_end_ts
)
SELECT
    sh.tx_id
FROM shopper_history AS sh
WHERE sh.event_ts >= :eval_start_ts
  AND sh.event_ts <= :eval_end_ts
  AND sh.account_age_days <= :max_account_age_days
  AND sh.card_type = 'prepaid'
  AND sh.order_amount_usd >= :min_order_amount
  AND sh.merchant_category IN ('electronics', 'digital_goods', 'luxury_accessories')
  AND sh.prior_tx_count <= :max_prior_tx
ORDER BY sh.tx_id;
