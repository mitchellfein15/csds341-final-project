# Transaction and Entity Risk Data Platform

A local fraud-investigation warehouse. PostgreSQL stores customers, accounts, devices, merchants, transactions, and alerts. A seeded Python generator builds a PaySim-style mobile-money population and plants labeled scenarios (burst cash-out, structuring, shared devices, transfer cycles, mule fan-in, and dense groups). SQL rules raise alerts without reading the labels. The same graph questions are then answered with recursive SQL and with NetworkX.

## What is planted

Benign payments, cash, and transfers use PaySim type names and a lognormal amount capped at $800. Devices are shared by at most four accounts, which is enough to punish a rule that flags every shared device. About thirty scenarios sit in a quiet window of those accounts and use amounts or structure the rules are aimed at. `ground_truth` records the members. Nothing in `sql/rules/` reads that table.

One scenario is both a fan-in and a shared device. The case-study script finds it from the alert queue, then from the account's devices, then from the cash-outs on that device.

## Setup

Docker Desktop and Python 3.11+ are required. From this directory:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m src.pipeline
```

The pipeline starts PostgreSQL 16, generates CSVs, loads them with `COPY`, creates indexes, runs the rules, scores them, compares SQL with NetworkX, writes the investigation walk-through, and benchmarks plans before and after the secondary indexes. Results are written into `docs/case_study.md`.

The database is `postgresql://risk:risk@localhost:5432/risk` (override with `DATABASE_URL`). The server timezone is UTC so hour and day buckets match the generator.

`RISK_SCALE=tiny` builds a few thousand accounts instead of the full population. Use it to check that the pipeline runs. The numbers in the case study come from the default `full` scale.

## Run a step on its own

```powershell
docker compose up -d
python -m src.generate
Get-Content sql\schema.sql -Raw | docker compose exec -T db psql -U risk -d risk -v ON_ERROR_STOP=1
python -m src.load
Get-Content sql\indexes.sql -Raw | docker compose exec -T db psql -U risk -d risk -v ON_ERROR_STOP=1
python -m src.apply_rules
python -m src.evaluate
python -m src.graph_compare
python -m src.demo_case
python -m src.bench
```

`python -m src.pipeline` applies the SQL files itself, which avoids the PowerShell pipe.

Investigation queries live in `sql/investigate/`. In psql:

```sql
\set account_id 123
\set max_hops 3
\i sql/investigate/account_360.sql
```

`src.bench` drops and recreates the secondary indexes, and leaves them in place when it finishes.

## Layout

| Path | Role |
| --- | --- |
| `sql/schema.sql` | Tables, checks, `transfer_edges`, and the graph functions |
| `sql/rules/` | Detection rules that insert into `alerts` |
| `sql/investigate/` | Account 360, shared-device cohort, money flow, cycles, alert queue |
| `sql/indexes.sql` | Secondary indexes for those access paths |
| `src/generate.py` | Seeded population and planted scenarios |
| `src/load.py` | `COPY` plus the undirected transfer table |
| `docs/case_study.md` | Scenario walk-through, detection scores, index study, graph comparison |
