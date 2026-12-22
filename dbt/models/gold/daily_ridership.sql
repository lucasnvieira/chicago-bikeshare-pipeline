-- Daily trips by rider type and bike type (valid trips only).
-- Only additive counts live here. The daily median was removed: averaging daily medians gives
-- 9.81 minutes for the year, while the median trip lasts 9.43.
SELECT
    trip_date,
    rider_type,
    rideable_type,
    count(*)                                AS trips,
    count(*) FILTER (WHERE start_station_id IS NOT NULL AND end_station_id IS NOT NULL) AS station_to_station_trips
FROM {{ ref('valid_trips') }}
GROUP BY ALL
