"""Create the database, load it, score the rules, and refresh the write-up."""

import subprocess
import time

from src import apply_rules, bench, demo_case, evaluate, generate, graph_compare, load, report
from src.sqlutil import ROOT, SQL, connect, psql_file


def wait_for_db():
    last_error = None
    for _ in range(60):
        try:
            with connect() as conn:
                conn.execute("select 1")
            return
        except Exception as exc:
            last_error = exc
            time.sleep(2)
    raise SystemExit(f"Postgres did not become ready: {last_error}")


def main():
    subprocess.run(["docker", "compose", "up", "-d"], cwd=ROOT, check=True)
    wait_for_db()
    generate.main()
    print("Applying schema")
    psql_file(SQL / "schema.sql")
    load.main()
    print("Creating investigation indexes")
    psql_file(SQL / "indexes.sql")
    print("Running detection rules")
    apply_rules.main()
    evaluation = evaluate.main()
    graph = graph_compare.main()
    demo = demo_case.main()
    indexes = bench.main()
    report.write(evaluation, graph, demo, indexes)


if __name__ == "__main__":
    main()
