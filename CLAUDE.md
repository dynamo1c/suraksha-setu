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

## Current state of the code (17 Oct: Sprint 1.8 done — live All-India monitor + past-disaster archive)
Sprint 1.9 (17 Oct, the user's workflow: boundary → shelters → allocation → route network → click a road → phones reroute):
```
Road map     GraphHopper now on data/osm/india-ops.osm.pbf = Geofabrik southern-zone (6 Oct) + openstreetmap.fr odisha + assam (17 Oct;
             Guwahati→Jorhat car 291 km / 4.3 h verified; Assam facilities 2,218) merged with `osmium merge ... -o x.osh.pbf && osmium time-filter` (plain merge →
             "Possibly duplicate OSM node ID"). Graph in volume suraksha-setu_ghcache_ops (old Chennai-only volume `ghcache` can be deleted),
             import 18 min, peak 7.7 GB; compose passes JAVA_OPTS -Xmx10g via `command:` and mounts config.yml (no image rebuild:
             the Dockerfile's ADD re-downloads the 45 MB jar). Verified car routes Kalpetta→Nilambur 76 km, Cuttack→Bhadrak 104 km.
Roads        Dashboard road layer = GraphHopper's own vector tiles (/mvt, layer "roads": edge_id, street name, road_class) proxied by
             GET /api/roads/tiles/{z}/{x}/{y}.mvt (z>=12). Mark road: "Click a road" snaps to the GH edge (junction to junction, tile pieces
             merged), "Stretch A→B" = GH car route between two clicks, "Area (report)" = old circle. core/roadblock.py: narrow strip ±6 m,
             trimmed 8 m back from both junctions so crossing roads stay open; road_blocks has line, road_name, cause, edge_id.
Reroute      assignments store route (LINESTRING), route_m/s, route_edges [[edge_id,i0,i1]], route_streets, notice. engine.run_allocation →
             services/reroute.refresh: new route if none / shelter changed / route crosses a block; logs route_changes (reroute |
             reassigned | no_route, reason, old/new km) + phone notice ("ROUTE CHANGED: Velachery Main Road is flooded. New route to X:
             2.4 km (+900 m).") + sms_outbox for feature phones / people last heard by SMS (gateway: GET /api/sms/outbox?secret=,
             POST /api/sms/outbox/{id}/sent). Verified: blocking the busiest segment rerouted exactly its 10 households, segment unused after.
             GET /api/ops/route-network (edges with people count → teal map layer), GET /api/ops/route-changes (Roads tab "Rerouted
             households", Show new route). /api/citizens/me + offline-pack now include route + notice (for the Flutter app).
Zones        hazard_zones.blocks_routes (OFF by default; engine.ZoneBlock makes an impassable zone block routing like a road and name it in
             messages). POST /api/hazards/preview {area} → households/people whose route crosses it + open shelters inside (live in the
             form). PATCH /api/hazards/{id} accepts area + blocks_routes; PATCH /api/emergencies/{id} {zone}. Editor (MapTools + MapView):
             corners (drag corner, drag midpoint to insert, right-click delete), freehand (traced, Douglas-Peucker), along a line with width;
             "Reshape / block routes" from the zone inspector; declare-emergency now draws a polygon with the same editor. LOW cells transparent.
Facilities   facilities table (source osm|official|manual, kind, capacity + capacity_basis, designated). scripts/build_facilities.py
             (osmium tags-filter + export, cached data/facilities/*.geojsonseq): South India 125,594 + Odisha 2,689 (schools 58k, hospitals
             27.5k, colleges 12k, worship 13k ≥300 m², halls 6.5k, cyclone shelters only 20: Odisha's ~800 MCS are NOT in OSM).
             Capacity: building area × floors × 0.75 / 3.5 m² (cap 3,000); site outline 10 % built-up (cap 1,500); point = typical.
             No official all-India shelter registry with coordinates exists (OSDMA/district PDFs have no lat/lon; data.gov.in hospital
             directory needs an API key and was already imported into OSM in 2019) → official lists come in as CSV (Shelters → Directory →
             Import) or officials add/designate one by one. API: /api/facilities?bbox, /search, /stats, /in-zone, /activate
             (designated | ids | best N of kinds, skips HIGH/SEVERE zones), POST manual, PATCH designate/capacity. Shelters tab: Active |
             Plan from boundary | Directory. Map layer from zoom 11 (red hospitals, green official, teal cyclone shelters, grey candidates).
Tests        test_roadblock.py → 62 unit tests; smoke 49/49 (stored route, block-on-route reroute + notice, outbox, zone preview + switch,
             facility plan + activation).
Hover        Hover.jsx: hoverInfo(layer, props, data, mode) → card (kind, title, badges, bar, rows, hint) for shelters, facilities, tasks,
             people, road blocks, AI risk, hazards, sensors, route network, gauges (DOM markers), track points; pulsing ring on points.
             MapView mousemove is rAF-throttled; card flips at the right edge, moves up near the bottom. Inspect = all layers; Add shelter
             = only shelters + facilities: clicking a building fills the form "Open this building as a shelter" (POST /api/facilities/
             activate {ids}); clicking an existing shelter opens its card (no duplicate); hospitals are never offered as shelters.
Wind field   hydro.OUTER_GRID: 6° ring −30..60 N, 20..146 E (352 pts, Open-Meteo in 3 requests of 120, TTL 3 h) blended under the 3° India
             grid (WeatherOverlay makeBlend: fine grid wins inside, fades over one cell), so zoomed out the wind covers Africa→Japan.
             live_feeds._cached never blocks: stale/missing data refreshes in a background thread, best data at hand returned at once;
             _get retries 429/5xx/timeouts 3× (Open-Meteo returned 503 + read timeouts on 17 Oct 13:45 IST, which left the outer grid
             "unavailable"), and a failed feed waits 120 s before the next try. Snapshot (scripts/snapshot_live.py) now holds weather_outer.
             Live extremes (top-bar MAX WIND / RAIN, Live India tele-card) only over hydro.INDIA_WATCH (coarse India + seas polygon: drops
             Tibet/Nepal/Pakistan, keeps Bay of Bengal / Arabian Sea; cannot cut out Bangladesh/Sri Lanka), labelled "(model)".
Locked UI    Without the passcode the dashboard no longer polls the 5 PII endpoints (401 every 5 s) or opens the WebSocket.
```
Sprint 2.0 (17 Oct evening): performance pass + Wire v1 low-data protocol + wind rendering:
```
HTTP         app/http_cache.py ETagMiddleware (pure ASGI): every 200 JSON GET under /api/ gets a weak ETag (BLAKE2b of the body) +
             Cache-Control no-cache; matching If-None-Match → bodiless 304. GZipMiddleware (≥1 KB) outside it. CORS exposes ETag.
             Endpoints must be byte-stable between polls for this to work: /api/scenarios no longer carries the clock;
             live overview generated_at = newest feed time (LiveBar ticks its own clock).
Caches       services/memo.cached(key, ttl, build): reused while younger than ttl AND live.version() unchanged (live.publish bumps it
             on every write). Used for scenario metrics (120 s; /api/scenarios 416 → 10 ms), route network (30 s; coords rounded
             to 1e-5 → 343 KB → 31 KB gzipped, then 304), engine.assessments_now (3 s, keyed by clock minute: people map + KPIs share it).
             Facilities list drops empty fields.
Dashboard    api.getFresh: per-path ETag, cache 'no-store', a 304 returns the SAME object; useLiveData keeps the old data object if
             nothing changed. MapView SOURCES {id: [inputs(d), build(d)]}: a source is rebuilt + setData only when its inputs changed;
             HTML markers (storm eye, gauges, river tags) have their own effect (a hovered gauge is no longer torn down every 5 s).
             Measured: Michaung poll ~450 KB → mostly 304s; live page 58 API calls / 12 s = 43 KB incl. first load.
Wind         WeatherOverlay: typed-array sampler (no string keys; 43k-sample heat field 6.5 ms, 3,000 particles 1.1 ms/frame), 512-step
             colour LUT, HiDPI canvases (dpr ≤ 2), up to 3,000 particles with staggered lifetimes, trails binned by speed (faster =
             brighter/thicker) with a soft dark edge so they read on the light basemap, FADE .94, HEAT_ALPHA 120 (coastlines show),
             trails pause while the map moves and respawn on moveend; spot readout adds km/h. The Claude pane runs at ~1.5 fps in the
             background, so judge the animation on a real browser window.
Wire v1      core/wire.py (pure codec, docs/WIRE_PROTOCOL.md): uplink = version, flags (SOS/SAFE/AT_SHELTER/NOTE), seq, state_v,
             battery, n fixes as varint/zigzag deltas at 1e-5° from epoch 2020-01-01 (20 fixes = 132 B vs ~2.2 KB JSON). Transports:
             POST /api/citizens/up (raw bytes or base64url) and SMS "S2 <base64url>" (gateway routes it before sms.parse; split by
             uplink_sms so each text ≤160 chars stands alone). services/uplink.handle: seq de-dup (citizens.uplink_seq), privacy (fixes
             outside the emergency zone dropped, none stored without an emergency), SOS/SAFE/arrived flags, reply {a ack, n next fix s
             (wire.next_ping_s: RESCUE 120 / hazard or WATCH 300 / 900 / sheltered 1800, ×2 <30 % battery, ×3 <15 %), v, s state only
             if the phone's state_v is stale}. GET /api/citizens/sync = compact state (shelter, route as encoded polyline, notice, v =
             CRC32) — 596 B vs 2,413 B /me, then 304. Route changes for phones last heard by SMS also queue an "S2R" one-SMS update
             (shelter, distance, reason code, polyline simplified until it fits). test_wire.py (fixed vectors incl. Google's polyline
             example) → 75 unit tests. Verified end to end against Michaung (test citizen deleted afterwards).
             For the Flutter app: implement the same codec in Dart and check it against the vectors in docs/WIRE_PROTOCOL.md.
```
Sprint 1.8 (17 Oct), what was added:
```
Modes        core/scenarios.py presets: "live" (All-India, real time) + archive: michaung_2023 (full Phase-2 sim, only one with citizens),
             fengal_2024, kerala_2024 (Wayanad), assam_2024, dana_2024. Each archive = its own Emergency row (emergencies.scenario) with
             APPROXIMATE DEMO zones + DEMO shelter plan; weather_points / river_points have `region` = scenario id.
             services/scenario.py: POST /api/scenarios/select {id} (official key — it pauses the active emergency) only flips active flags +
             clock (per-scenario replay time remembered, live = real time); NOTHING is deleted. Measured ~75 ms. Michaung 202 people / 28 tasks
             identical after michaung→live→fengal→kerala→assam→dana→michaung. engine.person_statuses skips citizens of other emergencies
             (pinged elsewhere, or SOS/SAFE outside this emergency). GET /api/scenarios = presets + metrics computed from loaded data
             (peak wind, wettest day, peak river ×normal, citizens, shelters in bbox). POST /api/scenarios/{id}/deploy = add DEMO shelters + allocate.
             Data endpoints (/api/data/*) show only the current scenario's region; storm = preset storm; live mode → empty (use /api/live).
             Road-risk corridors (Chennai) rated only when the scenario's weather is ≤25 km away (Michaung, Fengal) or there is no grid (live).
Live feeds   services/live_feeds.py, GET /api/live/overview: Open-Meteo forecast (current wind kt/dir, gust, MSL pressure, temp, hourly rain →
             24 h) on a 3° India grid (132 pts, core/hydro.INDIA_GRID) + GloFAS (Open-Meteo Flood API) for 20 gauges (core/hydro.GAUGES;
             cells + thresholds in app/data/gauges.json from scripts/build_gauges.py: p50/p90/p98/p99.8 of 2023-24 daily flow = normal/
             warning/danger/extreme — DERIVED, not CWC marks). Severity NORMAL/WARNING/DANGER/EXTREME_DANGER, trend ±10 % over 2 days,
             forecast_7d + past_3d. Cache: memory + LIVE_CACHE_PATH (/tmp in the container), TTL 1 h (keeps far below Open-Meteo's
             10k/day, 5k/h free limits — build_gauges hit 429 once); fallback = committed app/data/live_snapshot.json (scripts/snapshot_live.py).
             Optional GOOGLE_FLOOD_API_KEY: floodStatus:searchLatestFloodStatusByArea (regionCode IN) + gauges:queryGaugeForecasts —
             written from the docs, NEVER RUN (no key). GloFAS gauges are labelled "GloFAS v4 via Open-Meteo", not Google.
Loaders      scripts/load_archive.py [--only id] [--offline]: IBTrACS (Fengal 87 pts peak 45 kt CS; Dana 39 pts 60 kt SCS), Open-Meteo archive
             (ECMWF IFS) grid per preset, GloFAS rivers (normal = median of 30 days before). Weather point names prefixed "<id>:".
Dashboard    ScenarioMenu (top right: LIVE INDIA MONITOR / SIMULATION badge, dropdown with live + 5 disasters and data-derived metric lines),
             RegionChips (All India, Chennai tactical, Kerala, Karnataka, Odisha coast, Assam), WeatherOverlay.jsx (2 canvases over MapLibre:
             bilinear heat field wind/rain 24 h/gust/pressure, fades at grid edge; ~2,000 wind particles; WeatherSwitcher pills + colour scale +
             hover spot readout; map is north-up only), gauge HTML markers (dots below zoom 6.5), Live India tab (gauge list + sparklines),
             gauge inspector with SVG 7-day chart + dashed thresholds, LiveBar (live bottom dock) vs ReplayDock (scenario chapters),
             ScenarioCard (archive metrics + Deploy shelters). Live-mode KPIs = gauge counts + max wind/rain; flood scenarios = peak gust etc.
Tests        test_live.py (gauge rules, presets geometry/times/unique names) → 57 unit tests; smoke 41/41 (+live overview, scenario round trip).
```
Sprint 1 / 1.5 state (still true):
```
backend/app/core/         pure-Python logic, 45 unit tests passing (python -m unittest discover -s tests, from backend/)
  allocator.py            groups never split, capacity respected, highest hazard first, rebalance keeps valid assignments (pass 1) before placing newcomers;
                          shelters inside a HIGH/SEVERE zone (hazard >= 0.4) are last resort only (reason "assigned (last resort: ...)"),
                          milder zones cost x(1+severity); a kept assignment whose shelter became unsafe is re-placed
  road_risk.py            explainable road flood risk for 14 real Chennai corridors (geometry from OSM via GraphHopper car routes):
                          hazard (rain_24h .55, intensity .15, river ratio x distance .30) x (0.4 + 0.6 x susceptibility:
                          low-lying .45, near water .35, flooded before .20); reasons list; buffer_line() -> 80 m-wide block polygon.
                          Elevations/water distances are approximate DEMO values
  stranded.py             per-person explainable score (SOS=100; hazard 45*severity; silence up to 30; seen-once +10; low battery +5; dwell-in-zone 10–25 from 2 h; outage halves silence), RESCUE ≥60, WATCH ≥30; leader clustering ≤300 m (single-linkage was rejected: it chained 100 people into 3 tasks)
  severity.py             area score 0..1: rain_24h (IMD bands) .45, hourly intensity .15, gust .15, river vs Nov-median normal .25 faded 3→8 km; LOW/MODERATE/HIGH/SEVERE at .2/.4/.6; reasons list
  reconciliation.py, sms.py, geo.py
backend/app/services/     engine.py (DB↔core glue; allocation serialized by a pg advisory lock), routing.py (GH 11.1 client; make_distance_fn pre-routes
                          every unit x nearest-5 safe + nearest-2 unsafe shelters with ThreadPoolExecutor(8), calc_points=false; allocator then reads the
                          table, so results stay deterministic), clock.py (replay clock), live.py (WebSocket), geom.py
backend/app/routers/      citizens.py (X-Citizen-Token auth), official.py (/api/..., incl. GET /api/route car|foot), gateway.py (SMS + sensors; every SMS
                          logged in sms_log), data.py (/api/data/*: storm, weather, rivers, severity, import; reads limited to replay-clock now)
  official auth           X-Official-Key (OFFICIAL_KEY in .env, default `suraksha2026`; empty = off) on every write, /api/data/import, POST /api/sensors/nodes,
                          and PII reads (ops/rescue-tasks, ops/people, ops/sos-callbacks, ops/feed); WebSocket /ws?key=. Public: map/hazard reads, citizen
                          app, SMS/sensor gateways (own secrets). All scripts send the header (env SURAKSHA_OFFICIAL_KEY overrides).
  sprint 1.5 endpoints    PATCH /api/hazards/{id} {severity,name}; POST /api/ops/sos-callbacks/{cid}/handled (citizens.sos_handled_at; hidden until a
                          newer HELP); POST /api/ops/demo/sms and /api/ops/demo/sensor (official key; reuse the real gateway paths with the server-side
                          secrets, sensor default = auto-created DEMO-SN1 on Velachery Main Rd); rescue-tasks + reconciliation now return `households`
  new endpoints           GET /api/roads/risk, POST /api/roads/risk/{id}/block, POST /api/roads/risk/block-high (road_blocks.ref = "risk:<id>",
                          source ai, status flooded, no duplicates), POST /api/hazards/apply-suggested-severity (writes live severity, source "model",
                          then rebalance + detect), GET /api/ops/feed (SMS log + sensor readings, newest first, <= clock now).
                          GET /api/shelters now has `hazard` and `needs` {assigned, checked_in} x {elderly, disabled, pregnant};
                          PATCH supplies = {food|water|medical|power: ok|low|out|unknown, notes} merged + updated_at (no rebalance)
backend/app/db.py         init_db + UPGRADES list (idempotent ALTERs for older DBs; no Alembic)
graphhopper/              Dockerfile + config.yml (GH 11.1, foot+car, CH+LM; `import.osm.ignored_highways: ""` is mandatory in 11)
scripts/smoke_test.py     end-to-end, 37 checks (needs a fresh DB): 37/37 on 15 Oct (auth, unsafe shelters, needs, supplies, feed, road risk, demo SMS/sensor, call-back handled, hazard PATCH)
scripts/route_demo.py     proves a route goes around a road blocked via POST /api/roads (foot + car)
scripts/load_michaung.py  stdlib-only loader, caches to data/raw/, --offline works; POSTs /api/data/import (replace-style)
scripts/seed_demo.py      re-runnable: sets clock 2023-12-03T12:00Z, declares emergency, 7 approx. hazard zones, 36 "DEMO" shelters (15,650 places)
scripts/simulate.py       early simulator (--people N, --seed): families, pings, allocate, walk to shelter (auto check-in), silent phones, SOS, safe, SMS HELP; leaves clock at 4 Dec 08:30 IST and runs the detector. 200 people ≈ 30 s
dashboard/                React 19 + MapLibre 6 (plain JS, Vite 8). `npm --prefix dashboard run dev` → http://localhost:5173 (proxies /api + /ws to :8000).
  Sprint 1.5 (15 Oct) "Light Neutral Slate" 5-zone command center, 100vw×100vh, no page scroll (grid: 56 px top bar / map | 420 px dock):
  TopBar.jsx    brand, emergency pill (pulsing dot, End / Declare → emergency tool), 5 KPI pills from /api/ops/reconciliation (TOTAL+households,
                SHELTER→Shelters tab, SAFE, RESCUE→Rescue tab, UNACC/WATCH; long names in tooltips), telemetry (worst level, wind kt, max 24 h rain,
                peak river ×normal; hidden ≤1440 px), Fit Chennai, Official access pill + passcode popover (pre-filled)
  MapTools.jsx  floating tool rail (Inspect, Mark road, Add shelter, Draw hazard, Test safe route) + tool panel; Esc = Inspect. Route test:
                click A, B → GET /api/route foot + car drawn (teal dashed / violet), distance + time; proved detour 3.7→7.8 km car when VEL-MAIN blocked
  Legend.jsx    collapsible layer card with live counts (severity grid OFF by default, river gauge labels toggle); open by default only if height ≥820
  ReplayDock.jsx bottom-centre timeline: REPLAY/LIVE, time, speeds, Real time, 5 Michaung chapter chips (current one highlighted)
  Inspector.jsx selected-item card at top of dock (shelter: occupancy bar, pincode, needs badges, supply editor, capacity, close/reopen;
                task: dispatch team / en route / mark rescued / false alarm; road; AI risk road; hazard: adjust severity slider; sensor: spike/reset)
  ops.jsx       tabs Rescue (filters All/SOS/Outage/Dispatched/Call-backs, call-back "Handled"), Shelters (search, filters, Rebalance all),
                Roads (14 corridors, Block all high-risk, active blocks + Clear), SMS & IoT (sensor cards, Simulate spike / Reset, Send demo SMS)
  panels.jsx    Hazards & Intel tab (zones + Apply suggested severity + Draw new hazard, area severity, cyclone, river gauges)
  ui.jsx        inline SVG stroke icons (no emoji), Section/Badge/Level/Bar, useAction; index.css = all tokens/colours (mirrored as `C` in api.js)
  Basemap: CARTO Positron was asked for, but its tiles now return an "API KEY REQUIRED" watermark (checked 15 Oct), so the default is Esri
  World Light Gray Canvas base + reference labels (no key, z≤16, labels drawn above area fills). `VITE_BASEMAP=osm` = grayscale OSM tiles.
  MapLibre 6 has only named exports; `optimizeDeps.exclude: ['maplibre-gl']` is required or its worker fails to load. Map does not start while the Claude browser pane is hidden (0 rAF) — not a bug.
docker-compose.yml        db (postgis 16-3.4) + api + graphhopper (volume ghcache; map from ./data/osm); all three `restart: unless-stopped` (db was missing it: after a Windows reboot api crash-looped on "failed to resolve host 'db'")
data/ (git-ignored)       osm/southern-zone.osm.pbf (Geofabrik, 6 Oct 2026) → osm/chennai.osm.pbf (bbox 79.90,12.65,80.40,13.40; 23 MB; osmium in a debian container); raw/ = IBTrACS + Open-Meteo + GloFAS caches
```
**Fresh demo setup:** `docker compose down -v && docker compose up -d --build`, then `python scripts/load_michaung.py --offline`, then `python scripts/seed_demo.py` (then `python scripts/simulate.py --people 200`, then `python scripts/load_archive.py --offline`). seed/simulate leave the center in Michaung mode; pick "Live India" in the dashboard (or POST /api/scenarios/select {"id":"live"}) before a demo that should open live. Smoke test pollutes the DB, so reset before seeding; to keep the GraphHopper graph, reset only the DB: `docker compose rm -sf api db && docker volume rm suraksha-setu_dbdata && docker compose up -d`.

Data facts (verified): Michaung has 49 track points; peak 55 kt, SCS, 986 hPa (IMD); closest ~74 km from Chennai on 4 Dec 06Z. ECMWF IFS archive (pinned `models=ecmwf_ifs`) gives 190–235 mm on 4 Dec IST. GloFAS cells: Adyar 13.025,80.225 (normal 30.8 → peak 694 on 5 Dec), Cooum 13.075,80.225 (20.8 → 589), Kosasthalaiyar 13.225,80.275 (47.9 → 2079 on 6 Dec). Pallikaranai has no GloFAS channel, so it uses the nearest channel cell 12.925,80.175 (inflow catchment, 11.8 → 160). River obs are stamped at day start (GloFAS is a forecast product, known in advance). City severity peaks ~4 Dec 12Z (17:30 IST).

Machine: Windows 11, Python 3.14 on host, 32 GB RAM. Docker Desktop 4.94 is installed **per-user** at `%LOCALAPPDATA%\Programs\DockerDesktop` and its `resources\bin` was not on PATH in the first session (prepend it, or restart the app); Docker Desktop does not auto-start — start it if the engine pipe is missing. Node 24.
Flutter 3.47.6 at `C:\flutter_windows_3.47.6-stable\flutter\bin` (on PATH), Android SDK at **`C:\andstu`** (ANDROID_HOME; platform 37, build-tools 36, cmdline-tools, NDK 28.2 auto-installed by Gradle), `GRADLE_USER_HOME=C:\gradle`, Java = Android Studio's `jbr`. `flutter doctor`: no issues.
**The `!` in the Windows username breaks Gradle** (tested: in a `!` path → "No build receipt resource found"; same app in `C:\dev\` builds an APK). So on 8 Oct the repo **moved to `C:\dev\suraksha-setu`** (user agreed; copied with robocopy, verified: same file count, git clean, stack + route demo + tests OK; Docker volumes keep their names because the folder name is unchanged). The old copy at `C:\Users\Yoooo!\Documents\suraksha-setu` is stale — the user deletes it. Never build Flutter from a path containing `!`. Test project `C:\dev\flutter_path_test` can be deleted.

Known gaps / to do:
- ~~Rescue task IDs churn~~ fixed 7 Oct: `stranded.match_tasks` keeps an open task's id while it still holds ≥ half its people (smoke check added, 26 checks).
- ~~Shelters inside hazard zones~~ done 15 Oct (allocator last-resort rule; SMS `SHELTER <pincode>` also prefers a safe shelter).
- ~~Apply suggested severity~~ done 15 Oct: button only, never automatic (officials stay in control). Note: early in the replay it LOWERS the seeded 0.7–0.9 zones (e.g. 4 Dec 08:30 → ~0.26–0.48), which weakens dwell scores; press it at/after the peak in the demo.
- ~~Allocation speed~~ parallelised 15 Oct. Measured, 700 households (~2,000 people, 3,500 routes): no blocks 10.3 s → 5.4 s; with 12 AI road blocks (GH flexible mode) 25.4 s → 8.3 s. 200-person demo allocation < 1 s. More workers than 8 did not help (GH CPU-bound).
- SMS HELP from feature phones has no location → `/api/ops/sos-callbacks`. ~~No auth~~ passcode gate done 15 Oct (demo-grade: one shared key, no users/roles; change OFFICIAL_KEY before any real use).
- Road-risk corridors: 3 DEMO shelters (Perungudi, Sholinganallur, Manali New Town) sat on the real road lines and moved ~350 m off-road in seed_demo.py, because a blocked corridor (±40 m) makes a shelter inside it unreachable. At 4 Dec 12Z, 12 of 14 corridors are HIGH/SEVERE; "block all" then leaves a few people unassigned (expected).
- Big inline Python heredocs sometimes fail in the Bash tool ("unexpected EOF while looking for matching `''"); write the script to the scratchpad or use Edit instead.
- Git identity `dynamo1c <gtanmay6u@gmail.com>` confirmed by the user as theirs.
- Detector (8 Oct): task reasons via `stranded.task_reasons` — "SOS pressed" always first (was hidden by most_common(4)), silence and dwell lines merged ("silent up to 14 h ×3"); confirmed SOS adds +25 priority so a lone SOS outranks a silent family. Told the user; they may want to change it.
- In the 200-person sim ~43% end up RESCUE, mostly people who stayed home inside flood zones (dwell signal, by design). Tune sim fates / dwell weights on simulator day so the demo queue is believable.
- 8 Oct evening, after the move: dashboard **visually verified** (map, layers, legend + layer switches, popups, selected-shelter panel, mark-road tool, rescue queue, reconciliation, call-backs, hazard tab, cyclone track). Fixed: map was 0 px tall (MapLibre CSS overrode ours → `main > .map`); preview tool kept launching Vite from the OLD folder → launch.json uses absolute `C:/dev/suraksha-setu/dashboard` (also copied into the old folder's .claude/launch.json).
- Replay clock is now persisted (`app_state` table, restored on startup) and changing it re-runs the detector; ops queries ignore pings/check-ins/SOS/safe after clock-now (rewind works).
- Dwell rule changed (user told): WATCH after 2 h in a hazard zone, RESCUE after ~4.5 h in a 90% zone (DWELL_THRESHOLD 2 h, CAP 6 h, 10 + up to 15 pts). Was RESCUE after ~1 h.
- ~~Still to build on the dashboard~~ all 5 done + verified in the browser pane 15 Oct: login, shelter supply edits + special-needs counts, hazard polygon drawing + apply suggested severity, road-risk layer/popup/panel, SMS & sensor feed. Fixed on the way: supply buttons used a stale state closure (now functional setState).
- Sprint 1.5 dashboard redesign verified 15 Oct at 1024/1366/1600/1920 px (no clipped top-bar text, no page scroll, legend and replay dock never overlap): tabs, shelter select, 2-point route (+ detour after block), chapter jump, Esc, demo SMS, sensor spike/reset. Map popups now only for citizens, grid cells and track points; everything else opens in the inspector.
- 17 Oct: Claude's browser pane throttles to ~2 fps when the window is in the background, so camera animations finish late; wait before reading map state.
- Live gauges on 17 Oct were all NORMAL (post-monsoon); Krishna at Vijayawada reads ~1 m³/s (GloFAS cell below the barrage) and shows "<0.1×". Real data, not a bug.
- Simulated citizens exist only for Michaung. Fengal/Kerala/Assam/Dana have zones, track, weather, rivers and a deployable DEMO shelter plan, but no people (simulate.py reuses phone numbers, so running it again per scenario would merge citizens across emergencies — needs its own numbering first).
- 17 Oct polish pass (verified 1024/1366/1600/1920, live + Michaung + Kerala): map opens on India with no fly-in (first mode camera jumps), live bar 2 rows, weather pills 1 row, mode badge names the disaster on laptops, archive KPIs short labels, counters never shrink (emergency name truncates, full name in tooltip), severity grid ON by default in non-Michaung archive replays (else the map looks empty), explanatory empty states (Rescue: no citizens outside Michaung; Shelters: deploy link; Roads: corridors are Chennai-only), flood zones fill 0.3, tighter gauge cards.
- Dashboard map canvas does not repaint while the browser pane is hidden, so screenshots of the map can be stale; verify map state with `window.__map` (dev) / queryRenderedFeatures instead.

## Schedule (deadline 24 Oct)
| Days | Work |
|---|---|
| 7 Oct | Order hardware. Backend verified ✅ (25/25). GraphHopper ✅, Michaung loader ✅, demo seed ✅ (Day-2 work finished a day early) |
| 8 Oct | ✅ rescue-task ids stable; ✅ Flutter + Android toolchain; ✅ dashboard v1 (all layers, map tools, shelter/road/hazard actions, rescue queue, reconciliation, SMS call-backs); ✅ early simulator; ✅ SOS-reason bug fixed |
| 9–11 Oct | Dashboard: visual check + polish, login, remaining features (see known gaps); start Flutter app early if dashboard is done |
| 12–15 Oct | (planned: Flutter app) — actually: 15 Oct Sprint 1 ✅ all backend + dashboard gaps closed (db restart, unsafe shelters, parallel routing, road-risk model + layer, apply severity, auth, supplies/needs, hazard drawing, SMS/sensor feed). **Flutter starts 16 Oct, ~4 days behind plan** |
| 16–17 Oct | (planned: wire allocator + detector into UI) — actually: 17 Oct Sprint 1.8 ✅ live All-India monitor + 5-disaster archive. **Flutter app still not started (17 Oct, 7 days to deadline)** |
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
