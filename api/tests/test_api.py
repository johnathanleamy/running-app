"""api/SPEC.md "Endpoints" and "Caching", via FastAPI's TestClient."""
import datetime as dt
import types

import pytest

UTC = dt.timezone.utc
PB_SPEC = [("1 km", 1.0), ("5 km", 5.0), ("10 km", 10.0), ("Half", 21.0975), ("Marathon", 42.195)]


@pytest.fixture
def main(load):
    return load("main")


@pytest.fixture
def client(main, client_for):
    return client_for(main)


@pytest.fixture
def bq_main(load):
    return load("main", DATA_SOURCE="bigquery", LOL_PROJECT_ID="test-proj")


def _act(id_, start, km, seconds, avg_hr=150):
    return {"id": id_, "type": "Run", "start": start, "km": km, "seconds": seconds, "avg_hr": avg_hr}


def _expected_pbs(acts):
    out = []
    for label, dist in PB_SPEC:
        cands = [a for a in acts if a["km"] >= 0.98 * dist and a["seconds"]]
        if not cands:
            out.append({"label": label, "km": dist, "seconds": None, "date": None, "activity_id": None})
            continue
        best = min(cands, key=lambda a: a["seconds"] / a["km"])
        out.append({"label": label, "km": dist,
                    "seconds": round(best["seconds"] / best["km"] * dist),
                    "date": best["start"], "activity_id": best["id"]})
    return out


# --- /api/health --------------------------------------------------------------------------


def test_health_sample(client):
    assert client.get("/api/health").json() == {"source": "sample"}


# --- /api/overview (sample) ---------------------------------------------------------------


def test_overview_sample_shape(client):
    body = client.get("/api/overview").json()
    assert set(body) == {"source", "as_of", "daily", "personal_bests"}
    assert body["source"] == "sample"
    assert body["as_of"] == "2026-12-04"


def test_overview_sample_daily(client, main):
    body = client.get("/api/overview").json()
    acts = main.source.activities()
    days = [d["day"] for d in body["daily"]]
    assert days == sorted(days)
    assert len(days) == len(set(days)) == 30
    expected = {}
    for a in acts:
        expected[a["start"][:10]] = expected.get(a["start"][:10], 0) + a["km"]
    assert {d["day"]: d["km"] for d in body["daily"]} == {k: round(v, 3) for k, v in expected.items()}
    assert days[0] == "2026-10-01" and days[-1] == "2026-12-03"


def test_overview_sample_personal_bests(client, main):
    pbs = client.get("/api/overview").json()["personal_bests"]
    assert [(p["label"], p["km"]) for p in pbs] == PB_SPEC
    assert pbs == _expected_pbs(main.source.activities())


# --- personal best rules (patched source) -------------------------------------------------


def test_pb_threshold_is_98_percent(client, main, monkeypatch):
    acts = [
        _act("ok", "2026-12-01T07:00:00+00:00", 0.98, 300),   # counts for 1 km
        _act("short", "2026-12-02T07:00:00+00:00", 0.97, 100),  # faster but too short
    ]
    monkeypatch.setattr(main.source, "activities", lambda: acts)
    pbs = client.get("/api/overview").json()["personal_bests"]
    one = pbs[0]
    assert one == {"label": "1 km", "km": 1.0, "seconds": round(300 / 0.98),
                   "date": "2026-12-01T07:00:00+00:00", "activity_id": "ok"}
    for p in pbs[1:]:
        assert p["seconds"] is None and p["date"] is None and p["activity_id"] is None


def test_pb_ignores_zero_seconds_and_picks_lowest_pace(client, main, monkeypatch):
    acts = [
        _act("zero", "2026-12-01T07:00:00+00:00", 10.0, 0),
        _act("slow", "2026-12-02T07:00:00+00:00", 10.0, 3600),
        _act("fast", "2026-12-03T07:00:00+00:00", 5.0, 1400),  # 280 s/km
        _act("long", "2026-11-03T07:00:00+00:00", 21.1, 6330),  # 300 s/km
    ]
    monkeypatch.setattr(main.source, "activities", lambda: acts)
    pbs = {p["label"]: p for p in client.get("/api/overview").json()["personal_bests"]}
    assert pbs["1 km"]["activity_id"] == "fast" and pbs["1 km"]["seconds"] == 280
    assert pbs["5 km"]["activity_id"] == "fast" and pbs["5 km"]["seconds"] == 1400
    assert pbs["10 km"]["activity_id"] == "long" and pbs["10 km"]["seconds"] == 3000
    assert pbs["Half"]["activity_id"] == "long"
    assert pbs["Half"]["seconds"] == round(300 * 21.0975)
    assert pbs["Marathon"]["seconds"] is None


