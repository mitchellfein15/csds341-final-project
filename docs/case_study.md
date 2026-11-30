# Finding a mule that shares a device

Fraud in this warehouse is not a label on a single row. A cash-out can look ordinary until you see who funded it and which device placed it. This note walks that investigation on a synthetic population, then reports how often the rules find the planted scenarios, what the secondary indexes change, and where recursive SQL and NetworkX agree.

## Population

Transactions use the PaySim type set: `CASH_IN`, `CASH_OUT`, `DEBIT`, `PAYMENT`, and `TRANSFER`. Each row stores the balance of the accounts it touches, because that before/after pair is a fact about the event. The PaySim-shaped burst is a large transfer in, followed by a cash-out that leaves the balance at zero.

The generator does not replay the public PaySim file. That file has no devices, merchants, or laundering motifs, and it is large enough to crowd out the index study. IBM AMLSim has the motifs, but it is a separate Java simulator. Here a seeded generator builds the entities and then plants a known set:

| Pattern | What is planted | Rule that should fire |
| --- | --- | --- |
| Burst cash-out | Several large transfers into one account, eight quick payments, then a cash-out to zero | `rapid_cashout` and `high_frequency` |
| Structuring | Eight transfers from one account just under $10,000 | `structuring` |
| Shared device | Six accounts cash out on one new device | `shared_device` |
| Cycle | A to B to C to A within an hour, amounts within 25% | `cycle` |
| Mule fan-in | Seven accounts pay one mule, which then cashes out | `fan_in` |
| Dense group | Five accounts transfer to every other member and to nobody else | `dense_group` |
| Mule and shared device | Ten accounts pay one mule, all eleven use one device, and the mule cashes out to zero on that device | `fan_in` and `shared_device` |

Benign device sharing stops at four accounts, so a threshold of five does not flag households or small workplaces. Benign amounts stop at $800, so the amount rules are not scoring the background tail. Scenario accounts are quiet for a few hours around the planted events, which keeps ordinary traffic from breaking a cycle or a clique. When a planted debit would overdraw the account, the generator inserts a cash-in first. Those top-ups are ordinary `CASH_IN` rows. They are not labels, and the rules do not get a flag that distinguishes them.

`ground_truth` is for scoring only. The rule files are checked for that name before they run.

## How the case is found

An investigator starts at the alert queue rather than at the answer key. The fan-in rule scores an account by how many distinct senders paid it a large amount in one day. The case-study mule has more senders than the pure mules, so it ranks first. The account's devices are then counted. One device is used by the mule and by the senders. The shared-device rule has already flagged that device, and the cash-out on it takes the mule's balance to zero. The queries in the walk-through are the investigation library plus the device and cash-out lookups. None of them select from `ground_truth`.

<!-- DEMO_START -->

The fan-in rule ranked account 46161 first (score 10.0000).
Its busiest device is 40006, used by 11 accounts.
Those accounts are the senders behind the fan-in, and the device was also used for the cash-outs that empty the receiving account.
None of the queries below read ground_truth.
### Start from the strongest fan-in alert

```sql
select alert_id, subject_id, score, window_start, window_end, evidence
from alerts
where rule_name = 'fan_in'
order by score desc, subject_id
limit 1
```

```
alert_id | subject_id | score   | window_start              | window_end                | evidence                                                                                                                          
---------+------------+---------+---------------------------+---------------------------+-----------------------------------------------------------------------------------------------------------------------------------
155      | 46161      | 10.0000 | 2024-01-14 00:00:00+00:00 | 2024-01-15 00:00:00+00:00 | {'last_ts': '2024-01-14T03:13:00+00:00', 'first_ts': '2024-01-14T03:04:00+00:00', 'total_amount': 25000.0, 'distinct_sources': 10}
```

### Account 360

