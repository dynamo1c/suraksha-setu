"""Inbound SMS (from the Android gateway phone) and field sensors (via the LoRa gateway)."""
from __future__ import annotations

import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import models as m
from ..config import settings
from ..core import sms, wire
from ..core import stranded as st
from ..core.allocator import UNSAFE_HAZARD
from ..db import get_db
from ..services import clock, engine, jobs, live, rescue, uplink
from ..services.geom import circle_wkt, point_wkt, to_latlon
from .common import OFFICIAL, rebalance_in_background

router = APIRouter(prefix="/api", tags=["gateways"])


# ---------- SMS ----------

class SmsIn(BaseModel):
    from_number: str
    body: str
    secret: str
    received_at: Optional[datetime] = None


def _normalise(number: str) -> str:
    digits = re.sub(r"\D", "", number)
    return digits[-10:]


def _shelter_line(s: m.Shelter) -> str:
    phone = f" ph {s.contact_phone}" if s.contact_phone else ""
    return f"{s.name}, {s.address}{phone}"[:120]


@router.post("/sms/inbound")
def sms_inbound(body: SmsIn, db: Session = Depends(get_db)):
    if not secrets.compare_digest(body.secret, settings.sms_gateway_secret):
        raise HTTPException(403)
    phone = _normalise(body.from_number)
    if body.body.strip().startswith(wire.SMS_UP_PREFIX):
        # Two Wire texts that arrived together may be joined into one body: handle each.
        # ("S2 " cannot occur inside a packet: base64url has no spaces.)
        parts = ["S2 " + p.strip() for p in body.body.strip().split("S2 ") if p.strip()]
        if len(parts) > 1:
            outs = [_wire_sms(SmsIn(from_number=body.from_number, body=p, secret=body.secret), phone, db) for p in parts]
            out = dict(outs[-1])
            out["replies"] = [r for o in outs for r in o.get("replies", [])]
            out["reply"] = out["replies"][0] if out["replies"] else None
            return out
        return _wire_sms(body, phone, db)
    cmd = sms.parse(body.body)
    em = engine.active_emergency(db)
    c = db.scalars(select(m.Citizen).where(m.Citizen.phone == phone)).first()
    if c is not None:
        c.last_via = "sms"
        # YES / NO <text> / MSG <text> from a keypad phone whose rescue is going on
        answer = rescue.keypad_reply(db, c, em, body.body)
        if answer is not None:
            db.add(m.SmsLog(at=clock.now(), phone=phone, body=body.body[:320], kind="RESCUE", reply=answer, citizen_id=c.id))
            db.commit()
            live.publish("sms", {"kind": "RESCUE", "phone": phone})
            return {"kind": "RESCUE", "reply": answer, "replies": [answer]}

    # Feature-phone users may never have registered: create a minimal record so they can be tracked.
    if c is None and cmd.kind in {"HELP", "SAFE", "SHELTER", "PING"}:
        pin = cmd.pincode or (re.search(r"\b\d{6}\b", cmd.text).group(0) if re.search(r"\b\d{6}\b", cmd.text) else None)
        c = m.Citizen(name=f"SMS {phone[-4:]}", phone=phone, token=secrets.token_urlsafe(32),
                      smartphone=False, home_pincode=pin)
        db.add(c)
        db.commit()

    shelter_line = None
    if cmd.kind == "PING" and c and em:
        engine.record_ping(db, em, c, cmd.lat, cmd.lon, cmd.battery_pct, cmd.sent_at, "sms")
        live.publish("ping_sms", {"citizen_id": c.id})
    elif cmd.kind == "HELP" and c:
        c.sos_at, c.sos_note = clock.now(), f"[SMS] {cmd.text}"
        db.commit()
        jobs.detect_soon()
        live.publish("sos", {"citizen_id": c.id, "name": c.name, "phone": phone, "note": cmd.text, "via": "sms"})
    elif cmd.kind == "SAFE" and c:
        c.marked_safe_at = clock.now()
        db.commit()
        live.publish("safe", {"citizen_id": c.id, "via": "sms"})
    elif cmd.kind == "SHELTER" and cmd.pincode:
        shelter_line = _shelter_for_pin(db, em, cmd.pincode)
    elif cmd.kind == "STATUS" and c and em:
        a = engine.assignment_for(db, em, c)
        if a and a.shelter_id:
            shelter_line = _shelter_line(db.get(m.Shelter, a.shelter_id))

    located = c is not None and cmd.kind == "HELP" and _located(db, em, c)
    reply = sms.reply_for(cmd, shelter_line, located=located or cmd.kind != "HELP")
    db.add(m.SmsLog(at=clock.now(), phone=phone, body=body.body[:320], kind=cmd.kind[:10],
                    reply=reply[:320] if reply else None, citizen_id=c.id if c else None))
    db.commit()
    live.publish("sms", {"kind": cmd.kind, "phone": phone})
    return {"kind": cmd.kind, "reply": reply, "replies": [reply] if reply else []}


