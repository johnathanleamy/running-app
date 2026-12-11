# Ingestion spec (DRAFT, derived from the code, please correct)

Items marked **[confirm]** are guesses about intent. Fix them before relying on tests built from them.

## fetch_activities.py

- `get_authenticated_session()` returns a `requests.Session` with a valid `Authorization: Bearer` header.
  - Reuses `token.json` if present and valid. Secrets are read from `~/.config/lol-telemetry/` (or `LOL_SECRETS_DIR`), not the current directory.
  - Refreshes the token if expired and a refresh token exists.
  - Otherwise runs the browser OAuth flow from `client_secret.json` and saves `token.json`.
  - With `interactive=False` (used by the API's Sync) it never opens the browser. A missing or invalid token with no refresh token, or a refresh that fails with `RefreshError`, raises `NotConnectedError`. Other errors from a refresh, such as a network `TransportError`, propagate unchanged. The default is `interactive=True`, and then a refresh Google rejects with `RefreshError` falls back to the browser flow, which replaces `token.json`. Other refresh errors still propagate.
- Scopes: Google Health `activity_and_fitness.readonly` and `location.readonly`.
- `summarize_activity(point)` returns `{id, start, type, distance_m, has_gps}`: ID (last segment of `name`), start time, exercise type, distance in metres (`distanceMillimeters / 1000`), has-GPS flag.
  - Missing fields fall back to `Unknown`, `Unknown`, `UNKNOWN`, `0.0` and `False`. It must not crash on missing fields.
- `fetch_activity_summaries(session)` GETs the exercise data points and returns one summary per point. HTTP errors raise.
- `list_recent_activities(session)` prints those summaries as a table, one row per activity.
  - `fetch_activity_summaries` follows `nextPageToken` (sent back as the `pageToken` query parameter) until a page has none or an empty one, and returns the summaries of every page in order. A token seen before also ends the listing. After `MAX_PAGES` (500) pages it raises `RuntimeError`. An HTTP error on any page raises.

## export_tcx.py

- `download_tcx_payload` GETs `.../dataPoints/{id}:exportExerciseTcx?alt=media`, raises on HTTP error, and writes the raw bytes to the given path.
- `generate_file_sha256` returns the hex SHA-256 of the file contents.
- `strip_namespace` removes the XML namespace, e.g. `{ns}Lap` becomes `Lap`, and leaves tags without one unchanged.
- `parse_tcx_to_parquet` converts a TCX file to Snappy Parquet, one row per Trackpoint, and returns the number of rows written:
  - A point is kept only if it has latitude, longitude and time. Others are dropped and don't consume a `point_index`.
  - `recorded_at` is stored as UTC with microsecond precision.
  - `point_id` is `{activity_id}_{lap_index}_{point_counter}`. `point_index` is the counter, which runs across the whole activity and does not reset per lap. **[confirm]**
  - `segment_index` is the lap index. `track_index` is always 0. **[confirm]** Multiple Tracks per Lap are not distinguished.
  - Heart rate comes from `HeartRateBpm/Value`. Cadence comes from `Cadence`, and a `RunCadence` extension overrides it.
  - Altitude, heart rate and cadence may be null.
  - Every row carries the SHA-256 of the source TCX in `source_file_sha256`, and the default `athlete_id` is `athlete_1`.
  - Every row carries `sport`, the `Sport` attribute of the first `<Activity>` (`Running`, `Biking`, `Other`), or null if it has none. `read_sport_from_file(path)` returns the same value.
  - The output schema is exactly the 14 columns defined in the code. Any change must be mirrored in the BigQuery table.
  - A file with no valid points produces an empty Parquet with that schema. **[confirm]**
- Running as a script: `python export_tcx.py <id>` writes `data/raw/<id>.tcx` and `data/staged/<id>.parquet`.

## bq_loader.py

- The project ID comes from `LOL_PROJECT_ID` or `~/.config/lol-telemetry/project_id.txt`. The module raises `RuntimeError` on import if neither is set.
- The bucket comes from `LOL_BUCKET` or the first line of `bucket.txt` in the secrets folder, read when uploading, so importing the module doesn't need it. Neither set raises `RuntimeError` before any client is created.
- `upload_parquet_to_gcs(path)` uploads to `gs://<bucket>/staged_telemetry/<filename>` and returns that URI. `GoogleAPIError` propagates to the caller.
- `load_gcs_to_bigquery(uri)` runs a Parquet load job into `raw_telemetry.raw_trackpoints` with `WRITE_APPEND` and no schema autodetect. It waits for the job and prints the table's row count. `GoogleAPIError` propagates to the caller.
- The functions never call `sys.exit`, because the API's Sync calls them in-process.
- As a script it needs one argument, the Parquet path. It exits with code 1 if the argument is missing, the file doesn't exist, or the upload or load raises `GoogleAPIError` (after printing the error).
- As a script it refuses repeat loads: if any `activity_id` in the file already has rows in the table (`loaded_activity_ids`), it prints that and exits 1 without uploading. A file with no rows exits 0 without uploading. The script body is `main(argv)`, which returns the exit code.
- `load_gcs_to_bigquery` itself still appends without checking. Sync checks the loaded IDs before calling it.

## migrate_sport.py

One-time migration, safe to re-run. `python migrate_sport.py` is a dry run that prints the sports found and the number of repeated rows. `--apply` adds the `sport` column, fills it from `data/raw/<id>.tcx` (downloading missing files), and rebuilds the table with one row per `point_id`, keeping its partitioning and clustering.

### BigQuery table DDL

The dataset `raw_telemetry` and the table are created by hand, in the same location as the bucket. A GCS load job requires the dataset and bucket to share a location. The Parquet `int32` columns load into `INT64`.

```sql
CREATE TABLE `raw_telemetry.raw_trackpoints` (
  point_id           STRING,
  activity_id        STRING,
  athlete_id         STRING,
  track_index        INT64,
  segment_index      INT64,
  point_index        INT64,
  recorded_at        TIMESTAMP,
  latitude           FLOAT64,
  longitude          FLOAT64,
  elevation_meters   FLOAT64,
  heart_rate_bpm     INT64,
  cadence_rpm        INT64,
  source_file_sha256 STRING,
  sport              STRING
)
PARTITION BY DATE(recorded_at)
CLUSTER BY activity_id;
```
