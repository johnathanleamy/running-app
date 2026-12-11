"""migrate_sport.py: reading sports from raw TCX files and the rebuild statement. No GCP calls."""
from unittest import mock

import pytest

NS = "http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2"


def _tcx(sport):
    return (f'<?xml version="1.0"?><TrainingCenterDatabase xmlns="{NS}"><Activities>'
            f'<Activity Sport="{sport}"><Id>x</Id></Activity></Activities></TrainingCenterDatabase>')


@pytest.fixture
def mig(pipeline):
    pipeline("bq_loader")
    return pipeline("migrate_sport")


def test_sports_for_reads_existing_files_without_signing_in(mig, tmp_path):
    (tmp_path / "a1.tcx").write_text(_tcx("Running"), encoding="utf-8")
    (tmp_path / "a2.tcx").write_text(_tcx("Biking"), encoding="utf-8")
    factory = mock.Mock()
    assert mig.sports_for(["a1", "a2"], raw_dir=tmp_path, session_factory=factory) == {
        "a1": "Running", "a2": "Biking"}
    factory.assert_not_called()


def test_sports_for_downloads_missing_files(mig, tmp_path, monkeypatch):
    def fake_download(session, aid, path):
        path.write_text(_tcx("Other"), encoding="utf-8")
        return path

    monkeypatch.setattr(mig.export_tcx, "download_tcx_payload", fake_download)
    factory = mock.Mock()
    assert mig.sports_for(["a3", "a4"], raw_dir=tmp_path, session_factory=factory) == {
        "a3": "Other", "a4": "Other"}
    factory.assert_called_once()  # one session for all downloads


def test_rebuild_sql_keeps_partitioning_and_dedupes(mig):
    sql = mig.rebuild_sql("p.raw_telemetry.raw_trackpoints")
    assert "CREATE OR REPLACE TABLE `p.raw_telemetry.raw_trackpoints`" in sql
    assert "PARTITION BY DATE(recorded_at)" in sql and "CLUSTER BY activity_id" in sql
    assert "PARTITION BY t.point_id" in sql
    assert "@ids" in sql and "@sports" in sql
