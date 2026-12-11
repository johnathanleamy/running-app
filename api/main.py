"""Local API for the React app.

DATA_SOURCE=sample (default) serves made-up data; DATA_SOURCE=bigquery queries GCP
with your Application Default Credentials.
"""
import datetime as dt
import os
import time
from collections import defaultdict
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException

DATA_SOURCE = os.environ.get("DATA_SOURCE", "sample").lower()
TIMEZONE = ZoneInfo(os.environ.get("APP_TIMEZONE", "UTC"))
CACHE_SECONDS = 300

if DATA_SOURCE == "bigquery":
    import bq as source
else:
    import sample as source

try:
    # Newer FastAPI turns on OpenTelemetry when opentelemetry-api is installed (google-cloud-bigquery
    # pulls it in), and that fails with some opentelemetry-api versions. This API doesn't need it.
    app = FastAPI(title="Telemetry API", telemetry={"exclude": lambda scope: True})
except TypeError:  # FastAPI versions without the telemetry option
    app = FastAPI(title="Telemetry API")
_cache = {}


def _cached(key, fn):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1]
    value = fn()
    _cache[key] = (time.time(), value)
    return value


def _activities():
    return _cached("activities", source.activities)


PB_DISTANCES = [("1 km", 1.0), ("5 km", 5.0), ("10 km", 10.0), ("Half", 21.0975), ("Marathon", 42.195)]


def _personal_bests(acts):
    """Best average-pace effort among activities at least as long as each distance.

    This is an estimate from whole-activity pace, not the fastest split within a run.
    """
    out = []
    for label, km in PB_DISTANCES:
        best = None
        for a in acts:
            if a["km"] >= km * 0.98 and a["seconds"]:
                pace = a["seconds"] / a["km"]
                if best is None or pace < best[0]:
                    best = (pace, a)
        out.append({
            "label": label,
            "km": km,
            "seconds": round(best[0] * km) if best else None,
            "date": best[1]["start"] if best else None,
            "activity_id": best[1]["id"] if best else None,
        })
    return out


@app.get("/api/health")
def health():
    return {"source": DATA_SOURCE}


@app.get("/api/overview")
def overview():
    acts = _activities()
    if DATA_SOURCE == "sample":
        as_of = source.AS_OF
    else:
        as_of = dt.datetime.now(TIMEZONE).date()
    daily = defaultdict(float)
    for a in acts:
        day = dt.datetime.fromisoformat(a["start"]).astimezone(TIMEZONE).date()
        daily[day] += a["km"]
    return {
        "source": DATA_SOURCE,
        "as_of": as_of.isoformat(),
        "daily": [{"day": d.isoformat(), "km": round(km, 3)} for d, km in sorted(daily.items())],
        "personal_bests": _personal_bests(acts),
    }


@app.get("/api/activities")
def activities(limit: int = 50):
    return _activities()[: max(1, min(limit, 500))]


@app.get("/api/sync")
def sync_status():
    if DATA_SOURCE != "bigquery":
        return {"state": "unavailable"}
    import sync
    return sync.status()


@app.post("/api/sync", status_code=202)
def start_sync():
    """Starts pulling new activities from Google Health into BigQuery. Poll GET /api/sync."""
    if DATA_SOURCE != "bigquery":
        raise HTTPException(status_code=409, detail="Sync needs DATA_SOURCE=bigquery. The app is showing sample data.")
    import sync
    if not sync.start(on_loaded=_cache.clear):
        raise HTTPException(status_code=409, detail="A sync is already running.")
    return sync.status()


@app.get("/api/activities/{activity_id}/track")
def track(activity_id: str):
    points = _cached(f"track:{activity_id}", lambda: source.track(activity_id))
    if points is None:
        raise HTTPException(status_code=404, detail="Activity not found")
    return {"activity_id": activity_id, "points": points}
