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
- Citizen app: **native Android, Kotlin + Jetpack Compose** (decided 17 Oct, replaces Flutter): ONE APK with citizen mode + SMS gateway mode,
  MapLibre Android SDK offline regions, Wire v1 codec ported to Kotlin (must match docs/WIRE_PROTOCOL.md vectors), local storage, SMS fallback.
  Why: the core features are Android system APIs (silent SMS send/receive, background location, foreground service, battery exemption);
  Flutter's SMS plugin is unmaintained and iOS cannot do app-driven SMS anyway (~95 % of Indian phones are Android); APK ~5-8 MB vs 15-20 MB
  (matters for download on a weak network and the "preload on phones" pitch). Cost accepted: no hot reload, no iPhone build.
- Data (free, no key, verified): Open-Meteo archive API `https://archive-api.open-meteo.com/v1/archive` (hourly precip, wind, gusts, pressure; Dec 2023 covered), Open-Meteo Flood API `/v1/flood` (GloFAS river_discharge, daily, 1984→), IBTrACS v4 (Michaung track), SRTM elevation, OSM.

## Current state of the code (20 Oct: live demo engine + director + group assign; see the 20 Oct notes at the end of Known gaps)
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
             households", Show new route). /api/citizens/me + offline-pack now include route + notice (for the citizen app).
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
             Kotlin port: android/.../wire/Wire.kt (see Sprint 2.1).
```
Sprint 2.1 (17 Oct night): **citizen app, native Android** at `android/` (Kotlin 2.4 + Compose, AGP 9.1, Gradle 9.3.1, compileSdk 37,
target 36, minSdk 26; package `org.surakshasetu.app`; the plugin combo + `android.builtInKotlin=false` is the one proven on this PC):
```
Build        From C:\dev\suraksha-setu\android ONLY (never a '!' path). Env: JAVA_HOME = Android Studio jbr, ANDROID_HOME=C:\andstu,
             GRADLE_USER_HOME=C:\gradle; local.properties (git-ignored) has sdk.dir=C\:\\andstu.
             `gradlew test` → 13 codec tests; `gradlew assembleDebug` → app/build/outputs/apk/debug/app-<abi>-debug.apk.
             ABI splits arm64-v8a / armeabi-v7a / x86_64 + universal; native libs compressed in the APK (useLegacyPackaging).
             Release (R8, debug-signed): arm64 6.1 MB, armeabi-v7a 5.6 MB, universal 19 MB (uncompressed .so: 14.6 / 11.2 MB) →
             the "5-8 MB" pitch holds per phone type. `gradlew assembleRelease` verified on the emulator (register, sync, uplink).
Wire.kt      Line-by-line port of core/wire.py. Python round() = half-even → Math.rint; Python ≥3.12 float sum() is Neumaier →
             Wire.pySum. WireTest reproduces the spec vector + Python-printed vectors byte for byte (20-fix SOS+note packet, shelter
             flag, Tamil note cut at 120 BYTES, 60-fix SMS split into 4 texts, three S2R texts, simplify point counts, polyline).
             If wire.py changes, regenerate the vectors with Python and paste them into WireTest.
Data         data/Repo.kt = everything the app knows/calls. Prefs (SharedPreferences), Api (HttpURLConnection, no OkHttp; gzip auto),
             UplinkQueue (file uplink_queue.json; pending fixes + flags, ONE frozen "inflight" packet so retries keep the same seq →
             server de-dups). flush(): POST /api/citizens/up raw bytes → on IOException/5xx SMS "S2 ..." to the gateway number via
             SmsManager (flags at once, plain fixes at most every 15 min, newest 60 fixes), lastSeq bumped by the number of texts →
             else keep queued. 4xx ≠401 drops the packet; 401 = token unknown (DB reset) → back to the Register screen.
             Reply: a → ack, n → next fix interval (prefs.nextPingS), s → new state. sync(): GET /api/citizens/sync with If-None-Match
             (verified 200 then 304). Fixes are stamped in SERVER time (GET /api/ops/clock anchor + elapsedRealtime × speed), so
             a phone works during the Michaung replay (clock in Dec 2023) and a wrong phone clock does not matter.
Tracking     tracking/TrackingService = foreground service type location, runs ONLY while state "tr" is true (started by
             App.onStateChanged / EmergencyScreen / SyncJob, stops when tr goes false). Loop: one fix (fused 10 s → GPS 25 s →
             network 10 s → last known) → queue → flush → sleep server's n (no fix: retry within 120 s); "Have you reached?"
             notification within 150 m of the shelter. tracking/SyncJob = JobScheduler every 15 min (sync + flush, starts tracking
             when an emergency appears; no WorkManager = smaller APK). Android 12+ may refuse a background FGS start: the readiness
             card asks for "location all the time" + battery-optimisation exemption beforehand.
SMS in       sms/SmsReceiver (RECEIVE_SMS, not the default SMS app): from the gateway number only; "S2R ..." → Repo.onRouteSms →
             route redrawn + amber notice + notification (SMS route wins until a newer synced route); other text → notification.
             Gateway role → gateway/GatewayMode.onSms (stub; plan for 20 Oct written in that file). Settings has the role switch.
Screens      ui/: SetupScreen (server URL, name, phone, PIN, family new/join/none, elderly/disabled/pregnant "for supplies only"),
             NormalScreen (status, alerts from /api/live/overview: non-normal gauges + weather at the nearest grid point to the
             phone's last known location — used on the phone only; one-tap 112/108/101/1070/1077 (ACTION_CALL if CALL_PHONE else
             dialer); family code + share/join; "Ready for an emergency? n/7" permission checklist; preparedness tips),
             EmergencyScreen (black OLED UI: I'M SAFE / NEED HELP + quick-reason chips, shelter + distance + walk time + streets,
             "I have reached", MapLibre route map, offline-map progress, "Hide map (save battery)", contact strip, reach dialog),
             SettingsScreen (server, gateway number, map style, role, register again). Emergency mode opens by itself when tr is true.
Map          map/RouteMap (MapLibre Android 13.7.1 in AndroidView, lifecycle forwarded; route casing + line, shelter green, me blue;
             3D building layers removed; if the style cannot load at all it falls back to a blank background so route + shelter
             still draw). map/OfflineMaps: when the state first shows an emergency, downloads a tile pyramid z10-15 around last fix +
             shelter + route (+3 km) from the style URL (default OpenFreeMap liberty, free, no key); a route leaving the area adds a
             region. Offline-pack (/api/citizens/offline-pack) saved to a file: all open shelters + sms_gateway number.
