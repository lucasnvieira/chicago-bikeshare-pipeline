-- One row per station and day. Besides the end-of-day net flow, it keeps the lowest point
-- of the running balance: how many bikes the station must hold at the start of the day
-- so it never runs empty, if nobody moves bikes by truck.
WITH calendar AS (
    SELECT CAST(d AS DATE) AS flow_date
    FROM generate_series(
        CAST('{{ var("window_start") }}' AS TIMESTAMP),
        CAST('{{ var("window_end") }}' AS TIMESTAMP) - INTERVAL 1 DAY,
        INTERVAL 1 DAY
    ) AS t(d)
),

hours AS (
    SELECT unnest(range(24)) AS flow_hour
),

stations AS (
    SELECT DISTINCT station_id FROM {{ ref('station_hourly_flow') }}
),

grid AS (
    SELECT s.station_id, c.flow_date, h.flow_hour
    FROM stations AS s
    CROSS JOIN calendar AS c
    CROSS JOIN hours AS h
),

filled AS (
    SELECT
        g.station_id,
        g.flow_date,
        g.flow_hour,
        coalesce(f.departures, 0) AS departures,
        coalesce(f.arrivals, 0)   AS arrivals,
        coalesce(f.net_flow, 0)   AS net_flow
    FROM grid AS g
    LEFT JOIN {{ ref('station_hourly_flow') }} AS f
        USING (station_id, flow_date, flow_hour)
),

running AS (
    SELECT
        *,
        sum(net_flow) OVER (PARTITION BY station_id, flow_date ORDER BY flow_hour) AS running_net
    FROM filled
)

SELECT
    station_id,
    flow_date,
    isodow(flow_date) >= 6                                      AS is_weekend,
    CAST(sum(departures) AS BIGINT)                             AS departures,
    CAST(sum(arrivals) AS BIGINT)                               AS arrivals,
    CAST(sum(net_flow) AS BIGINT)                               AS net_flow,
    CAST(least(min(running_net), 0) AS BIGINT)                  AS lowest_running_net,
    -- First hour in which the balance hits its lowest point; empty if it never goes below the morning stock.
    CASE WHEN min(running_net) < 0
         THEN arg_min(flow_hour, (running_net, flow_hour))
    END                                                         AS lowest_hour,
    CAST(greatest(max(running_net), 0) AS BIGINT)               AS highest_running_net,
    -- Gap between the highest and lowest point of the day. If it is larger than the number of docks,
    -- no starting stock avoids an empty or a full station that day: someone has to move bikes.
    CAST(greatest(max(running_net), 0) - least(min(running_net), 0) AS BIGINT) AS daily_swing
FROM running
GROUP BY ALL
