import { useEffect, useState } from 'react';
import Header, { type Page } from './components/Header';
import { useApi } from './api';
import { syncMessage, useSync } from './sync';
import OverviewPage from './pages/Overview';
import ActivitiesPage from './pages/Activities';

const fromHash = (): Page => (window.location.hash === '#activities' ? 'activities' : 'overview');

export default function App() {
  const [page, setPage] = useState<Page>(fromHash);
  // Bumped after a sync loads activities, so the pages remount and refetch.
  const [dataVersion, setDataVersion] = useState(0);
  const health = useApi<{ source: string }>('/api/health');
  const canSync = health.data?.source === 'bigquery';
  const sync = useSync(canSync, (s) => {
    if (s.loaded?.length) setDataVersion((v) => v + 1);
  });

  useEffect(() => {
    const onHash = () => setPage(fromHash());
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);

  const navigate = (p: Page) => {
    window.location.hash = p;
    setPage(p);
  };

  const failed = sync.error || sync.status?.state === 'error' || !!sync.status?.failed?.length;
  const message = sync.error ?? (sync.status ? syncMessage(sync.status) : '');

  return (
    <>
      <Header
        page={page}
        onNavigate={navigate}
        source={health.data?.source}
        onSync={sync.start}
        syncing={sync.running}
        syncDisabledReason={canSync ? undefined : 'Sync needs the API running with DATA_SOURCE=bigquery'}
      />
      <main>
        {health.error && (
          <div className="card error" role="alert">
            Can't reach the API ({health.error}). Is it running? Start both with <code>npm run dev</code>, with the same <code>API_PORT</code> for both if you set one.
          </div>
        )}
        {message && (
          <div className={`card banner${failed ? ' error' : ''}`} role={failed ? 'alert' : 'status'}>
            <span>{message}</span>
            {!sync.running && (
              <button type="button" className="btn" onClick={sync.dismiss}>Dismiss</button>
            )}
          </div>
        )}
        {page === 'overview' ? <OverviewPage key={dataVersion} /> : <ActivitiesPage key={dataVersion} />}
      </main>
    </>
  );
}
