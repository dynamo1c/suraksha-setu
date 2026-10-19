<p align="center">
  <img src="docs/img/banner.svg" alt="Suraksha Setu: a bridge to safety for cyclones and floods" width="100%">
</p>

<p align="center">
  <img alt="Theme" src="https://img.shields.io/badge/Theme_05-Surakshit_Bharat-0EA5E9?style=for-the-badge">
  <img alt="Level" src="https://img.shields.io/badge/Level_2-Track_A_Product-22C55E?style=for-the-badge">
  <img alt="Status" src="https://img.shields.io/badge/status-working_prototype-F59E0B?style=for-the-badge">
</p>

<p align="center">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white">
  <img alt="PostGIS" src="https://img.shields.io/badge/PostgreSQL_+_PostGIS-336791?style=flat-square&logo=postgresql&logoColor=white">
  <img alt="GraphHopper" src="https://img.shields.io/badge/GraphHopper_11-routing-4CAF50?style=flat-square">
  <img alt="React" src="https://img.shields.io/badge/React_19-MapLibre-61DAFB?style=flat-square&logo=react&logoColor=black">
  <img alt="Kotlin" src="https://img.shields.io/badge/Kotlin-Jetpack_Compose-7F52FF?style=flat-square&logo=kotlin&logoColor=white">
  <img alt="Wire v1" src="https://img.shields.io/badge/Wire_v1-132_bytes_per_20_fixes-A78BFA?style=flat-square">
  <img alt="Tests" src="https://img.shields.io/badge/tests-86_backend_·_20_app-22C55E?style=flat-square">
</p>

<h3 align="center">From the first forecast to the last family accounted for, on one platform that keeps working when towers fail.</h3>

---

When a cyclone makes landfall, three things break at once: **people don't know where to go**, **roads to safety
flood or slide**, and **the mobile network collapses** exactly when rescue teams need to know who is stranded.
Suraksha Setu is an integrated system that works *alongside* existing government infrastructure. It takes
official-style forecasts in, turns them into **shelter assignments, safe routes and rescue tasks**, and keeps
citizens connected by **data, then plain SMS, then an offline queue**.

<table>
  <tr>
    <td width="33%" valign="top">
      <h3>Before</h3>
      Live All-India monitor: wind, rain, gusts and pressure on an animated field; 20 river gauges with 7-day
      flood forecasts; an explainable severity score per area. Officials draw the emergency boundary and
      <b>choose the shelters before anyone is alerted</b>.
    </td>
    <td width="33%" valign="top">
      <h3>During</h3>
      Every phone gets its shelter and a walking route <b>in the same update that announces the emergency</b>.
      Roads marked flooded (by officials, sensors, the AI risk model or survivor reports) reroute exactly the
      households using them. Help requests arrive even with <b>no mobile data</b>.
    </td>
    <td width="33%" valign="top">
      <h3>After</h3>
      Live reconciliation: in a shelter, safe elsewhere, needs rescue, unaccounted, by area. Elderly,
      disabled and pregnant counts per shelter guide supplies (never used to split families). Every SMS,
      route change and rescue is logged.
    </td>
  </tr>
</table>

## Contents

