-- Dock capacity per station id. The trip files use the GBFS short_name (CHI00123) as station id;
-- public racks for e-bikes have no short_name and no docks, so they are left out.
SELECT
    short_name                  AS station_id,
    name                        AS gbfs_name,
    capacity,
    CAST(snapshot_utc AS TIMESTAMP) AS capacity_snapshot_utc
FROM {{ source('bronze', 'station_information') }}
WHERE short_name IS NOT NULL
  AND capacity > 0
QUALIFY row_number() OVER (PARTITION BY short_name ORDER BY capacity DESC) = 1
