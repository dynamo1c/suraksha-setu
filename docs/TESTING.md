# How Suraksha Setu is tested

Everything below runs on one Windows laptop (6 cores, 32 GB) with Docker: PostgreSQL/PostGIS, the
FastAPI server as **one Python process**, and GraphHopper routing for South India + Odisha + Assam.

## 1. Unit tests: the rules
| Suite | Tests | What it proves |
|---|---|---|
| Backend `python -m unittest discover -s tests` (in the API container) | 133 | shelter allocator (families never split, capacity, unsafe shelters last), stranded-person scores, outage clustering, zone sweeps, dispatch ranking, evacuation waves, shelter workforce, SMS parsing and replies, Wire v1 codec vectors, boundary recommender, SMS cost |
| Android `gradlew testCitizenDebugUnitTest testRescueDebugUnitTest` | 108 | the Kotlin Wire v1 codec reproduces the Python vectors byte for byte, sync-state parsing, rescue card logic, team outbox |

## 2. End-to-end: the whole flow against a live server
| Script | Checks | Flow |
|---|---|---|
| `scripts/smoke_test.py` (fresh database) | 49/49 | auth, no tracking without an emergency, declare, family kept together, capacity, unsafe shelter avoided, supplies, offline pack, shelter closed → everyone rerouted, auto check-in, silent family in a flood zone → rescue task, SOS → task, safe people left out, task ids stable, team assignment, SMS HELP / SHELTER, sensor → road flooded, call-backs |
| rescue E2E | 34/34 | assign → on the way → on scene → not found → citizen "can't see the team" → rescued → citizen YES; the same by SMS only (S2K / S2T / S2M / receipts) |
| shelter operations E2E | 21/21 | workforce from the people inside, desk code page, job offers, requests, transfers |
| evacuation E2E | 10/10 | order, vulnerable households first, follow-up check tasks, cancel |
| privacy E2E | 11/11 | 30-day purge, active emergencies protected, delete-my-data |
| Wire E2E | pass | sync 786 B then 304 (0 B), a 22-byte packet, an SMS packet answered with a one-text route update |

Real phones (19 Oct): Samsung M56 (citizen) and Moto Edge 70 (SMS gateway): location, NEED HELP and
I'M SAFE by SMS only, receipts, a route change delivered by SMS, the full rescue workflow by data and by SMS.

## 3. Stress test: many phones at once
`scripts/stress_test.py` resets the Michaung demo, declares it, lets 500 simulated people report for
6 hours (~32,000 locations), registers N load phones and then, at the same time: every phone sends Wire
v1 packets (6 % press SOS, 4 % SAFE), phones with the app open hold a long-poll, dashboards poll all 20
endpoints, an SMS gateway delivers HELP / SAFE / SHELTER / STATUS / S2 texts, and an official
allocates, runs the detector, blocks and clears roads and asks for group dispatch suggestions.
Server-side times come from `GET /api/ops/perf` (they exclude the test client's own delays).

| Load | 1 API process | 4 API processes (docker-compose default) |
|---|---|---|
| 300 phones, a packet every **10 s** each (30 /s), all long-polling, 4 dashboards every 5 s, 2 SMS/s | 0 errors; packet p50 0.56 s, p95 1.9 s | 0 errors; packet p50 **0.12 s**, p95 1.3 s |
| 600 phones, every 10 s (the one-process test client tops out near 12 packets/s) | | 0 errors; packet p50 0.17 s, p95 1.1 s |
| 1,000 phones, a packet every 60 s, 20 % with the app open, 3 dashboards | 0 errors; packet p50 0.32 s, p95 2.1 s; dashboard endpoints p50 30-300 ms | |
| **2,000 phones**, every 60 s, 20 % with the app open, 3 dashboards, allocation of ~2,150 households | | every packet stored, all 37 SOS in a rescue task, **0 errors**; allocation 22 s in the background |

Every run: every acknowledged packet stored, every SOS in a rescue task.

The real app sends a packet every 2-30 minutes (2 min only for people in a rescue), so the 10-s run is
about 30x harsher than real use. What the stress test found and what was fixed (20 Oct):

- Every location fix invalidated every server cache and woke every waiting phone: with 100 phones a
  packet took **37 s**. Now a fix changes nothing global; a waiting phone wakes on a city-wide change
  (emergency, allocation) or a change for that person (their household's SOS, their rescue, their route).
- The population-status rebuild (all fixes of the emergency) ran in dozens of threads at once when its
  cache expired (61 % of CPU): now one rebuild at a time, others get the previous result.
- Two detector runs at the same moment created the same rescue task twice: runs are serialized.
- Deleting one's data failed if the phone sent a packet at that instant: the person is locked first.

**Scaling out:** the API runs as several worker processes (`SURAKSHA_WORKERS`, 4 by default). They
share change signals and the replay clock through PostgreSQL LISTEN/NOTIFY (services/live.py), elect
one process to run the background loops (services/leader.py), and keep gateway status and timings in
the database. GraphHopper and PostgreSQL already use every core. More capacity = more workers or more
machines behind the same database; a district of 1 lakh registered people sending every 5 minutes is
~330 packets/s.

## Running them
```bash
docker compose up -d
python scripts/stress_test.py --phones 300 --duration 120 --up-every 10 --dashboards 4
python scripts/stress_test.py --phones 1000 --duration 120 --up-every 60 --foreground 0.2 --dashboards 3
```
The stress test pauses real SMS from the gateway phone while it runs and resets the demo afterwards.
Run the smoke test against a throwaway database (it adds test data): a second compose project with its
own `db`, API on port 8001, `GRAPHHOPPER_URL=http://host.docker.internal:8989`, then
`python scripts/smoke_test.py http://localhost:8001`.
