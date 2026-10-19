"""Live All-India weather grid and river gauges, with caching that never lets the demo fail.

Sources (no key needed):
  * Open-Meteo Forecast API: current wind (kt), direction, gusts, MSL pressure, temperature and
    hourly rain on a 3 degree grid over India (hydro.INDIA_GRID, 132 points).
  * Open-Meteo Flood API (GloFAS v4): daily river discharge, past 3 days + 7-day forecast, for
    the 20 gauges in hydro.GAUGES at the cells chosen by scripts/build_gauges.py.
Optional:
  * Google Flood Forecasting API (GOOGLE_FLOOD_API_KEY): latest flood status of Google Flood Hub
    gauges in India, added as extra gauges. Written against the public API docs; it has not
    been run here because it needs an approved key.

Every result is cached in memory and in a JSON file (LIVE_CACHE_PATH). If a refresh fails, the
last good data is served ("cached"); with nothing cached, the snapshot committed in
app/data/live_snapshot.json is served ("snapshot").
"""
from __future__ import annotations

import json
import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Optional

import httpx

from ..config import settings
from ..core import hydro

log = logging.getLogger(__name__)

DATA = Path(__file__).resolve().parent.parent / "data"
GAUGE_CELLS = json.loads((DATA / "gauges.json").read_text(encoding="utf-8"))
SNAPSHOT = DATA / "live_snapshot.json"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
FLOOD_URL = "https://flood-api.open-meteo.com/v1/flood"
GOOGLE_URL = "https://floodforecasting.googleapis.com/v1"
GLOFAS_SOURCE = "GloFAS v4 via Open-Meteo"

_mem: dict[str, dict] = {}            # key -> {"at": epoch, "data": ...}
_locks = {k: threading.Lock() for k in ("weather", "weather_outer", "floods", "google")}
OUTER_TTL_S = 3 * 3600          # the coarse surrounding grid changes little and costs 352 API units per refresh
RETRY_AFTER_S = 120             # after a failed refresh, wait this long before trying that feed again
_failed_at: dict[str, float] = {}


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---------- cache plumbing ----------

