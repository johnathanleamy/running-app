import { describe, expect, it } from 'vitest';
import type { SyncStatus } from '../src/api';
import { syncMessage } from '../src/sync';

// web/SPEC.md "Sync": the banner text from syncMessage. The useSync hook needs a DOM
// (jsdom + Testing Library), which isn't installed, so it isn't tested here.

const done = (over: Partial<SyncStatus> = {}): SyncStatus => ({
  state: 'done',
  started_at: '2026-12-04T10:00:00+00:00',
  finished_at: '2026-12-04T10:00:05+00:00',
  found: 5,
  new: 0,
  processed: 0,
  loaded: [],
  skipped: [],
  failed: [],
  error: null,
  error_code: null,
  ...over,
});

const loaded = (n: number) =>
  Array.from({ length: n }, (_, i) => ({ id: `L${i}`, start: '2026-12-03T07:00:00Z', points: 100 }));
const skipped = (n: number) => Array.from({ length: n }, (_, i) => ({ id: `S${i}`, reason: 'no GPS' }));

describe('syncMessage while running', () => {
  it('says it is checking until new is known', () => {
    expect(syncMessage({ state: 'running', new: null, processed: 0 })).toBe('Checking Google Health for new activities…');
    expect(syncMessage({ state: 'running' })).toBe('Checking Google Health for new activities…');
  });

  it('shows "Syncing k of n new activities…" once new is known', () => {
    const msg = syncMessage({ state: 'running', found: 10, new: 3, processed: 1 });
    expect(msg).toMatch(/^Syncing (\d+) of 3 new activities…$/);
    const k = Number(msg.match(/^Syncing (\d+)/)![1]);
    expect(k).toBeGreaterThanOrEqual(1);
    expect(k).toBeLessThanOrEqual(3);
  });

  it('never counts past n', () => {
    for (let processed = 0; processed <= 4; processed++) {
      const msg = syncMessage({ state: 'running', new: 4, processed });
      const [, k, n] = msg.match(/^Syncing (\d+) of (\d+) new activities…$/)!;
      expect(Number(k)).toBeLessThanOrEqual(Number(n));
      expect(Number(k)).toBeGreaterThanOrEqual(1);
    }
  });

  it('progress does not go backwards as processed grows', () => {
    const ks = [0, 1, 2, 3].map((processed) =>
      Number(syncMessage({ state: 'running', new: 4, processed }).match(/^Syncing (\d+)/)![1]),
    );
    expect([...ks].sort((a, b) => a - b)).toEqual(ks);
  });
});

describe('syncMessage when done', () => {
  it('nothing loaded, skipped or failed is "Already up to date."', () => {
    expect(syncMessage(done())).toBe('Already up to date.');
    expect(syncMessage(done({ loaded: undefined, skipped: undefined, failed: undefined }))).toBe('Already up to date.');
  });

  it('reports how many were synced, singular and plural', () => {
    const one = syncMessage(done({ new: 1, processed: 1, loaded: loaded(1) }));
    expect(one).toMatch(/\b1\b/);
    expect(one).toMatch(/\bactivity\b/);
    expect(one).not.toMatch(/activities/);
    expect(one).not.toBe('Already up to date.');

    const three = syncMessage(done({ new: 3, processed: 3, loaded: loaded(3) }));
    expect(three).toMatch(/\b3\b/);
    expect(three).toMatch(/activities/);
  });

  it('reports how many were skipped without GPS', () => {
    const msg = syncMessage(done({ new: 2, processed: 2, skipped: skipped(2) }));
    expect(msg).toMatch(/\b2\b/);
    expect(msg).toMatch(/GPS/);
    expect(msg).not.toBe('Already up to date.');
  });

  it('lists each failure with its ID and error', () => {
    const msg = syncMessage(
      done({
        new: 2,
        processed: 2,
        failed: [
          { id: 'act-777', error: '403 Forbidden' },
          { id: 'act-888', error: 'schema mismatch' },
        ],
      }),
    );
    for (const s of ['act-777', '403 Forbidden', 'act-888', 'schema mismatch']) expect(msg).toContain(s);
    expect(msg).toMatch(/\b2\b/);
  });

  it('combines synced, skipped and failed counts', () => {
    const msg = syncMessage(
      done({
        new: 6,
        processed: 6,
        loaded: loaded(3),
        skipped: skipped(2),
        failed: [{ id: 'bad-1', error: 'boom' }],
      }),
    );
    expect(msg).toMatch(/\b3\b/);
    expect(msg).toMatch(/\b2\b/);
    expect(msg).toContain('GPS');
    expect(msg).toContain('bad-1');
    expect(msg).toContain('boom');
  });
});

describe('syncMessage on error', () => {
  it('not_connected explains signing in with fetch_activities.py in ingestion/pipeline', () => {
    const msg = syncMessage({ state: 'error', error: 'no usable token', error_code: 'not_connected' });
    expect(msg).toContain('python fetch_activities.py');
    expect(msg).toContain('ingestion/pipeline');
    expect(msg).not.toMatch(/^Sync failed:/);
  });

  it('other errors are "Sync failed: <error>"', () => {
    expect(syncMessage({ state: 'error', error: 'HTTP 500 from Google Health', error_code: 'failed' })).toBe(
      'Sync failed: HTTP 500 from Google Health',
    );
  });
});
