"""Load generated CSVs with COPY and refresh the undirected transfer graph."""

from src.config import RULE_PARAMETERS
from src.layout import TABLES
from src.sqlutil import DATA, connect


def main():
    params = dict(RULE_PARAMETERS)
    if params["frequency_window_hours"] != 1:
        raise SystemExit(
            "The frequency rule buckets by clock hour, so frequency_window_hours must stay 1."
        )
    conn = connect()
    with conn.cursor() as cur:
        cur.execute(
            """
            truncate table
                alerts,
                ground_truth,
                undirected_transfer,
                transactions,
                account_devices,
                accounts,
                devices,
                merchants,
                customers,
                rule_parameters
            restart identity
            """
        )
        for table, columns in TABLES:
            path = DATA / f"{table}.csv"
            column_list = ", ".join(columns)
            print(f"Loading {table}")
            with path.open("rb") as handle:
                with cur.copy(
                    f"COPY {table} ({column_list}) FROM STDIN WITH "
                    "(FORMAT csv, HEADER true, NULL '\\N')"
                ) as copy:
                    copy.write(handle.read())
        cur.executemany(
            "insert into rule_parameters (param_name, param_value) values (%s, %s)",
            list(RULE_PARAMETERS),
        )
        cur.execute(
            """
            insert into undirected_transfer (a, b)
            select distinct
                least(src_account_id, dst_account_id),
                greatest(src_account_id, dst_account_id)
            from transactions
            where tx_type = 'TRANSFER'
              and src_account_id <> dst_account_id
            """
        )
        cur.execute("analyze")
    conn.commit()
    conn.close()
    print("Load complete")


if __name__ == "__main__":
    main()
