# Transaction and Entity Risk Data Platform

A local fraud-investigation warehouse. PostgreSQL stores customers, accounts, devices, merchants, transactions, and alerts. A seeded Python generator builds a PaySim-style mobile-money population and plants labeled scenarios (burst cash-out, structuring, shared devices, transfer cycles, mule fan-in, and dense groups). SQL rules raise alerts from the transactions alone. The same graph questions are then answered with recursive SQL and with NetworkX, and a Streamlit app (`FraudGraph`) walks the alert queue.

The published walk-through, detection scores, index timings, and SQL-versus-NetworkX comparison are in [`docs/case_study.md`](docs/case_study.md). `python -m src.pipeline` rebuilds the database and rewrites those sections.

## What the pipeline does

`python -m src.pipeline` runs the whole study in order:

1. `docker compose up -d` starts PostgreSQL 16 and waits until it accepts connections.
2. `src.generate` writes seeded CSVs under `data/` (gitignored).
3. `sql/schema.sql` drops and recreates the `public` schema, including graph functions and the transfer-edge trigger.
4. `src.load` `COPY`s the CSVs and inserts `rule_parameters`. The insert trigger fills `undirected_transfer`.
5. `sql/indexes.sql` creates the secondary indexes used by investigation queries.
6. `src.apply_rules` truncates `alerts` and runs every file in `sql/rules/`. A file that mentions `ground_truth` is rejected before it runs.
7. `src.evaluate` scores alerts against `ground_truth`. The pipeline stops if a planted scenario is missed or any alert lands on a subject that is not in a fraud scenario.
8. `src.graph_compare` answers three graph questions in SQL and in NetworkX. The pipeline stops if the entity sets differ.
9. `src.demo_case` writes the mule-and-shared-device walk-through from the alert queue. Those queries never select from `ground_truth`.
10. `src.bench` drops the secondary indexes, measures plans, recreates the indexes, and measures again. Indexes are left in place.
11. `src.report` replaces the marked regions in `docs/case_study.md`.

## Requirements

- Docker Desktop (the database is the `postgres:16` service in `docker-compose.yml`)
- Python 3.11+
- Packages in `requirements.txt`: `psycopg[binary]`, `networkx`, `streamlit`

The database is `postgresql://risk:risk@localhost:5432/risk`. Override it with `DATABASE_URL`. The server timezone is UTC (`timezone` and `log_timezone` in Compose, and `SET timezone` on every Python connection) so hour and day buckets match the generator.

Data lives in the Docker volume `risk_pg_data`. Re-running the pipeline drops the `public` schema and reloads it. `docker compose down -v` deletes the volume.

## Setup

Make sure Docker Desktop is running before starting the pipeline.
From this directory, in PowerShell:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m src.pipeline
```

On macOS or Linux, run the following commands:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m src.pipeline
```


On bash or zsh, activate with `source .venv/bin/activate`. The rest of the commands are the same.

`RISK_SCALE=tiny` builds a few thousand accounts and one of each scenario, which is enough to check that the pipeline runs. The numbers in the case study come from the default `full` scale. The random seed is `341` (`SEED` in `src/config.py`).

The full population is 50,000 customers, 12,500 of whom have a second account (62,500 accounts), 5,000 merchants, 40,000 background devices, and 4 to 8 transactions per account across 14 days beginning 2024-01-01 00:00 UTC. Generation of that background traffic takes a few minutes.

## Dashboard

After the pipeline has loaded the database:

```powershell
streamlit run app.py
```

FraudGraph reads the same `DATABASE_URL`. The home view shows account, transaction, and alert counts, then one card per rule that currently has alerts. Choosing a card opens that rule's queue, ordered by score. A search box filters by alert id or subject id. Selecting a row explains the evidence and, depending on the rule, shows the timeline, the shared-device cohort, the cycle legs, or the transfer-partner pairs.

Score display follows the rule:

