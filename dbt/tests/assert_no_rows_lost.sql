-- Reconciliation: every distinct trip that started inside the window in bronze must exist in silver.
WITH bronze AS (
    SELECT count(DISTINCT ride_id) AS n
    FROM {{ ref('stg_trips') }}
    WHERE started_at >= CAST('{{ var("window_start") }}' AS TIMESTAMP)
      AND started_at <  CAST('{{ var("window_end") }}' AS TIMESTAMP)
),
silver AS (
    SELECT count(*) AS n FROM {{ ref('trips') }}
)
SELECT bronze.n AS bronze_trips, silver.n AS silver_trips
FROM bronze, silver
WHERE bronze.n <> silver.n