def test_pb_all_null_with_no_activities(client, main, monkeypatch):
    monkeypatch.setattr(main.source, "activities", lambda: [])
    body = client.get("/api/overview").json()
    assert body["daily"] == []
    assert len(body["personal_bests"]) == 5
    assert all(p["seconds"] is None and p["date"] is None and p["activity_id"] is None
               for p in body["personal_bests"])


def test_daily_sums_same_day_and_rounds(client, main, monkeypatch):
    acts = [
        _act("b", "2026-12-02T18:00:00+00:00", 1.1111, 400),
        _act("a", "2026-12-02T07:00:00+00:00", 2.2222, 800),
        _act("c", "2026-11-30T07:00:00+00:00", 3.0, 900),
    ]
    monkeypatch.setattr(main.source, "activities", lambda: acts)
    daily = client.get("/api/overview").json()["daily"]
    assert daily == [{"day": "2026-11-30", "km": 3.0}, {"day": "2026-12-02", "km": 3.333}]


def test_daily_uses_app_timezone(load, client_for, monkeypatch):
    main = load("main", APP_TIMEZONE="America/New_York")
    acts = [
        _act("late", "2026-12-04T02:00:00+00:00", 5.0, 1500),   # 21:00 on 3 Dec in NY
        _act("early", "2026-12-03T12:00:00+00:00", 2.0, 600),   # 07:00 on 3 Dec in NY
        _act("tokyo", "2026-12-05T08:30:00+09:00", 1.0, 300),   # 18:30 on 4 Dec in NY
    ]
    monkeypatch.setattr(main.source, "activities", lambda: acts)
    daily = client_for(main).get("/api/overview").json()["daily"]
    assert daily == [{"day": "2026-12-03", "km": 7.0}, {"day": "2026-12-04", "km": 1.0}]


# --- /api/overview (bigquery mode) --------------------------------------------------------


class _FixedNow(dt.datetime):
    instant = dt.datetime(2026, 12, 5, 2, 30, tzinfo=UTC)

    @classmethod
    def now(cls, tz=None):
        return cls.instant.astimezone(tz) if tz else cls.instant.replace(tzinfo=None)


@pytest.mark.parametrize("zone,expected", [("UTC", "2026-12-05"), ("America/Los_Angeles", "2026-12-04"),
                                           ("Asia/Tokyo", "2026-12-05")])
def test_bigquery_as_of_is_today_in_app_timezone(load, client_for, fake_client, monkeypatch, zone, expected):
    main = load("main", DATA_SOURCE="bigquery", LOL_PROJECT_ID="p", APP_TIMEZONE=zone)
    monkeypatch.setattr(main, "dt", types.SimpleNamespace(datetime=_FixedNow, date=dt.date))
    fake_client.rows = []
    body = client_for(main).get("/api/overview").json()
    assert body["source"] == "bigquery"
    assert body["as_of"] == expected


def test_bigquery_overview_from_fake_rows(bq_main, client_for, fake_client):
    fake_client.rows = [
        {"id": "r2", "start": dt.datetime(2026, 12, 3, 7, tzinfo=UTC), "km": 10.2, "seconds": 3060, "avg_hr": 151.2},
        {"id": "r1", "start": dt.datetime(2026, 12, 1, 7, tzinfo=UTC), "km": None, "seconds": 0, "avg_hr": None},
    ]
    body = client_for(bq_main).get("/api/overview").json()
    assert body["daily"] == [{"day": "2026-12-01", "km": 0}, {"day": "2026-12-03", "km": 10.2}]
    pbs = {p["label"]: p for p in body["personal_bests"]}
    assert pbs["10 km"]["activity_id"] == "r2" and pbs["10 km"]["seconds"] == 3000
    assert pbs["10 km"]["date"] == "2026-12-03T07:00:00+00:00"


# --- /api/activities ----------------------------------------------------------------------


def test_activities_default_limit_and_shape(client):
    acts = client.get("/api/activities").json()
    assert len(acts) == 30  # sample has 30 runs, under the default 50
    for a in acts:
        assert set(a) == {"id", "type", "start", "km", "seconds", "avg_hr"}
        assert a["type"] == "Run"
        assert dt.datetime.fromisoformat(a["start"]).utcoffset() is not None
        assert a["avg_hr"] is None or isinstance(a["avg_hr"], int)
    starts = [dt.datetime.fromisoformat(a["start"]) for a in acts]
    assert starts == sorted(starts, reverse=True)


def test_activities_default_limit_is_50(client, main, monkeypatch):
    many = [_act(f"a{i:03d}", f"2026-01-01T00:00:{i % 60:02d}+00:00", 1.0, 300) for i in range(600)]
    monkeypatch.setattr(main.source, "activities", lambda: many)
    assert len(client.get("/api/activities").json()) == 50


