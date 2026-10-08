# CLAUDE.md — Suraksha Setu (handoff from claude.ai planning chat, 7 Oct 2026)

Read this first. It carries everything decided so far; the original chat is not available here.

## The competition
- **Seva First Innovation Challenge 2026, South Zone edition** (Ministry of Education / MIC), https://sevafirst.mic.gov.in/
- **Level 2 (ITI/Polytechnic), Track A (Product/Technology)** — a *working prototype* is expected; judges at this level expect hands-on engineering/electronics.
- **Theme 05 Surakshit Bharat** (Safety systems, Digital services).
- **Hard deadline: 24 Oct 2026.** Aim to submit 23 Oct. Submission = online abstract + PDF pitch deck (≤20 MB) + public demo video link. Assume it can't be edited after submitting.
- Judged on 6 criteria: Problem clarity, Originality, Demonstrated feasibility, Cost (per unit / per cycle, who pays), Beneficiary impact (who, how many, how much), Scalability (other districts).
- Solo developer (the user), Polytechnic student. Has a laptop + desktop, **2 Android phones** (one for the app, one as SMS gateway), lab access for ESP32/Arduino.

## The idea (user's vision — keep it whole, they want the FULL system, not a cut-down scope)
An integrated disaster management system for **cyclones and floods** that works *alongside* existing government infrastructure.
- **Phase 1 – before:** pull existing official data (IMD, INCOIS, CWC-type data; for the demo, free public/historical sources), show forecasts, severity, alerts on one dashboard. We do NOT try to out-predict IMD — we consume forecasts and turn them into action. The user agreed.
- **Phase 2 – during:** evacuation, guidance and rescue, driven by a citizen app + an official/rescue dashboard.

### Components
1. **Command Dashboard (web, officials + rescue teams):** live/replayed cyclone track, wind, rain, pressure, river level, surge; severity per zone; declare emergency zone; shelters CRUD + live occupancy; mark roads blocked/flooded (plus sensor + AI risk + survivor reports); rescue queue (officials assign teams, teams update status); reconciliation (registered vs checked-in vs unaccounted, by area).
2. **Citizen App (Android, two modes):**
   - *Normal mode* (good network): forecasts/alerts, preparedness info, emergency contacts, family/group code. When a warning is issued it pre-downloads the offline pack (offline map tiles, shelters, safe route).
   - *Emergency mode* (little/no network): stripped-down, battery-saving UI — assigned shelter + offline route, big I'm Safe / Need Help buttons, one-tap 112/108/101/1070/1077, "Have you reached the shelter?" prompt, location pings over data → SMS fallback → queued.
   - Pitch line: app could be preloaded on phones.
3. **SMS layer:** Android phone as gateway. Feature phones text `SAFE`, `HELP [msg]`, `SHELTER <pincode>`, `STATUS`. App sends `SS <lat> <lon> <battery> <unix_ts>` pings when no data.
4. **Brain (backend):** shelter allocator, route safety (blocked areas + simple explainable AI road-risk score from elevation/rainfall/distance to river-coast/past flood points), stranded detector, reconciliation.
5. **Field hardware:** ESP32 + JSN-SR04T waterproof ultrasonic + SX1278 LoRa (no cell network needed). Water above threshold → road auto-marked flooded on the dashboard. Parts to order: 2× ESP32, 2× SX1278, 1× JSN-SR04T, battery.

### Decisions the user made
- Shelter allocation keeps **families/groups together** only. Elderly / disabled / pregnant counts are **recorded for aftermath & supplies, NOT used in allocation**.
- Check-in: **automatic by location**, plus an in-app "have you reached?" confirmation.
- Location tracking permission is given beforehand, but **location is only tracked/stored during a declared emergency** (privacy by design — judges will ask).
- Stranded detection must handle mass outages: weigh by hazard zone, merge nearby silent phones, detect area-wide silence (outage), SMS fallback. User explicitly wanted this.
- User wants the system "fast, reliable, works no matter what, efficient" and left tech choices to Claude.
- **Demo event: Cyclone Michaung, Chennai, Dec 2023** (cyclone + severe urban flooding, people stranded in Velachery/Pallikaranai) — chosen for maximum impact and to show off every feature. Replay real data as if live, with ~2,000 simulated citizens.

