"""Build a seeded PaySim-style population with labeled suspicious scenarios.

Benign amounts are capped, and benign device sharing stops at four accounts.
Planted scenarios sit above the detection thresholds and are recorded in
ground_truth. Detection SQL is not given that table.
"""

import csv
import json
import random
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.config import (
    BACKGROUND_AMOUNT_CAP,
    BACKGROUND_MAX_PER_HOUR,
    BENIGN_PATTERN,
    EPOCH_YEAR,
    N_CUSTOMERS,
    N_DEVICES,
    N_HOURS,
    N_MERCHANTS,
    RULE_PARAMETERS,
    SCALE,
    SCENARIO_COUNTS,
    SCENARIO_STEP_START,
    SECOND_ACCOUNT_COUNT,
    SEED,
    TX_PER_ACCOUNT,
)
from src.layout import TABLES
from src.sqlutil import DATA

EPOCH = datetime(EPOCH_YEAR, 1, 1, tzinfo=timezone.utc)
REGIONS = ("north", "south", "east", "west", "central")
CATEGORIES = ("grocery", "fuel", "telecom", "restaurant", "retail", "travel")
TYPE_BOUNDS = (
    (40, "PAYMENT"),
    (58, "CASH_IN"),
    (72, "CASH_OUT"),
    (82, "DEBIT"),
    (100, "TRANSFER"),
)


def at(step, minute=0, second=0):
    return EPOCH + timedelta(hours=step, minutes=minute, seconds=second)


def money(cents):
    cents = int(cents)
    sign = "-" if cents < 0 else ""
    cents = abs(cents)
    return f"{sign}{cents // 100}.{cents % 100:02d}"


def fmt_ts(value):
    return value.strftime("%Y-%m-%d %H:%M:%S+00")


def cell(value):
    if value is None:
        return r"\N"
    if isinstance(value, datetime):
        return fmt_ts(value)
    return str(value)


class World:
    def __init__(self):
        self.customers = []
        self.accounts = []
        self.account_ids = []
        self.devices = []
        self.merchants = []
        self.events = []
        self.kept = []
        self.truth = []
        self.truth_keys = set()
        self.primary = {}
        self.device_type = {}
        self.quiet = {}
        self.reserved = set()
        self.isolated = set()
        self.rings = {}
        self.scenarios = []
        self.start_balance = {}
        self.hour_out = defaultdict(int)
        self.seq = 0
        self.account_devices = []
        self.next_device_id = N_DEVICES + 1
        self.scenario_id = 1


