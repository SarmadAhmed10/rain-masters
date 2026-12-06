"""
Check the connection to the Rain Masters Neo4j.

Inside Docker:  docker compose run --rm app python 11_neo4j_connection_test.py
On your PC:     python 11_neo4j_connection_test.py   (needs: pip install neo4j)
"""
import os

from neo4j import GraphDatabase

NEO4J_URI = os.environ.get("NEO4J_URI", "bolt://localhost:7688")  # 7688 = Rain Masters, not the lab
NEO4J_USER = "neo4j"
NEO4J_PASSWORD = os.environ.get("NEO4J_PASSWORD")   # from .env, passed in by docker-compose.yml
if not NEO4J_PASSWORD:
    raise SystemExit("NEO4J_PASSWORD is not set: copy .env.example to .env (see README)")

driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD))
driver.verify_connectivity()
with driver.session() as session:
    ok = session.run("RETURN 1 AS ok").single()["ok"]
    nodes = session.run("MATCH (n) RETURN count(n) AS n").single()["n"]
print(f"Connected to {NEO4J_URI}: ok={ok}, nodes in database={nodes}")
driver.close()