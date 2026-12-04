-- Average departures and arrivals per hour of the day, weekdays and weekends apart,
-- for each station. Feeds the "when to act" view of the dashboard.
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
)

SELECT
    f.station_id,
    isodow(f.flow_date) >= 6                                AS is_weekend,
    f.flow_hour,
    round(sum(f.departures) / any_value(dc.n_days), 3)      AS avg_departures,
    round(sum(f.arrivals) / any_value(dc.n_days), 3)        AS avg_arrivals,
    round(sum(f.net_flow) / any_value(dc.n_days), 3)        AS avg_net_flow
FROM {{ ref('station_hourly_flow') }} AS f
JOIN day_counts AS dc
    ON dc.is_weekend = (isodow(f.flow_date) >= 6)
GROUP BY f.station_id, isodow(f.flow_date) >= 6, f.flow_hour
