"""ingestion/SPEC.md "fetch_activities.py": non-interactive auth, summarize_activity and
fetch_activity_summaries. Credentials, InstalledAppFlow and the HTTP session are faked."""
from unittest import mock

import pytest
import requests
from google.auth.exceptions import RefreshError


class FakeCreds:
    def __init__(self, valid=True, expired=False, refresh_token=None, token="tok-1", refresh_error=None,
                 refreshed_token="tok-2"):
        self.valid = valid
        self.expired = expired
        self.refresh_token = refresh_token
        self.token = token
        self.refresh_error = refresh_error
        self.refreshed_token = refreshed_token
        self.refresh_calls = 0

    def refresh(self, request):
        self.refresh_calls += 1
        if self.refresh_error is not None:
            raise self.refresh_error
        self.token = self.refreshed_token
        self.valid = True
        self.expired = False

    def to_json(self):
        return '{"token": "%s"}' % self.token


class FakeFlow:
    calls = []
    creds = None

    @classmethod
    def from_client_secrets_file(cls, *args, **kwargs):
        cls.calls.append(("from_client_secrets_file", args, kwargs))
        return cls()

    def run_local_server(self, *args, **kwargs):
        FakeFlow.calls.append(("run_local_server", args, kwargs))
        return FakeFlow.creds


@pytest.fixture
def fa(pipeline, monkeypatch):
    mod = pipeline("fetch_activities")
    FakeFlow.calls = []
    FakeFlow.creds = FakeCreds(token="browser-tok")
    monkeypatch.setattr(mod, "InstalledAppFlow", FakeFlow)
    monkeypatch.setattr(mod, "Request", lambda *a, **k: object())
    return mod


def use_token(fa, monkeypatch, creds):
    """Make a (fake) token.json exist and load as `creds`."""
    fa.TOKEN_FILE.write_text("{}")
    loader = mock.Mock(return_value=creds)
    monkeypatch.setattr(fa.Credentials, "from_authorized_user_file", loader)
    return loader


# --- get_authenticated_session(interactive=False) -----------------------------------------


def test_no_token_non_interactive_raises_not_connected(fa):
    assert not fa.TOKEN_FILE.exists()
    with pytest.raises(fa.NotConnectedError):
        fa.get_authenticated_session(interactive=False)
    assert FakeFlow.calls == []


def test_invalid_token_without_refresh_token_raises_not_connected(fa, monkeypatch):
    use_token(fa, monkeypatch, FakeCreds(valid=False, expired=True, refresh_token=None))
    with pytest.raises(fa.NotConnectedError):
        fa.get_authenticated_session(interactive=False)
    assert FakeFlow.calls == []


def test_invalid_not_expired_token_raises_not_connected(fa, monkeypatch):
    use_token(fa, monkeypatch, FakeCreds(valid=False, expired=False, refresh_token="r"))
    with pytest.raises(fa.NotConnectedError):
        fa.get_authenticated_session(interactive=False)
    assert FakeFlow.calls == []


def test_failed_refresh_non_interactive_raises_not_connected(fa, monkeypatch):
    creds = FakeCreds(valid=False, expired=True, refresh_token="r", refresh_error=RefreshError("invalid_grant"))
    use_token(fa, monkeypatch, creds)
    with pytest.raises(fa.NotConnectedError):
        fa.get_authenticated_session(interactive=False)
    assert creds.refresh_calls == 1
    assert FakeFlow.calls == []


def test_failed_refresh_interactive_falls_back_to_browser(fa, monkeypatch):
    creds = FakeCreds(valid=False, expired=True, refresh_token="r", refresh_error=RefreshError("invalid_grant"))
    use_token(fa, monkeypatch, creds)
    session = fa.get_authenticated_session(interactive=True)
    assert creds.refresh_calls == 1
    assert [c[0] for c in FakeFlow.calls] == ["from_client_secrets_file", "run_local_server"]
    assert session.headers["Authorization"] == "Bearer browser-tok"
    assert "browser-tok" in fa.TOKEN_FILE.read_text()  # the new sign-in replaces the dead token


