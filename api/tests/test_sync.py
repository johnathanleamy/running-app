"""api/SPEC.md "GET /api/sync and POST /api/sync", plus bq.loaded_activity_ids.

The ingestion stages (fetch_activities, export_tcx, bq_loader) are replaced with fakes, so no
Google API, GCS or BigQuery call is made. bigquery.Client is the FakeClient from conftest.
Sync runs in a background thread; tests wait for it by polling GET /api/sync with a timeout,
or hold it inside a fake with a threading.Event.
"""
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

WAIT_SECONDS = 5
ATHLETE = "runner_zq9"
STATUS_KEYS = {
    "state", "started_at", "finished_at", "found", "new", "processed",
    "loaded", "skipped", "failed", "error", "error_code",
}


# --- Fakes --------------------------------------------------------------------------------


class FakePipeline:
    """Fakes for the ingestion functions Sync calls. Records every call."""

    def __init__(self, not_connected_error):
        self.NotConnectedError = not_connected_error
        self.session = object()
        self.summaries = []
        self.points = {}  # id -> int (rows written by parse)
        self.errors = {}  # (stage, id) -> Exception
        self.auth_error = None
        self.list_error = None
        self.list_gate = None  # threading.Event that holds the sync inside the listing call
        self.list_entered = threading.Event()
        self.on_load = None  # callback run inside load_gcs_to_bigquery
        self.auth_calls = []
        self.list_calls = []
        self.downloads = []
        self.parses = []
        self.uploads = []
        self.loads = []

    def _maybe_fail(self, stage, aid):
        err = self.errors.get((stage, aid))
        if err is not None:
            raise err

    def get_authenticated_session(self, *args, **kwargs):
        self.auth_calls.append((args, kwargs))
        if self.auth_error is not None:
            raise self.auth_error
        return self.session

    def fetch_activity_summaries(self, session, *args, **kwargs):
        self.list_calls.append(session)
        self.list_entered.set()
        if self.list_gate is not None:
            assert self.list_gate.wait(WAIT_SECONDS), "test never released the sync"
        if self.list_error is not None:
            raise self.list_error
        return [dict(s) for s in self.summaries]

    def download_tcx_payload(self, session, activity_id, output_path):
        self.downloads.append((session, activity_id, Path(output_path)))
        self._maybe_fail("download", activity_id)
        Path(output_path).write_bytes(b"<TrainingCenterDatabase/>")
        return Path(output_path)

    def parse_tcx_to_parquet(self, tcx_file, parquet_file, activity_id, athlete_id="athlete_1"):
        self.parses.append((Path(tcx_file), Path(parquet_file), activity_id, athlete_id))
        self._maybe_fail("parse", activity_id)
        Path(parquet_file).write_bytes(b"PAR1")
        return self.points.get(activity_id, 10)

    def upload_parquet_to_gcs(self, local_file):
        local_file = Path(local_file)
        self.uploads.append(local_file)
        self._maybe_fail("upload", local_file.stem)
        return f"gs://fake-bucket/staged_telemetry/{local_file.name}"

    def load_gcs_to_bigquery(self, gcs_uri):
        self.loads.append(gcs_uri)
        aid = gcs_uri.rsplit("/", 1)[-1].removesuffix(".parquet")
        self._maybe_fail("load", aid)
        if self.on_load:
            self.on_load(aid)


def summary(aid, has_gps=True, start=None):
    return {
        "id": aid,
        "start": start or f"2026-12-0{len(aid) % 9 + 1}T07:00:00Z",
        "type": "RUNNING",
        "distance_m": 5000.0,
        "has_gps": has_gps,
    }


# --- Fixtures -----------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def fresh_sync_module():
    """Sync keeps its status in module state, so every test gets a freshly imported module."""
    sys.modules.pop("sync", None)
    yield
    for t in threading.enumerate():
        if t.name == "sync":
            t.join(WAIT_SECONDS)
    sys.modules.pop("sync", None)


