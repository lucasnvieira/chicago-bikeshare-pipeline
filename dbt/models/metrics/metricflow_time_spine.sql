-- One row per day of the window. MetricFlow needs it to group metrics by date.
SELECT CAST(d AS DATE) AS date_day
FROM generate_series(
    CAST('{{ var("window_start") }}' AS TIMESTAMP),
    CAST('{{ var("window_end") }}' AS TIMESTAMP) - INTERVAL 1 DAY,
    INTERVAL 1 DAY
) AS t(d)
