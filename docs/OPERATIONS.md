# Command center operations (20 Oct)

What the command center can do beyond allocation and the rescue queue. Every rule lives in a pure,
unit-tested module (`backend/app/core/`); the services connect it to the database and the phones.
Officials always decide: nothing below acts on its own except deleting old location data.

## 1. Which team for which task (`core/dispatch.py`)

For each task the server ranks the teams and says why:

| Factor | Rule |
|---|---|
| Travel | road time (GraphHopper car / foot, around blocked roads); boats straight at ~8 km/h |
| Busy teams | free in ~20 min per task held (~12 min if already on scene), then the travel |
| Seats | more people than seats = extra round trips, added to the time |
| Floods | a vehicle never goes into a HIGH / SEVERE flood or surge zone; a boat gets a bonus |
| Medical | a medical team gets a bonus when the task has a medical reason / reply / pregnancy |
| Uncertain position | fix older than 15 min: +10 min; no position: +30 min (team base used if set) |

Off-duty teams and teams in TEAM SOS are never suggested. **Plan all** gives every waiting task a
team, highest priority first; a team given a task counts as busy for the next ones (chaining beats a
far-away free team when it is faster). Accept row by row or all at once.

Waiting clocks: each task shows minutes waiting (green < 15, amber < 30, red after, with a beep when
one turns red) or "no update" for a team silent for 10+ min. Waiting tasks rise in priority by +1 per
2 min (max +40) so none is forgotten. Header numbers: oldest wait, median time to a team, median time
to rescued.

## 2. Evacuate before the flood (`core/evacuation.py`)

The area severity model is run hour by hour on the **next 24 h** of forecast (replay: the archive's
next hours; live: Open-Meteo hourly rain + gusts and the GloFAS river forecast):

* **EVACUATE**: the zone is officially SEVERE now, or the forecast reaches SEVERE within 6 h
* **WARNING** (prepare to leave): SEVERE within 12 h, or HIGH within 6 h
* **WATCH**: HIGH within 24 h

An official issues an order per zone. Each household gets a **leave-by time** = impact time − its
route time − 45 min. Households with elderly, disabled or pregnant members get **one more hour and are
told first** (wave 1); the others 10 min later (sooner if their own leave-by is close). This only
orders the warnings: shelter allocation never uses those counts.

Phones on data get the order in their state (big red / amber banner with a countdown); SMS and keypad
phones get a text. Progress per order: sheltered · safe · moving (>300 m from home) · not yet · late
(15 min after leave-by). Late households become **check tasks** in the rescue queue (kind `evac`); an
SOS from one of them lifts that task to the top.

## 3. Shelter workforce (`core/shelter_ops.py`)

People can offer skills at sign-up (doctor, nurse, first aid, electrician, plumber, cook, driver,
boat owner, fisher, swimmer, teacher, child care, NCC / NSS, Civil Defence ...) and say they are
willing to volunteer. Optional; only the manager of the shelter the person is in sees it.

A shelter's jobs scale with its crowd: food 1 per 50 people, registration 1 per 150, water and
sanitation, cleaning 1 per 100, medical post 1 per 200, security 1 per 150, supply store 1 per 300,
child care 1 per 15 children, elderly / disabled care 1 per 10 (this is what those counts are
recorded for), an electrician for the generator.

Candidates: people inside whose skill fits (doctors and nurses marked "ID not checked" until the desk
checks), then willing adults for jobs that need no skill. Never minors. Fewer shifts done first.
4-hour shifts. **Ask volunteers** fills skilled jobs first, then the rest. Doctors / nurses spare in
one shelter and missing in another show as suggested moves.

**Shelter desk** (`/desk`, phone first, opened with the shelter's 6-letter code, no passcode): check
people in by phone or the whole family by family code, mark someone left, see skills and medical
notes, verify a doctor's ID, ask / mark jobs, the requests box ("insulin for my mother"), supplies and
usable capacity. **Check-out** (app, desk) keeps occupancy true; it also ends the person's job.

## 4. Broadcasts with a cost preview (`core/sms_cost.py`)

To everyone in the emergency, a zone, the people inside a shelter, people with no shelter, people not
heard from, or all teams. Before sending: people reached in the app and by SMS, numbers the gateway's
allow-list blocks, GSM-7 vs UCS-2 (Tamil / Hindi: 70 characters per SMS, so ~2.3x the cost), total
SMS, rupee estimate, and the send time including Android's default limit of ~30 SMS per 30 min per
app. Rescue texts always leave the gateway before broadcast texts. Phones report when they showed it.

## 5. Privacy, enforced (`services/privacy.py`)

* Locations are stored only during a declared emergency and only inside its area (+3 km).
* **30 days after a declared emergency ends, every stored location is deleted automatically**
  (fixes, hazard-zone stays, walking routes, team positions, the encoded positions inside SMS packets);
  rescue task points are rounded to ~1 km; only anonymous counts per ~1 km cell per hour are kept.
* Officials can delete an ended emergency's locations early (never an active one).
* A person can see what is stored about them and **delete all their data** from the app.
* Archive replays (Michaung etc.) hold simulated people only and are kept for the demo.

## 6. Situation report (`/report`)

One printable page (Save as PDF from the print dialog) + CSV: people by PIN code area (in shelter,
safe, rescue, watch, not accounted for), every shelter with who is inside (children, elderly,
disabled, pregnant), supplies, staffing and requests, rescue numbers, evacuation orders, roads, SMS,
and the search list with last known place and time.

## 7. SMS gateway health

The gateway phone reports its battery, charging, signal level and operator with every poll. The
dashboard shows sent / failed per hour, the oldest text waiting, failure reasons and hints ("the last
texts all failed: check the SIM balance", "battery 12 % and not charging", "weak signal", "Android is
limiting how many SMS the gateway may send").

## Measured (20 Oct, this laptop)

* 200 phones waiting on the live sync: dashboard requests 0.03-0.06 s (before the fix 25 phones made
  the API wait 27 s: each waiting phone held a database connection).
* One phone's sync state: ~16 ms; a phone recomputes at most every 2 s however many changes happen.
* Dispatch plan for 35 waiting tasks: 0.9 s; evacuation outlook for 7 zones: 0.2 s; situation
  report: 0.18 s.
* Tests: backend 127 unit tests; citizen app 32, rescue app 54; end-to-end scripts: rescue 34,
  shelter operations 20, privacy 11, evacuation 10.
