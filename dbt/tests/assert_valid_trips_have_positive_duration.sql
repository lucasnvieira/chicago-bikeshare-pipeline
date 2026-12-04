-- A trip flagged as ok must last between the configured minimum and maximum.
SELECT ride_id, duration_seconds
FROM {{ ref('trips') }}
WHERE quality_flag = 'ok'
  AND (duration_seconds < {{ var('min_trip_seconds') }} OR duration_seconds > {{ var('max_trip_seconds') }})