def _located(db: Session, em, c: m.Citizen) -> bool:
    """Do we know where this person is: their own fix, a household member's fix (same emergency), or a home pin?"""
    if c.home_lat is not None:
        return True
    if em is None:
        return False
    ids = [c.id] + ([x for x in db.scalars(select(m.Citizen.id).where(m.Citizen.group_id == c.group_id)).all()]
                    if c.group_id else [])
    return db.scalar(select(m.Ping.id).where(m.Ping.emergency_id == em.id, m.Ping.citizen_id.in_(ids)).limit(1)) is not None


def _shelter_for_pin(db: Session, em, pin: str) -> Optional[str]:
    """SHELTER <pincode>: an open shelter with that PIN code; else the open shelter nearest to where the
    registered people of that PIN code live (PIN areas have no official centre). Never one inside a
    HIGH / SEVERE zone if there is another."""
    zones = engine.hazard_zones(db, em) if em else []

    def unsafe(s: m.Shelter) -> bool:
        z = st.hazard_at(to_latlon(s.location), zones)
        return bool(z and z.severity >= UNSAFE_HAZARD)
    options = db.scalars(select(m.Shelter).where(m.Shelter.pincode == pin, m.Shelter.status == "open")).all()
    if options:
        return _shelter_line(min(options, key=lambda s: (unsafe(s), -s.capacity, s.id)))
    homes = db.execute(select(func.avg(m.Citizen.home_lat), func.avg(m.Citizen.home_lon))
                       .where(m.Citizen.home_pincode == pin, m.Citizen.home_lat.is_not(None))).one()
    if homes[0] is None:
        return None
    centre = (float(homes[0]), float(homes[1]))
    near = [s for s in db.scalars(select(m.Shelter).where(m.Shelter.status == "open")).all()]
    if not near:
        return None
    from ..core.geo import haversine_m
    best = min(near, key=lambda s: (unsafe(s), haversine_m(centre, to_latlon(s.location))))
    if haversine_m(centre, to_latlon(best.location)) > 15_000:
        return None
    return _shelter_line(best)


def _team_sms(db: Session, mem: m.TeamMember, u: wire.Uplink, body: str) -> dict:
    """A rescue team phone with no data: its packet goes to the team handler. A receipt comes back for
    an action or a message, and any refusal ("wait for a reply: 6 min left") as a message."""
    out = rescue.team_uplink(db, mem, u, "sms")
    replies = []
    if u.action or u.msg:
        replies.append(wire.ack_sms(u.seq, (wire.F_ACTION if u.action else 0) | (wire.F_MSG if u.msg else 0)))
    for e in out.get("e", []):
        replies.append(wire.msg_sms(u.action_task or u.msg_task, 0, "cc", "System", f"Not done: {e}"))
    db.add(m.SmsLog(at=clock.now(), phone=mem.phone, body=body[:320], kind="TEAM", reply=" | ".join(replies)[:320] or None))
    db.commit()
    live.publish("sms", {"kind": "TEAM", "phone": mem.phone})
    return {"kind": "TEAM", "reply": replies[0] if replies else None, "replies": replies, "ack": out["a"]}


