/**
 * Did you know? popup, Task 4: useDidYouKnow decides at page load whether a tip opens, and
 * DidYouKnow wires it to DidYouKnowModal.
 *
 *   useDidYouKnow(opts?: { tips?: Tip[]; delayMs?: number }) -> { tip: Tip | null; close() }
 *   DidYouKnow()  useDidYouKnow() + DidYouKnowModal with imageUrl = tipImageUrl(tip)
 *
 * Rules pinned here (task brief + spec "How it behaves"):
 *   - Decided once, at mount, from mount-time values. A timer (delayMs, default 800) is armed only
 *     if the tour was completed at mount, What's new does not auto-open this load, the tip is due
 *     (7 days since the last tip, else since the clock started; 3 days away from the survey) and
 *     there is a next tip. Finishing the welcome guide later in the load never arms one.
 *   - When the timer fires it reads the LIVE values: no tip while the tour runs, the welcome guide
 *     shows, or What's new is open (Review Focus 3: opened by hand before 800 ms). Otherwise it
 *     records the tip at that moment (tellr-tip-last-shown and tellr-tips-shown) and shows it.
 *     When it does not open, nothing is recorded.
 *   - The clock (tellr-tips-clock-start) starts whenever the tour is completed and the browser has
 *     no tip record; it is never overwritten.
 *   - close() hides the tip and records nothing more. Unmount clears the timer.
 *   - Works under React.StrictMode (PLAN-CORRECTIONS C6): a "has already run" guard would leave the
 *     cleaned-up first timer as the only one, and no tip would ever open in the browser.
 *
 * Harness: the REAL TourProvider (key 'tellr-app-tour-completed', welcome guide 800 ms after mount
 * when the tour is not completed) and the REAL WhatsNewProvider (releases passed in), a probe that
 * renders the tip id and What's new / tour state, fake timers (which also fake Date, so advancing
 * moves Date.now()) with the clock set to NOW. Every advance is wrapped in act(). The hook tests
 * pass `tips: TIPS3` and the default delay. `@/tips/tips` is mocked with a two-tip fixture for the
 * DidYouKnow wiring tests and the default-tips test only.
 *
 * Storage keys are written as literal strings, so a wrong key constant used consistently still
 * goes red.
 *
 * Local runs need NODE_OPTIONS=--no-experimental-webstorage.
 */
import { StrictMode, type ReactNode } from 'react';
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { TourProvider, useTour } from '@/contexts/TourContext';
import { WhatsNewProvider, useWhatsNew } from '@/contexts/WhatsNewContext';
import type { ReleaseNotes } from '@/whatsNew/releaseNotes';
import type { Tip } from '@/tips/tipModel';
import { useDidYouKnow } from './useDidYouKnow';
import { DidYouKnow } from './DidYouKnow';

const { FIXTURE_TIPS } = vi.hoisted(() => ({
  FIXTURE_TIPS: [
    {
      id: 'fixture-first',
      title: 'Quokka juggling',
      body: 'Press the walrus key to juggle every pineapple at once.',
      screenshot: true,
    },
    {
      id: 'fixture-second',
      title: 'Zebra striping',
      body: 'Drag a flamingo onto the toaster to stripe it.',
      screenshot: false,
    },
  ],
}));

vi.mock('@/tips/tips', () => ({
  TIPS: FIXTURE_TIPS,
  tipImageUrl: (tip: { id: string }) => (tip.id === 'fixture-first' ? `/img/${tip.id}.png` : null),
}));

const DAY = 86_400_000;
const NOW = Date.UTC(2026, 11, 4);

const TOUR = 'tellr-app-tour-completed';
const CLOCK = 'tellr-tips-clock-start';
const LAST = 'tellr-tip-last-shown';
const HISTORY = 'tellr-tips-shown';
const SURVEY = 'tellr_survey_last_shown';
const WHATS_NEW = 'tellr-whats-new-last-seen';

function T(id: string): Tip {
  return { id, title: `Tip ${id}`, body: `Body of tip ${id}.`, screenshot: false };
}
const TIPS3: Tip[] = [T('a'), T('b'), T('c')];

/** Release `v` with one item. */
function R(v: string): ReleaseNotes {
  return { version: v, date: '2026-11-13', items: [{ title: `Item of ${v}`, body: `Body of ${v}.` }] };
}

type Opts = { tips?: Tip[]; delayMs?: number };

const NO_TIP = '(none)';

