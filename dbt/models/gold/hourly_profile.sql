-- Average departures and arrivals per hour of the day, weekdays and weekends apart,
-- for each station. Feeds the "when to act" view of the dashboard.
-- Complete grid: 48 rows per station. An hour without trips is a zero, not a missing row.
WITH day_counts AS (
    SELECT
        isodow(CAST(d AS DATE)) >= 6 AS is_weekend,
        count(*)                     AS n_days
    FROM generate_series(
        CAST('{{ var("window_start") }}' AS TIMESTAMP),
        CAST('{{ var("window_end") }}' AS TIMESTAMP) - INTERVAL 1 DAY,
        INTERVAL 1 DAY
    ) AS t(d)
    GROUP BY 1
),

totals AS (
    SELECT
        station_id,
        isodow(flow_date) >= 6 AS is_weekend,
        flow_hour,
        sum(departures)        AS departures,
        sum(arrivals)          AS arrivals,
        sum(net_flow)          AS net_flow
    FROM {{ ref('station_hourly_flow') }}
    GROUP BY ALL
),

grid AS (
    SELECT s.station_id, dc.is_weekend, dc.n_days, h.flow_hour
    FROM (SELECT DISTINCT station_id FROM totals) AS s
    CROSS JOIN day_counts AS dc
    CROSS JOIN (SELECT unnest(range(24)) AS flow_hour) AS h
)

SELECT
    g.station_id,
    g.is_weekend,
    g.flow_hour,
    round(coalesce(t.departures, 0) / g.n_days, 3)      AS avg_departures,
    round(coalesce(t.arrivals, 0) / g.n_days, 3)        AS avg_arrivals,
    round(coalesce(t.net_flow, 0) / g.n_days, 3)        AS avg_net_flow
FROM grid AS g
LEFT JOIN totals AS t
    USING (station_id, is_weekend, flow_hour)
