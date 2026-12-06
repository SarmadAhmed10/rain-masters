// Rain Masters - Cypher queries (Neo4j browser: http://localhost:7475)
// Graph built by 09_load_data_neo4j.py. Wet/dry = Race.final_label (rule in 08).


// Q1: how reliable is each source's wet/dry label?
// Ground truth: OpenF1 tyres (Race.openf1), races 2023-2026.
MATCH (r:Race) WHERE r.openf1 IS NOT NULL
UNWIND [['wikipedia', r.wikipedia], ['openmeteo', r.openmeteo], ['laps_pits', r.laps_pits]] AS s
WITH s[0] AS source, s[1] AS label, r.openf1 AS truth
WHERE label IS NOT NULL
WITH source, count(*) AS races,
  sum(CASE WHEN label = 'wet' AND truth = 'wet' THEN 1 ELSE 0 END) AS tp,
  sum(CASE WHEN label = 'wet' AND truth = 'dry' THEN 1 ELSE 0 END) AS fp,
  sum(CASE WHEN label = 'dry' AND truth = 'wet' THEN 1 ELSE 0 END) AS fn,
  sum(CASE WHEN label = 'dry' AND truth = 'dry' THEN 1 ELSE 0 END) AS tn
RETURN source, races, tp, fp, fn, tn,
       round(100.0 * (tp + tn) / races, 1) AS accuracy,
       round(100.0 * tp / (tp + fn), 1) AS recall,
       CASE WHEN tp + fp > 0 THEN round(100.0 * tp / (tp + fp), 1) END AS precision
ORDER BY accuracy DESC;


// Q2: what does rain change? DNFs, crashes and places changed, wet vs dry.
// finished = Finished, +N Lap(s) or Lapped; crash = accident, collision, spin
// places changed = |grid - finish| for finishers who started from the grid
MATCH (:Driver)-[x:RACED_IN]->(r:Race) WHERE r.final_label IS NOT NULL
WITH r, x,
  (x.status_final = 'Finished' OR x.status_final STARTS WITH '+' OR x.status_final = 'Lapped') AS fin,
  toLower(x.status_final) =~ '.*(accident|collision|spun|spin|crash).*' AS crash
RETURN r.final_label AS label, count(*) AS starts,
       round(100.0 * sum(CASE WHEN NOT fin THEN 1 ELSE 0 END) / count(*), 1) AS dnf_pct,
       round(100.0 * sum(CASE WHEN crash THEN 1 ELSE 0 END) / count(*), 1) AS crash_pct,
       round(avg(CASE WHEN fin AND x.grid > 0 THEN abs(x.grid - x.position) END), 2) AS places_changed
ORDER BY label;


// Q2 by era: same numbers, split into three periods
MATCH (:Driver)-[x:RACED_IN]->(r:Race) WHERE r.final_label IS NOT NULL
WITH r, x,
  (x.status_final = 'Finished' OR x.status_final STARTS WITH '+' OR x.status_final = 'Lapped') AS fin,
  toLower(x.status_final) =~ '.*(accident|collision|spun|spin|crash).*' AS crash,
  CASE WHEN r.season < 2000 THEN '1980-99' WHEN r.season < 2014 THEN '2000-13' ELSE '2014-26' END AS era
RETURN era, r.final_label AS label, count(*) AS starts,
       round(100.0 * sum(CASE WHEN NOT fin THEN 1 ELSE 0 END) / count(*), 1) AS dnf_pct,
       round(100.0 * sum(CASE WHEN crash THEN 1 ELSE 0 END) / count(*), 1) AS crash_pct,
       round(avg(CASE WHEN fin AND x.grid > 0 THEN abs(x.grid - x.position) END), 2) AS places_changed
ORDER BY era, label;


// Q3: who beats their teammate in the wet?
// Duel rules:
//   both finished                     -> better position wins
//   one crashed (accident, collision,
//   spin) and the other did not        -> the one who crashed loses
//   anything else (mechanical failure) -> duel not counted
// Range: 95% range of wet advantage = wet win % - dry win %
MATCH (a:Driver)-[x:RACED_IN]->(r:Race)<-[y:RACED_IN]-(b:Driver)
WHERE x.constructor_id = y.constructor_id AND a.driver_id < b.driver_id
  AND r.final_label IS NOT NULL
WITH r, a, b, x, y,
  (x.status_final = 'Finished' OR x.status_final STARTS WITH '+' OR x.status_final = 'Lapped') AS a_fin,
  (y.status_final = 'Finished' OR y.status_final STARTS WITH '+' OR y.status_final = 'Lapped') AS b_fin,
  toLower(x.status_final) =~ '.*(accident|collision|spun|spin|crash).*' AS a_err,
  toLower(y.status_final) =~ '.*(accident|collision|spun|spin|crash).*' AS b_err
WITH r, a, b, CASE
  WHEN a_fin AND b_fin THEN CASE WHEN x.position < y.position THEN a ELSE b END
  WHEN a_err AND NOT b_err THEN b
  WHEN b_err AND NOT a_err THEN a
  ELSE null END AS winner
WHERE winner IS NOT NULL
UNWIND [a, b] AS d
WITH d, r.final_label AS label, CASE WHEN d = winner THEN 1 ELSE 0 END AS win
WITH d,
  sum(CASE WHEN label = 'wet' THEN 1 ELSE 0 END)   AS wet_n,
  sum(CASE WHEN label = 'wet' THEN win ELSE 0 END) AS wet_w,
  sum(CASE WHEN label = 'dry' THEN 1 ELSE 0 END)   AS dry_n,
  sum(CASE WHEN label = 'dry' THEN win ELSE 0 END) AS dry_w
WHERE wet_n >= 15 AND dry_n >= 20
WITH d, wet_n, dry_n, toFloat(wet_w) / wet_n AS pw, toFloat(dry_w) / dry_n AS pd
WITH d, wet_n, dry_n, pw, pd, pw - pd AS adv,
     1.96 * sqrt(pw * (1 - pw) / wet_n + pd * (1 - pd) / dry_n) AS m
RETURN d.driver_id AS driver,
       wet_n AS wet_duels, round(100 * pw, 1) AS wet_win_pct,
       dry_n AS dry_duels, round(100 * pd, 1) AS dry_win_pct,
       round(100 * adv, 1) AS wet_advantage,
       round(100 * (adv - m), 1) AS range_low,
       round(100 * (adv + m), 1) AS range_high,
       CASE WHEN adv - m > 0 THEN 'better in wet'
            WHEN adv + m < 0 THEN 'worse in wet'
            ELSE 'not sure' END AS verdict
ORDER BY wet_advantage DESC;
