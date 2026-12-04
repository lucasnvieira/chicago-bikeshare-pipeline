-- Step 3: one row per station id. The same id sometimes carries two or three names
-- (renamed corners, typos), so keep the most used name and the median coordinates.
WITH ends AS (
    SELECT start_station_id AS station_id, start_station_name AS station_name, start_lat AS lat, start_lng AS lng
    FROM {{ ref('trips') }}
    WHERE has_start_station
    UNION ALL
    SELECT end_station_id, end_station_name, end_lat, end_lng
    FROM {{ ref('trips') }}
    WHERE has_end_station
),

names AS (
    SELECT
        station_id,
        station_name,
        count(*) AS uses,
        row_number() OVER (PARTITION BY station_id ORDER BY count(*) DESC, station_name) AS rank_by_use
    FROM ends
    GROUP BY station_id, station_name
)

SELECT
    e.station_id,
    any_value(n.station_name)                       AS station_name,
    count(DISTINCT e.station_name)                  AS name_variants,
    round(median(e.lat), 6)                         AS lat,
    round(median(e.lng), 6)                         AS lng,
    count(*)                                        AS trip_ends
FROM ends AS e
JOIN names AS n
    ON n.station_id = e.station_id AND n.rank_by_use = 1
GROUP BY e.station_id
