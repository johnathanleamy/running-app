# Running App

A personal running dashboard built on a small data pipeline. It pulls GPS runs from the Google Health API, stores every trackpoint in BigQuery, and shows them in a local React app: distance per day, personal-best estimates, and each run's route, elevation and heart rate.

**Stack:** Python, FastAPI, PyArrow, Google Cloud Storage, BigQuery, React, TypeScript, Vite, pytest, Vitest

```
Google Health API ──OAuth──► TCX ──► Parquet ──► Cloud Storage ──► BigQuery
                                                                      │
                       Browser (React, :5173) ──/api──► FastAPI (:8001)
```

## How it runs

The app runs entirely on your own machine. There's no hosted server, and nothing secret is stored in the repo or the browser.

**Starting it.** One command in `web/` (`npm run dev`) starts two processes side by side: the FastAPI service on port 8001 and the Vite dev server on port 5173. The browser only ever talks to the React app, and Vite forwards every `/api/...` request to the local API. Port 8000 is left free for the Google sign-in.

**Choosing the data.** The API reads from one of two sources, picked when it starts by the `DATA_SOURCE` setting:

- **Sample data** (the default) is a generated set of made-up runs. Anyone can clone the repo and see the app working without a Google Cloud account.
- **BigQuery** reads real trackpoints from the `raw_telemetry.raw_trackpoints` table, using your own `gcloud` login. Every query has a byte limit, so a runaway query fails instead of running up a bill, and results are cached in memory for five minutes.

The header shows which source is active.

**Getting runs in.** You sign in to Google Health once by running `fetch_activities.py`. It opens a browser for OAuth and saves a refresh token in a config folder outside the repo (`~/.config/lol-telemetry/`). After that, the **Sync activities** button in the app does the rest in a background thread:

1. List every activity in Google Health, following pagination.
2. Skip anything already in BigQuery, and anything without GPS.
3. Download each new activity's TCX file and convert it to a typed Parquet file, one row per GPS point.
4. Upload the Parquet to Cloud Storage and load it into BigQuery.

The app polls for progress and shows it in a banner ("Syncing 3 of 19 new activities…"). When the sync finishes, the pages refresh. If the saved sign-in has expired, Sync says so and never opens a browser by itself. Each pipeline stage can also be run by hand as a script from `ingestion/pipeline/`.

**What you see.** The Overview page shows kilometres per day and estimated bests for 1 km, 5 km, 10 km, half marathon and marathon. The Activities page lists runs newest first, and each one shows its stats, its route drawn from GPS points, and elevation and heart-rate traces.

**Configuration.** The Google Cloud project ID, the Cloud Storage bucket name and the OAuth client are read from environment variables (`LOL_PROJECT_ID`, `LOL_BUCKET`) or from files in `~/.config/lol-telemetry/`. None of them appear in the code. Setup details and every setting are in [`web/README.md`](web/README.md).

## Project layout

| Folder | What it is | Spec |
|---|---|---|
| `ingestion/pipeline/` | OAuth sign-in, TCX download, TCX → Parquet, Parquet → Cloud Storage → BigQuery, a one-off migration | [`ingestion/SPEC.md`](ingestion/SPEC.md) |
| `api/` | FastAPI service: overview, activities, routes, and Sync | [`api/SPEC.md`](api/SPEC.md) |
| `web/` | React + TypeScript front end | [`web/SPEC.md`](web/SPEC.md) |

## How it was developed

- **Specs first, then tests.** Each part has a `SPEC.md` describing how it should behave: what every endpoint returns, how edge cases are handled, which errors propagate. Tests are written against the spec, not the code. Points that were guesses about intent are marked **[confirm]** until they're settled, so tests don't lock in accidental behaviour.
- **Tested without the cloud.** The pytest suites fake Google Cloud and the Google Health API and point the config folder at a temporary directory. They run on any machine with no credentials, and never touch real data or real billing. The front end's formatting and sync-message logic is covered by Vitest.
- **Secrets kept out from the start.** All config is resolved in one module (`ingestion/pipeline/config.py`), which the API reuses. GPS data, tokens and IDs are git-ignored.
- **Built incrementally on real data.** The pipeline began as three scripts run by hand. Then came a sample-data API and front end, and finally in-app Sync. Running Sync against real data turned up issues that drove later changes: paginating the activity list, recovering from an expired sign-in, storing each activity's sport so only runs are shown, and merging the same workout sent by two sources.
- **The schema has one source of truth.** The Parquet schema is written explicitly and loaded with no autodetection, so the BigQuery table DDL in `ingestion/SPEC.md` has to match it exactly. The table is partitioned by day and clustered by activity.

## Limitations and next steps

- **Personal bests are estimates.** They're based on each run's average pace. The next step is to compute true best efforts from trackpoints.
- **No heart rate yet.** Heart rate isn't currently recorded, so those fields are empty.
- **Every API request scans the whole trackpoints table.** Filtering on the date partition or adding summary views would cut that.
- **The banner repeats skipped activities.** Activities without GPS are re-checked on every sync, so the banner reports them each time.

