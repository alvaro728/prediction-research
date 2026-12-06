-- Read a polymarket.official_poc Parquet version. Every observation carries
-- source_ts_ns (null only when the feed has no event time) and received_at_ns.

SELECT observation_type,
       count(*) AS rows,
       count(source_ts_ns) AS source_times,
       count(received_at_ns) AS receipts
FROM observations
GROUP BY observation_type
ORDER BY observation_type;

SELECT m.question, m.fee_rate, m.fee_type, m.liquidity, m.spread,
       o.source_ts_ns, o.received_at_ns
FROM markets m
JOIN observations o USING (observation_id)
ORDER BY o.received_at_ns
LIMIT 5;

SELECT t.side, t.price, t.size, t.taker_only_request,
       o.source_ts_kind, o.source_ts_ns, o.received_at_ns
FROM trades t
JOIN observations o USING (observation_id)
ORDER BY o.source_ts_ns;

SELECT p.price, p.resolution_seconds, o.source_ts_ns, o.received_at_ns
FROM prices p
JOIN observations o USING (observation_id)
ORDER BY o.source_ts_ns
LIMIT 5;

SELECT b.event_type, b.n_bids, b.n_asks, b.best_bid, b.best_ask, o.received_at_ns
FROM book_events b
JOIN observations o USING (observation_id)
ORDER BY o.received_at_ns;
