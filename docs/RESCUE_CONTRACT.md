# Rescue communication contract (19 Oct 2026)

The exact interface between the server, the dashboard, the citizen app and the rescue team app, so they can
be built in parallel. The behaviour (cases, rules) is in [RESCUE_WORKFLOW.md](RESCUE_WORKFLOW.md); the
base protocol is [WIRE_PROTOCOL.md](WIRE_PROTOCOL.md).

## Principles

1. **One uplink for everything.** Phones (citizen or team) send Wire v1 uplink packets only: location
   fixes, flags, replies, messages and team actions. The same bytes go by HTTP (`POST .../up`) or SMS
   (`"S2 " + base64url`). The server treats both the same way, so nothing behaves differently offline.
2. **Exactly once.** Every packet has the device's sequence number. The server stores the highest seq per
   device and ignores anything at or below it, but still answers (receipt) so a resend is cheap. Retries
   always reuse the same seq.
3. **State down, not events.** Phones receive a compact state with a checksum `v` and long-poll for
   changes. Over SMS, only the transitions that matter are pushed (`S2T`, `S2M`, `S2K`), each self-contained,
   so a lost or late text never leaves a phone in a wrong state: the next one carries the full current
   status.
4. **Every downlink has a fallback.** Data (long-poll) always; SMS too when the device was last heard by
   SMS or has no smartphone; keypad phones get plain text.
5. **Server time** everywhere (the replay clock during the Michaung demo).

## Wire v1 additions (backwards compatible: new flag bits, fields after the existing ones)

Uplink flags: `SOS 1 · SAFE 2 · AT_SHELTER 4 · NOTE 8 · REPORT 16 · REPLY 32 · MSG 64 · ACTION 128`.
Field order after the fixes: `at_shelter, note, report, reply, msg, action` (each only if its flag is set).

| Field | Bytes | Meaning |
|---|---|---|
| REPLY (citizen) | `u8 reply, u8 reason, varint people_left, varint task_id` | reply: 1 rescued YES · 2 rescued NO · 3 I can see the team / I'm safe · 4 I can't see the team · 5 cancel my SOS. reason (for 2 and 4): 0 none · 1 can't see any team · 2 team went to the wrong place · 3 stuck in deep water · 4 stuck on a roof · 5 trapped inside · 6 others here still need help · 7 medical emergency · 8 other (text in NOTE). task_id 0 = my active task |
| MSG | `varint len, utf8 bytes (<= 120), varint task_id` | A message. Citizen: task_id 0 = my active task. Team: task_id 0 = the team's channel with the command center |
| ACTION (team) | `u8 action, varint task_id, varint count, varint place_id, u8 reason` | action: 1 accept · 2 on the way · 3 on scene · 4 rescued (count people, place_id = drop-off shelter id or 0) · 5 not found (starts the 10-min question) · 6 dismiss (reason: 1 nobody there + no reply · 2 safe elsewhere, confirmed · 3 duplicate · 4 false alarm · 8 other, text in NOTE) · 7 can't reach (reason: 1 road blocked · 2 water too deep · 3 vehicle / boat problem · 8 other) · 8 need backup · 9 TEAM SOS · 10 available · 11 off duty. task_id 0 for team-wide actions (8-11) |

On SMS splits (several texts), every flag field rides on the last text, as before.

### New downlink SMS (`base64url` of the bytes, one text each, at most 160 characters)

| Text | Bytes | Sent to |
|---|---|---|
| `S2T ` task status | `u8 1, varint task_id, u8 status, u8 question, varint team_distance_10m, utf8 team name (rest, <= 24 B)` | citizen app. status: 1 open · 2 assigned · 3 on the way · 4 on scene · 5 searching · 6 awaiting confirm · 7 closed · 8 dismissed · 9 cancelled. question: 0 none · 1 "have you been rescued?" · 2 "can you see the team?" |
| `S2M ` message | `u8 1, varint task_id, varint msg_id, u8 from, u8 name_len, utf8 name, utf8 text (rest)` | citizen or team app. from: 1 team · 2 command center · 3 citizen. The text is cut (at a UTF-8 boundary) so the SMS fits |
| `S2K ` assignment | `u8 1, varint task_id, u8 kind, u8 priority, svarint lat e5, svarint lon e5, varint people, utf8 label (rest, <= 30 B)` | team app. kind 0 people near each other · 1 zone sweep; priority capped at 255 |

