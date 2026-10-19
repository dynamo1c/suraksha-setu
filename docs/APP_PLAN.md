# Suraksha Setu citizen app: product + implementation plan (17 Oct 2026)

Built as native Kotlin + Jetpack Compose in `android/`. Talks to the server only through
**Wire v1** (`docs/WIRE_PROTOCOL.md`) plus small ETag-cached JSON reads.

## 1. What we are making (the idea in one paragraph)

A phone app people keep **because it is useful every day** (local weather, rain, rivers, cyclone
watch, safety know-how) and that **turns itself into an emergency guide** the moment the command
center declares an emergency for their area: it shows where to go, guides them there around
blocked or flooded roads, lets them say "I'm safe" or "Help", report what they see, and see
whether their family is safe, all of it working on weak data, SMS only, or no network at all.

Why the everyday half matters: nobody opens an emergency app they installed once. A weather app
that is opened daily stays installed, keeps its offline pack fresh, has permissions granted and
the family registered *before* the cyclone. That is the difference between a demo and a system.

## 2. The two modes

### Normal mode (data available, no emergency): "my area today"
Bottom navigation: **Home · Map · Prepare · Family** (Settings from the top bar).

| Screen | Contents |
|---|---|
| **Home** | Greeting + place name. **Area risk card** (LOW/MODERATE/HIGH/SEVERE from the server's severity model, with the top reason). **Weather now** at your location: temperature, feels-like, humidity, wind (kt + km/h, direction), gusts, rain last 24 h, pressure. **Rivers near you** (nearest 3 GloFAS gauges: level vs normal, 7-day forecast severity, trend). **Cyclone watch** (active storms near India; in a replay, the replay storm). **Alerts** from the command center. **Readiness** score ("You are 70 % ready": family added, go-bag done, offline pack, SMS tested). |
| **Map** | Full map of the region, light style like the dashboard. Layers: weather field (wind / rain / humidity), river gauges, standby shelters near you (capacity), hospitals, your home pin. Tap anything: card with details. |
| **Prepare** | Offline safety protocols per hazard (cyclone, flood, landslide): before / during / after. **Go-bag checklist** (tick boxes, saved). **Family plan** (meeting point, who calls whom). **First aid cards**. **"No network? Use SMS"** card teaching HELP / SAFE / SHELTER <pincode> / STATUS so relatives with keypad phones can be taught. **Test my phone** (drill: sends a test packet by data and by SMS, shows both arrived). |
| **Family** | Family code (share via WhatsApp/SMS), members list. **Add a member without a smartphone** (name + phone + age): registers an SMS-only member in the same household, so allocation keeps them together and their SMS commands are recognised. In an emergency each member shows a status: safe / at shelter X / needs help / not heard from. |

### Emergency mode (declared emergency, any network): "get to safety"
Switches automatically. Dark, high-contrast, battery-saving, map-first.

- **Status strip:** emergency name, link state (Online / SMS only / Offline, queued count), battery, last report time, "location shared only during this emergency".
- **Map** (offline region pre-downloaded): danger zones (by severity), flooded / blocked roads with cause icons (flood, landslide, tree, collapse), flooded sensors, shelters (assigned one highlighted, others with free places), your position, your **route** (and the new route after a reroute).
- **Bottom sheet:** your shelter (name, distance, time, free places, phone), the main streets of the route, **"Have you reached?"** when within 150 m, the latest **route-change notice** with reason.
- **Big actions:** **I'M SAFE** and **NEED HELP**. Help is a 2-step flow (what's wrong: trapped / water rising / medical / other; how many people; optional note) with hold-to-send to avoid accidental SOS. Sent by data, else SMS, else queued; the screen says which.
- **Report what you see:** flooded road, landslide, fallen tree, collapsed building, fire, live wire, people trapped. Goes to the command center as a survivor report (the original vision: "officials mark roads from survivor reports").
- **Family strip:** each member's status.
- **One-tap calls:** 112 / 108 / 101 / 1070 / 1077, shelter phone.
- **Last resort tools** (P1): torch SOS strobe and a loud whistle sound so rescuers can find you.

### How the app knows an emergency started (any one is enough)
1. **Sync** shows an emergency (`e` in the state). Normal mode syncs every 15 min in the
   background (WorkManager; almost free: 304 while nothing changed).
2. **Instant while the app is open:** long-poll `GET /api/citizens/sync?wait=50` returns as soon
   as the state changes (push without Firebase). Demo moment: declare on the dashboard, the phone
   flips within a second.
3. **SMS:** when an emergency is declared, the gateway sends `S2E ...` to registered phones whose
   home is in the zone (or all, if no home given). The app reads it and flips even with no data.
   Keypad phones get a plain text alert.
4. Any Wire uplink reply carries the new state.

## 3. Data the app needs (new server pieces)

