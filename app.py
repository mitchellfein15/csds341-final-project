from datetime import datetime, timezone
from html import escape
import json

import psycopg
import streamlit as st

from src.sqlutil import connect

st.set_page_config(page_title="Fraud Investigation", layout="wide")

# Each rule has a display name, an explanation, and a heading for its score.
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

RULE_BUTTONS = {
    "fan_in": "Fan-in",
    "shared_device": "Shared device",
    "rapid_cashout": "Rapid cash-out",
    "high_frequency": "High frequency",
    "unusual_amount": "Unusual amount",
    "structuring": "Structuring",
    "cycle": "Cycle",
    "dense_group": "Dense group",
}

COUNT_RULES = {"fan_in", "shared_device", "high_frequency", "structuring"}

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

CSS = """
.stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] {
  background-color: #f3efe7 !important;
  color: #1c1917;
}
[data-testid="stToolbar"], [data-testid="stDecoration"], footer { display: none !important; }
header[data-testid="stHeader"] { display: none !important; }
.block-container { padding-top: 0.85rem; padding-bottom: 1.25rem !important; max-width: 1120px; }
[data-testid="stMarkdownContainer"] p,
[data-testid="stMarkdownContainer"] li { font-size: 1.05rem; line-height: 1.45; }
div.stButton > button {
  width: 100%;
  min-height: 2.8rem;
  font-size: 1.02rem;
  font-weight: 600;
  border-radius: 10px;
}
.app-title {
  font-size: 1.65rem;
  font-weight: 700;
  letter-spacing: -0.03em;
  line-height: 1.1;
  color: #1c1917;
}
.app-sub { color: #5e584f; font-size: 1rem; margin-top: 0.2rem; }
.rail {
  display: flex;
  gap: 1.4rem;
  margin: 0.85rem 0 0.35rem;
  font-size: 0.98rem;
  font-weight: 600;
  color: #8a8378;
}
.rail .on { color: #8f2d2d; }
.step-title {
  font-size: 2rem;
  font-weight: 700;
  letter-spacing: -0.03em;
  line-height: 1.15;
  margin: 0.1rem 0 0.35rem;
  color: #1c1917;
}
.step-body {
  font-size: 1.16rem;
  line-height: 1.45;
  max-width: 46rem;
  margin: 0 0 0.2rem;
  color: #1c1917;
}
.metrics {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 0.75rem;
  margin: 0.15rem 0 0.9rem;
}
.metric, .flow-card {
  background: #fffdfb;
  border: 1px solid #e6dfd4;
  border-radius: 12px;
  padding: 0.75rem 0.9rem 0.8rem;
  color: #1c1917;
}
.metric { border-top: 3px solid #8f2d2d; }
.ml {
  font-size: 0.75rem;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: #6b655c;
  font-weight: 600;
}
.mv {
  font-size: 2.05rem;
  font-weight: 700;
  letter-spacing: -0.03em;
  line-height: 1.15;
  margin-top: 0.12rem;
  font-variant-numeric: tabular-nums;
  color: #1c1917;
}
.mn { color: #6b655c; margin-top: 0.12rem; font-size: 0.95rem; }
.flow {
  display: grid;
  grid-template-columns: 1fr 2.2rem 1fr 2.2rem 1fr;
  gap: 0.35rem;
  align-items: stretch;
  margin: 0.15rem 0 0.75rem;
}
.flow-card { padding: 0.45rem 0.8rem 0.5rem; }
.flow .mv { font-size: 1.8rem; }
.flow-card.hot { border: 2px solid #8f2d2d; }
.arrow {
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 1.7rem;
  color: #8f2d2d;
}
.callout {
  border-left: 4px solid #8f2d2d;
  background: #f8ecec;
  color: #1c1917;
  padding: 0.7rem 1rem;
  margin: 0 0 0.75rem;
  font-size: 1.15rem;
  font-weight: 600;
}
table.sheet {
  width: 100%;
  border-collapse: collapse;
  background: #fffdfb;
  border-radius: 12px;
  overflow: hidden;
  font-size: 1rem;
  font-variant-numeric: tabular-nums;
  color: #1c1917;
}
table.sheet th {
  text-align: left;
  font-size: 0.74rem;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: #6b655c;
  font-weight: 600;
  padding: 0.32rem 0.65rem;
  border-bottom: 1px solid #e6dfd4;
}
table.sheet td {
  padding: 0.1rem 0.65rem;
  border-bottom: 1px solid #f0ebe3;
  line-height: 1.25;
}
table.sheet tr.mark td { background: #f8ecec; font-weight: 700; }
table.sheet .num { text-align: right; }
td.device { color: #8f2d2d; font-weight: 700; }
.chips { display: flex; flex-wrap: wrap; gap: 0.45rem; margin: 0.1rem 0 0.7rem; }
.chip {
  background: #fffdfb;
  border: 1px solid #ddd4c8;
  border-radius: 999px;
  padding: 0.42rem 0.75rem;
  font-size: 1.05rem;
  color: #1c1917;
  font-variant-numeric: tabular-nums;
}
.chip.mule { background: #8f2d2d; color: white; border-color: #8f2d2d; font-weight: 700; }
.note { color: #3f3a34; font-size: 1.06rem; line-height: 1.45; margin: 0.1rem 0 0.55rem; }
.scale { color: #6b655c; font-size: 0.98rem; margin-top: 0.75rem; }
"""