def _wire_sms(body: SmsIn, phone: str, db: Session) -> dict:
    """A Wire v1 packet sent by the app as SMS ("S2 <base64url>") when it has no data at all.
    The reply (sent back by the gateway phone) is a one-SMS route update, only if it changed."""
    c = uplink.citizen_by_phone(db, phone)
    try:
        u = wire.decode_uplink(wire.b64d(body.body.strip()[len(wire.SMS_UP_PREFIX.strip()):]))
    except wire.WireError as e:
        u, kind, err = None, "BADWIRE", str(e)
    else:
        kind, err = "WIRE", None
        mem = db.scalars(select(m.TeamMember).where(m.TeamMember.phone == phone, m.TeamMember.revoked.is_(False))
                         .order_by(m.TeamMember.id.desc())).first()
        if mem is not None:                              # a rescue team's phone, not a citizen's
            return _team_sms(db, mem, u, body.body)
    out = uplink.handle(db, c, u, source="sms") if (u and c) else None
    replies = []
    # A receipt for anything that matters (help, safe, arrived, report), also for a resent duplicate,
    # so the phone can show "delivered". Plain location texts get none: it would double the SMS.
    flags = (wire.F_SOS if u and u.sos else 0) | (wire.F_SAFE if u and u.safe else 0) \
        | (wire.F_AT_SHELTER if u and u.at_shelter else 0) | (wire.F_REPORT if u and u.report else 0) \
        | (wire.F_REPLY if u and u.reply else 0) | (wire.F_MSG if u and u.msg else 0)
    if out and flags:
        replies.append(wire.ack_sms(u.seq, flags))
    if out and "s" in out and out["s"].get("sh") and out["s"].get("r"):
        st_, r = out["s"], out["s"]["r"]
        text = wire.route_sms(st_["sh"]["id"], r["d"], "update", wire.decode_polyline(r["p"]))
        # A phone on SMS cannot tell the server it already has this route (its state_v only updates
        # over data), so the same route would go back after every text: send it again only when it
        # changed, or after an hour in case the earlier one was lost.
        hour_ago = clock.now() - timedelta(hours=1)
        same = db.scalar(select(m.SmsLog.id).where(m.SmsLog.citizen_id == c.id, m.SmsLog.at >= hour_ago,
                                                   m.SmsLog.reply.contains(text)).limit(1))
        if same is None:
            replies.append(text)
    db.add(m.SmsLog(at=clock.now(), phone=phone, body=body.body[:320], kind=kind, reply=" | ".join(replies)[:320] or None,
                    citizen_id=c.id if c else None))
    db.commit()
    live.publish("sms", {"kind": kind, "phone": phone})
    if c is None:
        return {"kind": kind, "reply": None, "replies": [], "error": "unknown phone: register in the app first"}
    return {"kind": kind, "reply": replies[0] if replies else None, "replies": replies, "error": err,
            "ack": out["a"] if out else None}


# ---------- field sensors ----------

class NodeIn(BaseModel):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,20}$")
    name: str = ""
    lat: float
    lon: float
    flood_threshold_cm: float = 30
    road_block_radius_m: float = 60


class ReadingIn(BaseModel):
    node_id: str
    water_cm: float
    battery_v: Optional[float] = None
    rssi: Optional[int] = None
    secret: str


CLEAR_RATIO = 0.7   # hysteresis: clear only once water drops below 70 % of the threshold


@router.post("/sensors/nodes", dependencies=OFFICIAL)
def register_node(body: NodeIn, db: Session = Depends(get_db)):
    n = db.get(m.SensorNode, body.id) or m.SensorNode(id=body.id)
    n.name, n.location = body.name, point_wkt(body.lat, body.lon)
    n.flood_threshold_cm, n.road_block_radius_m = body.flood_threshold_cm, body.road_block_radius_m
    db.add(n)
    db.commit()
    return {"ok": True}


@router.get("/sensors")
def list_nodes(db: Session = Depends(get_db)):
    out = []
    for n in db.scalars(select(m.SensorNode)).all():
        last = db.scalars(select(m.SensorReading).where(m.SensorReading.node_id == n.id)
                          .order_by(m.SensorReading.at.desc())).first()
        lat, lon = to_latlon(n.location)
        block = db.get(m.RoadBlock, n.road_block_id) if n.road_block_id else None
        out.append({"id": n.id, "name": n.name, "lat": lat, "lon": lon, "threshold_cm": n.flood_threshold_cm,
                    "water_cm": last.water_cm if last else None, "battery_v": last.battery_v if last else None,
                    "rssi": last.rssi if last else None, "at": last.at if last else None,
                    "road_status": block.status if block else "clear"})
    return out