| Need | Endpoint / change |
|---|---|
| Registration details | `citizens` + age, gender, blood_group, medical_notes, address, relation, emergency_contact_name/phone, home_lat/lon (optional, user-entered pin, labelled "used only to warn you"), consent_at. `POST /api/citizens/register` accepts them. |
| Family | `GET /api/citizens/family` (members, relation, and during an emergency a status each). `POST /api/citizens/family/members` adds an SMS-only member to the caller's group (refuse if the phone is already registered). Family statuses also ride in the sync state as `f`. |
| Home screen | `GET /api/citizens/outlook?lat&lon`: weather sampled at the point from the live grid (+ humidity, feels-like), area risk + reason, nearest 3 gauges, active cyclones, alerts. ~1 KB, ETag. |
| Maps | `GET /api/citizens/area?lat&lon&r_km`: hazards (simplified, encoded rings), road blocks (line/point + cause + status), shelters with free places, flooded sensors, verified reports. ETag; also inside the offline pack. Weather field: the app draws `GET /api/live/overview`'s grid itself (same sampler as the dashboard). |
| Humidity | Live feed asks Open-Meteo for `relative_humidity_2m` and `apparent_temperature` too. |
| Instant switch | `GET /api/citizens/sync?wait=N`: holds the request until `live.version()` changes or N s pass, then answers (304 if unchanged). |
| Survivor reports | **Wire v1 flag `REPORT = 16`**: after the note, `u8 kind` (1 flooded road, 2 landslide, 3 tree/obstacle, 4 building collapse, 5 fire, 6 live wire, 7 people trapped, 8 other) + `varint people`. Location = last fix. New `citizen_reports` table, dashboard feed + map layer, official buttons "Make road block" / "Dismiss". Test vectors added to both codecs. |
| Help detail | SOS keeps the NOTE field; the app writes `[trapped] 3 people · water rising`. |
| Emergency SMS | **`S2E <base64url>`** = u8 version, varint emergency id, u8 kind (1 cyclone, 2 flood, 3 landslide), ASCII name (≤ 40). Queued to the outbox on declare. |

## 4. Design direction

- Match the dashboard's "Light Neutral Slate": slate neutrals, one blue accent, semantic red /
  amber / green, generous spacing, 12–16 dp radii, no emoji, line icons. Normal mode light;
  emergency mode dark high-contrast (OLED-friendly, saves battery).
- Typography: Inter (bundled), large numbers for weather, minimum 14 sp body, 18 sp+ for
  emergency actions; works at 200 % font scale.
- Map: OpenFreeMap **positron** (light) for normal mode, **dark** for emergency mode, **no 3D
  building extrusions** (the black patches on the emulator, and wasted battery).
- Motion: subtle (state changes, card entry), never during emergency mode.
- Every screen has a loading, empty and offline state that says what to do.

## 5. Implementation plan

**P0, needed for the demo (18–19 Oct):**
1. Design system: theme, colours, type, components (cards, chips, buttons, status strip, bottom sheet), bottom navigation.
2. Map fixes: positron / dark styles, no extrusions, layers framework (GeoJSON sources per layer).
3. Onboarding: welcome + privacy promise → register (details above) → permissions explained one by one → family (create / join / add SMS-only member) → home.
4. Backend: registration fields, family endpoints, outlook, area, humidity, long-poll sync, Wire REPORT + reports table, S2E queue on declare. Tests + smoke checks.
5. Home screen (risk, weather now, rivers near you, cyclone watch, alerts, readiness).
6. Map screen (normal): shelters, hospitals, gauges, home pin, weather field image overlay.
7. Prepare screen: protocols (cyclone / flood / landslide), go-bag checklist, SMS commands card, family plan.
8. Family screen with statuses.
9. Emergency switch: background sync (WorkManager), foreground long-poll, S2E SMS.
10. Emergency screen: map-first + bottom sheet, status strip, I'm safe, help flow, report flow, family strip, reroute notice, "have you reached".
11. Dashboard: citizen reports in the feed and on the map, "Make road block".

**P1 (if time on 19 Oct, else after the gateway):** animated wind particles on the app map,
3-day forecast, live cyclones from GDACS, Test my phone (drill), torch strobe + whistle,
Tamil + Hindi for the emergency screen, readiness score details.

**P2 (after submission):** re-login on a new phone by SMS code (needs the gateway), share the
APK phone to phone, full translations, turn-by-turn voice.

**20 Oct:** SMS gateway mode (unchanged plan).

## 6. Done when

- A new user on a real phone: registers, adds a family member, sees their area's weather, rivers
  and risk, browses protocols.
- Dashboard declares / switches to Michaung: the phone flips to emergency mode within seconds
  (open) or via SMS (data off); shows shelter, route, hazards and blocked roads on the map.
- NEED HELP, I'M SAFE, a hazard report and "I have reached" each reach the dashboard by data and
  by SMS, and each is visible there.
- Blocking a road on the dashboard reroutes the phone with the reason.
- `gradlew test` (codec vectors incl. REPORT and S2E) and backend unit tests pass; release APK
  stays under 8 MB.