| Rule | What the queue shows |
| --- | --- |
| `fan_in`, `shared_device`, `high_frequency`, `structuring` | The count stored in `score` (senders, accounts, transactions) |
| `rapid_cashout`, `unusual_amount`, `cycle` | A dollar amount |
| `dense_group` | Clustering as a percentage |

Theme colors live in `.streamlit/config.toml`.

## Run a step on its own

```powershell
docker compose up -d
python -m src.generate
python -m src.load
python -m src.apply_rules
python -m src.evaluate
python -m src.graph_compare
python -m src.demo_case
python -m src.bench
```

`src.load` expects the schema to already exist. `src.pipeline` applies `sql/schema.sql` and `sql/indexes.sql` through `docker compose exec psql`. To apply them by hand:

```powershell
Get-Content sql\schema.sql -Raw | docker compose exec -T db psql -U risk -d risk -v ON_ERROR_STOP=1
Get-Content sql\indexes.sql -Raw | docker compose exec -T db psql -U risk -d risk -v ON_ERROR_STOP=1
```

`src.generate` can run with no database. It writes `data/*.csv` and `data/summary.json` (counts, scenario membership, and the rule parameters used).

## Schema

`sql/schema.sql` is the warehouse. Reloading it drops every object in `public`.

| Table | Contents |
| --- | --- |
| `customers` | `customer_id`, name, region (`north`, `south`, `east`, `west`, `central`), `created_at` |
| `accounts` | One or two accounts per customer. Type is `mobile_money` or `checking`. Status is `open` or `closed` (the generator only emits `open`) |
| `devices` | `phone`, `tablet`, or `desktop`, plus `first_seen` |
| `account_devices` | Observed use of a device by an account: `first_seen`, `last_seen`, `use_count`. Primary key `(account_id, device_id)` |
| `merchants` | Name, category (`grocery`, `fuel`, `telecom`, `restaurant`, `retail`, `travel`), risk tier (`low`, `medium`, `high`) |
| `transactions` | One row per movement of money, including before/after balances |
| `rule_parameters` | Named numeric thresholds. Rules read this table |
| `alerts` | One row per fired rule: subject (`account` or `device`), window, score, and `jsonb` evidence |
| `ground_truth` | Planted scenario members and benign shared-device controls. Evaluation only |
| `undirected_transfer` | One row per unordered transfer pair, with `a < b`. Maintained by a statement-level `AFTER INSERT` trigger on `transactions` |

`transfer_edges` is a view of `tx_type = 'TRANSFER'` rows.

Transaction shape is enforced by a check constraint:

| Type | Source | Destination | Merchant |
| --- | --- | --- | --- |
| `CASH_IN` | null | account | null |
| `CASH_OUT` | account | null | null |
| `DEBIT` | account | null | null |
| `PAYMENT` | account | null | merchant |
| `TRANSFER` | account | a different account | null |

Amounts are `numeric(18, 2)` and must be positive. Stored balances must be non-negative. `step` is the hour offset from 2024-01-01 00:00 UTC (0 through 335 in the generated population).

### Graph functions

All three are `STABLE` SQL functions and read `rule_parameters` where a threshold applies.

- `accounts_within_hops(seed, max_hops)` walks directed transfers with a recursive CTE. A path cannot repeat an account. Each reachable account is returned once, at its minimum depth. The seed itself is omitted.
- `cycle_memberships()` returns directed 3-cycles whose three amounts are pairwise within `cycle_amount_ratio` and whose edges fall inside `cycle_window_hours` of the first edge. Each cycle follows increasing timestamps.
- `dense_group_accounts()` computes the local clustering coefficient `2T / (d * (d - 1))` on `undirected_transfer` and returns accounts with degree at least `dense_min_degree` and clustering at least `dense_min_clustering`.

## Generator

