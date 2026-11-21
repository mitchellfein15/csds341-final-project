-- Accounts whose counterparties also transact with each other.
-- Does not read ground_truth.
insert into alerts (rule_name, subject_type, subject_id, window_start, window_end, score, evidence)
select
    'dense_group',
    'account',
    account_id,
    null,
    null,
    clustering,
    jsonb_build_object('degree', degree, 'clustering', clustering)
from dense_group_accounts();
