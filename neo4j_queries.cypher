MATCH (d:Driver)-[a:RACED_IN]->(r:Race)<-[b:RACED_IN]-(t:Driver)
WHERE d <> t AND a.constructor_id = b.constructor_id AND r.final_label IS NOT NULL
  AND (a.status = "Finished" OR a.status STARTS WITH "+" OR a.status = "Lapped")
  AND (b.status = "Finished" OR b.status STARTS WITH "+" OR b.status = "Lapped")
WITH d, r.final_label AS weather,
     CASE WHEN a.position < b.position THEN 1.0 ELSE 0.0 END AS beat
WITH d, weather, count(*) AS n, avg(beat) AS win
WITH d, collect({w: weather, n: n, win: win}) AS rows
WITH d, [x IN rows WHERE x.w = "wet"][0] AS wet, [x IN rows WHERE x.w = "dry"][0] AS dry
WHERE wet IS NOT NULL AND dry IS NOT NULL AND wet.n >= 15 AND dry.n >= 20
RETURN d.driver_id AS driver,
       wet.n AS wet_duels, dry.n AS dry_duels,
       round(100 * dry.win, 1) AS dry_win_pct,
       round(100 * wet.win, 1) AS wet_win_pct,
       round(100 * (wet.win - dry.win), 1) AS wet_advantage
ORDER BY wet_advantage DESC
LIMIT 15