`src/generate.py` uses `random.Random(341)`. It builds entities, reserves accounts for scenarios, adds benign traffic, plants the scenarios, simulates balances, aggregates device use, validates the result, and writes CSVs.

### Population

Customers are created 40 to 500 days before the epoch. The first account opens one day later. About 70% of first accounts are `mobile_money` and the rest are `checking`. A second account, when present, uses the other type and opens a day after the first.

Opening balances are lognormal (mean 8.2, sigma 0.35 on the dollar scale), clamped to $1,500–$20,000. Benign transaction amounts are lognormal (mean 3.8, sigma 0.65), clamped to $1–$800 (`BACKGROUND_AMOUNT_CAP`). Benign type mix, as a roll of 100: payment 0–39, cash-in 40–57, cash-out 58–71, debit 72–81, transfer 82–99. Merchant tiers are 85% low, 12% medium, 3% high.

Each account is assigned one primary device. Device capacities are mixed so a device is shared by at most four accounts (about 1/40 of devices hold four, 1/8 hold three, 30% hold two, and the rest hold one). Devices shared by two or more accounts are recorded in `ground_truth` as pattern `benign_shared_device`, `scenario_id` 0, role `shared`. Those rows exist so evaluation can count household-style sharing separately. They are not fraud.

An account emits at most three benign outgoing transactions in any clock hour (`BACKGROUND_MAX_PER_HOUR`).

### Planted scenarios

Scenarios are placed on accounts whose primary device is used by nobody else, starting at hour 180 (`SCENARIO_STEP_START`). Each scenario reserves its accounts for a quiet window: six hours of padding on either side of the planted span, so ordinary traffic does not land inside the pattern. Dense groups are also isolated: background transfers on those accounts are rewritten as payments, and other accounts do not transfer to them.

`ground_truth` records every member. Roles are `member`, plus `sink`, `sender`, `mule`, or `device` where the pattern has one. Amounts below are dollars.

| Pattern | Count (full / tiny) | What is planted | Rules that must fire |
| --- | ---: | --- | --- |
| `burst_cashout` | 5 / 1 | One sink receives four transfers of $4,000, makes eight payments of $20 in that hour, then cashes out to a zero balance | `rapid_cashout`, `high_frequency` |
| `structuring` | 5 / 1 | One account sends eight transfers between $9,100 and $9,899 | `structuring` |
| `shared_device` | 5 / 1 | Six accounts cash out $4,000 each on one new phone | `shared_device` |
| `cycle` | 5 / 1 | A→B→C→A within the hour at $4,500, $4,700, and $4,900 | `cycle` |
| `mule_fanin` | 5 / 1 | Seven accounts transfer $2,000 each to one mule, which then cashes out to zero | `fan_in` |
| `dense_group` | 4 / 1 | Five accounts transfer to every other member and to nobody else, over 12 hours, at $200–$600 | `dense_group` |
| `mule_shared_device` | 1 / 1 | Ten accounts transfer $2,500 each to one mule, all eleven share one new phone, each sender cashes out $1,000 on that phone, and the mule cashes out to zero | `fan_in`, `shared_device` |

The combined mule is scored higher by `fan_in` than the pure mules (10 senders versus 7), so the case-study script finds it by taking the top fan-in alert.

### Balance simulation

Events are applied in timestamp order. A background debit that would overdraw is reduced to the cash on hand, or dropped if the balance is already zero. A planted event that would overdraw is preceded by a `CASH_IN` one second earlier for the shortfall. Those top-ups are ordinary cash-in rows. Drain cash-outs (`burst_cashout`, `mule_fanin`, `mule_shared_device`) are rewritten to the balance at that moment and must end at zero.

`validate` refuses to write CSVs if a benign device reaches five accounts, a background amount exceeds $800, a background hour exceeds three outgoing transactions, a planted amount falls below its floor, a drain fails to zero the account, or a planted event is dropped.

## Detection rules

