# Suraksha Setu

Integrated cyclone & flood disaster management — Seva First Innovation Challenge 2026, Theme 05 Surakshit Bharat.

One platform from warning to rescue: official forecasts in, shelters allocated, safe routes out, stranded people found, everyone accounted for. Built to keep working when the network doesn't (offline packs, SMS fallback, LoRa field sensors).

## What's in this folder (day 1)

```
backend/            FastAPI + PostgreSQL/PostGIS API
  app/core/         the decision logic — pure Python, unit-tested
    allocator.py      shelter allocation: groups kept together, capacity, danger-first, minimal-churn rebalance
    stranded.py       stranded-person scoring, outage detection, rescue-task clustering
    reconciliation.py who is accounted for, by area; families split between safe/unsafe
    sms.py            SMS protocol for feature phones and no-data pings
  app/routers/      citizen app API, official dashboard API, SMS + sensor gateways
  app/services/     database glue, routing (GraphHopper or safe straight-line fallback), replay clock, live updates
  tests/            unit tests for the core logic
scripts/smoke_test.py  end-to-end test of the whole API on a mini Michaung scenario
docker-compose.yml     database + API
```

## Run it

**You need:** Docker Desktop (Windows/Mac) or Docker Engine (Linux), and Python 3.10+ for the tests.

```bash
cp .env.example .env            # on Windows: copy .env.example .env
docker compose up -d --build
```

- API docs (try every endpoint in the browser): http://localhost:8000/docs
- Health check: http://localhost:8000/api/health
- Official endpoints (all writes, plus reads with names / phones / locations) need the passcode in the
  `X-Official-Key` header: `OFFICIAL_KEY` in `.env`, demo default `suraksha2026`. The scripts send it
  automatically; the dashboard asks for it (pre-filled for the demo). Change it for any real deployment.

**Unit tests** (no Docker needed):
```bash
cd backend
python -m unittest discover -s tests -v
```

**Routing map (once):** South India + Odisha + Assam, so routes, road clicking and reroutes work in every scenario.
Download into `data/osm/`: `southern-zone.osm.pbf` (https://download.geofabrik.de/asia/india/southern-zone-latest.osm.pbf),
`odisha.osm.pbf` and `assam.osm.pbf` (https://download.openstreetmap.fr/extracts/asia/india/), then merge them. The files come
from different days, so merge as history and keep only the newest version of each object (a plain merge gives duplicate nodes):
```bash
docker run --rm -v "$PWD/data/osm:/data" debian:bookworm-slim sh -c "apt-get update -qq && apt-get install -y -qq osmium-tool && osmium merge /data/southern-zone.osm.pbf /data/odisha.osm.pbf /data/assam.osm.pbf -o /tmp/m.osh.pbf && osmium time-filter /tmp/m.osh.pbf -o /data/india-ops.osm.pbf --overwrite"
```
Build the graph once in the side volume (~20 min, ~8 GB RAM; the running GraphHopper keeps serving meanwhile), then restart it:
```bash
docker run --rm -v "$PWD/data/osm:/data:ro" -v "$PWD/graphhopper/config.yml:/gh/config.yml:ro" -v suraksha-setu_ghcache_ops:/gh/graph-cache suraksha-setu-graphhopper java -Xmx10g -jar /gh/graphhopper-web.jar import /gh/config.yml
docker compose up -d graphhopper
```
Without the map the API still works with straight-line routing.

**Shelter & hospital directory (once):** `python scripts/build_facilities.py` (osmium in Docker over each region file; ~130k facilities).
Official district lists with coordinates can be imported as CSV from the dashboard (Shelters → Directory).

**Demo data** (Cyclone Michaung replay, Chennai, Dec 2023):
```bash
python scripts/load_michaung.py      # track, weather, rivers (cached in data/raw; --offline after the first run)
python scripts/seed_demo.py          # emergency zone, approximate flood zones, 36 DEMO shelters
python scripts/route_demo.py         # proves routes go around a blocked road
```

**End-to-end smoke test** (needs the API running on a fresh database):
```bash
docker compose down -v && docker compose up -d --build
python scripts/smoke_test.py
```
It should end with `N/N checks passed`. If anything fails, send the output back.

## Key ideas (for the pitch)

| Problem | What Suraksha Setu does |
|---|---|
| Towers fail → thousands of phones go silent → alert flood | Each person gets an explainable risk score; area-wide silence is recognised as an outage; nearby people merge into one rescue task (≤300 m, one boat team) |
| Shelters overflow; families separated | Groups are never split; capacity is never exceeded; people in the worst zones are placed first; when a shelter closes only its people are moved |
| Roads flood or slide during evacuation | Officials, field sensors (LoRa, no cell network) and survivor reports mark roads; routes avoid them instantly |
| No data / feature phones | App falls back to SMS pings; anyone can text HELP, SAFE, SHELTER <pincode>, STATUS |
| 2G, congested or no network | **Suraksha Wire v1** ([docs/WIRE_PROTOCOL.md](docs/WIRE_PROTOCOL.md)): 20 queued location fixes in 132 bytes (vs ~2.2 KB JSON), the same packet over HTTP or one SMS, retries de-duplicated, state downloaded only when it changed (304), route changes delivered as one SMS, and the server tells each phone how often to report (2 min at risk, 30 min once sheltered, slower on low battery) |
| Privacy | Location is accepted **only** during a declared emergency and only inside its zone |
| "Did everyone make it?" | Live reconciliation: in shelter / safe elsewhere / needs rescue / unaccounted, by area |

## Demo replay

The replay clock (`POST /api/ops/clock`) makes the whole system run on Cyclone Michaung time (Chennai, 3–5 Dec 2023), optionally sped up. Data sources (all free, no key): Open-Meteo historical weather and GloFAS flood API, IBTrACS cyclone track, SRTM elevation, OpenStreetMap.

## Next

Citizen app (Flutter: normal + emergency mode, offline pack, Wire v1 codec in Dart), SMS gateway phone, ESP32 + LoRa sensor node, 2,000-citizen simulator.
