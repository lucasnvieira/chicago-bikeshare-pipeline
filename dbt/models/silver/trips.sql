-- Step 2: one row per trip, with a quality flag instead of silent deletes.
-- Monthly files overlap at the edges: a trip that crosses midnight at the end of a month
-- can appear in both files (35 cases between April and May 2026), so keep one copy.
WITH deduplicated AS (
    SELECT *
    FROM {{ ref('stg_trips') }}
    QUALIFY row_number() OVER (PARTITION BY ride_id ORDER BY source_month) = 1
),

measured AS (
    SELECT
        *,
        datediff('second', started_at, ended_at)                    AS duration_seconds,
        CAST(started_at AS DATE)                                     AS trip_date,
        hour(started_at)                                             AS start_hour,
        isodow(started_at) >= 6                                      AS is_weekend
    FROM deduplicated
    -- Each file also carries a few trips that started in the previous month; the window keeps twelve full months.
    WHERE started_at >= CAST('{{ var("window_start") }}' AS TIMESTAMP)
      AND started_at <  CAST('{{ var("window_end") }}' AS TIMESTAMP)
)

SELECT
    ride_id,
    rideable_type,
    rider_type,
    started_at,
    ended_at,
    trip_date,
    start_hour,
    is_weekend,
    duration_seconds,
    round(duration_seconds / 60.0, 2)                               AS duration_minutes,
    start_station_id,
    start_station_name,
    end_station_id,
    end_station_name,
    start_lat,
    start_lng,
    end_lat,
    end_lng,
    start_station_id IS NOT NULL                                    AS has_start_station,
    end_station_id IS NOT NULL                                      AS has_end_station,
    CASE
        WHEN ended_at < started_at                                  THEN 'negative_duration'
        WHEN duration_seconds < {{ var('min_trip_seconds') }}       THEN 'too_short'
        WHEN duration_seconds > {{ var('max_trip_seconds') }}       THEN 'too_long'
        WHEN coalesce(start_station_name, '') ILIKE '%test%'
          OR coalesce(end_station_name, '') ILIKE '%test%'          THEN 'test_station'
        ELSE 'ok'
    END                                                             AS quality_flag,
    source_month,
    source_file
FROM measured