@router.post("/sensors/readings")
def sensor_reading(body: ReadingIn, bg: BackgroundTasks, db: Session = Depends(get_db)):
    if not secrets.compare_digest(body.secret, settings.sensor_secret):
        raise HTTPException(403)
    n = db.get(m.SensorNode, body.node_id)
    if not n:
        raise HTTPException(404, "unknown sensor node; register it first")
    db.add(m.SensorReading(node_id=n.id, water_cm=body.water_cm, battery_v=body.battery_v,
                           rssi=body.rssi, at=clock.now()))

    block = db.get(m.RoadBlock, n.road_block_id) if n.road_block_id else None
    changed = None
    if body.water_cm >= n.flood_threshold_cm and (block is None or block.status == "cleared"):
        if block is None:
            lat, lon = to_latlon(n.location)
            block = m.RoadBlock(area=circle_wkt(lat, lon, n.road_block_radius_m), source="sensor",
                                note=f"Sensor {n.id}: water {body.water_cm:.0f} cm", created_at=clock.now())
            db.add(block)
            db.flush()
            n.road_block_id = block.id
        block.status, block.updated_at = "flooded", clock.now()
        block.note = f"Sensor {n.id}: water {body.water_cm:.0f} cm"
        changed = "flooded"
    elif block is not None and block.status == "flooded" and body.water_cm < n.flood_threshold_cm * CLEAR_RATIO:
        block.status, block.updated_at = "cleared", clock.now()
        changed = "cleared"
    db.commit()

    live.publish("sensor", {"node_id": n.id, "water_cm": body.water_cm, "road": changed})
    if changed:
        live.publish("road", {"id": block.id, "status": block.status, "source": "sensor"})
        bg.add_task(rebalance_in_background, f"sensor {n.id}: road {changed}")
    return {"ok": True, "road": changed}


# ---------- demo helpers for the dashboard (official passcode; secrets stay on the server) ----------

class DemoSmsIn(BaseModel):
    from_number: str = Field(min_length=6, max_length=20)
    body: str = Field(min_length=1, max_length=320)


@router.post("/ops/demo/sms", dependencies=OFFICIAL)
def demo_sms(body: DemoSmsIn, db: Session = Depends(get_db)):
    """'Send demo SMS' on the dashboard: exactly the gateway phone's path, without exposing its secret."""
    return sms_inbound(SmsIn(from_number=body.from_number, body=body.body,
                             secret=settings.sms_gateway_secret), db)


# A demo water-level node on Velachery Main Road (flooded in 2015 and 2023).
DEMO_NODE = {"id": "DEMO-SN1", "name": "Velachery Main Rd subway (demo node)", "lat": 12.9878, "lon": 80.22307}


class DemoSensorIn(BaseModel):
    node_id: Optional[str] = None                # default: the demo node, created on first use
    water_cm: float = Field(ge=0, le=500)


@router.post("/ops/demo/sensor", dependencies=OFFICIAL)
def demo_sensor(body: DemoSensorIn, bg: BackgroundTasks, db: Session = Depends(get_db)):
    """'Simulate spike / reset' on the dashboard: one reading through the normal LoRa-gateway path."""
    nid = body.node_id or DEMO_NODE["id"]
    if not db.get(m.SensorNode, nid):
        if body.node_id:
            raise HTTPException(404, "unknown sensor node")
        db.add(m.SensorNode(id=nid, name=DEMO_NODE["name"], location=point_wkt(DEMO_NODE["lat"], DEMO_NODE["lon"])))
        db.commit()
    return sensor_reading(ReadingIn(node_id=nid, water_cm=body.water_cm, battery_v=3.9, rssi=-92,
                                    secret=settings.sensor_secret), bg, db)


# ---------- outgoing SMS (the gateway phone sends these) ----------

# Each gateway phone's last poll and health is a row in app_state ("gw:<id>"), not process memory, so
# every API worker process shows the same gateway status.
GW_KEY = "gw:"


def _gateways(db: Session) -> dict[str, dict]:
    out = {}
    for row in db.scalars(select(m.AppState).where(m.AppState.key.startswith(GW_KEY))).all():
        v = dict(row.value or {})
        try:
            v["at"] = datetime.fromisoformat(v["at"])
        except (KeyError, TypeError, ValueError):
            continue
        out[row.key[len(GW_KEY):]] = v
    return out


def _allowed(db: Session, phone: str) -> bool:
    """May the gateway phone text this number? See settings.sms_send_allow."""
    allow = {_normalise(x) for x in settings.sms_send_allow.split(",") if x.strip()}
    if allow:
        return phone in allow
    c = db.scalars(select(m.Citizen).where(m.Citizen.phone == phone)).first()
    if c is not None and c.consent_at is not None:
        return True
    if db.scalar(select(m.TeamMember.id).where(m.TeamMember.phone == phone, m.TeamMember.revoked.is_(False)).limit(1)):
        return True                                      # a rescue team member's phone (signed in with a team code)
    return db.scalar(select(m.SmsLog.id).where(m.SmsLog.phone == phone).limit(1)) is not None


CLAIM_S = 120          # a gateway that took a text but never reported back: another may send it after this


