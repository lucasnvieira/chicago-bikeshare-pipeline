-- One row per station: how much and how often it drains or fills up.
-- The ranking is the input for a rebalancing route: where to drop bikes in the morning
-- and where to collect them.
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
        round(avg(departures), 2)                                   AS avg_daily_departures,
        round(avg(arrivals), 2)                                     AS avg_daily_arrivals,
        round(avg(net_flow), 2)                                     AS avg_daily_net,
        round(avg(net_flow) FILTER (WHERE NOT is_weekend), 2)       AS avg_weekday_net,
        round(avg(net_flow) FILTER (WHERE is_weekend), 2)           AS avg_weekend_net,
        round(avg(lowest_running_net), 2)                           AS avg_lowest_running_net,
        round(avg(CASE WHEN net_flow <= -5 THEN 1 ELSE 0 END), 3)   AS share_days_losing_5_plus,
        round(avg(CASE WHEN net_flow >= 5 THEN 1 ELSE 0 END), 3)    AS share_days_gaining_5_plus,
        sum(net_flow)                                               AS total_net,
        any_value(capacity)                                         AS capacity,
        round(avg(daily_swing), 2)                                  AS avg_daily_swing,
        round(avg(CASE WHEN daily_swing >= capacity THEN 1 ELSE 0 END), 3) AS share_days_swing_over_capacity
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
        WHEN s.avg_daily_net <= -2 THEN 'drains'
        WHEN s.avg_daily_net >= 2  THEN 'fills'
        ELSE 'balanced'
    END                                                             AS station_role,
    row_number() OVER (ORDER BY abs(s.avg_daily_net) DESC)          AS imbalance_rank
FROM summary AS s
LEFT JOIN {{ ref('stations') }} AS st
    USING (station_id)
