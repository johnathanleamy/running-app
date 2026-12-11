import datetime
import json
import os
import requests
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials

# The specific Google Health API scopes required for workouts and GPS routes
SCOPES = [
    "https://www.googleapis.com/auth/googlehealth.activity_and_fitness.readonly",
    "https://www.googleapis.com/auth/googlehealth.location.readonly"
]

from config import CLIENT_SECRET_FILE, TOKEN_FILE

class NotConnectedError(RuntimeError):
    """There is no usable Google Health token and signing in needs the browser."""


def get_authenticated_session(interactive: bool = True) -> requests.Session:
    """Handles the OAuth2 flow and returns a requests Session with the Bearer token.

    With interactive=False (used by the API's Sync), it never opens the browser:
    if the saved token is missing or can't be refreshed it raises NotConnectedError.
    """
    creds = None
    
    # 1. Check if we already have a saved token from a previous run
    if TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)
        
    # 2. If no valid credentials, refresh them, or run the local server flow to log in
    if not creds or not creds.valid:
        refreshed = False
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
                refreshed = True
            except RefreshError as e:
                # Google rejected the saved sign-in (expired or revoked): only the browser can fix it.
                if not interactive:
                    raise NotConnectedError(f"The saved Google Health sign-in no longer works ({e}).") from e
                print(f"The saved Google Health sign-in no longer works ({e}). Signing in again...")
        if not refreshed:
            if not interactive:
                raise NotConnectedError(f"Not signed in to Google Health: no usable token in {TOKEN_FILE}.")
            flow = InstalledAppFlow.from_client_secrets_file(
                str(CLIENT_SECRET_FILE), SCOPES
            )
            # This opens your browser to consent to the scopes
            creds = flow.run_local_server(port=8000)
            
        # Save the credentials for the next run
        TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(TOKEN_FILE, "w") as token:
            token.write(creds.to_json())

    # 3. Create a requests session and attach the authorization header
    session = requests.Session()
    session.headers.update({
        "Authorization": f"Bearer {creds.token}",
        "Content-Type": "application/json"
    })
    return session


ACTIVITIES_URL = "https://health.googleapis.com/v4/users/me/dataTypes/exercise/dataPoints"


def summarize_activity(point: dict) -> dict:
    """Pulls the fields we use out of one exercise data point. Missing fields get defaults."""
    # The ID is the last segment of the resource name
    name = point.get("name", "")
    # All fitness data is nested inside the 'exercise' block
    exercise = point.get("exercise", {})
    # Metrics are inside the 'metricsSummary' block
    distance_mm = exercise.get("metricsSummary", {}).get("distanceMillimeters", 0)
    return {
        "id": name.split("/")[-1] if name else "Unknown",
        "start": exercise.get("interval", {}).get("startTime", "Unknown"),
        "type": exercise.get("exerciseType", "UNKNOWN"),
        "distance_m": distance_mm / 1000.0 if distance_mm else 0.0,
        "has_gps": exercise.get("exerciseMetadata", {}).get("hasGps", False),
    }


MAX_PAGES = 500  # a guard against a server that never stops returning a page token


def fetch_activity_summaries(session: requests.Session) -> list:
    """Returns summaries of every exercise data point, following nextPageToken through all
    pages. HTTP errors raise."""
    summaries = []
    token = None
    seen = set()
    for _ in range(MAX_PAGES):
        params = {"pageToken": token} if token else None
        response = session.get(ACTIVITIES_URL, params=params)
        response.raise_for_status()
        body = response.json()
        summaries.extend(summarize_activity(p) for p in body.get("dataPoints", []))
        token = body.get("nextPageToken")
        if not token or token in seen:
            return summaries
        seen.add(token)
    raise RuntimeError(f"Gave up listing activities after {MAX_PAGES} pages.")


def list_recent_activities(session: requests.Session):
    """Fetches the exercise data points from the Google Health API and prints them."""
    print(f"Fetching activities from {ACTIVITIES_URL}...")
    activities = fetch_activity_summaries(session)

    print(f"\nFound {len(activities)} activities.\n")
    print(f"{'Data Point ID':<22} | {'Start Time':<22} | {'Type':<10} | {'Distance (m)':<12} | {'Has GPS'}")
    print("-" * 85)

    for a in activities:
        print(f"{a['id']:<22} | {a['start']:<22} | {a['type']:<10} | {a['distance_m']:<12.2f} | {a['has_gps']}")

if __name__ == "__main__":
    if not os.path.exists(CLIENT_SECRET_FILE):
        print(f"Error: {CLIENT_SECRET_FILE} not found.")
        print("Please download your OAuth client credentials from the Google Cloud Console and save them here.")
        exit(1)
        
    api_session = get_authenticated_session()
    list_recent_activities(api_session)