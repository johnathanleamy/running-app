# Telemetry web app

A React front end (`web/`) and a small Python API (`../api/`) that run on your machine. The browser talks only to the local API; the API queries BigQuery with your own gcloud login, so no key is stored in the repo or the browser.

```
Browser (localhost:5173) ──/api──► Python API (localhost:8001) ──► BigQuery
```

## First-time setup

From the repo root:

```bash
# Python API
python -m venv api/.venv
api/.venv/Scripts/python -m pip install -r api/requirements.txt   # macOS/Linux: api/.venv/bin/python

# React app
cd web
npm install
```

## Run it

```bash
cd web
npm run dev          # starts the API on :8001 and React on :5173
```

To use another port for the API, set `API_PORT` (for example `API_PORT=8100 npm run dev`). `npm run dev` passes it to both the API and Vite's proxy; if you start the halves separately, set it for both. Port 8000 is left free for the Google sign-in.

Open http://localhost:5173. By default the API serves **sample data**, so this works without GCP.

`npm run dev:web` and `npm run dev:api` start either half on its own.

## Use real BigQuery data

1. Set the GCP project ID the same way as the ingestion pipeline (see `ingestion/SPEC.md`): put it on one line in `~/.config/lol-telemetry/project_id.txt`, or set `LOL_PROJECT_ID`. `LOL_SECRETS_DIR` moves that folder. The API reads it through `ingestion/pipeline/config.py` and won't start in BigQuery mode without it.

2. Install the [Google Cloud CLI](https://cloud.google.com/sdk/docs/install) and log in for local apps:

   ```bash
   gcloud auth application-default login
   gcloud auth application-default set-quota-project <your-project-id>
   ```

   Your Google account needs **BigQuery Data Viewer** on the `raw_telemetry` dataset and **BigQuery Job User** on the project.

3. Start with the BigQuery source:

   ```powershell
   # PowerShell
   $env:DATA_SOURCE = "bigquery"; npm run dev
   ```

   ```bash
   # bash
   DATA_SOURCE=bigquery npm run dev
   ```

The header pill shows which source is active.

### API settings (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `DATA_SOURCE` | `sample` | `sample` or `bigquery` |
| `LOL_PROJECT_ID` | from `project_id.txt` | Project holding `raw_telemetry.raw_trackpoints`; overrides the file |
| `LOL_SECRETS_DIR` | `~/.config/lol-telemetry` | Folder holding `project_id.txt` and `bucket.txt` |
| `LOL_BUCKET` | from `bucket.txt` | Cloud Storage bucket Sync stages Parquet in; needed only for Sync |
| `ATHLETE_ID` | `athlete_1` | Rows to read |
| `APP_TIMEZONE` | `UTC` | Timezone for grouping runs into days, e.g. `Europe/London` |
| `BQ_MAX_BYTES_BILLED` | `1000000000` | A query that would scan more than this fails instead of being billed |

Results are cached in memory for 5 minutes, so reloading the page doesn't re-query BigQuery.

## API endpoints

- `GET /api/health`: active data source
- `GET /api/overview`: km per day, personal bests, and the "as of" date
- `GET /api/activities?limit=50`: activity summaries, newest first
- `GET /api/activities/{id}/track`: up to ~500 points for the route and charts
- `POST /api/sync`: start pulling new activities from Google Health into BigQuery (BigQuery mode only)
- `GET /api/sync`: progress and result of the current or last sync

## Sync

**Sync activities** pulls activities from Google Health that aren't in BigQuery yet: it downloads each TCX, converts it to Parquet, uploads it to GCS and loads it, the same as running the three ingestion scripts by hand. It needs BigQuery mode and a saved Google sign-in. If you haven't signed in yet, run `python fetch_activities.py` in `ingestion/pipeline/` once first. It signs in on port 8000, so the app can stay running. Sync never opens a browser itself.

Sync needs the same access as running `bq_loader.py` by hand, since it calls the same functions with the same gcloud login. If that works for you, Sync will too.

## Known limits

- Only runs are shown (TCX `Sport="Running"`). The same workout sent by two sources is shown once.
- No heart rate is recorded at the moment, so heart rate is always empty.
- **Personal bests are estimates** from each activity's average pace, not the fastest stretch within a run.
- Distance is summed from GPS points, so it can differ slightly from the watch's figure. Duration includes pauses.
- Each request reads the whole `raw_trackpoints` table (deduplicated on `point_id`). That's fine at personal scale; partitioning the table by date or adding summary views would cut it later.
- The Reconnect button isn't wired up.
