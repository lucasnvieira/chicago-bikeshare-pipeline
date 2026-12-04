-- The station flow table must account for every valid departure from a station.
WITH from_trips AS (
    SELECT count(*) AS n FROM {{ ref('trips') }} WHERE quality_flag = 'ok' AND has_start_station
),
from_flow AS (
    SELECT sum(departures) AS n FROM {{ ref('station_hourly_flow') }}
)
SELECT from_trips.n, from_flow.n
FROM from_trips, from_flow
WHERE from_trips.n <> from_flow.n
