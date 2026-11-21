-- Accounts that sit on a short, similar-amount transfer cycle.
-- Does not read ground_truth.
insert into alerts (rule_name, subject_type, subject_id, window_start, window_end, score, evidence)
select distinct on (account_id)
    'cycle',
    'account',
    account_id,
    opened_at,
    closed_at,
    greatest(amount_a, amount_b, amount_c),
    jsonb_build_object(
        'members', jsonb_build_array(member_a, member_b, member_c),
        'amounts', jsonb_build_array(amount_a, amount_b, amount_c)
    )
from (
    select member_a as account_id, member_a, member_b, member_c,
           amount_a, amount_b, amount_c, opened_at, closed_at
    from cycle_memberships()
    union all
    select member_b, member_a, member_b, member_c,
           amount_a, amount_b, amount_c, opened_at, closed_at
    from cycle_memberships()
    union all
    select member_c, member_a, member_b, member_c,
           amount_a, amount_b, amount_c, opened_at, closed_at
    from cycle_memberships()
) members
order by account_id, opened_at;
