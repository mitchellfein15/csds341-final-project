from datetime import datetime, timezone
import streamlit as st
from src.sqlutil import connect

st.set_page_config(page_title="Fraud Investigation", layout="wide")

# Each rule has a display name, an explanation, and a heading for its score
RULES = {
    "fan_in": (
        "Transfers from multiple senders",
        "Finds accounts that received qualifying transfers from several different senders in one day.",
        "Number of Senders",
    ),
    "shared_device": (
        "Device shared by multiple accounts",
        "Finds devices used by several different accounts.",
        "Accounts Using Device",
    ),
    "rapid_cashout": (
        "Cash withdrawal after incoming transfers",
        "Finds accounts that received transfers and then withdrew money shortly afterward.",
        "Withdrawal Amount ($)",
    ),
    "high_frequency": (
        "Frequent transactions",
        "Finds accounts with an unusually high number of outgoing transactions in one clock hour.",
        "Outgoing Transactions in One Hour",
    ),
    "unusual_amount": (
        "Unusually large transaction",
        "Finds transactions that are large relative to the account's typical transaction amount.",
        "Transaction Amount ($)",
    ),
    "structuring": (
        "Repeated transfers below a threshold",
        "Finds accounts that repeatedly sent transfers within the rule's configured amount range.",
        "Transfers in the Flagged Range",
    ),
    "cycle": (
        "Circular transfers",
        "Finds three accounts that moved similar amounts around a loop within the rule's time window.",
        "Largest Transfer in the Cycle ($)",
    ),
    "dense_group": (
        "Closely connected accounts",
        "Finds accounts whose transfer partners also exchanged money with one another.",
        "Transfer Partner Connectivity (%)",
    ),
}

EVIDENCE_LABELS = {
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
    "account_ids": "Account IDs",
    "account_count": "Number of Accounts",
    "cashout_tx_id": "Withdrawal Transaction ID",
    "cashout_amount": "Withdrawal Amount",
    "balance_after": "Balance After Withdrawal",
    "inbound_count": "Number of Incoming Transfers",
    "inbound_amount": "Total Amount from Incoming Transfers",
    "window_hours": "Window Length (Hours)",
    "degree": "Number of Transfer Partners",
    "clustering": "Transfer Partner Connectivity",
    "members": "Accounts in the Cycle",
    "amounts": "Transfer Amounts in Cycle Order",
}

MONEY_FIELDS = {
    "amount", "min_amount", "max_amount", "total_amount",
    "account_median", "cashout_amount", "balance_after", "inbound_amount",
}

TRANSACTION_COLUMNS = """
    SELECT tx_id, ts, tx_type, amount, src_account_id, dst_account_id,
           merchant_id, device_id, src_balance_before, src_balance_after,
           dst_balance_before, dst_balance_after
    FROM transactions
"""


def query(sql, params=()):
    with connect() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            columns = [column.name for column in cur.description]
            return [dict(zip(columns, row)) for row in cur.fetchall()]


def format_utc(value):
    if value is None:
        return "Unavailable"
    if isinstance(value, str):
        value = datetime.fromisoformat(value)

    value = value.astimezone(timezone.utc)
    day = f"{value:%b} {value.day}, {value.year}"
    clock = value.strftime("%I:%M:%S %p").lstrip("0")
    return f"{day} at {clock} UTC"


def money(value):
    return "Unavailable" if value is None else f"${value:,.2f}"


def identifier(value):
    return "—" if value is None else str(value)


def activity_name(value):
    names = {
        "CASH_IN": "Cash deposit",
        "CASH_OUT": "Cash withdrawal",
        "DEBIT": "Debit",
        "PAYMENT": "Payment",
        "TRANSFER": "Transfer",
    }
    return names.get(value, str(value))


def rule_info(rule):
    return RULES.get(rule, (rule.replace("_", " ").title(), "", "Rule Score"))


