-- Repeated transfers tucked just under a reporting threshold.
-- Does not read ground_truth.
insert into alerts (rule_name, subject_type, subject_id, window_start, window_end, score, evidence)
select
    'structuring',
    'account',
    src_account_id,
    window_start,
    window_start + make_interval(hours => (
        select param_value from rule_parameters where param_name = 'structuring_window_hours'
    )::integer),
    tx_count,
    jsonb_build_object(
        'tx_count', tx_count,
        'total_amount', total_amount,
        'min_amount', min_amount,
        'max_amount', max_amount
    )
from (
    select
        src_account_id,
        window_start,
        count(*) as tx_count,
        sum(amount) as total_amount,
        min(amount) as min_amount,
        max(amount) as max_amount
    from (
        select
            src_account_id,
            amount,
            date_bin(
                make_interval(hours => (
                    select param_value from rule_parameters where param_name = 'structuring_window_hours'
                )::integer),
                ts,
                timestamptz '2024-01-01+00'
            ) as window_start
        from transactions
        where tx_type = 'TRANSFER'
          and amount >= (select param_value from rule_parameters where param_name = 'structuring_low')
          and amount < (select param_value from rule_parameters where param_name = 'structuring_high')
    ) under_threshold
    group by src_account_id, window_start
    having count(*) >= (
        select param_value from rule_parameters where param_name = 'structuring_min_count'
    )
) structured;