Thresholds live in `RULE_PARAMETERS` in `src/config.py` and are loaded into `rule_parameters`. Change them in that tuple. The frequency rule buckets with `date_trunc('hour', ts)`, so `frequency_window_hours` must stay 1 or `src.load` exits.

Rules insert into `alerts`. `src.apply_rules` truncates the table first, so a second run replaces the queue. Evidence is `jsonb`. None of the rule files read `ground_truth`.

| File | Rule | Subject | Score | Condition |
| --- | --- | --- | --- | --- |
| `01_high_frequency.sql` | `high_frequency` | account | transaction count | At least 8 outgoing transactions in one clock hour |
| `02_unusual_amount.sql` | `unusual_amount` | account | amount | One outgoing amount of at least $2,000 and at least 10× that account's median outgoing amount |
| `03_rapid_cashout.sql` | `rapid_cashout` | account | cash-out amount | A cash-out of at least $3,000 that leaves the balance at 0, after one or more inbound transfers of at least $1,000 in the previous 2 hours |
| `04_structuring.sql` | `structuring` | account | transfer count | At least 5 transfers in a 48-hour `date_bin` window with amount ≥ $9,000 and < $10,000 |
| `05_shared_device.sql` | `shared_device` | device | account count | A device used by at least 5 distinct accounts |
| `06_fan_in.sql` | `fan_in` | account | distinct senders | At least 6 distinct senders transferring ≥ $1,000 into one account inside a 24-hour window |
| `07_cycle.sql` | `cycle` | account | largest leg | An account on a cycle returned by `cycle_memberships()` (minimum leg $1,000, 12-hour window, amounts within a factor of 1.25). One alert per account, the earliest cycle |
| `08_dense_group.sql` | `dense_group` | account | clustering coefficient | An account returned by `dense_group_accounts()` (degree ≥ 4 and clustering ≥ 1, which on this definition means a clique) |

`unusual_amount` also fires on the large planted transfers and cash-outs. It is not one of the "expected rules" in the scenario table, so a scenario can be fully detected without it, and an `unusual_amount` alert still counts as a true positive when its account is a fraud member.

## Evaluation

`src/evaluate.py` is the only step that reads `ground_truth`. A scenario is detected when every rule listed for its pattern alerts on at least one of its member accounts or devices. A second rate counts scenarios with any alert on a member.

A false positive is an alert whose account or device sits outside every planted fraud scenario. Benign shared devices are stored in `ground_truth` so evaluation can exclude them from the fraud set. A `shared_device` alert on one of them counts as a false positive and is also reported on its own line. The step also reports a subject-level rate: benign accounts flagged over benign accounts, and the same for devices.

On the full population recorded in the case study, all 30 fraud scenarios were detected by every expected rule, with 194 alerts and no false positives. Re-running the pipeline replaces that section. The process exits with an error if any scenario is missed, any false positive is raised, or the planted pattern counts disagree with `SCENARIO_COUNTS`.

These results demonstrate that our detection rules successfully identify the planted fraud scenarios under controlled conditions. However, because our synthetic population was designed around predefined fraud patterns and detection thresholds, these results do not necessarily reflect how the rules would perform on real financial transaction data.

## Indexes

Primary keys answer "fetch this transaction" and "which devices did this account use?". Recent activity for one account, and the set of accounts that used one device, need the secondary indexes below.

`sql/indexes.sql` adds:

| Index | Columns | Access path |
| --- | --- | --- |
| `tx_src_ts_idx` | `transactions (src_account_id, ts)` | Recent outgoing activity and outbound hops |
| `tx_dst_ts_idx` | `transactions (dst_account_id, ts)` | Inbound transfers and fan-in |
| `tx_type_ts_idx` | `transactions (tx_type, ts)` | Type-and-time slices, such as payments on one day |
| `account_devices_device_idx` | `account_devices (device_id)` | The cohort of a device. The primary key leads with `account_id` |
| `alerts_subject_idx` | `alerts (subject_type, subject_id)` | Alerts already open on one subject |

