-- Similar-amount 3-cycles that include one account.
-- In psql: \set account_id 123

select member_a, member_b, member_c, amount_a, amount_b, amount_c, opened_at, closed_at
from cycle_memberships()
where member_a = :account_id
   or member_b = :account_id
   or member_c = :account_id
order by opened_at, member_a, member_b, member_c;