Verified     17 Oct on the emulator (AVD Medium_Phone_API_37.0, x86_64 APK, server http://10.0.2.2:8000, live mode with the active
             "Cyclone - Chennai" emergency id 3): register (family code made) → sync 200 then 304 → emergency mode + notification →
             fix stored (80.2209,12.9716, server time, battery) via Wire → after POST /api/ops/allocate the app showed shelter, 3.0 km
             / ~35 min, streets, route on the map, "Offline map ready" → NEED HELP stored sos_note "[app] Water rising." and n
             became 120 s (RESCUE) → S2R from the gateway number (adb emu sms send) redrew the route to shelter 2 with the notice →
             with Wi-Fi + data off, I'M SAFE went out as SMS "S2 AQIGmYjsvwVkAA" (content://sms/sent); posting that text through
             /api/ops/demo/sms acked seq 6 and set marked_safe_at → "I have reached" stored a checkin (method confirm).
             Test citizen 9999900001 + its group/pings/checkin/assignment deleted afterwards.
Not verified / known: the reach prompt by GPS (emulator fused provider kept returning the cached fix; the button path works);
             map polygons (buildings) render black on the emulator's GPU — check on a real phone; SMS on a real SIM; Doze can
             stretch the service's sleep on some phones; background FGS start on Android 14 without the battery exemption.
             The server has no sms_gateway number configured (SMS_GATEWAY_NUMBER empty) — set it in .env or type it in Settings.
```
Sprint 2.2 (17 Oct late night): **app rebuilt to docs/APP_PLAN.md, all P0** (the user called v2.1 "barebone, janky, map not working").
Screens/Map lines of Sprint 2.1 are replaced by this; data/tracking/SMS layers kept and extended. Not committed (user: "not yet").
```
Backend      citizens + age, gender, blood_group, medical_notes, address, relation, emergency_contact_name/phone, home_lat/lon,
             consent_at, added_by (db.UPGRADES ALTERs). POST /register accepts them (+ consent). New: GET /api/citizens/profile,
             GET /family (members, relation, age, masked phones; during an emergency a status each: help | shelter | safe |
             at_risk | ok | unknown — services/citizen_info.family_statuses), POST /family/members (keypad-phone member, 409 if
             the phone exists), DELETE /family/members/{id}, GET /outlook?lat&lon (~1.8 KB: weather now + 3 days from Open-Meteo
             per ~10 km cell, 30-min cache, falls back to the 3° grid; replay modes use the scenario's archive cells; area risk =
             core/severity.assess on that weather + nearest rivers; nearest 3 gauges; cyclone watch = scenario storm; alerts),
             GET /area?lat&lon&r_km (~3 KB: emergency zone, hazards, road blocks, shelters with free places, flooded sensors,
             verified reports; geometry as encoded polylines). Sync state gains "f" (family statuses). GET /sync?wait=N&v=<v>
             = long-poll: held until this phone's state differs from v (checks on every live.version() bump) or N s (≤55).
             Live grid adds humidity_pct + feels_c (Open-Meteo relative_humidity_2m / apparent_temperature; existing cache rows
             lack them until the next hourly refresh).
Wire REPORT  flag 16: u8 kind (1 flooded road, 2 landslide, 3 tree, 4 collapse, 5 fire, 6 live wire, 7 trapped, 8 other) + varint
             people, after the note; rides on the last SMS text. Stored in citizen_reports (location = packet's newest fix, else
             last ping). Officials: GET /api/ops/reports, POST /ops/reports/{id}/verify | dismiss | block ("Make road block": 60 m
             circle, source "report", ref report:<id>, cause from kind, rebalance → households rerouted). Reports also in /ops/feed.
S2E          "S2E " + b64(u8 v1, varint emergency id, u8 kind 0 other/1 cyclone/2 flood/3 landslide, ASCII name ≤40, non-ASCII → ?).
             POST /api/emergencies queues it in sms_outbox for citizens with consent_at whose home is inside the zone or unset
             (keypad phones get plain text). Simulated demo citizens have no consent_at → never texted. Answer has sms_queued.
             Vectors for REPORT + S2E in test_wire.py, WireTest.kt and docs/WIRE_PROTOCOL.md (backend 80 tests, Kotlin 15).
Dashboard    api.js source `reports` (private), REPORT_LABEL; MapView layer "reports" (orange new / violet verified / grey blocked),
             hover card, Inspector ReportBody (Make road block / Verify / Dismiss); tab "SMS & IoT" → "Reports & SMS" with a
             Citizen reports section on top. Verified in the browser: report listed, Make road block → road_blocks row → the
             two households whose routes crossed it got "ROUTE CHANGED: ... blocked by a landslide" and the phone showed it live.
App design   ui/theme/Theme.kt (Palette = dashboard tokens, light normal mode / dark OLED emergency mode, type scale, levelColor),
             ui/theme/Components.kt (AppCard, Eyebrow, Pill, ListRow, StatTile, EmptyState, Primary/SecondaryButton, HoldButton
             = hold 1.2 s to send, CallStrip, call()). material-icons-extended (R8 strips unused). No emoji.
Map          map/AppMap.kt: one MapLibre composable for both modes: OpenFreeMap positron (light) / dark, fill-extrusions removed,
             layers = emergency zone outline, hazard zones by severity, blocked/flooded/risky roads, route (casing + line), points
             (shelters, my shelter, hospitals, gauges, cyclone, reports, sensors, home, me) + labels, optional weather image
             (map/WeatherField.kt renders /api/live/overview's grid to a bitmap: wind / rain / humidity / temperature, bilinear,
             colour stops like the dashboard). Tap → card. MapFocus key moves the camera once (padding for strip + sheet).
             **Emulator GPU note:** AVD Medium_Phone_API_37.0 (gfxstream, hardware GPU) leaves big black patches on the map even
             with every fill layer removed; AVD Suraksha_SW (created 17 Oct, same image, run with -gpu swiftshader_indirect)
             renders both styles correctly. Judge the map there or on a real phone.
