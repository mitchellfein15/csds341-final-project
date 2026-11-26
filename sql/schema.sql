-- Transaction and entity risk warehouse.
-- Reloading this file drops every object in the public schema of the local risk database.

set timezone to 'UTC';

drop schema if exists public cascade;
create schema public;
grant all on schema public to public;

-- People who own one or two accounts.
create table customers (
    customer_id bigint primary key,
    full_name text not null,
    region text not null,
    created_at timestamptz not null
);

-- An account is the endpoint of a PaySim-style cash or transfer event.
create table accounts (
    account_id bigint primary key,
    customer_id bigint not null references customers (customer_id),
    account_type text not null check (account_type in ('mobile_money', 'checking')),
    opened_at timestamptz not null,
    status text not null check (status in ('open', 'closed'))
);

create table devices (
    device_id bigint primary key,
    device_type text not null check (device_type in ('phone', 'tablet', 'desktop')),
    first_seen timestamptz not null
);

-- Observed use of a device by an account. The primary key answers "which devices
-- did this account use?". A secondary index on device_id answers the sharing question.
create table account_devices (
    account_id bigint not null references accounts (account_id),
    device_id bigint not null references devices (device_id),
    first_seen timestamptz not null,
    last_seen timestamptz not null,
    use_count integer not null check (use_count > 0),
    primary key (account_id, device_id),
    check (last_seen >= first_seen)
);

create table merchants (
    merchant_id bigint primary key,
    merchant_name text not null,
    category text not null,
    risk_tier text not null check (risk_tier in ('low', 'medium', 'high'))
);

-- One row per movement of money. Before/after balances are facts about that
-- moment (the PaySim fraud signal), not a substitute for a current-balance column.
create table transactions (
    tx_id bigint primary key,
    ts timestamptz not null,
    step integer not null check (step >= 0),
    tx_type text not null check (tx_type in ('CASH_IN', 'CASH_OUT', 'DEBIT', 'PAYMENT', 'TRANSFER')),
    amount numeric(18, 2) not null check (amount > 0),
    src_account_id bigint references accounts (account_id),
    dst_account_id bigint references accounts (account_id),
    merchant_id bigint references merchants (merchant_id),
    device_id bigint references devices (device_id),
    src_balance_before numeric(18, 2),
    src_balance_after numeric(18, 2),
    dst_balance_before numeric(18, 2),
    dst_balance_after numeric(18, 2),
    constraint transactions_balances_nonnegative check (
        (src_balance_before is null or src_balance_before >= 0)
        and (src_balance_after is null or src_balance_after >= 0)
        and (dst_balance_before is null or dst_balance_before >= 0)
        and (dst_balance_after is null or dst_balance_after >= 0)
    ),
    constraint transactions_endpoints_chk check (
        (
            tx_type = 'CASH_IN'
            and src_account_id is null
            and dst_account_id is not null
            and merchant_id is null
        )
        or (
            tx_type = 'CASH_OUT'
            and src_account_id is not null
            and dst_account_id is null
            and merchant_id is null
        )
        or (
            tx_type = 'DEBIT'
            and src_account_id is not null
            and dst_account_id is null
            and merchant_id is null
        )
        or (
            tx_type = 'PAYMENT'
            and src_account_id is not null
            and dst_account_id is null
            and merchant_id is not null
        )
        or (
            tx_type = 'TRANSFER'
            and src_account_id is not null
            and dst_account_id is not null
            and merchant_id is null
            and src_account_id <> dst_account_id
        )
    )
);

-- Tunable thresholds. Detection SQL reads this table and does not read ground_truth.
create table rule_parameters (
    param_name text primary key,
    param_value numeric not null
);

create table alerts (
    alert_id bigint generated always as identity primary key,
    rule_name text not null,
    subject_type text not null check (subject_type in ('account', 'device')),
    subject_id bigint not null,
    window_start timestamptz,
    window_end timestamptz,
    score numeric(12, 4) not null,
    evidence jsonb not null,
    created_at timestamptz not null default now()
);

-- Planted scenarios and benign shared-device controls. Evaluation only.
create table ground_truth (
    scenario_id integer not null,
    pattern text not null,
    entity_type text not null check (entity_type in ('account', 'device')),
    entity_id bigint not null,
    role text not null,
    primary key (scenario_id, pattern, entity_type, entity_id, role)
);

-- One undirected transfer relationship. Dense-group detection joins this table
-- instead of collapsing transactions on every rule run.
create table undirected_transfer (
    a bigint not null references accounts (account_id),
    b bigint not null references accounts (account_id),
    primary key (a, b),
    check (a < b)
);

create or replace function add_undirected_transfer_edges()
returns trigger
language plpgsql
as $$
begin
    insert into undirected_transfer (a, b)
    select distinct
        least(t.src_account_id, t.dst_account_id),
        greatest(t.src_account_id, t.dst_account_id)
    from inserted_transactions t
    where t.tx_type = 'TRANSFER'
    on conflict (a, b) do nothing;

    return null;
end;
$$;