def test_failed_refresh_default_is_interactive(fa, monkeypatch):
    use_token(fa, monkeypatch, FakeCreds(valid=False, expired=True, refresh_token="r",
                                         refresh_error=RefreshError("invalid_grant")))
    fa.get_authenticated_session()
    assert FakeFlow.calls


def test_refresh_transport_error_propagates_interactive(fa, monkeypatch):
    from google.auth.exceptions import TransportError
    err = TransportError("no network")
    use_token(fa, monkeypatch, FakeCreds(valid=False, expired=True, refresh_token="r", refresh_error=err))
    with pytest.raises(TransportError) as info:
        fa.get_authenticated_session(interactive=True)
    assert info.value is err
    assert FakeFlow.calls == []


def test_valid_token_non_interactive_returns_bearer_session(fa, monkeypatch):
    use_token(fa, monkeypatch, FakeCreds(token="good-tok"))
    session = fa.get_authenticated_session(interactive=False)
    assert isinstance(session, requests.Session)
    assert session.headers["Authorization"] == "Bearer good-tok"
    assert FakeFlow.calls == []


def test_refresh_non_interactive_returns_refreshed_session(fa, monkeypatch):
    creds = FakeCreds(valid=False, expired=True, refresh_token="r", token="old", refreshed_token="new-tok")
    use_token(fa, monkeypatch, creds)
    session = fa.get_authenticated_session(interactive=False)
    assert session.headers["Authorization"] == "Bearer new-tok"
    assert creds.refresh_calls == 1
    assert FakeFlow.calls == []


def test_no_token_interactive_runs_browser_flow(fa):
    session = fa.get_authenticated_session(interactive=True)
    assert [c[0] for c in FakeFlow.calls] == ["from_client_secrets_file", "run_local_server"]
    assert session.headers["Authorization"] == "Bearer browser-tok"
    assert fa.TOKEN_FILE.exists()  # tmp secrets dir, see conftest


def test_no_token_default_runs_browser_flow(fa):
    fa.get_authenticated_session()
    assert FakeFlow.calls


def test_not_connected_error_is_an_exception(fa):
    assert issubclass(fa.NotConnectedError, Exception)


# --- summarize_activity ---------------------------------------------------------------------


def test_summarize_full_point(fa):
    point = {
        "name": "users/me/dataTypes/exercise/dataPoints/abc123",
        "exercise": {
            "interval": {"startTime": "2026-12-03T07:12:00Z"},
            "exerciseType": "RUNNING",
            "metricsSummary": {"distanceMillimeters": 5_123_400},
            "exerciseMetadata": {"hasGps": True},
        },
    }
    assert fa.summarize_activity(point) == {
        "id": "abc123",
        "start": "2026-12-03T07:12:00Z",
        "type": "RUNNING",
        "distance_m": 5123.4,
        "has_gps": True,
    }


def test_summarize_empty_point_uses_defaults(fa):
    assert fa.summarize_activity({}) == {
        "id": "Unknown",
        "start": "Unknown",
        "type": "UNKNOWN",
        "distance_m": 0.0,
        "has_gps": False,
    }


@pytest.mark.parametrize("exercise", [
    {},
    {"interval": {}},
    {"metricsSummary": {}},
    {"exerciseMetadata": {}},
])
def test_summarize_partial_points_do_not_crash(fa, exercise):
    s = fa.summarize_activity({"name": "a/b/xyz", "exercise": exercise})
    assert s["id"] == "xyz"
    assert set(s) == {"id", "start", "type", "distance_m", "has_gps"}
    assert s["distance_m"] == 0.0
    assert s["has_gps"] is False


def test_summarize_name_without_slash(fa):
    assert fa.summarize_activity({"name": "plainid"})["id"] == "plainid"


# --- fetch_activity_summaries ---------------------------------------------------------------


def _session(payload=None, error=None):
    response = mock.Mock()
    response.json.return_value = payload if payload is not None else {}
    response.raise_for_status.side_effect = error
    session = mock.Mock(spec=requests.Session)
    session.get.return_value = response
    return session


