-- Many distinct accounts transfer a large amount into one account inside a day.
-- Does not read ground_truth.
insert into alerts (rule_name, subject_type, subject_id, window_start, window_end, score, evidence)
select
    'fan_in',
    'account',
    dst_account_id,
    window_start,
    window_start + make_interval(hours => (
        select param_value from rule_parameters where param_name = 'fanin_window_hours'
    )::integer),
    source_count,
    jsonb_build_object(
        'distinct_sources', source_count,
        'total_amount', total_amount,
        'first_ts', first_ts,
        'last_ts', last_ts
    )
from (
    select
        dst_account_id,
        window_start,
        count(distinct src_account_id) as source_count,
        sum(amount) as total_amount,
        min(ts) as first_ts,
        max(ts) as last_ts
    from (
        select
            src_account_id,
            dst_account_id,
            amount,
            ts,
            date_bin(
                make_interval(hours => (
                    select param_value from rule_parameters where param_name = 'fanin_window_hours'
                )::integer),
                ts,
                timestamptz '2024-01-01+00'
            ) as window_start
        from transfer_edges
        where amount >= (
            select param_value from rule_parameters where param_name = 'fanin_min_amount'
        )
    ) large_inbound
    group by dst_account_id, window_start
    having count(distinct src_account_id) >= (
        select param_value from rule_parameters where param_name = 'fanin_min_sources'
    )
) mules;
