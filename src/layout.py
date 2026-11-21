"""CSV column order shared by the generator and the loader."""

TABLES = (
    ("customers", ("customer_id", "full_name", "region", "created_at")),
    ("devices", ("device_id", "device_type", "first_seen")),
    ("merchants", ("merchant_id", "merchant_name", "category", "risk_tier")),
    ("accounts", ("account_id", "customer_id", "account_type", "opened_at", "status")),
    (
        "account_devices",
        ("account_id", "device_id", "first_seen", "last_seen", "use_count"),
    ),
    (
        "transactions",
        (
            "tx_id",
            "ts",
            "step",
            "tx_type",
            "amount",
            "src_account_id",
            "dst_account_id",
            "merchant_id",
            "device_id",
            "src_balance_before",
            "src_balance_after",
            "dst_balance_before",
            "dst_balance_after",
        ),
    ),
    ("ground_truth", ("scenario_id", "pattern", "entity_type", "entity_id", "role")),
)
