# Demo script: Cyclone Michaung, Chennai, 3–4 Dec 2023 (played as if live)

About 8–10 minutes. The story follows one morning-to-night day of Michaung. The dashboard runs the
real archive (IBTrACS track, ECMWF IFS rain, GloFAS rivers) on a replay clock; 500 simulated
registered citizens and 6 simulated rescue teams fill in for a city. Three real phones show the
parts a judge can touch.

## Before recording

| What | How |
|---|---|
| Server | Docker Desktop running, `docker compose up -d` (db, api, graphhopper). Check `http://localhost:8000/api/ops/clock`. |
| Dashboard | `npm --prefix dashboard run dev`, open `http://localhost:5173` full screen in Chrome (not the Claude pane: it throttles the map). Official access pill: passcode. |
| Laptop IP | `ipconfig` → Wi-Fi IPv4 (was 192.168.1.2). Windows firewall: inbound TCP 8000 allowed (network profile Private). |
| Phone 1, victim (Samsung M56) | Citizen app, server `http://<laptop IP>:8000`, registered. **Settings → Demo location → Velachery (victim, inside the flood zone).** SMS gateway number = Moto's number. |
| Phone 2, SMS gateway (Moto Edge 70) | Same APK, role "SMS gateway" (Welcome link or Settings). Data ON. Gateway screen shows "online". |
| Phone 3, rescue team | Rescue app, signed in to team **Alpha** with the code shown in the director panel. **Settings → Demo location → Guindy (rescue team base).** |
| Real SMS | Director → **Real SMS: Pause** during rehearsals (every declare texts the registered real phones through the Moto); **Resume** before the take that shows SMS. |
| Reset | Dashboard: press **D** → Director → **Reset demo** (tap twice). Clock goes to 3 Dec 08:00 IST, no emergency, 500 people at home, the 36 official shelters on standby. |
| Screen layout | Dashboard left ~70 %, phone mirror (scrcpy / Phone Link) of the victim phone on the right for the split-screen shots. |

Install the newest APKs on all three phones (older builds have no Demo location and stamp fixes in
the wrong clock). Open the victim app a minute before shot 2 so its GPS is warm: a phone gets its
shelter at the declare from its first fix inside the boundary.

Keep the director panel closed while filming (press D to open / close it between shots), or
**minimize** it (chevron in its header): one dark strip at the top right with the replay time,
+15 min / +1 h / +2 h / +6 h and the story's next step (Phones start reporting → Mark hazard
zones → Start rescue teams → SOS wave, SMS burst). The red alert card sits on the left, clear of it.

## Shots

### 1 · The warning (08:00 IST, 3 Dec)
- On screen: the red alert card on the map. "Cyclonic storm Michaung 306 km away… up to 228 mm of
  rain in 24 h… dangerous from 04 Dec 08:00 IST… 356 registered people and 17 official shelters
  inside the recommended boundary." Click **Show storm track** for the IBTrACS track.
- Say: we do not out-predict IMD. We take the official forecast (here: the ECMWF and GloFAS
  archive for those days) and turn it into actions.

### 2 · Boundary recommender → declare
- Click **Review boundary & declare**. The recommended boundary appears with draggable corners
  (drawn from the next 36 h forecast where risk reaches HIGH *and* people live). Drag one corner
  to show it is the official's call.
- **Next: choose shelters**: all official (fixed) shelters inside are already switched ON;
  buildings from the directory are optional. **Next → Declare**.
- Victim phone: switches to emergency mode within a few seconds, with its shelter, walking route
  and the offline map download.
- Say: the system proposes; the official decides. Location tracking starts only now and only
  inside this boundary.

### 3 · Citizens, routes, high-risk roads
- Director: **Phones start reporting**. After ~6 s every phone in the boundary pops onto the map at once
  (dots spring in), then the evacuation routes fade in. Switch the replay dock to **60×** for a minute:
  early leavers glide along their routes to the shelters (the map refreshes every 3 s while the replay
  runs fast). People appear; the teal route network shows how many
  walk each road. Shelters tab: allocations per shelter (families never split).
- Roads tab: AI road-risk corridors (rain + low ground + near water + flooded before, every
  reason listed). **Block all high-risk** → the households whose routes crossed them are
  rerouted; the victim phone may get "ROUTE CHANGED: … New route to …".

### 4 · Time passes (+1 h, +2 h)
- Director: **+1 h**, then **+2 h**. People walk, shelters fill, check-ins are automatic by
  location (plus "Have you reached?" on the phone).
