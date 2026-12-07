-- Rule R06: Legacy Broad Late-Night High-Ticket Heuristic (RETIRE Candidate)
-- Intentionally over-broad legacy rule flagging overnight high-ticket orders across mainstream
-- retail categories without velocity, device, or identity corroboration.
WITH overnight_orders AS (
    SELECT
        t.tx_id,
        t.event_ts,
        CAST(strftime('%H', t.event_ts) AS INTEGER) AS event_hour,
        t.order_amount_usd,
        t.merchant_category
    FROM transactions AS t
    WHERE t.event_ts >= :eval_start_ts
      AND t.event_ts <= :eval_end_ts
)
SELECT
    o.tx_id
FROM overnight_orders AS o
WHERE o.event_hour IN (23, 0, 1, 2, 3, 4)
  AND o.order_amount_usd >= :min_order_amount
  AND o.merchant_category IN ('apparel', 'home_goods', 'beauty', 'electronics')
ORDER BY o.tx_id;
