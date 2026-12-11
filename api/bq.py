"""BigQuery source. Reads raw_trackpoints directly, deduplicating on point_id."""
import os
import sys
from pathlib import Path

from google.cloud import bigquery

# Share the ingestion pipeline's config so the project ID comes from the same place:
# LOL_PROJECT_ID, or project_id.txt in ~/.config/lol-telemetry (LOL_SECRETS_DIR overrides).
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ingestion" / "pipeline"))
from config import get_project_id  # noqa: E402

PROJECT_ID = get_project_id()
TABLE = f"`{PROJECT_ID}.raw_telemetry.raw_trackpoints`"
ATHLETE_ID = os.environ.get("ATHLETE_ID", "athlete_1")
MAX_BYTES = int(os.environ.get("BQ_MAX_BYTES_BILLED", 1_000_000_000))  # a query over 1 GB fails instead of billing
MAX_TRACK_POINTS = 500

_client = None


def _bq():
    global _client
    if _client is None:
        # Uses Application Default Credentials: `gcloud auth application-default login`
        _client = bigquery.Client(project=PROJECT_ID)
    return _client


def _run(sql, params):
    cfg = bigquery.QueryJobConfig(maximum_bytes_billed=MAX_BYTES, query_parameters=params)
    return list(_bq().query(sql, job_config=cfg).result())


# Repeat loads duplicate rows, so keep one row per point_id.
_DEDUPED = f"""
  SELECT * FROM {TABLE}
  WHERE athlete_id = @athlete
  QUALIFY ROW_NUMBER() OVER (PARTITION BY point_id ORDER BY recorded_at) = 1
"""


# The TCX <Activity Sport="..."> value of the activities the app shows.
SPORT = "Running"


def activities():
    """Runs only. The same workout can arrive from two sources under two activity IDs, with
    identical tracks; those are collapsed to one, keeping the lowest ID."""
    sql = f"""
    WITH pts AS ({_DEDUPED}),
    seg AS (
      SELECT activity_id, sport, recorded_at, heart_rate_bpm, latitude, longitude,
        LAG(latitude) OVER w AS prev_lat, LAG(longitude) OVER w AS prev_lng
      FROM pts
      WINDOW w AS (PARTITION BY activity_id ORDER BY point_index)
    ),
    acts AS (
      SELECT
        activity_id AS id,
        ANY_VALUE(sport) AS sport,
        MIN(recorded_at) AS start,
        MAX(recorded_at) AS finish,
        COUNT(*) AS points,
        SUM(IF(prev_lat IS NULL, 0,
          ST_DISTANCE(ST_GEOGPOINT(longitude, latitude), ST_GEOGPOINT(prev_lng, prev_lat)))) / 1000 AS km,
        TIMESTAMP_DIFF(MAX(recorded_at), MIN(recorded_at), SECOND) AS seconds,
        AVG(heart_rate_bpm) AS avg_hr
      FROM seg
      GROUP BY activity_id
    )
    SELECT id, start, km, seconds, avg_hr
    FROM acts
    WHERE sport = @sport
    QUALIFY ROW_NUMBER() OVER (PARTITION BY start, finish, points, CAST(ROUND(km * 1000) AS INT64) ORDER BY id) = 1
    ORDER BY start DESC
    """
    rows = _run(sql, [
        bigquery.ScalarQueryParameter("athlete", "STRING", ATHLETE_ID),
        bigquery.ScalarQueryParameter("sport", "STRING", SPORT),
    ])
    return [{
        "id": r["id"],
        "type": "Run",
        "start": r["start"].isoformat(),
        "km": round(r["km"] or 0, 3),
        "seconds": r["seconds"],
        "avg_hr": round(r["avg_hr"]) if r["avg_hr"] is not None else None,
    } for r in rows]


def track(activity_id: str):
    sql = f"""
    WITH pts AS ({_DEDUPED})
    SELECT latitude, longitude, elevation_meters, heart_rate_bpm, recorded_at
    FROM pts
    WHERE activity_id = @activity
    ORDER BY point_index
    """
    rows = _run(sql, [
        bigquery.ScalarQueryParameter("athlete", "STRING", ATHLETE_ID),
        bigquery.ScalarQueryParameter("activity", "STRING", activity_id),
    ])
    if not rows:
        return None
    step = max(1, -(-len(rows) // MAX_TRACK_POINTS))
    keep = rows[::step]
    if keep[-1] is not rows[-1]:
        keep.append(rows[-1])
    return [{
        "lat": r["latitude"],
        "lng": r["longitude"],
        "ele": r["elevation_meters"],
        "hr": r["heart_rate_bpm"],
        "t": r["recorded_at"].isoformat(),
    } for r in keep]


def loaded_activity_ids() -> set:
    """IDs of the activities already in BigQuery for this athlete."""
    sql = f"SELECT DISTINCT activity_id FROM {TABLE} WHERE athlete_id = @athlete"
    rows = _run(sql, [bigquery.ScalarQueryParameter("athlete", "STRING", ATHLETE_ID)])
    return {r["activity_id"] for r in rows}
