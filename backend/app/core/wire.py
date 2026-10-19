"""Suraksha Wire v1: the low-data link between the citizen app and the command center.

Why: in a cyclone the network is 2G, congested or gone. A JSON ping is ~150 bytes plus HTTP
headers; a queue of 20 offline pings is ~3 KB. Wire v1 packs the same 20 fixes in ~130 bytes,
small enough for ONE SMS (base64url, 7-bit safe) when there is no data at all, and makes every
transport carry the same bytes: HTTP body, SMS text, later LoRa or BLE relays.

Uplink packet (phone -> server), all integers are LEB128 varints, signed ones zigzag-encoded:
    u8      version (=1)
    u8      flags   SOS=1, SAFE=2, AT_SHELTER=4, NOTE=8, REPORT=16
    varint  seq          per-phone counter; the server drops anything <= the last seq it stored
    varint  state_v      the downlink state version the phone holds (0 = none): if the server's
                         differs, the reply carries the new state, so one round trip does both
    varint  battery      0..100, 127 = unknown
    varint  n            number of fixes (0..255), oldest first
    first fix:  varint t (seconds since 2020-01-01 UTC), zigzag lat*1e5, zigzag lon*1e5
    next fixes: varint dt, zigzag dlat, zigzag dlon   (deltas from the previous fix)
    [AT_SHELTER] varint shelter_id                 "I have reached the shelter"
    [NOTE]       varint len + UTF-8 bytes (<= 120)  SOS message
    [REPORT]     u8 kind + varint people            "I see a flooded road / landslide / ..." at the last fix
1e-5 degree = 1.1 m. A fix 15 min / 300 m after the previous one costs ~6 bytes.

Downlink state (server -> phone) is compact JSON (gzip + ETag on HTTP, see http_cache.py):
route geometry as an encoded polyline (precision 5, the Google format, ~5x smaller than
GeoJSON). Over SMS it becomes one "S2R" text: shelter id, distance, a reason code and a route
simplified until the whole text fits in 160 characters.

An emergency alert by SMS is one "S2E" text (emergency id, kind, name): the app switches to
emergency mode with no data at all.

Pure functions, no I/O: the Kotlin app (android/.../wire/Wire.kt) implements the same codec (test vectors in
docs/WIRE_PROTOCOL.md and tests/test_wire.py keep both sides honest).
"""
from __future__ import annotations

import base64
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional, Sequence

VERSION = 1
EPOCH = datetime(2020, 1, 1, tzinfo=timezone.utc)   # before every archive replay (Michaung is 2023)
SCALE = 100_000                    # 1e-5 degree
SMS_UP_PREFIX = "S2 "              # uplink packet in an SMS:  "S2 <base64url>"
SMS_DOWN_PREFIX = "S2R "           # route update in an SMS:   "S2R <base64url>"
SMS_EMERGENCY_PREFIX = "S2E "      # emergency declared:       "S2E <base64url>"
SMS_ACK_PREFIX = "S2A "            # "your SMS packet arrived":  "S2A <base64url>"
SMS_MAX = 160
MAX_FIXES = 255
MAX_NOTE = 120

F_SOS, F_SAFE, F_AT_SHELTER, F_NOTE, F_REPORT = 1, 2, 4, 8, 16
MAX_PEOPLE = 10_000
MAX_EM_NAME = 40
BATTERY_UNKNOWN = 127

# Why a route changed, as one byte on the wire (the app shows the text in the local language).
REASONS = {0: "update", 1: "road blocked", 2: "road flooded", 3: "shelter full", 4: "shelter closed",
           5: "zone closed", 6: "new shelter"}
REASON_CODES = {v: k for k, v in REASONS.items()}

# What a citizen reports seeing (REPORT flag), one byte on the wire.
REPORT_KINDS = {1: "flooded_road", 2: "landslide", 3: "tree_obstacle", 4: "building_collapse", 5: "fire",
                6: "live_wire", 7: "people_trapped", 8: "other"}
REPORT_CODES = {v: k for k, v in REPORT_KINDS.items()}

# Emergency kind in an "S2E" text.
EMERGENCY_KINDS = {0: "other", 1: "cyclone", 2: "flood", 3: "landslide"}
EMERGENCY_CODES = {v: k for k, v in EMERGENCY_KINDS.items()}


class WireError(ValueError):
    pass


# ---------- primitives ----------

def zigzag(n: int) -> int:
    return (n << 1) ^ (n >> 63) if n < 0 else n << 1


def unzigzag(z: int) -> int:
    return (z >> 1) ^ -(z & 1)


