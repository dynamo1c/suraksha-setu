"""Database tables. Geometry is stored in PostGIS as SRID 4326 (lon, lat order!)."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from geoalchemy2 import Geometry
from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class AppState(Base):
    """Small key/value store for state that must survive an API restart (e.g. the replay clock)."""
    __tablename__ = "app_state"
    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[Optional[dict]] = mapped_column(JSON)


class Group(Base):
    """A family or travel group that must stay together in one shelter."""
    __tablename__ = "groups"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(8), unique=True, index=True)   # shared by family members
    name: Mapped[str] = mapped_column(String(80), default="")


class Citizen(Base):
    __tablename__ = "citizens"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    phone: Mapped[str] = mapped_column(String(15), unique=True, index=True)
    token: Mapped[str] = mapped_column(String(43), unique=True, index=True)   # device auth for the app
    language: Mapped[str] = mapped_column(String(5), default="en")
    group_id: Mapped[Optional[int]] = mapped_column(ForeignKey("groups.id"), index=True)
    home_pincode: Mapped[Optional[str]] = mapped_column(String(6))
    smartphone: Mapped[bool] = mapped_column(Boolean, default=True)
    # Needs recorded for aftermath planning and supplies, NOT used for shelter allocation.
    elderly: Mapped[int] = mapped_column(Integer, default=0)
    disabled: Mapped[int] = mapped_column(Integer, default=0)
    pregnant: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # Emergency-time status (reset when a new emergency is declared)
    marked_safe_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    sos_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    sos_note: Mapped[Optional[str]] = mapped_column(Text)
    sos_handled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))   # control room called back
    uplink_seq: Mapped[int] = mapped_column(Integer, default=0)   # last Wire v1 packet stored (drops resends over SMS)
    last_via: Mapped[Optional[str]] = mapped_column(String(5))      # how we last heard from the phone: data | sms
    # Registration details from the app (docs/APP_PLAN.md). Medical notes / blood group help rescue
    # and shelter staff; home is optional, entered by the person, "used only to warn you".
    age: Mapped[Optional[int]] = mapped_column(Integer)
    gender: Mapped[Optional[str]] = mapped_column(String(12))            # female | male | other | undisclosed
    blood_group: Mapped[Optional[str]] = mapped_column(String(4))
    medical_notes: Mapped[Optional[str]] = mapped_column(String(200))
    address: Mapped[Optional[str]] = mapped_column(String(200))
    relation: Mapped[Optional[str]] = mapped_column(String(20))           # to the family's first member: self | spouse | child ...
    emergency_contact_name: Mapped[Optional[str]] = mapped_column(String(80))
    emergency_contact_phone: Mapped[Optional[str]] = mapped_column(String(15))
    home_lat: Mapped[Optional[float]] = mapped_column(Float)
    home_lon: Mapped[Optional[float]] = mapped_column(Float)
    consent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))   # agreed to the privacy promise in the app
    volunteer: Mapped[bool] = mapped_column(Boolean, default=False)      # willing to help at a shelter (core/shelter_ops.py)
    sim: Mapped[bool] = mapped_column(Boolean, default=False)            # a simulated demo citizen (services/demo.py)
    languages: Mapped[Optional[str]] = mapped_column(String(80))
    added_by: Mapped[Optional[int]] = mapped_column(Integer)              # SMS-only member registered by this citizen


class Ping(Base):
    """A location report. Only accepted while an emergency is active (privacy by design)."""
    __tablename__ = "pings"
    id: Mapped[int] = mapped_column(primary_key=True)
    citizen_id: Mapped[int] = mapped_column(ForeignKey("citizens.id"), index=True)
    emergency_id: Mapped[int] = mapped_column(ForeignKey("emergencies.id"), index=True)
    location = mapped_column(Geometry("POINT", srid=4326))
    battery_pct: Mapped[Optional[int]] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(10), default="app")         # app | sms | queued
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))       # when the phone recorded it
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


Index("ix_pings_citizen_sent", Ping.citizen_id, Ping.sent_at)


class Emergency(Base):
    __tablename__ = "emergencies"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(20), default="cyclone")      # cyclone | flood
    scenario: Mapped[Optional[str]] = mapped_column(String(20), index=True)  # core/scenarios.py id; "live" = declared live
    zone = mapped_column(Geometry("POLYGON", srid=4326))                   # emergency mode applies inside
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    declared_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    # services/privacy.py: location data is deleted at purge_at (real time, set when a declared emergency ends)
    purge_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    purged_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    purge_reason: Mapped[Optional[str]] = mapped_column(String(40))


class LocationStat(Base):
    """What survives the location purge: how many people were in a ~1 km cell in an hour (anonymous)."""
    __tablename__ = "location_stats"
    id: Mapped[int] = mapped_column(primary_key=True)
    emergency_id: Mapped[int] = mapped_column(ForeignKey("emergencies.id"), index=True)
    hour: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    people: Mapped[int] = mapped_column(Integer)


class HazardZone(Base):
    __tablename__ = "hazard_zones"
    id: Mapped[int] = mapped_column(primary_key=True)
    emergency_id: Mapped[int] = mapped_column(ForeignKey("emergencies.id"), index=True)
    name: Mapped[str] = mapped_column(String(80), default="")              # e.g. "Velachery (approx.)"
    kind: Mapped[str] = mapped_column(String(20), default="flood")         # flood | surge | landslide | wind
    severity: Mapped[float] = mapped_column(Float, default=0.5)            # 0..1
    area = mapped_column(Geometry("POLYGON", srid=4326))
    source: Mapped[str] = mapped_column(String(20), default="official")    # official | model | sensor
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # OFF by default: zones decide unsafe shelters and rescue priority only. Switched on by an
    # official, routing avoids the whole zone (and routes through it are re-planned).
    blocks_routes: Mapped[bool] = mapped_column(Boolean, default=False)


class Facility(Base):
    """A building that can serve as a shelter, or a hospital, anywhere in the covered regions.

    Sources: OpenStreetMap (candidates, capacity estimated from the building's floor area),
    official lists where published (designated = True), or added by an official.
    Activating one creates a Shelter linked back here.
    """
    __tablename__ = "facilities"
    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(20), index=True)            # osm | official | manual
    source_ref: Mapped[Optional[str]] = mapped_column(String(60), unique=True)  # e.g. "osm:w123456", "official:odisha-mcs:42"
    list_name: Mapped[Optional[str]] = mapped_column(String(80))           # official list it came from
    name: Mapped[str] = mapped_column(String(160), default="")
    kind: Mapped[str] = mapped_column(String(20), index=True)              # hospital | clinic | school | college | community_hall | marriage_hall | worship | cyclone_shelter | relief_centre | other
    location = mapped_column(Geometry("POINT", srid=4326))                 # GiST index created by GeoAlchemy2
    area_m2: Mapped[Optional[float]] = mapped_column(Float)
    levels: Mapped[Optional[int]] = mapped_column(Integer)
    capacity: Mapped[Optional[int]] = mapped_column(Integer)               # people (shelters) or beds (hospitals)
    capacity_basis: Mapped[str] = mapped_column(String(80), default="")    # how the number was obtained
    designated: Mapped[bool] = mapped_column(Boolean, default=False)       # on an official shelter / relief-centre list
    address: Mapped[str] = mapped_column(String(200), default="")
    district: Mapped[Optional[str]] = mapped_column(String(60))
    state: Mapped[Optional[str]] = mapped_column(String(40), index=True)
    pincode: Mapped[Optional[str]] = mapped_column(String(6))
    phone: Mapped[Optional[str]] = mapped_column(String(30))
    emergency: Mapped[Optional[bool]] = mapped_column(Boolean)             # hospitals: has an emergency department


class Shelter(Base):
    __tablename__ = "shelters"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    address: Mapped[str] = mapped_column(String(200), default="")
    pincode: Mapped[Optional[str]] = mapped_column(String(6), index=True)
    location = mapped_column(Geometry("POINT", srid=4326))
    capacity: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(10), default="open")        # open | closed
    contact_phone: Mapped[Optional[str]] = mapped_column(String(15))
    supplies: Mapped[dict] = mapped_column(JSON, default=dict)             # e.g. {"water_l": 2000, "food_packets": 500}
    facility_id: Mapped[Optional[int]] = mapped_column(ForeignKey("facilities.id"), index=True)  # activated from the facility list
    # official = pre-identified fixed shelter (status standby until an emergency needs it),
    # building = opened from the directory on the day, camp = temporary relief camp marked by an official.
    kind: Mapped[str] = mapped_column(String(10), default="official")
    emergency_id: Mapped[Optional[int]] = mapped_column(ForeignKey("emergencies.id"), index=True)  # opened for (building/camp)
    desk_code: Mapped[Optional[str]] = mapped_column(String(8), unique=True)  # the shelter manager's page (/desk)


class Assignment(Base):
    """Current shelter for a group (or a single citizen without a group)."""
    __tablename__ = "assignments"
    id: Mapped[int] = mapped_column(primary_key=True)
    emergency_id: Mapped[int] = mapped_column(ForeignKey("emergencies.id"), index=True)
    unit_key: Mapped[str] = mapped_column(String(20), index=True)          # "g:<group_id>" or "c:<citizen_id>"
    shelter_id: Mapped[Optional[int]] = mapped_column(ForeignKey("shelters.id"))
    distance_m: Mapped[Optional[float]] = mapped_column(Float)
    reason: Mapped[str] = mapped_column(String(60), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # The walking route the phone is told to follow (refreshed when a road on it is blocked).
    route = mapped_column(Geometry("LINESTRING", srid=4326))
    route_m: Mapped[Optional[float]] = mapped_column(Float)
    route_s: Mapped[Optional[float]] = mapped_column(Float)
    route_edges: Mapped[Optional[list]] = mapped_column(JSON)              # [[gh_edge_id, from_idx, to_idx], ...]
    route_streets: Mapped[Optional[list]] = mapped_column(JSON)            # [[street name, metres], ...] in order
    route_updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    notice: Mapped[Optional[str]] = mapped_column(Text)                     # "Route changed: ..." shown on the phone
    notice_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


Index("ux_assignments_emergency_unit", Assignment.emergency_id, Assignment.unit_key, unique=True)


class CheckIn(Base):
    __tablename__ = "checkins"
    id: Mapped[int] = mapped_column(primary_key=True)
    emergency_id: Mapped[int] = mapped_column(ForeignKey("emergencies.id"), index=True)
    citizen_id: Mapped[int] = mapped_column(ForeignKey("citizens.id"), index=True)
    shelter_id: Mapped[int] = mapped_column(ForeignKey("shelters.id"))
    method: Mapped[str] = mapped_column(String(10), default="auto")        # auto | confirm | official
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RoadBlock(Base):
    """A road segment or area that must be avoided by routing."""
    __tablename__ = "road_blocks"
    id: Mapped[int] = mapped_column(primary_key=True)
    area = mapped_column(Geometry("POLYGON", srid=4326))                   # buffered road segment or drawn area
    status: Mapped[str] = mapped_column(String(10), default="blocked")     # blocked | flooded | risky | cleared
    source: Mapped[str] = mapped_column(String(10), default="official")    # official | sensor | ai | report
    note: Mapped[str] = mapped_column(String(200), default="")
    ref: Mapped[Optional[str]] = mapped_column(String(40), index=True)    # e.g. "risk:PAL-200" (AI road-risk corridor)
    cause: Mapped[Optional[str]] = mapped_column(String(20))              # flooding | landslide | tree_fall | bridge_down | debris | other
    road_name: Mapped[Optional[str]] = mapped_column(String(120))         # what the phone message says, e.g. "Velachery Main Road"
    edge_id: Mapped[Optional[int]] = mapped_column(Integer)               # GraphHopper edge clicked on the map
    line = mapped_column(Geometry("LINESTRING", srid=4326))               # the road stretch itself (area = narrow buffer of it)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SmsLog(Base):
    """Every SMS the gateway phone forwarded, for the dashboard's live feed."""
    __tablename__ = "sms_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    phone: Mapped[str] = mapped_column(String(15))
    body: Mapped[str] = mapped_column(String(320))
    kind: Mapped[str] = mapped_column(String(10))                          # HELP | SAFE | SHELTER | STATUS | PING | UNKNOWN
    reply: Mapped[Optional[str]] = mapped_column(String(320))
    citizen_id: Mapped[Optional[int]] = mapped_column(ForeignKey("citizens.id"))


class RouteChange(Base):
    """Why a household's route or shelter changed: the log officials see and the phone message."""
    __tablename__ = "route_changes"
    id: Mapped[int] = mapped_column(primary_key=True)
    emergency_id: Mapped[int] = mapped_column(ForeignKey("emergencies.id"), index=True)
    unit_key: Mapped[str] = mapped_column(String(20), index=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    kind: Mapped[str] = mapped_column(String(12))                           # reroute | reassigned | no_route
    reason: Mapped[str] = mapped_column(String(240))
    road_block_id: Mapped[Optional[int]] = mapped_column(ForeignKey("road_blocks.id"))
    old_shelter_id: Mapped[Optional[int]] = mapped_column(ForeignKey("shelters.id"))
    new_shelter_id: Mapped[Optional[int]] = mapped_column(ForeignKey("shelters.id"))
    old_m: Mapped[Optional[float]] = mapped_column(Float)
    new_m: Mapped[Optional[float]] = mapped_column(Float)
    people: Mapped[int] = mapped_column(Integer, default=1)
    message: Mapped[str] = mapped_column(Text, default="")


class CitizenReport(Base):
    """A survivor report from the app (Wire v1 REPORT flag): "I see a flooded road / landslide ..." at
    the reporter's last fix. Officials verify it, turn it into a road block, or dismiss it."""
    __tablename__ = "citizen_reports"
    id: Mapped[int] = mapped_column(primary_key=True)
    emergency_id: Mapped[Optional[int]] = mapped_column(ForeignKey("emergencies.id"), index=True)
    citizen_id: Mapped[Optional[int]] = mapped_column(ForeignKey("citizens.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))                          # wire.REPORT_KINDS value
    people: Mapped[int] = mapped_column(Integer, default=0)
    note: Mapped[str] = mapped_column(String(200), default="")
    location = mapped_column(Geometry("POINT", srid=4326))
    source: Mapped[str] = mapped_column(String(8), default="app")          # app | sms
    status: Mapped[str] = mapped_column(String(10), default="new")         # new | verified | blocked | dismissed
    road_block_id: Mapped[Optional[int]] = mapped_column(ForeignKey("road_blocks.id"))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    handled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class DemoSms(Base):
    """A text a simulated person will send during the demo replay (services/demo.py), delivered through
    the real gateway path when the replay clock reaches `at`."""
    __tablename__ = "demo_sms"
    id: Mapped[int] = mapped_column(primary_key=True)
    emergency_id: Mapped[int] = mapped_column(Integer, index=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    phone: Mapped[str] = mapped_column(String(15))
    kind: Mapped[str] = mapped_column(String(6), default="text")          # text | wire (an app's S2 packet)
    body: Mapped[str] = mapped_column(String(320), default="")
    data: Mapped[Optional[dict]] = mapped_column(JSON)                    # wire: lat, lon, battery, sos, note
    done: Mapped[bool] = mapped_column(Boolean, default=False)


class SmsOutbox(Base):
    """SMS the gateway phone must send (route changes for phones without data)."""
    __tablename__ = "sms_outbox"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    phone: Mapped[str] = mapped_column(String(15))
    body: Mapped[str] = mapped_column(String(320))
    citizen_id: Mapped[Optional[int]] = mapped_column(ForeignKey("citizens.id"))
    status: Mapped[str] = mapped_column(String(8), default="queued")       # queued | sending | sent | failed | expired | blocked | sim
    sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    # With several gateway phones each text is claimed by one of them (real time, not the replay clock);
    # a claim with no "sent" / "failed" within 2 min is released for another gateway.
    claimed_by: Mapped[Optional[str]] = mapped_column(String(16))
    priority: Mapped[int] = mapped_column(Integer, default=0)              # higher first; broadcasts -10 (rescue texts go first)
    error: Mapped[Optional[str]] = mapped_column(String(80))               # why the gateway phone could not send it
    broadcast_id: Mapped[Optional[int]] = mapped_column(Integer, index=True)
    claimed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class SensorNode(Base):
    __tablename__ = "sensor_nodes"
    id: Mapped[str] = mapped_column(String(20), primary_key=True)         # e.g. "SN-01"
    name: Mapped[str] = mapped_column(String(80), default="")
    location = mapped_column(Geometry("POINT", srid=4326))
    road_block_radius_m: Mapped[float] = mapped_column(Float, default=60)
    flood_threshold_cm: Mapped[float] = mapped_column(Float, default=30)   # water above this = road impassable
    road_block_id: Mapped[Optional[int]] = mapped_column(ForeignKey("road_blocks.id"))


class SensorReading(Base):
    __tablename__ = "sensor_readings"
    id: Mapped[int] = mapped_column(primary_key=True)
    node_id: Mapped[str] = mapped_column(ForeignKey("sensor_nodes.id"), index=True)
    water_cm: Mapped[float] = mapped_column(Float)
    battery_v: Mapped[Optional[float]] = mapped_column(Float)
    rssi: Mapped[Optional[int]] = mapped_column(Integer)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RescueTask(Base):
    __tablename__ = "rescue_tasks"
    id: Mapped[int] = mapped_column(primary_key=True)
    emergency_id: Mapped[int] = mapped_column(ForeignKey("emergencies.id"), index=True)
    location = mapped_column(Geometry("POINT", srid=4326))
    citizen_ids: Mapped[list] = mapped_column(JSON)
    priority: Mapped[float] = mapped_column(Float)
    max_score: Mapped[float] = mapped_column(Float)
    outage_area: Mapped[bool] = mapped_column(Boolean, default=False)
    reasons: Mapped[list] = mapped_column(JSON, default=list)
    # core/rescue.py: open | assigned | en_route | on_scene | searching | awaiting_confirm | closed | dismissed | cancelled
    status: Mapped[str] = mapped_column(String(20), default="open")
    team: Mapped[Optional[str]] = mapped_column(String(40))                # free-text team name (before teams existed)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    kind: Mapped[str] = mapped_column(String(8), default="cluster")        # cluster (people near each other) | zone (sweep a hazard zone)
    hazard_zone_id: Mapped[Optional[int]] = mapped_column(Integer, index=True)   # kind zone: which zone
    teams: Mapped[int] = mapped_column(Integer, default=1)                 # suggested number of teams
    # rescue lifecycle (docs/RESCUE_CONTRACT.md)
    team_id: Mapped[Optional[int]] = mapped_column(ForeignKey("teams.id"), index=True)
    question: Mapped[Optional[str]] = mapped_column(String(10))            # confirm | see_team (asked to the citizens)
    question_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    question_deadline: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    reply: Mapped[Optional[str]] = mapped_column(String(14))               # wire.REPLY_KINDS
    reply_reason: Mapped[Optional[str]] = mapped_column(String(20))        # wire.REPLY_REASONS
    reply_people: Mapped[int] = mapped_column(Integer, default=0)
    reply_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    reply_by: Mapped[Optional[int]] = mapped_column(Integer)               # citizen id
    rescued_count: Mapped[int] = mapped_column(Integer, default=0)
    dropoff_shelter_id: Mapped[Optional[int]] = mapped_column(Integer)
    dismiss_reason: Mapped[Optional[str]] = mapped_column(String(160))
    closed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    priority_boost: Mapped[float] = mapped_column(Float, default=0)        # added to the detector's priority (reopened tasks)
    reopened: Mapped[int] = mapped_column(Integer, default=0)


class Team(Base):
    """A rescue team (boat, vehicle or on foot). Members sign in to the rescue app with `code`."""
    __tablename__ = "teams"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(40))
    kind: Mapped[str] = mapped_column(String(8), default="boat")           # boat | vehicle | foot | medical | supply
    capacity: Mapped[int] = mapped_column(Integer, default=8)
    # where the team waits when its phones have no fix yet (used by the dispatch suggestions)
    base_lat: Mapped[Optional[float]] = mapped_column(Float)
    base_lon: Mapped[Optional[float]] = mapped_column(Float)
    sim: Mapped[bool] = mapped_column(Boolean, default=False)            # a simulated demo team (moves by itself)
    code: Mapped[str] = mapped_column(String(8), unique=True, index=True)
    status: Mapped[str] = mapped_column(String(10), default="available")   # available | busy | off_duty | backup | sos
    status_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TeamMember(Base):
    __tablename__ = "team_members"
    id: Mapped[int] = mapped_column(primary_key=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(60))
    phone: Mapped[Optional[str]] = mapped_column(String(15), index=True)
    token: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    uplink_seq: Mapped[int] = mapped_column(Integer, default=0)
    last_lat: Mapped[Optional[float]] = mapped_column(Float)
    last_lon: Mapped[Optional[float]] = mapped_column(Float)
    last_fix_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    last_via: Mapped[Optional[str]] = mapped_column(String(5))             # data | sms
    battery: Mapped[Optional[int]] = mapped_column(Integer)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)


class TaskEvent(Base):
    """Every change to a rescue task: who, what, when (the dashboard's timeline and the audit)."""
    __tablename__ = "task_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("rescue_tasks.id", ondelete="CASCADE"), index=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    actor: Mapped[str] = mapped_column(String(8))                          # citizen | team | official | system
    actor_id: Mapped[Optional[int]] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(20))
    data: Mapped[dict] = mapped_column(JSON, default=dict)


class Message(Base):
    """A message in a task thread (task_id) or a team's channel with the command center (team_id only)."""
    __tablename__ = "messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[Optional[int]] = mapped_column(ForeignKey("rescue_tasks.id", ondelete="CASCADE"), index=True)
    team_id: Mapped[Optional[int]] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"), index=True)
    sender: Mapped[str] = mapped_column(String(8))                         # citizen | team | cc | system
    sender_id: Mapped[Optional[int]] = mapped_column(Integer)
    sender_name: Mapped[str] = mapped_column(String(60), default="")
    text: Mapped[str] = mapped_column(String(400))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    via: Mapped[str] = mapped_column(String(5), default="data")            # data | sms


class HazardPresence(Base):
    """Who is (or was) inside which hazard zone: the tag the detector keeps per person. One row per
    stay; left_at is set when the person's newest position is outside the zone again."""
    __tablename__ = "hazard_presence"
    id: Mapped[int] = mapped_column(primary_key=True)
    emergency_id: Mapped[int] = mapped_column(ForeignKey("emergencies.id"), index=True)
    citizen_id: Mapped[int] = mapped_column(ForeignKey("citizens.id"), index=True)
    hazard_zone_id: Mapped[int] = mapped_column(Integer, index=True)
    severity: Mapped[float] = mapped_column(Float)                         # the zone's severity when last seen inside
    entered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    left_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


# ---------- official hazard data (Phase 1: before the disaster) ----------
# Loaded by scripts/load_michaung.py. Read endpoints only return rows up to the
# replay clock's "now", so a replayed cyclone unfolds as if it were live.

class StormPoint(Base):
    """Cyclone best-track point (IBTrACS; IMD New Delhi values where available)."""
    __tablename__ = "storm_points"
    id: Mapped[int] = mapped_column(primary_key=True)
    storm: Mapped[str] = mapped_column(String(40), index=True)             # e.g. "MICHAUNG 2023"
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    location = mapped_column(Geometry("POINT", srid=4326))
    wind_kt: Mapped[Optional[float]] = mapped_column(Float)                # max sustained wind, knots
    pressure_hpa: Mapped[Optional[float]] = mapped_column(Float)
    grade: Mapped[str] = mapped_column(String(10), default="")             # IMD: D, DD, CS, SCS, VSCS, ...
    agency: Mapped[str] = mapped_column(String(12), default="")            # newdelhi | jtwc
    dist_to_land_km: Mapped[Optional[float]] = mapped_column(Float)


Index("ux_storm_points", StormPoint.storm, StormPoint.at, unique=True)


class WeatherPoint(Base):
    """A grid point where hourly weather is available (Open-Meteo, ECMWF IFS 9 km)."""
    __tablename__ = "weather_points"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(40), unique=True)             # e.g. "12.95N 80.25E"
    region: Mapped[str] = mapped_column(String(20), default="michaung_2023", index=True)  # scenario id
    location = mapped_column(Geometry("POINT", srid=4326))


class WeatherObs(Base):
    __tablename__ = "weather_obs"
    id: Mapped[int] = mapped_column(primary_key=True)
    point_id: Mapped[int] = mapped_column(ForeignKey("weather_points.id", ondelete="CASCADE"))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))          # end of the hour (UTC)
    precip_mm: Mapped[Optional[float]] = mapped_column(Float)              # rain in the hour ending at `at`
    wind_kmh: Mapped[Optional[float]] = mapped_column(Float)
    gust_kmh: Mapped[Optional[float]] = mapped_column(Float)
    pressure_hpa: Mapped[Optional[float]] = mapped_column(Float)           # mean sea level
    humidity_pct: Mapped[Optional[float]] = mapped_column(Float)