function Probe({ opts }: { opts?: Opts }) {
  const { tip, close } = useDidYouKnow(opts);
  const w = useWhatsNew();
  const t = useTour();
  return (
    <>
      <output data-testid="tip">{tip ? tip.id : NO_TIP}</output>
      <output data-testid="wn-open">{String(w.isOpen)}</output>
      <output data-testid="welcome">{String(t.showWelcome)}</output>
      <output data-testid="tour-active">{String(t.isTourActive)}</output>
      <button onClick={() => close()}>close tip</button>
      <button onClick={() => w.open()}>open whats new</button>
      <button onClick={() => w.close()}>close whats new</button>
      <button onClick={() => t.dismissWelcome()}>dismissWelcome</button>
      <button onClick={() => t.startTour()}>startTour</button>
      <button onClick={() => t.resetTour()}>resetTour</button>
    </>
  );
}

const text = (id: string) => screen.getByTestId(id).textContent;
const tipId = () => text('tip');
const wnOpen = () => text('wn-open');
const welcome = () => text('welcome');
const tourActive = () => text('tour-active');
const get = (key: string) => localStorage.getItem(key);
const history = () => JSON.parse(get(HISTORY) ?? 'null') as Record<string, number> | null;

const click = (name: string) => fireEvent.click(screen.getByRole('button', { name }));
const advance = (ms: number) => act(() => { vi.advanceTimersByTime(ms); });

function providers(children: ReactNode, releases: ReleaseNotes[]) {
  return (
    <TourProvider>
      <WhatsNewProvider releases={releases}>{children}</WhatsNewProvider>
    </TourProvider>
  );
}

function mount(opts: Opts = { tips: TIPS3 }, releases: ReleaseNotes[] = []) {
  return render(providers(<Probe opts={opts} />, releases));
}

/** The welcome guide was completed on an earlier load. */
const tourDone = () => localStorage.setItem(TOUR, 'true');
/** An existing user whose weekly tip is due: tour done, clock started 8 days ago, no tip yet. */
const dueUser = () => {
  tourDone();
  localStorage.setItem(CLOCK, String(NOW - 8 * DAY));
};

