-- Secondary indexes for investigation access paths.
-- Primary keys already exist. This file is what the before/after study applies.

-- Recent activity and outbound hops for one account, ordered by time.
create index if not exists tx_src_ts_idx on transactions (src_account_id, ts);

-- Inbound transfers and fan-in lookups.
create index if not exists tx_dst_ts_idx on transactions (dst_account_id, ts);

-- Type-and-time slices such as "payments on a given day".
create index if not exists tx_type_ts_idx on transactions (tx_type, ts);

-- "Who else used this device?" The primary key is (account_id, device_id),
-- which does not serve a device_id predicate.
create index if not exists account_devices_device_idx on account_devices (device_id);

-- Alerts already open on one subject. On a small alert table the planner may
-- still choose a sequential scan; the index is the access path once alerts grow.
create index if not exists alerts_subject_idx on alerts (subject_type, subject_id);
