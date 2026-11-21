-- A single outgoing amount that is large in absolute terms and large versus
-- that account's own median. Does not read ground_truth.
insert into alerts (rule_name, subject_type, subject_id, window_start, window_end, score, evidence)
select
    'unusual_amount',
    'account',
    t.src_account_id,
    t.ts,
    t.ts,
    t.amount,
    jsonb_build_object(
        'tx_id', t.tx_id,
        'tx_type', t.tx_type,
        'amount', t.amount,
        'account_median', round(stats.median_amount::numeric, 2)
    )
from transactions t
join (
    select
        src_account_id,
        percentile_cont(0.5) within group (order by amount) as median_amount
    from transactions
    where src_account_id is not null
    group by src_account_id
) stats on stats.src_account_id = t.src_account_id
where t.src_account_id is not null
  and t.amount >= (select param_value from rule_parameters where param_name = 'unusual_amount_min')
  and t.amount >= stats.median_amount * (
      select param_value from rule_parameters where param_name = 'unusual_amount_median_multiple'
  );