```sql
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
where a.account_id = 46161;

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
where src_account_id = 46161
   or dst_account_id = 46161
order by ts desc
limit 25;

with flows as (
    select dst_account_id as counterparty_account_id, amount
    from transactions
    where src_account_id = 46161
      and tx_type = 'TRANSFER'

    union all

    select src_account_id as counterparty_account_id, amount
    from transactions
    where dst_account_id = 46161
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
where ad.account_id = 46161
order by ad.use_count desc, d.device_id;

select alert_id, rule_name, score, window_start, window_end, evidence
from alerts
where subject_type = 'account'
  and subject_id = 46161
order by score desc, alert_id;
```

```
account_id | account_type | status | opened_at                 | customer_id | full_name      | region 
-----------+--------------+--------+---------------------------+-------------+----------------+--------
46161      | mobile_money | open   | 2023-04-03 00:00:00+00:00 | 36908       | Customer 36908 | central
```

```
tx_id  | ts                        | tx_type  | amount   | src_account_id | dst_account_id | merchant_id | device_id | src_balance_before | src_balance_after | dst_balance_before | dst_balance_after
-------+---------------------------+----------+----------+----------------+----------------+-------------+-----------+--------------------+-------------------+--------------------+------------------
352522 | 2024-01-14 03:55:00+00:00 | CASH_OUT | 26455.43 | 46161          | None           | None        | 40006     | 26455.43           | 0.00              | None               | None             
351757 | 2024-01-14 03:13:00+00:00 | TRANSFER | 2500.00  | 46027          | 46161          | None        | 40006     | 2517.29            | 17.29             | 23955.43           | 26455.43         
351740 | 2024-01-14 03:12:00+00:00 | TRANSFER | 2500.00  | 36381          | 46161          | None        | 40006     | 6061.64            | 3561.64           | 21455.43           | 23955.43         
351723 | 2024-01-14 03:11:00+00:00 | TRANSFER | 2500.00  | 2741           | 46161          | None        | 40006     | 2965.29            | 465.29            | 18955.43           | 21455.43         
351702 | 2024-01-14 03:10:00+00:00 | TRANSFER | 2500.00  | 8048           | 46161          | None        | 40006     | 3889.61            | 1389.61           | 16455.43           | 18955.43         
351682 | 2024-01-14 03:09:00+00:00 | TRANSFER | 2500.00  | 38713          | 46161          | None        | 40006     | 4441.49            | 1941.49           | 13955.43           | 16455.43         
351671 | 2024-01-14 03:08:00+00:00 | TRANSFER | 2500.00  | 41322          | 46161          | None        | 40006     | 6385.21            | 3885.21           | 11455.43           | 13955.43         
351651 | 2024-01-14 03:07:00+00:00 | TRANSFER | 2500.00  | 19604          | 46161          | None        | 40006     | 2919.48            | 419.48            | 8955.43            | 11455.43         
351628 | 2024-01-14 03:06:00+00:00 | TRANSFER | 2500.00  | 39454          | 46161          | None        | 40006     | 2588.53            | 88.53             | 6455.43            | 8955.43          
351615 | 2024-01-14 03:05:00+00:00 | TRANSFER | 2500.00  | 319            | 46161          | None        | 40006     | 2951.13            | 451.13            | 3955.43            | 6455.43          
... 6 more rows
```

```
counterparty_account_id | tx_count | total_amount
------------------------+----------+-------------
319                     | 1        | 2500.00     
853                     | 1        | 2500.00     
2741                    | 1        | 2500.00     
8048                    | 1        | 2500.00     
19604                   | 1        | 2500.00     
36381                   | 1        | 2500.00     
38713                   | 1        | 2500.00     
39454                   | 1        | 2500.00     
41322                   | 1        | 2500.00     
46027                   | 1        | 2500.00     
... 2 more rows
```

```
device_id | device_type | use_count | first_seen                | last_seen                
----------+-------------+-----------+---------------------------+--------------------------
21112     | tablet      | 4         | 2024-01-07 14:13:24+00:00 | 2024-01-12 16:47:47+00:00
40006     | phone       | 1         | 2024-01-14 03:55:00+00:00 | 2024-01-14 03:55:00+00:00
```

