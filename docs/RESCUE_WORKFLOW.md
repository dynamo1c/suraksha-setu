# Rescue workflow and the rescue team app (plan, 19 Oct 2026)

The user's rules, then every case we could think of, then what gets built first.

## The user's rules

1. NEED HELP creates a task on the dashboard. An official assigns a team, and the citizen's app says
   **"Team <name> is assigned to your rescue"**.
2. When the team marks the rescue done, the citizen is asked **"Have you been rescued?"**. Only a
   **Yes** (in the app, or `YES` by SMS from a keypad phone) closes the task.
3. A **No** comes with a reason the citizen picks (can't see the team / wrong place / stuck: deep water,
   roof, inside / others still need help / medical / other) plus a fresh location. The task reopens at
   top priority with that reason.
4. If the phone is dead, lost or left behind: the team on scene taps **"On scene, can't find anyone"**.
   The phone is asked **"A rescue team is at your location. Can you see them?"**. The team waits
   **10 minutes** (configurable, at least 8: SMS can take 1-4 min each way). A reply "can't see the
   team" means the team searches. No reply means the team may **dismiss the SOS with a reason**,
   which is logged and shown to officials.
5. Everyone is connected: **one message thread per rescue task**, shared by the people being rescued,
   the assigned team and the command center. Teams and the command center also have their own channel.
6. The rescue team app is a **separate app** (own APK and package `org.surakshasetu.rescue`). Teams sign
   in with a **team code** made on the dashboard. The app has a task list and status buttons,
   navigation, location shared with the dashboard, and messages.

## Task states

```
open ──assign──▶ assigned ──team: on the way──▶ en_route ──team: on scene──▶ on_scene
                                                     │                           │
                     team: "rescued n people" ◀──────┴───────────────────────────┤
                                │                                                 │
                     awaiting_confirm ──citizen YES / shelter check-in──▶ closed  │
                                │                                                 │
                       citizen NO + reason ──▶ open (top priority, reason shown)  │
                                                                                  │
            team: "can't find anyone" ──▶ searching (citizen asked "can you see the team?")
                 ├─ reply "can't see them" + reason / fresh fix ──▶ team keeps searching
                 ├─ reply "yes, I'm safe" ──▶ closed
                 └─ no reply in 10 min ──▶ team may DISMISS (reason, logged) ──▶ dismissed
any closed / dismissed SOS: a new NEED HELP, or ANY packet from that phone outside a shelter after a
dismissal ──▶ reopened at top priority (linked to the old task)
```

The detector never recreates a task for a person whose SOS is in a task that is assigned or later.
This fixes today's bug: "Mark rescued" closed the task but left the SOS active, so the next detector run
made a new task.

## Every case, and the solution

### A. Asking for help

| # | Case | Solution |
|---|---|---|
| A1 | Pressed by mistake | "Cancel help request" for 2 min after sending; the task closes as *cancelled by the person*. |
| A2 | Several family members press NEED HELP | One task per place (the existing ≤300 m clustering), people merged, the thread includes all of them. |
| A3 | Location is old (last fix 2 h ago) | The task shows the fix age. The server's reply asks the phone for a fresh fix at once (`n` = 30 s); the team sees it update. |
| A4 | Keypad phone: `HELP water inside 600091`, no GPS | The existing call-back queue, plus the task is placed at the pincode / last known area, with a "location unknown: call first" badge. The reply asks for a landmark: `Reply with a landmark, e.g. HELP near Velachery bus stop`. |
| A5 | Someone reports trapped neighbours (Report → "people trapped") | The official taps "Make rescue task" on the report: a task without app users, location from the report. |
| A6 | Hundreds of SOS at once | Priority = existing score + reason (trapped, medical, children / elderly / disabled / pregnant counts from registration) + time waiting. The dashboard sorts by it; zone sweeps cover areas with many people. |
| A7 | SOS from outside the emergency area | Accepted (help is never refused). The location is used only for this task, and the official is told it is outside the boundary. |

### B. Assigning a team

| # | Case | Solution |
|---|---|---|
| B1 | No team free | The task waits. The citizen sees "Help request received. Teams are on other rescues; stay where you are, keep the phone on" plus safety tips. The dashboard shows waiting time per task. |
| B2 | Which team? | The dashboard suggests the nearest *available* team by real route (boat: straight line; vehicle: roads avoiding blocks) with spare capacity. |
| B3 | More people than one boat holds | The capacity check suggests a second team or a second trip; partial rescue is allowed (D4). |
| B4 | Team can't reach (road blocked, boat damaged) | Team taps "Can't reach + reason"; the task goes back to *open* with the reason and the citizen is told a new team is being found. |
| B5 | Reassign | The citizen gets "Team changed: Boat 5 is now coming". |

### C. On the way

| # | Case | Solution |
|---|---|---|
| C1 | Citizen wants to know how close help is | The team app shares location (every 30 s while moving by data; every 5 min by SMS). The citizen sees "Team is 600 m away". By SMS this is sent only at assigned / 1 km / on scene, to save texts. |
| C2 | The citizen moves (walks to higher ground) | Their fixes keep flowing to the task; a move of more than 300 m alerts the team ("person moved 450 m north"). |
| C3 | The citizen's phone goes silent | The team sees the last known position and its age; the task continues. |
| C4 | Team loses network | The team app queues everything and falls back to SMS through the gateway (same Wire v1). |
| C5 | Route for the team | Vehicle = road route avoiding blocks; boat = straight line over water. The app shows both distances. |

