# Shelter workflow: fixed shelters, one-click opening, relief camps (18 Oct 2026)

## The official's workflow (what the user described)

1. **Draw the boundary** and declare the emergency.
2. **Open shelters for it** (the dashboard jumps straight to this step):
   - the area's **fixed official shelters** (pre-identified in peacetime) are listed with a switch
     each, and **Open all official shelters** does them in one click;
   - **any possible shelter** on the map (schools, colleges, halls: grey rings) opens with **one
     click**, with Undo;
   - **relief camps** (temporary, set up on the day) are marked with one click on the map, with a
     default name and capacity that can be edited later;
   - hospitals are never shelters: shown as small blue crosses, not clickable in this mode.
3. Allocation runs by itself after every change; the plan panel shows coverage: people tracked,
   placed, not placed, farther than 2 km.
4. When a live emergency ends: official shelters go back to standby, buildings and camps close.

## What was wrong

| Problem | Cause | Fix |
|---|---|---|
| Chennai shelters, roads and AI-risk corridors mixed into a Bangalore emergency | Nothing was scoped to the emergency's area: every open shelter in India counted | **Scope = the emergency boundary + 3 km.** Allocation, the Shelters tab, KPIs, map layers, road blocks, risk corridors and the phone's lists only use what is inside it |
| Red dots taken for shelters | Hospitals are red dots in the facility layer | Hospitals become small white dots with a blue cross ring; hidden in Add shelter mode |
| Clicking a building did not open it | It opened a form; another click was needed (hospitals are refused by design) | One click opens it, with Undo |
| No fixed shelters, no camps | Every shelter was just "open" or "closed" | Shelter `kind`: official / building / camp; status `standby` for fixed shelters waiting for an emergency |

## Data model

- `shelters.kind`: `official` (pre-identified, fixed), `building` (opened from the directory on the
  day), `camp` (temporary relief camp marked by an official).
- `shelters.status`: `standby` (official, waiting) | `open` | `closed`.
- `shelters.emergency_id`: the emergency a building/camp was opened for.
- In scope for an emergency = location within 3 km of its boundary.

## API

- `GET /api/shelters`: + `kind`, `emergency_id`, `in_scope` (true/false while an emergency is active).
- `POST /api/shelters`: + `kind` (default `camp`), `status` (default `open`), `facility_id`.
- `PATCH /api/shelters/{id}`: status `open | standby | closed`.
- `DELETE /api/shelters/{id}`: undo a building/camp opened by mistake (refused if anyone checked in).
- `POST /api/shelters/open-official`: open every standby official shelter inside the active scope.
- `GET /api/ops/shelter-plan`: the plan panel: official shelters in scope, open count and places,
  people tracked / placed / unplaced / farther than 2 km.
- `GET /api/roads`, `GET /api/roads/risk`: only inside the active scope.
- Citizen app: `/api/citizens/area` shelters carry `k` (kind) and `st` (status); in an emergency only
  open shelters in scope; with no emergency the official shelters near you (for preparedness).
  Sync state shelter carries `k`.

## Demo data

`scripts/seed_fixed_shelters.py` designates ~16 well-spread official shelters for Bangalore (schools,
colleges, halls from the directory, standby) so the demo shows a real fixed list. The 36 Chennai DEMO
shelters are the Chennai fixed list (kind official).

## Citizen app

- Emergency map and lists: only shelters open for this emergency; relief camps with a tent icon and
  "Relief camp (temporary)"; official vs opened building shown on the card.
- Normal mode: "Your nearest official shelter" on Home (from the home pin or last location) and an
  "Official shelters" layer on the map, so people know where to go before anything happens.

## Quality-of-life additions

- Declare jumps to the shelter step; the plan panel shows coverage so the official sees gaps.
- One-click open with Undo; hover cards say what a click will do.
- Shelters tab lists only this emergency's shelters, standby official ones first with switches.