- [Highlights](#highlights)
- [How it fits together](#how-it-fits-together)
- [Works when the network doesn't](#works-when-the-network-doesnt)
- [The brain](#the-brain)
- [Screens](#screens)
- [Quick start](#quick-start)
- [Repository layout](#repository-layout)
- [Privacy by design](#privacy-by-design)
- [Data sources](#data-sources)
- [Roadmap](#roadmap)

## Highlights

| | |
|---|---|
| **Declare = one task, shelters first** | Draw the area → the fixed official shelters inside it are switched on, suggested schools and halls are one click away, relief camps go on any empty spot → review → declare. Allocation runs *before* the alert is published. |
| **Families never split** | A household or travel group always goes to the same shelter; capacity is never exceeded; people in the worst zones are placed first; a much closer shelter (≥ 40 % and ≥ 500 m) pulls a household over, smaller gains never cause churn. |
| **Road-exact rerouting** | Click a road and only that stretch, junction to junction, closes. GraphHopper re-plans every affected household, and each phone gets *"ROUTE CHANGED: Velachery Main Road is flooded. New route…"*. |
| **Stranded detector** | An explainable score per person (SOS, time inside a hazard zone, silence, battery). Area-wide silence is recognised as a **network outage**, not 500 emergencies. Nearby people merge into one boat-sized task (≤ 300 m). |
| **Zone sweeps** | Who is inside each hazard zone is tagged in the database; a HIGH/SEVERE zone with people still inside becomes a sweep task, ranked by severity × people, with a suggested team count. |
| **Suraksha Wire v1** | A purpose-built binary protocol: 20 location fixes in **132 bytes** (vs ~2.2 KB JSON), the same packet over HTTP or a single SMS, de-duplicated by sequence number, with receipts. [Spec →](docs/WIRE_PROTOCOL.md) |
| **SMS gateway in the same APK** | A second Android phone at the command center relays citizens' texts to the server and the server's alerts back. No paid SMS provider or DLT approval is needed for the prototype, and several gateways on different operators share the load. |
| **Phones decide privately** | The phone checks its *own* position against the emergency boundary. Outside it, the phone shows a notice and its location never leaves the device. |

## How it fits together

```mermaid
flowchart LR
    subgraph Sources["Official-style data (free, no key)"]
        OM["Open-Meteo<br/>forecast + archive"]
        GF["GloFAS<br/>river discharge"]
        IB["IBTrACS<br/>cyclone tracks"]
        OSM["OpenStreetMap<br/>roads + 130k facilities"]
    end

    subgraph Server["Command center server (FastAPI + PostGIS)"]
        BR["Brain<br/>allocator · stranded detector<br/>zone sweeps · road risk · reconciliation"]
        GH["GraphHopper<br/>foot + car routing"]
        WI["Wire v1 codec<br/>HTTP + SMS"]
    end

    DB["Dashboard<br/>React + MapLibre"]
    APP["Citizen app<br/>Kotlin + Compose"]
    GW["SMS gateway phone<br/>same APK"]
    FP["Feature phones<br/>HELP · SAFE · STATUS"]

    Sources --> BR
    BR <--> GH
    DB <-->|"officials, rescue teams"| BR
    APP <-->|"data: Wire v1 + long-poll"| WI
    APP <-->|"no data: SMS"| GW
    FP <-->|"SMS"| GW
    GW <-->|"inbound + outbox"| WI
    WI <--> BR
```

**Declaring an emergency.** The phones learn about it at the same moment they learn where to go:

```mermaid
sequenceDiagram
    autonumber
    actor O as Official
    participant D as Dashboard
    participant S as Server
    participant P as Citizen phones
    O->>D: Draw the boundary, name it
    D->>S: Preview shelters for this area
    S-->>D: Official shelters (all on), suggested buildings, registered households
    O->>D: Switch shelters, add buildings and relief camps, review
    D->>S: Declare with the chosen shelters
    S->>S: Open shelters, allocate (home pins), plan walking routes
    S-->>P: Emergency + shelter + route, in the first update
    P->>S: First location fix (only now, only inside the area)
    S->>S: Re-allocate within 2 s if the person is elsewhere
```

## Works when the network doesn't

<p align="center">
  <img src="docs/img/three-paths.svg" alt="One Wire v1 packet, three ways out: internet, SMS through the gateway phone, or the offline queue" width="100%">
</p>

| Measured | Plain JSON | Suraksha Wire v1 |
|---|---|---|
| 20 queued location fixes + flags | ~2.2 KB | **132 bytes**, fits one SMS as base64url |
| Phone state (shelter, route, notice, family) | 2,413 B | **596 B**, then **0 B** (`304 Not Modified`) |
| Route change for an offline phone | n/a | **one SMS** (`S2R`: shelter, distance, reason, simplified route) |
| "Did my help request arrive?" | n/a | **`S2A` receipt** by SMS; no receipt in 4 min → resent to the next gateway |
| How often to report | fixed | server decides: **2 min** at risk, **30 min** in a shelter, ×2 / ×3 on low battery |

> **Real-world test, 19 Oct 2026:** two phones on different networks (Samsung M56 as the citizen, Motorola Edge 70
> as the gateway). With mobile data cut off, *NEED HELP* travelled by SMS, appeared on the dashboard as
> `[sms] [water rising] 1 person`, and the receipt flipped the phone to **"SMS only · delivered"**. A road marked
> flooded on the dashboard then rerouted the still-offline phone by SMS. Along the way the test exposed a dual-SIM
> phone silently dropping texts from a SIM without an SMS pack. The app now waits for the network's answer and
> falls back to the other SIM.

## The brain

<details open>
<summary><b>Shelter allocation</b> · <code>backend/app/core/allocator.py</code></summary>

- Units are households or travel groups: **never split**, capacity never exceeded.
- Highest hazard first; bigger groups first among equals; deterministic.
- A shelter inside a HIGH/SEVERE hazard zone is a last resort only; milder zones cost `×(1 + severity)`.
- Rebalancing keeps every still-valid assignment (people already walking are not bumped). It moves a household
  only when its shelter closed, filled, became unsafe or unreachable, or a shelter **≥ 40 % and ≥ 500 m closer**
  opened.
- Distances are real walking routes: GraphHopper, nearest 5 safe + 2 unsafe shelters per household, computed in
  parallel. About 700 households are allocated in roughly 5 s.
</details>

<details>
<summary><b>Stranded-person detector and zone sweeps</b> · <code>backend/app/core/stranded.py</code></summary>

- Per-person explainable score: SOS = 100, hazard 45 × severity, silence up to 30, seen once +10, low battery +5,
  time inside a hazard zone 10 to 25 from 2 h. **RESCUE ≥ 60, WATCH ≥ 30**.
- **Outage-aware:** when a whole area goes quiet at once, the silence weight is halved, because the towers are
  down, not 500 people at once.
- Leader clustering ≤ 300 m: one task is one team or boat (single-linkage chained 100 people into 3 tasks and was
  rejected).
- Zone sweeps: one task per HIGH/SEVERE zone with people still inside, priority = severity × people × 10 + 25 per
  SOS, teams = ⌈people / 25⌉.
- Task ids stay stable across runs while a task keeps most of its people, so the dashboard never loses a task
  under the official's cursor.
</details>

<details>
<summary><b>Road safety</b> · <code>backend/app/core/road_risk.py</code>, <code>roadblock.py</code></summary>

- Explainable flood risk for real Chennai corridors: rain (IMD bands), intensity, river level × distance, times
  susceptibility (low-lying, near water, flooded before). Every score lists its reasons.
- A blocked road is a narrow strip along the exact road edge, trimmed back from both junctions so crossing roads
  stay open.
- Hazard zones can be switched to *block routes*; the preview shows which households would be rerouted before
  anything is saved.
</details>

<details>
<summary><b>Severity and live feeds</b> · <code>backend/app/core/severity.py</code>, <code>services/live_feeds.py</code></summary>

- Area score 0 to 1 from 24 h rain, hourly intensity, gusts and river level vs normal: LOW / MODERATE / HIGH / SEVERE.
- Live India: a 3° Open-Meteo grid blended into a 6° ring (Africa to Japan); 20 GloFAS river gauges with derived
  normal / warning / danger / extreme thresholds and 7-day forecasts. Cached and never blocking; a committed
  snapshot covers a dead network.
- Replay mode: five real disasters (Cyclone Michaung 2023, Fengal 2024, Wayanad landslides 2024, Assam floods
  2024, Cyclone Dana 2024) replayed on a server clock, so the whole system runs as if it were live.
</details>

## Screens

<table>
  <tr>
    <td width="33%"><img src="docs/img/dashboard_map.jpg" alt="Command dashboard map: hazard zones, shelters, rescue tasks"></td>
    <td width="33%"><img src="docs/img/dashboard_shelter.jpg" alt="Shelter inspector: occupancy, special needs, supplies"></td>
    <td width="33%"><img src="docs/img/dashboard_cyclone_track.jpg" alt="Cyclone Michaung track replayed over Chennai"></td>
  </tr>
  <tr>
    <td align="center"><sub>Command dashboard: zones, shelters, rescue queue</sub></td>
    <td align="center"><sub>Shelter inspector: occupancy, needs, supplies</sub></td>
    <td align="center"><sub>Cyclone Michaung (Dec 2023) replayed</sub></td>
  </tr>
</table>

**Citizen app:**
- **Normal mode:** a light everyday screen with weather, rivers, the risk ring, the nearest official shelter, a
  preparedness checklist and the family code.
- **Emergency mode:** a dark, battery-saving screen with the route map, hold-to-send **I'M SAFE / NEED HELP**,
  reports of what the person sees, family status and one-tap 112 / 108 / 101 / 1070 / 1077.

The release APK is **6.4 MB** for arm64, small enough to download on a weak network and to pitch as preloaded.

## Quick start

**You need:** Docker Desktop, Python 3.10+, Node 20+ (dashboard), Android Studio's JDK + SDK (app).

```bash
cp .env.example .env                      # set OFFICIAL_KEY, SMS_GATEWAY_SECRET, SMS_SEND_ALLOW
docker compose up -d --build              # PostGIS + API (+ GraphHopper once the map is built)
npm --prefix dashboard install && npm --prefix dashboard run dev   # http://localhost:5173
```

- API docs: http://localhost:8000/docs · health: http://localhost:8000/api/health
- Official actions need the passcode (`X-Official-Key`). The demo default is `suraksha2026`; change it for any
  real use.

<details>
<summary><b>Demo data</b> (Cyclone Michaung replay, Chennai, Dec 2023, plus four more disasters)</summary>

```bash
python scripts/load_michaung.py           # track, weather, rivers (cached in data/raw; --offline afterwards)
python scripts/seed_demo.py               # emergency zone, approximate flood zones, DEMO shelters
python scripts/simulate.py --people 200   # families, pings, walks to shelters, silent phones, SOS
python scripts/load_archive.py --offline  # Fengal, Wayanad, Assam, Dana
python scripts/seed_fixed_shelters.py     # 25 official (standby) shelters for Bangalore
```
Pick *Live India* in the dashboard's top-right menu for the live monitor.
</details>

<details>
<summary><b>Routing map</b> (once: South India + Odisha + Assam, ~20 min, ~8 GB RAM)</summary>

Download into `data/osm/`: `southern-zone.osm.pbf` from Geofabrik and `odisha.osm.pbf` + `assam.osm.pbf` from
openstreetmap.fr. Merge them as history, keeping only the newest version of each object (a plain merge gives
duplicate nodes):

```bash
docker run --rm -v "$PWD/data/osm:/data" debian:bookworm-slim sh -c "apt-get update -qq && apt-get install -y -qq osmium-tool && osmium merge /data/southern-zone.osm.pbf /data/odisha.osm.pbf /data/assam.osm.pbf -o /tmp/m.osh.pbf && osmium time-filter /tmp/m.osh.pbf -o /data/india-ops.osm.pbf --overwrite"
docker run --rm -v "$PWD/data/osm:/data:ro" -v "$PWD/graphhopper/config.yml:/gh/config.yml:ro" -v suraksha-setu_ghcache_ops:/gh/graph-cache suraksha-setu-graphhopper java -Xmx10g -jar /gh/graphhopper-web.jar import /gh/config.yml
docker compose up -d graphhopper
python scripts/build_facilities.py        # ~130k schools, colleges, halls, hospitals from OSM
```
Without the map, the API falls back to straight-line routing that still refuses blocked areas.
</details>

<details>
<summary><b>Citizen app and SMS gateway on real phones</b></summary>

Build from a path **without** special characters (Gradle breaks on `!` in Windows usernames):

```bash
cd android
./gradlew test assembleDebug              # 20 tests; APKs in app/build/outputs/apk/debug/
adb install -r -g app/build/outputs/apk/debug/app-arm64-v8a-debug.apk
adb reverse tcp:8000 tcp:8000             # the phone reaches the laptop over USB at http://127.0.0.1:8000
```
- **Citizen phone:** register in the app, then Settings → *SMS gateway number(s)*. Comma-separate several
  gateways on different operators.
- **Gateway phone:** on the welcome screen choose *"set up this phone as the SMS gateway"*, set the server
  address and `SMS_GATEWAY_SECRET`, then tap *Start*.
- **Server:** set `SMS_GATEWAY_NUMBER` and, for demos, `SMS_SEND_ALLOW` to your own numbers. The gateway then
  can never text anyone else; the simulated citizens have made-up numbers.
</details>

<details>
<summary><b>Tests</b></summary>

```bash
cd backend && python -m unittest discover -s tests -v    # 86 unit tests (allocator, detector, Wire vectors, road rules ...)
python scripts/smoke_test.py                             # end-to-end API run on a fresh database
cd android && ./gradlew test                             # Kotlin Wire codec: byte-for-byte equal to the Python vectors
```
</details>

## Repository layout

```
backend/                FastAPI + PostgreSQL/PostGIS
  app/core/               pure, unit-tested logic: allocator, stranded, severity, road risk, wire, sms, reconciliation
  app/services/           engine (DB <-> core), routing (GraphHopper), reroute, scope, uplink, live feeds, jobs
  app/routers/            citizens (app API), official (dashboard API), facilities, gateway (SMS + sensors), data
  tests/
dashboard/              React 19 + MapLibre 6 command center (Vite)
android/                Kotlin + Jetpack Compose citizen app with SMS gateway mode (one APK)
  app/src/main/java/org/surakshasetu/app/
    wire/                 Wire v1 codec (mirror of backend/app/core/wire.py)
    data/                 Repo, uplink queue, prefs, API client
    tracking/  sms/  gateway/  map/  ui/
graphhopper/            routing engine image + config (foot + car, CH + LM)
scripts/                data loaders, demo seeds, simulator, smoke test
docs/                   WIRE_PROTOCOL · EMERGENCY_WORKFLOW · SHELTER_WORKFLOW · APP_PLAN · project plan
```

## Privacy by design

- Location is accepted **only while an emergency is declared**, and only **inside its boundary**. Fixes outside
  it are dropped by the server, and the phone does not even send them.
- Before an emergency, the only place information is the **home pin** the citizen chose to give. It is used to
  pre-assign a shelter at the moment of declaration.
- Elderly / disabled / pregnant counts are recorded **for supplies and aftercare only**, never for allocation.
- The SMS gateway can text only consented app users, people who texted it first, or an explicit allow-list.
  Queued alerts expire after 30 minutes and when the emergency ends.
- Phone numbers on the gateway screen are masked (`98xxxx4878`).

## Data sources

All free and keyless, and used as stand-ins for the official feeds (IMD, CWC, INCOIS) a real deployment
would consume: [Open-Meteo](https://open-meteo.com/) forecast and ECMWF IFS archive,
[GloFAS](https://open-meteo.com/en/docs/flood-api) river discharge,
[IBTrACS v4](https://www.ncei.noaa.gov/products/international-best-track-archive) cyclone tracks,
[OpenStreetMap](https://www.openstreetmap.org/copyright) roads and facilities, OpenFreeMap tiles (app), Esri
World Light Gray Canvas (dashboard). River thresholds are derived from GloFAS history, not official CWC danger
marks. Demo zones and shelter plans are marked **DEMO** and approximate.

## Roadmap

- **Production SMS:** a state disaster authority's DLT-registered sender ID and an inbound long code through an
  SMS provider. They plug in behind the same gateway API, so the app and Wire v1 stay unchanged.
- ESP32 field sensors for live water levels on roads (the dashboard already simulates them).
- A "warning" stage before declaring (alert and offline pack, no tracking), Tamil / Hindi UI, drill mode, and a
  shelter in-charge app for live head counts.

---

<p align="center">
  <sub>Built for the <b>Seva First Innovation Challenge 2026</b>, South Zone · Level 2 (Polytechnic), Track A · Theme 05 Surakshit Bharat.</sub><br>
  <sub>Suraksha Setu means "bridge to safety".</sub>
</p>