Index("ux_weather_obs", WeatherObs.point_id, WeatherObs.at, unique=True)


class RiverPoint(Base):
    """A river location with daily discharge (Open-Meteo Flood API = GloFAS, ~5 km grid)."""
    __tablename__ = "river_points"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(60), unique=True)
    region: Mapped[str] = mapped_column(String(20), default="michaung_2023", index=True)  # scenario id
    location = mapped_column(Geometry("POINT", srid=4326))                 # the GloFAS cell actually used
    normal_m3s: Mapped[float] = mapped_column(Float)                       # pre-event median (baseline)
    note: Mapped[str] = mapped_column(String(200), default="")


class RiverObs(Base):
    __tablename__ = "river_obs"
    id: Mapped[int] = mapped_column(primary_key=True)
    river_id: Mapped[int] = mapped_column(ForeignKey("river_points.id", ondelete="CASCADE"))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))          # start of the day (UTC)
    discharge_m3s: Mapped[Optional[float]] = mapped_column(Float)


Index("ux_river_obs", RiverObs.river_id, RiverObs.at, unique=True)


# ---------- evacuation orders (services/evacuation.py, core/evacuation.py) ----------

class EvacOrder(Base):
    """An evacuation order an official issued for one hazard zone (or the whole emergency area)."""
    __tablename__ = "evac_orders"
    id: Mapped[int] = mapped_column(primary_key=True)
    emergency_id: Mapped[int] = mapped_column(ForeignKey("emergencies.id"), index=True)
    hazard_zone_id: Mapped[Optional[int]] = mapped_column(Integer)        # None = the whole emergency area
    zone_name: Mapped[str] = mapped_column(String(80), default="")
    level: Mapped[str] = mapped_column(String(10))                        # WARNING | EVACUATE
    impact_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    issued_by: Mapped[str] = mapped_column(String(40), default="official")
    reasons: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(10), default="active")     # active | cancelled
    households: Mapped[int] = mapped_column(Integer, default=0)
    people: Mapped[int] = mapped_column(Integer, default=0)