@pytest.fixture
def env(load, client_for, fake_client, monkeypatch, tmp_path):
    main = load("main", DATA_SOURCE="bigquery", LOL_PROJECT_ID="test-proj", ATHLETE_ID=ATHLETE)
    import sync  # fresh: imports the bq module main just loaded
    import bq_loader
    import export_tcx
    import fetch_activities

    data_dir = tmp_path / "pipeline-data"
    monkeypatch.setattr(sync, "DATA_DIR", data_dir)

    fake = FakePipeline(fetch_activities.NotConnectedError)
    monkeypatch.setattr(fetch_activities, "get_authenticated_session", fake.get_authenticated_session)
    monkeypatch.setattr(fetch_activities, "fetch_activity_summaries", fake.fetch_activity_summaries)
    monkeypatch.setattr(export_tcx, "download_tcx_payload", fake.download_tcx_payload)
    monkeypatch.setattr(export_tcx, "parse_tcx_to_parquet", fake.parse_tcx_to_parquet)
    monkeypatch.setattr(bq_loader, "upload_parquet_to_gcs", fake.upload_parquet_to_gcs)
    monkeypatch.setattr(bq_loader, "load_gcs_to_bigquery", fake.load_gcs_to_bigquery)

    ns = SimpleNamespace(
        main=main, sync=sync, client=client_for(main), fake=fake, bq=fake_client,
        data_dir=data_dir, fetch_activities=fetch_activities,
    )
    yield ns
    if fake.list_gate is not None:
        fake.list_gate.set()  # never leave a sync thread blocked


def already_in_bq(fake_client, *ids):
    fake_client.rows = [{"activity_id": i} for i in ids]


def wait_finished(client):
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        s = client.get("/api/sync").json()
        if s["state"] != "running":
            return s
        time.sleep(0.01)
    pytest.fail(f"sync still running after {WAIT_SECONDS}s")


def run_sync(env):
    r = env.client.post("/api/sync")
    assert r.status_code == 202, r.text
    return wait_finished(env.client)


# --- Sample mode --------------------------------------------------------------------------


def test_sample_mode_get_is_unavailable(load, client_for):
    client = client_for(load("main"))
    r = client.get("/api/sync")
    assert r.status_code == 200
    assert r.json() == {"state": "unavailable"}


def test_sample_mode_post_is_409_and_starts_nothing(load, client_for):
    client = client_for(load("main", DATA_SOURCE="sample"))
    r = client.post("/api/sync")
    assert r.status_code == 409
    assert client.get("/api/sync").json() == {"state": "unavailable"}
    assert not any(t.name == "sync" for t in threading.enumerate())


# --- Status lifecycle ---------------------------------------------------------------------


def test_idle_before_first_sync(env):
    assert env.client.get("/api/sync").json()["state"] == "idle"


def test_post_returns_202_with_running_status(env):
    env.fake.list_gate = threading.Event()
    r = env.client.post("/api/sync")
    assert r.status_code == 202
    body = r.json()
    assert STATUS_KEYS <= set(body)
    assert body["state"] == "running"
    assert body["started_at"]
    assert body["finished_at"] is None
    env.fake.list_gate.set()
    assert wait_finished(env.client)["state"] == "done"


def test_get_while_running_reports_running(env):
    env.fake.list_gate = threading.Event()
    env.client.post("/api/sync")
    assert env.fake.list_entered.wait(WAIT_SECONDS)
    s = env.client.get("/api/sync").json()
    assert s["state"] == "running"
    assert s["finished_at"] is None
    env.fake.list_gate.set()
    wait_finished(env.client)


def test_post_while_running_is_409_and_does_not_start_another(env):
    env.fake.list_gate = threading.Event()
    assert env.client.post("/api/sync").status_code == 202
    assert env.fake.list_entered.wait(WAIT_SECONDS)
    r = env.client.post("/api/sync")
    assert r.status_code == 409
    env.fake.list_gate.set()
    final = wait_finished(env.client)
    assert final["state"] == "done"
    assert len(env.fake.auth_calls) == 1
    assert len(env.fake.list_calls) == 1


