"""Locates secrets and private config outside the repo.

Default directory: ~/.config/lol-telemetry (override with LOL_SECRETS_DIR).
Contents:
    client_secret.json   Google OAuth client (downloaded from Cloud Console)
    token.json           OAuth token cache (created on first run)
    project_id.txt       GCP project ID (single line)
    bucket.txt           Cloud Storage bucket for staged Parquet (single line)

LOL_PROJECT_ID and LOL_BUCKET override project_id.txt and bucket.txt.
"""
import os
from pathlib import Path

SECRETS_DIR = Path(
    os.environ.get("LOL_SECRETS_DIR", Path.home() / ".config" / "lol-telemetry")
)
CLIENT_SECRET_FILE = SECRETS_DIR / "client_secret.json"
TOKEN_FILE = SECRETS_DIR / "token.json"
PROJECT_ID_FILE = SECRETS_DIR / "project_id.txt"
BUCKET_FILE = SECRETS_DIR / "bucket.txt"


def get_project_id() -> str:
    """Returns the GCP project ID from LOL_PROJECT_ID or project_id.txt."""
    project_id = os.environ.get("LOL_PROJECT_ID")
    if not project_id and PROJECT_ID_FILE.exists():
        lines = PROJECT_ID_FILE.read_text().splitlines()
        project_id = lines[0].strip() if lines else ""
    if not project_id:
        raise RuntimeError(
            f"GCP project ID not set. Set LOL_PROJECT_ID or put it in {PROJECT_ID_FILE}"
        )
    return project_id


def get_bucket_name() -> str:
    """Returns the Cloud Storage bucket from LOL_BUCKET or bucket.txt."""
    bucket = os.environ.get("LOL_BUCKET")
    if not bucket and BUCKET_FILE.exists():
        lines = BUCKET_FILE.read_text().splitlines()
        bucket = lines[0].strip() if lines else ""
    if not bucket:
        raise RuntimeError(
            f"Cloud Storage bucket not set. Set LOL_BUCKET or put it in {BUCKET_FILE}"
        )
    return bucket
