import { useEffect, useState } from 'react';

export type DailyKm = { day: string; km: number };

export type PersonalBest = {
  label: string;
  km: number;
  seconds: number | null;
  date: string | null;
  activity_id: string | null;
};

export type Overview = {
  source: string;
  as_of: string;
  daily: DailyKm[];
  personal_bests: PersonalBest[];
};

export type Activity = {
  id: string;
  type: string;
  start: string;
  km: number;
  seconds: number;
  avg_hr: number | null;
};

export type TrackPoint = {
  lat: number;
  lng: number;
  ele: number | null;
  hr: number | null;
  t: string;
};

export type Track = { activity_id: string; points: TrackPoint[] };

export type SyncStatus = {
  state: 'idle' | 'running' | 'done' | 'error' | 'unavailable';
  started_at?: string;
  finished_at?: string | null;
  /** Activities listed by Google Health, and how many of those aren't in BigQuery yet. */
  found?: number | null;
  new?: number | null;
  processed?: number;
  loaded?: { id: string; start: string; points: number }[];
  skipped?: { id: string; reason: string }[];
  failed?: { id: string; error: string }[];
  error?: string | null;
  error_code?: 'not_connected' | 'failed' | null;
};

export async function getJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, init);
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (body?.detail) detail = String(body.detail);
    } catch {
      // not JSON
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export type Loadable<T> = { data?: T; error?: string; loading: boolean };

/** Fetches a JSON endpoint; pass null to skip. */
export function useApi<T>(path: string | null): Loadable<T> {
  const [state, setState] = useState<Loadable<T>>({ loading: path !== null });
  useEffect(() => {
    if (path === null) return;
    let cancelled = false;
    setState({ loading: true });
    getJson<T>(path)
      .then((data) => !cancelled && setState({ data, loading: false }))
      .catch((e: Error) => !cancelled && setState({ error: e.message, loading: false }));
    return () => {
      cancelled = true;
    };
  }, [path]);
  return state;
}
