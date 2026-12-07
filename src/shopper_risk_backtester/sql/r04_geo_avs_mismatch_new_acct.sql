-- Rule R04: Young Account Geo / AVS Mismatch
-- Flags new accounts with AVS failure and elevated shipping-to-billing distance, confirming
-- limited prior history via a strictly past-only SQLite window function.
WITH enriched_orders AS (
    SELECT
        t.tx_id,
        t.event_ts,
        t.account_age_days,
        t.avs_match,
        t.shipping_billing_dist_km,
        t.order_amount_usd,
        COUNT(*) OVER (
            PARTITION BY t.shopper_id
            ORDER BY unixepoch(t.event_ts)
            RANGE BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
        ) AS prior_tx_count
    FROM transactions AS t
    WHERE t.event_ts <= :eval_end_ts
)
SELECT
    e.tx_id
FROM enriched_orders AS e
WHERE e.event_ts >= :eval_start_ts
  AND e.event_ts <= :eval_end_ts
  AND e.account_age_days <= :max_account_age_days
  AND e.avs_match = 0
  AND e.shipping_billing_dist_km >= :min_dist_km
  AND e.order_amount_usd >= :min_order_amount
  AND e.prior_tx_count <= :max_prior_tx
ORDER BY e.tx_id;
