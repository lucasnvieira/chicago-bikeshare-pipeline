{{ config(materialized='view') }}
-- One row per valid trip: the lowest grain of the gold layer.
-- Medians and shares are not additive, so anyone who needs them (a report or an agent)
-- must compute them here, on the trips, and never on a daily summary.
SELECT
    ride_id,
    trip_date,
    start_hour,
    is_weekend,
    rider_type,
    rideable_type,
    duration_minutes,
    start_station_id,
    end_station_id
FROM {{ ref('trips') }}
WHERE quality_flag = 'ok'
