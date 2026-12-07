-- Rule R03: 24-Hour Cumulative Spend Velocity Spike
-- Uses SQLite RANGE window functions over unixepoch(event_ts) strictly excluding current and future
-- timestamps (RANGE BETWEEN 86400 PRECEDING AND 1 PRECEDING) for zero leakage.
WITH rolling_24h AS (
    SELECT
        t.tx_id,
        t.event_ts,
        t.order_amount_usd,
        COALESCE(
            SUM(t.order_amount_usd) OVER (
                PARTITION BY t.shopper_id
                ORDER BY unixepoch(t.event_ts)
                RANGE BETWEEN 86400 PRECEDING AND 1 PRECEDING
            ),
            0.0
        ) AS prior_24h_spend_usd,
        COUNT(*) OVER (
            PARTITION BY t.shopper_id
            ORDER BY unixepoch(t.event_ts)
            RANGE BETWEEN 86400 PRECEDING AND 1 PRECEDING
        ) AS prior_24h_tx_count
    FROM transactions AS t
    WHERE t.event_ts <= :eval_end_ts
)
SELECT
    r.tx_id
FROM rolling_24h AS r
WHERE r.event_ts >= :eval_start_ts
  AND r.event_ts <= :eval_end_ts
  AND r.prior_24h_tx_count >= :min_prior_tx_count
  AND (r.prior_24h_spend_usd + r.order_amount_usd) >= :min_24h_spend_usd
ORDER BY r.tx_id;
