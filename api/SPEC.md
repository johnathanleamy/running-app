# API spec (DRAFT, derived from the code, please correct)

Items marked **[confirm]** are guesses about intent. Fix them before relying on tests built from them.

The API is a FastAPI app in `api/main.py`, run from `api/` (`uvicorn main:app --port 8001`; `npm run dev` in `web/` uses `API_PORT`, default 8001). Port 8000 is left free for the Google sign-in in `fetch_activities.py`. It reads from one of two sources, chosen once at import time by `DATA_SOURCE`:

- `sample` (the default, and anything other than `bigquery`, case-insensitive): `api/sample.py`, made-up data. It needs no GCP access, no secrets folder and no project ID.
- `bigquery`: `api/bq.py`, which reads `raw_telemetry.raw_trackpoints`.

## Configuration and secrets

- The GCP project ID comes from the ingestion pipeline's `ingestion/pipeline/config.py`, `get_project_id()`: `LOL_PROJECT_ID` if set and non-empty, otherwise the first line of `project_id.txt` in the secrets folder, trimmed. Later lines are ignored, and an empty file counts as no ID. The folder is `~/.config/lol-telemetry`, or `LOL_SECRETS_DIR` if set.
- `bq.py` resolves the project ID when it is imported. If neither source gives one, the import raises `RuntimeError` naming `LOL_PROJECT_ID` and the expected `project_id.txt` path, so the API won't start in BigQuery mode.
- No project ID, bucket name or credential appears in the repo. There is no fallback ID, and `GCP_PROJECT_ID` is not read.
- BigQuery authentication uses Application Default Credentials (`gcloud auth application-default login`). The API never reads `client_secret.json` or `token.json`.
- Other settings, all optional:
  - `ATHLETE_ID` (default `athlete_1`): only rows with this `athlete_id` are read.
  - `APP_TIMEZONE` (default `UTC`): an IANA zone used to group activities into calendar days and to pick "today".
  - `BQ_MAX_BYTES_BILLED` (default `1000000000`): set as `maximum_bytes_billed` on every query job, so a larger query fails instead of being billed.

## Caching

- Activity lists and tracks are cached in memory for 300 seconds, keyed by `activities` and `track:<id>`. A repeat request within that window doesn't call the source again; after it, the source is called again.
- A missing track (`None`) is cached too. **[confirm]**

## Endpoints

### `GET /api/health`
- Returns `{"source": "<sample|bigquery>"}`, the lower-cased `DATA_SOURCE`.

### `GET /api/overview`
- Returns `source`, `as_of`, `daily` and `personal_bests`.
- `as_of` is an ISO date. In sample mode it is `sample.AS_OF` (2026-12-04). In BigQuery mode it is today in `APP_TIMEZONE`.
- `daily` has one entry per calendar day with at least one activity, `{"day": "YYYY-MM-DD", "km": <float>}`, sorted by day ascending. `km` sums every activity that started that day, with days taken in `APP_TIMEZONE`, and is rounded to 3 decimals. Days without activities are omitted.
- `personal_bests` always has five entries, in this order: `1 km` (1.0), `5 km` (5.0), `10 km` (10.0), `Half` (21.0975), `Marathon` (42.195). Each has `label`, `km`, `seconds`, `date` and `activity_id`.
  - Activities that count for a distance are those with `km >= 0.98 × distance` and a non-zero `seconds`.
  - The best one is the activity with the lowest average pace (`seconds / km`). `seconds` is `round(pace × distance)`. `date` is that activity's `start` (an ISO timestamp, not a date) and `activity_id` is its ID.
  - With no activity that counts, `seconds`, `date` and `activity_id` are `null`.
  - This is an estimate from whole-activity pace, not the fastest stretch within a run.

### `GET /api/activities?limit=N`
- Returns activity summaries, newest first: `id`, `type`, `start` (ISO timestamp with offset), `km` (3 decimals), `seconds`, `avg_hr` (integer or `null`).
- `limit` defaults to 50 and is clamped to 1–500, so `limit=0` returns 1 item and `limit=10000` returns at most 500. A non-integer `limit` is a 422.
- In BigQuery mode only activities whose `sport` is `Running` (passed as `@sport`) are returned, with `type` `"Run"`. Rides, walks and activities with no sport are left out of the list, daily km and personal bests.
- The same workout can arrive from two sources under two IDs. Activities with the same start, end, point count and distance (to the metre) are collapsed to one, keeping the lowest ID.

