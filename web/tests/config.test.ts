import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

// web/SPEC.md "Configuration and secrets": no absolute API URL or env reads in web/src.
const SRC = join(__dirname, '..', 'src');

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const p = join(dir, name);
    return statSync(p).isDirectory() ? files(p) : /\.(ts|tsx)$/.test(name) ? [p] : [];
  });
}

describe('web/src configuration', () => {
  const sources = files(SRC).map((p) => ({ p, text: readFileSync(p, 'utf8') }));

  it('finds source files', () => {
    expect(sources.length).toBeGreaterThan(0);
  });

  it.each(['localhost:8000', '127.0.0.1', 'http://localhost'])('contains no absolute API address %s', (needle) => {
    expect(sources.filter((s) => s.text.includes(needle)).map((s) => s.p)).toEqual([]);
  });

  it('reads no environment variables', () => {
    expect(sources.filter((s) => /import\.meta\.env|process\.env/.test(s.text)).map((s) => s.p)).toEqual([]);
  });
});
