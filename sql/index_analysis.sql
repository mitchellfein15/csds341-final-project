-- Supplementary physical design and index analysis, all five queries are read only.
-- Run after loading the full dataset and creating the secondary indexes.

-- 1. Storage occupied by each secondary index.
SELECT
    tablename,
    indexname,
    pg_relation_size(indexname::regclass) AS size_bytes,
    pg_size_pretty(pg_relation_size(indexname::regclass)) AS index_size
FROM pg_indexes
WHERE schemaname = 'public'
  AND indexname IN (
      'tx_src_ts_idx',
      'tx_dst_ts_idx',
      'tx_type_ts_idx',
      'account_devices_device_idx',
      'alerts_subject_idx'
  )
ORDER BY size_bytes DESC;

-- Combined storage occupied by the five secondary indexes.
SELECT
    COUNT(*) AS indexes_found,
    SUM(pg_relation_size(indexname::regclass))::bigint AS total_size_bytes,
    pg_size_pretty(
        SUM(pg_relation_size(indexname::regclass))::bigint
    ) AS total_secondary_index_size
FROM pg_indexes
WHERE schemaname = 'public'
  AND indexname IN (
      'tx_src_ts_idx',
      'tx_dst_ts_idx',
      'tx_type_ts_idx',
      'account_devices_device_idx',
      'alerts_subject_idx'
  );

-- Execution plan for the 25 most recent outgoing transactions.
EXPLAIN (ANALYZE, BUFFERS)
SELECT tx_id, ts, tx_type, amount
FROM transactions
WHERE src_account_id = 46161
ORDER BY ts DESC
LIMIT 25;

-- Execution plan for alerts associated with the same account.
EXPLAIN (ANALYZE, BUFFERS)
SELECT alert_id, rule_name, score
FROM alerts
WHERE subject_type = 'account'
  AND subject_id = 46161
ORDER BY score DESC;

-- Index storage relative to table storage (includes primary key indexes).
SELECT
    relname AS table_name,
    pg_size_pretty(pg_table_size(relid)) AS table_size,
    pg_size_pretty(pg_indexes_size(relid)) AS total_index_size,
    pg_size_pretty(pg_total_relation_size(relid)) AS total_size,
    ROUND(100.0 * pg_indexes_size(relid) / NULLIF(pg_table_size(relid), 0), 2) AS index_to_table_pct
FROM pg_stat_user_tables
WHERE schemaname = 'public'
  AND relname IN (
      'transactions',
      'account_devices',
      'alerts'
  )
ORDER BY pg_total_relation_size(relid) DESC;