- Say: 90 % of people needed nothing from the command center. The rest is where it matters.

### 5 · Hazard zones
- Draw one flood zone live with **Draw hazard** (or Director: **Mark hazard zones**). Zone
  sweeps appear in the Rescue tab: "23 people still inside Velachery (SEVERE 90 %)".

### 6 · SOS: clustered and individual
- Director: **+6 h** (or **SOS wave now**). Rescue tab fills: SOS priority, outage clusters
  (phones that went silent together in Pallikaranai: a tower outage, not 40 separate rescues),
  silent-in-zone tasks. Each card says why ("SOS pressed", "silent 2 h inside a SEVERE zone").

### 7 · Split screen: the victim presses NEED HELP
- Phone: **NEED HELP** → "water rising" → 3 people → hold to send.
- Dashboard: a red SOS appears on the map at Velachery within ~2 s and tops the Rescue queue.

### 8 · Rescue teams (mobile + dashboard)
- Director: **Start rescue teams** (6 simulated teams take position).
- Map tool **Select SOS area**: click the centre of Velachery, click the edge. "7 tasks · 30
  people · flooded: boats" with teams ranked by ETA. Pick **Alpha** + **NDRF Boat 1** →
  **Split between 2 teams**. (Or tick tasks in the Rescue tab: same bar.)
- Rescue phone: the task arrives with the address, people and route. Tap **On the way** →
  **On scene** → **Rescued**. The dashboard card follows each step; the victim phone asks
  "Have you been rescued?" → YES closes the task.
- Simulated teams move by themselves (en route → on scene → rescued → drop-off at a shelter), one
  task at a time at boat / van speed: press **+15 min** in the director to move them along.
- A person who never pressed help but sits in a danger zone sees "Rescue check: a rescue team will
  check on you" (or "Area sweep"), never "Help request received".

### 9 · Shelter management
- Click a shelter → the panel turns into the shelter: occupancy, special needs (for supplies,
  not allocation), supplies, and the **workforce from the people inside** (cooks, nurses,
  teachers asked by skill). Desk code → `/desk` page on a phone for the shelter manager.
- Drag the panel edge wider: the shelter view spreads into two columns.

### 10 · The infrastructure: Wire v1
- Victim phone: turn mobile data OFF. Tap **I'M SAFE**. It goes as one short SMS ("S2 AQIG…") to
  the gateway phone, which forwards it; the dashboard marks the person safe; the
  phone shows "SMS only · delivered" from the S2A receipt.
- Reports & SMS tab: gateway health (battery, signal, sent/failed) and the SMS log. By now the
  simulated phones have texted all day through the same gateway code: keypad phones asked
  `SHELTER 600042` (answered with a shelter) and `STATUS`, texted `HELP water inside house 4 people`
  and later `YES` to "have you been rescued?"; unregistered feature phones texted `HELP 600100 roof
  4 people` (no location: they land in SMS call-backs, and are told a call is coming); Pallikaranai
  phones whose data died sent Wire `S2` texts every ~45 min, and the server answered with receipts and
  one-text route updates. Every Wire text shows underneath what it carried ("app packet #5 · 1
  location fix · HELP “[trapped] 3 people” · battery 22 % (37 bytes)"). Outgoing SMS lists what the
  command center sent (texts to simulated people show SIMULATED). Director → **SMS burst** sends a
  fresh batch on camera.
- Say: 20 GPS fixes = 132 bytes vs 2.2 KB JSON; one SMS carries a route update; feature phones
  text SAFE / HELP / SHELTER <pincode>. Works with no data at all.
- End on `/report` (situation report) or the reconciliation KPIs: registered vs sheltered vs
  safe vs unaccounted.

## If something goes wrong
- Anything odd: **D → Reset demo** (under 1 s), then start again from shot 1.
- Esc always returns the map to Inspect.
- Victim phone shows "outside its area": Settings → Demo location is Off, choose Velachery.
- Phones not updating: same Wi-Fi as the laptop? Settings → server address; firewall rule.
- Rescue phone not getting tasks: signed in with the Alpha code from the director panel.
- Victim phone still shows "Help sent" from a rehearsal: it clears by itself when the phone sees a
  new emergency (needs the 21 Oct APK); on older builds press **I'M SAFE** once before the take.
- Map shows the real team far away (dashed line off the screen): the rescue phone has no Demo
  location; Settings → Demo location → Guindy.
