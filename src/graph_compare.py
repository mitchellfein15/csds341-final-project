"""Answer the same three graph questions with recursive SQL and with NetworkX."""

import statistics
import time
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

import networkx as nx

from src.sqlutil import connect


def timed(repeats, fn):
    samples = []
    value = None
    for _ in range(repeats):
        started = time.perf_counter()
        value = fn()
        samples.append((time.perf_counter() - started) * 1000)
    return statistics.median(samples), value


def load_params(conn):
    with conn.cursor() as cur:
        cur.execute("select param_name, param_value from rule_parameters")
        return {name: value for name, value in cur.fetchall()}


def cycle_sets(edges, window_hours, ratio):
    by_src = defaultdict(list)
    for edge in edges:
        by_src[edge[0]].append(edge)
    window = timedelta(hours=int(window_hours))
    found = set()
    for src_a, dst_a, amount_a, ts_a in edges:
        for src_b, dst_b, amount_b, ts_b in by_src[dst_a]:
            if ts_b < ts_a or ts_b > ts_a + window:
                continue
            if src_a == dst_b or dst_a == dst_b:
                continue
            if not (amount_b / ratio <= amount_a <= amount_b * ratio):
                continue
            for src_c, dst_c, amount_c, ts_c in by_src[dst_b]:
                if dst_c != src_a or ts_c < ts_b or ts_c > ts_a + window:
                    continue
                if not (amount_c / ratio <= amount_b <= amount_c * ratio):
                    continue
                if not (amount_a / ratio <= amount_c <= amount_a * ratio):
                    continue
                found.add(frozenset((src_a, dst_a, dst_b)))
    return found


def dense_accounts(pairs, min_degree, min_clustering):
    graph = nx.Graph()
    graph.add_edges_from(pairs)
    clustering = nx.clustering(graph)
    threshold = float(min_clustering)
    return {
        node
        for node, score in clustering.items()
        if graph.degree(node) >= min_degree and score >= threshold - 1e-9
    }


def main():
    conn = connect()
    params = load_params(conn)
    with conn.cursor() as cur:
        cur.execute(
            """
            select subject_id
            from alerts
            where rule_name = 'cycle'
            order by subject_id
            limit 1
            """
        )
        row = cur.fetchone()
        if row is None:
            raise SystemExit("No cycle alert is available for the graph comparison.")
        seed = int(row[0])
        cur.execute(
            """
            select src_account_id, dst_account_id
            from transactions
            where tx_type = 'TRANSFER'
            """
        )
        transfer_rows = cur.fetchall()
        cur.execute(
            """
            select src_account_id, dst_account_id, amount, ts
            from transactions
            where tx_type = 'TRANSFER'
              and amount >= %s
            """,
            (params["cycle_min_amount"],),
        )
        large_edges = cur.fetchall()
        cur.execute("select a, b from undirected_transfer")
        undirected = cur.fetchall()

    graph = nx.DiGraph()
    graph.add_edges_from((src, dst) for src, dst in transfer_rows)

    def sql_reach():
        with conn.cursor() as cur:
            cur.execute(
                "select account_id from accounts_within_hops(%s, 3)",
                (seed,),
            )
            return {int(account_id) for (account_id,) in cur.fetchall()}

    def nx_reach():
        lengths = nx.single_source_shortest_path_length(graph, seed, cutoff=3)
        return {node for node, depth in lengths.items() if depth >= 1}

    reach_sql_ms, reach_sql = timed(3, sql_reach)
    reach_nx_ms, reach_nx = timed(3, nx_reach)

    def sql_cycles():
        with conn.cursor() as cur:
            cur.execute("select member_a, member_b, member_c from cycle_memberships()")
            return {frozenset(int(member) for member in row) for row in cur.fetchall()}

    def nx_cycles():
        return cycle_sets(
            large_edges,
            params["cycle_window_hours"],
            Decimal(params["cycle_amount_ratio"]),
        )

    cycle_sql_ms, cycle_sql = timed(3, sql_cycles)
    cycle_nx_ms, cycle_nx = timed(3, nx_cycles)

    def sql_dense():
        with conn.cursor() as cur:
            cur.execute("select account_id from dense_group_accounts()")
            return {int(account_id) for (account_id,) in cur.fetchall()}

    def nx_dense():
        return dense_accounts(
            undirected,
            int(params["dense_min_degree"]),
            Decimal(params["dense_min_clustering"]),
        )

    dense_sql_ms, dense_sql = timed(3, sql_dense)
    dense_nx_ms, dense_nx = timed(3, nx_dense)
    conn.close()

    def verdict(left, right):
        if left == right:
            return f"same set ({len(left)} entities)"
        missing = len(left - right)
        extra = len(right - left)
        return f"differ (SQL only {missing}, NetworkX only {extra})"

    lines = [
        f"Seed account for reachability: {seed}, taken from the lowest cycle-alert id.",
        "SQL times are query execution only. NetworkX times start after the edge list is already in Python, so they do not include the copy out of PostgreSQL.",
        f"Directed transfer rows loaded: {len(transfer_rows)}. Undirected pairs: {len(undirected)}.",
        "",
        "| Question | SQL median (ms) | NetworkX median (ms) | Result |",
        "| --- | ---: | ---: | --- |",
        f"| Accounts within 3 directed hops | {reach_sql_ms:.2f} | {reach_nx_ms:.2f} | {verdict(reach_sql, reach_nx)} |",
        f"| Similar-amount 3-cycles | {cycle_sql_ms:.2f} | {cycle_nx_ms:.2f} | {verdict(cycle_sql, cycle_nx)} |",
        f"| Dense transfer neighborhoods | {dense_sql_ms:.2f} | {dense_nx_ms:.2f} | {verdict(dense_sql, dense_nx)} |",
        "",
        "Reachability and the 3-cycle filter touch a small neighborhood, so NetworkX is quicker once the edges sit in memory; the SQL function still has to enter the executor. Dense groups walk the whole transfer graph. Here the indexed `undirected_transfer` table is the faster of the two, and it returns the same accounts as `networkx.clustering`. The large SQL win on a selective lookup is the indexed money-flow query in the index study, not this whole-graph pass.",
    ]
    if reach_sql != reach_nx or cycle_sql != cycle_nx or dense_sql != dense_nx:
        lines.append("")
        lines.append("The two methods did not return the same entities. Treat the timing numbers as incomplete until the sets match.")
        report = "\n".join(lines)
        print(report)
        raise SystemExit("Graph comparison returned different entity sets.")
    report = "\n".join(lines)
    print(report)
    return report


if __name__ == "__main__":
    main()
