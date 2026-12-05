
# Rain Masters

Data Management project, University of Milano-Bicocca.
Group: Haziq, Khushi, Sarmad.

Which Formula 1 races were wet, and what does rain change? No single source labels
every race as wet or dry, so this project collects four sources, integrates them
race by race and checks how reliable each one is.

## Research questions

1. How reliably can each race be labelled wet or dry, and which source is most reliable?
2. How much does rain change results: positions gained or lost, retirements, accidents?
3. Which drivers do better in the wet than their teammates?

## Data sources

| Source                        | Technique           | Data                                                                                                                  | Years                                    |
| ----------------------------- | ------------------- | --------------------------------------------------------------------------------------------------------------------- | ---------------------------------------- |
| Jolpica-F1                    | REST API            | races, start times, results, grid, status, drivers, teams, circuit coordinates, Wikipedia links, lap times, pit stops | 1980-2026 (laps and pit stops 2015-2026) |
| OpenF1                        | REST API            | track weather every minute, tyre stints, race control messages, drivers                                               | 2023-2026                                |
| Wikipedia race articles       | Web scraping (HTML) | weather field of the infobox, classification with retirement causes                                                   | 1980-2026                                |
| Open-Meteo historical weather | REST API            | hourly precipitation and temperature at each circuit                                                                  | 1980-2026                                |

## Setup

1. Install Docker Desktop.
2. Clone this repository.
3. Download `data.zip` from **Releases** (`v1.0-data`) and unzip it in the project
   folder, so that `data/raw/` exists.
4. Start MongoDB, Neo4j and the Python container:
   ```
   docker compose up -d --build
   ```
5. Load the data and build the labels:
   ```
   docker compose run --rm app python 07_load_raw_to_mongo.py
   docker compose run --rm app python 08_build_rain_labels.py
   docker compose run --rm app python 09_load_data_neo4j.py
   ```
6. Queries: `10_queries.ipynb` (PyMongo) and `neo4j_queries.cypher` (Neo4j browser).

## Access

| Service           | Address                       | Login                                                                  |
| ----------------- | ----------------------------- | ---------------------------------------------------------------------- |
| MongoDB (Compass) | `mongodb://localhost:27018` | database `rain_masters`                                              |
| Neo4j browser     | http://localhost:7475         | `bolt://localhost:7688`, user `neo4j`, password `rainmasters123` |

Ports 27018 / 7475 / 7688 are used so the project can run next to the course lab
(27017 / 7474 / 7687).

## Pipeline

| Step | File                                           | What it does                                                          |
| ---- | ---------------------------------------------- | --------------------------------------------------------------------- |
| 01   | `01_jolpica_base.py`                         | Jolpica races, results, qualifying, sprint, standings (raw API pages) |
| 02   | `02_jolpica_laps_pitstops.py`                | Jolpica lap times and pit stops 2015-2026, verified race by race      |
| 03   | `03_build_rain_masters_data.py`              | Attributes the project uses, one file for 1980-2026                   |
| 04   | `04_wikipedia_scrape.py`                     | Wikipedia pages (raw HTML) + weather field and classification         |
| 05   | `05_openf1_collect.py`                       | OpenF1 weather, stints, race control, drivers                         |
| 06   | `06_openmeteo_collect.ipynb`                 | Open-Meteo hourly weather at each circuit                             |
| 07   | `07_load_raw_to_mongo.py`                    | All sources into MongoDB, one collection per source                   |
| 08   | `08_build_rain_labels.py`                    | Wet/dry label from every source, side by side (`race_rain_labels`)  |
| 09   | `09_load_data_neo4j.py`                      | Graph: Driver, Team, Race, Circuit                                    |
| 10   | `10_queries.ipynb`, `neo4j_queries.cypher` | Q1, Q2, Q3                                                            |

Steps 01-06 download the raw data. It is already in `data.zip`, so they do not need
to be run again. All of them resume where they stopped.

## Notes

- The 2026 Abu Dhabi Grand Prix (6 December 2026) is not in the data yet.
- FastF1 was tested, but since October 2026 Formula 1 timing data requires an F1TV
  account, so OpenF1 is used for 2023-2026.
- Jolpica allows about 500 requests per hour; the scripts wait when they hit the limit.