def device_capacities(n_devices):
    n4 = max(1, n_devices // 40)
    n3 = max(1, n_devices // 8)
    n2 = max(1, (n_devices * 3) // 10)
    n1 = n_devices - (n4 + n3 + n2)
    if n1 <= 0:
        raise SystemExit("Device capacity mix does not fit the device count.")
    return [1] * n1 + [2] * n2 + [3] * n3 + [4] * n4


def choose_type(rng):
    roll = rng.randrange(100)
    for bound, name in TYPE_BOUNDS:
        if roll < bound:
            return name
    return "PAYMENT"


def benign_amount(rng):
    dollars = min(max(rng.lognormvariate(3.8, 0.65), 1.0), BACKGROUND_AMOUNT_CAP)
    return int(round(dollars * 100))


def opening_balance(rng):
    dollars = min(max(rng.lognormvariate(8.2, 0.35), 1500.0), 20000.0)
    return int(round(dollars * 100))


def add_truth(world, scenario_id, pattern, entity_type, entity_id, role):
    key = (scenario_id, pattern, entity_type, entity_id, role)
    if key in world.truth_keys:
        return
    world.truth_keys.add(key)
    world.truth.append(
        {
            "scenario_id": scenario_id,
            "pattern": pattern,
            "entity_type": entity_type,
            "entity_id": entity_id,
            "role": role,
        }
    )


def add_event(world, **fields):
    world.seq += 1
    event = {
        "seq": world.seq,
        "origin": "background",
        "protected": False,
        "drain": False,
        "scenario_id": None,
        "min_cents": None,
        "merchant": None,
        "src": None,
        "dst": None,
        **fields,
    }
    world.events.append(event)
    return event


def choose_step(world, rng, account_id):
    span = world.quiet.get(account_id)
    for _ in range(80):
        step = rng.randrange(N_HOURS)
        if span and span[0] - 6 <= step <= span[1] + 6:
            continue
        if world.hour_out[(account_id, step)] >= BACKGROUND_MAX_PER_HOUR:
            continue
        return step
    raise RuntimeError(f"No free hour for account {account_id}")


def take(pool, n):
    if len(pool) < n:
        raise RuntimeError(f"Need {n} singleton accounts, have {len(pool)}")
    chosen = pool[:n]
    del pool[:n]
    return chosen


def hold(world, accounts, step_lo, step_hi, isolated=False):
    for account_id in accounts:
        if account_id in world.reserved:
            raise RuntimeError(f"Account {account_id} was reserved twice")
        world.reserved.add(account_id)
        world.quiet[account_id] = (step_lo, step_hi)
        if isolated:
            world.isolated.add(account_id)


def new_ring(world, accounts, step):
    device_id = world.next_device_id
    world.next_device_id += 1
    world.devices.append(
        {
            "device_id": device_id,
            "device_type": "phone",
            "first_seen": at(step),
        }
    )
    world.device_type[device_id] = "phone"
    world.rings[device_id] = set(accounts)
    return device_id


def random_destination(world, rng, src, dest_pool):
    for _ in range(30):
        dst = dest_pool[rng.randrange(len(dest_pool))]
        if dst != src:
            return dst
    raise RuntimeError("No destination account available")


def build_entities(world, rng):
    for customer_id in range(1, N_CUSTOMERS + 1):
        created = EPOCH - timedelta(days=rng.randint(40, 500))
        world.customers.append(
            {
                "customer_id": customer_id,
                "full_name": f"Customer {customer_id}",
                "region": REGIONS[(customer_id + rng.randrange(5)) % len(REGIONS)],
                "created_at": created,
            }
        )
    second = set(rng.sample(range(1, N_CUSTOMERS + 1), SECOND_ACCOUNT_COUNT))
    account_id = 1
    for customer in world.customers:
        customer_id = customer["customer_id"]
        primary_type = "mobile_money" if rng.randrange(10) < 7 else "checking"
        world.accounts.append(
            {
                "account_id": account_id,
                "customer_id": customer_id,
                "account_type": primary_type,
                "opened_at": customer["created_at"] + timedelta(days=1),
                "status": "open",
            }
        )
        world.start_balance[account_id] = opening_balance(rng)
        account_id += 1
        if customer_id in second:
            other = "checking" if primary_type == "mobile_money" else "mobile_money"
            world.accounts.append(
                {
                    "account_id": account_id,
                    "customer_id": customer_id,
                    "account_type": other,
                    "opened_at": customer["created_at"] + timedelta(days=2),
                    "status": "open",
                }
            )
            world.start_balance[account_id] = opening_balance(rng)
            account_id += 1
    world.account_ids = [row["account_id"] for row in world.accounts]

    capacities = device_capacities(N_DEVICES)
    if sum(capacities) < len(world.accounts):
        raise RuntimeError("Not enough device slots for the account population")
    slots = []
    for device_id, capacity in enumerate(capacities, start=1):
        slots.extend([device_id] * capacity)
    rng.shuffle(slots)
    members = defaultdict(list)
    for account, device_id in zip(world.accounts, slots):
        world.primary[account["account_id"]] = device_id
        members[device_id].append(account["account_id"])
    for device_id in range(1, N_DEVICES + 1):
        device_type = ("phone", "tablet", "desktop")[device_id % 3]
        world.device_type[device_id] = device_type
        world.devices.append(
            {
                "device_id": device_id,
                "device_type": device_type,
                "first_seen": EPOCH,
            }
        )
        if len(members[device_id]) >= 2:
            add_truth(
                world,
                0,
                BENIGN_PATTERN,
                "device",
                device_id,
                "shared",
            )
    world.device_members = members

    for merchant_id in range(1, N_MERCHANTS + 1):
        roll = rng.randrange(100)
        if roll < 85:
            tier = "low"
        elif roll < 97:
            tier = "medium"
        else:
            tier = "high"
        world.merchants.append(
            {
                "merchant_id": merchant_id,
                "merchant_name": f"Merchant {merchant_id}",
                "category": CATEGORIES[merchant_id % len(CATEGORIES)],
                "risk_tier": tier,
            }
        )


def singleton_pool(world, rng):
    pool = [
        account_id
        for account_id, device_id in world.primary.items()
        if len(world.device_members[device_id]) == 1
    ]
    rng.shuffle(pool)
    return pool


def allocate_scenarios(world, rng):
    pool = singleton_pool(world, rng)
    step = SCENARIO_STEP_START

    def claim(pattern, accounts, span, isolated=False, device_accounts=None):
        nonlocal step
        scenario_id = world.scenario_id
        world.scenario_id += 1
        step_lo = step
        step_hi = step + span
        step += span + 3
        hold(world, accounts, step_lo, step_hi, isolated=isolated)
        device_id = None
        if device_accounts is not None:
            device_id = new_ring(world, device_accounts, step_lo)
            add_truth(world, scenario_id, pattern, "device", device_id, "device")
        for account_id in accounts:
            add_truth(world, scenario_id, pattern, "account", account_id, "member")
        world.scenarios.append(
            {
                "scenario_id": scenario_id,
                "pattern": pattern,
                "step": step_lo,
                "span": span,
                "accounts": list(accounts),
                "device_id": device_id,
            }
        )
        return world.scenarios[-1]

    for _ in range(SCENARIO_COUNTS["burst_cashout"]):
        accounts = take(pool, 5)
        claim("burst_cashout", accounts, 0)
    for _ in range(SCENARIO_COUNTS["structuring"]):
        claim("structuring", take(pool, 1), 0)
    for _ in range(SCENARIO_COUNTS["shared_device"]):
        accounts = take(pool, 6)
        claim("shared_device", accounts, 0, device_accounts=accounts)
    for _ in range(SCENARIO_COUNTS["cycle"]):
        claim("cycle", take(pool, 3), 0)
    for _ in range(SCENARIO_COUNTS["mule_fanin"]):
        claim("mule_fanin", take(pool, 8), 0)
    for _ in range(SCENARIO_COUNTS["dense_group"]):
        claim("dense_group", take(pool, 5), 12, isolated=True)
    accounts = take(pool, 11)
    claim("mule_shared_device", accounts, 0, device_accounts=accounts)


def add_background(world, rng):
    low, high = TX_PER_ACCOUNT
    for index, account_id in enumerate(world.account_ids, start=1):
        if index % 10000 == 0:
            print(f"  background accounts {index}")
        for _ in range(rng.randint(low, high)):
            step = choose_step(world, rng, account_id)
            minute = rng.randrange(60)
            second = rng.randrange(60)
            tx_type = choose_type(rng)
            if account_id in world.isolated and tx_type == "TRANSFER":
                tx_type = "PAYMENT"
            amount = benign_amount(rng)
            device = world.primary[account_id]
            ts = at(step, minute, second)
            if tx_type == "TRANSFER":
                dst = None
                for _try in range(40):
                    candidate = world.account_ids[rng.randrange(len(world.account_ids))]
                    if candidate != account_id and candidate not in world.isolated:
                        dst = candidate
                        break
                if dst is None:
                    tx_type = "PAYMENT"
            if tx_type == "TRANSFER":
                add_event(
                    world,
                    ts=ts,
                    step=step,
                    tx_type="TRANSFER",
                    amount=amount,
                    src=account_id,
                    dst=dst,
                    device=device,
                )
                world.hour_out[(account_id, step)] += 1
            elif tx_type == "PAYMENT":
                add_event(
                    world,
                    ts=ts,
                    step=step,
                    tx_type="PAYMENT",
                    amount=amount,
                    src=account_id,
                    merchant=rng.randrange(1, N_MERCHANTS + 1),
                    device=device,
                )
                world.hour_out[(account_id, step)] += 1
            elif tx_type == "CASH_OUT":
                add_event(
                    world,
                    ts=ts,
                    step=step,
                    tx_type="CASH_OUT",
                    amount=amount,
                    src=account_id,
                    device=device,
                )
                world.hour_out[(account_id, step)] += 1
            elif tx_type == "DEBIT":
                add_event(
                    world,
                    ts=ts,
                    step=step,
                    tx_type="DEBIT",
                    amount=amount,
                    src=account_id,
                    device=device,
                )
                world.hour_out[(account_id, step)] += 1
            else:
                add_event(
                    world,
                    ts=ts,
                    step=step,
                    tx_type="CASH_IN",
                    amount=amount,
                    dst=account_id,
                    device=device,
                )


def plant(world, rng):
    ordinary = [
        account_id
        for account_id in world.account_ids
        if account_id not in world.reserved and account_id not in world.isolated
    ]
    if len(ordinary) < 20:
        raise RuntimeError("Not enough ordinary accounts to receive planted transfers")

    def destination(src):
        return random_destination(world, rng, src, ordinary)

    for scenario in world.scenarios:
        pattern = scenario["pattern"]
        step = scenario["step"]
        accounts = scenario["accounts"]
        device_id = scenario["device_id"]
        if pattern == "burst_cashout":
            sink, senders = accounts[0], accounts[1:]
            add_truth(world, scenario["scenario_id"], pattern, "account", sink, "sink")
            for sender in senders:
                add_truth(world, scenario["scenario_id"], pattern, "account", sender, "sender")
            for offset in range(8):
                add_event(
                    world,
                    origin="planted",
                    protected=True,
                    ts=at(step, 1 + offset, 5),
                    step=step,
                    tx_type="PAYMENT",
                    amount=2_000,
                    src=sink,
                    merchant=(offset % N_MERCHANTS) + 1,
                    device=world.primary[sink],
                    scenario_id=scenario["scenario_id"],
                )
            for index, sender in enumerate(senders):
                add_event(
                    world,
                    origin="planted",
                    protected=True,
                    ts=at(step, 20 + index * 4),
                    step=step,
                    tx_type="TRANSFER",
                    amount=400_000,
                    min_cents=400_000,
                    src=sender,
                    dst=sink,
                    device=world.primary[sender],
                    scenario_id=scenario["scenario_id"],
                )
            add_event(
                world,
                origin="planted",
                drain=True,
                ts=at(step, 50),
                step=step,
                tx_type="CASH_OUT",
                amount=1,
                min_cents=300_000,
                src=sink,
                device=world.primary[sink],
                scenario_id=scenario["scenario_id"],
            )
        elif pattern == "structuring":
            src = accounts[0]
            for offset in range(8):
                amount = rng.randint(910_000, 989_900)
                add_event(
                    world,
                    origin="planted",
                    protected=True,
                    ts=at(step, 5 + offset * 3, 10),
                    step=step,
                    tx_type="TRANSFER",
                    amount=amount,
                    min_cents=900_000,
                    src=src,
                    dst=destination(src),
                    device=world.primary[src],
                    scenario_id=scenario["scenario_id"],
                )
        elif pattern == "shared_device":
            for index, account_id in enumerate(accounts):
                add_event(
                    world,
                    origin="planted",
                    protected=True,
                    ts=at(step, 10 + index),
                    step=step,
                    tx_type="CASH_OUT",
                    amount=400_000,
                    min_cents=400_000,
                    src=account_id,
                    device=device_id,
                    scenario_id=scenario["scenario_id"],
                )
        elif pattern == "cycle":
            a, b, c = accounts
            legs = (
                (a, b, 450_000, 10),
                (b, c, 470_000, 20),
                (c, a, 490_000, 30),
            )
            for src, dst, amount, minute in legs:
                add_event(
                    world,
                    origin="planted",
                    protected=True,
                    ts=at(step, minute),
                    step=step,
                    tx_type="TRANSFER",
                    amount=amount,
                    min_cents=amount,
                    src=src,
                    dst=dst,
                    device=world.primary[src],
                    scenario_id=scenario["scenario_id"],
                )
        elif pattern == "mule_fanin":
            mule, senders = accounts[0], accounts[1:]
            add_truth(world, scenario["scenario_id"], pattern, "account", mule, "mule")
            for index, sender in enumerate(senders):
                add_truth(world, scenario["scenario_id"], pattern, "account", sender, "sender")
                add_event(
                    world,
                    origin="planted",
                    protected=True,
                    ts=at(step, 5 + index * 2),
                    step=step,
                    tx_type="TRANSFER",
                    amount=200_000,
                    min_cents=200_000,
                    src=sender,
                    dst=mule,
                    device=world.primary[sender],
                    scenario_id=scenario["scenario_id"],
                )
            add_event(
                world,
                origin="planted",
                drain=True,
                ts=at(step, 45),
                step=step,
                tx_type="CASH_OUT",
                amount=1,
                min_cents=300_000,
                src=mule,
                device=world.primary[mule],
                scenario_id=scenario["scenario_id"],
            )
        elif pattern == "dense_group":
            cursor = 0
            for src in accounts:
                for dst in accounts:
                    if src == dst:
                        continue
                    add_event(
                        world,
                        origin="planted",
                        protected=True,
                        ts=at(step + (cursor % 12), 10 + (cursor % 20)),
                        step=step + (cursor % 12),
                        tx_type="TRANSFER",
                        amount=rng.randint(20_000, 60_000),
                        min_cents=10_000,
                        src=src,
                        dst=dst,
                        device=world.primary[src],
                        scenario_id=scenario["scenario_id"],
                    )
                    cursor += 1
        elif pattern == "mule_shared_device":
            mule, senders = accounts[0], accounts[1:]
            add_truth(world, scenario["scenario_id"], pattern, "account", mule, "mule")
            for index, sender in enumerate(senders):
                add_truth(world, scenario["scenario_id"], pattern, "account", sender, "sender")
                add_event(
                    world,
                    origin="planted",
                    protected=True,
                    ts=at(step, 4 + index),
                    step=step,
                    tx_type="TRANSFER",
                    amount=250_000,
                    min_cents=250_000,
                    src=sender,
                    dst=mule,
                    device=device_id,
                    scenario_id=scenario["scenario_id"],
                )
                add_event(
                    world,
                    origin="planted",
                    protected=True,
                    ts=at(step, 28 + index),
                    step=step,
                    tx_type="CASH_OUT",
                    amount=100_000,
                    min_cents=100_000,
                    src=sender,
                    device=device_id,
                    scenario_id=scenario["scenario_id"],
                )
            add_event(
                world,
                origin="planted",
                drain=True,
                ts=at(step, 55),
                step=step,
                tx_type="CASH_OUT",
                amount=1,
                min_cents=300_000,
                src=mule,
                device=device_id,
                scenario_id=scenario["scenario_id"],
            )
        else:
            raise RuntimeError(f"Unknown pattern {pattern}")


def apply_event(event, balances, kept):
    src = event["src"]
    dst = event["dst"]
    amount = event["amount"]
    src_before = src_after = dst_before = dst_after = None
    if src is not None:
        src_before = balances[src]
        if balances[src] < amount:
            raise RuntimeError(f"Overdraft on account {src}")
        balances[src] -= amount
        src_after = balances[src]
    if dst is not None:
        dst_before = balances[dst]
        balances[dst] += amount
        dst_after = balances[dst]
    event["src_before"] = src_before
    event["src_after"] = src_after
    event["dst_before"] = dst_before
    event["dst_after"] = dst_after
    kept.append(event)


def simulate(world):
    world.events.sort(key=lambda event: (event["ts"], event["seq"]))
    balances = dict(world.start_balance)
    kept = []
    for event in world.events:
        src = event["src"]
        if event["drain"]:
            event["amount"] = balances[src]
            if event["amount"] < 1:
                continue
        elif src is not None and balances[src] < event["amount"]:
            if event["protected"]:
                short = event["amount"] - balances[src]
                topup = {
                    "seq": event["seq"],
                    "origin": "topup",
                    "protected": False,
                    "drain": False,
                    "scenario_id": event["scenario_id"],
                    "min_cents": None,
                    "ts": event["ts"] - timedelta(seconds=1),
                    "step": event["step"],
                    "tx_type": "CASH_IN",
                    "amount": short,
                    "src": None,
                    "dst": src,
                    "merchant": None,
                    "device": world.primary[src],
                }
                apply_event(topup, balances, kept)
            else:
                event["amount"] = balances[src]
                if event["amount"] < 1:
                    continue
        apply_event(event, balances, kept)
    world.kept = kept


def aggregate_devices(world):
    usage = {}
    for event in world.kept:
        if event["tx_type"] == "CASH_IN":
            account_id = event["dst"]
        else:
            account_id = event["src"]
        key = (account_id, event["device"])
        row = usage.get(key)
        if row is None:
            usage[key] = {
                "account_id": account_id,
                "device_id": event["device"],
                "first_seen": event["ts"],
                "last_seen": event["ts"],
                "use_count": 1,
            }
        else:
            row["first_seen"] = min(row["first_seen"], event["ts"])
            row["last_seen"] = max(row["last_seen"], event["ts"])
            row["use_count"] += 1
    world.account_devices = sorted(
        usage.values(), key=lambda row: (row["account_id"], row["device_id"])
    )


def validate(world):
    if not world.kept:
        raise RuntimeError("Simulation produced no transactions")
    cohorts = defaultdict(set)
    for row in world.account_devices:
        cohorts[row["device_id"]].add(row["account_id"])
    benign_max = 0
    for device_id, accounts in cohorts.items():
        if device_id in world.rings:
            if accounts != world.rings[device_id]:
                raise RuntimeError(
                    f"Ring device {device_id} cohort {sorted(accounts)} "
                    f"!= {sorted(world.rings[device_id])}"
                )
            if len(accounts) < 5:
                raise RuntimeError(f"Ring device {device_id} is below the sharing rule")
        else:
            benign_max = max(benign_max, len(accounts))
            if len(accounts) >= 5:
                raise RuntimeError(f"Benign device {device_id} reached {len(accounts)} accounts")
    hour_max = max(world.hour_out.values(), default=0)
    if hour_max > BACKGROUND_MAX_PER_HOUR:
        raise RuntimeError(f"Background hour count {hour_max} exceeds the cap")
    for event in world.kept:
        if event["origin"] == "background" and event["amount"] > BACKGROUND_AMOUNT_CAP * 100:
            raise RuntimeError("Background amount escaped the cap")
        if event["min_cents"] is not None and event["amount"] < event["min_cents"]:
            raise RuntimeError(
                f"Planted amount {event['amount']} fell below {event['min_cents']}"
            )
        if event["drain"] and event["src_after"] != 0:
            raise RuntimeError("Drain cash-out did not zero the account")
        if event["amount"] <= 0:
            raise RuntimeError("Non-positive amount survived simulation")
        if event["tx_type"] == "TRANSFER" and event["src"] == event["dst"]:
            raise RuntimeError("Self-transfer")
    patterns = {scenario["pattern"] for scenario in world.scenarios}
    missing = set(SCENARIO_COUNTS) - patterns
    if missing:
        raise RuntimeError(f"Missing patterns: {sorted(missing)}")
    expected_drains = (
        SCENARIO_COUNTS["burst_cashout"]
        + SCENARIO_COUNTS["mule_fanin"]
        + SCENARIO_COUNTS["mule_shared_device"]
    )
    actual_drains = sum(1 for event in world.kept if event["drain"])
    if actual_drains != expected_drains:
        raise RuntimeError(f"Expected {expected_drains} drain cash-outs, kept {actual_drains}")
    planted = [event for event in world.events if event["min_cents"] is not None]
    kept_ids = {event["seq"] for event in world.kept}
    missing_planted = [event for event in planted if event["seq"] not in kept_ids]
    if missing_planted:
        raise RuntimeError(f"{len(missing_planted)} planted events were dropped during simulation")
    world.benign_max_cohort = benign_max
    world.background_hour_max = hour_max


def write_csv(path, columns, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(columns)
        for row in rows:
            writer.writerow([cell(row[column]) for column in columns])


def transaction_rows(world):
    rows = []
    for tx_id, event in enumerate(world.kept, start=1):
        rows.append(
            {
                "tx_id": tx_id,
                "ts": event["ts"],
                "step": event["step"],
                "tx_type": event["tx_type"],
                "amount": money(event["amount"]),
                "src_account_id": event["src"],
                "dst_account_id": event["dst"],
                "merchant_id": event["merchant"],
                "device_id": event["device"],
                "src_balance_before": None if event["src_before"] is None else money(event["src_before"]),
                "src_balance_after": None if event["src_after"] is None else money(event["src_after"]),
                "dst_balance_before": None if event["dst_before"] is None else money(event["dst_before"]),
                "dst_balance_after": None if event["dst_after"] is None else money(event["dst_after"]),
            }
        )
    return rows


def write_outputs(world):
    rows_by_table = {
        "customers": world.customers,
        "devices": world.devices,
        "merchants": world.merchants,
        "accounts": world.accounts,
        "account_devices": world.account_devices,
        "transactions": transaction_rows(world),
        "ground_truth": sorted(
            world.truth,
            key=lambda row: (
                row["scenario_id"],
                row["pattern"],
                row["entity_type"],
                row["entity_id"],
                row["role"],
            ),
        ),
    }
    for name, columns in TABLES:
        write_csv(DATA / f"{name}.csv", columns, rows_by_table[name])
    summary = {
        "scale": SCALE,
        "seed": SEED,
        "customers": len(world.customers),
        "accounts": len(world.accounts),
        "devices": len(world.devices),
        "merchants": len(world.merchants),
        "transactions": len(world.kept),
        "account_devices": len(world.account_devices),
        "scenarios": world.scenarios,
        "benign_max_cohort": world.benign_max_cohort,
        "background_hour_max": world.background_hour_max,
        "rule_parameters": RULE_PARAMETERS,
    }
    (DATA / "summary.json").write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
    print(
        f"Wrote {summary['transactions']} transactions, "
        f"{len(world.scenarios)} scenarios, "
        f"benign device cohort max {world.benign_max_cohort}"
    )


def main():
    rng = random.Random(SEED)
    world = World()
    print(f"Generating {SCALE} population with seed {SEED}")
    build_entities(world, rng)
    allocate_scenarios(world, rng)
    print(f"  {len(world.accounts)} accounts, {len(world.scenarios)} scenarios")
    add_background(world, rng)
    plant(world, rng)
    print(f"  simulating {len(world.events)} events")
    simulate(world)
    aggregate_devices(world)
    validate(world)
    write_outputs(world)


if __name__ == "__main__":
    main()
