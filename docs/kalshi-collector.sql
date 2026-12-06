-- Data actually archived, grouped by event kind and capture run.
SELECT capture_run_id, observation_type, count(*) AS rows,
       count(source_ts_ns) AS exchange_times, count(received_at_ns) AS receipts
FROM observations
GROUP BY ALL
ORDER BY capture_run_id, observation_type;

-- Quote examples as observed. Do not carry WS quotes across connection gaps.
SELECT o.instrument_id, o.received_at_ns, o.source_seq, b.event_type,
       b.best_yes_bid, b.best_yes_ask, b.yes_bid_size, b.yes_ask_size
FROM book_events b
JOIN observations o USING (observation_id)
ORDER BY o.received_at_ns DESC, o.ingest_ordinal DESC
LIMIT 5;

-- Accepted trades. Stable native IDs are reconciled before writing.
SELECT o.instrument_id, count(*) AS trades, count(DISTINCT t.trade_id) AS distinct_trades,
       min(o.source_ts_ns) AS first_exchange_ns, max(o.source_ts_ns) AS last_exchange_ns
FROM trades t
JOIN observations o USING (observation_id)
GROUP BY o.instrument_id;

-- Official payout and settlement benchmark are separate fields.
SELECT o.instrument_id, s.status, s.outcome_id, s.official_value, s.settlement_payout,
       s.finalized_at_ns, o.received_at_ns
FROM settlements s
JOIN observations o USING (observation_id)
WHERE s.complete
ORDER BY o.received_at_ns DESC
LIMIT 10;
