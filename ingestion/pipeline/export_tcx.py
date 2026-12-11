import datetime
import hashlib
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List

import pyarrow as pa
import pyarrow.parquet as pq
from fetch_activities import get_authenticated_session

def download_tcx_payload(session, activity_id: str, output_path: Path) -> Path:
    """
    Calls the exportExerciseTcx endpoint and downloads the raw XML.
    The ?alt=media parameter is required to receive the raw file instead of a JSON wrapper.
    """
    url = f"https://health.googleapis.com/v4/users/me/dataTypes/exercise/dataPoints/{activity_id}:exportExerciseTcx?alt=media"
    
    print(f"Downloading telemetry for {activity_id}...")
    response = session.get(url)
    response.raise_for_status()
    
    with open(output_path, "wb") as f:
        f.write(response.content)
        
    return output_path

def generate_file_sha256(file_path: Path) -> str:
    """Generates a hash of the raw file to track lineage in BigQuery."""
    sha256_hash = hashlib.sha256()
    with open(file_path, "rb") as f:
        for byte_block in iter(lambda: f.read(65536), b""):
            sha256_hash.update(byte_block)
    return sha256_hash.hexdigest()

def strip_namespace(tag: str) -> str:
    """Helper to cleanly parse XML tags ignoring their schema namespace."""
    return tag.split('}')[-1] if '}' in tag else tag

def read_sport(root) -> "str | None":
    """The Sport attribute of the first <Activity>, e.g. "Running", "Biking" or "Other"."""
    for elem in root.iter():
        if strip_namespace(elem.tag) == "Activity":
            return elem.get("Sport") or None
    return None

def read_sport_from_file(tcx_file: Path) -> "str | None":
    return read_sport(ET.parse(tcx_file).getroot())

def parse_tcx_to_parquet(tcx_file: Path, parquet_file: Path, activity_id: str, athlete_id: str = "athlete_1"):
    """
    Parses a TCX XML file into an Apache Arrow Table and saves it as Snappy-compressed Parquet.
    """
    print(f"Parsing {tcx_file.name} to Parquet...")
    file_hash = generate_file_sha256(tcx_file)
    tree = ET.parse(tcx_file)
    root = tree.getroot()
    sport = read_sport(root)

    # PyArrow columnar arrays
    rows: Dict[str, List[Any]] = {
        "point_id": [], "activity_id": [], "athlete_id": [],
        "track_index": [], "segment_index": [], "point_index": [],
        "recorded_at": [], "latitude": [], "longitude": [],
        "elevation_meters": [], "heart_rate_bpm": [], "cadence_rpm": [],
        "source_file_sha256": [], "sport": [],
    }

    point_counter = 0
    lap_index = 0

    # Iterate through the TCX hierarchy
    for activity in root.iter():
        if strip_namespace(activity.tag) == "Activity":
            for lap in activity:
                if strip_namespace(lap.tag) == "Lap":
                    for track in lap:
                        if strip_namespace(track.tag) == "Track":
                            for trkpt in track:
                                if strip_namespace(trkpt.tag) == "Trackpoint":
                                    
                                    # Temporary variables for this point
                                    pt_time = None
                                    lat, lng = None, None
                                    alt = None
                                    hr = None
                                    cad = None

                                    # Parse individual elements within the Trackpoint
                                    for elem in trkpt:
                                        tag = strip_namespace(elem.tag)
                                        if tag == "Time":
                                            pt_time = datetime.datetime.fromisoformat(elem.text).astimezone(datetime.timezone.utc)
                                        elif tag == "Position":
                                            for pos_elem in elem:
                                                pos_tag = strip_namespace(pos_elem.tag)
                                                if pos_tag == "LatitudeDegrees": lat = float(pos_elem.text)
                                                elif pos_tag == "LongitudeDegrees": lng = float(pos_elem.text)
                                        elif tag == "AltitudeMeters":
                                            alt = float(elem.text)
                                        elif tag == "HeartRateBpm":
                                            for hr_elem in elem:
                                                if strip_namespace(hr_elem.tag) == "Value": hr = int(hr_elem.text)
                                        elif tag == "Cadence":
                                            cad = int(elem.text)
                                        elif tag == "Extensions":
                                            # Some devices put running cadence in an extension block
                                            for ext in elem.iter():
                                                if strip_namespace(ext.tag) == "RunCadence":
                                                    cad = int(ext.text)

                                    # Only append valid points with coordinates
                                    if lat is not None and lng is not None and pt_time is not None:
                                        rows["point_id"].append(f"{activity_id}_{lap_index}_{point_counter}")
                                        rows["activity_id"].append(activity_id)
                                        rows["athlete_id"].append(athlete_id)
                                        rows["track_index"].append(0)
                                        rows["segment_index"].append(lap_index)
                                        rows["point_index"].append(point_counter)
                                        rows["recorded_at"].append(pt_time)
                                        rows["latitude"].append(lat)
                                        rows["longitude"].append(lng)
                                        rows["elevation_meters"].append(alt)
                                        rows["heart_rate_bpm"].append(hr)
                                        rows["cadence_rpm"].append(cad)
                                        rows["source_file_sha256"].append(file_hash)
                                        rows["sport"].append(sport)
                                        point_counter += 1
                    lap_index += 1

    # Strict PyArrow Schema Definition
    schema = pa.schema([
        ("point_id", pa.string()),
        ("activity_id", pa.string()),
        ("athlete_id", pa.string()),
        ("track_index", pa.int32()),
        ("segment_index", pa.int32()),
        ("point_index", pa.int32()),
        ("recorded_at", pa.timestamp("us", tz="UTC")),
        ("latitude", pa.float64()),
        ("longitude", pa.float64()),
        ("elevation_meters", pa.float64()),
        ("heart_rate_bpm", pa.int32()),
        ("cadence_rpm", pa.int32()),
        ("source_file_sha256", pa.string()),
        ("sport", pa.string()),  # TCX <Activity Sport="...">; the API keeps only "Running"
    ])

    table = pa.Table.from_pydict(rows, schema=schema)
    pq.write_table(table, parquet_file, compression="SNAPPY", use_dictionary=True)
    print(f"Success! {point_counter} points written to {parquet_file.name}")
    return point_counter


if __name__ == "__main__":
    import sys
    
    if len(sys.argv) < 2:
        print("Usage: python export_tcx.py <activity_data_point_id>")
        sys.exit(1)
        
    activity_id = sys.argv[1]
    
    # Setup directories
    raw_dir = Path("./data/raw")
    parquet_dir = Path("./data/staged")
    raw_dir.mkdir(parents=True, exist_ok=True)
    parquet_dir.mkdir(parents=True, exist_ok=True)
    
    tcx_path = raw_dir / f"{activity_id}.tcx"
    parquet_path = parquet_dir / f"{activity_id}.parquet"
    
    session = get_authenticated_session()
    
    # 1. Download
    download_tcx_payload(session, activity_id, tcx_path)
    
    # 2. Parse and Convert
    parse_tcx_to_parquet(tcx_path, parquet_path, activity_id)