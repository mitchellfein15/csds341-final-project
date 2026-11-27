import streamlit as st

from src.sqlutil import connect


st.set_page_config(page_title="Fraud Investigation", layout="wide")

with connect() as conn:
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM alerts")
        alert_count = cur.fetchone()[0]

title_col, count_col = st.columns([3, 1])

with title_col:
    st.title("Fraud Investigation")
    st.caption("Choose a detection rule, then select an alert to inspect its evidence.")

with count_col:
    st.markdown(
        f"""
        <div style="font-size: 20px; font-weight: 600;">Total alerts</div>
        <div style="font-size: 64px; font-weight: 700; line-height: 1.1;">
            {alert_count:,}
        </div>
        """,
        unsafe_allow_html=True,
    )

st.divider()

st.header("Alert queue")

with connect() as conn:
    with conn.cursor() as cur:
        cur.execute("SELECT DISTINCT rule_name FROM alerts ORDER BY rule_name")
        rules = [row[0] for row in cur.fetchall()]

if not rules:
    st.info("The alert queue is empty.")
    st.stop()

rule_details = {
    "fan_in": (
        "Transfers from multiple senders",
        "Flags an account that received large transfers from several different "
        "accounts in one day. The score is the number of distinct senders.",
    ),
    "shared_device": (
        "Device shared by multiple accounts",
        "Flags a device used by several different accounts. "
        "The score is the number of accounts that used the device.",
    ),
    "rapid_cashout": (
        "Cash withdrawal after incoming transfers",
        "Flags an account that withdrew money shortly after receiving transfers.",
    ),
    "high_frequency": (
        "Frequent transactions",
        "Flags an account with a high number of transactions in a short period.",
    ),
    "unusual_amount": (
        "Unusually large transaction",
        "Flags a transaction that is large compared with the account's usual activity.",
    ),
    "structuring": (
        "Repeated transfers below a threshold",
        "Flags an account that repeatedly sent amounts just below a configured threshold.",
    ),
    "cycle": (
        "Circular transfers",
        "Flags accounts in a chain where similar amounts moved through three "
        "accounts and returned to the starting account.",
    ),
    "dense_group": (
        "Closely connected accounts",
        "Flags an account whose transfer partners also transfer money among themselves.",
    ),
}


def rule_label(rule):
    return rule_details.get(rule, (rule.replace("_", " ").title(), ""))[0]


selected_rule = st.selectbox(
    "Which activity would you like to investigate?",
    options=rules,
    format_func=rule_label,
)

description = rule_details.get(selected_rule, ("", ""))[1]
if description:
    st.write(description)
with connect() as conn:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT alert_id, subject_type, subject_id, score, window_start, window_end, evidence
            FROM alerts
            WHERE rule_name = %s
            ORDER BY score DESC, alert_id
            """,
            (selected_rule,),
        )
        columns = [column.name for column in cur.description]
        alerts = [dict(zip(columns, row)) for row in cur.fetchall()]
evidence_by_id = {row["alert_id"]: row.pop("evidence") for row in alerts}

st.caption(f"{len(alerts)} alerts for this rule")
from datetime import timezone

score_labels = {
    "high_frequency": "Outgoing Transactions in One Hour",
    "structuring": "Transfers in the Flagged Amount Range",
    "cycle": "Largest Transfer in the Cycle ($)",
    "fan_in": "Number of Senders",
    "shared_device": "Accounts Using Device",
    "rapid_cashout": "Withdrawal Amount ($)",
    "unusual_amount": "Transaction Amount ($)",
    "dense_group": "Transfer Partner Connectivity (%)",
}

score_label = score_labels.get(selected_rule, "Rule Score")
table_rows = []

for alert in alerts:
    score = alert["score"]

    if selected_rule == "dense_group":
        score = float(score) * 100
    elif selected_rule in ("fan_in", "shared_device", "high_frequency", "structuring"):
        score = int(score)

    row = {
        "Alert ID": alert["alert_id"],
        "Subject Type": alert["subject_type"].title(),
        "Subject ID": alert["subject_id"],
        score_label: score,
    }

    for field, heading in (
        ("window_start", "Window Start (UTC)"),
        ("window_end", "Window End (UTC)"),
    ):
        timestamp = alert[field]
        if timestamp is not None:
            row[heading] = timestamp.astimezone(timezone.utc).strftime(
                "%Y-%m-%d %H:%M:%S"
            )

    table_rows.append(row)

if selected_rule == "dense_group":
    st.caption("This rule examines transfer relationships across the full dataset.")
else:
    st.caption("Alert window times are shown in Coordinated Universal Time (UTC).")

st.dataframe(table_rows, hide_index=True)

if not alerts:
    st.stop()


st.subheader("Investigate an alert")

alerts_by_id = {row["alert_id"]: row for row in alerts}


def alert_label(alert_id):
    row = alerts_by_id[alert_id]
    return f"Alert {alert_id} — {row['subject_type'].title()} {row['subject_id']}"


selected_id = st.selectbox(
    "Choose an alert to inspect",
    options=list(alerts_by_id),
    format_func=alert_label,
    key=f"inspect_{selected_rule}",
)

evidence = evidence_by_id[selected_id] or {}

if selected_rule == "fan_in" and {"distinct_sources", "total_amount"} <= evidence.keys():
    senders = evidence["distinct_sources"]
    amount = evidence["total_amount"]
    st.write(f"This account received ${amount:,.2f} from {senders} distinct senders.")

elif selected_rule == "shared_device" and "account_count" in evidence:
    st.write(f"This device was used by {evidence['account_count']} different accounts.")

else:
    st.write("Evidence recorded when this alert was raised:")

evidence_labels = {
    "tx_id": "Transaction ID",
    "tx_type": "Transaction Type",
    "tx_count": "Number of Transactions",
    "amount": "Transaction Amount",
    "min_amount": "Smallest Transaction Amount",
    "max_amount": "Largest Transaction Amount",
    "account_median": "Typical Transaction Amount (Median)",
    "first_ts": "First Activity Time",
    "last_ts": "Last Activity Time",
    "distinct_sources": "Number of Senders",
    "total_amount": {
        "fan_in": "Total Amount Received",
        "structuring": "Total Amount Sent",
    }.get(selected_rule, "Total Transaction Amount"),
    "account_ids": "Account IDs",
    "account_count": "Number of Accounts",
    "cashout_tx_id": "Withdrawal Transaction ID",
    "cashout_amount": "Withdrawal Amount",
    "balance_after": "Balance After Withdrawal",
    "inbound_count": "Number of Incoming Transfers",
    "inbound_amount": "Total Amount from Incoming Transfers",
}

currency_fields = {
    "amount",
    "min_amount",
    "max_amount",
    "total_amount",
    "account_median",
    "cashout_amount",
    "balance_after",
    "inbound_amount",
}

evidence_rows = []

for name, value in evidence.items():
    label = evidence_labels.get(name, name.replace("_", " ").title())

    if value is None:
        value = "Unavailable"
    elif name in currency_fields:
        value = f"${value:,.2f}"
    elif name == "tx_type":
        value = str(value).replace("_", " ").title()
    elif isinstance(value, list):
        value = ", ".join(str(item) for item in value)

    evidence_rows.append({"Evidence": label, "Value": str(value)})

if evidence_rows:
    st.dataframe(evidence_rows, hide_index=True)
else:
    st.info("This alert has no recorded evidence.")
