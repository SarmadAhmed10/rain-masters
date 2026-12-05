# Rain Masters

A reliable wet race label for Formula 1, built from four data sources.

Data Management course project, University of Milano-Bicocca, academic year 2026/27.

## Aim

No single source records which Formula 1 races were wet. We build an integrated, quality-assessed database of the 844 Grands Prix from 1980 to 2026 and give every race a wet or dry label by combining track sensors, a weather model and race reports.

We then use this label to measure how rain changes race results and which drivers perform best in the wet.

## Research questions

1. How reliably can each race be labelled wet or dry, and how reliable is each weather source on its own?
2. How much does rain change a race: positions gained or lost from the grid, retirements and accidents?
3. Which drivers perform best in wet races compared with their own teammate?

## Data sources

| Source | Technique | Data used | Years |
| --- | --- | --- | --- |
| [Jolpica-F1](https://github.com/jolpica/jolpica-f1) | REST API | Races, start times, results, grid, status, drivers, teams, circuit coordinates | 1980 to 2026 |
| [OpenF1](https://openf1.org/docs/) | REST API | Track weather every minute, tyre stints, race control messages | 2023 to 2026 |
| [Wikipedia](https://en.wikipedia.org/) race articles | Web scraping | Weather field of the race infobox, retirement causes | 1980 to 2026 |
| [Open-Meteo](https://open-meteo.com/) historical weather | REST API (enrichment) | Hourly precipitation and temperature at each circuit | 1980 to 2026 |

Scope: main Grand Prix races only. No dataset download is used.

## Pipeline

All data is stored in PostgreSQL in three layers:

1. **Raw layer**: every API response and HTML page as received, with its source and download time.
2. **Clean layer**: typed tables per source.
3. **Integrated layer**: mapping tables for races, drivers and teams, and one final wet or dry label per race.

Data quality is assessed on three dimensions, each measured before and after improvement: completeness, consistency and accuracy. Accuracy is checked against OpenF1 track sensors and tyre choice for the 2023 to 2026 races.

## Collection rules

* One request per second or slower, with retries on HTTP 429.
* Every response is cached and stored raw before it is parsed.
* Each source's limits are respected: OpenF1 30 requests per minute, Jolpica 500 per hour, Open-Meteo 10,000 per day.

## Planned structure

* `collectors/`: one collector per source
* `sql/`: database schema and queries
* `notebooks/`: exploratory data analysis
* `docs/`: report and notes
* `data/`: not tracked in git; the collected and processed datasets are shared on Google Drive

## Status

Proposal stage, waiting for the teacher's approval. Data collection runs after the last 2026 race on 6 December 2026.

## Use of generative AI

Generative AI tools are used in this project. Every use is documented in the appendix of the report.