def test_done_status_has_all_fields_and_timestamps(env):
    s = run_sync(env)
    assert STATUS_KEYS <= set(s)
    assert s["state"] == "done"
    assert s["started_at"] and s["finished_at"]
    assert s["error"] is None and s["error_code"] is None


def test_can_sync_again_after_done(env):
    env.fake.summaries = [summary("a1")]
    assert run_sync(env)["loaded"][0]["id"] == "a1"
    already_in_bq(env.bq, "a1")
    r = env.client.post("/api/sync")
    assert r.status_code == 202
    s = wait_finished(env.client)
    assert s["state"] == "done"
    assert s["loaded"] == [] and s["new"] == 0


# --- Step 1: session ----------------------------------------------------------------------


def test_session_is_never_interactive(env):
    env.fake.summaries = [summary("a1")]
    run_sync(env)
    assert len(env.fake.auth_calls) == 1
    args, kwargs = env.fake.auth_calls[0]
    interactive = kwargs["interactive"] if "interactive" in kwargs else (args[0] if args else True)
    assert interactive is False


def test_not_connected_ends_with_not_connected_error(env):
    env.fake.auth_error = env.fetch_activities.NotConnectedError("no usable token")
    env.fake.summaries = [summary("a1")]
    s = run_sync(env)
    assert s["state"] == "error"
    assert s["error_code"] == "not_connected"
    assert s["error"]
    assert s["finished_at"]
    assert env.fake.list_calls == [] and env.fake.downloads == []


# --- Steps 2 and 3: listing and the BigQuery ID query ------------------------------------


def test_found_and_new_skip_loaded_and_unknown_ids(env):
    env.fake.summaries = [summary("a1"), summary("old1"), summary("Unknown"), summary("a2"), summary("old2")]
    already_in_bq(env.bq, "old1", "old2")
    s = run_sync(env)
    assert s["found"] == 5
    assert s["new"] == 2
    assert s["processed"] == 2
    assert [d[1] for d in env.fake.downloads] == ["a1", "a2"]
    assert [p[2] for p in env.fake.parses] == ["a1", "a2"]
    touched = {e["id"] for key in ("loaded", "skipped", "failed") for e in s[key]}
    assert touched == {"a1", "a2"}


def test_loaded_without_gps_is_still_untouched(env):
    env.fake.summaries = [summary("old1", has_gps=False)]
    already_in_bq(env.bq, "old1")
    s = run_sync(env)
    assert s["new"] == 0
    assert s["skipped"] == [] and s["loaded"] == [] and s["failed"] == []


def test_lists_only_once(env):
    env.fake.summaries = [summary("a1")]
    run_sync(env)
    assert env.fake.list_calls == [env.fake.session]


def test_id_query_is_one_parameterised_distinct_query(env):
    env.fake.summaries = [summary("a1")]
    run_sync(env)
    id_queries = [(sql, cfg) for sql, cfg in env.bq.queries if "DISTINCT activity_id" in sql]
    assert len(id_queries) == 1
    sql, cfg = id_queries[0]
    assert "SELECT DISTINCT activity_id" in sql
    assert "`test-proj.raw_telemetry.raw_trackpoints`" in sql
    assert {p.name: p.value for p in cfg.query_parameters} == {"athlete": ATHLETE}
    assert ATHLETE not in sql


def test_listing_error_ends_with_failed(env):
    env.fake.list_error = RuntimeError("HTTP 500 from Google Health")
    s = run_sync(env)
    assert s["state"] == "error"
    assert s["error_code"] == "failed"
    assert "HTTP 500" in s["error"]
    assert env.fake.downloads == []


def test_id_query_error_ends_with_failed(env, monkeypatch):
    def boom(self, sql, job_config=None):
        raise RuntimeError("bigquery is down")

    monkeypatch.setattr(env.bq, "query", boom)  # env.bq is the FakeClient class
    env.fake.summaries = [summary("a1")]
    s = run_sync(env)
    assert s["state"] == "error"
    assert s["error_code"] == "failed"
    assert "bigquery is down" in s["error"]
    assert env.fake.downloads == []


# --- Step 4: per activity -----------------------------------------------------------------


