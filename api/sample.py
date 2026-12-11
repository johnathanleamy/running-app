"""Made-up data with the same shape as the BigQuery source, so the app runs without GCP."""
import datetime as dt
import math

AS_OF = dt.date(2026, 12, 4)

# km run per day in 2026, keyed by month
_RUNS = {
    10: {1: 6.0, 3: 8.1, 5: 5.2, 7: 12.4, 9: 6.5, 11: 5.0, 13: 7.8, 15: 6.1, 18: 15.2, 20: 8.0, 22: 5.5, 24: 9.3, 26: 6.2, 28: 13.0, 30: 7.4},
    11: {2: 6.2, 4: 8.0, 6: 5.5, 8: 16.1, 10: 6.4, 12: 8.3, 14: 5.0, 15: 21.1, 17: 7.2, 19: 8.8, 21: 5.3, 22: 14.0, 25: 10.0, 29: 5.01},
    12: {3: 8.42},
}

# Seconds per km for each sample run, so durations and PBs are consistent.
_PACE = {5.0: 248.2, 10.0: 316.1, 21.1: 279.3}


def _activities():
    out = []
    for month, days in _RUNS.items():
        for day, km in days.items():
            start = dt.datetime(2026, month, day, 7, 10, tzinfo=dt.timezone.utc)
            pace = _PACE.get(km, 300 + (day % 5) * 6)
            out.append({
                "id": f"48{month:02d}{day:02d}0000",
                "type": "Run",
                "start": start.isoformat(),
                "km": km,
                "seconds": round(km * pace),
                "avg_hr": 140 + (day % 7) * 3,
            })
    return sorted(out, key=lambda a: a["start"], reverse=True)


def activities():
    return _activities()


def track(activity_id: str):
    acts = {a["id"]: a for a in _activities()}
    a = acts.get(activity_id)
    if a is None:
        return None
    seed = int(activity_id[-6:-4]) / 7
    start = dt.datetime.fromisoformat(a["start"])
    n = 400
    points = []
    for t in range(n + 1):
        ang = t / n * 2 * math.pi
        points.append({
            "lat": 51.5 + 0.012 * math.sin(ang) + 0.002 * math.cos(2 * ang + seed),
            "lng": -0.12 + 0.02 * math.cos(ang) + 0.004 * math.sin(3 * ang + seed),
            "ele": 40 + 9 * math.sin(t / 40 + seed) + 3 * math.sin(t / 9),
            "hr": round(a["avg_hr"] + 12 * math.sin(t / 50 + seed) + 4 * math.sin(t / 7)),
            "t": (start + dt.timedelta(seconds=a["seconds"] * t / n)).isoformat(),
        })
    return points