`sql/drop_indexes.sql` removes those five. `src.bench` drops them, runs `ANALYZE`, measures, creates them, and measures again. Each time is the median execution time of five `EXPLAIN (ANALYZE, BUFFERS)` runs with JIT off and `max_parallel_workers_per_gather` at 0, so the plan change is the index. The sample account is the highest-scoring fan-in alert, the sample device is the highest-scoring shared-device alert, and the cycle account is the smallest account id among cycle alerts. Ties on score break toward the smaller subject id.

The benchmark queries are recent outgoing activity, inbound transfers, the device cohort, payments on one day, an amount band (`amount >= 20 and amount < 40`), alerts for one account, three-hop money flow, cycles touching one account, and the alert queue. The amount band has no matching index, so it stays a sequential scan on both sides. The alert table is small enough that a sequential scan can still be cheaper than `alerts_subject_idx`.

`sql/index_analysis.sql` is a read-only supplement: index sizes, the two plans for account 46161, and index size relative to table size. A saved run is in `docs/index_analysis_results.txt`. Those account and device ids belong to the seed-341 full population; another seed or scale will not have the same ids. `src.bench` picks its samples from the live alert queue.

## Relational and graph comparison

`src/graph_compare.py` runs three questions both ways, three times each, and reports the median:

- Accounts reachable in three directed transfer hops from the cycle alert with the smallest account id. SQL calls `accounts_within_hops`. NetworkX runs a breadth-first search on a `DiGraph` of every transfer edge and drops the seed.
- Similar-amount 3-cycles. SQL calls `cycle_memberships`. NetworkX walks the same filter in Python over transfers at or above `cycle_min_amount`.
- Dense transfer neighborhoods. SQL calls `dense_group_accounts`. NetworkX builds an undirected graph from `undirected_transfer` and uses `networkx.clustering`.

SQL times are query execution only. NetworkX times start after the edge list is already in Python, so they exclude the copy out of PostgreSQL. The case study records where the two sets matched and which side was faster. Short neighborhood queries favor NetworkX once the edges are in memory. The dense-group query walks the whole transfer graph, where the indexed `undirected_transfer` table is the comparison that matters. The selective indexed lookup is the money-flow query in the index study.

## Investigation queries

`sql/investigate/` holds the queries an investigator runs after an alert. Placeholders are psql variables (`:account_id`, `:max_hops`). In psql:

```sql
\set account_id 123
\set max_hops 3
\i sql/investigate/account_360.sql
```

| File | Question |
| --- | --- |
| `alert_queue.sql` | The 50 highest-scoring alerts |
| `account_360.sql` | Profile, 25 most recent transactions, top counterparties, devices, and alerts for one account |
| `shared_device_cohort.sql` | Other accounts that used a device this account also used |
| `money_flow.sql` | `accounts_within_hops` for one seed |
| `cycles_touching_account.sql` | 3-cycles that include one account |

`src/sqlutil.py` can substitute those `:name` placeholders when the value is an integer and run the script. `src.demo_case` does that for `account_360.sql`, then adds the device-cohort, inbound-transfer, cash-out, and shared-device-alert lookups that close the mule case.

## Transactions and the edge trigger

`sql/transaction_demo.sql` is a psql script, separate from the generator. It inserts two demo accounts with negative ids, prepares a $100 transfer, and shows that the `undirected_transfer` trigger fires on insert:

1. Insert and then `ROLLBACK`. Both the transfer and the undirected edge disappear.
2. Insert and then `COMMIT`. Both rows remain.
3. The script deletes the demo customer, accounts, transfer, and edge.

Run it against a loaded database:

```powershell
Get-Content sql\transaction_demo.sql -Raw | docker compose exec -T db psql -U risk -d risk
```

On macOS or Linux:

