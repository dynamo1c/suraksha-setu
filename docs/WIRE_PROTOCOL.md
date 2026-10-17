# Suraksha Wire v1: low-data link between the citizen app and the command center

In a cyclone the network is 2G, congested or gone. Wire v1 makes every message tiny and lets the
same bytes travel over any transport: an HTTP body when there is data, an SMS through the gateway
phone when there is none, and (later) LoRa or Bluetooth relays.

Reference code: `backend/app/core/wire.py` (codec), `backend/app/services/uplink.py` (server
logic), tests and fixed vectors in `backend/tests/test_wire.py`. The Flutter codec must produce
exactly the same bytes for the same input.

## Sizes (measured)

| Message | Old JSON | Wire v1 |
|---|---|---|
| 1 location fix | ~150 B + headers | 22 B |
| 6 queued fixes | ~900 B | 48 B |
| 20 queued fixes (5 h offline at 15 min) | ~2.2 KB | 132 B (one SMS = 175 base64 chars, split in 2 SMS) |
| Phone state (shelter + 1.7 km route + notice) | 2,413 B (`/me`) | 596 B, then **304 with no body** while unchanged |
| Route change over SMS | not possible | one SMS, `S2R ...` (~90 chars) |

## Uplink packet (phone to server)

Integers are LEB128 varints. Signed values are zigzag encoded first (`(n << 1) ^ (n >> 63)`).

```
u8      version            1
u8      flags              SOS=1  SAFE=2  AT_SHELTER=4  NOTE=8
varint  seq                per-phone counter, starts at 1; the server ignores seq <= last stored
varint  state_v            the `v` of the state the phone holds (0 = none)
varint  battery            0..100, 127 = unknown
varint  n                  number of fixes, oldest first (max 255)
fix 0:  varint t           seconds since 2020-01-01T00:00:00Z
        zigzag lat         round(lat * 100000)
        zigzag lon         round(lon * 100000)
fix i:  varint dt          seconds since fix i-1
        zigzag dlat, dlon  difference from fix i-1 (1e-5 degree = 1.1 m)
[AT_SHELTER] varint shelter_id     "I have reached the shelter"
[NOTE]       varint len, UTF-8     SOS message, at most 120 bytes
```

Test vector: seq 1, battery 42, state_v 0, fixes (2023-12-04T03:00Z, 12.9716, 80.2209) and
(+15 min, 12.9736, 80.2194) encode to base64url `AQABACoCsL-FO5CsngGUodMHhAeQA6sC`.

### Transports

- **HTTP:** `POST /api/citizens/up`, header `X-Citizen-Token`, body = the raw bytes
  (`Content-Type: application/octet-stream`) or base64url text.
- **SMS:** `S2 <base64url>` to the gateway number. The sender's phone number identifies the
  citizen. A long offline queue is split by `uplink_sms()`: each text is a complete packet with
  its own seq (a lost SMS only loses its own fixes); flags and the note ride on the last text.
- **Order of trying in the app:** data, then SMS, then keep it queued. A packet that went out
  by SMS and is later resent over data is dropped as a duplicate (same seq).

### Reply

```json
{"a": 7, "n": 300, "v": 408042833, "s": { ...state, only when the phone's state_v is stale... }}
```

- `a` acknowledged seq: the app deletes queued fixes up to it.
- `n` seconds until the next fix (`wire.next_ping_s`): 120 s for RESCUE, 300 s in a hazard
  zone or WATCH, 900 s otherwise, 1800 s once checked in or safe; x2 below 30 % battery and
  x3 below 15 %. `0` = no emergency, do not report location (privacy by design).
- `dup: true` when the packet was a resend.
- Over SMS the reply, if the state changed, is one `S2R` text (below).

## Downlink state (server to phone)

`GET /api/citizens/sync` (send `If-None-Match` with the last ETag; unchanged = 304, no body):

```json
{"tr": true, "e": {"id": 1, "n": "Cyclone Michaung", "k": "cyclone"},
 "sh": {"id": 12, "n": "Govt Hr Sec School, Velachery North", "la": 12.97852, "lo": 80.21863, "ph": null, "st": "open"},
 "r": {"d": 1734, "t": 1250, "p": "<encoded polyline>", "sn": ["Velachery Main Road"]},
 "nt": {"t": "ROUTE CHANGED: ...", "at": "..."}, "v": 408042833}
```

- `tr` tracking on (only during a declared emergency).
- `r.p` is the route as a Google encoded polyline, precision 5, points in lat,lon order.
- `v` is a CRC32 of the rest; the phone sends it back as `state_v`.

## Route update by SMS (`S2R`)

```
"S2R " + base64url( u8 version=1, varint shelter_id, varint distance_m / 10,
                     u8 reason, ASCII encoded polyline )
```

Reasons: 0 update, 1 road blocked, 2 road flooded, 3 shelter full, 4 shelter closed,
5 zone closed, 6 new shelter. The server simplifies the line (Douglas-Peucker, 10 m, then 20 m,
then 40 m ...) until the whole text fits in 160 characters, so the first and last points are
always exact. Phones last heard from by SMS get it automatically when their route changes
(gateway outbox), next to the plain-language message for the person.

## Why this design

- **One codec, any transport:** the bytes do not care whether they travel by HTTP, SMS or LoRa.
- **Delta + varint:** a person moves metres, not degrees, between fixes; deltas fit in 1-2 bytes.
- **Idempotent:** seq numbers make retries and data/SMS double delivery harmless.
- **State versioning:** the phone never downloads what it already has (304 / `state_v`).
- **Adaptive reporting:** the server tells each phone how often to report, so people at risk are
  tracked closely and everyone else saves battery.