def show_table(rows, empty_message):
    if rows:
        st.dataframe(rows, hide_index=True)
    else:
        st.info(empty_message)


def show_transactions(transactions, account_id, *, balances=False):
    rows = []
    for tx in transactions:
        outgoing = tx["src_account_id"] == account_id
        activity = activity_name(tx["tx_type"])

        if tx["tx_type"] == "TRANSFER":
            activity = "Outgoing transfer" if outgoing else "Incoming transfer"

        row = {
            "Time (UTC)": format_utc(tx["ts"]),
            "Activity": activity,
            "From Account": identifier(tx["src_account_id"]),
            "To Account": identifier(tx["dst_account_id"]),
            "Amount": money(tx["amount"]),
            "Device ID": identifier(tx["device_id"]),
        }

        if tx["merchant_id"] is not None:
            row["Merchant ID"] = identifier(tx["merchant_id"])

        if balances:
            side = "src" if outgoing else "dst"
            row["Account Balance Before"] = money(tx[f"{side}_balance_before"])
            row["Account Balance After"] = money(tx[f"{side}_balance_after"])

        row["Transaction ID"] = identifier(tx["tx_id"])
        rows.append(row)

    if rows:
        st.dataframe(rows, hide_index=True, height="content")
    else:
        st.info("No matching transactions were found.")


def show_evidence(evidence, rule):
    rows = []
    for key, value in evidence.items():
        label = EVIDENCE_LABELS.get(key, key.replace("_", " ").title())

        if key == "total_amount":
            label = {
                "fan_in": "Total Amount Received",
                "structuring": "Total Amount Sent",
            }.get(rule, "Total Transaction Amount")

        if value is None:
            shown = "Unavailable"
        elif key in MONEY_FIELDS:
            shown = money(value)
        elif key in ("first_ts", "last_ts"):
            shown = format_utc(value)
        elif key == "tx_type":
            shown = activity_name(value)
        elif key == "clustering":
            shown = f"{float(value):.1%}"
        elif key == "amounts":
            shown = ", ".join(money(amount) for amount in value)
        elif isinstance(value, list):
            shown = ", ".join(str(item) for item in value)
        else:
            shown = str(value)

        rows.append({"Evidence": label, "Value": shown})

    show_table(rows, "No additional evidence was recorded for this alert.")


def show_fan_in(alert):
    account = alert["subject_id"]
    st.subheader("Incoming transfers and cash withdrawals")
    st.caption(
        "Follow the money in time order. Compare the sender and device on each row. "
        "This timeline includes all incoming transfers and withdrawals in the alert window."
    )

    rows = query(
        TRANSACTION_COLUMNS + """
        WHERE ts >= %s AND ts < %s
          AND (
              (tx_type = 'TRANSFER' AND dst_account_id = %s)
              OR (tx_type = 'CASH_OUT' AND src_account_id = %s)
          )
        ORDER BY ts, tx_id
        """,
        (alert["window_start"], alert["window_end"], account, account),
    )
    show_transactions(rows, account, balances=True)


def show_shared_device(alert):
    device = alert["subject_id"]
    st.subheader(f"Accounts that used device {device}")

    accounts = query(
        """
        SELECT account_id, use_count, first_seen, last_seen
        FROM account_devices
        WHERE device_id = %s
        ORDER BY first_seen, account_id
        """,
        (device,),
    )

    rows = [
        {
            "Account ID": identifier(row["account_id"]),
            "Number of Uses": row["use_count"],
            "First Used": format_utc(row["first_seen"]),
            "Last Used": format_utc(row["last_seen"]),
        }
        for row in accounts
    ]
    show_table(rows, "No account activity was found for this device.")


def show_high_frequency(alert):
    account = alert["subject_id"]
    st.subheader("Outgoing transactions during the flagged hour")

    rows = query(
        TRANSACTION_COLUMNS + """
        WHERE src_account_id = %s AND ts >= %s AND ts < %s
        ORDER BY ts, tx_id
        """,
        (account, alert["window_start"], alert["window_end"]),
    )
    show_transactions(rows, account)