```
alert_id | rule_name      | score      | window_start              | window_end                | evidence                                                                                                                          
---------+----------------+------------+---------------------------+---------------------------+-----------------------------------------------------------------------------------------------------------------------------------
131      | unusual_amount | 26455.4300 | 2024-01-14 03:55:00+00:00 | 2024-01-14 03:55:00+00:00 | {'tx_id': 352522, 'amount': 26455.43, 'tx_type': 'CASH_OUT', 'account_median': 62.45}                                             
142      | rapid_cashout  | 26455.4300 | 2024-01-14 03:04:00+00:00 | 2024-01-14 03:55:00+00:00 | {'balance_after': 0.0, 'cashout_tx_id': 352522, 'inbound_count': 10, 'cashout_amount': 26455.43, 'inbound_amount': 25000.0}       
155      | fan_in         | 10.0000    | 2024-01-14 00:00:00+00:00 | 2024-01-15 00:00:00+00:00 | {'last_ts': '2024-01-14T03:13:00+00:00', 'first_ts': '2024-01-14T03:04:00+00:00', 'total_amount': 25000.0, 'distinct_sources': 10}
```

### Devices used by that account, largest cohort first

```sql
select ad.device_id, count(*) as cohort_size
from account_devices ad
join account_devices others on others.device_id = ad.device_id
where ad.account_id = 46161
group by ad.device_id
order by cohort_size desc, ad.device_id
```

```
device_id | cohort_size
----------+------------
40006     | 11         
21112     | 1          
```

### Accounts on the shared device

```sql
select account_id, use_count, first_seen, last_seen
from account_devices
where device_id = 40006
order by account_id
```

```
account_id | use_count | first_seen                | last_seen                
-----------+-----------+---------------------------+--------------------------
319        | 2         | 2024-01-14 03:05:00+00:00 | 2024-01-14 03:29:00+00:00
853        | 2         | 2024-01-14 03:04:00+00:00 | 2024-01-14 03:28:00+00:00
2741       | 2         | 2024-01-14 03:11:00+00:00 | 2024-01-14 03:35:00+00:00
8048       | 2         | 2024-01-14 03:10:00+00:00 | 2024-01-14 03:34:00+00:00
19604      | 2         | 2024-01-14 03:07:00+00:00 | 2024-01-14 03:31:00+00:00
36381      | 2         | 2024-01-14 03:12:00+00:00 | 2024-01-14 03:36:00+00:00
38713      | 2         | 2024-01-14 03:09:00+00:00 | 2024-01-14 03:33:00+00:00
39454      | 2         | 2024-01-14 03:06:00+00:00 | 2024-01-14 03:30:00+00:00
41322      | 2         | 2024-01-14 03:08:00+00:00 | 2024-01-14 03:32:00+00:00
46027      | 2         | 2024-01-14 03:13:00+00:00 | 2024-01-14 03:37:00+00:00
46161      | 1         | 2024-01-14 03:55:00+00:00 | 2024-01-14 03:55:00+00:00
```

### Large transfers into the flagged account

```sql
select tx_id, ts, src_account_id, amount, device_id
from transactions
where tx_type = 'TRANSFER'
  and dst_account_id = 46161
  and amount >= 1000
order by ts, tx_id
```

```
tx_id  | ts                        | src_account_id | amount  | device_id
-------+---------------------------+----------------+---------+----------
351595 | 2024-01-14 03:04:00+00:00 | 853            | 2500.00 | 40006    
351615 | 2024-01-14 03:05:00+00:00 | 319            | 2500.00 | 40006    
351628 | 2024-01-14 03:06:00+00:00 | 39454          | 2500.00 | 40006    
351651 | 2024-01-14 03:07:00+00:00 | 19604          | 2500.00 | 40006    
351671 | 2024-01-14 03:08:00+00:00 | 41322          | 2500.00 | 40006    
351682 | 2024-01-14 03:09:00+00:00 | 38713          | 2500.00 | 40006    
351702 | 2024-01-14 03:10:00+00:00 | 8048           | 2500.00 | 40006    
351723 | 2024-01-14 03:11:00+00:00 | 2741           | 2500.00 | 40006    
351740 | 2024-01-14 03:12:00+00:00 | 36381          | 2500.00 | 40006    
351757 | 2024-01-14 03:13:00+00:00 | 46027          | 2500.00 | 40006    
```

