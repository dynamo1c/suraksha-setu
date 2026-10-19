# Declaring an emergency: one task, shelters first (18 Oct 2026)

The user's design: declaring is a task, not a button. The official draws the area, sees the area's
fixed (official) shelters and the possible buildings, assigns them, and only then declares. At the
moment of declaring every phone in the area gets its emergency AND its shelter in one update.

## What was wrong (analysis)

| Problem | Cause |
|---|---|
| Phones showed "emergency" with no shelter for minutes | Shelters were planned AFTER declaring; and nobody had a location yet (tracking only starts at declaration), so allocation had no one to place. A phone's first fix never re-ran allocation; someone had to press Rebalance. |
| A new, nearer shelter did not change the phone's shelter | The allocator keeps every still-valid assignment (no churn). Correct for small changes, wrong when a much closer shelter opens. |
| Red dots everywhere after an emergency ended | Ending closes the day's buildings / relief camps; closed shelters were still drawn (red). |
| "Close & rebalance", "Reopen & rebalance", "Rebalance all" | Engine words; allocation re-runs by itself after every change anyway. |
| Dashboard weather at street zoom = blue wash + dashes | A 3-degree (~330 km) field means nothing at zoom 14; it covered the map at every zoom. |
| App weather layer misplaced / covering names | Image rows were linear in latitude but MapLibre stretches an image in Mercator (about 1 degree off over India); a hard rectangle (Tibet, open sea); drawn above the place names; same opacity at every zoom. |

## The workflow (built)

1. **Area**: Declare emergency, draw the boundary (corners / freehand / along a line), name and kind.
2. **Shelters**: `POST /api/ops/shelter-plan/preview {zone}` lists, for that drawn area (+3 km):
   the official shelters (all switched ON by default), the best buildings inside it (schools,
   colleges, halls; never hospitals) and the registered households whose home pin is inside.
   On the map: click a green-ringed official shelter to switch it, a grey building to add it, an
   empty spot to add a relief camp. A coverage bar shows places chosen vs people registered there.
   Nothing is written to the database yet.
3. **Declare**: `POST /api/emergencies {name, kind, zone, shelters: {official, facilities, camps}}`
   in one go: emergency row, shelters opened / created, allocation run BEFORE the declaration is
   published, then the S2E SMS. Phones long-polling get emergency + shelter + route in their first state.

Who can be placed at the moment of declaring: people with a **home pin** given at registration
(with consent). Location tracking still starts only at declaration (privacy promise unchanged);
the home pin is something the citizen typed in themselves. Everyone else is placed seconds after
their phone's first fix: a fix from a household with no assignment yet triggers allocation
(debounced 2 s, so 100 phones arriving together cause one run).

## Allocation rule change

A household keeps its shelter unless it closed, filled, became unsafe or unreachable, **or a
shelter at least 40 % and 500 m closer has room** (`allocator.MOVE_SAVING`, `MOVE_MIN_M`). The
phone shows "ROUTE CHANGED: a closer shelter opened ..." and redraws the route.

## Map clean-up

- Closed shelters are not drawn (still listed under Shelters with the Closed filter).
- No emergency: only official shelters, as white discs with a green ring (standby), small.
- Shelter card: "Close shelter" / "Reopen shelter"; one "Re-run allocation" in the Shelters tab.
- Weather field fades out from zoom 7 to 9 (dashboard and app); trails stop above zoom 9. Picking
  a weather layer on the app zooms out to the region.
- App: rows in Mercator, India mask (fades out over Tibet / far sea), under the place names.

## Later (not built)

- A "warning" stage before declaring: alert + offline pack download, no tracking.
- Shelter in-charge phone: live head count + supplies from the shelter itself.
- S2E SMS carrying the assigned shelter for phones with no data at all.
- Drill mode: declare a practice emergency that only test phones see.