Screens      Onboarding.kt: welcome + privacy promise → About you (name, phone, age, PIN, gender, address, "I'm at home now"
             home pin, blood group, medical needs, emergency contact, connection settings) → permissions one at a time with the
             reason (location, notifications, SMS, calls, background location, battery exemption) → household (code card + add
             keypad member) → app. Normal mode (MainActivity.NormalMode): top bar + bottom nav Home · Map · Prepare · Family,
             Settings from the top bar, red "emergency declared → OPEN" strip when one is on. HomeScreen: greeting, emergency
             alert, risk card (level + score ring + top reason), weather now (temp, feels like, humidity, wind kt + direction,
             rain 24 h, gusts, pressure, 3 days), rivers near you (severity pill, 7-day sparkline, trend), cyclone watch,
             alerts, readiness % checklist. MapScreen: My area / Wind / Rain / Humidity / Temperature chips, legend, recentre.
             PrepareScreen: protocols cyclone/flood/landslide × before/during/after (NDMA-based), go-bag checklist (saved),
             family plan (meeting point, out-of-area contact), SMS commands card, first aid. FamilyScreen: code + share + join,
             members with status pills, add/remove keypad member. EmergencyScreen: red status strip (Online / SMS only /
             Offline, battery, last report, queued), dark map with route, notices (route change, S2E banner), bottom sheet:
             I'M SAFE / NEED HELP (what → how many → hold to send; note "[trapped] 3 people · ..."), shelter card (km, walk,
             free places, streets, I have reached, call), Report what you see (8 kinds), family strip, call strip.
