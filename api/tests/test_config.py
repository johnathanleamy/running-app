"""api/SPEC.md "Configuration and secrets": where the project ID comes from."""
import sys
from pathlib import Path

import pytest


def _write_id(folder: Path, text: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / "project_id.txt"
    p.write_text(text)
    return p


# --- Source of the project ID -------------------------------------------------------------


def test_env_var_sets_project_id(load):
    bq = load("bq", LOL_PROJECT_ID="env-proj")
    assert bq.PROJECT_ID == "env-proj"
    assert bq.TABLE == "`env-proj.raw_telemetry.raw_trackpoints`"


def test_project_id_file_in_lol_secrets_dir(load, secrets_dir):
    _write_id(secrets_dir, "file-proj\n")
    bq = load("bq")
    assert bq.PROJECT_ID == "file-proj"
    assert "`file-proj.raw_telemetry.raw_trackpoints`" == bq.TABLE


def test_project_id_file_surrounding_whitespace_stripped(load, secrets_dir):
    _write_id(secrets_dir, "  spaced-proj  \r\n")
    assert load("bq").PROJECT_ID == "spaced-proj"


def test_project_id_file_uses_first_line_only(load, secrets_dir):
    # Spec: "the first line of project_id.txt".
    _write_id(secrets_dir, "first-proj\nsecond-line\n")
    assert load("bq").PROJECT_ID == "first-proj"


def test_env_var_takes_precedence_over_file(load, secrets_dir):
    _write_id(secrets_dir, "file-proj\n")
    assert load("bq", LOL_PROJECT_ID="env-proj").PROJECT_ID == "env-proj"


def test_lol_secrets_dir_overrides_default_folder(load, tmp_path):
    # A project_id.txt in the default folder (under the fake home) must be ignored
    # when LOL_SECRETS_DIR points elsewhere.
    _write_id(tmp_path / "home" / ".config" / "lol-telemetry", "default-proj\n")
    other = tmp_path / "other-secrets"
    _write_id(other, "override-proj\n")
    assert load("bq", LOL_SECRETS_DIR=str(other)).PROJECT_ID == "override-proj"


def test_default_folder_is_home_config_lol_telemetry(load, tmp_path, monkeypatch):
    # HOME/USERPROFILE point at tmp (conftest), so this never reads the real folder.
    _write_id(tmp_path / "home" / ".config" / "lol-telemetry", "default-proj\n")
    bq = load("bq", LOL_SECRETS_DIR=None)
    assert bq.PROJECT_ID == "default-proj"


def test_secrets_dir_is_reread_on_fresh_import(load, tmp_path):
    a = tmp_path / "a"
    b = tmp_path / "b"
    _write_id(a, "proj-a")
    _write_id(b, "proj-b")
    assert load("bq", LOL_SECRETS_DIR=str(a)).PROJECT_ID == "proj-a"
    assert load("bq", LOL_SECRETS_DIR=str(b)).PROJECT_ID == "proj-b"


# --- Missing ID: RuntimeError, no fallback ------------------------------------------------


def test_missing_id_raises_runtime_error_naming_env_and_path(load, secrets_dir):
    with pytest.raises(RuntimeError) as exc:
        load("bq")
    msg = str(exc.value)
    assert "LOL_PROJECT_ID" in msg
    assert str(secrets_dir / "project_id.txt") in msg


def test_missing_id_with_default_folder_names_default_path(load, tmp_path):
    with pytest.raises(RuntimeError) as exc:
        load("bq", LOL_SECRETS_DIR=None)
    expected = tmp_path / "home" / ".config" / "lol-telemetry" / "project_id.txt"
    assert str(expected) in str(exc.value)


def test_empty_project_id_file_raises(load, secrets_dir):
    _write_id(secrets_dir, "   \n")
    with pytest.raises(RuntimeError):
        load("bq")


def test_empty_env_var_and_no_file_raises(load):
    with pytest.raises(RuntimeError):
        load("bq", LOL_PROJECT_ID="")


def test_secrets_dir_that_does_not_exist_raises(load, tmp_path):
    with pytest.raises(RuntimeError):
        load("bq", LOL_SECRETS_DIR=str(tmp_path / "nope"))


def test_gcp_project_id_is_not_read(load):
    with pytest.raises(RuntimeError):
        load("bq", GCP_PROJECT_ID="legacy-proj")


def test_gcp_project_id_ignored_when_lol_project_id_set(load):
    bq = load("bq", LOL_PROJECT_ID="env-proj", GCP_PROJECT_ID="legacy-proj")
    assert bq.PROJECT_ID == "env-proj"
    assert "legacy-proj" not in bq.TABLE


def test_missing_id_constructs_no_bigquery_client(load, fake_client):
    with pytest.raises(RuntimeError):
        load("bq")
    assert fake_client.instances == []


def test_main_in_bigquery_mode_fails_to_import_without_id(load):
    with pytest.raises(RuntimeError):
        load("main", DATA_SOURCE="bigquery")


# --- Sample mode needs nothing ------------------------------------------------------------


def test_sample_mode_needs_no_project_id_or_secrets(load, client_for, fake_client, tmp_path):
    main = load("main", LOL_SECRETS_DIR=str(tmp_path / "does-not-exist"))
    c = client_for(main)
    assert c.get("/api/health").json() == {"source": "sample"}
    assert c.get("/api/overview").status_code == 200
    assert c.get("/api/activities").status_code == 200
    assert "bq" not in sys.modules
    assert fake_client.instances == []


@pytest.mark.parametrize("value", ["sample", "SAMPLE", "something-else", ""])
def test_non_bigquery_data_source_uses_sample(load, client_for, value):
    main = load("main", DATA_SOURCE=value)
    assert main.source.__name__ == "sample"
    assert "bq" not in sys.modules


@pytest.mark.parametrize("value", ["bigquery", "BigQuery", "BIGQUERY"])
def test_bigquery_data_source_case_insensitive(load, client_for, value):
    main = load("main", DATA_SOURCE=value, LOL_PROJECT_ID="p")
    assert main.source.__name__ == "bq"
    assert client_for(main).get("/api/health").json() == {"source": "bigquery"}


# --- Client creation ----------------------------------------------------------------------


def test_client_created_lazily_once_with_project(load, fake_client):
    bq = load("bq", LOL_PROJECT_ID="lazy-proj")
    assert fake_client.instances == []  # not at import
    bq.activities()
    bq.track("x")
    bq.activities()
    assert len(fake_client.instances) == 1
    assert fake_client.instances[0].kwargs.get("project") == "lazy-proj"


def test_no_hardcoded_project_in_api_sources():
    # The only project ID reference in bq.py should come from get_project_id().
    src = (Path(__file__).resolve().parent.parent / "bq.py").read_text(encoding="utf-8")
    assert "GCP_PROJECT_ID" not in src
    assert "PROJECT_ID = get_project_id()" in src
