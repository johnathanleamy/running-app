"""api/SPEC.md "BigQuery source (bq.py)" and track thinning, with a fake bigquery.Client."""
import datetime as dt

import pytest

UTC = dt.timezone.utc
T0 = dt.datetime(2026, 12, 3, 7, 0, tzinfo=UTC)


@pytest.fixture
def bq(load):
    return load("bq", LOL_PROJECT_ID="test-proj")


def _params(job_config):
    return {p.name: (p.type_, p.value) for p in job_config.query_parameters}


def _point(i):
    return {
        "latitude": 51.0 + i * 1e-5,
        "longitude": -0.1 - i * 1e-5,
        "elevation_meters": None if i % 7 == 0 else 10.0 + i,
        "heart_rate_bpm": None if i % 5 == 0 else 120 + i % 30,
        "recorded_at": T0 + dt.timedelta(seconds=i),
        "_i": i,
    }


# --- Query construction -------------------------------------------------------------------


def test_activities_queries_project_table(bq, fake_client):
    bq.activities()
    sql, _ = fake_client.queries[-1]
    assert "`test-proj.raw_telemetry.raw_trackpoints`" in sql


def test_activities_passes_athlete_and_sport_as_parameters(bq, fake_client):
    bq.activities()
    sql, cfg = fake_client.queries[-1]
    assert _params(cfg) == {"athlete": ("STRING", "athlete_1"), "sport": ("STRING", "Running")}
    assert "@athlete" in sql and "sport = @sport" in sql
    assert "athlete_1" not in sql and "'Running'" not in sql


def test_activities_collapses_identical_tracks(bq, fake_client):
    # Same workout from two sources: same start, end, point count and distance; keep the lowest ID.
    bq.activities()
    sql, _ = fake_client.queries[-1]
    assert "PARTITION BY start, finish, points, CAST(ROUND(km * 1000) AS INT64) ORDER BY id) = 1" in sql


def test_athlete_id_env_override(load, fake_client):
    bq = load("bq", LOL_PROJECT_ID="p", ATHLETE_ID="runner_42")
    bq.activities()
    sql, cfg = fake_client.queries[-1]
    assert _params(cfg)["athlete"] == ("STRING", "runner_42")
    assert "runner_42" not in sql


def test_track_passes_activity_as_parameter(bq, fake_client):
    evil = "x' OR 1=1 --"
    bq.track(evil)
    sql, cfg = fake_client.queries[-1]
    assert _params(cfg) == {"athlete": ("STRING", "athlete_1"), "activity": ("STRING", evil)}
    assert "@activity" in sql
    assert evil not in sql
    assert "`test-proj.raw_telemetry.raw_trackpoints`" in sql


def test_default_maximum_bytes_billed(bq, fake_client):
    bq.activities()
    bq.track("a")
    assert [cfg.maximum_bytes_billed for _, cfg in fake_client.queries] == [1_000_000_000] * 2


def test_maximum_bytes_billed_env_override(load, fake_client):
    bq = load("bq", LOL_PROJECT_ID="p", BQ_MAX_BYTES_BILLED="12345")
    bq.activities()
    bq.track("a")
    assert [cfg.maximum_bytes_billed for _, cfg in fake_client.queries] == [12345, 12345]


def test_queries_deduplicate_on_point_id(bq, fake_client):
    bq.activities()
    bq.track("a")
    for sql, _ in fake_client.queries:
        assert "PARTITION BY point_id ORDER BY recorded_at" in sql


# --- activities() row mapping -------------------------------------------------------------


def test_activities_row_mapping(bq, fake_client):
    fake_client.rows = [
        {"id": "a2", "start": T0, "km": 5.12345, "seconds": 1500, "avg_hr": 150.6},
        {"id": "a1", "start": T0 - dt.timedelta(days=1), "km": None, "seconds": 0, "avg_hr": None},
    ]
    out = bq.activities()
    assert out == [
        {"id": "a2", "type": "Run", "start": "2026-12-03T07:00:00+00:00",
         "km": 5.123, "seconds": 1500, "avg_hr": 151},
        {"id": "a1", "type": "Run", "start": "2026-12-02T07:00:00+00:00",
         "km": 0, "seconds": 0, "avg_hr": None},
    ]
    assert isinstance(out[0]["avg_hr"], int)


def test_activities_empty(bq, fake_client):
    fake_client.rows = []
    assert bq.activities() == []


# --- track() and thinning -----------------------------------------------------------------


def test_track_unknown_returns_none(bq, fake_client):
    fake_client.rows = []
    assert bq.track("missing") is None


def test_track_point_shape(bq, fake_client):
    fake_client.rows = [_point(i) for i in range(3)]
    pts = bq.track("a")
    assert pts[0] == {"lat": 51.0, "lng": -0.1, "ele": None, "hr": None,
                      "t": "2026-12-03T07:00:00+00:00"}
    assert pts[1]["ele"] == 11.0 and pts[1]["hr"] == 121


@pytest.mark.parametrize("n", [1, 2, 499, 500])
def test_track_500_or_fewer_returned_whole(bq, fake_client, n):
    fake_client.rows = [_point(i) for i in range(n)]
    pts = bq.track("a")
    assert len(pts) == n
    assert [p["t"] for p in pts] == [r["recorded_at"].isoformat() for r in fake_client.rows]


@pytest.mark.parametrize("n", [501, 502, 999, 1000, 1001, 1500, 1501, 2499, 10_000])
def test_track_thinning(bq, fake_client, n):
    rows = [_point(i) for i in range(n)]
    fake_client.rows = rows
    pts = bq.track("a")
    step = -(-n // 500)  # ceil(n / 500)
    expected_idx = list(range(0, n, step))
    if expected_idx[-1] != n - 1:
        expected_idx.append(n - 1)
    got_t = [p["t"] for p in pts]
    assert got_t == [rows[i]["recorded_at"].isoformat() for i in expected_idx]
    assert len(pts) <= 501
    assert got_t[0] == rows[0]["recorded_at"].isoformat()
    assert got_t[-1] == rows[-1]["recorded_at"].isoformat()
    assert len(set(got_t)) == len(got_t)  # last point not duplicated


def test_track_thinning_keeps_last_even_when_rows_compare_equal(bq, fake_client):
    # Two distinct rows with identical content: the last row must still be appended
    # if the stride doesn't land on it.
    rows = [dict(_point(0)) for _ in range(502)]
    fake_client.rows = rows
    pts = bq.track("a")
    assert len(pts) == 252  # indices 0,2,...,500 plus 501