@router.get("/sms/outbox")
def sms_outbox(secret: str, limit: int = 20, gw: str = "phone", bat: Optional[int] = None, chg: Optional[bool] = None,
               sig: Optional[int] = None, op: Optional[str] = None, db: Session = Depends(get_db)):
    """Queued messages for the gateway phone (route changes for phones without data), oldest first.
    Texts older than sms_max_age_min are expired, texts to numbers that may not be texted are
    blocked: neither is ever handed to the phone."""
    if not secrets.compare_digest(secret, settings.sms_gateway_secret):
        raise HTTPException(403)
    real = datetime.now(timezone.utc)
    # the gateway phone's own health, shown on the dashboard (battery, charging, signal 0-4, operator)
    row = db.get(m.AppState, GW_KEY + gw[:16]) or m.AppState(key=GW_KEY + gw[:16])
    row.value = {"battery": bat, "charging": chg, "signal": sig, "operator": (op or "")[:30], "at": real.isoformat()}
    db.add(row)
    db.commit()
    now = clock.now()
    out = []
    if sms_paused(db):
        return out                      # real SMS paused (tests, rehearsals): texts wait, then expire as usual
    stale = real - timedelta(seconds=CLAIM_S)
    rows = db.scalars(select(m.SmsOutbox).where(
        (m.SmsOutbox.status == "queued") | ((m.SmsOutbox.status == "sending") & (m.SmsOutbox.claimed_at < stale)))
        .order_by(m.SmsOutbox.priority.desc(), m.SmsOutbox.id).limit(200).with_for_update(skip_locked=True)).all()     # two gateways never get the same row
    for r in rows:
        if r.at is not None and (now - r.at).total_seconds() > settings.sms_max_age_min * 60:
            r.status = "expired"
        elif not _allowed(db, _normalise(r.phone)):
            r.status = "blocked"
        elif len(out) < limit:
            r.status, r.claimed_by, r.claimed_at = "sending", gw[:16], real
            out.append({"id": r.id, "phone": r.phone, "body": r.body, "at": r.at})
    db.commit()
    return out


class SentIn(BaseModel):
    secret: str


@router.post("/sms/outbox/{oid}/sent")
def sms_sent(oid: int, body: SentIn, db: Session = Depends(get_db)):
    if not secrets.compare_digest(body.secret, settings.sms_gateway_secret):
        raise HTTPException(403)
    r = db.get(m.SmsOutbox, oid)
    if r is None:
        raise HTTPException(404)
    r.status, r.sent_at = "sent", clock.now()
    db.commit()
    live.publish("sms_out", {"id": oid})
    return {"ok": True}


class FailedIn(BaseModel):
    secret: str
    error: str = Field(default="", max_length=80)


@router.post("/sms/outbox/{oid}/failed")
def sms_failed(oid: int, body: FailedIn, db: Session = Depends(get_db)):
    """The phone could not send it (no signal, no balance, retries used up)."""
    if not secrets.compare_digest(body.secret, settings.sms_gateway_secret):
        raise HTTPException(403)
    r = db.get(m.SmsOutbox, oid)
    if r is None:
        raise HTTPException(404)
    r.status = "failed"
    r.error = body.error[:80] or None
    db.commit()
    return {"ok": True}


def sms_paused(db: Session) -> bool:
    row = db.get(m.AppState, "sms_paused")
    return bool(row and (row.value or {}).get("paused"))


class PauseIn(BaseModel):
    paused: bool


@router.post("/ops/sms-pause", dependencies=OFFICIAL)
def set_sms_pause(body: PauseIn, db: Session = Depends(get_db)):
    """Stop the gateway phone from sending real SMS (a rehearsal, a test run) or start it again.
    Incoming SMS are still handled; outgoing texts stay queued and expire after sms_max_age_min."""
    row = db.get(m.AppState, "sms_paused") or m.AppState(key="sms_paused")
    row.value = {"paused": body.paused, "at": datetime.now(timezone.utc).isoformat()}
    db.add(row)
    db.commit()
    live.publish("sms_pause", {"paused": body.paused})
    return {"paused": body.paused}


