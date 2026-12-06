-- One row per physical input line, with archived failures and duplicates.
SELECT disposition, count(*) AS input_lines
FROM raw_records
GROUP BY disposition
ORDER BY disposition;

-- Compare recorded book slots against the market's expected capture window.
SELECT m.instrument_id, i.expected_book_slots,
       count(DISTINCT o.scheduled_at_ns) FILTER (
           WHERE o.scheduled_at_ns >= i.book_start_at_ns
             AND o.scheduled_at_ns < i.close_at_ns
             AND (o.scheduled_at_ns - i.book_start_at_ns) % 1000000000 = 0
             AND o.received_at_ns >= o.scheduled_at_ns
             AND o.received_at_ns < i.close_at_ns
       ) AS observed_book_slots
FROM instrument_versions i
JOIN observations m USING (observation_id)
LEFT JOIN observations o ON o.instrument_id = m.instrument_id
  AND o.capture_run_id = m.capture_run_id AND o.observation_type = 'book_snapshot'
GROUP BY m.instrument_id, i.expected_book_slots
ORDER BY m.instrument_id;

-- E1 publishes Kalshi bid levels. For this binary contract, NO bid implies YES ask.
SELECT o.scheduled_at_ns,
       max(level.price) FILTER (WHERE level.outcome_id = 'yes') AS yes_bid,
       CAST(1 AS DECIMAL(38,18)) - max(level.price) FILTER (WHERE level.outcome_id = 'no') AS yes_ask
FROM book_events b
JOIN observations o USING (observation_id)
LEFT JOIN UNNEST(b.levels) AS l(level) ON true
GROUP BY o.scheduled_at_ns
ORDER BY o.scheduled_at_ns
LIMIT 3;

-- The finalized settlement separates upstream finalization from local receipt.
SELECT o.instrument_id, s.outcome_id, s.benchmark_id, s.official_value,
       s.finalized_at_ns, o.received_at_ns, s.received_after_deadline
FROM settlements s
JOIN observations o USING (observation_id)
WHERE s.complete
ORDER BY o.received_at_ns;

-- Compare underlying source observations in the same scheduled capture slots.
WITH capture_window AS (
    SELECT min(book_start_at_ns) AS start_ns, max(close_at_ns) AS close_ns
    FROM instrument_versions
)
SELECT o.provider_id, count(*) AS samples, count(e.value) AS values_present,
       count(o.source_ts_ns) AS source_times_present, count(o.received_at_ns) AS receipts_present
FROM external_observations e
JOIN observations o USING (observation_id)
CROSS JOIN capture_window w
WHERE o.scheduled_at_ns >= w.start_ns AND o.scheduled_at_ns < w.close_ns
GROUP BY o.provider_id
ORDER BY o.provider_id;
