export type Page = 'overview' | 'activities';

type Props = {
  page: Page;
  onNavigate: (p: Page) => void;
  source?: string;
  onSync: () => void;
  syncing: boolean;
  /** Set when Sync can't run; shown as the button's tooltip. */
  syncDisabledReason?: string;
};

export default function Header({ page, onNavigate, source, onSync, syncing, syncDisabledReason }: Props) {
  const tab = (p: Page, label: string) => (
    <a
      href={`#${p}`}
      aria-current={page === p ? 'page' : undefined}
      onClick={(e) => {
        e.preventDefault();
        onNavigate(p);
      }}
    >
      {label}
    </a>
  );

  return (
    <header className="topbar">
      <div className="brand">
        <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="#2563EB" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <polyline points="3 12 7 12 10 5 14 19 17 12 21 12" />
        </svg>
        <h1>Telemetry Pipeline</h1>
        {source && <span className="pill">{source === 'bigquery' ? 'BigQuery' : 'sample data'}</span>}
      </div>
      <nav className="tabs" aria-label="Pages">
        {tab('overview', 'Overview')}
        {tab('activities', 'Activities')}
      </nav>
      <div className="actions">
        <button className="btn" type="button" title="Not wired up yet">Reconnect Google Health</button>
        <button
          className="btn primary"
          type="button"
          onClick={onSync}
          disabled={syncing || !!syncDisabledReason}
          title={syncDisabledReason ?? 'Pull new activities from Google Health into BigQuery'}
        >
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M21 12a9 9 0 1 1-2.6-6.4" />
            <polyline points="21 3 21 9 15 9" />
          </svg>
          {syncing ? 'Syncing…' : 'Sync activities'}
        </button>
      </div>
    </header>
  );
}