### `GET /api/sync` and `POST /api/sync`
Sync pulls new activities from Google Health into BigQuery (`api/sync.py`). It runs in a background thread; the web app polls `GET /api/sync`.

- In sample mode `GET` returns `{"state": "unavailable"}` and `POST` is a 409. Sync never touches sample data.
- `POST` starts a sync and returns 202 with the status. If one is already running it returns 409 and does not start another.
- Before the first sync the status is just `{"state": "idle"}`. After that it has `state` (`running`, `done` or `error`), `started_at`, `finished_at`, `found`, `new`, `processed`, `loaded`, `skipped`, `failed`, `error` and `error_code`.
- A sync:
  1. Gets a Google Health session with `get_authenticated_session(interactive=False)`. It never opens a browser or listens on a port. Without a usable token (none saved, or a refresh Google rejects with `RefreshError`) the sync ends with `state` `error` and `error_code` `not_connected`. Other refresh failures, such as no network, end it with `error_code` `failed`, because signing in again wouldn't help.
  2. Lists activities with `fetch_activity_summaries` (every page) and sets `found`.
  3. Reads the activity IDs already in BigQuery for `ATHLETE_ID` (one parameterised `SELECT DISTINCT activity_id` query). Activities already there, or with ID `Unknown`, are left alone. `new` is the number left.
  4. For each new activity, in listing order: if `has_gps` is false it is skipped with reason `no GPS`, and nothing is downloaded. Otherwise it downloads the TCX to `ingestion/pipeline/data/raw/<id>.tcx`, converts it to `data/staged/<id>.parquet` with `athlete_id` set to `ATHLETE_ID`, then uploads and loads it with `bq_loader`. A file with 0 points is skipped with reason `no GPS points in the TCX` and is not uploaded. Each loaded activity is added to `loaded` as `{id, start, points}`.
  5. An error on one activity adds `{id, error}` to `failed` and the sync moves on. `processed` counts every new activity handled, however it ended.
  6. Ends with `state` `done`, even if some activities failed. An error outside the per-activity loop (listing, the BigQuery ID query) ends it with `state` `error` and `error_code` `failed`.
- If at least one activity was loaded, the API's cache is cleared **before** the final state is published, so a refetch right after `done` sees the new data.
- Activities skipped or failed are retried on the next sync, because they still aren't in BigQuery. **[confirm]** No-GPS activities are re-checked every sync but cost no download.
- The final state is always published, even if clearing the cache raises, so a sync can never stay `running` for good.
- Status lives in memory, so restarting the API forgets the last sync.

### `GET /api/activities/{activity_id}/track`
- Returns `{"activity_id": ..., "points": [...]}`. Each point has `lat`, `lng`, `ele` (nullable), `hr` (nullable) and `t` (ISO timestamp), in recording order.
- An unknown activity is a 404 with `{"detail": "Activity not found"}`.
- In BigQuery mode a track with more than 500 points is thinned by taking every `ceil(n / 500)`th point. The first and last points are always kept, so at most 501 points are returned. A track with 500 points or fewer is returned whole.

## BigQuery source (`bq.py`)

- Queries `` `<project>.raw_telemetry.raw_trackpoints` `` and creates the client lazily, once, with `bigquery.Client(project=<project>)`.
- The athlete ID and activity ID are passed as query parameters (`@athlete`, `@activity`), never formatted into the SQL.
- Rows are deduplicated on `point_id`, keeping the earliest `recorded_at`, because repeat loads append duplicates.
- Per activity: `start` is the earliest `recorded_at`. `km` is the sum of distances between consecutive points ordered by `point_index`, divided by 1000. `seconds` is last minus first `recorded_at`, so pauses are included. `avg_hr` is the mean heart rate, rounded, or `null` if there is none.
- `km` of `NULL` becomes `0`.

## Sample source (`sample.py`)

- Returns the same shapes as `bq.py`, with `type` `"Run"`, for 30 runs between 2026-10-01 and 2026-12-03.
- `track(id)` returns 401 points for a known ID and `None` for an unknown one.

## Not covered

- The Reconnect button in the web app has no endpoint. Signing in still means running `python fetch_activities.py` in `ingestion/pipeline/`.
- There is no authentication: the API is meant to listen only on localhost. **[confirm]**
