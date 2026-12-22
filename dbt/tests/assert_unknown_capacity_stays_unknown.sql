-- Missing is not zero: without a capacity there is no share of days over capacity.
SELECT station_id, capacity, share_days_swing_over_capacity
FROM {{ ref('rebalancing_priority') }}
WHERE (capacity IS NULL) <> (share_days_swing_over_capacity IS NULL)