## Tech stack (decided)
- Backend: Python FastAPI + PostgreSQL/PostGIS (docker-compose). **Built — see below.**
- Routing: self-hosted **GraphHopper 11.1** (own image in `graphhopper/`, official jar) on a Chennai OSM clip, profiles `foot` + `car`, CH + LM. Blocked areas sent per request as custom_model `areas` + `priority multiply_by 0` with `ch.disable: true` (still required in 11.1). **Working.** Falls back to straight-line ×1.3 (refusing paths through blocked areas) when GH is down; circuit breaker skips GH for 30 s after a failure.
- Dashboard: React + MapLibre (OpenStreetMap).
- Citizen app: Flutter (Android), offline tiles (OSM), local storage, SMS fallback.
- Data (free, no key, verified): Open-Meteo archive API `https://archive-api.open-meteo.com/v1/archive` (hourly precip, wind, gusts, pressure; Dec 2023 covered), Open-Meteo Flood API `/v1/flood` (GloFAS river_discharge, daily, 1984→), IBTrACS v4 (Michaung track), SRTM elevation, OSM.

## Current state of the code (end of 7 Oct session: backend verified + all Day-2 work done)
```
backend/app/core/         pure-Python logic, 30 unit tests passing (python -m unittest discover -s tests, from backend/)
  allocator.py            groups never split, capacity respected, highest hazard first, rebalance keeps valid assignments (pass 1) before placing newcomers
  stranded.py             per-person explainable score (SOS=100; hazard 45*severity; silence up to 30; seen-once +10; low battery +5; dwell-in-zone 10–25 from 2 h; outage halves silence), RESCUE ≥60, WATCH ≥30; leader clustering ≤300 m (single-linkage was rejected: it chained 100 people into 3 tasks)
  severity.py             area score 0..1: rain_24h (IMD bands) .45, hourly intensity .15, gust .15, river vs Nov-median normal .25 faded 3→8 km; LOW/MODERATE/HIGH/SEVERE at .2/.4/.6; reasons list
  reconciliation.py, sms.py, geo.py
backend/app/services/     engine.py (DB↔core glue; allocation serialized by a pg advisory lock), routing.py (GH 11.1 client), clock.py (replay clock), live.py (WebSocket), geom.py
backend/app/routers/      citizens.py (X-Citizen-Token auth), official.py (/api/..., incl. GET /api/route car|foot), gateway.py (SMS + sensors), data.py (/api/data/*: storm, weather, rivers, severity, import; reads limited to replay-clock now)
backend/app/db.py         init_db + UPGRADES list (idempotent ALTERs for older DBs; no Alembic)
graphhopper/              Dockerfile + config.yml (GH 11.1, foot+car, CH+LM; `import.osm.ignored_highways: ""` is mandatory in 11)
scripts/smoke_test.py     end-to-end, 26 checks (needs a fresh DB): 26/26 with and without GraphHopper
scripts/route_demo.py     proves a route goes around a road blocked via POST /api/roads (foot + car)
scripts/load_michaung.py  stdlib-only loader, caches to data/raw/, --offline works; POSTs /api/data/import (replace-style)
scripts/seed_demo.py      re-runnable: sets clock 2023-12-03T12:00Z, declares emergency, 7 approx. hazard zones, 36 "DEMO" shelters (15,650 places)
scripts/simulate.py       early simulator (--people N, --seed): families, pings, allocate, walk to shelter (auto check-in), silent phones, SOS, safe, SMS HELP; leaves clock at 4 Dec 08:30 IST and runs the detector. 200 people ≈ 30 s
dashboard/                React 19 + MapLibre 6 (plain JS, Vite 8). `npm --prefix dashboard run dev` → http://localhost:5173 (proxies /api + /ws to :8000). Files: api.js (fetch, live polling 5 s + WebSocket), MapView.jsx (all layers, click tools, popups), panels.jsx (clock, cyclone, severity, rivers, shelters), ops.jsx (map tools, selected item, rescue queue, reconciliation, SMS call-backs), ui.jsx
  MapLibre 6 has only named exports; `optimizeDeps.exclude: ['maplibre-gl']` is required or its worker fails to load. Map does not start while the Claude browser pane is hidden (0 rAF) — not a bug.
docker-compose.yml        db (postgis 16-3.4) + api + graphhopper (volume ghcache; map from ./data/osm)
data/ (git-ignored)       osm/southern-zone.osm.pbf (Geofabrik, 6 Oct 2026) → osm/chennai.osm.pbf (bbox 79.90,12.65,80.40,13.40; 23 MB; osmium in a debian container); raw/ = IBTrACS + Open-Meteo + GloFAS caches
```
**Fresh demo setup:** `docker compose down -v && docker compose up -d --build`, then `python scripts/load_michaung.py --offline`, then `python scripts/seed_demo.py`.

