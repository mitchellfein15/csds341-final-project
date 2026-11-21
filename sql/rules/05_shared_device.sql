-- A device used by more accounts than benign household or workplace sharing.
-- Does not read ground_truth.
insert into alerts (rule_name, subject_type, subject_id, window_start, window_end, score, evidence)
select
    'shared_device',
    'device',
    device_id,
    min(first_seen),
    max(last_seen),
    count(distinct account_id),
    jsonb_build_object(
        'account_count', count(distinct account_id),
        'account_ids', jsonb_agg(account_id order by account_id)
    )
from account_devices
group by device_id
having count(distinct account_id) >= (
    select param_value from rule_parameters where param_name = 'shared_device_min_accounts'
);
