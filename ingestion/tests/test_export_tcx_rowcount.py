"""ingestion/SPEC.md "export_tcx.py": parse_tcx_to_parquet returns the number of rows written."""
import pyarrow.parquet as pq
import pytest

NS = "http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2"
EXT = "http://www.garmin.com/xmlschemas/ActivityExtension/v2"


def trackpoint(t, lat=None, lng=None, hr=None, run_cadence=None):
    pos = ""
    if lat is not None or lng is not None:
        pos = "<Position>"
        if lat is not None:
            pos += f"<LatitudeDegrees>{lat}</LatitudeDegrees>"
        if lng is not None:
            pos += f"<LongitudeDegrees>{lng}</LongitudeDegrees>"
        pos += "</Position>"
    time = f"<Time>{t}</Time>" if t else ""
    hr_xml = f"<HeartRateBpm><Value>{hr}</Value></HeartRateBpm>" if hr is not None else ""
    ext = (f'<Extensions><ns3:TPX xmlns:ns3="{EXT}"><ns3:RunCadence>{run_cadence}</ns3:RunCadence></ns3:TPX></Extensions>'
           if run_cadence is not None else "")
    return f"<Trackpoint>{time}{pos}{hr_xml}{ext}</Trackpoint>"


def tcx(*laps, sport="Running"):
    sport_attr = f' Sport="{sport}"' if sport is not None else ""
    body = "".join(f"<Lap><Track>{''.join(pts)}</Track></Lap>" for pts in laps)
    return (f'<?xml version="1.0" encoding="UTF-8"?><TrainingCenterDatabase xmlns="{NS}">'
            f'<Activities><Activity{sport_attr}><Id>2026-12-03T07:00:00Z</Id>{body}</Activity>'
            f"</Activities></TrainingCenterDatabase>")


@pytest.fixture
def ex(pipeline):
    return pipeline("export_tcx")


def _convert(ex, tmp_path, xml, **kw):
    src = tmp_path / "a.tcx"
    src.write_text(xml, encoding="utf-8")
    out = tmp_path / "a.parquet"
    n = ex.parse_tcx_to_parquet(src, out, "act1", **kw)
    return n, pq.read_table(out)


def test_returns_row_count_and_drops_points_without_gps(ex, tmp_path):
    xml = tcx(
        [
            trackpoint("2026-12-03T07:00:00Z", 51.0, -0.1, hr=120),
            trackpoint("2026-12-03T07:00:01Z"),  # no position
            trackpoint("2026-12-03T07:00:02Z", 51.0001, None),  # no longitude
            trackpoint(None, 51.0002, -0.1002),  # no time
            trackpoint("2026-12-03T07:00:03Z", 51.0003, -0.1003, run_cadence=88),
        ],
        [trackpoint("2026-12-03T07:01:00Z", 51.001, -0.101)],
    )
    n, table = _convert(ex, tmp_path, xml)
    assert n == 3
    assert table.num_rows == n
    assert table.column("point_index").to_pylist() == [0, 1, 2]
    assert table.column("segment_index").to_pylist() == [0, 0, 1]


def test_no_valid_points_returns_zero(ex, tmp_path):
    xml = tcx([trackpoint("2026-12-03T07:00:00Z"), trackpoint("2026-12-03T07:00:01Z")])
    n, table = _convert(ex, tmp_path, xml)
    assert n == 0
    assert table.num_rows == 0
    assert len(table.schema) == 14


def test_athlete_id_argument_is_written(ex, tmp_path):
    xml = tcx([trackpoint("2026-12-03T07:00:00Z", 51.0, -0.1)])
    n, table = _convert(ex, tmp_path, xml, athlete_id="runner_zq9")
    assert n == 1
    assert table.column("athlete_id").to_pylist() == ["runner_zq9"]


def test_default_athlete_id(ex, tmp_path):
    xml = tcx([trackpoint("2026-12-03T07:00:00Z", 51.0, -0.1)])
    _, table = _convert(ex, tmp_path, xml)
    assert table.column("athlete_id").to_pylist() == ["athlete_1"]


def test_return_type_is_int(ex, tmp_path):
    xml = tcx([trackpoint("2026-12-03T07:00:00Z", 51.0, -0.1)] * 4)
    n, _ = _convert(ex, tmp_path, xml)
    assert isinstance(n, int) and n == 4


@pytest.mark.parametrize("sport", ["Running", "Biking", "Other"])
def test_sport_column_from_activity_attribute(ex, tmp_path, sport):
    xml = tcx([trackpoint("2026-12-03T07:00:00Z", 51.0, -0.1)] * 2, sport=sport)
    _, table = _convert(ex, tmp_path, xml)
    assert table.schema.names[-1] == "sport"
    assert table.column("sport").to_pylist() == [sport, sport]


def test_sport_missing_is_null(ex, tmp_path):
    xml = tcx([trackpoint("2026-12-03T07:00:00Z", 51.0, -0.1)], sport=None)
    _, table = _convert(ex, tmp_path, xml)
    assert table.column("sport").to_pylist() == [None]


def test_read_sport_from_file(ex, tmp_path):
    src = tmp_path / "b.tcx"
    src.write_text(tcx([], sport="Biking"), encoding="utf-8")
    assert ex.read_sport_from_file(src) == "Biking"
