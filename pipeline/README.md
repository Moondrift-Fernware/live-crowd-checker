# Live estimates from public data

Hush Hour has no access to supermarket tills yet, so this folder builds an **estimate** of how busy each store is from free public data. The app labels these numbers "Estimate". The staff demo store (Sheng Siong Bedok North) keeps its counter-based wait.

## What goes into the estimate

| Signal | Source | How often it updates |
|---|---|---|
| Usual busy pattern by hour, weekday vs weekend (bus tap-outs at stops within 300 m) | LTA DataMall, passenger volume by bus stop | monthly |
| How many HDB flats are within 400 m | HDB Property Information (data.gov.sg), placed with OpenStreetMap addresses | yearly |
| Eve of a public holiday, public holiday | MOM public holidays (data.gov.sg); size of the effect from Google's 2022 Community Mobility Report for Singapore (grocery & pharmacy) | yearly |
| Rain now, thundery showers forecast | NEA via data.gov.sg | every 5 min |
| Cars arriving at HDB carparks within 250 m | HDB carpark availability (data.gov.sg) | every minute |
| Packed buses arriving at the nearest stop | LTA DataMall bus arrival | every minute |

Tap-outs are used rather than tap-ins because people getting off near a housing estate in the evening are the after-work shoppers. This is a starting guess, which the Week 13 timings check.

Estimate = usual level for this hour x flats nearby x holiday x rain x cars x buses, kept between 0 and 100. Every weight is in `config.json`.

## Files

- `build_static.py`: run once, and monthly for a new bus month. Writes `data/static.json`.
- `build_live.py`: run every 15 min by `.github/workflows/live.yml`. It publishes `live.json` (and `history.csv` for the stores in `watch_stores`) to the `data` branch, which the app reads.
- `compare.py`: after timing real queues, compares them with the estimates and prints the wait ranges to put in `config.json`.
- `common.py`: shared helpers. Only the Python standard library is used.

## Setup

1. Get an LTA DataMall account key (free) at datamall.lta.gov.sg.
2. On your own computer: `set LTA_KEY=...` (Windows) then `python pipeline/build_static.py`. Commit the new `data/static.json`.
3. On GitHub: Settings > Secrets and variables > Actions > New repository secret, name `LTA_KEY`. An optional `DATAGOV_KEY` gives data.gov.sg higher rate limits.
4. Actions tab > Live estimates > Run workflow, to test it once.

If a source is down, the estimate carries on without it, and `live.json` lists which sources failed under `src`. If `live.json` is more than an hour old, the app ignores it.

## Limits

- It is a forecast from people moving around the area, not a count of the queue. Week 13 timings tell us how close it gets.
- GitHub runs the schedule every 15 min at best, and runs can be late at busy times.
- The wait ranges for quiet, moderate and busy are placeholders until `compare.py` has real timings.

Data: © OpenStreetMap contributors (ODbL). Contains information from data.gov.sg (HDB, NEA, MOM) under the Singapore Open Data Licence, and from LTA DataMall. Google COVID-19 Community Mobility Reports.
