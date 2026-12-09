-- Reconcile both ends of valid trips within the station flow calendar.
WITH from_trips AS (
    SELECT
        count(*) FILTER (WHERE has_start_station) AS departures,
        count(*) FILTER (
            WHERE has_end_station
              AND ended_at < CAST('{{ var("window_end") }}' AS TIMESTAMP)
        ) AS arrivals
    FROM {{ ref('trips') }}
    WHERE quality_flag = 'ok'
),
from_flow AS (
    SELECT
        coalesce(sum(departures), 0) AS departures,
        coalesce(sum(arrivals), 0) AS arrivals
    FROM {{ ref('station_hourly_flow') }}
)
SELECT
    from_trips.departures AS trip_departures,
    from_flow.departures AS flow_departures,
    from_trips.arrivals AS trip_arrivals,
    from_flow.arrivals AS flow_arrivals
FROM from_trips, from_flow
WHERE from_trips.departures <> from_flow.departures
   OR from_trips.arrivals <> from_flow.arrivals
