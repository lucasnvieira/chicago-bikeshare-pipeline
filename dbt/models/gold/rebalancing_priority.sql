-- One row per station: how much and how often it drains or fills up.
-- The ranking is the input for a rebalancing route: where to drop bikes in the morning
-- and where to collect them.
-- Nothing is rounded here: a cutoff on a rounded average counts stations that did not reach it
-- (-4.997 becomes -5.00). Round only when showing the number.
WITH daily AS (
    SELECT
        b.*,
        c.capacity
    FROM {{ ref('station_daily_balance') }} AS b
    LEFT JOIN {{ ref('station_capacity') }} AS c
        USING (station_id)
),

summary AS (
    SELECT
        station_id,
        count(*)                                                    AS days,
        avg(departures)                                             AS avg_daily_departures,
        avg(arrivals)                                               AS avg_daily_arrivals,
        avg(net_flow)                                               AS avg_daily_net,
        avg(net_flow) FILTER (WHERE NOT is_weekend)                 AS avg_weekday_net,
        avg(net_flow) FILTER (WHERE is_weekend)                     AS avg_weekend_net,
        avg(lowest_running_net)                                     AS avg_lowest_running_net,
        avg(CASE WHEN net_flow <= -5 THEN 1 ELSE 0 END)             AS share_days_losing_5_plus,
        avg(CASE WHEN net_flow >= 5 THEN 1 ELSE 0 END)              AS share_days_gaining_5_plus,
        CAST(sum(net_flow) AS BIGINT)                               AS total_net,
        any_value(capacity)                                         AS capacity,
        avg(daily_swing)                                            AS avg_daily_swing,
        -- Unknown capacity must stay unknown: without the outer CASE, 845 stations would read as 0% of days.
        CASE WHEN any_value(capacity) IS NOT NULL
             THEN avg(CASE WHEN daily_swing >= capacity THEN 1 ELSE 0 END)
        END                                                         AS share_days_swing_over_capacity,
        -- Relative to the station size: 5 bikes are half of a small station and a tenth of a large one.
        -- Stays empty when the capacity is unknown.
        avg(CAST(-lowest_running_net >= capacity / 2.0 AS INTEGER)) AS share_days_drop_half_capacity
    FROM daily
    GROUP BY station_id
)

SELECT
    s.station_id,
    st.station_name,
    st.lat,
    st.lng,
    s.* EXCLUDE (station_id),
    CASE
        WHEN s.avg_daily_net <= -2 THEN 'ends_lower'
        WHEN s.avg_daily_net >= 2  THEN 'ends_higher'
        ELSE 'ends_even'
    END                                                             AS end_of_day_role,
    -- A station can end the day even and still run dry at noon, so this is a separate column.
    s.share_days_drop_half_capacity >= {{ var('runs_dry_min_share_days') }} AS often_runs_dry,
    row_number() OVER (ORDER BY abs(s.avg_daily_net) DESC)          AS imbalance_rank
FROM summary AS s
LEFT JOIN {{ ref('stations') }} AS st
    USING (station_id)
