import { useEffect, useState } from 'react';
import { useApi, type Activity, type Track, type TrackPoint } from '../api';
import { activityTime, duration, pace } from '../format';

export default function ActivitiesPage() {
  const list = useApi<Activity[]>('/api/activities');
  const [selected, setSelected] = useState<string | null>(null);

  useEffect(() => {
    if (!selected && list.data?.length) setSelected(list.data[0].id);
  }, [list.data, selected]);

  if (list.loading) return <div className="card muted">Loading activities…</div>;
  if (list.error || !list.data) return <div className="card error" role="alert">Couldn't load activities: {list.error}</div>;
  if (!list.data.length) return <div className="card muted">No activities yet.</div>;

  const activity = list.data.find((a) => a.id === selected) ?? list.data[0];

  return (
    <div className="row" style={{ alignItems: 'flex-start' }}>
      <section className="card list" aria-label="Activities">
        <div className="card-head">
          <h3>Recent activities</h3>
          <span className="muted" style={{ fontSize: 12 }}>{list.data.length} shown</span>
        </div>
        {list.data.map((a) => (
          <button key={a.id} type="button" className="act" aria-pressed={a.id === activity.id} onClick={() => setSelected(a.id)}>
            <div className="main">
              <div className="t">{a.type} · {a.km ? `${a.km.toFixed(2)} km` : 'No GPS'}</div>
              <div className="s">{activityTime(a.start)}</div>
            </div>
            <span className="num" style={{ fontSize: 13, color: '#374151', whiteSpace: 'nowrap' }}>{duration(a.seconds)}</span>
          </button>
        ))}
      </section>
      <ActivityDetail activity={activity} />
    </div>
  );
}

function ActivityDetail({ activity: a }: { activity: Activity }) {
  const track = useApi<Track>(`/api/activities/${encodeURIComponent(a.id)}/track`);
  const points = track.data?.points ?? [];

  const stats: [string, string][] = [
    ['Distance', a.km ? `${a.km.toFixed(2)} km` : '—'],
    ['Duration', duration(a.seconds)],
    ['Avg heart rate', a.avg_hr ? `${a.avg_hr} bpm` : '—'],
    ['Avg pace', a.km ? pace(a.seconds, a.km) : '—'],
  ];

  return (
    <section className="detail" aria-label="Activity detail">
      <div className="card">
        <h2>{a.type} · {activityTime(a.start)}</h2>
        <div className="stats">
          {stats.map(([l, v]) => (
            <div className="stat" key={l}>
              <div className="muted" style={{ fontSize: 12 }}>{l}</div>
              <div className="v num">{v}</div>
            </div>
          ))}
        </div>
      </div>
      <div className="row" style={{ gap: 16 }}>
        <div className="card" style={{ flex: '1 1 300px', padding: '16px 20px' }}>
          <h3 style={{ fontSize: 14 }}>Route</h3>
          {track.loading ? (
            <div className="empty">Loading route…</div>
          ) : track.error ? (
            <div className="empty">Couldn't load the route: {track.error}</div>
          ) : points.length > 1 ? (
            <Route points={points} />
          ) : (
            <div className="empty">No route recorded for this activity.</div>
          )}
        </div>
        <div className="col">
          <Spark title="Heart rate" unit="bpm" color="#C2410C" values={points.map((p) => p.hr)} />
          <Spark title="Elevation" unit="m" color="#2563EB" values={points.map((p) => p.ele)} />
        </div>
      </div>
    </section>
  );
}

const W = 340;
const H = 240;
const PAD = 16;

function Route({ points }: { points: TrackPoint[] }) {
  // Flat projection: fine at the scale of one run.
  const midLat = (points.reduce((t, p) => t + p.lat, 0) / points.length) * (Math.PI / 180);
  const xs = points.map((p) => p.lng * Math.cos(midLat));
  const ys = points.map((p) => -p.lat);
  const [minX, maxX, minY, maxY] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  const scale = Math.min((W - 2 * PAD) / (maxX - minX || 1), (H - 2 * PAD) / (maxY - minY || 1));
  const offX = (W - (maxX - minX) * scale) / 2;
  const offY = (H - (maxY - minY) * scale) / 2;
  const xy = xs.map((x, i) => [offX + (x - minX) * scale, offY + (ys[i] - minY) * scale]);

  return (
    <svg className="route" viewBox={`0 0 ${W} ${H}`} role="img" aria-label="GPS route trace">
      <polyline
        points={xy.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(' ')}
        fill="none" stroke="#2563EB" strokeWidth="2.5" strokeLinejoin="round" strokeLinecap="round"
      />
      <circle cx={xy[0][0]} cy={xy[0][1]} r="6" fill="#15803D" stroke="#fff" strokeWidth="2" />
    </svg>
  );
}

function Spark({ title, unit, color, values }: { title: string; unit: string; color: string; values: (number | null)[] }) {
  const present = values.filter((v): v is number => v !== null);
  if (present.length < 2) return null;
  const lo = Math.min(...present);
  const hi = Math.max(...present);
  const step = 600 / (values.length - 1);
  // Gaps (null readings) break the line into separate segments.
  const segments: string[] = [];
  let cur: string[] = [];
  values.forEach((v, i) => {
    if (v === null) {
      if (cur.length > 1) segments.push(cur.join(' '));
      cur = [];
    } else {
      cur.push(`${(i * step).toFixed(1)},${(100 - ((v - lo) / (hi - lo || 1)) * 90).toFixed(1)}`);
    }
  });
  if (cur.length > 1) segments.push(cur.join(' '));

  return (
    <div className="card" style={{ padding: '16px 20px' }}>
      <div className="card-head">
        <h3 style={{ fontSize: 14 }}>{title}</h3>
        <span className="muted" style={{ fontSize: 12 }}>{Math.round(lo)}–{Math.round(hi)} {unit}</span>
      </div>
      <svg className="spark" viewBox="0 0 600 110" preserveAspectRatio="none" role="img" aria-label={`${title} over time`}>
        <line x1="0" y1="108" x2="600" y2="108" stroke="#E5E7EB" />
        {segments.map((pts, i) => (
          <polyline key={i} points={pts} fill="none" stroke={color} strokeWidth="2" vectorEffect="non-scaling-stroke" strokeLinejoin="round" />
        ))}
      </svg>
    </div>
  );
}
