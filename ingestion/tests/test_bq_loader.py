"""ingestion/SPEC.md "bq_loader.py": upload and load propagate GoogleAPIError instead of exiting.
storage.Client and bigquery.Client are faked; nothing reaches GCP."""
from unittest import mock

import pytest
from google.api_core.exceptions import BadRequest, Forbidden, GoogleAPIError


@pytest.fixture
def loader(pipeline):
    return pipeline("bq_loader")


@pytest.fixture
def parquet(tmp_path):
    p = tmp_path / "act1.parquet"
    p.write_bytes(b"PAR1")
    return p


@pytest.fixture
def no_exit(monkeypatch, loader):
    def _exit(*a, **k):
        raise AssertionError("bq_loader called sys.exit")

    monkeypatch.setattr(loader.sys, "exit", _exit)


def fake_storage(monkeypatch, loader, upload_error=None):
    client = mock.Mock()
    blob = client.bucket.return_value.blob.return_value
    blob.upload_from_filename.side_effect = upload_error
    ctor = mock.Mock(return_value=client)
    monkeypatch.setattr(loader.storage, "Client", ctor)
    return ctor, client, blob


def fake_bigquery(monkeypatch, loader, result_error=None, load_error=None, num_rows=42):
    client = mock.Mock()
    if load_error is not None:
        client.load_table_from_uri.side_effect = load_error
    client.load_table_from_uri.return_value.result.side_effect = result_error
    client.get_table.return_value.num_rows = num_rows
    ctor = mock.Mock(return_value=client)
    monkeypatch.setattr(loader.bigquery, "Client", ctor)
    return ctor, client


def test_import_uses_env_project_id(loader):
    assert loader.PROJECT_ID == "test-proj"


# --- upload_parquet_to_gcs ------------------------------------------------------------------


def test_upload_returns_uri(monkeypatch, loader, parquet, no_exit):
    ctor, client, blob = fake_storage(monkeypatch, loader)
    uri = loader.upload_parquet_to_gcs(parquet)
    assert uri == "gs://test-bucket/staged_telemetry/act1.parquet"
    client.bucket.assert_called_once_with("test-bucket")
    client.bucket.return_value.blob.assert_called_once_with("staged_telemetry/act1.parquet")
    blob.upload_from_filename.assert_called_once()


def test_upload_bucket_from_file(monkeypatch, loader, parquet, secrets_dir, no_exit):
    monkeypatch.delenv("LOL_BUCKET")
    (secrets_dir / "bucket.txt").write_text("  file-bucket  \nignored\n")
    _, client, _ = fake_storage(monkeypatch, loader)
    assert loader.upload_parquet_to_gcs(parquet) == "gs://file-bucket/staged_telemetry/act1.parquet"
    client.bucket.assert_called_once_with("file-bucket")


def test_upload_without_bucket_raises(monkeypatch, loader, parquet, no_exit):
    monkeypatch.delenv("LOL_BUCKET")
    ctor, _, _ = fake_storage(monkeypatch, loader)
    with pytest.raises(RuntimeError, match="LOL_BUCKET"):
        loader.upload_parquet_to_gcs(parquet)
    ctor.assert_not_called()


@pytest.mark.parametrize("err", [Forbidden("no access"), GoogleAPIError("boom")])
def test_upload_error_propagates(monkeypatch, loader, parquet, no_exit, err):
    fake_storage(monkeypatch, loader, upload_error=err)
    with pytest.raises(GoogleAPIError) as info:
        loader.upload_parquet_to_gcs(parquet)
    assert info.value is err


# --- load_gcs_to_bigquery -------------------------------------------------------------------


