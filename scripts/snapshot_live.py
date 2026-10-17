"""Save the API's current live feeds as the offline fallback snapshot.

    python scripts/snapshot_live.py        # writes backend/app/data/live_snapshot.json

If the internet is down and nothing is cached yet, /api/live/overview serves this snapshot
(status "snapshot"), so the live monitor never comes up empty in a demo. Rebuild the API
image afterwards (docker compose up -d --build api) so the container has the new file.
"""
import json
import os
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000").rstrip("/")
KEY = os.environ.get("SURAKSHA_OFFICIAL_KEY", "suraksha2026")
OUT = Path(__file__).resolve().parent.parent / "backend" / "app" / "data" / "live_snapshot.json"

req = urllib.request.Request(API + "/api/live/raw", headers={"X-Official-Key": KEY})
with urllib.request.urlopen(req, timeout=120) as r:
    raw = json.loads(r.read())
if not raw.get("weather") or not raw.get("floods"):
    sys.exit("the API has no live data cached yet; open /api/live/overview once with internet and retry")
OUT.write_text(json.dumps({"saved_at": datetime.now(timezone.utc).isoformat(), "raw": raw}), encoding="utf-8")
print(f"wrote {OUT} ({OUT.stat().st_size // 1024} KB): {len(raw['weather'])} grid points, "
      f"{len(raw.get('weather_outer') or [])} outer grid points, {len(raw['floods'])} gauges")
