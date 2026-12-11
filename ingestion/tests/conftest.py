"""Shared fixtures for the ingestion pipeline tests.

Nothing here reads the real secrets folder or calls Google:
- LOL_SECRETS_DIR points at an empty tmp folder and HOME/USERPROFILE are redirected, so
  config.TOKEN_FILE, CLIENT_SECRET_FILE and PROJECT_ID_FILE all land in tmp.
- LOL_PROJECT_ID and LOL_BUCKET are set, so bq_loader can be imported and upload.
- The pipeline modules are re-imported per test, after the env is set.
"""
import importlib
import sys
from pathlib import Path

import pytest

PIPELINE_DIR = Path(__file__).resolve().parent.parent / "pipeline"
if str(PIPELINE_DIR) not in sys.path:
    sys.path.insert(0, str(PIPELINE_DIR))

_MODULES = ("config", "fetch_activities", "export_tcx", "bq_loader", "migrate_sport")


def _purge():
    for name in _MODULES:
        sys.modules.pop(name, None)


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    secrets = tmp_path / "secrets"
    secrets.mkdir()
    monkeypatch.setenv("LOL_SECRETS_DIR", str(secrets))
    monkeypatch.setenv("LOL_PROJECT_ID", "test-proj")
    monkeypatch.setenv("LOL_BUCKET", "test-bucket")
    monkeypatch.delenv("GCP_PROJECT_ID", raising=False)
    _purge()
    yield
    _purge()


@pytest.fixture
def secrets_dir(tmp_path):
    return tmp_path / "secrets"


@pytest.fixture
def pipeline(secrets_dir):
    """Imports a pipeline module fresh and checks its secret paths are in tmp."""

    def _import(name):
        mod = importlib.import_module(name)
        config = sys.modules["config"]
        for path in (config.TOKEN_FILE, config.CLIENT_SECRET_FILE, config.PROJECT_ID_FILE):
            assert Path(path).parent == secrets_dir, f"{path} is outside the tmp secrets dir"
        return mod

    return _import
