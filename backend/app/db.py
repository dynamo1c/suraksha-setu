from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import settings

engine = create_engine(settings.database_url, pool_pre_ping=True)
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
]


def init_db() -> None:
    from . import models  # noqa: F401  (registers tables)
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        for stmt in UPGRADES:
            conn.execute(text(stmt))