### D. On scene

| # | Case | Solution |
|---|---|---|
| D1 | Found and rescued | Team taps "Rescued n people" and picks where they are taken (shelter / hospital). The citizen is asked to confirm (rule 2). |
| D2 | Not found | Rule 4: "Can you see the team?", 10-minute wait, search or dismiss with reason. |
| D3 | More people than expected (neighbours without the app) | The team enters the extra count (and names if given). Reconciliation counts them as rescued without an app. |
| D4 | Boat full: 4 of 7 rescued | "Rescued 4 of 7": those 4 confirm or are checked in; the task stays open for the 3 left, top priority. |
| D5 | Person refuses to leave | Outcome "Refused evacuation": the SOS is closed, the person stays on WATCH, and officials see it. |
| D6 | Injured | Outcome "Taken to hospital" with the hospital (from the directory); the family sees it. |
| D7 | Wrong place | The citizen's "No: the team went to the wrong place" carries a fresh fix; the team gets it as an alert. |

### E. After

| # | Case | Solution |
|---|---|---|
| E1 | Dropped at a shelter | Check-in at that shelter is recorded for everyone rescued. That counts as confirmation, and the citizen app shows "Checked in at X". |
| E2 | No confirmation and no check-in | The task stays in *awaiting confirmation* (never silently removed). The detector does not recreate it. Any later packet from outside a shelter reopens it. |
| E3 | Family | Family members' apps show "Tanmay: rescued by Boat 3, taken to X" (existing family status). |
| E4 | A later NEED HELP | A new task linked to the old one ("2nd request"), top priority. |
| E5 | Audit | Every state change, message and dismissal reason is stored with time and who did it. |

### F. Messages

| # | Case | Solution |
|---|---|---|
| F1 | Citizen ↔ team ↔ command center | One thread per task; the command center sees every thread and can write in any. |
| F2 | Team ↔ command center only | A team channel ("need backup", "boat damaged", "need water for 20"). |
| F3 | Everyone in an area | Command center broadcast to all teams, or to all citizens inside a zone ("move to the upper floor"). |
| F4 | SMS cost and length | Quick replies are codes (one byte); free text up to 120 characters rides the Wire NOTE field. Citizens can message only while they are in an active task, at most one SMS a minute. |
| F5 | Privacy | A team sees names, needs, medical notes and phone numbers only for people in its own tasks, and only while the task is active. |

### G. Teams

| # | Case | Solution |
|---|---|---|
| G1 | Sign-in | Official creates a team (name, type boat / vehicle / foot, capacity, members) and gets a 6-character code for the app. Revoking the code signs the team out. |
| G2 | Availability | available / busy / off duty / needs backup, shown on the dashboard. |
| G3 | The team itself is in danger | A "Team SOS" button: highest-priority alert on the dashboard, with the team's location. |
| G4 | Battery | Location every 30 s only while a task is active, else every 5 min; slower on a low battery. |
| G5 | Shift change | Tasks can be handed to another team; the citizen is told (B5). |

### H. Failures

| # | Case | Solution |
|---|---|---|
| H1 | Gateway phone down | Several gateways on different operators (built); no receipt in 4 min → next gateway. |
| H2 | Server unreachable for a team | The team app keeps its tasks offline and syncs later; status changes queue with sequence numbers. |
| H3 | Same person in a cluster task and a zone sweep | The sweep lists them as "already assigned to Boat 3" and does not count them twice. |
| H4 | Replay mode (Michaung demo) | All times are server time, as everywhere else. |

## Protocol additions (Wire v1, backwards compatible)

- **Citizen uplink:** a RESCUE_REPLY field (yes / no / can't see team / cancel + reason code + people
  still there) and a MESSAGE flag (text in NOTE, task thread).
- **Citizen downlink:** sync state gains `t` = {task status, team name, distance, question to ask:
  `confirm` | `see_team`, last messages}. By SMS: `S2T` (one text: status, team, distance, question code)
  and plain-text messages.
- **Team app:** the same Wire uplink for its location; status changes and messages by data
  (`/api/team/...`, team token from the code) or SMS through the gateway (`S2 ` packets from the team's
  number, recognised as a team).
- **Keypad phones:** `YES`, `NO <reason number>`, `MSG <text>` to the gateway number.

## Build order (about 2 days)

**P0 (for the demo video):** task states + detector fix; teams + team codes on the dashboard; the citizen
app's assigned / on the way / confirm (Yes / No + reasons) / "can you see the team?"; the rescue team
app (sign in, task list, status buttons, navigation, location, dismiss after 10 min); task message
threads (team ↔ command center ↔ citizen); SMS for all of it; check-in at the drop-off shelter.

**P1 (if time allows, else pitch):** team suggestion by route, capacity / partial rescue, refused
evacuation and hospital outcomes, broadcasts, team SOS, keypad `MSG`, shift handover.