def test_load_appends_parquet_without_autodetect(monkeypatch, loader, no_exit, capsys):
    ctor, client = fake_bigquery(monkeypatch, loader, num_rows=1234)
    loader.load_gcs_to_bigquery("gs://test-bucket/staged_telemetry/act1.parquet")
    call = client.load_table_from_uri.call_args
    args, kwargs = call.args, call.kwargs
    assert args[0] == "gs://test-bucket/staged_telemetry/act1.parquet"
    table = args[1] if len(args) > 1 else kwargs.get("destination")
    assert str(table).endswith("raw_telemetry.raw_trackpoints")
    cfg = kwargs["job_config"]
    assert cfg.source_format == "PARQUET"
    assert cfg.write_disposition == "WRITE_APPEND"
    assert not cfg.autodetect
    client.load_table_from_uri.return_value.result.assert_called_once()
    assert "1234" in capsys.readouterr().out


@pytest.mark.parametrize("where", ["result", "start"])
def test_load_error_propagates(monkeypatch, loader, no_exit, where):
    err = BadRequest("schema mismatch")
    if where == "result":
        fake_bigquery(monkeypatch, loader, result_error=err)
    else:
        fake_bigquery(monkeypatch, loader, load_error=err)
    with pytest.raises(GoogleAPIError) as info:
        loader.load_gcs_to_bigquery("gs://test-bucket/staged_telemetry/act1.parquet")
    assert info.value is err


# --- import without a project ID -------------------------------------------------------------


def test_import_without_project_id_raises(monkeypatch):
    import importlib
    import sys

    monkeypatch.delenv("LOL_PROJECT_ID")
    for name in ("config", "bq_loader"):
        sys.modules.pop(name, None)
    with pytest.raises(RuntimeError):
        importlib.import_module("bq_loader")


# --- repeat loads ----------------------------------------------------------------------------


def test_loaded_activity_ids_queries_with_array_parameter(monkeypatch, loader):
    _, client = fake_bigquery(monkeypatch, loader)
    client.query.return_value.result.return_value = [{"activity_id": "a1"}]
    assert loader.loaded_activity_ids(["a2", "a1", "a1"]) == {"a1"}
    sql = client.query.call_args.args[0]
    cfg = client.query.call_args.kwargs["job_config"]
    assert "`test-proj.raw_telemetry.raw_trackpoints`" in sql and "IN UNNEST(@ids)" in sql
    (param,) = cfg.query_parameters
    assert (param.name, param.array_type, param.values) == ("ids", "STRING", ["a1", "a2"])


def test_loaded_activity_ids_empty_makes_no_query(monkeypatch, loader):
    ctor, _ = fake_bigquery(monkeypatch, loader)
    assert loader.loaded_activity_ids([]) == set()
    ctor.assert_not_called()


def _run_script(monkeypatch, loader, parquet_path, loaded):
    monkeypatch.setattr(loader, "loaded_activity_ids", lambda ids: set(ids) & loaded)
    upload = mock.Mock(return_value="gs://b/x.parquet")
    load = mock.Mock()
    monkeypatch.setattr(loader, "upload_parquet_to_gcs", upload)
    monkeypatch.setattr(loader, "load_gcs_to_bigquery", load)
    return loader.main(["bq_loader.py", str(parquet_path)]), upload, load


def _parquet(tmp_path, ids):
    import pyarrow as pa
    import pyarrow.parquet as pq
    p = tmp_path / "real.parquet"
    pq.write_table(pa.table({"activity_id": pa.array(ids, pa.string())}), p)
    return p


def test_script_refuses_activity_already_loaded(monkeypatch, loader, tmp_path, capsys):
    code, upload, load = _run_script(monkeypatch, loader, _parquet(tmp_path, ["a1", "a1"]), {"a1"})
    assert code == 1
    upload.assert_not_called()
    load.assert_not_called()
    assert "already in BigQuery" in capsys.readouterr().out


def test_script_loads_new_activity(monkeypatch, loader, tmp_path):
    code, upload, load = _run_script(monkeypatch, loader, _parquet(tmp_path, ["a2"]), {"a1"})
    assert code == 0
    upload.assert_called_once()
    load.assert_called_once_with("gs://b/x.parquet")
