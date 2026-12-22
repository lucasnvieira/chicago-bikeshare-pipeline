-- The daily summary and the trips must agree on every day, not only on the total.
WITH summary AS (
    SELECT trip_date, sum(trips) AS trips
    FROM {{ ref('daily_ridership') }}
    GROUP BY trip_date
),
detail AS (
    SELECT trip_date, count(*) AS trips
    FROM {{ ref('trips') }}
    WHERE quality_flag = 'ok'
    GROUP BY trip_date
)
SELECT trip_date, summary.trips AS summary_trips, detail.trips AS detail_trips
FROM summary
FULL OUTER JOIN detail USING (trip_date)
WHERE summary.trips IS DISTINCT FROM detail.trips
