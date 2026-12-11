# Web app spec (DRAFT, derived from the code, please correct)

Items marked **[confirm]** are guesses about intent. Fix them before relying on tests built from them.

A Vite + React + TypeScript app in `web/`. It talks only to the local API (see `api/SPEC.md`) through relative `/api/...` URLs, which Vite proxies to `http://localhost:<API_PORT>` in development (default 8001). `scripts/run-api.mjs` starts the API on the same `API_PORT` and exits with an error if it isn't a port number.

## Configuration and secrets

- The web app holds no project ID, credential or secret, and reads no environment variables. Everything GCP-related stays in the API and in `~/.config/lol-telemetry/`.
- No absolute API URL appears in `web/src`; the only place the API's address appears is the Vite proxy.

## Formatting helpers (`src/format.ts`)

Calendar days are handled as UTC dates, so `YYYY-MM-DD` keys never shift with the browser's timezone.

- `parseDay("2026-12-04")` is midnight UTC on that date, and `dayKey(parseDay(k)) === k` for any valid key.
- `addDays(d, n)` moves by exactly `n × 24` hours; negative `n` goes back. Crossing a month or year end gives the right key.
- `shortDate` gives `"4 Dec"`. `longDate` gives `"Fri 4 Dec 2026"`. Both use the UTC date.
- `duration(seconds)` rounds to whole seconds and gives `m:ss` under an hour (`"5:07"`, `"0:00"`) and `h:mm:ss` from an hour up (`"1:02:03"`).
- `pace(seconds, km)` gives `"m:ss /km"`. Seconds round to the nearest whole second, and a value that rounds to 60 carries into the minute (`"5:00 /km"`, never `"4:60 /km"`). `km` of 0 gives `"—"`.
- `activityTime(iso)` gives the start in the browser's local time as `"Thu 3 Dec, 07:12"` (en-GB, 24-hour). **[confirm]** This is the one place local time is used.

## API client (`src/api.ts`)

- `useApi(path)` returns `{ loading, data?, error? }`. A `null` path skips the request and is not loading.
- A non-2xx response becomes an error. The message is the JSON body's `detail` if there is one, otherwise `"<status> <statusText>"`.
- A response that arrives after the path changed or the component unmounted is ignored.

## Pages

- Navigation uses the URL hash: `#activities` shows Activities, and anything else shows Overview.
- The header pill shows `BigQuery` or `sample data` from `/api/health`. If that request fails, a banner says the API can't be reached.

### Sync
- The **Sync activities** button is enabled only when `/api/health` reports `bigquery`. Otherwise it is disabled, with a tooltip saying Sync needs `DATA_SOURCE=bigquery`.
- Clicking it POSTs `/api/sync`, then polls `GET /api/sync` every 2 seconds until the state isn't `running`. While running, the button reads **Syncing…** and is disabled.
- If the POST fails because a sync is already running (for example from another tab), the app follows that sync instead of showing an error.
- On load, a sync that is already running is picked up and followed. A finished sync from before the page loaded isn't shown.
- A banner under the header shows progress and the result (`syncMessage` in `src/sync.ts`):
  - Running: "Checking Google Health for new activities…" until `new` is known, then "Syncing k of n new activities…", or "No new activities. Finishing…" when `new` is 0.
  - Done with nothing loaded, skipped or failed: "Already up to date."
  - Done otherwise: how many were synced, how many were skipped without GPS, and each failure with its ID and error. Singular and plural follow the count.
  - `not_connected`: explains running `python fetch_activities.py` in `ingestion/pipeline` to sign in.
  - Other errors: "Sync failed: <error>".
- The banner is styled as an error when the sync failed or any activity failed. It has a **Dismiss** button once the sync is no longer running.
- When a sync finishes having loaded at least one activity, the current page remounts and refetches its data.

### Overview
- All windows end on the API's `as_of` date, not the browser's today.
- **Past 7 days** and **Past 30 days** sum km over the 7 and 30 days ending on `as_of`, inclusive. Each compares with the 7 or 30 days before that: `↑ n%` or `↓ n%`, `↑ new` if the earlier window had none, and `No change` if both are zero.
- **Runs, past 30 days** counts days with any km (not activities). **[confirm]**
- **Longest run, past 30 days** is the day with the most km; ties go to the earliest day. **[confirm]** It shows `—` and "No runs yet" when there are none.
- The distance chart toggles between the 7- and 30-day windows.
- Personal bests show the time and pace, or "Not run yet". A **New** badge appears when the PB date is within the 30 days ending on `as_of`.
- The run calendar starts on the `as_of` month and can't go before the first month with data or after the `as_of` month. Days of 10 km or more are styled differently from shorter runs.

### Activities
- Lists activities newest first and selects the first one by default.
- The detail shows distance, duration, average heart rate and pace, using `—` where a value is missing or the distance is 0.
- The route is drawn when there are at least 2 points. Heart-rate and elevation charts are drawn when there are at least 2 non-null readings, and null readings leave gaps in the line.

## Testing scope

Only `src/format.ts` and `syncMessage` in `src/sync.ts` are pure enough for unit tests today. The page components need a DOM test setup (jsdom and Testing Library), which isn't installed. **[confirm]** Whether to add it.