Keypad phones get plain text instead: `RESCUE: Team Boat 3 is coming to you.`,
`Have you been rescued? Reply YES, or NO and what is wrong.`, `MSG from Boat 3: ...`. They answer
`YES`, `NO <text>`, `MSG <text>` to the gateway number.

## Server state machine (rescue_tasks.status)

`open → assigned → en_route → on_scene → awaiting_confirm → closed`, plus `searching` (after "not found"),
`dismissed`, `cancelled`. Transitions:

| From | Event | To | Side effects |
|---|---|---|---|
| open | official assigns a team (dashboard) | assigned | citizen: `S2T` assigned + team name; team: `S2K` |
| assigned | team ACTION 1 / 2 | assigned / en_route | citizen: distance updates (data every change; SMS at assign, < 1 km, on scene) |
| en_route | ACTION 3 | on_scene | citizen: "the team is at your location" |
| any active | ACTION 4 (count, place) | awaiting_confirm (cluster) / closed (zone sweep) | question 1 to every app user in the task; check-in at place_id for all; keypad: plain text |
| awaiting_confirm | citizen REPLY 1, or check-in at a shelter | closed | SOS resolved (`sos_handled_at`), team told |
| awaiting_confirm / searching | citizen REPLY 2 / 4 (+ reason, fresh fix) | open (priority +50, reason shown) or searching (4, team keeps looking) | team + command center alerted with the reason |
| assigned / en_route / on_scene | ACTION 5 | searching | question 2 to the citizen, deadline = now + RESCUE_WAIT_MIN (10) |
| searching | REPLY 3 | closed | |
| searching, no reply, deadline passed | ACTION 6 (+ reason) | dismissed | logged; officials see it; refused before the deadline or after any reply |
| open / assigned | citizen REPLY 5 within 2 min of the SOS | cancelled | |
| dismissed (< 6 h) | any uplink from that person outside a shelter | open (priority top, "phone active again") | |
| assigned / en_route | ACTION 7 | open (reason) | citizen: "a new team is being found" |
| any | ACTION 8 / 9 | unchanged | dashboard alert (9 = highest) |

The detector never recreates a task for a person in a non-final task, and an SOS counts only while
`sos_at > sos_handled_at`. Every transition writes a `task_events` row (time, actor, kind, data).

## HTTP API

### Team app (`X-Team-Token`)

| Call | Body / answer |
|---|---|
| `POST /api/team/login` | `{code, member_name, phone}` → `{token, member_id, team {id, name, kind, capacity}, sms_gateway, server_time}`. A wrong / revoked code → 401 |
| `GET /api/team/sync?wait=25&v=<v>` | long-poll; the team state: `{v, team {id, name, kind, capacity, status}, emergency {id, name, z}, tasks [...], channel [last 20 messages]}`. Each task: `{id, kind, status, priority, lat, lon, label, households, reasons, people [{id, name, age, gender, phone, blood_group, medical_notes, needs {elderly, disabled, pregnant}, fix {lat, lon, at}, battery}], question {kind, asked_at, deadline} or null, reply {kind, reason, people_left, at} or null, dismiss_allowed, messages [last 20 {id, from, name, text, at}], updated_at}` |
| `POST /api/team/up` | raw Wire uplink bytes (or base64url) → `{a, n, v, s?}` exactly like the citizen uplink; `n` = next fix interval (30 s with an active task, 300 s otherwise) |
| `GET /api/team/route?task_id=&profile=car\|foot` | the route from the team's last fix to the task, avoiding blocks → `{distance_m, time_s, points [[lat, lon]...]}`; a boat team uses `profile=boat` = straight line |

### Citizen app (existing `X-Citizen-Token`)

