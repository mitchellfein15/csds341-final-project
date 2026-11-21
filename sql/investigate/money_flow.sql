-- Directed transfer reachability from one account.
-- In psql: \set account_id 123   \set max_hops 3

select account_id, depth
from accounts_within_hops(:account_id, :max_hops)
order by depth, account_id;
