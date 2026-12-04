-- Daily trips by rider type and bike type (valid trips only).
SELECT
    trip_date,
    rider_type,
    rideable_type,
    count(*)                                AS trips,
    round(median(duration_minutes), 2)      AS median_minutes,
    count(*) FILTER (WHERE has_start_station AND has_end_station) AS station_to_station_trips
FROM {{ ref('trips') }}
WHERE quality_flag = 'ok'
GROUP BY ALL