### Cash-outs placed from that device

```sql
select tx_id, ts, src_account_id, amount, src_balance_after
from transactions
where tx_type = 'CASH_OUT'
  and device_id = 40006
order by ts, tx_id
```

```
tx_id  | ts                        | src_account_id | amount   | src_balance_after
-------+---------------------------+----------------+----------+------------------
352025 | 2024-01-14 03:28:00+00:00 | 853            | 1000.00  | 0.00             
352044 | 2024-01-14 03:29:00+00:00 | 319            | 1000.00  | 0.00             
352071 | 2024-01-14 03:30:00+00:00 | 39454          | 1000.00  | 0.00             
352092 | 2024-01-14 03:31:00+00:00 | 19604          | 1000.00  | 0.00             
352114 | 2024-01-14 03:32:00+00:00 | 41322          | 1000.00  | 2885.21          
352128 | 2024-01-14 03:33:00+00:00 | 38713          | 1000.00  | 941.49           
352150 | 2024-01-14 03:34:00+00:00 | 8048           | 1000.00  | 389.61           
352172 | 2024-01-14 03:35:00+00:00 | 2741           | 1000.00  | 0.00             
352188 | 2024-01-14 03:36:00+00:00 | 36381          | 1000.00  | 2561.64          
352211 | 2024-01-14 03:37:00+00:00 | 46027          | 1000.00  | 0.00             
352522 | 2024-01-14 03:55:00+00:00 | 46161          | 26455.43 | 0.00             
```

### Shared-device alert for the same device

```sql
select alert_id, score, evidence
from alerts
where rule_name = 'shared_device'
  and subject_type = 'device'
  and subject_id = 40006
```

```
alert_id | score   | evidence                                                                                                     
---------+---------+--------------------------------------------------------------------------------------------------------------
153      | 11.0000 | {'account_ids': [319, 853, 2741, 8048, 19604, 36381, 38713, 39454, 41322, 46027, 46161], 'account_count': 11}
```

<!-- DEMO_END -->

## Detection

A scenario counts as detected when every expected rule above raises an alert on one of its member accounts or devices. The false-positive rate is the share of alerts whose subject is not in any planted fraud scenario. Benign shared devices are stored in `ground_truth` so they can be counted separately, and they are not treated as fraud.

<!-- EVALUATION_START -->

Planted fraud scenarios: 30

| Pattern | Planted | Detected by expected rules |
| --- | ---: | ---: |
| burst_cashout | 5 | 5 |
| structuring | 5 | 5 |
| shared_device | 5 | 5 |
| cycle | 5 | 5 |
| mule_fanin | 5 | 5 |
| dense_group | 4 | 4 |
| mule_shared_device | 1 | 1 |

Scenario detection rate (any alert on a member): 30/30 = 100.0%
Scenario detection rate (every expected rule fired): 30/30 = 100.0%
Alerts: 194. Alerts on benign subjects: 0.
Account false-positive rate: 0/62354 = 0.00%
Device false-positive rate: 0/40000 = 0.00%
Shared-device alerts on benign multi-account devices: 0.

A false positive is an alert whose account or device is not a member of a planted fraud scenario. Benign device sharing is recorded in ground_truth and is not treated as fraud.

| Rule | Alerts | True positives | False positives | Precision |
| --- | ---: | ---: | ---: | ---: |
| cycle | 15 | 15 | 0 | 100.0% |
| dense_group | 20 | 20 | 0 | 100.0% |
| fan_in | 6 | 6 | 0 | 100.0% |
| high_frequency | 10 | 10 | 0 | 100.0% |
| rapid_cashout | 11 | 11 | 0 | 100.0% |
| shared_device | 6 | 6 | 0 | 100.0% |
| structuring | 5 | 5 | 0 | 100.0% |
| unusual_amount | 121 | 121 | 0 | 100.0% |

<!-- EVALUATION_END -->

