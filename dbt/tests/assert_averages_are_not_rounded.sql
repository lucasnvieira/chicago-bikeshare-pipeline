-- The averages per station must match the daily rows exactly. If they are rounded in the gold layer,
-- a cutoff such as "falls 5 or more bikes" counts stations that did not reach it (-4.997 becomes -5.00).
SELECT p.station_id
FROM {{ ref('rebalancing_priority') }} AS p
JOIN {{ ref('station_daily_balance') }} AS b USING (station_id)
GROUP BY p.station_id
HAVING abs(any_value(p.avg_daily_departures) - avg(b.departures)) > 1e-9
    OR abs(any_value(p.avg_daily_net) - avg(b.net_flow)) > 1e-9
    OR abs(any_value(p.avg_lowest_running_net) - avg(b.lowest_running_net)) > 1e-9
    OR abs(any_value(p.avg_daily_swing) - avg(b.daily_swing)) > 1e-9