def put_varint(out: bytearray, n: int) -> None:
    if n < 0:
        raise WireError("varint must be >= 0")
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return


class Reader:
    def __init__(self, data: bytes):
        self.data, self.i = data, 0

    def u8(self) -> int:
        if self.i >= len(self.data):
            raise WireError("packet ends early")
        b = self.data[self.i]
        self.i += 1
        return b

    def varint(self) -> int:
        n = shift = 0
        while True:
            b = self.u8()
            n |= (b & 0x7F) << shift
            if not b & 0x80:
                return n
            shift += 7
            if shift > 63:
                raise WireError("varint too long")

    def svarint(self) -> int:
        return unzigzag(self.varint())

    def take(self, k: int) -> bytes:
        if self.i + k > len(self.data):
            raise WireError("packet ends early")
        b = self.data[self.i:self.i + k]
        self.i += k
        return b


def b64e(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")


def b64d(s: str) -> bytes:
    s = s.strip()
    try:
        return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))
    except (ValueError, TypeError) as e:
        raise WireError(f"bad base64: {e}") from None


# ---------- uplink ----------

@dataclass
class Fix:
    at: datetime
    lat: float
    lon: float


@dataclass
class Uplink:
    seq: int
    fixes: list[Fix] = field(default_factory=list)
    battery_pct: Optional[int] = None
    sos: bool = False
    safe: bool = False
    at_shelter: Optional[int] = None
    note: str = ""
    state_v: int = 0
    report: Optional[int] = None        # REPORT_KINDS code (1..8): "I see ..." at the last fix
    report_people: int = 0              # people affected / trapped (0 = not given)


def _secs(t: datetime) -> int:
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return max(0, round((t - EPOCH).total_seconds()))


def encode_uplink(u: Uplink) -> bytes:
    fixes = sorted(u.fixes, key=lambda f: f.at)[-MAX_FIXES:]
    note = u.note.encode("utf-8")[:MAX_NOTE] if u.note else b""
    flags = (F_SOS if u.sos else 0) | (F_SAFE if u.safe else 0) | (F_AT_SHELTER if u.at_shelter else 0) | (F_NOTE if note else 0)         | (F_REPORT if u.report else 0)
    out = bytearray([VERSION, flags])
    put_varint(out, u.seq)
    put_varint(out, u.state_v)
    put_varint(out, BATTERY_UNKNOWN if u.battery_pct is None else max(0, min(100, int(u.battery_pct))))
    put_varint(out, len(fixes))
    pt = pa = po = 0
    for i, f in enumerate(fixes):
        t, a, o = _secs(f.at), round(f.lat * SCALE), round(f.lon * SCALE)
        if i == 0:
            put_varint(out, t)
            put_varint(out, zigzag(a))
            put_varint(out, zigzag(o))
        else:
            put_varint(out, max(0, t - pt))
            put_varint(out, zigzag(a - pa))
            put_varint(out, zigzag(o - po))
        pt, pa, po = t, a, o
    if u.at_shelter:
        put_varint(out, u.at_shelter)
    if note:
        put_varint(out, len(note))
        out += note
    if u.report:
        out.append(u.report & 0xFF)
        put_varint(out, max(0, min(MAX_PEOPLE, int(u.report_people))))
    return bytes(out)


def decode_uplink(data: bytes) -> Uplink:
    r = Reader(data)
    if r.u8() != VERSION:
        raise WireError("unknown version")
    flags = r.u8()
    seq, state_v, batt, n = r.varint(), r.varint(), r.varint(), r.varint()
    if n > MAX_FIXES:
        raise WireError("too many fixes")
    fixes: list[Fix] = []
    t = a = o = 0
    for i in range(n):
        if i == 0:
            t, a, o = r.varint(), r.svarint(), r.svarint()
        else:
            t, a, o = t + r.varint(), a + r.svarint(), o + r.svarint()
        lat, lon = a / SCALE, o / SCALE
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise WireError("fix out of range")
        fixes.append(Fix(datetime.fromtimestamp(EPOCH.timestamp() + t, tz=timezone.utc), lat, lon))
    shelter = r.varint() if flags & F_AT_SHELTER else None
    note = ""
    if flags & F_NOTE:
        k = r.varint()
        if k > MAX_NOTE:
            raise WireError("note too long")
        note = r.take(k).decode("utf-8", errors="replace")
    report, people = None, 0
    if flags & F_REPORT:
        report, people = r.u8(), r.varint()
        if report == 0 or people > MAX_PEOPLE:
            raise WireError("bad report")
    return Uplink(seq=seq, fixes=fixes, battery_pct=None if batt == BATTERY_UNKNOWN else min(batt, 100),
                  sos=bool(flags & F_SOS), safe=bool(flags & F_SAFE), at_shelter=shelter, note=note, state_v=state_v,
                  report=report, report_people=people)