def test_no_gps_is_skipped_without_download(env):
    env.fake.summaries = [summary("nogps", has_gps=False)]
    s = run_sync(env)
    assert s["skipped"] == [{"id": "nogps", "reason": "no GPS"}]
    assert env.fake.downloads == [] and env.fake.parses == [] and env.fake.uploads == []
    assert s["processed"] == 1
    assert s["state"] == "done"


def test_zero_point_file_is_skipped_without_upload(env):
    env.fake.summaries = [summary("empty")]
    env.fake.points["empty"] = 0
    s = run_sync(env)
    assert s["skipped"] == [{"id": "empty", "reason": "no GPS points in the TCX"}]
    assert env.fake.uploads == [] and env.fake.loads == []
    assert s["loaded"] == []
    assert s["state"] == "done"


def test_files_go_to_raw_and_staged_with_athlete_id(env):
    env.fake.summaries = [summary("a1")]
    run_sync(env)
    (_, aid, tcx_path), = env.fake.downloads
    assert aid == "a1"
    assert tcx_path == env.data_dir / "raw" / "a1.tcx"
    (tcx_in, parquet, aid, athlete), = env.fake.parses
    assert tcx_in == tcx_path
    assert parquet == env.data_dir / "staged" / "a1.parquet"
    assert aid == "a1"
    assert athlete == ATHLETE
    assert env.fake.uploads == [parquet]
    assert env.fake.loads == ["gs://fake-bucket/staged_telemetry/a1.parquet"]


def test_download_uses_the_session(env):
    env.fake.summaries = [summary("a1")]
    run_sync(env)
    assert env.fake.downloads[0][0] is env.fake.session


def test_loaded_entries_in_listing_order(env):
    env.fake.summaries = [
        summary("b2", start="2026-12-03T07:00:00Z"),
        summary("a1", start="2026-12-01T07:00:00Z"),
        summary("c3", start="2026-12-02T07:00:00Z"),
    ]
    env.fake.points = {"b2": 120, "a1": 7, "c3": 400}
    s = run_sync(env)
    assert s["loaded"] == [
        {"id": "b2", "start": "2026-12-03T07:00:00Z", "points": 120},
        {"id": "a1", "start": "2026-12-01T07:00:00Z", "points": 7},
        {"id": "c3", "start": "2026-12-02T07:00:00Z", "points": 400},
    ]
    assert [d[1] for d in env.fake.downloads] == ["b2", "a1", "c3"]


# --- Step 5: per-activity failures --------------------------------------------------------


def _api_error(msg):
    from google.api_core.exceptions import GoogleAPIError

    return GoogleAPIError(msg)


@pytest.mark.parametrize("stage", ["download", "parse", "upload", "load"])
def test_one_failure_does_not_stop_the_rest(env, stage):
    env.fake.summaries = [summary("a1"), summary("bad"), summary("c3")]
    env.fake.errors[(stage, "bad")] = _api_error(f"{stage} exploded") if stage in ("upload", "load") else RuntimeError(f"{stage} exploded")
    s = run_sync(env)
    assert s["state"] == "done"
    assert s["error"] is None and s["error_code"] is None
    assert [e["id"] for e in s["loaded"]] == ["a1", "c3"]
    assert len(s["failed"]) == 1
    failed = s["failed"][0]
    assert set(failed) == {"id", "error"}
    assert failed["id"] == "bad"
    assert f"{stage} exploded" in failed["error"]
    assert s["processed"] == 3


def test_failure_with_empty_message_still_has_an_error(env):
    env.fake.summaries = [summary("bad")]
    env.fake.errors[("download", "bad")] = ValueError()
    s = run_sync(env)
    assert s["failed"][0]["id"] == "bad"
    assert s["failed"][0]["error"]


def test_processed_counts_every_outcome(env):
    env.fake.summaries = [summary("ok"), summary("nogps", has_gps=False), summary("empty"), summary("bad")]
    env.fake.points["empty"] = 0
    env.fake.errors[("download", "bad")] = RuntimeError("nope")
    s = run_sync(env)
    assert s["new"] == 4
    assert s["processed"] == 4
    assert [e["id"] for e in s["loaded"]] == ["ok"]
    assert [e["id"] for e in s["skipped"]] == ["nogps", "empty"]
    assert [e["id"] for e in s["failed"]] == ["bad"]
    assert s["state"] == "done"


