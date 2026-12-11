import os
import sys
from pathlib import Path
from google.cloud import storage, bigquery
from google.api_core.exceptions import GoogleAPIError

# Configuration based on our initial GCP setup
from config import get_bucket_name, get_project_id

PROJECT_ID = get_project_id()  # from LOL_PROJECT_ID or ~/.config/lol-telemetry/project_id.txt
BQ_DATASET = "raw_telemetry"
BQ_TABLE = "raw_trackpoints"

def upload_parquet_to_gcs(local_file: Path) -> str:
    """Uploads the local Parquet file to Google Cloud Storage. GoogleAPIError propagates."""
    BUCKET_NAME = get_bucket_name()  # from LOL_BUCKET or ~/.config/lol-telemetry/bucket.txt
    print(f"Uploading {local_file.name} to GCS bucket: {BUCKET_NAME}...")
    storage_client = storage.Client(project=PROJECT_ID)
    bucket = storage_client.bucket(BUCKET_NAME)

    destination_blob_name = f"staged_telemetry/{local_file.name}"
    blob = bucket.blob(destination_blob_name)

    blob.upload_from_filename(local_file)
    gcs_uri = f"gs://{BUCKET_NAME}/{destination_blob_name}"
    print(f"Successfully uploaded to {gcs_uri}")
    return gcs_uri


def table_ref() -> str:
    return f"{PROJECT_ID}.{BQ_DATASET}.{BQ_TABLE}"


def loaded_activity_ids(activity_ids) -> set:
    """Which of these activity IDs already have rows in the table. GoogleAPIError propagates."""
    activity_ids = sorted(set(activity_ids))
    if not activity_ids:
        return set()
    bq_client = bigquery.Client(project=PROJECT_ID)
    sql = f"SELECT DISTINCT activity_id FROM `{table_ref()}` WHERE activity_id IN UNNEST(@ids)"
    job_config = bigquery.QueryJobConfig(
        query_parameters=[bigquery.ArrayQueryParameter("ids", "STRING", activity_ids)]
    )
    return {r["activity_id"] for r in bq_client.query(sql, job_config=job_config).result()}


def parquet_activity_ids(local_file: Path) -> set:
    import pyarrow.parquet as pq
    return set(pq.read_table(local_file, columns=["activity_id"]).column("activity_id").to_pylist())


def load_gcs_to_bigquery(gcs_uri: str):
    """Triggers a BigQuery Load Job to ingest the Parquet file. GoogleAPIError propagates."""
    print(f"Initiating BigQuery Load Job from {gcs_uri}...")
    bq_client = bigquery.Client(project=PROJECT_ID)
    table = table_ref()

    # Configure the load job to append to the existing partitioned table
    job_config = bigquery.LoadJobConfig(
        source_format=bigquery.SourceFormat.PARQUET,
        write_disposition=bigquery.WriteDisposition.WRITE_APPEND,
        # We don't need autodetect=True because Parquet has a strict embedded schema
        # that already matches our target DDL exactly.
    )

    load_job = bq_client.load_table_from_uri(
        gcs_uri,
        table,
        job_config=job_config
    )

    # Wait for the job to complete
    load_job.result()

    destination_table = bq_client.get_table(table)
    print(f"Success! Table {table} now has {destination_table.num_rows} total rows.")


def main(argv) -> int:
    """The script: load one Parquet file unless its activity is already in BigQuery."""
    if len(argv) < 2:
        print("Usage: python bq_loader.py <path_to_parquet_file>")
        return 1

    target_parquet = Path(argv[1])
    if not target_parquet.exists():
        print(f"Error: File {target_parquet} not found.")
        return 1

    try:
        # Appending is not idempotent, so refuse an activity that is already loaded.
        ids = parquet_activity_ids(target_parquet)
        if not ids:
            print(f"Nothing to load: {target_parquet} has no rows.")
            return 0
        already = loaded_activity_ids(ids)
        if already:
            print(f"Not loading: activity {', '.join(sorted(already))} is already in BigQuery.")
            return 1
        uploaded_uri = upload_parquet_to_gcs(target_parquet)
        load_gcs_to_bigquery(uploaded_uri)
    except GoogleAPIError as e:
        print(f"Load failed: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