class EvacNotice(Base):
    """One household's part of an order: its leave-by time and when it was told (wave)."""
    __tablename__ = "evac_notices"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("evac_orders.id", ondelete="CASCADE"), index=True)
    unit_key: Mapped[str] = mapped_column(String(20), index=True)
    citizen_ids: Mapped[list] = mapped_column(JSON, default=list)
    vulnerable: Mapped[bool] = mapped_column(Boolean, default=False)      # elderly / disabled / pregnant: told first
    leave_by: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    wave_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    notified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    shelter_id: Mapped[Optional[int]] = mapped_column(Integer)
    travel_s: Mapped[Optional[float]] = mapped_column(Float)
    distance_m: Mapped[Optional[float]] = mapped_column(Float)
    home_lat: Mapped[float] = mapped_column(Float)                        # where the household was when the order came
    home_lon: Mapped[float] = mapped_column(Float)
    task_id: Mapped[Optional[int]] = mapped_column(Integer)               # follow-up check task, if it did not leave


# ---------- shelter operations (services/shelter_ops.py, core/shelter_ops.py) ----------

class CitizenSkill(Base):
    """A skill a person offered at sign-up (doctor, electrician, boat owner ...). Optional."""
    __tablename__ = "citizen_skills"
    id: Mapped[int] = mapped_column(primary_key=True)
    citizen_id: Mapped[int] = mapped_column(ForeignKey("citizens.id", ondelete="CASCADE"), index=True)
    skill: Mapped[str] = mapped_column(String(20))
    reg_no: Mapped[Optional[str]] = mapped_column(String(40))             # e.g. a medical council registration number
    verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))   # the desk checked an ID
    verified_by: Mapped[Optional[str]] = mapped_column(String(40))


