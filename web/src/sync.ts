import { useEffect, useRef, useState } from 'react';
import { getJson, type SyncStatus } from './api';

const POLL_MS = 2000;

/**
 * Starts a sync and polls /api/sync until it finishes. Calls onFinished once per sync that ends,
 * including one already running when the page loaded.
 */
export function useSync(enabled: boolean, onFinished: (s: SyncStatus) => void) {
  const [status, setStatus] = useState<SyncStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const finished = useRef(onFinished);
  finished.current = onFinished;

  // Pick up a sync that was already running, e.g. after a reload.
  useEffect(() => {
    if (!enabled) return;
    getJson<SyncStatus>('/api/sync')
      .then((s) => s.state === 'running' && setStatus(s))
      .catch(() => {});
  }, [enabled]);

  const running = status?.state === 'running';
  useEffect(() => {
    if (!running) return;
    let cancelled = false;
    const id = window.setInterval(() => {
      getJson<SyncStatus>('/api/sync')
        .then((s) => {
          if (cancelled) return;
          setStatus(s);
          if (s.state !== 'running') finished.current(s);
        })
        .catch((e: Error) => !cancelled && setError(`Lost track of the sync: ${e.message}`));
    }, POLL_MS);
    return () => {
      cancelled = true;
      window.clearInterval(id);
    };
  }, [running]);

  const start = async () => {
    setError(null);
    try {
      setStatus(await getJson<SyncStatus>('/api/sync', { method: 'POST' }));
    } catch (e) {
      // A 409 can mean a sync is already running (another tab): follow that one instead.
      const current = await getJson<SyncStatus>('/api/sync').catch(() => null);
      if (current?.state === 'running') setStatus(current);
      else setError((e as Error).message);
    }
  };

  const dismiss = () => {
    setStatus(null);
    setError(null);
  };

  return { status, error, running, start, dismiss };
}

/** One-line summary of a sync for the banner. */
export function syncMessage(s: SyncStatus): string {
  if (s.state === 'running') {
    if (s.new == null) return 'Checking Google Health for new activities…';
    if (s.new === 0) return 'No new activities. Finishing…';
    return `Syncing ${Math.min((s.processed ?? 0) + 1, s.new)} of ${s.new} new ${plural(s.new, 'activity', 'activities')}…`;
  }
  if (s.state === 'error') {
    if (s.error_code === 'not_connected') {
      return `Not signed in to Google Health. Run python fetch_activities.py in ingestion/pipeline once to sign in, then sync again. (${s.error})`;
    }
    return `Sync failed: ${s.error}`;
  }
  if (s.state === 'done') {
    const loaded = s.loaded?.length ?? 0;
    const skipped = s.skipped?.length ?? 0;
    const failed = s.failed?.length ?? 0;
    if (!loaded && !skipped && !failed) return 'Already up to date.';
    const parts: string[] = [];
    if (loaded) parts.push(`Synced ${loaded} new ${plural(loaded, 'activity', 'activities')}.`);
    if (skipped) parts.push(`${skipped} skipped without GPS.`);
    if (failed) parts.push(`${failed} failed: ${s.failed!.map((f) => `${f.id} (${f.error})`).join('; ')}.`);
    return parts.join(' ');
  }
  return '';
}

const plural = (n: number, one: string, many: string) => (n === 1 ? one : many);
