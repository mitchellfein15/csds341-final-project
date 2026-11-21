-- Outgoing transactions from one account inside a single clock hour.
-- Does not read ground_truth.
insert into alerts (rule_name, subject_type, subject_id, window_start, window_end, score, evidence)
select
    'high_frequency',
    'account',
    src_account_id,
    window_start,
    window_start + interval '1 hour',
    tx_count,
    jsonb_build_object('tx_count', tx_count, 'window_hours', 1)
from (
    select
        src_account_id,
        date_trunc('hour', ts) as window_start,
        count(*) as tx_count
    from transactions
    where src_account_id is not null
    group by src_account_id, date_trunc('hour', ts)
    having count(*) >= (
        select param_value from rule_parameters where param_name = 'frequency_min_tx'
    )
) bursts;