def _load_file() -> dict:
    try:
        return json.loads(Path(settings.live_cache_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_file() -> None:
    try:
        p = Path(settings.live_cache_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(_mem), encoding="utf-8")
    except OSError as e:
        log.warning("live cache not written: %s", e)


def _snapshot(key: str):
    try:
        return json.loads(SNAPSHOT.read_text(encoding="utf-8"))["raw"].get(key)
    except (OSError, ValueError, KeyError):
        return None


def _refresh(key: str, fetch: Callable[[], object]) -> None:
    try:
        data = fetch()
        _mem[key] = {"at": time.time(), "data": data}
        _failed_at.pop(key, None)
        _save_file()
        log.info("live %s refreshed", key)
    except Exception as e:                                   # network down, slow, rate limit, bad payload
        _failed_at[key] = time.time()
        log.warning("live %s refresh failed: %s", key, str(e)[:200])
    finally:
        _locks[key].release()


def _cached(key: str, ttl_s: int, fetch: Callable[[], object]) -> tuple[object, str, Optional[float]]:
    """(data, status, fetched_at_epoch). status: live | cached | snapshot | unavailable.

    Never waits for the network: stale or missing data is refreshed in a background thread
    (one per feed at a time) and the best data at hand is returned straight away.
    """
    if not _mem:
        _mem.update(_load_file())
    hit = _mem.get(key)
    fresh = hit is not None and time.time() - hit["at"] < ttl_s
    backing_off = time.time() - _failed_at.get(key, 0) < RETRY_AFTER_S
    if not fresh and not backing_off and _locks[key].acquire(blocking=False):
        threading.Thread(target=_refresh, args=(key, fetch), daemon=True).start()
    if hit is not None:
        return hit["data"], "live" if fresh else "cached", hit["at"]
    snap = _snapshot(key)
    return (snap, "snapshot", None) if snap is not None else (None, "unavailable", None)


def _get(url: str, params: dict, attempts: int = 3) -> object:
    """GET with retries: Open-Meteo answers 503 / times out now and then under load."""
    for i in range(attempts):
        try:
            r = httpx.get(url, params=params, timeout=90)     # slow links: this runs in the background anyway
            if r.status_code in (429, 500, 502, 503, 504) and i < attempts - 1:
                time.sleep(4 * (i + 1))
                continue
            r.raise_for_status()
            return r.json()
        except (httpx.TimeoutException, httpx.TransportError):
            if i == attempts - 1:
                raise
            time.sleep(4 * (i + 1))
    raise RuntimeError("unreachable")


# ---------- fetchers (return raw-ish, cacheable JSON) ----------

def fetch_weather(spec: dict = hydro.INDIA_GRID) -> list[dict]:
    pts = hydro.grid_points(spec)
    data: list = []
    for i in range(0, len(pts), 120):           # keep URLs short: 120 locations per request
        chunk = pts[i:i + 120]
        part = _get(FORECAST_URL, {
            "latitude": ",".join(str(p[0]) for p in chunk), "longitude": ",".join(str(p[1]) for p in chunk),
            "current": "temperature_2m,relative_humidity_2m,apparent_temperature,wind_speed_10m,wind_direction_10m,"
                       "wind_gusts_10m,pressure_msl",
            "hourly": "precipitation", "past_days": 1, "forecast_days": 1,
            "wind_speed_unit": "kn", "timezone": "GMT",
        })
        data += part if isinstance(part, list) else [part]
    out = []
    for (la, lo), d in zip(pts, data):
        cur, h = d["current"], d["hourly"]
        now_h = cur["time"][:13] + ":00"
        upto = [i for i, t in enumerate(h["time"]) if t <= now_h]
        last24 = [h["precipitation"][i] or 0 for i in upto[-24:]]
        out.append({"lat": la, "lon": lo, "at": cur["time"] + "Z",
                    "wind_kt": cur["wind_speed_10m"], "wind_dir_deg": cur["wind_direction_10m"],
                    "gust_kt": cur["wind_gusts_10m"], "pressure_hpa": cur["pressure_msl"], "temp_c": cur["temperature_2m"],
                    "humidity_pct": cur.get("relative_humidity_2m"), "feels_c": cur.get("apparent_temperature"),
                    "rain_mm_h": round(h["precipitation"][upto[-1]] or 0, 2) if upto else 0.0,
                    "rain_24h_mm": round(sum(last24), 1)})
    return out


_point_cache: dict[tuple[float, float], tuple[float, dict]] = {}
POINT_TTL_S = 1800


def point_weather(lat: float, lon: float) -> Optional[dict]:
    """Weather now + next 3 days at one place (the citizen app's Home screen), cached per ~10 km
    cell for 30 min. None if Open-Meteo cannot be reached (the caller falls back to the grid)."""
    key = (round(lat, 1), round(lon, 1))
    hit = _point_cache.get(key)
    if hit and time.time() - hit[0] < POINT_TTL_S:
        return hit[1]
    try:
        d = _get(FORECAST_URL, {
            "latitude": key[0], "longitude": key[1],
            "current": "temperature_2m,relative_humidity_2m,apparent_temperature,precipitation,wind_speed_10m,"
                       "wind_direction_10m,wind_gusts_10m,pressure_msl",
            "hourly": "precipitation", "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum,"
                                                "wind_gusts_10m_max,precipitation_probability_max",
            "past_days": 1, "forecast_days": 3, "wind_speed_unit": "kn", "timezone": "Asia/Kolkata",
        }, attempts=1)
    except Exception as e:                                  # noqa: BLE001 - any failure means "use the grid"
        log.warning("point weather failed: %s", str(e)[:200])
        return hit[1] if hit else None
    cur, h, dl = d["current"], d["hourly"], d["daily"]
    now_h = cur["time"][:13] + ":00"
    upto = [i for i, t in enumerate(h["time"]) if t <= now_h]
    out = {
        "at": cur["time"], "source": "Open-Meteo forecast (live)",
        "temp_c": cur.get("temperature_2m"), "feels_c": cur.get("apparent_temperature"),
        "humidity_pct": cur.get("relative_humidity_2m"), "wind_kt": cur.get("wind_speed_10m"),
        "wind_dir_deg": cur.get("wind_direction_10m"), "gust_kt": cur.get("wind_gusts_10m"),
        "pressure_hpa": cur.get("pressure_msl"),
        "rain_24h_mm": round(sum(h["precipitation"][i] or 0 for i in upto[-24:]), 1),
        "rain_1h_max_3h_mm": round(max([h["precipitation"][i] or 0 for i in upto[-3:]] or [0]), 1),
        "days": [{"date": dl["time"][i], "t_max": dl["temperature_2m_max"][i], "t_min": dl["temperature_2m_min"][i],
                  "rain_mm": dl["precipitation_sum"][i], "rain_prob": dl["precipitation_probability_max"][i],
                  "gust_kt": dl["wind_gusts_10m_max"][i]} for i in range(len(dl["time"]))][-3:],
    }
    _point_cache[key] = (time.time(), out)
    return out


def fetch_floods() -> dict:
    ids = [g.id for g in hydro.GAUGES]
    data = _get(FLOOD_URL, {
        "latitude": ",".join(str(GAUGE_CELLS[i]["cell_lat"]) for i in ids),
        "longitude": ",".join(str(GAUGE_CELLS[i]["cell_lon"]) for i in ids),
        "daily": "river_discharge", "past_days": 3, "forecast_days": 7,
    })
    data = data if isinstance(data, list) else [data]
    return {gid: {"time": d["daily"]["time"], "q": d["daily"]["river_discharge"]} for gid, d in zip(ids, data)}


def fetch_google() -> list[dict]:
    """Latest Google Flood Hub status for gauges in India (needs GOOGLE_FLOOD_API_KEY)."""
    r = httpx.post(f"{GOOGLE_URL}/floodStatus:searchLatestFloodStatusByArea", params={"key": settings.google_flood_api_key},
                   json={"regionCode": "IN"}, timeout=25)
    r.raise_for_status()
    out = []
    for s in r.json().get("floodStatuses", []):
        loc = s.get("gaugeLocation") or {}
        if "latitude" not in loc:
            continue
        out.append({"id": f"google:{s.get('gaugeId')}", "google_gauge_id": s.get("gaugeId"),
                    "lat": loc["latitude"], "lon": loc["longitude"], "issued": s.get("issuedTime"),
                    "severity": hydro.GOOGLE_SEVERITY.get(s.get("severity"), "NORMAL"),
                    "trend": hydro.GOOGLE_TREND.get(s.get("forecastTrend"), "STEADY"),
                    "google_severity": s.get("severity")})
    return out


def google_forecast(google_gauge_id: str) -> list[dict]:
    """Forecast discharge ranges for one Google gauge: [{start, end, value}]."""
    r = httpx.get(f"{GOOGLE_URL}/gauges:queryGaugeForecasts",
                  params={"key": settings.google_flood_api_key, "gaugeIds": google_gauge_id,
                          "issuedTimeStart": (_now() - timedelta(days=2)).strftime("%Y-%m-%d")}, timeout=25)
    r.raise_for_status()
    fc = (r.json().get("forecasts") or {}).get(google_gauge_id, {}).get("forecasts") or []
    ranges = fc[-1].get("forecastRanges", []) if fc else []
    return [{"start": x.get("forecastStartTime"), "end": x.get("forecastEndTime"), "value": x.get("value")} for x in ranges]


# ---------- shaping ----------

def gauge_status(gid: str, series: Optional[dict], today: str) -> dict:
    g, cell = hydro.BY_ID[gid], GAUGE_CELLS[gid]
    th = hydro.Thresholds(cell["normal"], cell["warning"], cell["danger"], cell["extreme"])
    times, qs = (series or {}).get("time", []), (series or {}).get("q", [])
    pairs = list(zip(times, qs))
    past = [(t, q) for t, q in pairs if t < today]
    ahead = [(t, q) for t, q in pairs if t >= today]
    cur = ahead[0][1] if ahead else (past[-1][1] if past else None)
    fc = [q for _, q in ahead[1:]]
    peak = max((q for _, q in ahead if q is not None), default=cur)
    return {
        "id": gid, "name": g.name, "river": g.river, "state": g.state,
        "lat": cell["cell_lat"], "lon": cell["cell_lon"],
        "current_discharge_cms": cur, "normal_discharge_cms": th.normal, "warning_level_cms": th.warning,
        "danger_level_cms": th.danger, "extreme_level_cms": th.extreme,
        "ratio_to_normal": round(cur / th.normal, 1) if cur is not None and th.normal else None,
        "trend": hydro.trend(cur, fc), "severity": hydro.severity(cur, th),
        "forecast_peak_cms": peak, "forecast_severity": hydro.severity(peak, th),
        "forecast_7d": [{"date": t, "discharge_cms": q} for t, q in ahead[:7]],
        "past_3d": [{"date": t, "discharge_cms": q} for t, q in past[-3:]],
        "thresholds_basis": f"percentiles of GloFAS daily flow {cell['years']} (p50/p90/p98/p99.8), not CWC danger marks",
        "source": GLOFAS_SOURCE,
    }


def overview() -> dict:
    weather, w_status, w_at = _cached("weather", settings.live_weather_ttl_s, fetch_weather)
    floods, f_status, f_at = _cached("floods", settings.live_flood_ttl_s, fetch_floods)
    outer, o_status, o_at = _cached("weather_outer", OUTER_TTL_S, lambda: fetch_weather(hydro.OUTER_GRID))
    today = _now().strftime("%Y-%m-%d")
    if f_status == "snapshot" or (f_at and datetime.fromtimestamp(f_at, timezone.utc).strftime("%Y-%m-%d") != today):
        # Old data: show it as of the day it was fetched, so "current" is still the first day of that forecast.
        today = min((s["time"][3] for s in (floods or {}).values() if len(s.get("time", [])) > 3), default=today)
    gauges = [gauge_status(g.id, (floods or {}).get(g.id), today) for g in hydro.GAUGES]

    google_status, google = "off", []
    if settings.google_flood_api_key:
        google, google_status, _ = _cached("google", settings.live_flood_ttl_s, fetch_google)
        google = google or []

    iso = lambda t: datetime.fromtimestamp(t, timezone.utc).isoformat() if t else None  # noqa: E731
    for p in weather or []:
        p["india"] = hydro.in_india_watch(p["lat"], p["lon"])
    ours = [p for p in weather or [] if p["india"]]
    counts = {s: sum(1 for g in gauges if g["severity"] == s) for s in hydro.SEVERITIES}
    return {
        # The newest feed time, not "now": the answer stays byte-identical until a feed refreshes (ETag / 304).
        "generated_at": iso(max([t for t in (w_at, f_at, o_at) if t] or [0])) or _now().isoformat(),
        "status": {"weather": w_status, "floods": f_status, "google_flood_api": google_status},
        "fetched_at": {"weather": iso(w_at), "floods": iso(f_at), "weather_outer": iso(o_at)},
        "sources": {"weather": "Open-Meteo forecast API (live)", "floods": GLOFAS_SOURCE,
                    "google": "Google Flood Forecasting API" if settings.google_flood_api_key else None},
        "grid": {**hydro.INDIA_GRID, "points": weather or []},
        "grid_outer": {**hydro.OUTER_GRID, "points": outer or [], "status": o_status},
        "gauges": gauges,
        "google_gauges": google,
        # Extremes over India and its seas only (hydro.INDIA_WATCH), from the forecast model, not stations.
        "summary": {"gauges": counts, "max_wind_kt": max((p["wind_kt"] or 0 for p in ours), default=None),
                    "max_rain_24h_mm": max((p["rain_24h_mm"] or 0 for p in ours), default=None)},
    }


def raw_for_snapshot() -> dict:
    """What scripts/snapshot_live.py writes to app/data/live_snapshot.json."""
    return {k: v["data"] for k, v in _mem.items() if k in ("weather", "floods", "weather_outer")}


def warm() -> None:
    """Fill the cache in the background at startup so the first dashboard load is instant."""
    threading.Thread(target=lambda: _safe(overview), daemon=True).start()


def _safe(fn):
    try:
        fn()
    except Exception:
        log.exception("live warm-up failed")
