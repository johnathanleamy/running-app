import { afterAll, describe, expect, it } from 'vitest';
import { activityTime, addDays, dayKey, duration, longDate, pace, parseDay, shortDate } from '../src/format';

// Date helpers must not depend on the machine's timezone, so run them under several zones.
const ZONES = ['UTC', 'America/Los_Angeles', 'Pacific/Kiritimati', 'Asia/Kolkata', 'Europe/London'];
const ORIGINAL_TZ = process.env.TZ;
afterAll(() => {
  if (ORIGINAL_TZ === undefined) delete process.env.TZ;
  else process.env.TZ = ORIGINAL_TZ;
});

describe.each(ZONES)('calendar day helpers with TZ=%s', (tz) => {
  const withTz = (fn: () => void) => () => {
    process.env.TZ = tz;
    fn();
  };

  it('parseDay is midnight UTC on that date', withTz(() => {
    expect(parseDay('2026-12-04').toISOString()).toBe('2026-12-04T00:00:00.000Z');
    expect(parseDay('2024-02-29').getTime()).toBe(Date.UTC(2024, 1, 29));
  }));

  it('dayKey(parseDay(k)) round-trips', withTz(() => {
    for (const k of ['2026-12-04', '2026-01-01', '2026-12-31', '2024-02-29', '2026-03-29', '2026-10-25', '1999-12-31']) {
      expect(dayKey(parseDay(k))).toBe(k);
    }
  }));

  it('dayKey round-trips every day of a year', withTz(() => {
    let d = parseDay('2026-01-01');
    for (let i = 0; i < 365; i++) {
      expect(dayKey(parseDay(dayKey(d)))).toBe(dayKey(d));
      d = addDays(d, 1);
    }
    expect(dayKey(d)).toBe('2027-01-01');
  }));

  it('addDays moves by exactly n x 24 hours', withTz(() => {
    const d = parseDay('2026-12-04');
    expect(addDays(d, 1).getTime() - d.getTime()).toBe(86_400_000);
    expect(addDays(d, -3).getTime() - d.getTime()).toBe(-3 * 86_400_000);
    expect(addDays(d, 0).getTime()).toBe(d.getTime());
    // Across a DST change in many zones; UTC days are still exactly 24 h.
    expect(dayKey(addDays(parseDay('2026-03-28'), 2))).toBe('2026-03-30');
    expect(dayKey(addDays(parseDay('2026-10-24'), 2))).toBe('2026-10-26');
  }));

  it('addDays crosses month and year ends', withTz(() => {
    expect(dayKey(addDays(parseDay('2026-11-30'), 1))).toBe('2026-12-01');
    expect(dayKey(addDays(parseDay('2026-12-31'), 1))).toBe('2027-01-01');
    expect(dayKey(addDays(parseDay('2027-01-01'), -1))).toBe('2026-12-31');
    expect(dayKey(addDays(parseDay('2026-03-01'), -1))).toBe('2026-02-28');
    expect(dayKey(addDays(parseDay('2024-03-01'), -1))).toBe('2024-02-29');
    expect(dayKey(addDays(parseDay('2026-12-04'), -29))).toBe('2026-11-05');
  }));

  it('addDays does not mutate its input', withTz(() => {
    const d = parseDay('2026-12-04');
    addDays(d, 5);
    expect(dayKey(d)).toBe('2026-12-04');
  }));

  it('shortDate uses the UTC date', withTz(() => {
    expect(shortDate(parseDay('2026-12-04'))).toBe('4 Dec');
    expect(shortDate(parseDay('2026-01-31'))).toBe('31 Jan');
    // 23:30 UTC is the next day in many zones; UTC date must win.
    expect(shortDate(new Date('2026-12-04T23:30:00Z'))).toBe('4 Dec');
    expect(shortDate(new Date('2026-12-04T00:30:00Z'))).toBe('4 Dec');
  }));

  it('longDate uses the UTC date', withTz(() => {
    expect(longDate(parseDay('2026-12-04'))).toBe('Fri 4 Dec 2026');
    expect(longDate(parseDay('2026-12-03'))).toBe('Thu 3 Dec 2026');
    expect(longDate(parseDay('2027-01-01'))).toBe('Fri 1 Jan 2027');
    expect(longDate(new Date('2026-12-04T23:59:59Z'))).toBe('Fri 4 Dec 2026');
  }));
});

describe('duration', () => {
  it('formats m:ss under an hour', () => {
    expect(duration(0)).toBe('0:00');
    expect(duration(307)).toBe('5:07');
    expect(duration(59)).toBe('0:59');
    expect(duration(60)).toBe('1:00');
    expect(duration(3599)).toBe('59:59');
  });

  it('formats h:mm:ss from an hour up', () => {
    expect(duration(3600)).toBe('1:00:00');
    expect(duration(3723)).toBe('1:02:03');
    expect(duration(36000)).toBe('10:00:00');
  });

  it('rounds to whole seconds, carrying into minutes and hours', () => {
    expect(duration(306.6)).toBe('5:07');
    expect(duration(307.4)).toBe('5:07');
    expect(duration(59.6)).toBe('1:00');
    expect(duration(3599.5)).toBe('1:00:00');
    expect(duration(0.4)).toBe('0:00');
  });
});

describe('pace', () => {
  it('formats m:ss /km', () => {
    expect(pace(1500, 5)).toBe('5:00 /km');
    expect(pace(3161, 10)).toBe('5:16 /km');
    expect(pace(248.2 * 5, 5)).toBe('4:08 /km');
    expect(pace(65, 1)).toBe('1:05 /km');
  });

  it('rounds seconds to the nearest whole second', () => {
    expect(pace(304.4, 1)).toBe('5:04 /km');
    expect(pace(304.6, 1)).toBe('5:05 /km');
  });

  it('carries a value that rounds to 60 into the minute', () => {
    expect(pace(299.6, 1)).toBe('5:00 /km');
    expect(pace(299.5, 1)).toBe('5:00 /km');
    expect(pace(59.7, 1)).toBe('1:00 /km');
    expect(pace(2998, 10)).toBe('5:00 /km');
    for (let s = 0; s < 1200; s += 0.1) {
      expect(pace(s, 1)).not.toMatch(/:60 /);
    }
  });

  it('gives an em dash for 0 km', () => {
    expect(pace(1500, 0)).toBe('—');
    expect(pace(0, 0)).toBe('—');
  });
});

describe('activityTime', () => {
  it('has the shape "Thu 3 Dec, 07:12" (local time, so shape only)', () => {
    for (const tz of ZONES) {
      process.env.TZ = tz;
      expect(activityTime('2026-12-03T07:12:00Z')).toMatch(/^[A-Z][a-z]{2} \d{1,2} [A-Z][a-z]{2}, \d{2}:\d{2}$/);
    }
  });
});
