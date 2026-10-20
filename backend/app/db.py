import os

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import settings

# Per worker process: DB_POOL + DB_OVERFLOW connections (default 30 + 50); requests hold one only while they
# run queries. Postgres max_connections (docker-compose: 400) must cover workers x (pool + overflow) + 10.
engine = create_engine(settings.database_url, pool_pre_ping=True, pool_size=int(os.environ.get("DB_POOL", "30")),
                       max_overflow=int(os.environ.get("DB_OVERFLOW", "50")), pool_timeout=10)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# Small in-place upgrades for databases created by an older version. create_all() only
# creates missing tables, not missing columns/indexes. Each statement must be idempotent.
UPGRADES = [
    # rescue lifecycle (19 Oct): tables teams / team_members / task_events / messages come from create_all
    "ALTER TABLE rescue_tasks ALTER COLUMN status TYPE varchar(20)",
    "ALTER TABLE citizens ADD COLUMN IF NOT EXISTS last_via varchar(5)",
    # broadcasts (20 Oct): rescue texts before broadcast texts
    "ALTER TABLE sms_outbox ADD COLUMN IF NOT EXISTS priority integer DEFAULT 0",
    "ALTER TABLE sms_outbox ADD COLUMN IF NOT EXISTS broadcast_id integer",
    "ALTER TABLE sms_outbox ADD COLUMN IF NOT EXISTS error varchar(80)",
    # live demo (20 Oct)
    "ALTER TABLE citizens ADD COLUMN IF NOT EXISTS sim boolean DEFAULT false",
    "ALTER TABLE teams ADD COLUMN IF NOT EXISTS sim boolean DEFAULT false",
    "UPDATE citizens SET sim = true WHERE sim IS NOT TRUE AND (name LIKE 'Sim %' OR name LIKE 'SMS %')",
    # shelter operations (20 Oct)
    "ALTER TABLE citizens ADD COLUMN IF NOT EXISTS volunteer boolean DEFAULT false",
    "ALTER TABLE citizens ADD COLUMN IF NOT EXISTS languages varchar(80)",
    "ALTER TABLE shelters ADD COLUMN IF NOT EXISTS desk_code varchar(8) UNIQUE",
    # location purge (20 Oct)
    "ALTER TABLE emergencies ADD COLUMN IF NOT EXISTS purge_at timestamptz",
    "ALTER TABLE emergencies ADD COLUMN IF NOT EXISTS purged_at timestamptz",
    "ALTER TABLE emergencies ADD COLUMN IF NOT EXISTS purge_reason varchar(40)",
    # declared emergencies that ended before the purge existed: their 30 days start now
    "UPDATE emergencies SET purge_at = now() + interval '30 days' WHERE active = false AND purge_at IS NULL "
    "AND purged_at IS NULL AND (scenario IS NULL OR scenario IN ('', 'live'))",
    # dispatch suggestions (20 Oct)
    "ALTER TABLE teams ADD COLUMN IF NOT EXISTS base_lat double precision",
    "ALTER TABLE teams ADD COLUMN IF NOT EXISTS base_lon double precision",
    "ALTER TABLE rescue_tasks ADD COLUMN IF NOT EXISTS team_id integer REFERENCES teams(id)",
    "ALTER TABLE rescue_tasks ADD COLUMN IF NOT EXISTS question varchar(10)",
    "ALTER TABLE rescue_tasks ADD COLUMN IF NOT EXISTS question_at timestamptz",
    "ALTER TABLE rescue_tasks ADD COLUMN IF NOT EXISTS question_deadline timestamptz",
    "ALTER TABLE rescue_tasks ADD COLUMN IF NOT EXISTS reply varchar(14)",
    "ALTER TABLE rescue_tasks ADD COLUMN IF NOT EXISTS reply_reason varchar(20)",
    "ALTER TABLE rescue_tasks ADD COLUMN IF NOT EXISTS reply_people integer NOT NULL DEFAULT 0",
    "ALTER TABLE rescue_tasks ADD COLUMN IF NOT EXISTS reply_at timestamptz",
    "ALTER TABLE rescue_tasks ADD COLUMN IF NOT EXISTS reply_by integer",
    "ALTER TABLE rescue_tasks ADD COLUMN IF NOT EXISTS rescued_count integer NOT NULL DEFAULT 0",
    "ALTER TABLE rescue_tasks ADD COLUMN IF NOT EXISTS dropoff_shelter_id integer",
    "ALTER TABLE rescue_tasks ADD COLUMN IF NOT EXISTS dismiss_reason varchar(160)",
    "ALTER TABLE rescue_tasks ADD COLUMN IF NOT EXISTS closed_at timestamptz",
    "ALTER TABLE rescue_tasks ADD COLUMN IF NOT EXISTS priority_boost double precision NOT NULL DEFAULT 0",
    "ALTER TABLE rescue_tasks ADD COLUMN IF NOT EXISTS reopened integer NOT NULL DEFAULT 0",
    "CREATE INDEX IF NOT EXISTS ix_rescue_tasks_team_id ON rescue_tasks (team_id)",
    "ALTER TABLE sms_outbox ADD COLUMN IF NOT EXISTS claimed_by varchar(16)",
    "ALTER TABLE sms_outbox ADD COLUMN IF NOT EXISTS claimed_at timestamptz",
    "ALTER TABLE rescue_tasks ADD COLUMN IF NOT EXISTS kind varchar(8) NOT NULL DEFAULT 'cluster'",
    "ALTER TABLE rescue_tasks ADD COLUMN IF NOT EXISTS hazard_zone_id integer",
    "ALTER TABLE rescue_tasks ADD COLUMN IF NOT EXISTS teams integer NOT NULL DEFAULT 1",
    "ALTER TABLE hazard_zones ADD COLUMN IF NOT EXISTS name varchar(80) NOT NULL DEFAULT ''",
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_assignments_emergency_unit ON assignments (emergency_id, unit_key)",
    "ALTER TABLE road_blocks ADD COLUMN IF NOT EXISTS ref varchar(40)",
    "CREATE INDEX IF NOT EXISTS ix_road_blocks_ref ON road_blocks (ref)",
    "ALTER TABLE citizens ADD COLUMN IF NOT EXISTS sos_handled_at timestamptz",
    "ALTER TABLE citizens ADD COLUMN IF NOT EXISTS uplink_seq integer NOT NULL DEFAULT 0",
    "ALTER TABLE emergencies ADD COLUMN IF NOT EXISTS scenario varchar(20)",
    "UPDATE emergencies SET scenario = 'michaung_2023' WHERE scenario IS NULL AND name LIKE 'Cyclone Michaung - Chennai%'",
    "ALTER TABLE weather_points ADD COLUMN IF NOT EXISTS region varchar(20) NOT NULL DEFAULT 'michaung_2023'",
    "ALTER TABLE river_points ADD COLUMN IF NOT EXISTS region varchar(20) NOT NULL DEFAULT 'michaung_2023'",
    "ALTER TABLE assignments ADD COLUMN IF NOT EXISTS route geometry(LINESTRING, 4326)",
    "ALTER TABLE assignments ADD COLUMN IF NOT EXISTS route_m double precision",
    "ALTER TABLE assignments ADD COLUMN IF NOT EXISTS route_s double precision",
    "ALTER TABLE assignments ADD COLUMN IF NOT EXISTS route_edges json",
    "ALTER TABLE assignments ADD COLUMN IF NOT EXISTS route_streets json",
    "ALTER TABLE assignments ADD COLUMN IF NOT EXISTS route_updated_at timestamptz",
    "ALTER TABLE assignments ADD COLUMN IF NOT EXISTS notice text",
    "ALTER TABLE assignments ADD COLUMN IF NOT EXISTS notice_at timestamptz",
    "ALTER TABLE road_blocks ADD COLUMN IF NOT EXISTS cause varchar(20)",
    "ALTER TABLE road_blocks ADD COLUMN IF NOT EXISTS road_name varchar(120)",
    "ALTER TABLE road_blocks ADD COLUMN IF NOT EXISTS edge_id integer",
    "ALTER TABLE road_blocks ADD COLUMN IF NOT EXISTS line geometry(LINESTRING, 4326)",
    "ALTER TABLE shelters ADD COLUMN IF NOT EXISTS facility_id integer REFERENCES facilities(id)",
    "ALTER TABLE hazard_zones ADD COLUMN IF NOT EXISTS blocks_routes boolean NOT NULL DEFAULT false",
    "ALTER TABLE citizens ADD COLUMN IF NOT EXISTS age integer",
    "ALTER TABLE citizens ADD COLUMN IF NOT EXISTS gender varchar(12)",
    "ALTER TABLE citizens ADD COLUMN IF NOT EXISTS blood_group varchar(4)",
    "ALTER TABLE citizens ADD COLUMN IF NOT EXISTS medical_notes varchar(200)",
    "ALTER TABLE citizens ADD COLUMN IF NOT EXISTS address varchar(200)",
    "ALTER TABLE citizens ADD COLUMN IF NOT EXISTS relation varchar(20)",
    "ALTER TABLE citizens ADD COLUMN IF NOT EXISTS emergency_contact_name varchar(80)",
    "ALTER TABLE citizens ADD COLUMN IF NOT EXISTS emergency_contact_phone varchar(15)",
    "ALTER TABLE citizens ADD COLUMN IF NOT EXISTS home_lat double precision",
    "ALTER TABLE citizens ADD COLUMN IF NOT EXISTS home_lon double precision",
    "ALTER TABLE citizens ADD COLUMN IF NOT EXISTS consent_at timestamptz",
    "ALTER TABLE citizens ADD COLUMN IF NOT EXISTS added_by integer",
    "ALTER TABLE shelters ADD COLUMN IF NOT EXISTS kind varchar(10) NOT NULL DEFAULT 'official'",
    "ALTER TABLE shelters ADD COLUMN IF NOT EXISTS emergency_id integer REFERENCES emergencies(id)",
    "CREATE INDEX IF NOT EXISTS ix_shelters_emergency_id ON shelters (emergency_id)",
    # shelters opened from the directory before kinds existed: buildings (designated ones stay official)
    "UPDATE shelters s SET kind = 'building' FROM facilities f WHERE s.facility_id = f.id AND s.kind = 'official' AND NOT f.designated",
]


def init_db() -> None:
    """Tables + upgrades. Several worker processes start together: one at a time (session advisory lock)."""
    from . import models  # noqa: F401  (registers tables)
    with engine.connect() as lock_conn:
        lock_conn.execute(text("SELECT pg_advisory_lock(724004)"))
        try:
            with engine.begin() as conn:
                conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
            Base.metadata.create_all(engine)
            with engine.begin() as conn:
                for stmt in UPGRADES:
                    conn.execute(text(stmt))
        finally:
            lock_conn.execute(text("SELECT pg_advisory_unlock(724004)"))
            lock_conn.commit()