def show_structuring(alert):
    account = alert["subject_id"]
    st.subheader("Transfers in the flagged amount range")

    rows = query(
        TRANSACTION_COLUMNS + """
        WHERE tx_type = 'TRANSFER'
          AND src_account_id = %s
          AND ts >= %s AND ts < %s
          AND amount >= (
              SELECT param_value FROM rule_parameters
              WHERE param_name = 'structuring_low'
          )
          AND amount < (
              SELECT param_value FROM rule_parameters
              WHERE param_name = 'structuring_high'
          )
        ORDER BY ts, tx_id
        """,
        (account, alert["window_start"], alert["window_end"]),
    )
    show_transactions(rows, account)


def show_unusual_amount(alert):
    evidence = alert["evidence"]
    st.subheader("Flagged transaction")

    amount = evidence.get("amount")
    median = evidence.get("account_median")
    if amount is not None and median is not None:
        st.write(
            f"The transaction amount was **{money(amount)}**. "
            f"The account's median transaction amount was **{money(median)}**."
        )

    rows = query(
        TRANSACTION_COLUMNS + " WHERE tx_id = %s",
        (evidence.get("tx_id"),),
    )
    show_transactions(rows, alert["subject_id"], balances=True)


def show_rapid_cashout(alert):
    account = alert["subject_id"]
    evidence = alert["evidence"]

    st.subheader("Flagged cash withdrawal")
    withdrawal = query(
        TRANSACTION_COLUMNS + " WHERE tx_id = %s",
        (evidence.get("cashout_tx_id"),),
    )
    show_transactions(withdrawal, account, balances=True)

    st.subheader("Incoming transfers during the alert period")
    st.caption("These rows show the transfers received from the start of the alert through the withdrawal.")

    transfers = query(
        TRANSACTION_COLUMNS + """
        WHERE tx_type = 'TRANSFER' AND dst_account_id = %s
          AND ts >= %s AND ts <= %s
        ORDER BY ts, tx_id
        """,
        (account, alert["window_start"], alert["window_end"]),
    )
    show_transactions(transfers, account)


def show_cycle(alert):
    evidence = alert["evidence"]
    members = evidence.get("members", [])
    amounts = evidence.get("amounts", [])
    st.subheader("Follow the transfer cycle")

    if len(members) != 3 or len(amounts) != 3:
        st.info("The alert does not contain the three accounts and amounts needed to display the cycle.")
        return

    rows = []
    for index, sender in enumerate(members):
        recipient = members[(index + 1) % len(members)]
        rows.append({
            "Transfer Order": index + 1,
            "From Account": identifier(sender),
            "To Account": identifier(recipient),
            "Amount": money(amounts[index]),
        })

    st.write("Follow the receiving account into the next row. The final transfer returns to the starting account.")
    st.dataframe(rows, hide_index=True)


def show_dense_group(alert):
    account = alert["subject_id"]
    st.subheader(f"Transfer partners of account {account}")

    neighbors = query(
        """
        SELECT b AS partner FROM undirected_transfer WHERE a = %s
        UNION ALL
        SELECT a AS partner FROM undirected_transfer WHERE b = %s
        ORDER BY partner
        """,
        (account, account),
    )
    partners = [row["partner"] for row in neighbors]

    if not partners:
        st.info("No transfer partners were found.")
        return

    pairs = query(
        """
        SELECT a, b
        FROM undirected_transfer
        WHERE a = ANY(%s::bigint[]) AND b = ANY(%s::bigint[])
        ORDER BY a, b
        """,
        (partners, partners),
    )

    possible_pairs = len(partners) * (len(partners) - 1) // 2
    st.write(
        f"This account had **{len(partners)} transfer partners**. "
        f"Transfers connected **{len(pairs)} of {possible_pairs} possible pairs** "
        "among those partners."
    )
    st.write("Partner accounts: " + ", ".join(str(partner) for partner in partners))

    rows = [
        {"Partner Account A": identifier(row["a"]),
         "Partner Account B": identifier(row["b"])}
        for row in pairs
    ]
    show_table(rows, "No transfers were found between the partner accounts.")