create trigger maintain_undirected_transfer
after insert on transactions
referencing new table as inserted_transactions
for each statement
execute function add_undirected_transfer_edges();

create view transfer_edges as
select
    tx_id,
    ts,
    step,
    src_account_id,
    dst_account_id,
    amount,
    device_id,
    src_balance_before,
    src_balance_after,
    dst_balance_before,
    dst_balance_after
from transactions
where tx_type = 'TRANSFER';

-- Accounts reachable by a directed transfer path of length 1..max_hops.
-- Parallel transfer rows do not add nodes beyond the distinct-edge reachability set.
create or replace function accounts_within_hops(seed bigint, max_hops integer)
returns table (
    account_id bigint,
    depth integer
)
language sql
stable
as $$
    with recursive walk as (
        select
            t.dst_account_id as account_id,
            1 as depth,
            array[seed, t.dst_account_id] as path
        from transactions t
        where t.tx_type = 'TRANSFER'
          and t.src_account_id = seed
          and max_hops >= 1
        union all
        select
            t.dst_account_id,
            w.depth + 1,
            w.path || t.dst_account_id
        from walk w
        join transactions t
          on t.tx_type = 'TRANSFER'
         and t.src_account_id = w.account_id
        where w.depth < max_hops
          and not t.dst_account_id = any (w.path)
    )
    select walk.account_id, min(walk.depth)::integer as depth
    from walk
    group by walk.account_id;
$$;

-- Directed 3-cycles whose amounts are similar and whose edges fall in one window.
-- Each planted cycle is returned once, following increasing timestamps.
create or replace function cycle_memberships()
returns table (
    member_a bigint,
    member_b bigint,
    member_c bigint,
    amount_a numeric,
    amount_b numeric,
    amount_c numeric,
    opened_at timestamptz,
    closed_at timestamptz
)
language sql
stable
as $$
    with params as (
        select
            (select param_value from rule_parameters where param_name = 'cycle_min_amount') as min_amount,
            (select param_value from rule_parameters where param_name = 'cycle_window_hours')::integer as window_hours,
            (select param_value from rule_parameters where param_name = 'cycle_amount_ratio') as ratio
    ),
    edges as (
        select
            t.src_account_id as src,
            t.dst_account_id as dst,
            t.amount,
            t.ts
        from transactions t
        cross join params p
        where t.tx_type = 'TRANSFER'
          and t.amount >= p.min_amount
    )
    select
        a.src,
        a.dst,
        b.dst,
        a.amount,
        b.amount,
        c.amount,
        a.ts,
        c.ts
    from edges a
    join edges b
      on b.src = a.dst
     and b.ts >= a.ts
    join edges c
      on c.src = b.dst
     and c.dst = a.src
     and c.ts >= b.ts
    cross join params p
    where b.ts <= a.ts + make_interval(hours => p.window_hours)
      and c.ts <= a.ts + make_interval(hours => p.window_hours)
      and a.src <> b.dst
      and a.dst <> b.dst
      and a.amount between b.amount / p.ratio and b.amount * p.ratio
      and b.amount between c.amount / p.ratio and c.amount * p.ratio
      and c.amount between a.amount / p.ratio and a.amount * p.ratio;
$$;

-- Accounts whose transfer neighborhood is almost a clique.
-- Clustering uses the undirected simple graph: 2T / (d * (d - 1)).
create or replace function dense_group_accounts()
returns table (
    account_id bigint,
    degree integer,
    clustering numeric
)
language sql
stable
as $$
    with params as (
        select
            (select param_value from rule_parameters where param_name = 'dense_min_degree')::integer as min_degree,
            (select param_value from rule_parameters where param_name = 'dense_min_clustering') as min_clustering
    ),
    undirected as (
        select a, b from undirected_transfer
    ),
    adj as (
        select undirected.a as account_id, undirected.b as neighbor from undirected
        union all
        select undirected.b as account_id, undirected.a as neighbor from undirected
    ),
    deg as (
        select adj.account_id, count(*)::integer as degree
        from adj
        group by adj.account_id
    ),
    qualified as (
        select d.account_id, d.degree
        from deg d
        cross join params p
        where d.degree >= p.min_degree
    ),
    pairs as (
        select q.account_id, count(*)::integer as triangles
        from qualified q
        join adj n1 on n1.account_id = q.account_id
        join adj n2
          on n2.account_id = q.account_id
         and n1.neighbor < n2.neighbor
        join undirected u
          on u.a = least(n1.neighbor, n2.neighbor)
         and u.b = greatest(n1.neighbor, n2.neighbor)
        group by q.account_id
    )
    select
        q.account_id,
        q.degree,
        round(
            (2.0 * coalesce(pairs.triangles, 0) / (q.degree * (q.degree - 1)))::numeric,
            4
        ) as clustering
    from qualified q
    left join pairs on pairs.account_id = q.account_id
    cross join params p
    where (2.0 * coalesce(pairs.triangles, 0) / (q.degree * (q.degree - 1))) >= p.min_clustering;
$$;
