-- Rule R05: Shared Device Multi-Account Ring (Trailing 7-Day Window)
-- Uses a strictly past-only temporal self-join (p.event_ts < tt.event_ts) counting distinct
-- prior shopper accounts linked to the same device_id within the trailing lookback window.
WITH target_tx AS (
    SELECT
        t.tx_id,
        t.shopper_id,
        t.device_id,
        t.event_ts,
        t.order_amount_usd
    FROM transactions AS t
    WHERE t.event_ts >= :eval_start_ts
      AND t.event_ts <= :eval_end_ts
      AND t.order_amount_usd >= :min_order_amount
),
device_linkage AS (
    SELECT
        tt.tx_id,
        COUNT(DISTINCT p.shopper_id) + 1 AS distinct_shoppers_7d
    FROM target_tx AS tt
    INNER JOIN transactions AS p
        ON p.device_id = tt.device_id
       AND p.shopper_id != tt.shopper_id
       AND p.event_ts < tt.event_ts
       AND p.event_ts >= datetime(tt.event_ts, '-' || :lookback_days || ' days')
    GROUP BY tt.tx_id
)
SELECT
    dl.tx_id
FROM device_linkage AS dl
WHERE dl.distinct_shoppers_7d >= :min_distinct_shoppers
ORDER BY dl.tx_id;
