-- PaySim-shaped fraud: a large transfer lands, then the account is cashed out to zero.
-- Does not read ground_truth.
insert into alerts (rule_name, subject_type, subject_id, window_start, window_end, score, evidence)
select
    'rapid_cashout',
    'account',
    cash.src_account_id,
    inbound.first_ts,
    cash.ts,
    cash.amount,
    jsonb_build_object(
        'cashout_tx_id', cash.tx_id,
        'cashout_amount', cash.amount,
        'inbound_count', inbound.n_transfers,
        'inbound_amount', inbound.total_amount,
        'balance_after', cash.src_balance_after
    )
from transactions cash
join lateral (
    select
        count(*) as n_transfers,
        sum(t.amount) as total_amount,
        min(t.ts) as first_ts
    from transfer_edges t
    where t.dst_account_id = cash.src_account_id
      and t.ts <= cash.ts
      and t.ts >= cash.ts - make_interval(hours => (
          select param_value from rule_parameters where param_name = 'rapid_cashout_window_hours'
      )::integer)
      and t.amount >= (
          select param_value from rule_parameters where param_name = 'rapid_cashout_min_transfer'
      )
) inbound on inbound.n_transfers > 0
where cash.tx_type = 'CASH_OUT'
  and cash.src_balance_after = 0
  and cash.amount >= (
      select param_value from rule_parameters where param_name = 'rapid_cashout_min_amount'
  );
