/**
 * The wheel pages a deck one topic per gesture (Robert point 1a, Requirement 3, Task 3): `./wheelPaging`.
 *
 * Contract (task-3 brief, Interfaces):
 *   - `WHEEL_THRESHOLD = 2` and `WHEEL_COOLDOWN_MS = 350`, Tellr's own values (SlideStage imports them from here).
 *   - `createWheelPager(onPage, now = Date.now)` returns `(deltaY) => void`. A call pages `onPage(1)` for a positive
 *     `deltaY` and `onPage(-1)` for a negative one, except: `|deltaY| < WHEEL_THRESHOLD` is ignored, any call within
 *     `WHEEL_COOLDOWN_MS` of the last page is ignored, and a non-finite `deltaY` is ignored.
 *   - The cooldown runs from the last PAGE, not the last call: a trackpad burst that keeps firing does not hold the
 *     next gesture off forever.
 *
 * Every test drives the pager with its own fake clock through the injected `now`.
 *
 * SABOTAGE (for the reviewer):
 *   - threshold 40 (the old SlideStage bug)          -> "a mouse notch of 3 pages" RED.
 *   - no threshold                                   -> "1.9 does nothing" RED.
 *   - no cooldown                                    -> "ten calls of 40 in 300 ms" RED.
 *   - cooldown measured from the last call           -> "351 ms after the last page" RED.
 *   - `onPage(deltaY)` or `onPage(Math.sign(...))` on NaN -> the exact-argument and non-finite cases RED.
 *   - a module-level "last page" shared by pagers    -> "two pagers keep their own cooldown" RED.
 *   - an ignored call that starts the cooldown       -> "an ignored call does not start a cooldown" RED.
 */
import { describe, expect, it, vi } from 'vitest';
import { WHEEL_COOLDOWN_MS, WHEEL_THRESHOLD, createWheelPager } from './wheelPaging';

/** A pager on a fake clock that starts at `start` ms. */
function pagerAt(start = 10_000) {
  let clock = start;
  const onPage = vi.fn<(direction: 1 | -1) => void>();
  const wheel = createWheelPager(onPage, () => clock);
  return {
    onPage,
    wheel,
    at(ms: number) {
      clock = ms;
    },
    get now() {
      return clock;
    },
  };
}

describe("Tellr's wheel constants", () => {
  it('the threshold is 2 and the cooldown is 350 ms', () => {
    expect(WHEEL_THRESHOLD).toBe(2);
    expect(WHEEL_COOLDOWN_MS).toBe(350);
  });
});

describe('one page per gesture', () => {
  it('a deltaY of 1.9 (or -1.9) does nothing: sub-pixel noise', () => {
    const p = pagerAt();
    p.wheel(1.9);
    p.wheel(-1.9);
    expect(p.onPage).not.toHaveBeenCalled();
  });

  it('a deltaY of exactly the threshold pages: only a smaller one is ignored', () => {
    const p = pagerAt();
    p.wheel(2);
    expect(p.onPage.mock.calls).toEqual([[1]]);
  });

  it('a mouse notch of 3 pages one topic down, with the direction 1 and nothing else', () => {
    const p = pagerAt();
    p.wheel(3);
    expect(p.onPage.mock.calls).toEqual([[1]]);
  });

  it('a notch of -3 pages one topic up, with the direction -1', () => {
    const p = pagerAt();
    p.wheel(-3);
    expect(p.onPage.mock.calls).toEqual([[-1]]);
  });

  it('a large trackpad delta still pages exactly one step, never more', () => {
    const p = pagerAt();
    p.wheel(400);
    p.at(p.now + 400);
    p.wheel(-400);
    expect(p.onPage.mock.calls).toEqual([[1], [-1]]);
  });

  it('ten calls of 40 inside 300 ms page once; 349 ms after that page is still too soon; 351 ms pages again', () => {
    const p = pagerAt(10_000);
    for (let i = 0; i < 10; i += 1) {
      p.at(10_000 + i * 33); // 10000 .. 10297: one trackpad flick
      p.wheel(40);
    }
    expect(p.onPage.mock.calls).toEqual([[1]]);

    p.at(10_000 + 349);
    p.wheel(40);
    expect(p.onPage.mock.calls).toEqual([[1]]);

    // 351 ms after the last PAGE (only 54 ms after the last call): the cooldown runs from the page.
    p.at(10_000 + 351);
    p.wheel(40);
    expect(p.onPage.mock.calls).toEqual([[1], [1]]);
  });

  it('a reversed gesture inside the cooldown is ignored too', () => {
    const p = pagerAt(10_000);
    p.wheel(40);
    p.at(10_100);
    p.wheel(-40);
    expect(p.onPage.mock.calls).toEqual([[1]]);
    p.at(10_000 + WHEEL_COOLDOWN_MS + 1);
    p.wheel(-40);
    expect(p.onPage.mock.calls).toEqual([[1], [-1]]);
  });

  it('an ignored call does not start a cooldown', () => {
    const p = pagerAt(10_000);
    p.wheel(1); // below the threshold
    p.at(10_010);
    p.wheel(Number.NaN);
    p.at(10_020);
    p.wheel(3);
    expect(p.onPage.mock.calls).toEqual([[1]]);
  });

  it('NaN, Infinity and -Infinity do nothing', () => {
    const p = pagerAt();
    p.wheel(Number.NaN);
    p.wheel(Number.POSITIVE_INFINITY);
    p.wheel(Number.NEGATIVE_INFINITY);
    expect(p.onPage).not.toHaveBeenCalled();
  });

  it('the first gesture pages whatever the clock reads, even 0', () => {
    const p = pagerAt(0);
    p.wheel(3);
    expect(p.onPage.mock.calls).toEqual([[1]]);
  });

  it('two pagers keep their own cooldown', () => {
    let clock = 10_000;
    const a = vi.fn<(direction: 1 | -1) => void>();
    const b = vi.fn<(direction: 1 | -1) => void>();
    const wheelA = createWheelPager(a, () => clock);
    const wheelB = createWheelPager(b, () => clock);
    wheelA(5);
    clock += 10;
    wheelB(-5);
    expect(a.mock.calls).toEqual([[1]]);
    expect(b.mock.calls).toEqual([[-1]]);
  });

  it('with no clock given, it reads Date.now', () => {
    let clock = 50_000;
    const spy = vi.spyOn(Date, 'now').mockImplementation(() => clock);
    try {
      const onPage = vi.fn<(direction: 1 | -1) => void>();
      const wheel = createWheelPager(onPage);
      wheel(10);
      clock += 100;
      wheel(10);
      expect(onPage.mock.calls).toEqual([[1]]);
      clock += WHEEL_COOLDOWN_MS;
      wheel(10);
      expect(onPage.mock.calls).toEqual([[1], [1]]);
    } finally {
      spy.mockRestore();
    }
  });
});
