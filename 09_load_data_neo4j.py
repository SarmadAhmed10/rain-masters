"""
Load the race graph into Neo4j, reading from MongoDB.

Graph:
  (:Driver {driver_id, code})
  (:Team {constructor_id, name})
  (:Circuit {circuit_id, country})
  (:Race {race_id, season, round, name, date,
          wikipedia, openmeteo, laps_pits, openf1, n_wet, n_sources,
          final_label, final_source})   <- rain labels (rule in 08_build_rain_labels.py)
  (Driver)-[:RACED_IN {grid, position, status, status_final, number, constructor_id}]->(Race)
      status_final = Jolpica status, or the Wikipedia cause where Jolpica says only
      "Retired" (built in 07b_integrate_sources.py)
  (Driver)-[:DROVE_FOR {season}]->(Team)
  (Race)-[:HELD_AT]->(Circuit)

Source collections: jolpica_races, jolpica_results, results_integrated, race_rain_labels.
The graph is emptied first, so running it twice gives the same result.

Run: docker compose run --rm app python 09_load_data_neo4j.py
"""
import os

from neo4j import GraphDatabase
from pymongo import MongoClient

MONGO_URI = os.environ.get("MONGO_URI", "mongodb://localhost:27018")
NEO4J_URI = os.environ.get("NEO4J_URI", "bolt://localhost:7688")
NEO4J_PASSWORD = os.environ.get("NEO4J_PASSWORD")   # from .env, passed in by docker-compose.yml
if not NEO4J_PASSWORD:
    raise SystemExit("NEO4J_PASSWORD is not set: copy .env.example to .env (see README)")
NEO4J_AUTH = ("neo4j", NEO4J_PASSWORD)
BATCH = 1000


def race_id(season, rnd):
    return f"{season}_{rnd:02d}"


def run_batches(session, query, rows):
    for i in range(0, len(rows), BATCH):
        session.run(query, rows=rows[i:i + BATCH])


def main():
    db = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)["rain_masters"]
    races = list(db.jolpica_races.find({}, {"_id": 0}))
    results = list(db.jolpica_results.find({}, {"_id": 0}))
    labels = {(x["season"], x["round"]): x for x in db.race_rain_labels.find({}, {"_id": 0})}
    status_final = {(x["season"], x["round"], x["driver_id"]): x["status_final"]
                    for x in db.results_integrated.find({}, {"_id": 0, "season": 1, "round": 1,
                                                             "driver_id": 1, "status_final": 1})}
    print(f"MongoDB: {len(races)} races, {len(results)} results, {len(labels)} rain labels, "
          f"{len(status_final)} integrated results")

    race_rows = []
    for r in races:
        lab = labels.get((r["season"], r["round"]), {})
        l = lab.get("labels", {})
        race_rows.append({
            "race_id": race_id(r["season"], r["round"]), "season": r["season"],
            "round": r["round"], "name": r["race_name"], "date": r["date"],
            "circuit_id": r["circuit_id"], "country": r["country"],
            "wikipedia": l.get("wikipedia"), "openmeteo": l.get("openmeteo"),
            "laps_pits": l.get("laps_pits"), "openf1": l.get("openf1"),
            "n_wet": lab.get("n_wet"), "n_sources": lab.get("n_sources"),
            "final_label": lab.get("final_label"), "final_source": lab.get("final_source"),
        })
    result_rows = [{
        "race_id": race_id(x["season"], x["round"]), "season": x["season"],
        "driver_id": x["driver_id"], "code": x["driver_code"],
        "constructor_id": x["constructor_id"], "team_name": x["constructor_name"],
        "grid": x["grid"], "position": x["position"], "status": x["status"],
        "status_final": status_final.get((x["season"], x["round"], x["driver_id"]), x["status"]),
        "number": x["number"],
    } for x in results]

    driver = GraphDatabase.driver(NEO4J_URI, auth=NEO4J_AUTH)
    with driver.session() as s:
        s.run("MATCH (n) DETACH DELETE n")
        for label, key in [("Driver", "driver_id"), ("Team", "constructor_id"),
                           ("Circuit", "circuit_id"), ("Race", "race_id")]:
            s.run(f"CREATE CONSTRAINT IF NOT EXISTS FOR (n:{label}) REQUIRE n.{key} IS UNIQUE")

        run_batches(s, """
            UNWIND $rows AS row
            MERGE (c:Circuit {circuit_id: row.circuit_id}) SET c.country = row.country
            MERGE (r:Race {race_id: row.race_id})
            SET r.season = row.season, r.round = row.round, r.name = row.name,
                r.date = row.date, r.wikipedia = row.wikipedia, r.openmeteo = row.openmeteo,
                r.laps_pits = row.laps_pits, r.openf1 = row.openf1,
                r.n_wet = row.n_wet, r.n_sources = row.n_sources,
                r.final_label = row.final_label, r.final_source = row.final_source
            MERGE (r)-[:HELD_AT]->(c)
        """, race_rows)

        run_batches(s, """
            UNWIND $rows AS row
            MATCH (r:Race {race_id: row.race_id})
            MERGE (d:Driver {driver_id: row.driver_id}) SET d.code = row.code
            MERGE (t:Team {constructor_id: row.constructor_id}) SET t.name = row.team_name
            MERGE (d)-[:DROVE_FOR {season: row.season}]->(t)
            MERGE (d)-[x:RACED_IN]->(r)
            SET x.grid = row.grid, x.position = row.position, x.status = row.status,
                x.status_final = row.status_final,
                x.number = row.number, x.constructor_id = row.constructor_id
        """, result_rows)

        counts = s.run("""
            MATCH (n) WITH labels(n)[0] AS label, count(*) AS n
            RETURN label, n ORDER BY label
        """).data()
        rels = s.run("""
            MATCH ()-[x]->() RETURN type(x) AS rel, count(*) AS n ORDER BY rel
        """).data()
        finals = s.run("""
            MATCH (r:Race) RETURN r.final_label AS label, count(*) AS n ORDER BY label
        """).data()
    driver.close()

    print("\nRace.final_label:", {f["label"]: f["n"] for f in finals})
    print("\nNeo4j nodes:")
    for c in counts:
        print(f"  {c['label']:8s} {c['n']:>6,}")
    print("Neo4j relationships:")
    for c in rels:
        print(f"  {c['rel']:9s} {c['n']:>6,}")


if __name__ == "__main__":
    main()