## Indexes

Primary keys already answer "fetch this transaction" and "which devices did this account use?". They do not answer "recent activity for this account" or "who else used this device?". `sql/indexes.sql` adds those access paths. The benchmark drops them, measures `EXPLAIN (ANALYZE, BUFFERS)`, creates them, and measures again. One query filters on amount and has no matching index, so it should stay a sequential scan on both sides.

<!-- INDEXES_START -->

Sample account 46161 (highest fan-in score), device 40006 (largest shared-device cohort), cycle account 2654.
Each time is the median execution time of five `EXPLAIN (ANALYZE, BUFFERS)` runs with JIT and parallel workers disabled, so the plan difference is the index itself.

| Query | Before (ms) | Plan before | After (ms) | Plan after |
| --- | ---: | --- | ---: | --- |
| recent_outgoing | 32.26 | seq scan | 0.03 | index scan |
| inbound_transfers | 35.77 | seq scan | 0.04 | index scan |
| device_cohort | 4.60 | seq scan | 0.04 | index scan |
| payments_one_day | 28.62 | seq scan | 3.10 | index scan |
| amount_band | 54.27 | seq scan | 76.00 | seq scan |
| alerts_for_account | 0.04 | seq scan | 0.04 | seq scan |
| money_flow_3 | 108.93 | seq scan | 0.09 | index scan |
| cycles_touching_account | 39.88 | seq scan | 34.11 | mixed |
| alert_queue | 0.14 | seq scan | 0.15 | seq scan |

`recent_outgoing`, `inbound_transfers`, and `device_cohort` are the access paths the secondary indexes were built for. `payments_one_day` can use `(tx_type, ts)`. `amount_band` filters on amount, which is not indexed, so it stays a sequential scan. `alerts_for_account` and `alert_queue` run against the small alert table, where a sequential scan can still be cheaper than an index. `money_flow_3` and `cycles_touching_account` are the graph-shaped investigation queries.

<!-- INDEXES_END -->

## Relational and graph questions

Three questions are run both ways:

- Which accounts are reachable in three directed transfer hops?
- Which triples form a similar-amount 3-cycle inside the rule's time window?
- Which accounts have degree at least 4 and a transfer neighborhood that is a clique?

SQL uses `accounts_within_hops`, `cycle_memberships`, and `dense_group_accounts`. The dense function reads `undirected_transfer`, a table of one row per unordered transfer pair, loaded at ingest. NetworkX receives the same edges and runs a breadth-first search, the same three-edge cycle filter, and `networkx.clustering` on the undirected graph. The sets of entities should match. The index study is where a selective SQL lookup pulls ahead. Once the edge list is already in memory, the small hop and cycle questions are cheap in NetworkX, and the whole-graph clustering time is the fairer comparison.

<!-- GRAPH_START -->

Seed account for reachability: 2654, taken from the lowest cycle-alert id.
SQL times are query execution only. NetworkX times start after the edge list is already in Python, so they do not include the copy out of PostgreSQL.
Directed transfer rows loaded: 67441. Undirected pairs: 67400.

| Question | SQL median (ms) | NetworkX median (ms) | Result |
| --- | ---: | ---: | --- |
| Accounts within 3 directed hops | 1.65 | 0.02 | same set (5 entities) |
| Similar-amount 3-cycles | 25.83 | 0.16 | same set (5 entities) |
| Dense transfer neighborhoods | 449.18 | 686.94 | same set (20 entities) |

Reachability and the 3-cycle filter touch a small neighborhood, so NetworkX is quicker once the edges sit in memory; the SQL function still has to enter the executor. Dense groups walk the whole transfer graph. Here the indexed `undirected_transfer` table is the faster of the two, and it returns the same accounts as `networkx.clustering`. The large SQL win on a selective lookup is the indexed money-flow query in the index study, not this whole-graph pass.

<!-- GRAPH_END -->

## Reproduce

`python -m src.pipeline` rebuilds the database and refreshes every result section above. The seed is 341. `RISK_SCALE=full` is the population this write-up describes.