Live switch  MainViewModel.startLive(): while the app is in the foreground one long-poll is always open (backoff 2→60 s offline);
             measured: allocation on the server → phone showed shelter + route within ~4 s; a road block → reroute banner live.
             SyncJob (JobScheduler, 15 min) stays the background path. SmsReceiver: S2E → Repo.onEmergencySms (state with v = 0
             so the next successful sync replaces it with the server's state; verified on the emulator, notification shown).
Verified     emulators, server 10.0.2.2:8000, live mode emergency "Cyclone - Chennai" (id 3): onboarding with all fields →
             citizens row has age/gender/home/consent; keypad member added (smartphone false, same group); second phone joined
             by code → family list with statuses ("Needs help" after SOS); NEED HELP → sos_note "[app] [trapped] 3 people";
             Report → citizen_reports row (flooded_road at the fix); outlook/area screens; weather layers; S2E switch.
             Release APK arm64 6.4 MB, armeabi-v7a 5.8 MB (< 8 MB target). All test citizens/reports/blocks deleted afterwards;
             the user's own test registration "daw" (9999900003) was kept and its route restored.
Not verified scripts/smoke_test.py (needs a fresh DB; not run); SMS on a real SIM; a real phone's GPU; S2E with data really off
             (emulator SMS injection only); "Have you reached?" by GPS (button path works);
             APP_PLAN P1 items (wind particles on the app map, live GDACS cyclones, Test my phone drill, torch/whistle, Tamil/Hindi).
```
Sprint 2.3 (17 Oct night): **design fix round** (5 problems from the P0 screenshots, user-approved). Not committed.
```
Colour rules ui/theme/Theme.kt MapColors (named constants, used by map, icons, legend): RED = danger only (hazard zones,
             blocked roads, SOS, the emergency); AMBER = warnings (flooded / risky roads, rivers at warning, reports); GREEN =
             safety (shelters, I'm safe); BLUE = you + your route (+ the hospital cross, small, on white); TEAL = river gauges
             (ring = their severity). Normal map has no red unless a hazard zone or blocked road exists.
Map icons    map/MapIcons.kt draws icons at runtime from res/drawable/map_*.xml glyphs (house, cross, drop, warning,
             flood, landslide, tree, block) and style.addImage()s them with an "ss-" prefix (the basemap sprite already
             has "shelter"/"hospital" icons that would win). Sizes: shelter 22 dp, my shelter 30 dp with a blue ring,
             hospital 16 dp (layer minzoom 12), gauge 18, report / road-block icons 20; dark map uses lighter halos.
             Road blocks get an icon at their middle by cause. Legend = one row per layer with the same icon + count.
Emergency    Map first. Custom 3-stop sheet (BoxWithConstraints + NestedScrollConnection; Material3 BottomSheetScaffold has only
             two anchors): PEEK 34 % (I'M SAFE / NEED HELP + one-line "3.0 km · ~35 min · shelter"), HALF 48 % (default,
             + shelter card), FULL (report, family, calls). Drag the handle or the content; flings snap to a stop. The camera
             fits route + me + shelter with bottom padding = sheet height and re-fits (animated) when the stop changes.
             Compact strip (56 dp): EMERGENCY · name / link state coloured (Online green, SMS only amber, Offline grey),
             battery, last report, "n queued", red "Help sent" chip until I'm safe. Buttons right, above the sheet: recenter
             on me, show whole route. A reroute (new route + notice): sheet to HALF, amber notice at the top of the sheet,
             old route dashed + faded for 10 s; area layers refetched so the new block shows.
Home         One emergency surface in normal mode (every tab): the red banner under the top bar, whole banner opens emergency
             mode. While an emergency is on, the risk card becomes "Official emergency" (red, Open emergency mode button)
             and the model reading drops to one line "Weather model right now: Low (15)". Top-bar refresh shows a spinner;
             "updated n min ago" ticks every 30 s.
Messages     One-off results = MainViewModel.events (SharedFlow) → EventSnackbars(vm, host) per screen: 4 s, errors 6 s +
             Retry. No inline result cards any more. State stays UI (link, queued, reroute notice, help-sent chip).
Chips        Map layer chips Area · Wind · Rain · Humidity · Temp with icons, LazyRow, fade on the right; at 360 dp four fit
             and the fade shows the fifth. A weather layer shows its colour scale under the chips (min, max, unit, value here).
Fixes found  long-poll was only started in onStart, so a phone that had just registered never got live updates until the
             app was reopened (now also started when `registered` turns true). New UI strings in res/values/strings.xml.
Verified     Suraksha_SW (swiftshader) at 1080x2400 and at 720x1600 / 320 dpi (= 360 dp): Home emergency, Map normal +
             rain layer, Emergency opening view (52 % map, route + me + shelter visible), reroute after a test road block,
             peek / full stops, report → snackbar auto-dismissed. Kotlin 15 / backend 80 tests, release arm64 6.4 MB.
             Test citizen + block + report deleted; "daw" (9999900003) kept and its route restored.
Leftovers    18 Oct: data/Models.shelterName() drops the demo "DEMO " prefix where shelter names are parsed (sync state, area,
             offline pack, family statuses), so no screen, label, tap card or local notice shows it (server-written route
             notices untouched). Map legend collapsible: a "Legend" pill with the icons by default, tap to expand (rows with
             count 0 hidden), tap again or tap the map to close, remembered in prefs.legendOpen; kept clear of recenter; no
             legend in emergency mode. Shelter labels: shortLabel() cuts at a word boundary at 36 chars + "…", text-max-width
             12 em (2 lines); emergency mode labels only my shelter, normal mode labels other shelters from zoom 14.
Shelter kinds 18 Oct (docs/SHELTER_WORKFLOW.md, app side): Shelter / AreaShelter / PackShelter parse "k" kind (official |
             building | camp) and "st" status (open | standby; missing = official / open). Models.shelterIcon(): official open
             = green house, standby = white disc + green ring, building opened on the day = house with a thin inner ring,
             relief camp = tent (res/drawable/map_tent.xml); "mine" variants keep the blue ring. Emergency shelter card has
             the kind line + "Temporary camp: facilities may be basic." Home (no emergency) "Your nearest official shelter"
             (Models.nearestOfficial, ≤10 km from the home pin, else the phone) + Show on map (Map centres on it, opens its
             card); Map legend rows Official shelter / Official shelter, open / Opened building / Relief camp (0 hidden).
             ModelsTest (4 JVM tests, testImplementation org.json:json for real parsing) → Kotlin 19 tests.
             Verified on Suraksha_SW 1080 + 360 dp: emergency 9 "Cyclone - qeq" with a test citizen assigned to camp "qeq";
             the no-emergency Home/Map views through a local test proxy (scratchpad, rewrites /sync and /area to the
             no-emergency shape) because emergency 9 must stay on. Known gap (server): during an emergency /area returns
             only open in-scope shelters for EVERY point, so a phone outside the boundary sees no official shelters at all.
             Emulator GPS: `adb emu geo fix` no longer moved the fix; use `adb shell appops set com.android.shell
             android:mock_location allow` + `cmd location providers add-test-provider gps|fused|network` +
             `set-test-provider-enabled <p> true` + `set-test-provider-location <p> --location <lat>,<lon>`.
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
**Fresh demo setup:** `docker compose down -v && docker compose up -d --build`, then `python scripts/load_michaung.py --offline`, then `python scripts/seed_demo.py` (then `python scripts/simulate.py --people 200`, then `python scripts/load_archive.py --offline`). seed/simulate leave the center in Michaung mode; pick "Live India" in the dashboard (or POST /api/scenarios/select {"id":"live"}) before a demo that should open live. **Citizen app on a phone:** in `android/` run `gradlew assembleDebug` (env as in Sprint 2.1), then `adb install -r -g app/build/outputs/apk/debug/app-arm64-v8a-debug.apk` (or copy the APK over). Phone and laptop on the same Wi-Fi; allow inbound TCP 8000 in the Windows firewall; on the Register screen set `http://<laptop LAN IP>:8000` (`ipconfig`); Settings → SMS gateway number = the second phone. Emulator: `emulator -avd Medium_Phone_API_37.0`, server `http://10.0.2.2:8000`, GPS via `adb emu geo fix <lon> <lat>` (repeat it while the app asks), SMS in via `adb emu sms send <from> "<text>"`. The app follows whatever emergency is active: a person gets a shelter only after an allocation (Rebalance / POST /api/ops/allocate) with a fix inside the zone. Smoke test pollutes the DB, so reset before seeding; to keep the GraphHopper graph, reset only the DB: `docker compose rm -sf api db && docker volume rm suraksha-setu_dbdata && docker compose up -d`.

Data facts (verified): Michaung has 49 track points; peak 55 kt, SCS, 986 hPa (IMD); closest ~74 km from Chennai on 4 Dec 06Z. ECMWF IFS archive (pinned `models=ecmwf_ifs`) gives 190–235 mm on 4 Dec IST. GloFAS cells: Adyar 13.025,80.225 (normal 30.8 → peak 694 on 5 Dec), Cooum 13.075,80.225 (20.8 → 589), Kosasthalaiyar 13.225,80.275 (47.9 → 2079 on 6 Dec). Pallikaranai has no GloFAS channel, so it uses the nearest channel cell 12.925,80.175 (inflow catchment, 11.8 → 160). River obs are stamped at day start (GloFAS is a forecast product, known in advance). City severity peaks ~4 Dec 12Z (17:30 IST).

Machine: Windows 11, Python 3.14 on host, 32 GB RAM. Docker Desktop 4.94 is installed **per-user** at `%LOCALAPPDATA%\Programs\DockerDesktop` and its `resources\bin` was not on PATH in the first session (prepend it, or restart the app); Docker Desktop does not auto-start — start it if the engine pipe is missing. Node 24.
Flutter 3.47.6 at `C:\flutter_windows_3.47.6-stable\flutter\bin` (on PATH), Android SDK at **`C:\andstu`** (ANDROID_HOME; platform 37, build-tools 36, cmdline-tools, NDK 28.2 auto-installed by Gradle), `GRADLE_USER_HOME=C:\gradle`, Java = Android Studio's `jbr`. `flutter doctor`: no issues.
**The `!` in the Windows username breaks Gradle** (tested: in a `!` path → "No build receipt resource found"; same app in `C:\dev\` builds an APK). So on 8 Oct the repo **moved to `C:\dev\suraksha-setu`** (user agreed; copied with robocopy, verified: same file count, git clean, stack + route demo + tests OK; Docker volumes keep their names because the folder name is unchanged). The old copy at `C:\Users\Yoooo!\Documents\suraksha-setu` is stale — the user deletes it. Never build Android/Gradle projects (Kotlin app) from a path containing `!`. Test project `C:\dev\flutter_path_test` can be deleted.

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
- 18 Oct fixes: (1) Declare emergency returned 500 for every zone: queue_emergency_sms read the new zone while it was still the
  WKT string → services/geom.to_shape now accepts our "SRID=4326;..." strings and EVERY module imports to_shape from
  services.geom (reroute's S2R outbox had the same latent crash on a freshly set route). (2) The Claude browser pane answers
  window.confirm with false instantly, so End / Close shelter / Delete zone / Block all / Apply severity did nothing →
  ui.ConfirmButton (tap, label becomes the question for 4 s, tap again); no window.confirm/alert left. (3) Ending an
  emergency marks its unsent S2E / "EMERGENCY:" outbox rows "expired" (answer has sms_expired), so the gateway never sends
  an alert for an emergency that is over. Verified with a full Bangalore API run (declare → plan 8 shelters → fix → allocate
  716 m → SOS → task → report → Make road block → reroute +250 m with notice → area layers → end → tr false), test data deleted.
  Real phone (Galaxy M56, Android 16) works over `adb reverse tcp:8000 tcp:8000` with server http://127.0.0.1:8000; over
  Wi-Fi the Windows firewall (network profile Public) blocks 8000 until the user adds an inbound rule.
- 18 Oct **shelter workflow** (docs/SHELTER_WORKFLOW.md, user's design): scope = active emergency boundary + 3 km
  (services/scope.py: within(col, em) SQL, shelter_ids, zone_shape) for allocation (engine.run_allocation), /api/shelters
  (`in_scope`), /api/roads, road-risk corridors (data.road_risks), the phone's /area + offline pack. shelters.kind official |
  building | camp, status open | standby | closed, emergency_id (building/camp). New: DELETE /api/shelters/{id} (undo; refused
  for official or after a check-in), POST /api/shelters/open-official, GET /api/ops/shelter-plan (official list + coverage),
  POST /api/shelters defaults kind camp; facilities/activate sets kind (designated → official) and returns shelter_ids.
  Ending a LIVE emergency: official → standby, building/camp → closed; selecting an archive scenario re-opens its official
  shelters (protects the Michaung demo). scripts/seed_fixed_shelters.py → 25 Bangalore official shelters in standby (named
  schools/colleges/halls, 5×5 grid, generic names / hospital wings filtered out). Dashboard: Add shelter = one click (grey
  building → opened, green-ringed standby official → opened, empty spot → relief-camp form pre-filled "Relief camp (hh:mm)",
  200), each with Undo; hospitals hidden in that mode and drawn as white dots with a blue ring elsewhere; standby shelters =
  white disc + green ring, camps = dark ring; Shelters tab "This emergency (n)" + "Plan shelters" (1 · official list with
  switches, Open all, coverage; 2 · directory buildings); declaring a live emergency jumps to Plan shelters. Verified in the
  browser on the user's "Cyclone - qeq" (Bangalore): plan lists 3 standby officials, one-click opened St. John's High School
  (kind building) and Undo deleted it, empty spot → camp added and undone; 0 server tracebacks. Found + fixed on the way: the
  facilities layer failed to load (zoom expression nested in match). Android part handed to the app session.
- 18 Oct **declare = one task, shelters first** (docs/EMERGENCY_WORKFLOW.md, user's design). Declare wizard (MapTools
  DeclareForm): 1 Area (draw + name/kind) → 2 Shelters (POST /api/ops/shelter-plan/preview {zone}: official shelters in
  scope, all ON; directory buildings, `suggested` = good_name(); registered home pins; map layer `plan-pts` on the draft
  source, click = switch / add, empty spot = relief camp; nothing saved) → 3 Review + ConfirmButton. POST /api/emergencies
  takes `shelters: {official, facilities, camps}`, opens them in the same transaction and runs allocation BEFORE publishing,
  so phones' first emergency state has shelter + route. engine.run_allocation uses the consented HOME PIN for people with
  no fix yet (a real fix of any household member wins). services/jobs.rebalance_soon (2 s debounce): a phone's first fix
  from a household with no assignment re-runs allocation (verified: placed in 2 s). allocator pass 1b: a kept household
  moves when a shelter >= 40 % AND >= 500 m closer has room after everyone kept (MOVE_SAVING/MOVE_MIN_M; 3 new tests →
  backend 83); notice "SHELTER CHANGED: A closer shelter has opened ...". reroute.refresh re-plans quietly when the
  route's start is > 400 m from the household (home-pin route, then the first fix elsewhere). Sync state `e.z`/`e.m` =
  boundary + margin; the APP decides inside/outside (Repo.inArea/insideOrNear): outside = amber banner "outside its
  area", softer notification, TrackingService keeps fixes on the phone and checks every 15 min. Map: closed shelters never
  drawn; no emergency = only official shelters; "Close shelter" (official → standby) / "Open shelter"; Shelters tab
  "Re-run allocation" only during an emergency. Weather: dashboard field + trails fade out zoom 7 → 9 (wxStrength);
  app WeatherField rows in Mercator, India mask from points' `india` flag, 360 px, rendered off the main thread, raster
  under the basemap labels, opacity 0.75 → 0 by zoom 9.5. E2E (scratchpad e2e_declare.py, Mysuru test zone) 7/7, test
  data deleted. Not verified: the review step visually (pane not on screen), the amber banner on the real phone.
- 18 Oct evening: (1) **hazard presence + zone sweeps**: table hazard_presence (citizen, zone, severity, entered_at,
  last_seen_at, left_at) kept by every detector run (engine._tag_presence); stranded.zone_sweeps → one rescue task
  kind "zone" per HIGH/SEVERE zone with people still inside (not sheltered / safe): priority = severity x people x 10
  + 25 per SOS, teams = ceil(people / 25); rescue_tasks.kind/hazard_zone_id/teams; Rescue tab "Zone sweeps" filter;
  /api/hazards has people_inside (hover + inspector). Hazard add/delete re-runs the detector. ZoneBlock names a short
  zone label as "The flood danger zone f" (was "f is flooded"). (2) **Reroute log**: one card per household (newest
  change, older ones fold out), search by name / mobile / family code, kind chips, 25 shown + "show more";
  /ops/route-changes has all_phones + family_code, no N+1 query, dashboard asks for 500. (3) **SMS gateway mode**
  (gateway/GatewayMode.kt + GatewayService.kt specialUse FGS + ui/GatewayScreen.kt; role "gateway" from the Welcome
  screen link or Settings, needs no registration): inbound SMS → file queue → POST /api/sms/inbound, reply sent back;
  outbox poll every 4 s (woken at once by an incoming SMS), each text waits for the network's sent result, then
  /sent or /failed. Server: SMS_SEND_ALLOW allow-list (in .env: 6363153476 only; empty = consented app users or
  numbers that texted first), outbox texts older than SMS_MAX_AGE_MIN (30) → expired, not allowed → blocked;
  GET /api/ops/gateway-status (Reports & SMS tab line); joined "S2 " packets split on both sides. Backend 85 tests.
  Not verified: real SMS between the two phones (needs the gateway phone's number in the citizen app / SMS_GATEWAY_NUMBER).
- 19 Oct: hardware (LoRa / sensor) DROPPED by the user; SMS stays on existing networks via the 2-phone plan (bulk-SMS
  providers like 2Factor/MSG91 need DLT: entity docs + sender ID + templates, 30-char variables, days to approve → pitch
  as the production path only). Added: **S2A receipt** ("S2A " + b64(u8 v1, varint seq, u8 flags); vectors S2A AQYC /
  S2A AawCGQ in test_wire.py + WireTest.kt + WIRE_PROTOCOL.md): /api/sms/inbound answers `replies` [receipt for a
  SOS/SAFE/arrived/report packet, also for a resent duplicate, then S2R if the state changed]. App: a flagged SMS packet
  waits in UplinkQueue.awaiting; S2A clears it (strip "SMS only · delivered"); none within 4 min → resent with the same
  seq to the NEXT gateway number (Settings accepts "num1, num2"; prefs.gatewayIndex). Outbox claims for several gateway
  phones: GET /api/sms/outbox?gw=<id> marks rows "sending" (SELECT ... FOR UPDATE SKIP LOCKED), released after 120 s
  without sent/failed; gateway-status shows gateways_online. Backend 86 tests, Kotlin 20.
- 19 Oct **real 2-phone SMS test PASSED** (Samsung M56 6363153476 = citizen, Moto Edge 70 9845244878 = gateway, both on
  USB adb reverse; the citizen's tunnel removed to simulate no data): location S2 → gateway → server → S2R back; NEED
  HELP by SMS stored sos_note "[sms] [water rising] 1 person" + S2A receipt → strip "SMS only · delivered"; a resend
  arrived ~4 min late out of order → de-duplicated by seq, receipt again. Bugs found + fixed: SmsSender was fire-and-
  forget (Samsung SIM slot 1 = default SMS SIM, refused by the operator with error 17 → silently lost) → now waits for
  every part's sent result, shows "SMS failed: ...", keeps the packet queued, and tries the SIM matching the registered
  number first, then the default SMS SIM, then any other (READ_PHONE_STATE + READ_PHONE_NUMBERS); the gateway uses the
  same sender. The same S2R went back after every text → sent again only if changed or after 1 h. .env:
  SMS_GATEWAY_NUMBER=9845244878, SMS_SEND_ALLOW=6363153476. The Moto also has an unused citizen registration #222
  "Tanmay ju" from before it was switched to gateway.
- 19 Oct downlink test PASSED: road block 14 (flooded, on the household's route) → reroute g:58 to shelter 116 Ananda
  Bhavan 530 m → sms_outbox plain text + S2R (household last heard by SMS) → Moto claimed + sent 11:26:45 → Samsung
  saved sms_route (sid 116, 530 m, "road flooded"). Note: a person marked SAFE is left out of allocation/rerouting by
  design (the first try did nothing because of that). Fixed: S2R for a shelter not in the saved offline list showed
  "Shelter #116" / the OLD shelter's name in the notification → name taken from the gateway's plain-text notice
  (prefs.smsShelterName); the offline pack is refetched whenever the synced shelter changes. Test road block 14 is
  still active on emergency 13.
- 19 Oct evening **rescue workflow tested on real phones** (docs/RESCUE_WORKFLOW.md, RESCUE_CONTRACT.md). Backend c68f656 +
  dashboard 5d69c2a (Rescue.jsx: lifecycle, teams, threads, timeline) + citizen app (data/Rescue.kt: sync "t", S2T/S2M overlay,
  pending messages; ui/RescuePanel.kt: rescue card with progress, YES/NO + reason dialog, cancel within 2 min, thread with quick
  replies; UplinkQueue REPLY/MSG fields + several SMS packets awaiting receipts; notifications per status/question/message;
  testCitizen RescueTest → Kotlin citizen 30 tests). Rescue team app = flavor `rescue` on branch claude/rescue-app-5b0784
  (worktree .claude/worktrees/rescue-app-5b0784; build `gradlew assembleRescueDebug` there, NOT merged into main yet).
  Real-phone run: Moto = gateway + rescue app (team Alpha, code from POST /api/teams), Samsung = citizen. Data path: assign →
  on the way → on scene → nobody found → citizen "can't see team: trapped inside" → team alert, dismiss locked → rescued →
  citizen YES → closed, team available, citizen marked safe. SMS path (Samsung tunnel removed): HELP by SMS + S2A → task in
  ~2 s → S2T assigned → citizen MSG by SMS + receipt → team reply as S2M → S2T "have you been rescued?" → YES by SMS → closed
  + S2T closed back. Fixed on the way: API container is built, not mounted (`docker compose up -d --build api` after backend
  edits); sessions have autoflush=False so team status counted stale tasks; SOS waited behind an older plain-fix packet;
  one awaiting slot overwrote receipts; SMS route banner never cleared on 304; old route notices now shrink after 30 min.
  rescue_e2e.py (scratchpad) still 34/34. Task #45 (the user's own SOS) was used for the live test and is closed.
- 20 Oct **command center operations** (docs/OPERATIONS.md, user-approved Phase 1; skipped: QR setup codes, shelter fill
  forecast). (1) Long-poll bug: the auth dependency's read kept a pooled DB connection for the whole 55 s wait, so 25
  waiting phones froze the API (27 s, 500s) -> current_citizen / team_member db.commit() after the lookup, pool 20+30;
  200 waiting phones = 0.05 s. Sync state: emergency boundary line cached per boundary; a waiting phone recomputes at
  most every 2 s. (2) core/dispatch.py + services/dispatch.py: /api/ops/rescue-tasks/{id}/suggest, /api/ops/dispatch-plan
  (+ /apply), /api/ops/rescue-stats; task list has waited_min, since_update_min, age_boost (+1 per 2 min, max 40);
  teams.base_lat/lon, kinds + medical | supply. Dashboard Dispatch.jsx (SuggestBox in the task inspector, PlanCard,
  WaitChip, RescueStats, beep on red). (3) services/privacy.py: emergencies.purge_at = real time + 30 days when a
  DECLARED emergency ends (archive replays never purged), hourly loop in main.py, location_stats keeps anonymous 1 km
  hourly counts; /api/ops/privacy (+ /{id}/purge), /api/citizens/my-data, DELETE /api/citizens/me; Privacy.jsx in
  Reports & SMS. (4) core/evacuation.py + services/evacuation.py + routers/evacuation.py: outlook per hazard zone from
  the next 24 h, orders (evac_orders / evac_notices), leave-by, vulnerable households wave 1 + 1 h, wave 2 by the
  detector loop tick, progress, follow-up check tasks kind "evac" (detector leaves their people alone; SOS lifts the
  task); sync state "ev"; dashboard Evacuation tab. (5) core/shelter_ops.py + services/shelter_ops.py +
  routers/shelter_ops.py: citizen_skills, citizens.volunteer/languages, role_assignments, checkouts (engine.checked_in
  honours them), shelter_requests, shelters.desk_code; sync "in" / "sr"; /desk page (Desk.jsx, X-Shelter-Code),
  StaffingBox in the shelter inspector, ShelterOpsCard; scripts/seed_skills.py gives the Michaung sims skills (re-run
  after tests that clean skills). (6) core/sms_cost.py + services/broadcast.py: broadcasts / broadcast_recipients,
  sms_outbox.priority (rescue 0 before broadcast -10) + broadcast_id + error; sync "bc"; Broadcast.jsx. (7) Gateway
  health (bat/chg/sig/op query params from GatewayMode.health(), hourly sent/failed, hints). (8) /report (Report.jsx,
  services/sitrep.py, CSV). (9) Detector: SOS bursts with no hazard zone flagged, never dropped. (10) Citizen app:
  data/Orders.kt, ui/OrdersPanel.kt (EvacBanner, BroadcastBanner, AtShelterCard, SkillsPicker), skills at onboarding
  and in Settings, What is stored / Delete my data. Verified: unit tests (backend 127, citizen 32, rescue 54), E2E
  scripts in the scratchpad (rescue 34 needs emergency 13 active + live mode, shelter 20, privacy 11, evac 10), the
  dashboard in the browser pane (plan, suggestions, Evacuation tab, privacy panel, broadcast preview, /desk at 375 px,
  /report), the citizen app on the Suraksha_SW emulator pointed at Sim 0097 (EVACUATE banner, broadcast, at-shelter
  card, job accepted). Phones were unplugged (they now use http://192.168.1.2:8000 over Wi-Fi), so the new citizen APK
  is NOT installed on the Samsung yet. Vite dev server listens on the LAN (host: true) for the /desk page on phones.
- 20 Oct **live Michaung demo** (docs/DEMO_SCRIPT.md = the shot list; user's story: warning → boundary → fixed shelters →
  citizens/routes/risky roads → hours pass → hazard zones → clustered + individual SOS → split-screen NEED HELP → rescue
  on phone + dashboard → shelter management → Wire v1). services/demo.py (reset: 500 sim people / 146 households at
  home, 36 official shelters standby, clock 3 Dec 08:00 IST, no emergency; start_reporting: only households inside the
  boundary + 3 km report, fates, walking along their routes, SOS waves, Pallikaranai outage; tick: simulated teams move
  on the replay clock, one task at a time), core/boundary.py + services/warning.py (recommended boundary: IDW of the
  36 h outlook, cells >= HIGH intersected with populated land), routers/demo.py (/api/ops/warning public,
  /api/demo/* official). citizens.sim / teams.sim: sims are never texted. Dashboard: Warning.jsx (red alert card,
  "Review boundary & declare" loads the ring as editable corners; plan step pre-ticks every official shelter),
  Director.jsx (key D: reset, phones report, +15 min/+1/+2/+6 h, zones, SOS wave, teams, real team code, real
  phones' status), GroupAssign.jsx (tick tasks in the Rescue tab or map tool "Select SOS area" circle →
  /api/ops/rescue-tasks/group-suggest | group-assign: one team for all, or two split by distance; a circle takes
  only tasks still open), dock = resizable (drag edge, 460 px .. 50 % window, localStorage, map.resize), a selected
  item takes the whole dock ("Back to <tab>"), container queries lay cards in a grid and split shelter / task
  inspectors into main + side columns. Apps: Settings → Demo location (data/DemoPlace.kt, both flavors: fixes moved
  to Velachery / Pallikaranai / Guindy keeping real movement from the first fix); every /api/ answer carries
  X-Clock "<ms>;<speed>" (ClockHeaderMiddleware) and both apps re-anchor server time from it (a director time jump
  was otherwise wrong for up to 10 min). Phone wording: a detector task the phone never asked for = "Rescue check:
  a rescue team will check on you" / zone sweep = "Area sweep" (sync "t" has "k"; the person's own task wins over a
  sweep). Dispatch ignores team fixes stamped after the replay clock (old app / real date) and uses the base;
  demo reset puts real teams at Guindy and clears their old fixes. Rehearsal (emulator victim "Demo Victim" 9999900077
  with fake GPS in Bangalore + Demo location Velachery, dashboard in the pane): reset → card → declare with 21
  official shelters → victim placed 2.5 km from Velachery North school within seconds of its first fix → reporting →
  +1/+2 h (93 sheltered) → zones → +6 h (21 tasks) → NEED HELP (water rising, 3 people) on the server in ~2 s →
  circle 1.5 km = 10 tasks / 51 people split Alpha 5 + NDRF Boat 1 5 → bot en route → victim phone "NDRF Boat 1 is
  on the way · 1.2 km away". Not verified: the real 3-phone run (phones on Wi-Fi need the new APKs over USB: the Moto
  rescue app still reports from Bangalore in real 2026 time), SMS in this flow (tested 19 Oct), the dashboard at a
  real 1920 px screen (pane is ~860 px).
- 20 Oct night **stress test + SMS timeline** (docs/TESTING.md has the numbers). scripts/stress_test.py (resets the demo,
  N load phones 97000xxxxx, long-polls, Wire packets, dashboards, SMS, official actions; server-side times from
  GET /api/ops/perf = http_cache.TimingMiddleware; pauses real SMS while running). Fixes: live.MINOR events (pings,
  sms, team_pos) bump no version; live.phone_version + live.woken(cid) for long-polls, decided by services/wake.py
  (city-wide vs household / task people / team people; allocation passes `wake=` the households whose shelter, route
  or notice changed: engine.run_allocation -> "woken"); memo.cached single flight + eviction + tag/versioned
  params; uplink.sync_state cached per phone 2 min; engine.checked_in cached; anyio threads 80, DB pool 30+50;
  dashboard WS ignores minor events, refresh ≤ every 2 s; uvicorn keep-alive 75. Bugs: detector advisory lock
  (duplicate tasks), privacy.delete_citizen row lock, person_statuses only people in the area (heard here or home
  in boundary + 3 km; reconciliation `outside_area`), HELP reply honest without a location, SHELTER <pin>
  fallback to the shelter nearest that PIN's registered homes, STATUS reply for unknown numbers. Smoke test
  updated (zone sweeps, team workflow): 49/49 on a throwaway stack (scratchpad teststack: compose project
  suraksha-test, API :8001, GH via host.docker.internal). Demo SMS: table demo_sms (kind text | wire), planned in
  demo.start_reporting (keypad households SHELTER/STATUS/HELP, unregistered 90000xxxxx feature phones, SAFE from
  relatives, Pallikaranai "stay" households' apps -> S2 every ~45 min after the outage incl. their SOS),
  delivered by demo.tick -> deliver_sms through routers.gateway.sms_inbound inside clock.at(ev.at) (ContextVar
  override, so each text is stamped at its own replay time); keypad sims answer YES by SMS; /api/demo/sms-burst;
  SmsOutbox before_insert marks texts to sim citizens status "sim". core/wire_explain.py (+3 tests) -> feed
  `means` / `reply_means`, outbox `means`; dashboard Outgoing SMS list. App state "sms_paused" (POST
  /api/ops/sms-pause; the gateway poll returns nothing while paused; Director toggle). Found: every test
  declaration texted the user's Samsung (S2E via the online Moto), 8 texts on 20 Oct. Demo reset strips "DEMO "
  from Chennai official shelter names and deletes the replay window's SMS log / outbox. Backend 133 tests,
  Android 108.
- 20 Oct late: **API as 4 worker processes** (SURAKSHA_WORKERS=4 in docker-compose; Dockerfile CMD uses it). services/live.py
  NOTIFY/LISTEN on channel suraksha_live (own changes applied at once, others' in ms; payload has the wake list or
  None = city-wide, and the clock state + mode for CLOCKY events; >7.8 KB drops data / makes it city-wide);
  services/leader.py (session advisory lock 724003: only the leader runs detector / demo / privacy loops);
  gateway status per phone in app_state "gw:<id>" (no in-memory GATEWAY); /api/ops/perf merges every
  process's timings (app_state "perf:<pid>", reset via "perf_epoch"); init_db under advisory lock 724004;
  DB_POOL/DB_OVERFLOW per worker (compose 20+30), anyio threads = pool, Postgres max_connections 400 (db
  command). Verified with 4 workers: clock identical across processes right after a skip, smoke 49/49, rescue
  34, shelter 21 (test script fixed: it picked check-ins later than the replay clock), evacuation 10, privacy
  11, sim teams move; stress 300 phones every 10 s p50 0.12 s, 600 p50 0.17 s (client-bound), 2,000 phones
  every 60 s 0 errors. A single-process run: SURAKSHA_WORKERS=1. Pitch deck (claude.ai Slides artifact
  https://claude.ai/artifact/HoDsjxger5Dx6PVGrdDhKV, 15 slides, placeholders in [brackets]: name, institute,
  costs, pilot size, video link, a dashboard screenshot) and docs/ABSTRACT.md (~280 words).
- 21 Oct **full app review before the video** (dashboard at 1536x864 via headless Chrome + puppeteer-core in the
  scratchpad `shot/walk.mjs`; citizen + rescue apps on Suraksha_SW driven by `scratchpad/ui.py` over adb).
  Fixed: SMS fallback was OFF on Android 8-12 (`SmsSender.canSend` checked FEATURE_TELEPHONY_MESSAGING, which
  exists only from API 33); Android lint errors (SIM number read without a permission check, Snackbars
  resource read) -> lint now 0 errors; Reports & SMS tab overflowed 500 px past the dock (grid column sized to
  the widest child + unbroken S2R strings: `.tab-body/.stack/.section` minmax(0,1fr), feed overflow-wrap);
  /desk sign-in rows stretched to full height; Director covered the red alert card and the declare tool ->
  alert card on the left, Director **minimize** (one strip: time skips + the story's next step); team "seen
  1516368 min ago" + rescue countdowns used the real clock -> `api.minsSince/clockNowMs` on the replay clock;
  idle simulated teams showed "position 683 min old" (demo.tick refreshes their fix); "Help sent" + the old
  rescue card survived a reset into the next emergency (Repo.forgetHelpIfNewEmergency); rescue sign-in refused
  "Http://" from the phone keyboard (`normalizeServer`, + CommonTest); rivers at 2.6x normal labelled NORMAL
  (replay ratio WARNING from 2x) and "Adyar (Saidapet) · Adyar (Saidapet)"; duplicate street in "Via ...";
  "~1955 min" -> "32 h". Demo SMS plan was different on every run (DB row order + hour seed) and sometimes had
  no Wire-by-SMS households -> fixed seed 2023, households sorted by phone, at least 3 Pallikaranai "stay" and
  2 keypad households, Wire texts 1 phone x 6 per household: 73 texts (52 Wire, SAFE 7, SHELTER 5, HELP 7,
  STATUS 2), identical every run. UI: shelter & hospital directory layer off by default, lighter hazard fills
  / route network when zoomed in, team badges by kind (boat / van / medical / supply) and status, pulsing ring
  on SOS tasks still waiting, tactical replay opens on the city, citizen welcome hero. Phone APKs copied to
  C:\dev\suraksha-apks (arm64 debug + release). Backend 133, Android 112 unit tests. Real SMS left PAUSED.
- Dashboard map canvas does not repaint while the browser pane is hidden, so screenshots of the map can be stale; verify map state with `window.__map` (dev) / queryRenderedFeatures instead.

## Schedule (deadline 24 Oct)
| Days | Work |
|---|---|
| 7 Oct | Order hardware. Backend verified ✅ (25/25). GraphHopper ✅, Michaung loader ✅, demo seed ✅ (Day-2 work finished a day early) |
| 8 Oct | ✅ rescue-task ids stable; ✅ Flutter + Android toolchain; ✅ dashboard v1 (all layers, map tools, shelter/road/hazard actions, rescue queue, reconciliation, SMS call-backs); ✅ early simulator; ✅ SOS-reason bug fixed |
| 9–11 Oct | Dashboard: visual check + polish, login, remaining features (see known gaps); start Flutter app early if dashboard is done |
| 12–15 Oct | (planned: Flutter app) — actually: 15 Oct Sprint 1 ✅ all backend + dashboard gaps closed (db restart, unsafe shelters, parallel routing, road-risk model + layer, apply severity, auth, supplies/needs, hazard drawing, SMS/sensor feed). **Flutter starts 16 Oct, ~4 days behind plan** |
| 16–17 Oct | (planned: wire allocator + detector into UI) — actually: 17 Oct Sprint 1.8 ✅ live All-India monitor + 5-disaster archive. **Flutter app still not started (17 Oct, 7 days to deadline)** |
| 18–19 Oct | Citizen app, native Kotlin — **built a day early, 17 Oct night (Sprint 2.1)**: Wire v1 codec + vectors, register/family code, normal + emergency mode, offline map, data → SMS → queue, S2R in. Left: test on the 2 real phones (LAN IP, real SMS, real GPS, map rendering), polish |
| 20 Oct | SMS gateway mode in the same APK (inbound → /api/sms/inbound, outbox → send, foreground service) |
| 21 Oct | ESP32 + LoRa sensor node → dashboard (if parts are missing: dashboard "Simulate spike" + circuit slide) |
| 21 Oct (evening) | Simulator stays ~200 (user cut line) + tune RESCUE share + full end-to-end run |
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