Index("ux_citizen_skill", CitizenSkill.citizen_id, CitizenSkill.skill, unique=True)


class RoleAssignment(Base):
    """A job at a shelter: asked -> accepted / declined -> done (or left when the person checks out)."""
    __tablename__ = "role_assignments"
    id: Mapped[int] = mapped_column(primary_key=True)
    shelter_id: Mapped[int] = mapped_column(ForeignKey("shelters.id"), index=True)
    citizen_id: Mapped[int] = mapped_column(ForeignKey("citizens.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(10), default="asked")      # asked | accepted | declined | done | left | cancelled
    asked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    asked_by: Mapped[str] = mapped_column(String(20), default="desk")
    answered_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    shift_start: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    shift_end: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class CheckOut(Base):
    """Someone left the shelter (app button, desk, or the phone far away for long): occupancy goes down."""
    __tablename__ = "checkouts"
    id: Mapped[int] = mapped_column(primary_key=True)
    emergency_id: Mapped[int] = mapped_column(ForeignKey("emergencies.id"), index=True)
    citizen_id: Mapped[int] = mapped_column(ForeignKey("citizens.id", ondelete="CASCADE"), index=True)
    shelter_id: Mapped[int] = mapped_column(ForeignKey("shelters.id"))
    method: Mapped[str] = mapped_column(String(8), default="app")         # app | desk | auto
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ShelterRequest(Base):
    """The requests box: "baby food", "diabetes medicine", "toilets blocked" ..."""
    __tablename__ = "shelter_requests"
    id: Mapped[int] = mapped_column(primary_key=True)
    shelter_id: Mapped[int] = mapped_column(ForeignKey("shelters.id"), index=True)
    citizen_id: Mapped[Optional[int]] = mapped_column(ForeignKey("citizens.id", ondelete="SET NULL"))
    kind: Mapped[str] = mapped_column(String(12), default="other")       # supplies | medical | sanitation | other
    text: Mapped[str] = mapped_column(String(200), default="")
    status: Mapped[str] = mapped_column(String(6), default="open")        # open | done
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


# ---------- broadcasts (services/broadcast.py) ----------

class Broadcast(Base):
    __tablename__ = "broadcasts"
    id: Mapped[int] = mapped_column(primary_key=True)
    emergency_id: Mapped[int] = mapped_column(ForeignKey("emergencies.id"), index=True)
    target: Mapped[str] = mapped_column(String(12))                       # all | zone | area | shelter | teams | no_contact | no_shelter
    target_ref: Mapped[Optional[int]] = mapped_column(Integer)            # zone / shelter id
    text: Mapped[str] = mapped_column(String(480))
    level: Mapped[str] = mapped_column(String(8), default="info")         # info | warning | urgent
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    by: Mapped[str] = mapped_column(String(40), default="official")
    recipients: Mapped[int] = mapped_column(Integer, default=0)
    sms: Mapped[int] = mapped_column(Integer, default=0)


class BroadcastRecipient(Base):
    __tablename__ = "broadcast_recipients"
    id: Mapped[int] = mapped_column(primary_key=True)
    broadcast_id: Mapped[int] = mapped_column(ForeignKey("broadcasts.id", ondelete="CASCADE"), index=True)
    citizen_id: Mapped[int] = mapped_column(ForeignKey("citizens.id", ondelete="CASCADE"), index=True)
    channel: Mapped[str] = mapped_column(String(4))                       # app | sms
    seen_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))   # the app showed it


from sqlalchemy import event as _event, select as _select  # noqa: E402


@_event.listens_for(SmsOutbox, "before_insert")
def _simulated_recipient(mapper, connection, target):
    """A text for a simulated demo person is shown as "sim" and never handed to the gateway phone."""
    if target.citizen_id is not None and (target.status or "queued") == "queued":
        if connection.execute(_select(Citizen.sim).where(Citizen.id == target.citizen_id)).scalar():
            target.status = "sim"
