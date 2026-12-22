-- Rules that hold for any station and day, whatever the data.
SELECT *
FROM {{ ref('station_daily_balance') }}
WHERE net_flow <> arrivals - departures
   OR lowest_running_net > least(net_flow, 0)
   OR highest_running_net < greatest(net_flow, 0)
   OR daily_swing <> highest_running_net - lowest_running_net
   OR (lowest_hour IS NULL) <> (lowest_running_net = 0)
