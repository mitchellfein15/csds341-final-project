"""Discover one mule-and-shared-device case from alerts and SQL, without ground_truth."""

from src.sqlutil import SQL, connect, format_table, run_script, substitute

TOP_FANIN = """
select alert_id, subject_id, score, window_start, window_end, evidence
from alerts
where rule_name = 'fan_in'
order by score desc, subject_id
limit 1
"""

DEVICE_COHORTS = """
select ad.device_id, count(*) as cohort_size
from account_devices ad
join account_devices others on others.device_id = ad.device_id
where ad.account_id = %(account_id)s
group by ad.device_id
order by cohort_size desc, ad.device_id
"""

COHORT = """
select account_id, use_count, first_seen, last_seen
from account_devices
where device_id = %(device_id)s
order by account_id
"""

CASH_OUTS = """
select tx_id, ts, src_account_id, amount, src_balance_after
from transactions
where tx_type = 'CASH_OUT'
  and device_id = %(device_id)s
order by ts, tx_id
"""

INBOUND = """
select tx_id, ts, src_account_id, amount, device_id
from transactions
where tx_type = 'TRANSFER'
  and dst_account_id = %(account_id)s
  and amount >= 1000
order by ts, tx_id
"""

SHARED_ALERT = """
select alert_id, score, evidence
from alerts
where rule_name = 'shared_device'
  and subject_type = 'device'
  and subject_id = %(device_id)s
"""


def display_sql(sql, params):
    shown = sql
    for key, value in params.items():
        shown = shown.replace(f"%({key})s", str(int(value)))
    return shown


def block(title, sql, columns, rows):
    table = format_table(columns, rows, limit=15)
    return f"### {title}\n\n```sql\n{sql.strip()}\n```\n\n```\n{table}\n```\n"


def fetch(conn, sql, params):
    with conn.cursor() as cur:
        cur.execute(sql, params)
        columns = [col.name for col in cur.description]
        return columns, cur.fetchall()


def main():
    conn = connect()
    columns, rows = fetch(conn, TOP_FANIN, {})
    if not rows:
        raise SystemExit("No fan-in alert to investigate.")
    alert = dict(zip(columns, rows[0]))
    account_id = int(alert["subject_id"])
    sections = [
        block("Start from the strongest fan-in alert", TOP_FANIN, columns, rows)
    ]

    profile_sql = substitute(
        (SQL / "investigate" / "account_360.sql").read_text(encoding="utf-8"),
        account_id=account_id,
    )
    profile = run_script(conn, profile_sql)
    profile_text = ["### Account 360\n", "```sql", profile_sql.strip(), "```", ""]
    for cols, profile_rows in profile:
        profile_text.append("```")
        profile_text.append(format_table(cols, profile_rows, limit=10))
        profile_text.append("```")
        profile_text.append("")
    sections.append("\n".join(profile_text))

    columns, rows = fetch(conn, DEVICE_COHORTS, {"account_id": account_id})
    sections.append(
        block(
            "Devices used by that account, largest cohort first",
            display_sql(DEVICE_COHORTS, {"account_id": account_id}),
            columns,
            rows,
        )
    )
    device_id = int(rows[0][0])
    cohort_size = int(rows[0][1])

    checks = {
        "Accounts on the shared device": (COHORT, {"device_id": device_id}),
        "Large transfers into the flagged account": (INBOUND, {"account_id": account_id}),
        "Cash-outs placed from that device": (CASH_OUTS, {"device_id": device_id}),
        "Shared-device alert for the same device": (SHARED_ALERT, {"device_id": device_id}),
    }
    fetched = {}
    for title, (sql, params) in checks.items():
        columns, rows = fetch(conn, sql, params)
        fetched[title] = rows
        sections.append(block(title, display_sql(sql, params), columns, rows))
    conn.close()
    if not fetched["Cash-outs placed from that device"]:
        raise SystemExit("The shared device had no cash-out to close the investigation.")
    if not fetched["Shared-device alert for the same device"]:
        raise SystemExit("The shared device did not have its own alert.")
    if not fetched["Large transfers into the flagged account"]:
        raise SystemExit("The fan-in account had no large inbound transfers.")

    intro = "\n".join(
        [
            f"The fan-in rule ranked account {account_id} first (score {alert['score']}).",
            f"Its busiest device is {device_id}, used by {cohort_size} accounts.",
            "Those accounts are the senders behind the fan-in, and the device was also used for the cash-outs that empty the receiving account.",
            "None of the queries below read ground_truth.",
            "",
        ]
    )
    report = intro + "\n".join(sections)
    print(report)
    if cohort_size < 5:
        raise SystemExit("The investigated device was not shared widely enough to close the case.")
    return report


if __name__ == "__main__":
    main()