```bash
docker compose exec -T db psql -U risk -d risk < sql/transaction_demo.sql
```

`ON_ERROR_STOP` is set inside the file. The two `EXECUTE check_demo` statements show the results at each stage `transfer_exists` and `edge_exists` should be `true, true` inside the first transaction, `false, false` after the rollback, and `true, true` after the commit.

## Configuration

Everything tunable is in `src/config.py`.

| Name | Role |
| --- | --- |
| `RISK_SCALE` | Environment variable. `full` (default) or `tiny`. Anything else exits |
| `DATABASE_URL` | Environment variable. Defaults to the Compose database |
| `SEED` | `341`. Changing it changes every id in the case study |
| `EPOCH_YEAR`, `N_HOURS` | 2024, and 14 days of hourly steps |
| `SCENARIO_STEP_START` | Hour 180, where the first planted pattern begins |
| `BACKGROUND_AMOUNT_CAP` | $800 |
| `BACKGROUND_MAX_PER_HOUR` | 3 benign outgoing transactions |
| `EXPECTED_RULES` | Pattern → rules that evaluation requires |
| `RULE_PARAMETERS` | Thresholds copied into `rule_parameters` |
| `N_CUSTOMERS`, `SECOND_ACCOUNT_COUNT`, `N_MERCHANTS`, `N_DEVICES`, `TX_PER_ACCOUNT`, `SCENARIO_COUNTS` | Scale-specific sizes |

## Layout

| Path | Role |
| --- | --- |
| `app.py` | Streamlit investigation dashboard |
| `.streamlit/config.toml` | Dashboard theme |
| `docker-compose.yml` | PostgreSQL 16, user/password/database `risk`, UTC, volume `risk_pg_data` |
| `requirements.txt` | Python dependencies |
| `sql/schema.sql` | Tables, checks, trigger, `transfer_edges`, graph functions |
| `sql/indexes.sql` | Secondary indexes |
| `sql/drop_indexes.sql` | Drops those indexes for the before/after study |
| `sql/rules/` | Detection rules, applied in filename order |
| `sql/investigate/` | Account 360, shared-device cohort, money flow, cycles, alert queue |
| `sql/transaction_demo.sql` | Commit and rollback demo of the undirected-edge trigger |
| `sql/index_analysis.sql` | Read-only index size and plan queries |
| `src/config.py` | Scale, seed, thresholds |
| `src/generate.py` | Seeded population and planted scenarios |
| `src/layout.py` | CSV column order shared by the generator and the loader |
| `src/load.py` | `COPY` plus `rule_parameters` |
| `src/apply_rules.py` | Runs `sql/rules/` after rejecting any reference to `ground_truth` |
| `src/evaluate.py` | Scores alerts against planted scenarios |
| `src/graph_compare.py` | SQL versus NetworkX |
| `src/demo_case.py` | Writes the investigation walk-through |
| `src/bench.py` | Before/after index plans |
| `src/report.py` | Inserts results between the HTML markers in the case study |
| `src/pipeline.py` | End-to-end driver |
| `src/sqlutil.py` | Connections, `psql` file runner, script splitting, table formatting |
| `docs/case_study.md` | Scenario walk-through, detection scores, index study, graph comparison |
| `docs/index_analysis_results.txt` | Saved output of `sql/index_analysis.sql` |
| `data/` | Generated CSVs and `summary.json`. Recreate with `python -m src.generate` |

## Reproduce the write-up

`python -m src.pipeline` with `RISK_SCALE=full` (the default) rebuilds the database and refreshes every result section in `docs/case_study.md`. The seed is 341. Marker comments `<!-- DEMO_START -->`, `<!-- EVALUATION_START -->`, `<!-- INDEXES_START -->`, and `<!-- GRAPH_START -->` (and their `_END` partners) are the regions `src.report` replaces. Text outside those markers is the narrative and is left alone.