Data facts (verified): Michaung has 49 track points; peak 55 kt, SCS, 986 hPa (IMD); closest ~74 km from Chennai on 4 Dec 06Z. ECMWF IFS archive (pinned `models=ecmwf_ifs`) gives 190–235 mm on 4 Dec IST. GloFAS cells: Adyar 13.025,80.225 (normal 30.8 → peak 694 on 5 Dec), Cooum 13.075,80.225 (20.8 → 589), Kosasthalaiyar 13.225,80.275 (47.9 → 2079 on 6 Dec). Pallikaranai has no GloFAS channel, so it uses the nearest channel cell 12.925,80.175 (inflow catchment, 11.8 → 160). River obs are stamped at day start (GloFAS is a forecast product, known in advance). City severity peaks ~4 Dec 12Z (17:30 IST).

Machine: Windows 11, Python 3.14 on host, 32 GB RAM. Docker Desktop 4.94 is installed **per-user** at `%LOCALAPPDATA%\Programs\DockerDesktop` and its `resources\bin` was not on PATH in the first session (prepend it, or restart the app); Docker Desktop does not auto-start — start it if the engine pipe is missing. Node 24.
Flutter 3.47.6 at `C:\flutter_windows_3.47.6-stable\flutter\bin` (on PATH), Android SDK at **`C:\andstu`** (ANDROID_HOME; platform 37, build-tools 36, cmdline-tools, NDK 28.2 auto-installed by Gradle), `GRADLE_USER_HOME=C:\gradle`, Java = Android Studio's `jbr`. `flutter doctor`: no issues.
**The `!` in the Windows username breaks Gradle** (tested: in a `!` path → "No build receipt resource found"; same app in `C:\dev\` builds an APK). So on 8 Oct the repo **moved to `C:\dev\suraksha-setu`** (user agreed; copied with robocopy, verified: same file count, git clean, stack + route demo + tests OK; Docker volumes keep their names because the folder name is unchanged). The old copy at `C:\Users\Yoooo!\Documents\suraksha-setu` is stale — the user deletes it. Never build Flutter from a path containing `!`. Test project `C:\dev\flutter_path_test` can be deleted.

Known gaps / to do:
- ~~Rescue task IDs churn~~ fixed 7 Oct: `stranded.match_tasks` keeps an open task's id while it still holds ≥ half its people (smoke check added, 26 checks).
- Allocator does not exclude shelters inside hazard zones (seed keeps them outside); consider excluding/penalising.
- Severity is computed live and NOT written into hazard_zones.severity (officials stay in control); could add an "apply suggested severity" button.
- Allocation = up to 5 route calls per unit (~10 ms each with GH): ~2,000 people ≈ 10–40 s per full rebalance. Parallelise route calls if the simulator shows it's too slow.
- SMS HELP from feature phones has no location → `/api/ops/sos-callbacks`. No auth on official endpoints yet (add a simple login before demo; must also cover /api/data/import).
- Git identity `dynamo1c <gtanmay6u@gmail.com>` confirmed by the user as theirs.
- Detector (8 Oct): task reasons via `stranded.task_reasons` — "SOS pressed" always first (was hidden by most_common(4)), silence and dwell lines merged ("silent up to 14 h ×3"); confirmed SOS adds +25 priority so a lone SOS outranks a silent family. Told the user; they may want to change it.
- In the 200-person sim ~43% end up RESCUE, mostly people who stayed home inside flood zones (dwell signal, by design). Tune sim fates / dwell weights on simulator day so the demo queue is believable.
- 8 Oct evening, after the move: dashboard **visually verified** (map, layers, legend + layer switches, popups, selected-shelter panel, mark-road tool, rescue queue, reconciliation, call-backs, hazard tab, cyclone track). Fixed: map was 0 px tall (MapLibre CSS overrode ours → `main > .map`); preview tool kept launching Vite from the OLD folder → launch.json uses absolute `C:/dev/suraksha-setu/dashboard` (also copied into the old folder's .claude/launch.json).
- Replay clock is now persisted (`app_state` table, restored on startup) and changing it re-runs the detector; ops queries ignore pings/check-ins/SOS/safe after clock-now (rewind works).
- Dwell rule changed (user told): WATCH after 2 h in a hazard zone, RESCUE after ~4.5 h in a 90% zone (DWELL_THRESHOLD 2 h, CAP 6 h, 10 + up to 15 pts). Was RESCUE after ~1 h.
- Still to build on the dashboard: login, shelter supply edits, hazard polygon drawing, road-risk layer, SMS/sensor live feed.

## Schedule (deadline 24 Oct)
| Days | Work |
|---|---|
| 7 Oct | Order hardware. Backend verified ✅ (25/25). GraphHopper ✅, Michaung loader ✅, demo seed ✅ (Day-2 work finished a day early) |
| 8 Oct | ✅ rescue-task ids stable; ✅ Flutter + Android toolchain; ✅ dashboard v1 (all layers, map tools, shelter/road/hazard actions, rescue queue, reconciliation, SMS call-backs); ✅ early simulator; ✅ SOS-reason bug fixed |
| 9–11 Oct | Dashboard: visual check + polish, login, remaining features (see known gaps); start Flutter app early if dashboard is done |
| 12–15 Oct | Flutter app: normal mode, groups, emergency mode, offline map/route, pings, check-in, SOS, contacts |
| 16–17 Oct | Wire allocator rebalancing + detector into UI end-to-end |
| 18 Oct | SMS gateway app/phone + feature-phone commands |
| 19–20 Oct | ESP32 + LoRa sensor node → dashboard; road risk model |
| 21 Oct | Simulator (~2,000 citizens) + full end-to-end run |
| 22 Oct | Record demo video |
| 23 Oct | Pitch deck + abstract, submit |

## The user's own words (from the planning chat, lightly trimmed)

**Original idea:**
> we build a integrated disaster management system which can be implemented alongside the existing infrastructure mainly for this demo i was thinking of building the system for cyclones and floods. for cyclone we build a dashboard / system which takes data from the sensor array already built by the gov of india we use that data to predict cyclones storms and all the things we can predict with that data and make it know to public and this was one half. the other half will be the emergency state for when the hurricane or storm is actually taking place ... similar yet dynamic for the flood part as well. so the idea is when the disaster is taking place the evacuation management rescue and guidance of citizen will be aided by a mobile app. in this system officials can mark all the allocated shelters and the people can see these allocated shelters and can be lead to these shelters accordingly. also we can manage the number of people in each shelter based on their location and other factors and shelters can be dynamically allocated. also during disasters some roads can get flooded or face a landslide thus effectively hindering people from reaching safety. we can run predictive ai based on known information that can tell about this route safety and also the officials can mark the roads which arent safe or cant be traversed on their side which they can get to know by survivor reports and emergency surveys. and also i want to add a location logger type function in the case someone has been stranded or a group of people have been stranded in a place but their location has been being logged in that danger zone for sometime or their location data has been logged once during the start and after the data stopped coming. these conditions can trigger an alert for the rescue teams to go in to that place to check and rescue survivors. it also would log the user data and recheck if all the people whose data is present have they made it to some or the other shelter. and also emergency contacts will be added for easy fast dialing to services.

**On prediction:** "i want to build a integrated system with everything in one place. ill take the predictions, query that and make it easier for myself. im not against using whats already there."

**On the silent-phone problem** (outage weighting, grouping, tower check, SMS fallback): "yes ... thats what i had in mind to build."

**On data:** no government feed access — "we will find something like that and build a prototype and a good demo." Wants ALL data available (wind, rainfall, river level, surge) displayed even if not all used in models; use it to analyse severity and assess situations.

**On users:** "mobile app for citizens with normal everyday [mode] with good network, and a resourceful bare minimum but useful ... optimized mode during an emergency, works with less to no network, does what its supposed to do. and an administrator side for officials and rescue teams. the officials can guide the teams based on the alert system, or rescue is directly handled."

**On onboarding:** "we will make a download app and pitch like this can be preloaded onto phones, and sms integration can and shall be done."

**On check-in:** "auto by location, also the people can be prompted on the app like have you reached."

**On allocation:** "families yes. others im not sure — asking and documenting the number of pregnant women, elderly, disabled is needed for aftermath or bringing supplies to injured etc, but i dont feel accounting that would be a good idea for shelter allocation. so only families or groups of people together."

**On privacy:** "the permission will be allowed beforehand but the location of people will only be tracked in the time of emergency. non-emergency times data is irrelevant."

**On tech:** "i want this system of apps to be fast, reliable and should work no matter what ... and efficient."

**On scope:** "i want to bring my idea into the whole thing!!!!" — build everything, not just three features.

**On the demo:** "i want a demo with the most impact and it should show off everything i built."

## Other files
- `docs/Suraksha_Setu_Project_Plan.docx` — the written plan (system, tech, schedule) from the chat.
- A Gujarat-edition manual (sfic.co.in) was shared by mistake; the user confirmed they are on the **South Zone** portal with the **24 Oct** deadline. Ignore the Gujarat rules (there "Track A" means a PSU problem).
- The user had earlier considered (and dropped as "too small") an urban-flood response idea; don't revisit it.

## How to work with this user
- Explain clearly and simply; they're a diploma student building solo. They're energetic and want the full vision built.
- Be honest about risks and timing; don't flatter. Keep the deep effort on allocator, stranded detector, offline mode — that's where judges will dig.