def uplink_sms(u: Uplink) -> list[str]:
    """One or more SMS texts carrying the packet. Older fixes go first; each text stands alone
    (own seq), so a lost SMS only loses its own fixes."""
    texts, fixes, seq = [], sorted(u.fixes, key=lambda f: f.at), u.seq
    while True:
        k = len(fixes)
        while k > 1 and len(SMS_UP_PREFIX + b64e(encode_uplink(_part(u, fixes[:k], seq, last=k == len(fixes))))) > SMS_MAX:
            k -= 1
        texts.append(SMS_UP_PREFIX + b64e(encode_uplink(_part(u, fixes[:k], seq, last=k == len(fixes)))))
        fixes, seq = fixes[k:], seq + 1
        if not fixes:
            return texts


def _part(u: Uplink, fixes: list[Fix], seq: int, last: bool) -> Uplink:
    # Flags, the note and a report ride on the last text only (the newest state).
    return Uplink(seq=seq, fixes=fixes, battery_pct=u.battery_pct, state_v=u.state_v,
                  sos=u.sos and last, safe=u.safe and last, at_shelter=u.at_shelter if last else None,
                  note=u.note if last else "", report=u.report if last else None,
                  report_people=u.report_people if last else 0)


# ---------- polyline (Google encoded polyline algorithm, precision 5) ----------

def encode_polyline(coords: Sequence[Sequence[float]]) -> str:
    """coords as [lon, lat] (GeoJSON order); the string is in the standard lat,lon order."""
    out, pa, po = [], 0, 0
    for lon, lat in coords:
        a, o = round(lat * SCALE), round(lon * SCALE)
        for d in (a - pa, o - po):
            v = ~(d << 1) if d < 0 else d << 1
            while v >= 0x20:
                out.append(chr((0x20 | (v & 0x1F)) + 63))
                v >>= 5
            out.append(chr(v + 63))
        pa, po = a, o
    return "".join(out)


def decode_polyline(s: str) -> list[list[float]]:
    coords, i, a, o = [], 0, 0, 0
    while i < len(s):
        vals = []
        for _ in range(2):
            shift = result = 0
            while True:
                if i >= len(s):
                    raise WireError("polyline ends early")
                b = ord(s[i]) - 63
                i += 1
                result |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
            vals.append(~(result >> 1) if result & 1 else result >> 1)
        a, o = a + vals[0], o + vals[1]
        coords.append([o / SCALE, a / SCALE])
    return coords


def simplify(coords: Sequence[Sequence[float]], tol_m: float) -> list[list[float]]:
    """Douglas-Peucker on [lon, lat] points with a tolerance in metres (local flat projection)."""
    pts = [list(p) for p in coords]
    if len(pts) <= 2:
        return pts
    lat0 = math.radians(sum(p[1] for p in pts) / len(pts))
    kx, ky = 111_320 * math.cos(lat0), 110_540
    xy = [(p[0] * kx, p[1] * ky) for p in pts]

    def dist(p, a, b):
        (x, y), (x1, y1), (x2, y2) = p, a, b
        dx, dy = x2 - x1, y2 - y1
        if dx == dy == 0:
            return math.hypot(x - x1, y - y1)
        t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy)))
        return math.hypot(x - x1 - t * dx, y - y1 - t * dy)

    keep, stack = {0, len(pts) - 1}, [(0, len(pts) - 1)]
    while stack:
        i, j = stack.pop()
        k, dmax = 0, -1.0
        for q in range(i + 1, j):
            d = dist(xy[q], xy[i], xy[j])
            if d > dmax:
                k, dmax = q, d
        if dmax > tol_m:
            keep.add(k)
            stack += [(i, k), (k, j)]
    return [pts[i] for i in sorted(keep)]


# ---------- downlink over SMS ----------

@dataclass
class RouteSms:
    shelter_id: int
    distance_m: int
    reason: str
    coords: list[list[float]]          # [lon, lat], possibly simplified


