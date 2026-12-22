-- Station by station: the daily table must add up to the hourly one.
WITH daily AS (
    SELECT station_id, sum(departures) AS departures, sum(arrivals) AS arrivals, sum(net_flow) AS net_flow
    FROM {{ ref('station_daily_balance') }}
    GROUP BY station_id
),
hourly AS (
    SELECT station_id, sum(departures) AS departures, sum(arrivals) AS arrivals, sum(arrivals) - sum(departures) AS net_flow
    FROM {{ ref('station_hourly_flow') }}
    GROUP BY station_id
)
SELECT *
FROM daily
FULL OUTER JOIN hourly USING (station_id)
WHERE daily.departures IS DISTINCT FROM hourly.departures
   OR daily.arrivals IS DISTINCT FROM hourly.arrivals
   OR daily.net_flow IS DISTINCT FROM hourly.net_flow