# Page header
alert_count = query("SELECT count(*) AS total FROM alerts")[0]["total"]
title_col, count_col = st.columns([3, 1])

with title_col:
    st.title("Fraud Investigation")
    st.caption("Choose an activity, select an alert, and follow the supporting evidence.")

with count_col:
    st.markdown(
        f'<div style="font-size:20px;font-weight:600">Total alerts</div>'
        f'<div style="font-size:64px;font-weight:700;line-height:1.1">{alert_count:,}</div>',
        unsafe_allow_html=True,
    )

st.divider()
st.header("Alert queue")

available_rules = {
    row["rule_name"] for row in query("SELECT DISTINCT rule_name FROM alerts")
}
if not available_rules:
    st.info("The alert queue is empty.")
    st.stop()

# Keep the presentation case first when that rule has alerts.
ordered_rules = [rule for rule in RULES if rule in available_rules]
ordered_rules.extend(sorted(available_rules.difference(RULES)))

selected_rule = st.selectbox(
    "Which activity would you like to investigate?",
    ordered_rules,
    format_func=lambda rule: rule_info(rule)[0],
)
_, description, score_heading = rule_info(selected_rule)
if description:
    st.write(description)

alerts = query(
    """
    SELECT alert_id, subject_type, subject_id, score,
           window_start, window_end, evidence
    FROM alerts
    WHERE rule_name = %s
    ORDER BY score DESC, alert_id
    """,
    (selected_rule,),
)
if not alerts:
    st.info("No alerts were found for this rule.")
    st.stop()

st.caption(f"{len(alerts)} alerts for this rule")

count_rules = {"fan_in", "shared_device", "high_frequency", "structuring"}
show_start = any(alert["window_start"] is not None for alert in alerts)
show_end = any(alert["window_end"] is not None for alert in alerts)

queue_rows = []

for alert in alerts:
    score = alert["score"]
    if selected_rule in count_rules:
        score = int(score)
    elif selected_rule == "dense_group":
        score = round(float(score) * 100, 2)
    else:
        score = float(score)

    row = {
        "Alert ID": alert["alert_id"],
        "Subject Type": alert["subject_type"].title(),
        "Subject ID": alert["subject_id"],
        score_heading: score,
    }

    if selected_rule == "fan_in":
        evidence = alert["evidence"] or {}
        row["Window Start (UTC)"] = format_utc(evidence.get("first_ts"))
        row["Window End (UTC)"] = format_utc(evidence.get("last_ts"))
    else:
        if show_start:
            row["Window Start (UTC)"] = format_utc(alert["window_start"])
        if show_end:
            row["Window End (UTC)"] = format_utc(alert["window_end"])

    queue_rows.append(row)

if selected_rule == "dense_group":
    st.caption("Connectivity is measured across the full transfer graph.")

st.dataframe(queue_rows, hide_index=True)


# Selected alert and its investigation details
st.divider()
st.header("Investigate an alert")

alerts_by_id = {alert["alert_id"]: alert for alert in alerts}


def alert_label(alert_id):
    alert = alerts_by_id[alert_id]
    return f"Alert {alert_id} - {alert['subject_type'].title()} {alert['subject_id']}"


selected_id = st.selectbox(
    "Choose an alert to inspect",
    options=list(alerts_by_id),
    format_func=alert_label,
    key=f"inspect_{selected_rule}",
)
selected_alert = alerts_by_id[selected_id]
evidence = selected_alert["evidence"] or {}
subject = selected_alert["subject_id"]
start = selected_alert["window_start"]
end = selected_alert["window_end"]