def route_sms(shelter_id: int, distance_m: float, reason: str, coords: Sequence[Sequence[float]]) -> str:
    """'S2R <base64url>' that fits one SMS: the route is simplified (10 m, 20 m, 40 m ...) until it does."""
    tol = 10.0
    while True:
        line = simplify(coords, tol) if coords else []
        out = bytearray([VERSION])
        put_varint(out, shelter_id)
        put_varint(out, max(0, round(distance_m / 10)))
        out.append(REASON_CODES.get(reason, 0))
        out += encode_polyline(line).encode("ascii")
        text = SMS_DOWN_PREFIX + b64e(bytes(out))
        if len(text) <= SMS_MAX or len(line) <= 2:
            return text[:SMS_MAX] if len(line) <= 2 and len(text) > SMS_MAX else text
        tol *= 2


def parse_route_sms(text: str) -> RouteSms:
    if not text.startswith(SMS_DOWN_PREFIX):
        raise WireError("not a route SMS")
    r = Reader(b64d(text[len(SMS_DOWN_PREFIX):]))
    if r.u8() != VERSION:
        raise WireError("unknown version")
    sid, dist, code = r.varint(), r.varint() * 10, r.u8()
    return RouteSms(sid, dist, REASONS.get(code, "update"), decode_polyline(r.take(len(r.data) - r.i).decode("ascii")))


# ---------- emergency declared, by SMS ----------

@dataclass
class EmergencySms:
    emergency_id: int
    kind: str
    name: str


def emergency_sms(emergency_id: int, kind: str, name: str) -> str:
    """'S2E <base64url>': u8 version, varint emergency id, u8 kind, ASCII name (<= 40 bytes)."""
    out = bytearray([VERSION])
    put_varint(out, emergency_id)
    out.append(EMERGENCY_CODES.get(kind, 0))
    out += ascii_name(name).encode("ascii")[:MAX_EM_NAME]
    return SMS_EMERGENCY_PREFIX + b64e(bytes(out))


_PUNCT = str.maketrans({"–": "-", "—": "-", "‘": "'", "’": "'", "“": '"', "”": '"', "…": "..."})


def ascii_name(name: str) -> str:
    """Names in an S2E SMS are 7-bit: dashes and quotes become their ASCII forms, accents are
    dropped (e.g. "Wayanad landslides – Kerala" -> "Wayanad landslides - Kerala"), anything
    else that has no ASCII form is left out instead of turning into "?"."""
    import unicodedata
    s = unicodedata.normalize("NFKD", name.translate(_PUNCT))
    return "".join(ch for ch in s if ord(ch) < 128)


def parse_emergency_sms(text: str) -> EmergencySms:
    if not text.startswith(SMS_EMERGENCY_PREFIX):
        raise WireError("not an emergency SMS")
    r = Reader(b64d(text[len(SMS_EMERGENCY_PREFIX):]))
    if r.u8() != VERSION:
        raise WireError("unknown version")
    eid, code = r.varint(), r.u8()
    return EmergencySms(eid, EMERGENCY_KINDS.get(code, "other"), r.take(len(r.data) - r.i).decode("ascii", errors="replace"))


# ---------- delivery receipt for an SMS uplink ----------

@dataclass
class AckSms:
    seq: int
    flags: int              # the flags of the packet that arrived (SOS / SAFE / AT_SHELTER / REPORT)


def ack_sms(seq: int, flags: int) -> str:
    """'S2A <base64url>': u8 version, varint seq, u8 flags. Sent back by the gateway when an SMS
    packet carrying a flag (help, safe, arrived, report) reached the server, so the phone can show
    "delivered" and stop worrying; plain location texts get no receipt (it would double the SMS)."""
    out = bytearray([VERSION])
    put_varint(out, seq)
    out.append(flags & 0xFF)
    return SMS_ACK_PREFIX + b64e(bytes(out))


def parse_ack_sms(text: str) -> AckSms:
    if not text.startswith(SMS_ACK_PREFIX):
        raise WireError("not an ack SMS")
    r = Reader(b64d(text[len(SMS_ACK_PREFIX):]))
    if r.u8() != VERSION:
        raise WireError("unknown version")
    return AckSms(r.varint(), r.u8())


# ---------- how often a phone should report ----------

def next_ping_s(status: str, in_hazard: bool, checked_in: bool, battery_pct: Optional[int]) -> int:
    """Server-recommended interval for the next fix. People at risk report often; people safe in a
    shelter barely at all; a low battery stretches every interval (a dead phone reports nothing)."""
    if checked_in or status == "SAFE":
        s = 1800
    elif status == "RESCUE":
        s = 120
    elif status == "WATCH" or in_hazard:
        s = 300
    else:
        s = 900
    if battery_pct is not None and battery_pct < 15:
        s *= 3
    elif battery_pct is not None and battery_pct < 30:
        s *= 2
    return s