`GET /api/citizens/sync` state gains `t` (only while the person is in a task):
`{id, st, tm, tk, d, q, qd, m [last 5 {id, f, n, x, at}]}`: task id, status, team name, team kind,
team distance (m, rounded to 50), question (`confirm` | `see_team` | null), question deadline,
messages (from `team` | `cc` | `me`, name, text, time). Replies and messages go up as REPLY / MSG in the
normal uplink.

### Dashboard (`X-Official-Key`)

| Call | Purpose |
|---|---|
| `GET/POST /api/teams` | list (status, location, members, active tasks) / create `{name, kind: boat\|vehicle\|foot, capacity}` → `{id, code}` |
| `PATCH /api/teams/{id}` `{name?, status?}` · `POST /api/teams/{id}/code` (new code, old one revoked) · `DELETE /api/teams/{id}` | manage |
| `PATCH /api/ops/rescue-tasks/{id}` `{team_id}` | assign / reassign (also existing fields) |
| `GET /api/ops/rescue-tasks` | each task gains `team {id, name, kind}, events [...], question, reply, unread` |
| `GET/POST /api/ops/rescue-tasks/{id}/messages` `{text}` | the task thread (command center writes as `cc`) |
| `GET/POST /api/teams/{id}/messages` `{text}` | the team channel |

Live updates: the existing WebSocket gets `rescue_task`, `team`, `message` events.

## Data model

- `teams (id, name, kind, capacity, code unique, status available|busy|off_duty|backup|sos, emergency_id, created_at)`
- `team_members (id, team_id, name, phone, token unique, uplink_seq, last_lat, last_lon, last_fix_at, last_via data|sms, battery)`
- `rescue_tasks` + `team_id, question, question_at, question_deadline, reply, reply_reason, reply_people, reply_at, rescued_count, dropoff_shelter_id, dismiss_reason, closed_at, reopened_from`
- `task_events (id, task_id, at, actor citizen|team|official|system, actor_id, kind, data json)`
- `messages (id, task_id null, team_id null, sender citizen|team|cc|system, sender_id, sender_name, text, at, via data|sms)`
- `citizens.sos_handled_at` (exists) marks an SOS resolved.

## Android: one project, two apps

Gradle product flavors in `android/app`: `citizen` (applicationId `org.surakshasetu.app`) and `rescue`
(applicationId `org.surakshasetu.rescue`). `src/main` holds what both use: `wire/` (the codec, both apps),
`data/Api.kt`, `data/UplinkQueue.kt`, `sms/SmsSender.kt`, `map/AppMap.kt` + `MapIcons.kt` +
`WeatherField.kt`, `ui/theme/`, resources and permissions. `src/citizen` has the citizen app (with the SMS
gateway mode); `src/rescue` the team app. Build: `gradlew assembleCitizenDebug assembleRescueDebug`.

## Changes found while building and testing (19 Oct)

- `rescued_no` puts the task back to **assigned with the same team** (priority +50), not to `open`.
- `dismiss_allowed` is not part of the team state's `v` (it changes with time only): the team app counts down locally with the same rule (searching + see_team + deadline passed + no reply since the question).
- `/api/team/up` and `/api/citizens/up` answer `e: [text, ...]` for refused actions / replies ("too late to cancel: tell the team in a message"). Over SMS a team gets `S2A` + `S2M` from "System" starting "Not done: ...".
- Thread messages from the server itself have sender `system` (citizen state `f: "system"`); they are never texted to citizens.
- The person's own answer (rescued yes/no, see team yes/no, cancel, a shelter check-in) is confirmed back with an `S2T` to a phone last heard by SMS, so an offline phone learns "closed" / "kept open". An answered question is sent as question 0 (not asked again).
- Several `S2T` for one task queued within seconds (an official acting for a team by radio): only the newest is sent; older unclaimed ones are marked `expired`.
- Citizen app: a phone keeps several flagged SMS packets waiting for their own `S2A` (a receipt matches the newest packet whose seq range holds it); after one packet leaves by SMS the next one follows in the same send (an SOS never waits behind older location fixes).