function expectNothingRecorded() {
  expect(get(LAST)).toBeNull();
  expect(get(HISTORY)).toBeNull();
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(NOW);
  localStorage.clear();
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe('useDidYouKnow: when a tip opens', () => {
  it('an existing user whose tip is due sees the first tip at exactly 800 ms, recorded at that moment', () => {
    dueUser();
    mount();

    advance(799);
    expect(tipId()).toBe(NO_TIP);
    expectNothingRecorded();

    advance(1);
    expect(tipId()).toBe('a');
    expect(get(LAST)).toBe(String(NOW + 800));
    expect(history()).toEqual({ a: NOW + 800 });
    expect(get(CLOCK)).toBe(String(NOW - 8 * DAY));

    // It stays open, and is recorded once.
    advance(5000);
    expect(tipId()).toBe('a');
    expect(get(LAST)).toBe(String(NOW + 800));
    expect(history()).toEqual({ a: NOW + 800 });
  });

  it('not due (clock started 6 days ago): no tip, nothing recorded', () => {
    tourDone();
    localStorage.setItem(CLOCK, String(NOW - 6 * DAY));
    mount();

    advance(2000);
    expect(tipId()).toBe(NO_TIP);
    expect(get(LAST)).toBeNull();
    expect(get(HISTORY)).toBeNull();
  });

  it('within 3 days of the survey: no tip, nothing recorded', () => {
    dueUser();
    localStorage.setItem(SURVEY, String(NOW - DAY));
    mount();

    advance(2000);
    expect(tipId()).toBe(NO_TIP);
    expectNothingRecorded();
    expect(get(SURVEY)).toBe(String(NOW - DAY));
  });

  it("What's new auto-opens this load: it opens at 800 ms, no tip, nothing recorded, not even after it closes", () => {
    dueUser();
    mount({ tips: TIPS3 }, [R('0.5.7')]);

    advance(799);
    expect(wnOpen()).toBe('false');
    advance(1);
    expect(wnOpen()).toBe('true');
    expect(tipId()).toBe(NO_TIP);
    expectNothingRecorded();

    // The tip waits for a later load: closing What's new does not bring it.
    click('close whats new');
    expect(wnOpen()).toBe('false');
    advance(5000);
    expect(tipId()).toBe(NO_TIP);
    expectNothingRecorded();
  });

  it("What's new opened by hand before the delay (Review Focus 3): no tip over it, nothing recorded", () => {
    dueUser();
    localStorage.setItem(WHATS_NEW, '0.5.7');
    mount({ tips: TIPS3 }, [R('0.5.7')]);

    advance(100);
    click('open whats new');
    expect(wnOpen()).toBe('true');

    advance(700); // t = 800 ms: the tip timer fires while What's new is open
    expect(tipId()).toBe(NO_TIP);
    expectNothingRecorded();

    advance(5000);
    expect(wnOpen()).toBe('true');
    expect(tipId()).toBe(NO_TIP);
    expectNothingRecorded();
  });

  it('the tour starts before the delay: no tip over it, nothing recorded', () => {
    dueUser();
    mount();

    advance(100);
    click('startTour');
    expect(tourActive()).toBe('true');

    advance(700); // t = 800 ms
    expect(tipId()).toBe(NO_TIP);
    expectNothingRecorded();

    advance(5000);
    expect(tipId()).toBe(NO_TIP);
    expectNothingRecorded();
  });

  it('a brand-new user gets the welcome guide only; finishing it starts the clock and still shows no tip', () => {
    mount();

    advance(800);
    expect(welcome()).toBe('true'); // harness check: the real TourProvider shows the guide
    expect(tipId()).toBe(NO_TIP);
    expect(get(CLOCK)).toBeNull();

    advance(4200); // t = 5000 ms
    expect(tipId()).toBe(NO_TIP);
    expect(get(CLOCK)).toBeNull();
    expectNothingRecorded();

    click('dismissWelcome');
    expect(get(TOUR)).toBe('true'); // harness check
    expect(get(CLOCK)).toBe(String(NOW + 5000));

    advance(5000);
    expect(tipId()).toBe(NO_TIP);
    expectNothingRecorded();
  });

  it('an existing user with no tip record: the clock starts at mount, and no tip', () => {
    tourDone();
    mount();

    expect(get(CLOCK)).toBe(String(NOW));

    advance(2000);
    expect(tipId()).toBe(NO_TIP);
    expectNothingRecorded();
    expect(get(CLOCK)).toBe(String(NOW));
  });

  it('rotation: with a shown 8 days ago, the next tip is b, recorded beside it', () => {
    tourDone();
    localStorage.setItem(LAST, String(NOW - 8 * DAY));
    localStorage.setItem(HISTORY, JSON.stringify({ a: NOW - 8 * DAY }));
    mount();

    advance(800);
    expect(tipId()).toBe('b');
    expect(get(LAST)).toBe(String(NOW + 800));
    expect(history()).toEqual({ a: NOW - 8 * DAY, b: NOW + 800 });
    expect(get(CLOCK)).toBeNull(); // a tip record exists, so the clock never starts
  });

  it('close() hides the tip and records nothing more; the next load shows none, as it is not due', () => {
    dueUser();
    const { unmount } = mount();

    advance(800);
    expect(tipId()).toBe('a');
    // The user reads it for a while, so a close() that records the time would write a new value.
    advance(3000);
    expect(tipId()).toBe('a');
    const lastBefore = get(LAST);
    const historyBefore = get(HISTORY);

    click('close tip');
    expect(tipId()).toBe(NO_TIP);
    expect(get(LAST)).toBe(lastBefore);
    expect(get(HISTORY)).toBe(historyBefore);

    advance(5000);
    expect(tipId()).toBe(NO_TIP);

    // The next load, a second later in wall-clock terms.
    unmount();
    advance(1000);
    mount();
    advance(2000);
    expect(tipId()).toBe(NO_TIP);
    expect(get(LAST)).toBe(String(NOW + 800));
    expect(history()).toEqual({ a: NOW + 800 });
  });

  it('no tips: no tip, no timer error, nothing recorded', () => {
    dueUser();
    mount({ tips: [] });

    expect(() => advance(2000)).not.toThrow();
    expect(tipId()).toBe(NO_TIP);
    expectNothingRecorded();
  });
});

describe('useDidYouKnow: decided once, at mount', () => {
  it('works under React.StrictMode: the tip opens at 800 ms and is recorded once', () => {
    dueUser();
    render(<StrictMode>{providers(<Probe opts={{ tips: TIPS3 }} />, [])}</StrictMode>);

    advance(799);
    expect(tipId()).toBe(NO_TIP);
    expectNothingRecorded();

    advance(1);
    expect(tipId()).toBe('a');
    expect(get(LAST)).toBe(String(NOW + 800));
    expect(history()).toEqual({ a: NOW + 800 });
  });

  it('a tip that is due is not opened when the welcome guide is finished later in the load', () => {
    // No tour flag, but tip keys that make a tip due (as after a tour reset).
    localStorage.setItem(CLOCK, String(NOW - 8 * DAY));
    mount();

    advance(800);
    expect(welcome()).toBe('true');
    click('dismissWelcome');
    expect(get(TOUR)).toBe('true'); // harness check

    advance(5000);
    expect(tipId()).toBe(NO_TIP);
    expectNothingRecorded();
    expect(get(CLOCK)).toBe(String(NOW - 8 * DAY));
  });

  it('unmounting before the delay clears the timer: nothing recorded', () => {
    dueUser();
    const { unmount } = mount();

    advance(400);
    unmount();
    advance(1600); // t = 2000 ms
    expectNothingRecorded();
  });

  it('no tip if the welcome guide is showing when the timer fires (live check)', () => {
    dueUser();
    mount({ tips: TIPS3, delayMs: 2000 });

    advance(100);
    click('resetTour'); // the real TourProvider shows the welcome guide 800 ms later
    advance(800); // t = 900 ms
    expect(welcome()).toBe('true');

    advance(1100); // t = 2000 ms: the tip timer fires while the guide is showing
    expect(tipId()).toBe(NO_TIP);
    expectNothingRecorded();

    advance(5000);
    expect(tipId()).toBe(NO_TIP);
    expectNothingRecorded();
  });

  it('honours delayMs', () => {
    dueUser();
    mount({ tips: TIPS3, delayMs: 300 });

    advance(299);
    expect(tipId()).toBe(NO_TIP);
    expectNothingRecorded();

    advance(1);
    expect(tipId()).toBe('a');
    expect(get(LAST)).toBe(String(NOW + 300));
    expect(history()).toEqual({ a: NOW + 300 });
  });
});

describe('DidYouKnow wiring (bundled tips mocked)', () => {
  const dialog = () => screen.queryByRole('dialog', { name: 'Did you know?' });

  function mountDidYouKnow() {
    return render(providers(<DidYouKnow />, []));
  }

  it('shows the first bundled tip with its image at 800 ms; Got it closes it and records nothing more', () => {
    dueUser();
    mountDidYouKnow();

    advance(799);
    expect(dialog()).toBeNull();

    advance(1);
    const d = dialog();
    expect(d).not.toBeNull();
    const panel = within(d as HTMLElement);
    expect(panel.getByText(FIXTURE_TIPS[0].title)).toBeInTheDocument();
    expect(panel.getByText(FIXTURE_TIPS[0].body)).toBeInTheDocument();
    const imgs = (d as HTMLElement).querySelectorAll('img');
    expect(imgs).toHaveLength(1);
    expect(imgs[0].getAttribute('src')).toBe('/img/fixture-first.png');

    expect(get(LAST)).toBe(String(NOW + 800));
    expect(history()).toEqual({ 'fixture-first': NOW + 800 });

    // The user reads it for a while, so a close that records the time would write a new value.
    advance(3000);
    expect(dialog()).not.toBeNull();
    const lastBefore = get(LAST);
    const historyBefore = get(HISTORY);

    fireEvent.click(panel.getByRole('button', { name: 'Got it' }));
    expect(dialog()).toBeNull();
    expect(get(LAST)).toBe(lastBefore);
    expect(get(HISTORY)).toBe(historyBefore);

    advance(5000);
    expect(dialog()).toBeNull();
  });

  it('a tip without an image shows no <img>', () => {
    tourDone();
    localStorage.setItem(LAST, String(NOW - 8 * DAY));
    localStorage.setItem(HISTORY, JSON.stringify({ 'fixture-first': NOW - 8 * DAY }));
    mountDidYouKnow();

    advance(800);
    const d = dialog();
    expect(d).not.toBeNull();
    expect(within(d as HTMLElement).getByText(FIXTURE_TIPS[1].title)).toBeInTheDocument();
    expect((d as HTMLElement).querySelector('img')).toBeNull();
  });

  it('nothing is shown when no tip is due', () => {
    tourDone();
    localStorage.setItem(CLOCK, String(NOW - 6 * DAY));
    mountDidYouKnow();

    advance(2000);
    expect(dialog()).toBeNull();
    expectNothingRecorded();
  });

  it('useDidYouKnow with no tips option uses the bundled TIPS', () => {
    dueUser();
    render(providers(<Probe />, []));

    advance(800);
    expect(tipId()).toBe('fixture-first');
    expect(history()).toEqual({ 'fixture-first': NOW + 800 });
  });
});