@pytest.mark.parametrize("limit,expected", [(0, 1), (-5, 1), (1, 1), (7, 7), (500, 500), (501, 500), (10000, 500)])
def test_activities_limit_clamped(client, main, monkeypatch, limit, expected):
    many = [_act(f"a{i:03d}", "2026-01-01T00:00:00+00:00", 1.0, 300) for i in range(600)]
    monkeypatch.setattr(main.source, "activities", lambda: many)
    body = client.get(f"/api/activities?limit={limit}").json()
    assert len(body) == expected
    assert body[0]["id"] == "a000"


@pytest.mark.parametrize("bad", ["abc", "1.5", ""])
def test_activities_non_integer_limit_is_422(client, bad):
    assert client.get(f"/api/activities?limit={bad}").status_code == 422


def test_bigquery_activities_type_is_run(bq_main, client_for, fake_client):
    fake_client.rows = [{"id": "x", "start": dt.datetime(2026, 12, 3, tzinfo=UTC), "km": 1.23456,
                         "seconds": 400, "avg_hr": None}]
    assert client_for(bq_main).get("/api/activities").json() == [
        {"id": "x", "type": "Run", "start": "2026-12-03T00:00:00+00:00",
         "km": 1.235, "seconds": 400, "avg_hr": None}]


# --- /api/activities/{id}/track -----------------------------------------------------------


def test_track_sample_known(client, main):
    aid = main.source.activities()[0]["id"]
    body = client.get(f"/api/activities/{aid}/track").json()
    assert body["activity_id"] == aid
    assert len(body["points"]) == 401
    for p in body["points"]:
        assert set(p) == {"lat", "lng", "ele", "hr", "t"}
    ts = [dt.datetime.fromisoformat(p["t"]) for p in body["points"]]
    assert ts == sorted(ts)


def test_track_unknown_is_404(client):
    r = client.get("/api/activities/nope/track")
    assert r.status_code == 404
    assert r.json() == {"detail": "Activity not found"}


def test_track_bigquery_unknown_is_404(bq_main, client_for, fake_client):
    fake_client.rows = []
    r = client_for(bq_main).get("/api/activities/nope/track")
    assert r.status_code == 404
    assert r.json() == {"detail": "Activity not found"}


def test_track_bigquery_thinned_via_endpoint(bq_main, client_for, fake_client):
    t0 = dt.datetime(2026, 12, 3, tzinfo=UTC)
    fake_client.rows = [{"latitude": 1.0, "longitude": 2.0, "elevation_meters": None, "heart_rate_bpm": None,
                         "recorded_at": t0 + dt.timedelta(seconds=i)} for i in range(1200)]
    pts = client_for(bq_main).get("/api/activities/a/track").json()["points"]
    assert len(pts) <= 501
    assert pts[0]["t"] == t0.isoformat()
    assert pts[-1]["t"] == (t0 + dt.timedelta(seconds=1199)).isoformat()


# --- Caching ------------------------------------------------------------------------------


@pytest.fixture
def clock(main, monkeypatch):
    now = [1_000_000.0]
    monkeypatch.setattr(main, "time", types.SimpleNamespace(time=lambda: now[0]))
    return now


def test_activities_cached_for_300_seconds(client, main, clock, monkeypatch):
    calls = []
    monkeypatch.setattr(main.source, "activities", lambda: calls.append(1) or [])
    client.get("/api/activities")
    client.get("/api/overview")
    clock[0] += 299
    client.get("/api/activities")
    assert len(calls) == 1
    clock[0] += 2  # 301 s after the first fetch
    client.get("/api/activities")
    assert len(calls) == 2


def test_track_cached_per_id(client, main, clock, monkeypatch):
    calls = []
    real = main.source.track

    def counting(aid):
        calls.append(aid)
        return real(aid)

    monkeypatch.setattr(main.source, "track", counting)
    aid = main.source.activities()[0]["id"]
    other = main.source.activities()[1]["id"]
    client.get(f"/api/activities/{aid}/track")
    client.get(f"/api/activities/{aid}/track")
    client.get(f"/api/activities/{other}/track")
    assert calls == [aid, other]
    clock[0] += 301
    client.get(f"/api/activities/{aid}/track")
    assert calls == [aid, other, aid]
    assert set(main._cache) == {"track:" + aid, "track:" + other}


def test_bigquery_repeat_requests_hit_cache(bq_main, client_for, fake_client):
    fake_client.rows = []
    c = client_for(bq_main)
    c.get("/api/activities")
    c.get("/api/overview")
    c.get("/api/activities?limit=3")
    assert len(fake_client.queries) == 1