def test_all_failed_still_done(env):
    env.fake.summaries = [summary("x"), summary("y")]
    env.fake.errors[("download", "x")] = RuntimeError("x broke")
    env.fake.errors[("load", "y")] = _api_error("y broke")
    s = run_sync(env)
    assert s["state"] == "done"
    assert [e["id"] for e in s["failed"]] == ["x", "y"]


# --- Cache --------------------------------------------------------------------------------


class RecordingCache(dict):
    """Stands in for main._cache and records the sync state at the moment it's cleared."""

    def __init__(self, sync_module, *a, **kw):
        super().__init__(*a, **kw)
        self.sync = sync_module
        self.states_at_clear = []

    def clear(self):
        out = []
        # Read status from another thread with a timeout so a lock held around the
        # callback can't hang the test suite.
        t = threading.Thread(target=lambda: out.append(self.sync.status()["state"]))
        t.start()
        t.join(WAIT_SECONDS)
        self.states_at_clear.append(out[0] if out else "<status() blocked>")
        super().clear()


def test_cache_cleared_before_done_when_something_loaded(env, monkeypatch):
    cache = RecordingCache(env.sync, {"activities": (time.time(), ["stale"]), "track:x": (time.time(), None)})
    monkeypatch.setattr(env.main, "_cache", cache)
    env.fake.summaries = [summary("a1")]
    s = run_sync(env)
    assert s["state"] == "done"
    assert cache.states_at_clear, "cache was never cleared"
    assert all(state == "running" for state in cache.states_at_clear)
    assert "activities" not in env.main._cache


def test_refetch_right_after_done_sees_new_data(env):
    # Prime the activities cache with the pre-sync (empty) list.
    env.bq.rows = []
    assert env.client.get("/api/activities").json() == []
    env.fake.summaries = [summary("a1")]
    run_sync(env)
    import datetime as dt

    t0 = dt.datetime(2026, 12, 3, 7, 0, tzinfo=dt.timezone.utc)
    env.bq.rows = [{"id": "a1", "start": t0, "km": 5.0, "seconds": 1500, "avg_hr": 150.0}]
    ids = [a["id"] for a in env.client.get("/api/activities").json()]
    assert ids == ["a1"]


# --- bq.loaded_activity_ids ---------------------------------------------------------------


@pytest.fixture
def bq_mod(load):
    return load("bq", LOL_PROJECT_ID="ids-proj", ATHLETE_ID=ATHLETE)


def test_loaded_activity_ids_returns_distinct_ids(bq_mod, fake_client):
    fake_client.rows = [{"activity_id": "a"}, {"activity_id": "b"}, {"activity_id": "a"}]
    assert set(bq_mod.loaded_activity_ids()) == {"a", "b"}
    assert len(fake_client.queries) == 1


def test_loaded_activity_ids_empty(bq_mod, fake_client):
    assert set(bq_mod.loaded_activity_ids()) == set()


def test_loaded_activity_ids_query_is_parameterised(bq_mod, fake_client):
    bq_mod.loaded_activity_ids()
    (sql, cfg), = fake_client.queries
    assert "SELECT DISTINCT activity_id" in sql
    assert "`ids-proj.raw_telemetry.raw_trackpoints`" in sql
    assert "@athlete" in sql
    assert ATHLETE not in sql
    assert {p.name: (p.type_, p.value) for p in cfg.query_parameters} == {"athlete": ("STRING", ATHLETE)}
    assert cfg.maximum_bytes_billed == 1_000_000_000


def test_loaded_activity_ids_default_athlete(load, fake_client):
    bq = load("bq", LOL_PROJECT_ID="p")
    bq.loaded_activity_ids()
    (sql, cfg), = fake_client.queries
    assert {p.name: p.value for p in cfg.query_parameters} == {"athlete": "athlete_1"}