@router.get("/ops/gateway-status", dependencies=OFFICIAL)
def gateway_status(db: Session = Depends(get_db)):
    """Is the SMS gateway phone polling? (It asks for the outbox every few seconds.)"""
    gwsall = _gateways(db)
    last = max((g["at"] for g in gwsall.values()), default=None)
    age = (datetime.now(timezone.utc) - last).total_seconds() if last else None
    queued = db.scalar(select(func.count()).select_from(m.SmsOutbox).where(m.SmsOutbox.status.in_(("queued", "sending"))))
    now = datetime.now(timezone.utc)
    gws = [k for k, g in gwsall.items() if (now - g["at"]).total_seconds() < 30]
    # the last 6 hours (real time, from when a gateway took each text)
    since = now - timedelta(hours=6)
    hours = {}
    for at, st in db.execute(select(m.SmsOutbox.claimed_at, m.SmsOutbox.status).where(
            m.SmsOutbox.claimed_at >= since, m.SmsOutbox.status.in_(("sent", "failed")))).all():
        h = at.replace(minute=0, second=0, microsecond=0).isoformat()
        hours.setdefault(h, {"hour": h, "sent": 0, "failed": 0})[st] += 1
    reasons = db.execute(select(m.SmsOutbox.error, func.count()).where(m.SmsOutbox.status == "failed", m.SmsOutbox.error.is_not(None),
                                                                       m.SmsOutbox.claimed_at >= now - timedelta(hours=24))
                         .group_by(m.SmsOutbox.error).order_by(func.count().desc()).limit(3)).all()
    last5 = db.scalars(select(m.SmsOutbox.status).where(m.SmsOutbox.status.in_(("sent", "failed")))
                       .order_by(m.SmsOutbox.claimed_at.desc().nulls_last()).limit(5)).all()
    oldest = db.scalar(select(func.min(m.SmsOutbox.at)).where(m.SmsOutbox.status.in_(("queued", "sending"))))
    oldest_min = round((clock.now() - oldest).total_seconds() / 60) if oldest else None
    phones = [{"id": k, **{x: v for x, v in p.items() if x != "at"}, "seen_s": round((now - p["at"]).total_seconds())}
              for k, p in gwsall.items() if (now - p["at"]).total_seconds() < 600]
    hints = []
    if len(last5) >= 3 and all(s == "failed" for s in last5[:3]):
        hints.append("The last texts all failed: check the gateway SIM's balance / SMS pack and signal.")
    for ph in phones:
        if ph.get("battery") is not None and ph["battery"] < 20 and not ph.get("charging"):
            hints.append(f"Gateway phone battery {ph['battery']} % and not charging: plug it in.")
        if ph.get("signal") is not None and ph["signal"] <= 1:
            hints.append("Gateway phone has weak signal: move it near a window or higher up.")
    if oldest_min is not None and oldest_min >= 5 and (age is None or age > 30):
        hints.append(f"Texts waiting {oldest_min} min and no gateway is polling: start the gateway phone.")
    if any("limit" in (e or "").lower() or "too many" in (e or "").lower() for e, _ in reasons):
        hints.append("Android is limiting how many SMS the gateway may send: raise the limit on the gateway phone.")
    if sms_paused(db):
        hints.insert(0, "Real SMS sending is PAUSED: the gateway phone sends nothing until you resume it.")
    return {"online": age is not None and age < 30, "last_poll_s": round(age) if age is not None else None, "gateways_online": len(gws),
            "paused": sms_paused(db),
            # the last 6 hours: texts the gateway sent / could not send, texts that came in
            "sent": sum(h["sent"] for h in hours.values()), "failed": sum(h["failed"] for h in hours.values()),
            "inbound": db.scalar(select(func.count(m.SmsLog.id)).where(m.SmsLog.at > clock.now() - timedelta(hours=6),
                                                                        m.SmsLog.at <= clock.now())),
            "queued": queued,
            "number": settings.sms_gateway_number, "allow_list": bool(settings.sms_send_allow.strip()),
            "phones": phones, "hours": sorted(hours.values(), key=lambda x: x["hour"]),
            "failure_reasons": [{"error": e, "count": n} for e, n in reasons], "oldest_queued_min": oldest_min, "hints": hints}


@router.get("/ops/sms-outbox", dependencies=OFFICIAL)
def sms_outbox_view(limit: int = 40, db: Session = Depends(get_db)):
    """Outgoing SMS for the dashboard feed."""
    rows = db.scalars(select(m.SmsOutbox).where(m.SmsOutbox.at <= clock.now()).order_by(m.SmsOutbox.id.desc()).limit(limit)).all()
    from ..core.wire_explain import explain
    return [{"id": r.id, "phone": r.phone, "body": r.body, "at": r.at, "status": r.status, "means": explain(r.body)} for r in rows]
