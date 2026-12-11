"""Shared fixtures for the local API tests.

No test here touches real GCP or the real secrets folder:
- LOL_SECRETS_DIR always points at an empty pytest tmp folder, and HOME/USERPROFILE are
  redirected too, so even the default ~/.config/lol-telemetry lookup lands in tmp.
- google.cloud.bigquery.Client is replaced with FakeClient.
"""
import importlib
import sys
from pathlib import Path

import pytest

API_DIR = Path(__file__).resolve().parent.parent
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

# Modules that read env at import time and must be re-imported per test.
_FRESH_MODULES = ("main", "bq", "sample", "config")

_ENV_VARS = (
    "DATA_SOURCE",
    "LOL_PROJECT_ID",
    "LOL_SECRETS_DIR",
    "GCP_PROJECT_ID",
    "ATHLETE_ID",
    "APP_TIMEZONE",
    "BQ_MAX_BYTES_BILLED",
)


def _purge():
    for name in _FRESH_MODULES:
        sys.modules.pop(name, None)


class FakeJob:
    def __init__(self, rows):
        self._rows = rows

    def result(self):
        return list(self._rows)


class FakeClient:
    """Stand-in for bigquery.Client. Records constructor args and every query."""

    instances = []
    queries = []  # list of (sql, job_config)
    rows = []  # rows returned by the next query (list of dicts)

    def __init__(self, *args, **kwargs):
        self.args = args
        self.kwargs = kwargs
        FakeClient.instances.append(self)

    def query(self, sql, job_config=None):
        FakeClient.queries.append((sql, job_config))
        return FakeJob(FakeClient.rows)

    @classmethod
    def reset(cls):
        cls.instances = []
        cls.queries = []
        cls.rows = []


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch, tmp_path):
    """Clean env, fake home, empty tmp secrets dir, fresh modules, fake BigQuery client."""
    for var in _ENV_VARS:
        monkeypatch.delenv(var, raising=False)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    secrets = tmp_path / "secrets"
    secrets.mkdir()
    monkeypatch.setenv("LOL_SECRETS_DIR", str(secrets))

    from google.cloud import bigquery

    FakeClient.reset()
    monkeypatch.setattr(bigquery, "Client", FakeClient)
    _purge()
    yield
    _purge()
    FakeClient.reset()


@pytest.fixture
def secrets_dir(tmp_path):
    return tmp_path / "secrets"


@pytest.fixture
def fake_client():
    return FakeClient


@pytest.fixture
def load(monkeypatch):
    """Import a fresh module after setting env vars: load("main", DATA_SOURCE="bigquery")."""

    def _load(module, **env):
        for k, v in env.items():
            if v is None:
                monkeypatch.delenv(k, raising=False)
            else:
                monkeypatch.setenv(k, v)
        _purge()
        mod = importlib.import_module(module)
        if module == "main":
            mod._cache.clear()
        return mod

    return _load


@pytest.fixture
def client_for():
    from fastapi.testclient import TestClient

    def _client(main_module):
        main_module._cache.clear()
        return TestClient(main_module.app)

    return _client
