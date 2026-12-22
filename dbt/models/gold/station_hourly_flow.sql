-- Departures and arrivals per station, day and hour. Sparse: an hour without movement has no row,
-- so an average per hour must use station_daily_balance or hourly_profile, which fill the gaps with zero.
-- A bike that leaves a station without docking elsewhere (e-bike locked to a public rack)
-- still counts as a departure: it is one bike fewer at that station.
WITH departures AS (
    SELECT start_station_id AS station_id, trip_date AS flow_date, hour(started_at) AS flow_hour, count(*) AS departures
    FROM {{ ref('trips') }}
    WHERE quality_flag = 'ok' AND has_start_station
    GROUP BY ALL
),

arrivals AS (
    SELECT end_station_id AS station_id, CAST(ended_at AS DATE) AS flow_date, hour(ended_at) AS flow_hour, count(*) AS arrivals
    FROM {{ ref('trips') }}
    WHERE quality_flag = 'ok' AND has_end_station
      AND ended_at < CAST('{{ var("window_end") }}' AS TIMESTAMP)
    GROUP BY ALL
)

SELECT
    station_id,
    flow_date,
    flow_hour,
    coalesce(d.departures, 0)                               AS departures,
    coalesce(a.arrivals, 0)                                 AS arrivals,
    coalesce(a.arrivals, 0) - coalesce(d.departures, 0)     AS net_flow
FROM departures AS d
FULL OUTER JOIN arrivals AS a
    USING (station_id, flow_date, flow_hour)
