"""Population size, scenario counts, and detection thresholds.

RISK_SCALE=tiny builds a small population for a fast end-to-end check.
The default scale is the laptop-sized study described in the project plan.
"""

import os

SCALE = os.environ.get("RISK_SCALE", "full")
SEED = 341
DSN = os.environ.get("DATABASE_URL", "postgresql://risk:risk@localhost:5432/risk")

EPOCH_YEAR = 2024
N_HOURS = 24 * 14
SCENARIO_STEP_START = 180
# Benign outgoing transactions are kept at or below this many dollars so that
# amount-based rules only see planted activity.
BACKGROUND_AMOUNT_CAP = 800
# Generator refuses to place more than this many benign outgoing rows in one hour.
BACKGROUND_MAX_PER_HOUR = 3

# pattern -> rules that must each fire on at least one member entity
EXPECTED_RULES = {
    "burst_cashout": ("rapid_cashout", "high_frequency"),
    "structuring": ("structuring",),
    "shared_device": ("shared_device",),
    "cycle": ("cycle",),
    "mule_fanin": ("fan_in",),
    "dense_group": ("dense_group",),
    "mule_shared_device": ("fan_in", "shared_device"),
}
BENIGN_PATTERN = "benign_shared_device"

RULE_PARAMETERS = (
    ("frequency_min_tx", 8),
    ("frequency_window_hours", 1),
    ("unusual_amount_min", 2000),
    ("unusual_amount_median_multiple", 10),
    ("structuring_low", 9000),
    ("structuring_high", 10000),
    ("structuring_min_count", 5),
    ("structuring_window_hours", 48),
    ("shared_device_min_accounts", 5),
    ("fanin_min_sources", 6),
    ("fanin_min_amount", 1000),
    ("fanin_window_hours", 24),
    ("cycle_min_amount", 1000),
    ("cycle_window_hours", 12),
    ("cycle_amount_ratio", 1.25),
    ("rapid_cashout_window_hours", 2),
    ("rapid_cashout_min_amount", 3000),
    ("rapid_cashout_min_transfer", 1000),
    ("dense_min_degree", 4),
    ("dense_min_clustering", 1),
)

if SCALE == "tiny":
    N_CUSTOMERS = 2_000
    SECOND_ACCOUNT_COUNT = 400
    N_MERCHANTS = 200
    N_DEVICES = 1_600
    TX_PER_ACCOUNT = (3, 5)
    SCENARIO_COUNTS = {
        "burst_cashout": 1,
        "structuring": 1,
        "shared_device": 1,
        "cycle": 1,
        "mule_fanin": 1,
        "dense_group": 1,
        "mule_shared_device": 1,
    }
elif SCALE == "full":
    N_CUSTOMERS = 50_000
    SECOND_ACCOUNT_COUNT = 12_500
    N_MERCHANTS = 5_000
    N_DEVICES = 40_000
    TX_PER_ACCOUNT = (4, 8)
    SCENARIO_COUNTS = {
        "burst_cashout": 5,
        "structuring": 5,
        "shared_device": 5,
        "cycle": 5,
        "mule_fanin": 5,
        "dense_group": 4,
        "mule_shared_device": 1,
    }
else:
    raise SystemExit(f"Unknown RISK_SCALE {SCALE!r}. Use 'full' or 'tiny'.")