if selected_rule == "fan_in":
    st.write(
        f"Account **{subject}** received **{money(evidence['total_amount'])}** "
        f"from **{evidence['distinct_sources']} distinct senders**. "
        f"The first qualifying transfer arrived on "
        f"**{format_utc(evidence['first_ts'])}** and the last arrived on "
        f"**{format_utc(evidence['last_ts'])}**. "
        "Compare the sender and device on each row below to see whether "
        "different accounts used the same device."
    )

elif selected_rule == "shared_device":
    st.write(
        f"Device **{subject}** was used by **{evidence['account_count']} "
        "distinct accounts**. Each row below represents one of those accounts "
        "and shows how many times it used the device, when it first appeared "
        "on the device, and when it was last seen."
    )

elif selected_rule == "high_frequency":
    st.write(
        f"Account **{subject}** made **{evidence['tx_count']} outgoing "
        f"transactions** during the clock hour beginning **{format_utc(start)}**. "
        "The rule counts every outgoing transaction during that hour, "
        "so payments and cash withdrawals both contribute to the total."
    )

elif selected_rule == "structuring":
    parameters = query(
        """
        SELECT param_name, param_value
        FROM rule_parameters
        WHERE param_name IN ('structuring_low', 'structuring_high')
        """
    )
    limits = {row["param_name"]: row["param_value"] for row in parameters}
    hours = (end - start).total_seconds() / 3600

    st.write(
        f"Account **{subject}** sent **{evidence['tx_count']} transfers** "
        f"totaling **{money(evidence['total_amount'])}** in a **{hours:g}-hour "
        f"window**. Individual transfers ranged from "
        f"**{money(evidence['min_amount'])}** to **{money(evidence['max_amount'])}**. "
        f"The rule counts transfers of at least **{money(limits['structuring_low'])}** "
        f"and strictly below **{money(limits['structuring_high'])}**."
    )

elif selected_rule == "rapid_cashout":
    st.write(
        f"Account **{subject}** received **{evidence['inbound_count']} "
        f"qualifying incoming transfers** totaling **{money(evidence['inbound_amount'])}**. "
        f"It then withdrew **{money(evidence['cashout_amount'])}** on "
        f"**{format_utc(end)}**, leaving a balance of "
        f"**{money(evidence['balance_after'])}**."
    )

elif selected_rule == "unusual_amount":
    st.write(
        f"Account **{subject}** was flagged for a "
        f"**{activity_name(evidence['tx_type']).lower()}** of "
        f"**{money(evidence['amount'])}**. Its median transaction amount was "
        f"**{money(evidence['account_median'])}**. The row below identifies "
        "the transaction and shows how it changed the account balance."
    )

elif selected_rule == "cycle":
    members = evidence["members"]
    amounts = evidence["amounts"]
    st.write(
        f"Account **{subject}** participated in a three-transfer loop. "
        f"Account **{members[0]}** sent **{money(amounts[0])}** to **{members[1]}**, "
        f"which sent **{money(amounts[1])}** to **{members[2]}**. "
        f"The final transfer sent **{money(amounts[2])}** back to **{members[0]}**, "
        "closing the loop."
    )

elif selected_rule == "dense_group":
    degree = int(evidence["degree"])
    clustering = float(evidence["clustering"])
    possible_pairs = degree * (degree - 1) // 2

    st.write(
        f"Account **{subject}** exchanged money with **{degree} distinct "
        f"transfer partners**. Among those partners there were "
        f"**{possible_pairs} possible pairs**, and **{clustering:.1%}** "
        "of those pairs also exchanged money directly. The table below "
        "shows which partners were connected."
    )

detail_views = {
    "fan_in": show_fan_in,
    "shared_device": show_shared_device,
    "high_frequency": show_high_frequency,
    "structuring": show_structuring,
    "unusual_amount": show_unusual_amount,
    "rapid_cashout": show_rapid_cashout,
    "cycle": show_cycle,
    "dense_group": show_dense_group,
}

if selected_rule in detail_views:
    detail_views[selected_rule](selected_alert)
