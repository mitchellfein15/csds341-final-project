"""Compare investigation-query plans before and after the secondary indexes."""

import statistics

from src.sqlutil import SQL, connect, psql_file

QUERIES = (
    (
        "recent_outgoing",
        """
        select tx_id, ts, tx_type, amount
        from transactions
        where src_account_id = %s
        order by ts desc
        limit 25
        """,
        ("account",),
    ),
    (
        "inbound_transfers",
        """
        select tx_id, ts, src_account_id, amount
        from transactions
        where dst_account_id = %s
          and tx_type = 'TRANSFER'
          and ts >= timestamptz '2024-01-08+00'
        order by ts
        """,
        ("account",),
    ),
    (
        "device_cohort",
        """
        select account_id, use_count, first_seen, last_seen
        from account_devices
        where device_id = %s
        order by account_id
        """,
        ("device",),
    ),
    (
        "payments_one_day",
        """
        select count(*)
        from transactions
        where tx_type = 'PAYMENT'
          and ts >= timestamptz '2024-01-08+00'
          and ts < timestamptz '2024-01-09+00'
        """,
        (),
    ),
    (
        "amount_band",
        """
        select count(*)
        from transactions
        where amount >= 20 and amount < 40
        """,
        (),
    ),
    (
        "alerts_for_account",
        """
        select alert_id, rule_name, score
        from alerts
        where subject_type = 'account'
          and subject_id = %s
        order by score desc
        """,
        ("account",),
    ),
    (
        "money_flow_3",
        """
        select account_id, depth
        from accounts_within_hops(%s, 3)
        order by depth, account_id
        """,
        ("cycle_account",),
    ),
    (
        "cycles_touching_account",
        """
        select member_a, member_b, member_c
        from cycle_memberships()
        where member_a = %s or member_b = %s or member_c = %s
        """,
        ("cycle_account", "cycle_account", "cycle_account"),
    ),
    (
        "alert_queue",
        """
        select alert_id, rule_name, subject_type, subject_id, score
        from alerts
        order by score desc, alert_id
        limit 50
        """,
        (),
    ),
)


def plan_label(text):
    has_index = "Index Scan" in text or "Index Only Scan" in text
    has_seq = "Seq Scan" in text
    if has_index and has_seq:
        return "mixed"
    if has_index:
        return "index scan"
    if has_seq:
        return "seq scan"
    return "other"


def execution_ms(text):
    matches = []
    for line in text.splitlines():
        if "Execution Time:" in line:
            matches.append(float(line.split("Execution Time:")[1].split("ms")[0].strip()))
    if not matches:
        raise RuntimeError(f"No execution time in plan:\n{text}")
    return matches[-1]


def explain(conn, sql, params):
    statement = "explain (analyze, buffers) " + sql
    with conn.cursor() as cur:
        cur.execute(statement, params)
        return "\n".join(row[0] for row in cur.fetchall())


def median_run(conn, sql, params, repeats=5):
    times = []
    label = None
    for _ in range(repeats):
        text = explain(conn, sql, params)
        times.append(execution_ms(text))
        label = plan_label(text)
    return statistics.median(times), label


def sample_ids(conn):
    with conn.cursor() as cur:
        cur.execute(
            """
            select subject_id
            from alerts
            where rule_name = 'fan_in'
            order by score desc, subject_id
            limit 1
            """
        )
        account = cur.fetchone()
        cur.execute(
            """
            select subject_id
            from alerts
            where rule_name = 'shared_device'
            order by score desc, subject_id
            limit 1
            """
        )
        device = cur.fetchone()
        cur.execute(
            """
            select subject_id
            from alerts
            where rule_name = 'cycle'
            order by subject_id
            limit 1
            """
        )
        cycle_account = cur.fetchone()
    if not account or not device or not cycle_account:
        raise SystemExit("Benchmark needs fan-in, shared-device, and cycle alerts. Run the rules first.")
    return {
        "account": int(account[0]),
        "device": int(device[0]),
        "cycle_account": int(cycle_account[0]),
    }


def bind(kinds, ids):
    return tuple(ids[kind] for kind in kinds)


def measure(conn, ids):
    results = []
    for name, sql, kinds in QUERIES:
        elapsed, label = median_run(conn, sql, bind(kinds, ids))
        results.append((name, elapsed, label))
        print(f"  {name}: {elapsed:.2f} ms ({label})")
    return results


def main():
    conn = connect()
    conn.commit()
    conn.autocommit = True
    conn.execute("set jit to off")
    conn.execute("set max_parallel_workers_per_gather to 0")
    conn.execute("set statement_timeout to '180s'")
    ids = sample_ids(conn)
    print("Dropping secondary indexes")
    psql_file(SQL / "drop_indexes.sql")
    conn.execute("analyze")
    print("Before indexes")
    before = measure(conn, ids)
    print("Creating secondary indexes")
    psql_file(SQL / "indexes.sql")
    conn.execute("analyze")
    print("After indexes")
    after = measure(conn, ids)
    conn.close()

    lines = [
        f"Sample account {ids['account']} (highest fan-in score), device {ids['device']} (largest shared-device cohort), cycle account {ids['cycle_account']}.",
        "Each time is the median execution time of five `EXPLAIN (ANALYZE, BUFFERS)` runs with JIT and parallel workers disabled, so the plan difference is the index itself.",
        "",
        "| Query | Before (ms) | Plan before | After (ms) | Plan after |",
        "| --- | ---: | --- | ---: | --- |",
    ]
    for (name, before_ms, before_plan), (_, after_ms, after_plan) in zip(before, after):
        lines.append(
            f"| {name} | {before_ms:.2f} | {before_plan} | {after_ms:.2f} | {after_plan} |"
        )
    lines.extend(
        [
            "",
            "`recent_outgoing`, `inbound_transfers`, and `device_cohort` are the access paths the secondary indexes were built for. `payments_one_day` can use `(tx_type, ts)`. `amount_band` filters on amount, which is not indexed, so it stays a sequential scan. `alerts_for_account` and `alert_queue` run against the small alert table, where a sequential scan can still be cheaper than an index. `money_flow_3` and `cycles_touching_account` are the graph-shaped investigation queries.",
        ]
    )
    report = "\n".join(lines)
    print(report)
    return report


if __name__ == "__main__":
    main()
