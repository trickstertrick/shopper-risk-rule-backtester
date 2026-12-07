-- Rule R01: Card-Testing Burst (60-minute rolling multi-merchant small-ticket attempts)
-- Uses a strictly past-only temporal self-join (p.event_ts < tc.event_ts) to prevent future leakage.
WITH target_candidates AS (
    SELECT
        t.tx_id,
        t.shopper_id,
        t.merchant_id,
        t.event_ts,
        t.order_amount_usd
    FROM transactions AS t
    WHERE t.event_ts >= :eval_start_ts
      AND t.event_ts <= :eval_end_ts
      AND t.order_amount_usd <= :max_ticket
),
prior_small_activity AS (
    SELECT
        tc.tx_id,
        COUNT(p.tx_id) AS prior_small_tx_count,
        COUNT(DISTINCT CASE WHEN p.merchant_id != tc.merchant_id THEN p.merchant_id END) + 1
            AS distinct_merchants_incl_curr
    FROM target_candidates AS tc
    INNER JOIN transactions AS p
        ON p.shopper_id = tc.shopper_id
       AND p.order_amount_usd <= :max_ticket
       AND p.event_ts < tc.event_ts
       AND p.event_ts >= datetime(tc.event_ts, '-' || :window_minutes || ' minutes')
    GROUP BY tc.tx_id
)
SELECT
    psa.tx_id
FROM prior_small_activity AS psa
WHERE psa.prior_small_tx_count >= :min_prior_small_tx
  AND psa.distinct_merchants_incl_curr >= :min_distinct_merchants
ORDER BY psa.tx_id;
