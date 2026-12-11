"""One-time migration: add the `sport` column to raw_trackpoints, fill it in, and drop repeated rows.

For every activity in the table it reads <Activity Sport="..."> from data/raw/<id>.tcx,
downloading the TCX first if it isn't there. Then it rebuilds the table in one statement,
keeping one row per point_id and setting `sport`. Safe to run again.

    python migrate_sport.py            # show what would change
    python migrate_sport.py --apply    # rebuild the table
"""
import sys
from collections import Counter
from pathlib import Path

from google.cloud import bigquery

import bq_loader
import export_tcx

RAW_DIR = Path(__file__).resolve().parent / "data" / "raw"


def rebuild_sql(table: str) -> str:
    """Keeps one row per point_id and sets sport from @ids/@sports (parallel arrays)."""
    return f"""
    CREATE OR REPLACE TABLE `{table}`
    PARTITION BY DATE(recorded_at)
    CLUSTER BY activity_id
    AS
    SELECT t.* EXCEPT (sport), COALESCE(s.sport, t.sport) AS sport
    FROM `{table}` AS t
    LEFT JOIN (
      SELECT id AS activity_id, @sports[OFFSET(o)] AS sport
      FROM UNNEST(@ids) AS id WITH OFFSET o
    ) AS s ON s.activity_id = t.activity_id
    QUALIFY ROW_NUMBER() OVER (PARTITION BY t.point_id ORDER BY t.recorded_at) = 1
    """


def sports_for(activity_ids, raw_dir: Path = RAW_DIR, session_factory=None) -> dict:
    """activity_id -> Sport from each raw TCX, downloading missing files."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    session = None
    out = {}
    for aid in sorted(activity_ids):
        tcx = raw_dir / f"{aid}.tcx"
        if not tcx.exists():
            if session is None:
                if session_factory is None:
                    from fetch_activities import get_authenticated_session as session_factory
                session = session_factory()
            export_tcx.download_tcx_payload(session, aid, tcx)
        out[aid] = export_tcx.read_sport_from_file(tcx)
    return out


def _counts(client, table):
    sql = f"""
    SELECT COUNT(*) AS rows_, COUNT(DISTINCT point_id) AS points
    FROM `{table}`
    """
    r = list(client.query(sql).result())[0]
    return r["rows_"], r["points"]


def main(apply: bool):
    client = bigquery.Client(project=bq_loader.PROJECT_ID)
    table = bq_loader.table_ref()

    ids = [r["activity_id"] for r in client.query(f"SELECT DISTINCT activity_id FROM `{table}`").result()]
    sports = sports_for(ids)
    rows, points = _counts(client, table)

    print(f"{len(ids)} activities, {rows} rows, {rows - points} repeated rows to drop.")
    for sport, n in Counter(s or "(none)" for s in sports.values()).most_common():
        print(f"  {sport}: {n}")

    if not apply:
        print("Dry run. Run with --apply to rebuild the table.")
        return

    client.query(f"ALTER TABLE `{table}` ADD COLUMN IF NOT EXISTS sport STRING").result()
    known = {aid: s for aid, s in sports.items() if s}
    cfg = bigquery.QueryJobConfig(query_parameters=[
        bigquery.ArrayQueryParameter("ids", "STRING", list(known)),
        bigquery.ArrayQueryParameter("sports", "STRING", list(known.values())),
    ])
    client.query(rebuild_sql(table), job_config=cfg).result()
    rows, points = _counts(client, table)
    print(f"Done. {rows} rows, {rows - points} repeated.")


if __name__ == "__main__":
    main(apply="--apply" in sys.argv[1:])
