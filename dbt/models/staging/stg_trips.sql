-- Step 1: give each raw column its proper type. No rows are removed here.
SELECT
    trim(ride_id)                               AS ride_id,
    lower(trim(rideable_type))                  AS rideable_type,
    lower(trim(member_casual))                  AS rider_type,
    CAST(started_at AS TIMESTAMP)               AS started_at,   -- Chicago local time, as published
    CAST(ended_at AS TIMESTAMP)                 AS ended_at,
    nullif(trim(start_station_id), '')          AS start_station_id,
    nullif(trim(start_station_name), '')        AS start_station_name,
    nullif(trim(end_station_id), '')            AS end_station_id,
    nullif(trim(end_station_name), '')          AS end_station_name,
    CAST(start_lat AS DOUBLE)                   AS start_lat,
    CAST(start_lng AS DOUBLE)                   AS start_lng,
    CAST(end_lat AS DOUBLE)                     AS end_lat,
    CAST(end_lng AS DOUBLE)                     AS end_lng,
    source_month,
    source_file,
    loaded_at_utc
FROM {{ source('bronze', 'trips') }}
