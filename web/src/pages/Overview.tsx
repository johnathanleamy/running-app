import { useMemo, useState } from 'react';
import { useApi, type Overview } from '../api';
import {
  DAY_NAMES, MONTH_LONG, MONTH_SHORT, addDays, dayKey, duration, longDate, pace, parseDay, shortDate,
} from '../format';

type Range = 'week' | 'month';

export default function OverviewPage() {
  const { data, error, loading } = useApi<Overview>('/api/overview');
  if (loading) return <div className="card muted">Loading overview…</div>;
  if (error || !data) return <div className="card error" role="alert">Couldn't load the overview: {error}</div>;
  return <OverviewBody data={data} />;
}

function OverviewBody({ data }: { data: Overview }) {
  const asOf = parseDay(data.as_of);
  const km = useMemo(() => new Map(data.daily.map((d) => [d.day, d.km])), [data.daily]);
  const kmOn = (d: Date) => km.get(dayKey(d)) ?? 0;

  /** `count` consecutive days ending `offset` days before as_of, oldest first. */
  const days = (offset: number, count: number) =>
    Array.from({ length: count }, (_, k) => addDays(asOf, -(offset + count - 1 - k)));
  const sum = (ds: Date[]) => ds.reduce((t, d) => t + kmOn(d), 0);
  const runs = (ds: Date[]) => ds.filter((d) => kmOn(d) > 0).length;

  const week = days(0, 7);
  const month = days(0, 30);
  const longestDay = month.reduce<Date | null>((best, d) => (kmOn(d) > (best ? kmOn(best) : 0) ? d : best), null);

  return (
    <>
      <div className="athlete">
        <div className="avatar" aria-hidden="true">A1</div>
        <div>
          <h2>Athlete overview</h2>
          <div className="muted">athlete_1 · data through {longDate(asOf)}</div>
        </div>
      </div>

      <section className="kpis" aria-label="Running totals">
        <Kpi label="Past 7 days" value={`${sum(week).toFixed(1)} km`} note={`${delta(sum(week), sum(days(7, 7)))} vs previous 7 days`} />
        <Kpi label="Past 30 days" value={`${sum(month).toFixed(1)} km`} note={`${delta(sum(month), sum(days(30, 30)))} vs previous 30 days`} />
        <Kpi label="Runs, past 30 days" value={String(runs(month))} note={`${runs(week)} in the past 7 days`} />
        <Kpi
          label="Longest run, past 30 days"
          value={longestDay ? `${kmOn(longestDay).toFixed(1)} km` : '—'}
          note={longestDay ? longDate(longestDay) : 'No runs yet'}
        />
      </section>

      <div className="row">
        <DistanceChart week={week} month={month} kmOn={kmOn} asOf={asOf} />
        <PersonalBests data={data} asOf={asOf} />
      </div>

      <RunCalendar asOf={asOf} kmOn={kmOn} firstDay={data.daily[0]?.day ?? data.as_of} />
    </>
  );
}

function delta(a: number, b: number) {
  if (!b) return a ? '↑ new' : 'No change';
  const p = Math.round(((a - b) / b) * 100);
  return `${p >= 0 ? '↑' : '↓'} ${Math.abs(p)}%`;
}

function Kpi({ label, value, note }: { label: string; value: string; note: string }) {
  return (
    <div className="card kpi">
      <div className="muted">{label}</div>
      <div className="value num">{value}</div>
      <div className="note">{note}</div>
    </div>
  );
}

type KmOn = (d: Date) => number;

function DistanceChart({ week, month, kmOn, asOf }: { week: Date[]; month: Date[]; kmOn: KmOn; asOf: Date }) {
  const [range, setRange] = useState<Range>('week');
  const isWeek = range === 'week';
  const ds = isWeek ? week : month;
  const total = ds.reduce((t, d) => t + kmOn(d), 0);
  const max = Math.max(...ds.map(kmOn), 1);
  const gap = isWeek ? '16px' : '4px';

  return (
    <section className="card" style={{ flex: '999 1 560px', minWidth: 0 }} aria-label="Distance">
      <div className="card-head">
        <div>
          <h3>Kilometres run</h3>
          <div className="muted">Past {ds.length} days, {shortDate(ds[0])} – {shortDate(asOf)}</div>
        </div>
        <div className="seg" role="group" aria-label="Range">
          {(['week', 'month'] as Range[]).map((r) => (
            <button key={r} type="button" aria-pressed={range === r} onClick={() => setRange(r)}>
              {r === 'week' ? 'Week' : 'Month'}
            </button>
          ))}
        </div>
      </div>
      <div className="total num">{total.toFixed(1)} <span>km</span></div>
      <div className="bars" style={{ gap }} role="img" aria-label={`Daily kilometres, past ${ds.length} days, total ${total.toFixed(1)} km`}>
        {ds.map((d) => {
          const v = kmOn(d);
          return (
            <div key={dayKey(d)} className="bar" title={`${DAY_NAMES[d.getUTCDay()]} ${shortDate(d)}: ${v ? `${v.toFixed(2)} km` : 'rest day'}`}>
              <div className="lbl">{v && (isWeek || v === max) ? v.toFixed(1) : ''}</div>
              <div className="fill" style={{ height: v ? Math.max(4, (v / max) * 180) : 2, background: v ? '#2563EB' : '#E5E7EB' }} />
            </div>
          );
        })}
      </div>
      <div className="axis" style={{ gap }}>
        {ds.map((d, k) => (
          <div key={dayKey(d)}>
            {isWeek ? DAY_NAMES[d.getUTCDay()] : k % 7 === 0 || k === ds.length - 1 ? shortDate(d) : ''}
          </div>
        ))}
      </div>
    </section>
  );
}

