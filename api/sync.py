"""Sync: pull new Google Health activities into BigQuery in a background thread.

It runs the ingestion pipeline's stages for each activity that isn't in BigQuery yet:
download the TCX, convert it to Parquet, upload it to GCS and load it. Only one sync runs
at a time. It uses the saved Google sign-in and never opens a browser.
"""
import copy
import datetime as dt
import threading
from pathlib import Path

import bq  # also puts ingestion/pipeline on sys.path
import config

DATA_DIR = Path(config.__file__).resolve().parent / "data"  # same folders as running the scripts by hand

_lock = threading.Lock()
_status = {"state": "idle"}


def _now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def status() -> dict:
    with _lock:
        return copy.deepcopy(_status)


def _update(**fields):
    with _lock:
        _status.update(fields)


def _append(key, item):
    with _lock:
        _status[key].append(item)


def start(on_loaded=None) -> bool:
    """Starts a sync. Returns False if one is already running.

    on_loaded is called once at the end if at least one activity was loaded.
    """
    with _lock:
        if _status["state"] == "running":
            return False
        _status.clear()
        _status.update(
            state="running", started_at=_now(), finished_at=None,
            found=None, new=None, processed=0,
            loaded=[], skipped=[], failed=[],
            error=None, error_code=None,
        )
    threading.Thread(target=_run, args=(on_loaded,), daemon=True, name="sync").start()
    return True


def _run(on_loaded):
    final = {"state": "done"}
    try:
        _sync()
    except NotConnected as e:
        final = {"state": "error", "error": str(e), "error_code": "not_connected"}
    except Exception as e:
        final = {"state": "error", "error": str(e) or type(e).__name__, "error_code": "failed"}
    finally:
        # Clear the API's cache before reporting the end, so a refetch right after sees the new data.
        # Whatever happens, the state must leave "running", or every later sync gets a 409.
        try:
            if on_loaded and status()["loaded"]:
                on_loaded()
        finally:
            _update(finished_at=_now(), **final)


class NotConnected(Exception):
    pass


def _sync():
    import bq_loader
    import export_tcx
    import fetch_activities

    try:
        session = fetch_activities.get_authenticated_session(interactive=False)
    except fetch_activities.NotConnectedError as e:
        raise NotConnected(str(e)) from e

    remote = fetch_activities.fetch_activity_summaries(session)
    have = bq.loaded_activity_ids()
    new = [a for a in remote if a["id"] != "Unknown" and a["id"] not in have]
    _update(found=len(remote), new=len(new))

    raw_dir = DATA_DIR / "raw"
    staged_dir = DATA_DIR / "staged"
    raw_dir.mkdir(parents=True, exist_ok=True)
    staged_dir.mkdir(parents=True, exist_ok=True)

    for a in new:
        aid = a["id"]
        try:
            if not a["has_gps"]:
                _append("skipped", {"id": aid, "reason": "no GPS"})
                continue
            tcx = export_tcx.download_tcx_payload(session, aid, raw_dir / f"{aid}.tcx")
            parquet = staged_dir / f"{aid}.parquet"
            points = export_tcx.parse_tcx_to_parquet(tcx, parquet, aid, athlete_id=bq.ATHLETE_ID)
            if not points:
                _append("skipped", {"id": aid, "reason": "no GPS points in the TCX"})
                continue
            bq_loader.load_gcs_to_bigquery(bq_loader.upload_parquet_to_gcs(parquet))
            _append("loaded", {"id": aid, "start": a["start"], "points": points})
        except Exception as e:  # one bad activity shouldn't stop the rest
            _append("failed", {"id": aid, "error": str(e) or type(e).__name__})
        finally:
            with _lock:
                _status["processed"] += 1