def open_browse():
    st.session_state.mode = "Browse alerts"


@st.cache_data(ttl=3600, show_spinner=False)
def query(sql, params=()):
    with connect() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, tuple(params))
            columns = [column.name for column in cur.description]
            return [dict(zip(columns, row)) for row in cur.fetchall()]


def as_dict(value):
    if not value:
        return {}
    if isinstance(value, str):
        return json.loads(value)
    return value


def as_utc(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    return value.astimezone(timezone.utc)


def clock(value):
    value = as_utc(value)
    return value.strftime("%I:%M %p").lstrip("0")


def minutes_between(start, end):
    return int(round((as_utc(end) - as_utc(start)).total_seconds() / 60))


def format_utc(value):
    if value is None:
        return "Unavailable"
    value = as_utc(value)
    day = f"{value:%b} {value.day}, {value.year}"
    return f"{day} at {clock(value)} UTC"


def money(value):
    return "Unavailable" if value is None else f"${float(value):,.2f}"


def money_short(value):
    if value is None:
        return "Unavailable"
    number = float(value)
    if number.is_integer():
        return f"${number:,.0f}"
    return f"${number:,.2f}"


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


def plain_label(value):
    text = str(value).replace("_", " ")
    return text[:1].upper() + text[1:] if text else ""


def rule_info(rule):
    return RULES.get(rule, (rule.replace("_", " ").title(), "", "Rule Score"))


def format_score(rule, score):
    if rule in COUNT_RULES:
        return str(int(score))
    if rule == "dense_group":
        return f"{float(score) * 100:.2f}"
    return f"{float(score):,.2f}"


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
    evidence = as_dict(alert["evidence"])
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
    evidence = as_dict(alert["evidence"])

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
    evidence = as_dict(alert["evidence"])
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


def html_table(headers, rows, numeric=()):
    head = []
    for index, header in enumerate(headers):
        css = " class='num'" if index in numeric else ""
        head.append(f"<th{css}>{escape(header)}</th>")
    body = []
    for row_class, cells in rows:
        rendered = []
        for text, css in cells:
            class_attr = f" class='{css}'" if css else ""
            rendered.append(f"<td{class_attr}>{escape(str(text))}</td>")
        class_attr = f" class='{row_class}'" if row_class else ""
        body.append(f"<tr{class_attr}>{''.join(rendered)}</tr>")
    return (
        "<table class='sheet'><thead><tr>"
        + "".join(head)
        + "</tr></thead><tbody>"
        + "".join(body)
        + "</tbody></table>"
    )


def metric_card(label, value, note):
    return (
        "<div class='metric'>"
        f"<div class='ml'>{escape(label)}</div>"
        f"<div class='mv'>{escape(str(value))}</div>"
        f"<div class='mn'>{escape(note)}</div>"
        "</div>"
    )


def load_case():
    fanins = query(
        """
        SELECT alert_id, subject_id, score, window_start, window_end, evidence
        FROM alerts
        WHERE rule_name = 'fan_in'
        ORDER BY score DESC, subject_id
        LIMIT 6
        """
    )
    if not fanins:
        return None

    top = fanins[0]
    account_id = int(top["subject_id"])
    evidence = as_dict(top["evidence"])
    profile = query(
        "SELECT account_type FROM accounts WHERE account_id = %s",
        (account_id,),
    )
    devices = query(
        """
        SELECT d.device_id, d.device_type,
               count(DISTINCT others.account_id) AS cohort_size
        FROM account_devices ad
        JOIN devices d ON d.device_id = ad.device_id
        JOIN account_devices others ON others.device_id = ad.device_id
        WHERE ad.account_id = %s
        GROUP BY d.device_id, d.device_type
        ORDER BY cohort_size DESC, d.device_id
        """,
        (account_id,),
    )
    device = devices[0]
    device_id = int(device["device_id"])
    timeline = query(
        TRANSACTION_COLUMNS + """
        WHERE ts >= %s AND ts < %s
          AND (
              (tx_type = 'TRANSFER' AND dst_account_id = %s)
              OR (tx_type = 'CASH_OUT' AND src_account_id = %s)
          )
        ORDER BY ts, tx_id
        """,
        (top["window_start"], top["window_end"], account_id, account_id),
    )
    cohort = query(
        """
        SELECT account_id
        FROM account_devices
        WHERE device_id = %s
        ORDER BY account_id
        """,
        (device_id,),
    )
    shared = query(
        """
        SELECT alert_id, score
        FROM alerts
        WHERE rule_name = 'shared_device'
          AND subject_type = 'device'
          AND subject_id = %s
        """,
        (device_id,),
    )
    threshold_rows = query(
        """
        SELECT param_value
        FROM rule_parameters
        WHERE param_name = 'shared_device_min_accounts'
        """
    )
    counts = query(
        """
        SELECT
            (SELECT count(*) FROM accounts) AS accounts,
            (SELECT count(*) FROM transactions) AS transactions,
            (SELECT count(*) FROM alerts) AS alerts,
            (SELECT count(DISTINCT rule_name) FROM alerts) AS rules
        """
    )[0]
    return {
        "fanins": fanins,
        "account_id": account_id,
        "evidence": evidence,
        "account_type": profile[0]["account_type"] if profile else "",
        "device_id": device_id,
        "device_type": plain_label(device["device_type"]),
        "cohort_size": int(device["cohort_size"]),
        "timeline": timeline,
        "cohort": [int(row["account_id"]) for row in cohort],
        "shared": bool(shared),
        "threshold": int(float(threshold_rows[0]["param_value"])) if threshold_rows else None,
        "counts": counts,
    }


def render_header():
    subtitle = {
        "Walkthrough": "Three steps, starting from the alert queue.",
        "Browse alerts": "Open any rule. The highest score is selected first.",
    }[st.session_state.mode]
    title, picker = st.columns([2.4, 1])
    with title:
        st.html(
            "<div class='app-title'>Fraud investigation</div>"
            f"<div class='app-sub'>{escape(subtitle)}</div>"
        )
    with picker:
        st.radio(
            "Section",
            ["Walkthrough", "Browse alerts"],
            horizontal=True,
            label_visibility="collapsed",
            key="mode",
        )


def render_step_head(title, body, step):
    text_col, back_col, next_col = st.columns(
        [4.5, 1.05, 1.55], vertical_alignment="center"
    )
    with text_col:
        st.html(
            f"<div class='step-title'>{escape(title)}</div>"
            f"<p class='step-body'>{escape(body)}</p>"
        )
    with back_col:
        if step > 1 and st.button("Back", key=f"back-{step}", width="stretch"):
            st.session_state.step = step - 1
            st.rerun()
    with next_col:
        if step == 3:
            st.button(
                "Browse other rules",
                type="primary",
                on_click=open_browse,
                key="to-browse",
                width="stretch",
            )
            return
        label = "Follow the money" if step == 1 else "Open the device"
        if st.button(label, type="primary", key=f"next-{step}", width="stretch"):
            st.session_state.step = step + 1
            st.rerun()


def render_walkthrough(case):
    if case is None:
        st.info("The fan-in queue is empty, so the walkthrough has no case to open.")
        return

    step = min(3, max(1, int(st.session_state.step)))
    account_id = case["account_id"]
    evidence = case["evidence"]
    names = ["Queue", "Money", "Device"]
    rail = "".join(
        f"<span class='on'>{index} {name}</span>" if index == step else f"<span>{index} {name}</span>"
        for index, name in enumerate(names, start=1)
    )
    st.html(f"<div class='rail'>{rail}</div>")

    transfers = [tx for tx in case["timeline"] if tx["tx_type"] == "TRANSFER"]
    cashouts = [tx for tx in case["timeline"] if tx["tx_type"] == "CASH_OUT"]
    cashout = cashouts[-1] if cashouts else None
    device_ids = {tx["device_id"] for tx in case["timeline"]}
    same_device = len(device_ids) == 1 and case["device_id"] in device_ids

    if step == 1:
        render_queue_step(case, evidence, account_id)
    elif step == 2:
        render_money_step(case, transfers, cashout, same_device, account_id)
    else:
        render_device_step(case, transfers, account_id)


def render_queue_step(case, evidence, account_id):
    sources = int(evidence["distinct_sources"])
    span = minutes_between(evidence["first_ts"], evidence["last_ts"])
    render_step_head(
        "The queue puts this account first",
        "The fan-in rule scores an account by how many different accounts paid it "
        "a large amount in one day. This account scored the highest.",
        1,
    )
    cards = [
        metric_card("Account", account_id, plain_label(case["account_type"])),
        metric_card("Senders", sources, "distinct accounts"),
        metric_card("Received", money_short(evidence["total_amount"]), "during this window"),
        metric_card("Minutes", span, f"{clock(evidence['first_ts'])} to {clock(evidence['last_ts'])}"),
    ]
    st.html("<div class='metrics'>" + "".join(cards) + "</div>")

    rows = []
    other_scores = []
    for rank, alert in enumerate(case["fanins"], start=1):
        item = as_dict(alert["evidence"])
        sender_count = int(item.get("distinct_sources", 0))
        if rank > 1:
            other_scores.append(sender_count)
        rows.append((
            "mark" if rank == 1 else "",
            [
                (str(rank), ""),
                (str(alert["subject_id"]), ""),
                (str(sender_count), "num"),
                (money_short(item.get("total_amount")), "num"),
            ],
        ))
    if other_scores and all(score == other_scores[0] and score < sources for score in other_scores):
        note = f"The other fan-in alerts have {other_scores[0]} senders."
    elif other_scores and max(other_scores) < sources:
        note = f"The next highest count is {max(other_scores)} senders."
    else:
        note = "Sorted by the fan-in score."
    counts = case["counts"]
    st.html(
        f"<p class='note'>{escape(note)}</p>"
        + html_table(
            ["Rank", "Account", "Senders", "Received"],
            rows,
            numeric={2, 3},
        )
        + "<p class='scale'>"
        + escape(
            f"{counts['accounts']:,} accounts · {counts['transactions']:,} transactions · "
            f"{counts['alerts']:,} alerts across {counts['rules']} rules"
        )
        + "</p>"
    )


def render_money_step(case, transfers, cashout, same_device, account_id):
    amounts = [tx["amount"] for tx in transfers]
    same_amount = len({round(float(amount), 2) for amount in amounts}) == 1
    times = [as_utc(tx["ts"]) for tx in transfers]
    gaps = [(later - earlier).total_seconds() for earlier, later in zip(times, times[1:])]
    one_minute = bool(gaps) and all(50 <= gap <= 70 for gap in gaps)
    day = f"{times[0]:%B} {times[0].day}" if times else ""

    if same_amount and one_minute:
        lead = (
            f"On {day}, {len(transfers)} payments of {money_short(amounts[0])} "
            "arrived one minute apart."
        )
    elif times:
        span = minutes_between(times[0], times[-1])
        lead = f"On {day}, {len(transfers)} payments arrived over {span} minutes."
    else:
        lead = "This alert has no incoming payments in its window."

    if cashout is not None:
        balance = cashout["src_balance_after"]
        lead += (
            f" At {clock(cashout['ts'])} the withdrawal left a balance of {money(balance)}."
        )

    if cashout is not None and float(cashout["src_balance_after"]) == 0:
        title = f"{len(transfers)} payments, then a zero balance"
    else:
        title = f"{len(transfers)} payments into the account"
    render_step_head(title, lead, 2)

    each = money_short(amounts[0]) if same_amount and amounts else "—"
    received = money_short(case["evidence"].get("total_amount"))
    left = money(cashout["src_balance_after"]) if cashout is not None else "—"
    withdrawn = money(cashout["amount"]) if cashout is not None else "—"
    flow = f"""
    <div class="flow">
      <div class="flow-card">
        <div class="ml">{len(transfers)} senders</div>
        <div class="mv">{escape(each)}</div>
        <div class="mn">each payment</div>
      </div>
      <div class="arrow">→</div>
      <div class="flow-card hot">
        <div class="ml">Account {account_id}</div>
        <div class="mv">{escape(received)}</div>
        <div class="mn">received</div>
      </div>
      <div class="arrow">→</div>
      <div class="flow-card">
        <div class="ml">Balance left</div>
        <div class="mv">{escape(left)}</div>
        <div class="mn">withdrew {escape(withdrawn)}</div>
      </div>
    </div>
    """
    table_rows = []
    for tx in transfers:
        table_rows.append(("", [
            (clock(tx["ts"]), ""),
            (f"From {tx['src_account_id']}", ""),
            (money(tx["amount"]), "num"),
            (money(tx["dst_balance_after"]), "num"),
            (tx["device_id"], "device" if same_device else ""),
        ]))
    if cashout is not None:
        table_rows.append(("mark", [
            (clock(cashout["ts"]), ""),
            ("Cash withdrawal", ""),
            (money(cashout["amount"]), "num"),
            (money(cashout["src_balance_after"]), "num"),
            (cashout["device_id"], "device" if same_device else ""),
        ]))
    callout = ""
    if same_device:
        callout = (
            "<div class='callout'>Device "
            f"{case['device_id']}, a {escape(case['device_type'].lower())}, "
            "is on every row below.</div>"
        )
    st.html(flow + callout + html_table(
        ["Time", "What happened", "Amount", "Balance after", "Device"],
        table_rows,
        numeric={2, 3},
    ))


def render_device_step(case, transfers, account_id):
    threshold = case["threshold"]
    benign_limit = threshold - 1 if threshold is not None else None
    device_type = case["device_type"].lower()
    if case["shared"] and benign_limit is not None:
        body = (
            f"Ordinary sharing stops at {benign_limit} accounts. "
            f"This {device_type} has {case['cohort_size']}, so the shared-device "
            "rule had already flagged it."
        )
    else:
        body = (
            f"This {device_type} was used by {case['cohort_size']} accounts, "
            "including the account that received the payments."
        )
    render_step_head(f"One {device_type} ties the accounts together", body, 3)

    queued = "Yes" if case["shared"] else "No"
    line = str(threshold) if threshold is not None else "—"
    cards = [
        metric_card("Device", case["device_id"], case["device_type"]),
        metric_card("Accounts", case["cohort_size"], f"used this {device_type}"),
        metric_card("Rule line", line, "accounts to flag"),
        metric_card("In the queue", queued, "shared-device alert"),
    ]
    st.html("<div class='metrics'>" + "".join(cards) + "</div>")

    senders = {int(tx["src_account_id"]) for tx in transfers}
    cohort = sorted(case["cohort"], key=lambda item: (item != account_id, item))
    chips = []
    for member in cohort:
        if member == account_id:
            chips.append(f"<span class='chip mule'>{member} · received it</span>")
        else:
            chips.append(f"<span class='chip'>{member}</span>")
    st.html("<div class='chips'>" + "".join(chips) + "</div>")
    if set(cohort) == senders | {account_id}:
        st.html(
            "<p class='note'>The red account received the payments and withdrew "
            f"them on this {escape(device_type)}. The other accounts are the senders.</p>"
        )


def render_browse():
    available = {row["rule_name"] for row in query("SELECT DISTINCT rule_name FROM alerts")}
    if not available:
        st.info("The alert queue is empty.")
        return

    ordered = [rule for rule in RULES if rule in available]
    ordered.extend(sorted(available.difference(RULES)))
    counts = {
        row["rule_name"]: row["n"]
        for row in query("SELECT rule_name, count(*) AS n FROM alerts GROUP BY rule_name")
    }
    if st.session_state.get("rule") not in ordered:
        st.session_state.rule = "fan_in" if "fan_in" in ordered else ordered[0]

    st.html(
        "<p class='step-body'>Each button is one SQL rule. "
        "Pick a rule, then an alert, and the evidence opens underneath.</p>"
    )
    columns = st.columns(4)
    for index, rule in enumerate(ordered):
        label = f"{RULE_BUTTONS.get(rule, rule_info(rule)[0])} ({counts.get(rule, 0)})"
        with columns[index % 4]:
            if st.button(
                label,
                key=f"rule-{rule}",
                type="primary" if rule == st.session_state.rule else "secondary",
                width="stretch",
            ):
                st.session_state.rule = rule
                st.rerun()

    selected_rule = st.session_state.rule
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
        return

    alerts_by_id = {alert["alert_id"]: alert for alert in alerts}
    st.caption(f"{len(alerts)} alerts. The highest score is open. Type in the box to jump to another.")

    def alert_label(alert_id):
        alert = alerts_by_id[alert_id]
        score = format_score(selected_rule, alert["score"])
        return (
            f"Alert {alert_id} · {alert['subject_type'].title()} {alert['subject_id']}"
            f" · {score_heading} {score}"
        )

    selected_id = st.selectbox(
        "Choose an alert to inspect",
        options=list(alerts_by_id),
        format_func=alert_label,
        key=f"inspect_{selected_rule}",
    )
    selected_alert = alerts_by_id[selected_id]
    evidence = as_dict(selected_alert["evidence"])
    selected_alert = {**selected_alert, "evidence": evidence}
    subject = selected_alert["subject_id"]
    start = selected_alert["window_start"]
    end = selected_alert["window_end"]

    with st.container(border=True):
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

    show_start = any(alert["window_start"] is not None for alert in alerts)
    show_end = any(alert["window_end"] is not None for alert in alerts)
    with st.expander(f"Show all {len(alerts)} alerts for this rule"):
        if selected_rule == "dense_group":
            st.caption("Connectivity is measured across the full transfer graph.")
        queue_rows = []
        for alert in alerts:
            row = {
                "Alert ID": alert["alert_id"],
                "Subject Type": alert["subject_type"].title(),
                "Subject ID": alert["subject_id"],
                score_heading: format_score(selected_rule, alert["score"]),
            }
            item = as_dict(alert["evidence"])
            if selected_rule == "fan_in":
                row["Window Start (UTC)"] = format_utc(item.get("first_ts"))
                row["Window End (UTC)"] = format_utc(item.get("last_ts"))
            else:
                if show_start:
                    row["Window Start (UTC)"] = format_utc(alert["window_start"])
                if show_end:
                    row["Window End (UTC)"] = format_utc(alert["window_end"])
            queue_rows.append(row)
        st.dataframe(queue_rows, hide_index=True)


def main():
    if "mode" not in st.session_state:
        st.session_state.mode = "Walkthrough"
    if "step" not in st.session_state:
        st.session_state.step = 1
    st.html(f"<style>{CSS}</style>")
    render_header()
    try:
        if st.session_state.mode == "Walkthrough":
            render_walkthrough(load_case())
        else:
            render_browse()
    except psycopg.OperationalError:
        st.error(
            "The database is not reachable. Start Docker Desktop, run "
            "`docker compose up -d` in the project folder, and reload this page."
        )


main()
