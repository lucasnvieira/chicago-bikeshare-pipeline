-- Averages divide by the number of days, so no day and no hour can be missing.
WITH days AS (
    SELECT date_diff('day', CAST('{{ var("window_start") }}' AS DATE), CAST('{{ var("window_end") }}' AS DATE)) AS n
)
SELECT 'station_daily_balance' AS model, station_id, count(*) AS n_rows, any_value(days.n) AS expected
FROM {{ ref('station_daily_balance') }}, days
GROUP BY station_id
HAVING count(*) <> any_value(days.n)
UNION ALL
SELECT 'hourly_profile', station_id, count(*), 48
FROM {{ ref('hourly_profile') }}
GROUP BY station_id
HAVING count(*) <> 48
