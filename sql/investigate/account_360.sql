-- Account 360. In psql: \set account_id 123
-- Profile, recent activity, counterparties, devices, and open alerts.

select
    a.account_id,
    a.account_type,
    a.status,
    a.opened_at,
    c.customer_id,
    c.full_name,
    c.region
from accounts a
join customers c on c.customer_id = a.customer_id
where a.account_id = :account_id;

select
    tx_id,
    ts,
    tx_type,
    amount,
    src_account_id,
    dst_account_id,
    merchant_id,
    device_id,
    src_balance_before,
    src_balance_after,
    dst_balance_before,
    dst_balance_after
from transactions
where src_account_id = :account_id
   or dst_account_id = :account_id
order by ts desc
limit 25;

with flows as (
    select dst_account_id as counterparty_account_id, amount
    from transactions
    where src_account_id = :account_id
      and tx_type = 'TRANSFER'

    union all

    select src_account_id as counterparty_account_id, amount
    from transactions
    where dst_account_id = :account_id
      and tx_type = 'TRANSFER'
)
select
    counterparty_account_id,
    count(*) as tx_count,
    sum(amount) as total_amount
from flows
group by counterparty_account_id
order by total_amount desc, counterparty_account_id
limit 20;

select
    d.device_id,
    d.device_type,
    ad.use_count,
    ad.first_seen,
    ad.last_seen
from account_devices ad
join devices d on d.device_id = ad.device_id
where ad.account_id = :account_id
order by ad.use_count desc, d.device_id;

select alert_id, rule_name, score, window_start, window_end, evidence
from alerts
where subject_type = 'account'
  and subject_id = :account_id
order by score desc, alert_id;