def test_fetch_summaries_one_per_point(fa):
    points = [
        {"name": "x/1", "exercise": {"exerciseMetadata": {"hasGps": True}}},
        {"name": "x/2", "exercise": {"metricsSummary": {"distanceMillimeters": 1000}}},
        {},
    ]
    session = _session({"dataPoints": points})
    out = fa.fetch_activity_summaries(session)
    assert [s["id"] for s in out] == ["1", "2", "Unknown"]
    assert out[0]["has_gps"] is True
    assert out[1]["distance_m"] == 1.0
    session.get.assert_called_once()
    url = session.get.call_args.args[0] if session.get.call_args.args else session.get.call_args.kwargs["url"]
    assert "exercise" in url and "dataPoints" in url


def test_fetch_summaries_no_points(fa):
    assert fa.fetch_activity_summaries(_session({})) == []


def test_fetch_summaries_http_error_raises(fa):
    session = _session(error=requests.HTTPError("401 Unauthorized"))
    with pytest.raises(requests.HTTPError):
        fa.fetch_activity_summaries(session)


def _paged_session(*pages):
    """Each call to get() returns the next page."""
    responses = []
    for page in pages:
        r = mock.Mock()
        r.json.return_value = page
        r.raise_for_status.return_value = None
        responses.append(r)
    session = mock.Mock(spec=requests.Session)
    session.get.side_effect = responses
    return session


def _params(call):
    return call.kwargs.get("params") or {}


def test_fetch_summaries_follows_page_tokens(fa):
    session = _paged_session(
        {"dataPoints": [{"name": "x/1"}, {"name": "x/2"}], "nextPageToken": "p2"},
        {"dataPoints": [{"name": "x/3"}], "nextPageToken": "p3"},
        {"dataPoints": [{"name": "x/4"}]},
    )
    assert [s["id"] for s in fa.fetch_activity_summaries(session)] == ["1", "2", "3", "4"]
    calls = session.get.call_args_list
    assert [_params(c).get("pageToken") for c in calls] == [None, "p2", "p3"]
    assert all((c.args[0] if c.args else c.kwargs["url"]) == fa.ACTIVITIES_URL for c in calls)


def test_fetch_summaries_empty_token_ends(fa):
    session = _paged_session({"dataPoints": [{"name": "x/1"}], "nextPageToken": ""})
    assert len(fa.fetch_activity_summaries(session)) == 1
    session.get.assert_called_once()


def test_fetch_summaries_page_without_points_still_follows_token(fa):
    session = _paged_session({"nextPageToken": "p2"}, {"dataPoints": [{"name": "x/9"}]})
    assert [s["id"] for s in fa.fetch_activity_summaries(session)] == ["9"]


def test_fetch_summaries_repeated_token_stops(fa):
    session = _paged_session(
        {"dataPoints": [{"name": "x/1"}], "nextPageToken": "same"},
        {"dataPoints": [{"name": "x/2"}], "nextPageToken": "same"},
    )
    assert [s["id"] for s in fa.fetch_activity_summaries(session)] == ["1", "2"]
    assert session.get.call_count == 2


def test_fetch_summaries_gives_up_after_max_pages(fa, monkeypatch):
    monkeypatch.setattr(fa, "MAX_PAGES", 3)
    session = _paged_session(*({"dataPoints": [], "nextPageToken": f"t{i}"} for i in range(3)))
    with pytest.raises(RuntimeError):
        fa.fetch_activity_summaries(session)
    assert session.get.call_count == 3


def test_fetch_summaries_error_on_later_page_raises(fa):
    ok = mock.Mock()
    ok.json.return_value = {"dataPoints": [{"name": "x/1"}], "nextPageToken": "p2"}
    bad = mock.Mock()
    bad.raise_for_status.side_effect = requests.HTTPError("500")
    session = mock.Mock(spec=requests.Session)
    session.get.side_effect = [ok, bad]
    with pytest.raises(requests.HTTPError):
        fa.fetch_activity_summaries(session)
