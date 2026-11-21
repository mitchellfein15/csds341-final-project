"""Run every file in sql/rules. None of them may read ground_truth."""

import re
import time

from src.sqlutil import SQL, connect


def sql_body(text):
    without_line_comments = re.sub(r"--.*?$", "", text, flags=re.MULTILINE)
    return re.sub(r"/\*.*?\*/", "", without_line_comments, flags=re.DOTALL)


def main():
    paths = sorted((SQL / "rules").glob("*.sql"))
    if not paths:
        raise SystemExit("No rule files found")
    for path in paths:
        if "ground_truth" in sql_body(path.read_text(encoding="utf-8")).lower():
            raise SystemExit(f"{path.name} reads ground_truth")
    conn = connect()
    conn.execute("truncate table alerts restart identity")
    counts = []
    for path in paths:
        started = time.perf_counter()
        conn.execute(path.read_text(encoding="utf-8"))
        elapsed = time.perf_counter() - started
        rule_name = path.stem.split("_", 1)[1]
        total = conn.execute("select count(*) from alerts").fetchone()[0]
        added = total - sum(count for _, count in counts)
        counts.append((rule_name, added))
        print(f"  {rule_name}: {added} alerts in {elapsed:.2f}s")
    conn.commit()
    conn.close()
    print(f"Alerts written: {sum(count for _, count in counts)}")
    return counts


if __name__ == "__main__":
    main()