function PersonalBests({ data, asOf }: { data: Overview; asOf: Date }) {
  const recentCutoff = addDays(asOf, -29);
  return (
    <section className="card" style={{ flex: '1 1 340px', minWidth: 0 }} aria-label="Personal bests">
      <h3 style={{ marginBottom: 8 }}>Personal bests</h3>
      {data.personal_bests.map((p) => {
        const date = p.date ? parseDay(p.date.slice(0, 10)) : null;
        return (
          <div className="pb" key={p.label}>
            <div className="d">{p.label}</div>
            <div style={{ flex: '1 1 auto', minWidth: 0 }}>
              <div className="t num" style={{ color: p.seconds ? '#111827' : '#4B5563' }}>
                {p.seconds ? duration(p.seconds) : 'Not run yet'}
              </div>
              <div className="muted" style={{ fontSize: 12 }}>
                {p.seconds && date ? `${pace(p.seconds, p.km)} · ${longDate(date)}` : 'Your first one sets the PB'}
              </div>
            </div>
            {date && date >= recentCutoff && <span className="badge">New</span>}
          </div>
        );
      })}
      <p className="muted" style={{ fontSize: 12, margin: '12px 0 0' }}>
        Estimated from each activity's average pace.
      </p>
    </section>
  );
}

function RunCalendar({ asOf, kmOn, firstDay }: { asOf: Date; kmOn: KmOn; firstDay: string }) {
  const monthIndex = (d: Date) => d.getUTCFullYear() * 12 + d.getUTCMonth();
  const first = monthIndex(parseDay(firstDay));
  const last = monthIndex(asOf);
  const [shown, setShown] = useState(last);

  const y = Math.floor(shown / 12);
  const m = shown % 12;
  const start = new Date(Date.UTC(y, m, 1));
  const lead = (start.getUTCDay() + 6) % 7;
  const dim = new Date(Date.UTC(y, m + 1, 0)).getUTCDate();
  const cells = Array.from({ length: dim }, (_, i) => addDays(start, i));
  const monthKm = cells.reduce((t, d) => t + kmOn(d), 0);
  const monthRuns = cells.filter((d) => kmOn(d) > 0).length;

  return (
    <section className="card" aria-label="Run calendar">
      <div className="card-head">
        <div>
          <h3>Run calendar</h3>
          <div className="muted">{monthRuns} runs · {monthKm.toFixed(1)} km in {MONTH_LONG[m]}</div>
        </div>
        <div className="calnav">
          <button className="btn" type="button" aria-label="Previous month" disabled={shown <= first} onClick={() => setShown(shown - 1)}>
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#111827" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><polyline points="15 6 9 12 15 18" /></svg>
          </button>
          <div className="title">{MONTH_LONG[m]} {y}</div>
          <button className="btn" type="button" aria-label="Next month" disabled={shown >= last} onClick={() => setShown(shown + 1)}>
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#111827" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><polyline points="9 6 15 12 9 18" /></svg>
          </button>
        </div>
      </div>
      <div className="cal">
        {['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map((h) => <div key={h} className="head">{h}</div>)}
        {Array.from({ length: lead }, (_, i) => <div key={`b${i}`} className="cell blank" />)}
        {cells.map((d) => {
          const v = kmOn(d);
          const future = d > asOf;
          const cls = ['cell', v ? (v >= 10 ? 'long' : 'run') : '', future ? 'future' : '', d.getTime() === asOf.getTime() ? 'today' : ''].join(' ');
          const tip = `${DAY_NAMES[d.getUTCDay()]} ${d.getUTCDate()} ${MONTH_SHORT[m]}: ${v ? `${v.toFixed(2)} km` : future ? 'upcoming' : 'rest day'}`;
          return (
            <div key={dayKey(d)} className={cls} title={tip}>
              <span className="n">{d.getUTCDate()}</span>
              <span className="km num">{v ? v.toFixed(1) : ''}</span>
            </div>
          );
        })}
      </div>
      <div className="legend">
        <span><i style={{ background: '#BFDBFE' }} />Under 10 km</span>
        <span><i style={{ background: '#2563EB' }} />10 km or more</span>
        <span><i style={{ boxShadow: 'inset 0 0 0 2px #111827' }} />Today</span>
      </div>
    </section>
  );
}
