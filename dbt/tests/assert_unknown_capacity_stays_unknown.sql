-- Missing is not zero: without a capacity, nothing measured against it can have a value.
SELECT station_id, capacity, share_days_swing_over_capacity, share_days_drop_half_capacity, often_runs_dry
FROM {{ ref('rebalancing_priority') }}
WHERE (capacity IS NULL) <> (share_days_swing_over_capacity IS NULL)
   OR (capacity IS NULL) <> (share_days_drop_half_capacity IS NULL)
   OR (capacity IS NULL) <> (often_runs_dry IS NULL)
