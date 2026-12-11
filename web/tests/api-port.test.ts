import { afterEach, describe, expect, it, vi } from 'vitest';

// The Vite proxy sends /api to the API's port: API_PORT, or 8001 so Google sign-in keeps 8000.
async function proxyTarget(env?: string) {
  if (env === undefined) delete process.env.API_PORT;
  else process.env.API_PORT = env;
  vi.resetModules();
  const config = (await import('../vite.config')).default as { server: { proxy: Record<string, string> } };
  return config.server.proxy['/api'];
}

describe('vite proxy port', () => {
  const saved = process.env.API_PORT;
  afterEach(() => {
    if (saved === undefined) delete process.env.API_PORT;
    else process.env.API_PORT = saved;
  });

  it('defaults to 8001', async () => {
    expect(await proxyTarget()).toBe('http://localhost:8001');
  });

  it('follows API_PORT', async () => {
    expect(await proxyTarget('9123')).toBe('http://localhost:9123');
  });

  it('does not use 8000, which Google sign-in listens on', async () => {
    expect(await proxyTarget()).not.toContain(':8000');
  });
});
