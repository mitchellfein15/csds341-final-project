-- Other accounts that used a device this account also used.
-- In psql: \set account_id 123

select
    ad.device_id,
    cohort.account_id as other_account_id,
    cohort.use_count,
    cohort.first_seen,
    cohort.last_seen
from account_devices ad
join account_devices cohort on cohort.device_id = ad.device_id
where ad.account_id = :account_id
order by ad.device_id, cohort.account_id;
