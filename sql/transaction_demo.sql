\set ON_ERROR_STOP on

-- Create two demo accounts so we know there is no edge between them yet.
begin;

insert into customers (customer_id, full_name, region, created_at)
values (-34101, 'Transaction Demo', 'test', now());

insert into accounts (account_id, customer_id, account_type, opened_at, status)
values
    (-34101, -34101, 'checking', now(), 'open'),
    (-34102, -34101, 'checking', now(), 'open');

commit;

-- Reuse the same transfer and the same check for both tests.
prepare demo_transfer as
    insert into transactions
        (tx_id, ts, step, tx_type, amount, src_account_id, dst_account_id)
    values
        (-34101, now(), 0, 'TRANSFER', 100.00, -34101, -34102);

prepare check_demo as
    select
        exists (
            select 1 from transactions where tx_id = -34101
        ) as transfer_exists,
        exists (
            select 1 from undirected_transfer
            where a = -34102 and b = -34101
        ) as edge_exists;

-- Test 1. Insert the transfer, observe the trigger, then roll back.
begin;
execute demo_transfer;
execute check_demo;  -- Expected: true, true
rollback;

execute check_demo;  -- Expected: false, false

-- Test 2. Insert the same transfer again and commit.
begin;
execute demo_transfer;
commit;

execute check_demo;  -- Expected: true, true

-- Remove the demo records after observing the committed result.
begin;
delete from undirected_transfer where a = -34102 and b = -34101;
delete from transactions where tx_id = -34101;
delete from accounts where account_id in (-34101, -34102);
delete from customers where customer_id = -34101;
commit;

deallocate demo_transfer;
deallocate check_demo;
