/**
 * Task 3: the editable slide stage.
 *
 * Contract: task-3-brief.md as corrected by PLAN-CORRECTIONS C3, C4, C5, C6, C20, C21, C22 and
 * the Task 2 addendum, plus supervisor rulings T3-A1..T3-A9 and S1..S10.
 *
 * Harness (C22):
 *   - jsdom never loads srcdoc, so the edit bridge never runs. Each bridge message is simulated
 *     with window.dispatchEvent(new MessageEvent('message', { data, source })), with `source` the
 *     stage frame's contentWindow (or another source, for the forgery tests).
 *   - The stage renders inside ViewerProvider, which owns currentIndex. Paging goes through the
 *     stage's own `stage-next` button or an `edit-key` message; the position chip shows the result.
 *   - A frame's contentWindow is captured BEFORE paging: the replaced frame's window is the source
 *     of a commit that arrives after the page change.
 *   - getBoundingClientRect returns zeros and ResizeObserver is a no-op (src/test/setup.ts), so
 *     the scale stays 1, except in the placement tests, which stub the layout for scale 0.5.
 *   - Fake timers (which also fake Date.now) wherever the 1500 ms chip timer, the 1000 ms C5 cap
 *     or the 350 ms wheel cooldown matters.
 *
 * C21: the expected "today's document" is built through the `reset` variable, never by spelling
 * the stage's own extraHeadStyle option literally (a Python parity scan counts that text).
 */
import { act, createEvent, fireEvent, render, screen } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SlideStage, type TextCommitResult } from './SlideStage';
import { ViewerProvider } from '../../contexts/ViewerContext';
import {
  annotateEditableUnits,
  EDIT_ID_ATTR,
  EDIT_KIND_ATTR,
  MAX_UNIT_HTML_LENGTH,
  mergeUnitEdit,
  stripEditAnnotations,
} from '../../services/inlineEdit';
import {
  buildSlideDocument,
  EDIT_BRIDGE_SCRIPT,
  SLIDE_PREVIEW_RESET_STYLE,
} from '../../services/slideDocument';
import type { Slide } from '../../types/slide';
import type { Mock } from 'vitest';
import {
  annotatePointables,
  describePoint,
  pointIdAt,
  POINT_ID_ATTR,
  type PointedElement,
} from '../../services/pointing';

// ── fixtures ─────────────────────────────────────────────────────────────────

const CSS = '.slide h1 { color: rgb(1, 2, 3); }';
const EXT = ['https://cdn.jsdelivr.net/npm/chart.js@4.4.0'];
const SCRIPTS_0 = 'window.__chartReady = true;';

const HTML_0 =
  '<div class="slide"><h1>Title zero</h1><p>Body zero</p><ul><li>Point a</li><li>Point b</li></ul></div>';
const HTML_1 = '<div class="slide"><h1>Title one</h1><p>Body one</p></div>';
const HTML_2 = '<div class="slide"><h1>Title two</h1><p>Body two</p></div>';

const BASE = [
  { slide_id: 'slide-0', html: HTML_0, scripts: SCRIPTS_0 },
  { slide_id: 'slide-1', html: HTML_1, scripts: '' },
  { slide_id: 'slide-2', html: HTML_2, scripts: '' },
];

/** The html the stage must send for each edit (checked against the editing model below). */
const H_TITLE = HTML_0.replace('Title zero', 'New title');
const H_BODY = HTML_0.replace('Body zero', 'New body');
const H_BOTH = H_TITLE.replace('Body zero', 'New body');
const H_LIST = HTML_0.replace('</ul>', '<li>Point c</li></ul>');
const LIST_EDIT = '<li>Point a</li><li>Point b</li><li>Point c</li>';
/** Raw innerHTML a box could post: a pasted styled span and a script. Sanitises to 'New title'. */
const UNTRUSTED_TITLE = 'New <span style="color:red">title</span><script>steal()</script>';

/** The unit id the editing model gives the element `selector` finds in `html`. */
function unitId(html: string, selector: string): string {
  const doc = new DOMParser().parseFromString(
    '<!DOCTYPE html><body>' + annotateEditableUnits(html).html,
    'text/html',
  );
  const id = doc.body.querySelector(selector)?.getAttribute(EDIT_ID_ATTR);
  if (id == null) throw new Error(`no unit for ${selector}`);
  return id;
}

const TITLE = unitId(HTML_0, 'h1');
const BODY = unitId(HTML_0, 'p');
const LIST = unitId(HTML_0, 'ul');
const TITLE_1 = unitId(HTML_1, 'h1');

/** A fresh deck (new array, new slide objects), as every refresh brings. */
function deck(
  htmlById: Record<string, string> = {},
  scriptsById: Record<string, string> = {},
): Slide[] {
  return BASE.map((s, index) => ({
    index,
    slide_id: s.slide_id,
    html: htmlById[s.slide_id] ?? s.html,
    scripts: scriptsById[s.slide_id] ?? s.scripts,
  }));
}

const reset = SLIDE_PREVIEW_RESET_STYLE;

interface DocInputs {
  css?: string;
  externalScripts?: string[];
}

/** Today's read-only stage document (Global Constraints). */
function todayDoc(html: string, scripts: string, o: DocInputs = {}): string {
  return buildSlideDocument(html, {
    css: o.css ?? CSS,
    externalScripts: o.externalScripts ?? EXT,
    scripts,
    extraHeadStyle: reset,
  });
}

/** The editable stage document: today's options on the annotated html, plus the bridge. */
function editableDoc(html: string, scripts: string, o: DocInputs = {}): string {
  return buildSlideDocument(annotateEditableUnits(html).html, {
    css: o.css ?? CSS,
    externalScripts: o.externalScripts ?? EXT,
    scripts,
    extraHeadStyle: reset,
    includeEditBridge: true,
  });
}

// ── harness ──────────────────────────────────────────────────────────────────

type CommitFn = (slideId: string, html: string) => Promise<TextCommitResult>;

interface StageProps {
  slides: Slide[];
  css: string;
  externalScripts: string[];
  editable?: boolean;
  onCommitText?: CommitFn;
  /** Task 4 (S2): the stage reports a box opening and closing. */
  onEditingChange?: (open: boolean) => void;
  /** Final review F5: every message the stage accepts from its own frame is user activity. */
  onActivity?: () => void;
  /** Final review F6: Retry could not put a failed edit back because its box changed. */
  onRetryConflict?: (slideId: string) => void;
}

/** The stage, with a textarea outside it standing in for the chat box. */
function Harness(props: StageProps) {
  return (
    <div>
      <textarea aria-label="Chat input" />
      <ViewerProvider slideCount={props.slides.length}>
        <SlideStage {...props} />
      </ViewerProvider>
    </div>
  );
}

function renderStage(initial: Partial<StageProps> = {}) {
  let current: StageProps = { slides: deck(), css: CSS, externalScripts: EXT, ...initial };
  const r = render(<Harness {...current} />);
  return {
    update(patch: Partial<StageProps>) {
      current = { ...current, ...patch };
      r.rerender(<Harness {...current} />);
    },
  };
}

/** onCommitText whose promises the test settles one by one, in call order. */
function saves() {
  const resolvers: Array<(r: TextCommitResult) => void> = [];
  const fn = vi.fn<CommitFn>(
    () =>
      new Promise<TextCommitResult>((resolve) => {
        resolvers.push(resolve);
      }),
  );
  async function settle(call: number, result: TextCommitResult) {
    const resolve = resolvers[call];
    if (!resolve) throw new Error(`onCommitText call #${call + 1} was never made`);
    await act(async () => {
      resolve(result);
      await flush();
    });
  }
  return { fn, settle };
}

async function flush() {
  for (let i = 0; i < 10; i++) await Promise.resolve();
}

type Source = MessageEventSource | null;

async function post(data: unknown, source: Source) {
  await act(async () => {
    window.dispatchEvent(new MessageEvent('message', { data, source }));
    await flush();
  });
}

const NO_MARKS = { bold: false, italic: false, underline: false };
const RECT = { x: 200, y: 300, width: 100, height: 40 };

type Rect = { x: number; y: number; width: number; height: number } | null;

const start = (id: string, kind: 'text' | 'list', source: Source) =>
  post({ type: 'tellr:edit-start', id, kind }, source);
const commit = (id: string, html: string, source: Source) =>
  post({ type: 'tellr:edit-commit', id, html }, source);
const cancel = (id: string, source: Source) => post({ type: 'tellr:edit-cancel', id }, source);
const end = (id: string, source: Source) => post({ type: 'tellr:edit-end', id }, source);
const select = (id: string, rect: Rect, source: Source, marks = NO_MARKS) =>
  post({ type: 'tellr:edit-selection', id, rect, marks }, source);
const key = (k: string, source: Source) =>
  post(
    { type: 'tellr:edit-key', key: k, shiftKey: false, ctrlKey: false, metaKey: false, altKey: false },
    source,
  );
const wheel = (deltaY: number, source: Source) => post({ type: 'tellr:edit-wheel', deltaY }, source);

const stage = () => screen.getByTestId('slide-stage');
const frame = () => screen.getByTestId('slide-stage-frame') as HTMLIFrameElement;
function frameWin(): Window {
  const w = frame().contentWindow;
  if (!w) throw new Error('stage frame has no contentWindow');
  return w;
}
const srcdoc = () => frame().getAttribute('srcdoc');
const position = () => screen.getByTestId('stage-position');
const chip = () => screen.queryByTestId('stage-edit-status');
const retry = () => screen.queryByTestId('stage-edit-retry');
const bar = () => screen.queryByTestId('format-bar');
const chatInput = () => screen.getByLabelText('Chat input');
const next = () => fireEvent.click(screen.getByTestId('stage-next'));

/** A full click: commands may be wired to mousedown or click, but must fire once. */
function press(el: HTMLElement) {
  fireEvent.mouseDown(el);
  fireEvent.mouseUp(el);
  fireEvent.click(el);
}

function useClock() {
  vi.useFakeTimers();
  vi.setSystemTime(new Date('2026-12-02T12:00:00Z'));
}

function advance(ms: number) {
  act(() => {
    vi.advanceTimersByTime(ms);
  });
}

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

// ── documents ────────────────────────────────────────────────────────────────

describe('SlideStage documents', () => {
  it('fixture sanity: the expected save strings are what the editing model produces', () => {
    const annotated = annotateEditableUnits(HTML_0).html;
    const save = (base: string, id: string, html: string) => {
      const merged = mergeUnitEdit(base, id, html);
      if (!merged) throw new Error('merge refused');
      return merged;
    };
    expect(stripEditAnnotations(save(annotated, TITLE, 'New title').html)).toBe(H_TITLE);
    expect(stripEditAnnotations(save(annotated, TITLE, UNTRUSTED_TITLE).html)).toBe(H_TITLE);
    expect(stripEditAnnotations(save(annotated, BODY, 'New body').html)).toBe(H_BODY);
    expect(stripEditAnnotations(save(annotated, LIST, LIST_EDIT).html)).toBe(H_LIST);
    const both = save(save(annotated, TITLE, 'New title').html, BODY, 'New body');
    expect(stripEditAnnotations(both.html)).toBe(H_BOTH);
    expect(save(annotated, TITLE, 'Title zero').changed).toBe(false);
    expect(TITLE).not.toBe(BODY);
    expect(new Set([TITLE, BODY, LIST]).size).toBe(3);
  });

  const neverSaves: CommitFn = () => new Promise<TextCommitResult>(() => undefined);

  it.each([
    ['editable omitted', {}],
    ['editable false with onCommitText', { editable: false, onCommitText: neverSaves }],
    ['editable true without onCommitText', { editable: true }],
  ] as const)(
    "not editable: srcDoc equals today's document and pointer-events is none (%s)",
    (_label, props) => {
      renderStage(props);
      expect(srcdoc()).toBe(todayDoc(HTML_0, SCRIPTS_0));
      expect(srcdoc()).not.toContain(EDIT_ID_ATTR);
      expect(srcdoc()).not.toContain('tellr-edit-bridge');
      expect(frame().style.pointerEvents).toBe('none');
      expect(frame().getAttribute('sandbox')).toBe('allow-scripts');
      expect(frame().tabIndex).toBe(-1);
    },
  );

  it('editable: srcDoc carries data-tellr-edit ids and the bridge; pointer-events is auto', () => {
    renderStage({ editable: true, onCommitText: saves().fn });
    expect(srcdoc()).toBe(editableDoc(HTML_0, SCRIPTS_0));
    expect(srcdoc()).toContain(`${EDIT_ID_ATTR}="${TITLE}"`);
    expect(srcdoc()).toContain(`${EDIT_KIND_ATTR}="list"`);
    expect(srcdoc()).toContain(EDIT_BRIDGE_SCRIPT);
    expect(frame().style.pointerEvents).toBe('auto');
    expect(frame().getAttribute('sandbox')).toBe('allow-scripts');
    expect(frame().tabIndex).toBe(-1);
  });
});

// ── sessions and saves ───────────────────────────────────────────────────────

describe('SlideStage sessions and saves', () => {
  it('start + commit calls onCommitText with the merged, stripped html', async () => {
    const s = saves();
    renderStage({ editable: true, onCommitText: s.fn });
    const win = frameWin();
    await start(TITLE, 'text', win);
    await commit(TITLE, 'New title', win);
    expect(s.fn).toHaveBeenCalledTimes(1);
    const [slideId, html] = s.fn.mock.calls[0];
    expect(slideId).toBe('slide-0');
    expect(html).toBe(H_TITLE);
    expect(html).toContain('New title');
    expect(html).not.toContain(EDIT_ID_ATTR);
  });

  it('a commit is sanitised before it is saved, and a list commit saves the new bullet', async () => {
    const s = saves();
    renderStage({ editable: true, onCommitText: s.fn });
    const win = frameWin();
    await start(TITLE, 'text', win);
    await commit(TITLE, UNTRUSTED_TITLE, win);
    await end(TITLE, win);
    await start(LIST, 'list', win);
    await commit(LIST, LIST_EDIT, win);
    await end(LIST, win);
    expect(s.fn.mock.calls).toEqual([
      ['slide-0', H_TITLE],
      ['slide-0', H_TITLE.replace('</ul>', '<li>Point c</li></ul>')],
    ]);
  });

  it('an unchanged or oversized commit saves nothing', async () => {
    const s = saves();
    renderStage({ editable: true, onCommitText: s.fn });
    const win = frameWin();
    await start(TITLE, 'text', win);
    await commit(TITLE, 'Title zero', win);
    await end(TITLE, win);
    await start(TITLE, 'text', win);
    await commit(TITLE, 'x'.repeat(MAX_UNIT_HTML_LENGTH + 1), win);
    await end(TITLE, win);
    expect(s.fn).not.toHaveBeenCalled();
    expect(chip()).toBeNull();

    await start(TITLE, 'text', win);
    await commit(TITLE, 'New title', win);
    await end(TITLE, win);
    expect(s.fn.mock.calls).toEqual([['slide-0', H_TITLE]]);
  });

  it('messages from another source are ignored', async () => {
    const s = saves();
    renderStage({ editable: true, onCommitText: s.fn });
    const win = frameWin();
    for (const other of [null, window]) {
      await start(TITLE, 'text', other);
      await select(TITLE, RECT, other);
      await commit(TITLE, 'Forged title', other);
      await end(TITLE, other);
    }
    expect(s.fn).not.toHaveBeenCalled();
    expect(bar()).toBeNull();

    // A box the frame opened ignores another source's commit and end, another unit's commit,
    // and a malformed commit.
    await start(TITLE, 'text', win);
    await commit(TITLE, 'Forged title', window);
    await end(TITLE, window);
    await commit(TITLE, 'Forged title', null);
    await commit(BODY, 'Forged body', win);
    await post({ type: 'tellr:edit-commit', id: Number(TITLE), html: 'Forged title' }, win);
    expect(s.fn).not.toHaveBeenCalled();

    // Still open: the frame's own commit saves.
    await commit(TITLE, 'New title', win);
    expect(s.fn.mock.calls).toEqual([['slide-0', H_TITLE]]);
  });

  it('edit-start replaces an open session, and edit-end closes it', async () => {
    const s = saves();
    renderStage({ editable: true, onCommitText: s.fn });
    const win = frameWin();
    await start(TITLE, 'text', win);
    await start(BODY, 'text', win);
    await commit(TITLE, 'Stale title', win);
    await commit(BODY, 'New body', win);
    await end(BODY, win);
    await commit(BODY, 'Late body', win);
    expect(s.fn.mock.calls).toEqual([['slide-0', H_BODY]]);
  });

  it('commit from a replaced iframe still saves the slide it was typed on', async () => {
    const s = saves();
    renderStage({ editable: true, onCommitText: s.fn });
    const oldFrame = frame();
    const oldWin = frameWin();
    await start(TITLE, 'text', oldWin);

    next();
    expect(position()).toHaveTextContent('2 / 3');
    expect(frame()).not.toBe(oldFrame);

    await commit(TITLE, 'New title', oldWin);
    await end(TITLE, oldWin);
    expect(s.fn.mock.calls).toEqual([['slide-0', H_TITLE]]);
    // The slide now shown is untouched by the late commit.
    expect(srcdoc()).toBe(editableDoc(HTML_1, ''));

    // And its own box saves its own html.
    const win1 = frameWin();
    await start(TITLE_1, 'text', win1);
    await commit(TITLE_1, 'Fresh title', win1);
    expect(s.fn.mock.calls[1]).toEqual(['slide-1', HTML_1.replace('Title one', 'Fresh title')]);
  });

  it.each([
    ['still pending', false],
    ['resolved and the deck refreshed', true],
  ] as const)(
    'two commits in a row on one slide: the second save carries both edits (first save %s)',
    async (_label, firstSettled) => {
      const s = saves();
      const { update } = renderStage({ editable: true, onCommitText: s.fn });
      const frameBefore = frame();
      const srcBefore = srcdoc();
      const win = frameWin();

      await start(TITLE, 'text', win);
      await commit(TITLE, 'New title', win);
      await end(TITLE, win);
      if (firstSettled) {
        await s.settle(0, { status: 'saved', html: H_TITLE });
        update({ slides: deck({ 'slide-0': H_TITLE }) });
      }
      await start(BODY, 'text', win);
      await commit(BODY, 'New body', win);
      await end(BODY, win);

      expect(s.fn.mock.calls).toEqual([
        ['slide-0', H_TITLE],
        ['slide-0', H_BOTH],
      ]);
      // Review Focus 1: the first save never reloads the frame under the second box.
      expect(frame()).toBe(frameBefore);
      expect(srcdoc()).toBe(srcBefore);
    },
  );

  it('not editable: a forged edit-start and edit-commit from the frame never save', async () => {
    const s = saves();
    const { update } = renderStage({ editable: false, onCommitText: s.fn });
    const win = frameWin();
    await start(TITLE, 'text', win);
    await select(TITLE, RECT, win);
    await commit(TITLE, 'Forged title', win);
    await end(TITLE, win);
    expect(s.fn).not.toHaveBeenCalled();
    expect(bar()).toBeNull();
    expect(chip()).toBeNull();

    // A start forged while read-only does not leave a session behind for later.
    await start(TITLE, 'text', win);
    update({ editable: true });
    await commit(TITLE, 'Forged title', frameWin());
    expect(s.fn).not.toHaveBeenCalled();

    // Once editable, the frame's own box saves.
    await start(TITLE, 'text', frameWin());
    await commit(TITLE, 'New title', frameWin());
    expect(s.fn.mock.calls).toEqual([['slide-0', H_TITLE]]);
  });
});

// ── own saves and the frame ──────────────────────────────────────────────────

describe('SlideStage own saves keep the frame', () => {
  it('own save keeps the iframe, with the refreshed deck before and after the save resolves; a different html rebuilds it', async () => {
    const s = saves();
    const { update } = renderStage({ editable: true, onCommitText: s.fn });
    const frameBefore = frame();
    const srcBefore = srcdoc();
    const win = frameWin();
    await start(TITLE, 'text', win);
    await commit(TITLE, 'New title', win);
    await end(TITLE, win);

    // C3: the refresh can land before the stage hears back.
    update({ slides: deck({ 'slide-0': H_TITLE }) });
    expect(frame()).toBe(frameBefore);
    expect(srcdoc()).toBe(srcBefore);

    await s.settle(0, { status: 'saved', html: H_TITLE });
    update({ slides: deck({ 'slide-0': H_TITLE }) });
    expect(frame()).toBe(frameBefore);
    expect(srcdoc()).toBe(srcBefore);

    const agent = '<div class="slide"><h1>Agent title</h1><p>Agent body</p></div>';
    update({ slides: deck({ 'slide-0': agent }) });
    expect(srcdoc()).toBe(editableDoc(agent, SCRIPTS_0));
  });

  it('the stage keys an own save on the html it sent, not on saved.html', async () => {
    const s = saves();
    const { update } = renderStage({ editable: true, onCommitText: s.fn });
    const frameBefore = frame();
    const srcBefore = srcdoc();
    const win = frameWin();
    await start(TITLE, 'text', win);
    await commit(TITLE, 'New title', win);
    await end(TITLE, win);
    await s.settle(0, { status: 'saved', html: '<p>something else</p>' });

    update({ slides: deck({ 'slide-0': H_TITLE }) });
    expect(frame()).toBe(frameBefore);
    expect(srcdoc()).toBe(srcBefore);

    // The next box builds on what was sent.
    await start(BODY, 'text', win);
    await commit(BODY, 'New body', win);
    expect(s.fn.mock.calls[1]).toEqual(['slide-0', H_BOTH]);
  });

  it('a refreshed deck with equal css, scripts and externalScripts values in new arrays keeps the srcDoc; a changed css or externalScripts value rebuilds it', async () => {
    const s = saves();
    const { update } = renderStage({ editable: true, onCommitText: s.fn });
    const frameBefore = frame();
    const srcBefore = srcdoc();
    const win = frameWin();
    await start(TITLE, 'text', win);
    await commit(TITLE, 'New title', win);
    await end(TITLE, win);
    await s.settle(0, { status: 'saved', html: H_TITLE });

    update({ slides: deck({ 'slide-0': H_TITLE }), css: `${CSS}`, externalScripts: [...EXT] });
    expect(frame()).toBe(frameBefore);
    expect(srcdoc()).toBe(srcBefore);

    const css2 = '.slide h1 { color: rgb(9, 9, 9); }';
    update({ css: css2 });
    expect(srcdoc()).toBe(editableDoc(H_TITLE, SCRIPTS_0, { css: css2 }));

    const ext2 = ['https://cdn.jsdelivr.net/npm/d3@7'];
    update({ externalScripts: ext2 });
    expect(srcdoc()).toBe(editableDoc(H_TITLE, SCRIPTS_0, { css: css2, externalScripts: ext2 }));

    const scripts2 = 'window.__chartReady = 2;';
    update({ slides: deck({ 'slide-0': H_TITLE }, { 'slide-0': scripts2 }) });
    expect(srcdoc()).toBe(editableDoc(H_TITLE, scripts2, { css: css2, externalScripts: ext2 }));
  });

  it('rejected rebuilds the frame even when the deck comes back unchanged, and a rejected save is not resubmitted by the next box', async () => {
    const s = saves();
    const { update } = renderStage({ editable: true, onCommitText: s.fn });
    const frameBefore = frame();
    const win = frameWin();
    await start(TITLE, 'text', win);
    await commit(TITLE, 'Refused title', win);
    await end(TITLE, win);

    // The viewer refreshes (unchanged) and then reports the refusal.
    update({ slides: deck() });
    await s.settle(0, { status: 'rejected' });

    expect(chip()).toBeNull();
    expect(frame()).not.toBe(frameBefore);
    expect(srcdoc()).toBe(editableDoc(HTML_0, SCRIPTS_0));

    const win2 = frameWin();
    await start(BODY, 'text', win2);
    await commit(BODY, 'New body', win2);
    expect(s.fn.mock.calls[1]).toEqual(['slide-0', H_BODY]);
    expect(s.fn.mock.calls[1][1]).not.toContain('Refused title');
  });

  // Review (task 3): S5's "stored html" never moves back when the answers come out of order.
  it('an older save answering saved after a newer one does not move the stored html back', async () => {
    const s = saves();
    const { update } = renderStage({ editable: true, onCommitText: s.fn });
    const frameBefore = frame();
    const srcBefore = srcdoc();
    const win = frameWin();
    await start(TITLE, 'text', win);
    await commit(TITLE, 'New title', win);
    await end(TITLE, win);
    await start(BODY, 'text', win);
    await commit(BODY, 'New body', win);
    await end(BODY, win);
    await s.settle(1, { status: 'saved', html: H_BOTH });
    await s.settle(0, { status: 'saved', html: H_TITLE });

    // The deck comes back holding the newer save: it is the stage's own, so the frame stays.
    update({ slides: deck({ 'slide-0': H_BOTH }) });
    expect(frame()).toBe(frameBefore);
    expect(srcdoc()).toBe(srcBefore);
  });
});

// ── status chip ──────────────────────────────────────────────────────────────

describe('SlideStage status chip', () => {
  beforeEach(() => useClock());

  async function saveTitle(win: Window) {
    await start(TITLE, 'text', win);
    await commit(TITLE, 'New title', win);
    await end(TITLE, win);
  }

  async function saveBody(win: Window) {
    await start(BODY, 'text', win);
    await commit(BODY, 'New body', win);
    await end(BODY, win);
  }

  it('status chip shows Saving…, then Saved, then hides', async () => {
    const s = saves();
    renderStage({ editable: true, onCommitText: s.fn });
    expect(chip()).toBeNull();
    await saveTitle(frameWin());
    expect(chip()).toHaveTextContent(/^Saving…$/);
    expect(retry()).toBeNull();

    await s.settle(0, { status: 'saved', html: H_TITLE });
    expect(chip()).toHaveTextContent(/^Saved$/);
    advance(1499);
    expect(chip()).toHaveTextContent(/^Saved$/);
    advance(1);
    expect(chip()).toBeNull();
  });

  it('failed shows Not saved and Retry re-sends the same html', async () => {
    const s = saves();
    const { update } = renderStage({ editable: true, onCommitText: s.fn });
    const frameBefore = frame();
    const srcBefore = srcdoc();
    await saveTitle(frameWin());
    await s.settle(0, { status: 'failed' });

    expect(chip()).toHaveTextContent(/^Not saved/);
    expect(retry()).toHaveTextContent(/^Retry$/);
    advance(5000);
    expect(chip()).toHaveTextContent(/^Not saved/);

    fireEvent.click(screen.getByTestId('stage-edit-retry'));
    expect(s.fn).toHaveBeenCalledTimes(2);
    expect(s.fn.mock.calls[1]).toEqual(['slide-0', H_TITLE]);
    expect(chip()).toHaveTextContent(/^Saving…$/);
    expect(retry()).toBeNull();

    // The retry's html is an own-save key too.
    update({ slides: deck({ 'slide-0': H_TITLE }) });
    expect(frame()).toBe(frameBefore);
    expect(srcdoc()).toBe(srcBefore);

    await s.settle(1, { status: 'saved', html: H_TITLE });
    expect(chip()).toHaveTextContent(/^Saved$/);
  });

  it('rejected hides the chip', async () => {
    const s = saves();
    renderStage({ editable: true, onCommitText: s.fn });
    await saveTitle(frameWin());
    expect(chip()).toHaveTextContent(/^Saving…$/);
    await s.settle(0, { status: 'rejected' });
    expect(chip()).toBeNull();
    expect(retry()).toBeNull();
  });

  // T3-A6 (a1)-(a3), S4 as revised: a failure is cleared by a later save that carries the failed
  // edit (same slide, same live record), and Retry never writes a slide back without a later edit.
  it('a later save that carries a failed edit clears the failure', async () => {
    const s = saves();
    renderStage({ editable: true, onCommitText: s.fn });
    const win = frameWin();
    await saveTitle(win);
    await saveBody(win);
    expect(s.fn.mock.calls).toEqual([
      ['slide-0', H_TITLE],
      ['slide-0', H_BOTH],
    ]);

    await s.settle(0, { status: 'failed' });
    expect(chip()).toHaveTextContent(/^Not saved/);
    expect(retry()).toHaveTextContent(/^Retry$/);

    await s.settle(1, { status: 'saved', html: H_BOTH });
    expect(chip()).toHaveTextContent(/^Saved$/);
    expect(retry()).toBeNull();
    advance(1499);
    expect(chip()).toHaveTextContent(/^Saved$/);
    advance(1);
    expect(chip()).toBeNull();
  });

  it('Retry never reverts a later edit on the same slide', async () => {
    const s = saves();
    renderStage({ editable: true, onCommitText: s.fn });
    const win = frameWin();
    await saveTitle(win);
    await saveBody(win);
    await s.settle(0, { status: 'failed' });
    expect(chip()).toHaveTextContent(/^Not saved/);

    fireEvent.click(screen.getByTestId('stage-edit-retry'));
    expect(s.fn).toHaveBeenCalledTimes(3);
    expect(s.fn.mock.calls[2]).toEqual(['slide-0', H_BOTH]);
    expect(s.fn.mock.calls.slice(1).map(([, html]) => html)).not.toContain(H_TITLE);
    expect(chip()).toHaveTextContent(/^Saving…$/);
  });

  it('a failure on another slide stays when a later save succeeds', async () => {
    const s = saves();
    renderStage({ editable: true, onCommitText: s.fn });
    await saveTitle(frameWin());
    await s.settle(0, { status: 'failed' });

    next();
    expect(position()).toHaveTextContent('2 / 3');
    const win1 = frameWin();
    await start(TITLE_1, 'text', win1);
    await commit(TITLE_1, 'Fresh title', win1);
    await end(TITLE_1, win1);
    expect(s.fn.mock.calls[1]).toEqual(['slide-1', HTML_1.replace('Title one', 'Fresh title')]);
    await s.settle(1, { status: 'saved', html: HTML_1.replace('Title one', 'Fresh title') });

    expect(chip()).toHaveTextContent(/^Not saved/);
    expect(retry()).toHaveTextContent(/^Retry$/);
    advance(2000);
    expect(chip()).toHaveTextContent(/^Not saved/);

    fireEvent.click(screen.getByTestId('stage-edit-retry'));
    expect(s.fn.mock.calls[2]).toEqual(['slide-0', H_TITLE]);
  });

  it('an older save that resolves first does not replace the newer Saving…', async () => {
    const s = saves();
    renderStage({ editable: true, onCommitText: s.fn });
    const win = frameWin();
    await saveTitle(win);
    await saveBody(win);
    await s.settle(0, { status: 'saved', html: H_TITLE });
    expect(chip()).toHaveTextContent(/^Saving…$/);
    await s.settle(1, { status: 'saved', html: H_BOTH });
    expect(chip()).toHaveTextContent(/^Saved$/);
  });

  // Review (task 3), S4: a failure is cleared by a later save that carries it. Answers can come
  // back out of order, so that save may have succeeded before the failure is reported.
  it('a failure reported after a later save that carries it succeeded never shows', async () => {
    const s = saves();
    renderStage({ editable: true, onCommitText: s.fn });
    const win = frameWin();
    await saveTitle(win);
    await saveBody(win);
    await s.settle(1, { status: 'saved', html: H_BOTH });
    expect(chip()).toHaveTextContent(/^Saved$/);

    await s.settle(0, { status: 'failed' });
    expect(chip()).toHaveTextContent(/^Saved$/);
    expect(retry()).toBeNull();
    advance(1500);
    expect(chip()).toBeNull();
  });

  it("a failure still shows when only another slide's later save succeeded first", async () => {
    const s = saves();
    renderStage({ editable: true, onCommitText: s.fn });
    await saveTitle(frameWin());
    next();
    const win1 = frameWin();
    await start(TITLE_1, 'text', win1);
    await commit(TITLE_1, 'Fresh title', win1);
    await end(TITLE_1, win1);
    await s.settle(1, { status: 'saved', html: HTML_1.replace('Title one', 'Fresh title') });

    await s.settle(0, { status: 'failed' });
    expect(chip()).toHaveTextContent(/^Not saved/);
    fireEvent.click(screen.getByTestId('stage-edit-retry'));
    expect(s.fn.mock.calls[2]).toEqual(['slide-0', H_TITLE]);
  });

  // Review (task 3): a Retry that cannot be sent must not throw the failed edit away.
  it('Retry with no onCommitText keeps the failure', async () => {
    const s = saves();
    const { update } = renderStage({ editable: true, onCommitText: s.fn });
    await saveTitle(frameWin());
    await s.settle(0, { status: 'failed' });
    update({ onCommitText: undefined });

    fireEvent.click(screen.getByTestId('stage-edit-retry'));
    expect(chip()).toHaveTextContent(/^Not saved/);
    expect(retry()).not.toBeNull();

    update({ onCommitText: s.fn });
    fireEvent.click(screen.getByTestId('stage-edit-retry'));
    expect(s.fn.mock.calls[1]).toEqual(['slide-0', H_TITLE]);
  });

  it('a new save cancels the Saved hide timer', async () => {
    const s = saves();
    renderStage({ editable: true, onCommitText: s.fn });
    const win = frameWin();
    await saveTitle(win);
    await s.settle(0, { status: 'saved', html: H_TITLE });
    expect(chip()).toHaveTextContent(/^Saved$/);

    advance(1000);
    await saveBody(win);
    expect(chip()).toHaveTextContent(/^Saving…$/);
    advance(600);
    expect(chip()).toHaveTextContent(/^Saving…$/);

    await s.settle(1, { status: 'saved', html: H_BOTH });
    expect(chip()).toHaveTextContent(/^Saved$/);
    advance(1499);
    expect(chip()).toHaveTextContent(/^Saved$/);
    advance(1);
    expect(chip()).toBeNull();
  });

  it('Retry after paging away re-sends to the slide the edit was typed on', async () => {
    const s = saves();
    renderStage({ editable: true, onCommitText: s.fn });
    await saveTitle(frameWin());
    await s.settle(0, { status: 'failed' });

    next();
    expect(position()).toHaveTextContent('2 / 3');
    const slide1Frame = frame();
    expect(srcdoc()).toBe(editableDoc(HTML_1, ''));
    expect(chip()).toHaveTextContent(/^Not saved/);

    fireEvent.click(screen.getByTestId('stage-edit-retry'));
    expect(s.fn.mock.calls[1]).toEqual(['slide-0', H_TITLE]);
    await s.settle(1, { status: 'saved', html: H_TITLE });
    expect(chip()).toHaveTextContent(/^Saved$/);
    // The slide on screen is untouched by the retry.
    expect(frame()).toBe(slide1Frame);
    expect(srcdoc()).toBe(editableDoc(HTML_1, ''));
  });

  // T3-A10 (S11): Retry rebases the failed save's unit edits onto the slide's latest html, so
  // it never overwrites an edit made after the slide's record was rebuilt. Under S13 paging
  // away and back keeps the record, so these tests rebuild it with a deck css change instead.
  const NEWER = HTML_0.replace('Title zero', 'Newer title');
  const CSS_2 = '.slide h1 { color: rgb(4, 5, 6); }';
  const prevSlide = () => fireEvent.click(screen.getByTestId('stage-prev'));

  async function failTitleThenRebuildRecord(
    s: ReturnType<typeof saves>,
    update: (patch: Partial<StageProps>) => void,
  ) {
    await saveTitle(frameWin());
    await s.settle(0, { status: 'failed' });
    expect(chip()).toHaveTextContent(/^Not saved/);
    update({ css: CSS_2 });
    expect(position()).toHaveTextContent('1 / 3');
    // Rebuilt from the stored html: the failed title is no longer on screen.
    expect(srcdoc()).toBe(editableDoc(HTML_0, SCRIPTS_0, { css: CSS_2 }));
  }

  // T3-A10 (i) as S13 restates it: paging away and back keeps the failed title on screen, so
  // the next box carries it and its save clears the failure.
  it('(i) paging away and back keeps a failed edit: the next save carries it and clears the failure', async () => {
    const s = saves();
    const { update } = renderStage({ editable: true, onCommitText: s.fn });
    await saveTitle(frameWin());
    await s.settle(0, { status: 'failed' });
    expect(chip()).toHaveTextContent(/^Not saved/);
    next();
    prevSlide();
    expect(position()).toHaveTextContent('1 / 3');
    expect(srcdoc()).toBe(editableDoc(H_TITLE, SCRIPTS_0));

    await saveBody(frameWin());
    expect(s.fn.mock.calls[1]).toEqual(['slide-0', H_BOTH]);
    await s.settle(1, { status: 'saved', html: H_BOTH });
    update({ slides: deck({ 'slide-0': H_BOTH }) });
    expect(chip()).toHaveTextContent(/^Saved$/);
    expect(retry()).toBeNull();
    expect(s.fn).toHaveBeenCalledTimes(2);
  });

  it('(ii) a later saved edit of the same box supersedes its failed edit', async () => {
    const s = saves();
    const { update } = renderStage({ editable: true, onCommitText: s.fn });
    await failTitleThenRebuildRecord(s, update);

    const win = frameWin();
    await start(TITLE, 'text', win);
    await commit(TITLE, 'Newer title', win);
    await end(TITLE, win);
    expect(s.fn.mock.calls[1]).toEqual(['slide-0', NEWER]);
    await s.settle(1, { status: 'saved', html: NEWER });
    update({ slides: deck({ 'slide-0': NEWER }) });

    expect(chip()).toHaveTextContent(/^Saved$/);
    expect(retry()).toBeNull();
    advance(1500);
    expect(chip()).toBeNull();
    expect(s.fn).toHaveBeenCalledTimes(2);
    expect(s.fn.mock.calls.slice(1).some(([, html]) => html.includes('>New title<'))).toBe(false);
  });

  // S11 reading: a later edit of the same box that is still being saved also supersedes the
  // failed edit, so Retry must not write the older text over it.
  it('Retry does not revert a later edit of the same box that is still being saved', async () => {
    const s = saves();
    const { update } = renderStage({ editable: true, onCommitText: s.fn });
    await failTitleThenRebuildRecord(s, update);

    const win = frameWin();
    await start(TITLE, 'text', win);
    await commit(TITLE, 'Newer title', win);
    await end(TITLE, win);
    expect(s.fn.mock.calls[1]).toEqual(['slide-0', NEWER]);

    fireEvent.click(screen.getByTestId('stage-edit-retry'));
    expect(s.fn).toHaveBeenCalledTimes(2);
    expect(chip()).toHaveTextContent(/^Saving…$/);
    expect(retry()).toBeNull();

    await s.settle(1, { status: 'saved', html: NEWER });
    expect(chip()).toHaveTextContent(/^Saved$/);
    expect(s.fn).toHaveBeenCalledTimes(2);
  });

  // S11 reading: the slide on screen takes the rebased edits, so a later box never undoes them.
  it('after a rebased Retry, the next box builds on the retried edit', async () => {
    const s = saves();
    const { update } = renderStage({ editable: true, onCommitText: s.fn });
    await failTitleThenRebuildRecord(s, update);

    fireEvent.click(screen.getByTestId('stage-edit-retry'));
    expect(s.fn.mock.calls[1]).toEqual(['slide-0', H_TITLE]);
    await saveBody(frameWin());
    expect(s.fn.mock.calls[2]).toEqual(['slide-0', H_BOTH]);
  });

  it('a rebased Retry while a box is still open: that box keeps the retried edit', async () => {
    const s = saves();
    const { update } = renderStage({ editable: true, onCommitText: s.fn });
    await failTitleThenRebuildRecord(s, update);

    const win = frameWin();
    await start(BODY, 'text', win);
    fireEvent.click(screen.getByTestId('stage-edit-retry'));
    expect(s.fn.mock.calls[1]).toEqual(['slide-0', H_TITLE]);
    await commit(BODY, 'New body', win);
    await end(BODY, win);
    expect(s.fn.mock.calls[2]).toEqual(['slide-0', H_BOTH]);
  });

  // Re-review (task 3), S11.2: a later save that covers only some of a failure's units drops
  // those units, so Retry never writes a failed edit over a newer saved edit of the same box.
  it('a partial cover drops the covered units: Retry sends the failed title with the newer saved body', async () => {
    const s = saves();
    const { update } = renderStage({ editable: true, onCommitText: s.fn });
    const win = frameWin();
    await saveTitle(win);
    await saveBody(win);
    expect(s.fn.mock.calls[1]).toEqual(['slide-0', H_BOTH]);
    await s.settle(0, { status: 'failed' });
    await s.settle(1, { status: 'failed' });
    expect(chip()).toHaveTextContent(/^Not saved/);
    update({ css: CSS_2 });
    expect(position()).toHaveTextContent('1 / 3');
    expect(srcdoc()).toBe(editableDoc(HTML_0, SCRIPTS_0, { css: CSS_2 }));

    const newestBody = HTML_0.replace('Body zero', 'Newest body');
    const win2 = frameWin();
    await start(BODY, 'text', win2);
    await commit(BODY, 'Newest body', win2);
    await end(BODY, win2);
    expect(s.fn.mock.calls[2]).toEqual(['slide-0', newestBody]);
    await s.settle(2, { status: 'saved', html: newestBody });
    update({ slides: deck({ 'slide-0': newestBody }) });
    expect(chip()).toHaveTextContent(/^Not saved/);

    fireEvent.click(screen.getByTestId('stage-edit-retry'));
    expect(s.fn).toHaveBeenCalledTimes(4);
    expect(s.fn.mock.calls[3]).toEqual(['slide-0', newestBody.replace('Title zero', 'New title')]);
    expect(s.fn.mock.calls[3][1]).not.toContain('>New body<');
  });

  // Re-review (task 3), S11.3: with another slide on screen, Retry rebases onto the deck's
  // current html for the failed slide, so a later saved edit of that slide survives.
  it('Retry from another slide rebases onto the deck html and keeps a later saved edit', async () => {
    const s = saves();
    const { update } = renderStage({ editable: true, onCommitText: s.fn });
    await failTitleThenRebuildRecord(s, update);

    await saveBody(frameWin());
    expect(s.fn.mock.calls[1]).toEqual(['slide-0', H_BODY]);
    await s.settle(1, { status: 'saved', html: H_BODY });
    update({ slides: deck({ 'slide-0': H_BODY }) });
    next();
    expect(position()).toHaveTextContent('2 / 3');
    const slide1Frame = frame();
    expect(chip()).toHaveTextContent(/^Not saved/);

    fireEvent.click(screen.getByTestId('stage-edit-retry'));
    expect(s.fn).toHaveBeenCalledTimes(3);
    expect(s.fn.mock.calls[2]).toEqual(['slide-0', H_BOTH]);
    expect(chip()).toHaveTextContent(/^Saving…$/);
    // The slide on screen is untouched by the retry.
    expect(frame()).toBe(slide1Frame);
    expect(srcdoc()).toBe(editableDoc(HTML_1, '', { css: CSS_2 }));
  });

  // Re-review (task 3), S11: unit ids count only the boxes that hold text, so a box emptied and
  // saved shifts every later id once the slide is annotated again. Covers and Retry must still
  // match each failed edit to its own box, never to the box that now has its id.
  const EMPTY_TITLE = HTML_0.replace('Title zero', '');

  async function emptyTitleThenFailBodyAndPageBack(
    s: ReturnType<typeof saves>,
    update: (patch: Partial<StageProps>) => void,
  ) {
    const win = frameWin();
    await start(TITLE, 'text', win);
    await commit(TITLE, '', win);
    await end(TITLE, win);
    expect(s.fn.mock.calls[0]).toEqual(['slide-0', EMPTY_TITLE]);
    await s.settle(0, { status: 'saved', html: EMPTY_TITLE });
    update({ slides: deck({ 'slide-0': EMPTY_TITLE }) });
    await saveBody(win);
    expect(s.fn.mock.calls[1]).toEqual(['slide-0', EMPTY_TITLE.replace('Body zero', 'New body')]);
    await s.settle(1, { status: 'failed' });
    update({ css: CSS_2 });
    // Rebuilt from the stored html: the empty title is no unit now, so the body's id moved.
    expect(srcdoc()).toBe(editableDoc(EMPTY_TITLE, SCRIPTS_0, { css: CSS_2 }));
    expect(unitId(EMPTY_TITLE, 'p')).not.toBe(BODY);
  }

  it('after a saved emptied box, Retry puts the failed edit back in its own box', async () => {
    const s = saves();
    const { update } = renderStage({ editable: true, onCommitText: s.fn });
    await emptyTitleThenFailBodyAndPageBack(s, update);

    fireEvent.click(screen.getByTestId('stage-edit-retry'));
    expect(s.fn).toHaveBeenCalledTimes(3);
    expect(s.fn.mock.calls[2]).toEqual(['slide-0', EMPTY_TITLE.replace('Body zero', 'New body')]);
  });

  it('after a saved emptied box, a saved edit of the box that took its id neither covers nor overwrites the failed edit', async () => {
    const s = saves();
    const { update } = renderStage({ editable: true, onCommitText: s.fn });
    await emptyTitleThenFailBodyAndPageBack(s, update);

    const list = unitId(EMPTY_TITLE, 'ul');
    expect(list).toBe(BODY);
    const listSaved = EMPTY_TITLE.replace('</ul>', '<li>Point c</li></ul>');
    const win = frameWin();
    await start(list, 'list', win);
    await commit(list, LIST_EDIT, win);
    await end(list, win);
    expect(s.fn.mock.calls[2]).toEqual(['slide-0', listSaved]);
    await s.settle(2, { status: 'saved', html: listSaved });
    update({ slides: deck({ 'slide-0': listSaved }) });
    expect(chip()).toHaveTextContent(/^Not saved/);

    fireEvent.click(screen.getByTestId('stage-edit-retry'));
    expect(s.fn).toHaveBeenCalledTimes(4);
    expect(s.fn.mock.calls[3]).toEqual(['slide-0', listSaved.replace('Body zero', 'New body')]);
  });

  // T3-A11 (S13): one live record per slide. Paging away no longer throws away what the stage
  // knows about a slide, so no edit typed there is reverted or forgotten.
  it('(T3-A11 i) paging away and back while a save is in flight: the next save carries the first edit', async () => {
    const s = saves();
    renderStage({ editable: true, onCommitText: s.fn });
    await saveTitle(frameWin());
    expect(s.fn.mock.calls[0]).toEqual(['slide-0', H_TITLE]);

    next();
    prevSlide();
    expect(position()).toHaveTextContent('1 / 3');
    await saveBody(frameWin());
    expect(s.fn.mock.calls[1]).toEqual(['slide-0', H_BOTH]);
  });

  it('(T3-A11 ii) a failed edit stays on screen after paging away and back, and the next box carries it', async () => {
    const s = saves();
    renderStage({ editable: true, onCommitText: s.fn });
    await saveTitle(frameWin());
    await s.settle(0, { status: 'failed' });

    next();
    prevSlide();
    expect(position()).toHaveTextContent('1 / 3');
    expect(srcdoc()).toContain('New title');
    expect(srcdoc()).toContain(`${EDIT_ID_ATTR}="${TITLE}"`);

    await saveBody(frameWin());
    expect(s.fn.mock.calls[1]).toEqual(['slide-0', H_BOTH]);
    await s.settle(1, { status: 'failed' });
    expect(chip()).toHaveTextContent(/^Not saved/);

    fireEvent.click(screen.getByTestId('stage-edit-retry'));
    expect(s.fn).toHaveBeenCalledTimes(3);
    expect(s.fn.mock.calls[2]).toEqual(['slide-0', H_BOTH]);
  });

  it('(T3-A11 iii) failures on two slides: Retry re-sends both', async () => {
    const s = saves();
    renderStage({ editable: true, onCommitText: s.fn });
    await saveTitle(frameWin());
    await s.settle(0, { status: 'failed' });

    next();
    expect(position()).toHaveTextContent('2 / 3');
    const win1 = frameWin();
    await start(TITLE_1, 'text', win1);
    await commit(TITLE_1, 'Fresh title', win1);
    await end(TITLE_1, win1);
    const fresh1 = HTML_1.replace('Title one', 'Fresh title');
    expect(s.fn.mock.calls[1]).toEqual(['slide-1', fresh1]);
    await s.settle(1, { status: 'failed' });
    expect(chip()).toHaveTextContent(/^Not saved/);

    fireEvent.click(screen.getByTestId('stage-edit-retry'));
    expect(s.fn).toHaveBeenCalledTimes(4);
    expect(s.fn.mock.calls.slice(2)).toEqual(
      expect.arrayContaining([
        ['slide-0', H_TITLE],
        ['slide-1', fresh1],
      ]),
    );
    expect(chip()).toHaveTextContent(/^Saving…$/);
    expect(retry()).toBeNull();
  });

  it('(T3-A11 iv) a commit that lands after paging away shows when paging back', async () => {
    const s = saves();
    renderStage({ editable: true, onCommitText: s.fn });
    const slide0Frame = frame();
    const oldWin = frameWin();
    await start(TITLE, 'text', oldWin);

    next();
    expect(position()).toHaveTextContent('2 / 3');
    const slide1Frame = frame();
    await commit(TITLE, 'New title', oldWin);
    await end(TITLE, oldWin);
    expect(s.fn.mock.calls[0]).toEqual(['slide-0', H_TITLE]);
    await s.settle(0, { status: 'saved', html: H_TITLE });

    prevSlide();
    expect(position()).toHaveTextContent('1 / 3');
    expect(srcdoc()).toContain('New title');
    expect(frame()).not.toBe(slide0Frame);
    expect(frame()).not.toBe(slide1Frame);
  });

  // S13 readings. A box whose frame left the screen never counts as open again, even when its
  // slide's record comes back, so it cannot block paging.
  it('a box left open by paging away never blocks paging when its slide comes back', async () => {
    renderStage({ editable: true, onCommitText: saves().fn });
    await start(TITLE, 'text', frameWin()); // its commit and end never arrive
    next();
    prevSlide();
    expect(position()).toHaveTextContent('1 / 3');
    await key('ArrowRight', frameWin());
    expect(position()).toHaveTextContent('2 / 3');
  });

  // S13.4/S13.5: a rejected save drops its slide's record even off screen, so Retry of an older
  // failure on that slide rebases onto the deck's html and never resubmits the refused text.
  it('Retry with no record left for the failed slide rebases onto the deck html', async () => {
    const s = saves();
    const { update } = renderStage({ editable: true, onCommitText: s.fn });
    await saveTitle(frameWin());
    await s.settle(0, { status: 'failed' });
    await saveBody(frameWin());
    expect(s.fn.mock.calls[1]).toEqual(['slide-0', H_BOTH]);

    next();
    await s.settle(1, { status: 'rejected' });
    const agent = HTML_0.replace('Body zero', 'Agent body');
    update({ slides: deck({ 'slide-0': agent }) });
    expect(chip()).toHaveTextContent(/^Not saved/);

    fireEvent.click(screen.getByTestId('stage-edit-retry'));
    expect(s.fn).toHaveBeenCalledTimes(3);
    expect(s.fn.mock.calls[2]).toEqual(['slide-0', agent.replace('Title zero', 'New title')]);
  });

  // S13.6 as ruled: Retry leaves a unit to a later in-flight save only when that save came from
  // the record Retry rebases onto (which then already holds the newer edit).
  it('Retry skips a unit only for an in-flight save from its rebase base', async () => {
    const s = saves();
    const { update } = renderStage({ editable: true, onCommitText: s.fn });
    await failTitleThenRebuildRecord(s, update);
    const win = frameWin();
    await start(TITLE, 'text', win);
    await commit(TITLE, 'Newer title', win);
    await end(TITLE, win);
    expect(s.fn.mock.calls[1]).toEqual(['slide-0', NEWER]);

    // Rebuilt again, from the deck's html, while that save is in flight.
    update({ css: `${CSS_2} p { margin: 0; }` });
    fireEvent.click(screen.getByTestId('stage-edit-retry'));
    expect(s.fn).toHaveBeenCalledTimes(3);
    expect(s.fn.mock.calls[2]).toEqual(['slide-0', H_TITLE]);
  });

  // S13.1 + S11.3: a slide that left the deck loses its record, and Retry sends its failed
  // payload unchanged (the viewer reports the removal).
  it('Retry for a slide that left the deck sends the failed payload unchanged', async () => {
    const s = saves();
    const { update } = renderStage({ editable: true, onCommitText: s.fn });
    await saveTitle(frameWin());
    await s.settle(0, { status: 'failed' });
    await saveBody(frameWin()); // the slide's record now holds the body too
    next();
    update({ slides: deck().filter((sl) => sl.slide_id !== 'slide-0') });
    expect(chip()).toHaveTextContent(/^Not saved/);

    fireEvent.click(screen.getByTestId('stage-edit-retry'));
    expect(s.fn).toHaveBeenCalledTimes(3);
    expect(s.fn.mock.calls[2]).toEqual(['slide-0', H_TITLE]);
  });

  // Final review F6: unit edits are keyed by element path, and an AI turn can rework the slide
  // while "Not saved" shows. A rebase writes a failed edit only into a box that still holds what
  // it held when the edit was typed, or already holds the edit. Any other edit is written
  // nowhere, and the stage reports it (onRetryConflict) so the viewer can tell the user.
  describe('F6: Retry rebases a failed edit only onto its unchanged box', () => {
    const OTHER_P = HTML_0.replace('<p>Body zero</p>', '<p>Agent paragraph</p>');
    const NO_P = HTML_0.replace('<p>Body zero</p>', '');
    const AGENT_TITLE = HTML_0.replace('Title zero', 'Agent title');

    function renderWithConflicts() {
      const s = saves();
      const onRetryConflict = vi.fn<(slideId: string) => void>();
      const { update } = renderStage({ editable: true, onCommitText: s.fn, onRetryConflict });
      return { s, onRetryConflict, update };
    }

    async function failBody(s: ReturnType<typeof saves>) {
      await saveBody(frameWin());
      expect(s.fn.mock.calls[0]).toEqual(['slide-0', H_BODY]);
      await s.settle(0, { status: 'failed' });
      expect(chip()).toHaveTextContent(/^Not saved/);
    }

    const sentBody = (s: ReturnType<typeof saves>) =>
      s.fn.mock.calls.slice(1).some(([, html]) => html.includes('New body'));

    it('the <p> at that path now holds other text: Retry writes nothing into it and reports the slide', async () => {
      const { s, onRetryConflict, update } = renderWithConflicts();
      await failBody(s);
      update({ slides: deck({ 'slide-0': OTHER_P }) });
      expect(srcdoc()).toBe(editableDoc(OTHER_P, SCRIPTS_0));

      fireEvent.click(screen.getByTestId('stage-edit-retry'));
      expect(s.fn).toHaveBeenCalledTimes(1);
      expect(sentBody(s)).toBe(false);
      expect(onRetryConflict).toHaveBeenCalledTimes(1);
      expect(onRetryConflict).toHaveBeenCalledWith('slide-0');
      // Told through the viewer, so no stale Retry stays behind.
      expect(chip()).toBeNull();
      expect(retry()).toBeNull();
    });

    it('the <p> is gone: Retry writes nothing and reports the slide', async () => {
      const { s, onRetryConflict, update } = renderWithConflicts();
      await failBody(s);
      update({ slides: deck({ 'slide-0': NO_P }) });

      fireEvent.click(screen.getByTestId('stage-edit-retry'));
      expect(s.fn).toHaveBeenCalledTimes(1);
      expect(onRetryConflict).toHaveBeenCalledWith('slide-0');
      expect(chip()).toBeNull();
    });

    it('the box is unchanged (only another box changed): Retry still rebases and saves, and reports nothing', async () => {
      const { s, onRetryConflict, update } = renderWithConflicts();
      await failBody(s);
      update({ slides: deck({ 'slide-0': AGENT_TITLE }) });

      fireEvent.click(screen.getByTestId('stage-edit-retry'));
      expect(s.fn).toHaveBeenCalledTimes(2);
      expect(s.fn.mock.calls[1]).toEqual(['slide-0', AGENT_TITLE.replace('Body zero', 'New body')]);
      expect(onRetryConflict).not.toHaveBeenCalled();
      expect(chip()).toHaveTextContent(/^Saving…$/);
    });

    it('a box that already holds the failed edit counts as applied: nothing to send, nothing to report', async () => {
      const { s, onRetryConflict, update } = renderWithConflicts();
      await failBody(s);
      // The save did land after all (the answer was lost), and someone retitled the slide since.
      update({ slides: deck({ 'slide-0': AGENT_TITLE.replace('Body zero', 'New body') }) });

      fireEvent.click(screen.getByTestId('stage-edit-retry'));
      expect(s.fn).toHaveBeenCalledTimes(1);
      expect(onRetryConflict).not.toHaveBeenCalled();
      expect(chip()).toBeNull();
    });

    it('one box changed and one did not: Retry sends the unchanged box\'s edit and reports the slide once', async () => {
      const { s, onRetryConflict, update } = renderWithConflicts();
      const win = frameWin();
      await saveTitle(win);
      await saveBody(win);
      expect(s.fn.mock.calls[1]).toEqual(['slide-0', H_BOTH]);
      await s.settle(0, { status: 'failed' });
      await s.settle(1, { status: 'failed' });
      const agentBody = HTML_0.replace('Body zero', 'Agent body');
      update({ slides: deck({ 'slide-0': agentBody }) });

      fireEvent.click(screen.getByTestId('stage-edit-retry'));
      expect(s.fn).toHaveBeenCalledTimes(3);
      expect(s.fn.mock.calls[2]).toEqual(['slide-0', agentBody.replace('Title zero', 'New title')]);
      expect(onRetryConflict).toHaveBeenCalledTimes(1);
      expect(onRetryConflict).toHaveBeenCalledWith('slide-0');
    });

    it('rebased onto the deck html (no record left): a changed box is not written and is reported', async () => {
      const { s, onRetryConflict, update } = renderWithConflicts();
      await saveTitle(frameWin());
      await s.settle(0, { status: 'failed' });
      await saveBody(frameWin());
      next();
      await s.settle(1, { status: 'rejected' });
      update({ slides: deck({ 'slide-0': AGENT_TITLE }) });

      fireEvent.click(screen.getByTestId('stage-edit-retry'));
      expect(s.fn).toHaveBeenCalledTimes(2);
      expect(onRetryConflict).toHaveBeenCalledWith('slide-0');
      expect(chip()).toBeNull();
    });

    it('a box retyped twice before Retry: the deck may hold either the original or the first retype', async () => {
      const { s, onRetryConflict, update } = renderWithConflicts();
      const win = frameWin();
      await saveBody(win); // 'New body', fails
      await s.settle(0, { status: 'failed' });
      await start(BODY, 'text', win);
      await commit(BODY, 'Newest body', win); // fails too, from the same record
      await end(BODY, win);
      await s.settle(1, { status: 'failed' });
      // The record is rebuilt from the deck, which never got either save.
      update({ css: CSS_2 });

      fireEvent.click(screen.getByTestId('stage-edit-retry'));
      expect(s.fn).toHaveBeenCalledTimes(3);
      expect(s.fn.mock.calls[2]).toEqual(['slide-0', HTML_0.replace('Body zero', 'Newest body')]);
      expect(onRetryConflict).not.toHaveBeenCalled();
    });
  });

  // Final review F13: whatever shape Retry takes, what it sends carries no edit annotations.
  describe('F13: no Retry shape sends data-tellr-edit', () => {
    const annotationFree = (s: ReturnType<typeof saves>) => {
      for (const [, html] of s.fn.mock.calls) {
        expect(html).not.toContain('data-tellr-edit');
        expect(html).not.toContain(EDIT_KIND_ATTR);
      }
    };

    it('same record', async () => {
      const s = saves();
      renderStage({ editable: true, onCommitText: s.fn });
      await saveTitle(frameWin());
      await s.settle(0, { status: 'failed' });
      fireEvent.click(screen.getByTestId('stage-edit-retry'));
      expect(s.fn).toHaveBeenCalledTimes(2);
      annotationFree(s);
    });

    it("rebased onto the slide's current record", async () => {
      const s = saves();
      const { update } = renderStage({ editable: true, onCommitText: s.fn });
      await failTitleThenRebuildRecord(s, update);
      fireEvent.click(screen.getByTestId('stage-edit-retry'));
      expect(s.fn).toHaveBeenCalledTimes(2);
      annotationFree(s);
    });

    it("rebased onto the deck's html", async () => {
      const s = saves();
      const { update } = renderStage({ editable: true, onCommitText: s.fn });
      await saveTitle(frameWin());
      await s.settle(0, { status: 'failed' });
      await saveBody(frameWin());
      next();
      await s.settle(1, { status: 'rejected' });
      update({ slides: deck({ 'slide-0': HTML_0.replace('Body zero', 'Agent body') }) });
      fireEvent.click(screen.getByTestId('stage-edit-retry'));
      expect(s.fn).toHaveBeenCalledTimes(3);
      annotationFree(s);
    });

    it('slide gone', async () => {
      const s = saves();
      const { update } = renderStage({ editable: true, onCommitText: s.fn });
      await saveTitle(frameWin());
      await s.settle(0, { status: 'failed' });
      next();
      update({ slides: deck().filter((sl) => sl.slide_id !== 'slide-0') });
      fireEvent.click(screen.getByTestId('stage-edit-retry'));
      expect(s.fn).toHaveBeenCalledTimes(2);
      annotationFree(s);
    });
  });

  // Re-review 2 (S13.2, S13.7): the read-only document shows the deck's html, but once editing
  // returns, the reused record's document carries every box committed on it, saved or not.
  it('editing switched off and back on shows the slide with its unsaved edit', async () => {
    const s = saves();
    const { update } = renderStage({ editable: true, onCommitText: s.fn });
    await saveTitle(frameWin());
    await s.settle(0, { status: 'failed' });

    update({ editable: false });
    expect(srcdoc()).toBe(todayDoc(HTML_0, SCRIPTS_0));
    update({ editable: true });
    expect(srcdoc()).toBe(editableDoc(H_TITLE, SCRIPTS_0));

    await saveBody(frameWin());
    expect(s.fn.mock.calls[1]).toEqual(['slide-0', H_BOTH]);
  });

  // Re-review 2 (R7): a rebased Retry also reaches a box whose frame was paged away, so that
  // box's late commit carries the retried edit instead of writing over it.
  it('a rebased Retry reaches a box left open by paging away: its late commit keeps the retried edit', async () => {
    const s = saves();
    const { update } = renderStage({ editable: true, onCommitText: s.fn });
    await failTitleThenRebuildRecord(s, update);
    const win = frameWin();
    await start(BODY, 'text', win);
    next();
    expect(position()).toHaveTextContent('2 / 3');

    fireEvent.click(screen.getByTestId('stage-edit-retry'));
    expect(s.fn.mock.calls[1]).toEqual(['slide-0', H_TITLE]);
    await commit(BODY, 'New body', win);
    await end(BODY, win);
    expect(s.fn.mock.calls[2]).toEqual(['slide-0', H_BOTH]);

    prevSlide();
    expect(srcdoc()).toBe(editableDoc(H_BOTH, SCRIPTS_0, { css: CSS_2 }));
  });

  // Re-review 2 (R6): a rejected save closes a box on its record even after paging away, so that
  // box's late commit never resubmits the refused text from its base.
  it('a rejected save off screen: a late commit from its slide never resubmits the refused text', async () => {
    const s = saves();
    renderStage({ editable: true, onCommitText: s.fn });
    const win = frameWin();
    await saveBody(win);
    expect(s.fn.mock.calls[0]).toEqual(['slide-0', H_BODY]);
    await start(TITLE, 'text', win);
    next();
    await s.settle(0, { status: 'rejected' });

    await commit(TITLE, 'New title', win);
    await end(TITLE, win);
    expect(s.fn.mock.calls.slice(1).some(([, html]) => html.includes('>New body<'))).toBe(false);
  });
});

// ── paging ───────────────────────────────────────────────────────────────────

describe('SlideStage paging', () => {
  it.each([
    ['ArrowRight', 1, 2],
    ['ArrowDown', 1, 2],
    ['PageDown', 1, 2],
    ['ArrowLeft', 2, 1],
    ['ArrowUp', 2, 1],
    ['PageUp', 2, 1],
    ['Home', 3, 1],
    ['End', 1, 3],
  ] as const)('edit-key pages with the viewer key map: %s from slide %i to slide %i', async (k, from, to) => {
    renderStage({ editable: true, onCommitText: saves().fn });
    for (let i = 1; i < from; i++) next();
    expect(position()).toHaveTextContent(`${from} / 3`);
    await key(k, frameWin());
    expect(position()).toHaveTextContent(`${to} / 3`);
  });

  it('edit-key with a non-paging key, or from another source, does not page', async () => {
    renderStage({ editable: true, onCommitText: saves().fn });
    for (const k of ['a', 'Enter', 'Escape', ' ', 'Tab']) await key(k, frameWin());
    await key('ArrowRight', window);
    await key('ArrowRight', null);
    expect(position()).toHaveTextContent('1 / 3');
    await key('ArrowRight', frameWin());
    expect(position()).toHaveTextContent('2 / 3');
  });

  it('edit-wheel pages once per cooldown, through the stage threshold', async () => {
    useClock();
    renderStage({ editable: true, onCommitText: saves().fn });
    await wheel(10, frameWin());
    expect(position()).toHaveTextContent('2 / 3');
    await wheel(10, frameWin());
    expect(position()).toHaveTextContent('2 / 3');
    advance(349);
    await wheel(10, frameWin());
    expect(position()).toHaveTextContent('2 / 3');
    advance(1);
    await wheel(10, frameWin());
    expect(position()).toHaveTextContent('3 / 3');

    advance(400);
    await wheel(-10, frameWin());
    expect(position()).toHaveTextContent('2 / 3');
    advance(400);
    await wheel(1, frameWin()); // below the threshold
    await wheel(-10, window); // another source
    expect(position()).toHaveTextContent('2 / 3');
    await wheel(-10, frameWin());
    expect(position()).toHaveTextContent('1 / 3');
  });

  it('an edit-wheel and a stage wheel share one cooldown', async () => {
    useClock();
    renderStage({ editable: true, onCommitText: saves().fn });
    await wheel(10, frameWin());
    expect(position()).toHaveTextContent('2 / 3');
    fireEvent.wheel(stage(), { deltaY: 10 });
    expect(position()).toHaveTextContent('2 / 3');
    advance(350);
    fireEvent.wheel(stage(), { deltaY: 10 });
    expect(position()).toHaveTextContent('3 / 3');
    await wheel(-10, frameWin());
    expect(position()).toHaveTextContent('3 / 3');
  });

  it('stage wheel does nothing while editing', async () => {
    useClock();
    renderStage({ editable: true, onCommitText: saves().fn });
    const win = frameWin();
    await start(TITLE, 'text', win);
    fireEvent.wheel(stage(), { deltaY: 10 });
    expect(position()).toHaveTextContent('1 / 3');

    await end(TITLE, win);
    advance(400);
    fireEvent.wheel(stage(), { deltaY: 10 });
    expect(position()).toHaveTextContent('2 / 3');
  });

  it('edit-key and edit-wheel do not page while a box is open', async () => {
    useClock();
    renderStage({ editable: true, onCommitText: saves().fn });
    const win = frameWin();
    await start(TITLE, 'text', win);
    await key('ArrowRight', win);
    await wheel(10, win);
    expect(position()).toHaveTextContent('1 / 3');

    await end(TITLE, win);
    advance(400);
    await key('ArrowRight', win);
    expect(position()).toHaveTextContent('2 / 3');
  });

  it('not editable: edit-key and edit-wheel from the frame do not page', async () => {
    useClock();
    renderStage({ editable: false, onCommitText: saves().fn });
    await key('ArrowRight', frameWin());
    await wheel(10, frameWin());
    expect(position()).toHaveTextContent('1 / 3');
    // The read-only stage still pages on its own wheel, as today.
    fireEvent.wheel(stage(), { deltaY: 10 });
    expect(position()).toHaveTextContent('2 / 3');
  });
});

// ── focus ────────────────────────────────────────────────────────────────────

describe('SlideStage focus', () => {
  it("Escape's edit-end returns focus to the stage root", async () => {
    renderStage({ editable: true, onCommitText: saves().fn });
    const win = frameWin();
    frame().focus();
    expect(document.activeElement).toBe(frame());
    await start(TITLE, 'text', win);
    await cancel(TITLE, win);
    await end(TITLE, win);
    expect(document.activeElement).toBe(stage());
  });

  it("a commit's edit-end leaves focus where it is", async () => {
    renderStage({ editable: true, onCommitText: saves().fn });
    const win = frameWin();
    chatInput().focus();
    await start(TITLE, 'text', win);
    await commit(TITLE, 'New title', win);
    await end(TITLE, win);
    expect(document.activeElement).toBe(chatInput());

    // An Escape whose focus already left the frame leaves it where it went.
    await start(BODY, 'text', win);
    await cancel(BODY, win);
    await end(BODY, win);
    expect(document.activeElement).toBe(chatInput());
  });

  it.each([
    ['after a commit', true],
    ['with no change', false],
  ] as const)('edit-end then edit-start keeps the frame focused (%s)', async (_label, changed) => {
    renderStage({ editable: true, onCommitText: saves().fn });
    const win = frameWin();
    frame().focus();
    await start(TITLE, 'text', win);
    if (changed) await commit(TITLE, 'New title', win);
    await end(TITLE, win);
    await start(BODY, 'text', win);
    expect(document.activeElement).toBe(frame());
  });

  it('editable turning false mid-edit focuses the stage root and keeps the editable document until edit-end', async () => {
    useClock();
    const s = saves();
    const { update } = renderStage({ editable: true, onCommitText: s.fn });
    const win = frameWin();
    const editableSrc = srcdoc();
    expect(editableSrc).toBe(editableDoc(HTML_0, SCRIPTS_0));
    frame().focus();
    await start(TITLE, 'text', win);
    await select(TITLE, RECT, win);
    expect(bar()).not.toBeNull();

    update({ editable: false });
    expect(document.activeElement).toBe(stage());
    expect(srcdoc()).toBe(editableSrc);
    expect(frame().style.pointerEvents).toBe('none');
    expect(bar()).toBeNull();

    // In the grace window no bar shows and no new box opens...
    await select(TITLE, RECT, win);
    expect(bar()).toBeNull();
    await start(BODY, 'text', win);
    // ...but the open box still saves.
    await commit(TITLE, 'New title', win);
    expect(s.fn.mock.calls).toEqual([['slide-0', H_TITLE]]);
    expect(srcdoc()).toBe(editableSrc);

    await end(TITLE, win);
    expect(srcdoc()).toBe(todayDoc(HTML_0, SCRIPTS_0));
  });

  it("if edit-end never comes, the stage switches to today's document after 1000 ms and closes the session", async () => {
    useClock();
    const { update } = renderStage({ editable: true, onCommitText: saves().fn });
    const win = frameWin();
    const editableSrc = srcdoc();
    expect(editableSrc).toBe(editableDoc(HTML_0, SCRIPTS_0));
    frame().focus();
    await start(TITLE, 'text', win);
    await select(TITLE, RECT, win);
    expect(bar()).not.toBeNull();

    update({ editable: false });
    advance(999);
    expect(srcdoc()).toBe(editableSrc);
    advance(1);
    expect(srcdoc()).toBe(todayDoc(HTML_0, SCRIPTS_0));
    expect(bar()).toBeNull();

    fireEvent.wheel(stage(), { deltaY: 10 });
    expect(position()).toHaveTextContent('2 / 3');
  });

  it('losing editability while the frame holds focus moves focus to the stage root', () => {
    const { update } = renderStage({ editable: true, onCommitText: saves().fn });
    frame().focus();
    expect(document.activeElement).toBe(frame());
    update({ editable: false });
    expect(document.activeElement).toBe(stage());
    expect(srcdoc()).toBe(todayDoc(HTML_0, SCRIPTS_0));
    expect(frame().style.pointerEvents).toBe('none');
  });

  it('losing editability while focus is outside the stage leaves it there', () => {
    const { update } = renderStage({ editable: true, onCommitText: saves().fn });
    chatInput().focus();
    update({ editable: false });
    expect(document.activeElement).toBe(chatInput());
  });
});

// ── format bar ───────────────────────────────────────────────────────────────

describe('SlideStage format bar', () => {
  it('selection shows the format bar; Bold posts tellr:edit-format to the frame', async () => {
    renderStage({ editable: true, onCommitText: saves().fn });
    const win = frameWin();
    const postSpy = vi.spyOn(win, 'postMessage');
    await start(TITLE, 'text', win);
    expect(bar()).toBeNull();

    await select(TITLE, RECT, win, { bold: true, italic: false, underline: true });
    expect(bar()).not.toBeNull();
    const bold = screen.getByRole('button', { name: 'Bold' });
    const italic = screen.getByRole('button', { name: 'Italic' });
    const underline = screen.getByRole('button', { name: 'Underline' });
    expect(bold).toBe(screen.getByTestId('format-bold'));
    expect(italic).toBe(screen.getByTestId('format-italic'));
    expect(underline).toBe(screen.getByTestId('format-underline'));
    expect(bold).toHaveAttribute('aria-pressed', 'true');
    expect(italic).toHaveAttribute('aria-pressed', 'false');
    expect(underline).toHaveAttribute('aria-pressed', 'true');

    press(bold);
    press(italic);
    press(underline);
    expect(postSpy.mock.calls).toEqual([
      [{ type: 'tellr:edit-format', command: 'bold' }, '*'],
      [{ type: 'tellr:edit-format', command: 'italic' }, '*'],
      [{ type: 'tellr:edit-format', command: 'underline' }, '*'],
    ]);

    // Fresh marks from the bridge update the pressed state.
    await select(TITLE, RECT, win, { bold: false, italic: true, underline: false });
    expect(screen.getByTestId('format-bold')).toHaveAttribute('aria-pressed', 'false');
    expect(screen.getByTestId('format-italic')).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByTestId('format-underline')).toHaveAttribute('aria-pressed', 'false');
  });

  it('the bar shows the size and colour the bridge reports, and offers the deck colours as swatches', async () => {
    renderStage({ editable: true, onCommitText: saves().fn });
    const win = frameWin();
    await start(TITLE, 'text', win);
    await post(
      { type: 'tellr:edit-selection', id: TITLE, rect: RECT, marks: NO_MARKS, style: { color: 'rgb(255, 54, 33)', fontSize: 27.6 } },
      win,
    );
    expect(screen.getByTestId('format-size')).toHaveTextContent('28');
    expect(screen.getByTestId('format-color')).toHaveAttribute('data-color', '#ff3621');
    press(screen.getByTestId('format-color'));
    // CSS colours rgb(1, 2, 3), plus black and white.
    expect(screen.getByTestId('color-swatch-010203')).toBeInTheDocument();
    expect(screen.getByTestId('color-swatch-000000')).toBeInTheDocument();
  });

  it('a size menu holds the box, posts tellr:edit-style for a preset, then resumes', async () => {
    renderStage({ editable: true, onCommitText: saves().fn });
    const win = frameWin();
    const postSpy = vi.spyOn(win, 'postMessage');
    await start(TITLE, 'text', win);
    await select(TITLE, RECT, win);
    press(screen.getByTestId('format-size'));
    press(screen.getByTestId('format-size-option-40'));
    expect(postSpy.mock.calls).toEqual([
      [{ type: 'tellr:edit-hold', seq: expect.any(Number) }, '*'],
      [{ type: 'tellr:edit-style', property: 'font-size', value: '40px' }, '*'],
      [{ type: 'tellr:edit-resume' }, '*'],
    ]);
  });

  it("a menu's text fields stay disabled until the frame answers this hold (tellr:edit-held, same seq)", async () => {
    renderStage({ editable: true, onCommitText: saves().fn });
    const win = frameWin();
    const postSpy = vi.spyOn(win, 'postMessage');
    const lastHoldSeq = () =>
      (postSpy.mock.calls.map((c) => c[0] as { type: string; seq?: number }).filter((m) => m.type === 'tellr:edit-hold').at(-1)!
        .seq as number);
    await start(TITLE, 'text', win);
    await select(TITLE, RECT, win);
    press(screen.getByTestId('format-color'));
    const first = lastHoldSeq();
    expect(screen.getByTestId('color-hex-input')).toBeDisabled();
    expect(screen.getByTestId('color-alpha-input')).toBeDisabled();
    await post({ type: 'tellr:edit-held', id: TITLE, seq: first }, window); // not from the frame
    await post({ type: 'tellr:edit-held', id: 'nope', seq: first }, win); // not the open box
    await post({ type: 'tellr:edit-held', id: TITLE, seq: first + 7 }, win); // not this hold
    expect(screen.getByTestId('color-hex-input')).toBeDisabled();
    await post({ type: 'tellr:edit-held', id: TITLE, seq: first }, win);
    expect(screen.getByTestId('color-hex-input')).toBeEnabled();
    expect(screen.getByTestId('color-alpha-input')).toBeEnabled();

    // Closing the menu ends the hold: a reopened menu waits for its own answer, and a late
    // answer to the first hold does not count.
    fireEvent.keyDown(screen.getByTestId('color-hex-input'), { key: 'Escape' });
    press(screen.getByTestId('format-size'));
    const second = lastHoldSeq();
    expect(second).not.toBe(first);
    expect(screen.getByTestId('format-size-input')).toBeDisabled();
    await post({ type: 'tellr:edit-held', id: TITLE, seq: first }, win);
    expect(screen.getByTestId('format-size-input')).toBeDisabled();
    await post({ type: 'tellr:edit-held', id: TITLE, seq: second }, win);
    expect(screen.getByTestId('format-size-input')).toBeEnabled();
  });

  it('tellr:edit-dismiss from the frame closes an open menu and resumes the box', async () => {
    renderStage({ editable: true, onCommitText: saves().fn });
    const win = frameWin();
    const postSpy = vi.spyOn(win, 'postMessage');
    await start(TITLE, 'text', win);
    await select(TITLE, RECT, win);
    press(screen.getByTestId('format-color'));
    await post({ type: 'tellr:edit-dismiss', id: 'nope' }, win);
    await post({ type: 'tellr:edit-dismiss', id: TITLE }, window);
    expect(screen.getByTestId('format-color-menu')).toBeInTheDocument();
    await post({ type: 'tellr:edit-dismiss', id: TITLE }, win);
    expect(screen.queryByTestId('format-color-menu')).toBeNull();
    expect(postSpy.mock.calls.map((c) => (c[0] as { type: string }).type)).toEqual([
      'tellr:edit-hold',
      'tellr:edit-resume',
    ]);
  });

  it('switching editing off with a box open tells the box to close and commit', async () => {
    const { update } = renderStage({ editable: true, onCommitText: saves().fn });
    const win = frameWin();
    const postSpy = vi.spyOn(win, 'postMessage');
    await start(TITLE, 'text', win);
    await act(async () => {
      update({ editable: false });
      await flush();
    });
    expect(postSpy.mock.calls).toContainEqual([{ type: 'tellr:edit-exit' }, '*']);
  });

  it('pressing outside the bar with a colour menu open posts tellr:edit-exit before the resume', async () => {
    renderStage({ editable: true, onCommitText: saves().fn });
    const win = frameWin();
    const postSpy = vi.spyOn(win, 'postMessage');
    await start(TITLE, 'text', win);
    await select(TITLE, RECT, win);
    press(screen.getByTestId('format-color'));
    press(screen.getByTestId('color-swatch-010203'));
    await act(async () => {
      fireEvent.pointerDown(screen.getByTestId('stage-position'));
      fireEvent.click(screen.getByTestId('stage-position')); // a real press ends in a click
    });
    expect(postSpy.mock.calls).toEqual([
      [{ type: 'tellr:edit-hold', seq: expect.any(Number) }, '*'],
      [{ type: 'tellr:edit-style', property: 'color', value: '#010203' }, '*'],
      [{ type: 'tellr:edit-exit' }, '*'],
      [{ type: 'tellr:edit-resume' }, '*'],
    ]);
  });

  it('Add bullet shows only for list units', async () => {
    renderStage({ editable: true, onCommitText: saves().fn });
    const win = frameWin();
    const postSpy = vi.spyOn(win, 'postMessage');
    await start(TITLE, 'text', win);
    await select(TITLE, RECT, win);
    expect(bar()).not.toBeNull();
    expect(screen.queryByTestId('format-add-bullet')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Add bullet' })).toBeNull();
    await end(TITLE, win);

    await start(LIST, 'list', win);
    await select(LIST, RECT, win);
    const add = screen.getByRole('button', { name: 'Add bullet' });
    expect(add).toBe(screen.getByTestId('format-add-bullet'));
    press(add);
    expect(postSpy.mock.calls).toEqual([[{ type: 'tellr:edit-format', command: 'addBullet' }, '*']]);
  });

  it('mousedown on a bar button is default-prevented', async () => {
    renderStage({ editable: true, onCommitText: saves().fn });
    const win = frameWin();
    await start(LIST, 'list', win);
    await select(LIST, RECT, win);
    for (const id of ['format-bold', 'format-italic', 'format-underline', 'format-add-bullet']) {
      const button = screen.getByTestId(id);
      const ev = createEvent.mouseDown(button);
      fireEvent(button, ev);
      expect(ev.defaultPrevented, id).toBe(true);
    }
  });

  it("the bar follows the open box: edit-start and edit-end hide it, another unit's selection is ignored", async () => {
    renderStage({ editable: true, onCommitText: saves().fn });
    const win = frameWin();
    await select(TITLE, RECT, win); // no box open
    expect(bar()).toBeNull();
    await start(TITLE, 'text', win);
    await select(BODY, RECT, win); // another unit
    expect(bar()).toBeNull();
    await select(TITLE, RECT, window); // another source
    expect(bar()).toBeNull();
    await select(TITLE, RECT, win);
    expect(bar()).not.toBeNull();

    await start(BODY, 'text', win);
    expect(bar()).toBeNull();
    await select(TITLE, RECT, win); // the replaced box
    expect(bar()).toBeNull();
    await select(BODY, RECT, win);
    expect(bar()).not.toBeNull();
    await end(BODY, win);
    expect(bar()).toBeNull();
  });

  describe('placement at scale 0.5', () => {
    // Viewport boxes. The frame paints 640x360 (1280x720 at 0.5) at (180, 70); the stage root sits
    // at (100, 50). So frameLeft = 80, frameTop = 20, and the bar's left may not pass 800 - 120.
    const STAGE_BOX = { left: 100, top: 50, width: 800, height: 420 };
    const FRAME_BOX = { left: 180, top: 70, width: 640, height: 360 };
    const BAR_BOX = { left: 0, top: 0, width: 120, height: 32 };
    const ZERO = { left: 0, top: 0, width: 0, height: 0 };

    function box(b: { left: number; top: number; width: number; height: number }): DOMRect {
      return {
        ...b,
        x: b.left,
        y: b.top,
        right: b.left + b.width,
        bottom: b.top + b.height,
        toJSON: () => b,
      } as DOMRect;
    }

    beforeEach(() => {
      vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (
        this: Element,
      ) {
        if (this.matches('[data-testid="format-bar"]')) return box(BAR_BOX);
        if (this.matches('[data-testid="slide-stage"]')) return box(STAGE_BOX);
        if (this.matches('[data-testid="slide-stage-frame"]')) return box(FRAME_BOX);
        // The fit box and the scaled wrapper: anything inside the stage that holds the frame.
        if (
          this.closest('[data-testid="slide-stage"]') &&
          this.querySelector('[data-testid="slide-stage-frame"]')
        ) {
          return box(FRAME_BOX);
        }
        return box(ZERO);
      });
    });

    async function openTitle() {
      renderStage({ editable: true, onCommitText: saves().fn });
      expect(frame().style.transform).toBe('scale(0.5)');
      const win = frameWin();
      await start(TITLE, 'text', win);
      return win;
    }

    function placed() {
      const b = bar();
      if (!b) throw new Error('format bar not shown');
      return { left: b.style.left, top: b.style.top };
    }

    it('(a) above the selection: left = frameLeft + x * scale, top = frameTop + y * scale - barHeight - 8', async () => {
      const win = await openTitle();
      await select(TITLE, { x: 200, y: 300, width: 100, height: 40 }, win);
      // 80 + 200 * 0.5 = 180;  20 + 300 * 0.5 - 32 - 8 = 130
      expect(placed()).toEqual({ left: '180px', top: '130px' });

      // At app scale: inside the stage root, with no transformed element between them.
      const b = bar() as HTMLElement;
      expect(stage().contains(b)).toBe(true);
      expect(frame().contains(b)).toBe(false);
      for (let el: HTMLElement | null = b; el && el !== stage(); el = el.parentElement) {
        expect(el.style.transform).toBe('');
      }
    });

    it('(b) below the selection when above would leave the stage: top = frameTop + (y + height) * scale + 8', async () => {
      const win = await openTitle();
      // Above would be 20 + 20 * 0.5 - 40 = -10.
      await select(TITLE, { x: 200, y: 20, width: 100, height: 30 }, win);
      // 20 + (20 + 30) * 0.5 + 8 = 53
      expect(placed()).toEqual({ left: '180px', top: '53px' });
    });

    it('(c) clamped inside the stage horizontally: 0 <= left <= stageWidth - barWidth', async () => {
      const win = await openTitle();
      await select(TITLE, { x: 1250, y: 300, width: 20, height: 40 }, win);
      // 80 + 625 = 705 > 800 - 120
      expect(placed()).toEqual({ left: '680px', top: '130px' });
      await select(TITLE, { x: -400, y: 300, width: 20, height: 40 }, win);
      // 80 - 200 = -120 < 0
      expect(placed()).toEqual({ left: '0px', top: '130px' });
    });

    it('(d) rect: null hides the bar', async () => {
      const win = await openTitle();
      await select(TITLE, RECT, win);
      expect(bar()).not.toBeNull();
      await select(TITLE, null, win);
      expect(bar()).toBeNull();
      await select(TITLE, RECT, win);
      expect(bar()).not.toBeNull();
    });
  });
});

// ── Task 4: onEditingChange (ruling S2, T4-A10) ──────────────────────────────

describe('SlideStage onEditingChange (Task 4, S2, T4-A10)', () => {
  /**
   * The stage under a parent that keeps the reported value in state, as a viewer could. A report
   * made while the stage renders makes React warn "Cannot update a component while rendering a
   * different component": S2 says it is never called during render.
   */
  function EditingHost(props: StageProps & { log: string[] }) {
    const { log, onEditingChange, ...stage } = props;
    const [open, setOpen] = useState(false);
    return (
      <div>
        <span data-testid="editing-open">{String(open)}</span>
        <Harness
          {...stage}
          onEditingChange={(value) => {
            log.push(`editing:${value}`);
            onEditingChange?.(value);
            setOpen(value);
          }}
        />
      </div>
    );
  }

  function renderEditing(initial: Partial<StageProps>, log: string[] = []) {
    const onEditingChange = vi.fn<(open: boolean) => void>();
    let current: StageProps = { slides: deck(), css: CSS, externalScripts: EXT, ...initial };
    const r = render(<EditingHost {...current} log={log} onEditingChange={onEditingChange} />);
    return {
      log,
      onEditingChange,
      update(patch: Partial<StageProps>) {
        current = { ...current, ...patch };
        r.rerender(<EditingHost {...current} log={log} onEditingChange={onEditingChange} />);
      },
    };
  }

  /**
   * The open/close transitions in a log: a repeated report is no transition, and a closed stage
   * saying "false" before any box opened is harmless, so neither is counted.
   */
  function transitions(log: readonly string[]): string[] {
    const out: string[] = [];
    for (const entry of log) {
      if (entry === 'editing:false' && !out.includes('editing:true')) continue;
      if (out[out.length - 1] === entry) continue;
      out.push(entry);
    }
    return out;
  }

  const lastReport = (fn: { mock: { calls: Array<[boolean]> } }) => fn.mock.calls.at(-1)?.[0];

  let consoleError: ReturnType<typeof vi.spyOn>;
  beforeEach(() => {
    consoleError = vi.spyOn(console, 'error');
  });

  function expectNoRenderPhaseReports() {
    const renderPhase = consoleError.mock.calls.filter((args: unknown[]) =>
      args.some((a) => typeof a === 'string' && a.includes('while rendering a different component')),
    );
    expect(renderPhase).toEqual([]);
  }

  it('reports true when an accepted edit-start opens a box and false when edit-end closes it; a refused start reports no open box', async () => {
    const h = renderEditing({ editable: false, onCommitText: saves().fn });
    await start(TITLE, 'text', frameWin()); // refused: the stage is not editable
    h.update({ editable: true });
    await start(TITLE, 'text', window); // refused: another source
    await start(TITLE, 'text', null);
    expect(h.onEditingChange).not.toHaveBeenCalledWith(true);
    expect(screen.getByTestId('editing-open')).toHaveTextContent('false');

    const win = frameWin();
    await start(TITLE, 'text', win);
    expect(lastReport(h.onEditingChange)).toBe(true);
    expect(screen.getByTestId('editing-open')).toHaveTextContent('true');

    await end(TITLE, win);
    expect(lastReport(h.onEditingChange)).toBe(false);
    expect(screen.getByTestId('editing-open')).toHaveTextContent('false');
    expect(transitions(h.log)).toEqual(['editing:true', 'editing:false']);
    expectNoRenderPhaseReports();
  });

  it("a changed box's onCommitText call comes before its false, also when editing is switched off mid-edit", async () => {
    const log: string[] = [];
    const fn = vi.fn<CommitFn>(() => {
      log.push('commit');
      return new Promise<TextCommitResult>(() => undefined);
    });
    const h = renderEditing({ editable: true, onCommitText: fn }, log);
    const win = frameWin();
    await start(TITLE, 'text', win);
    await commit(TITLE, 'New title', win);
    await end(TITLE, win);
    expect(transitions(log)).toEqual(['editing:true', 'commit', 'editing:false']);

    // C5: the box is open when editing is switched off; its commit and end still come through.
    await start(BODY, 'text', win);
    h.update({ editable: false });
    await commit(BODY, 'New body', win);
    await end(BODY, win);
    expect(transitions(log)).toEqual([
      'editing:true',
      'commit',
      'editing:false',
      'editing:true',
      'commit',
      'editing:false',
    ]);
    expect(fn).toHaveBeenCalledTimes(2);
    expectNoRenderPhaseReports();
  });

  it('the C5 cap reports false when the open box never ends', async () => {
    useClock();
    const h = renderEditing({ editable: true, onCommitText: saves().fn });
    const win = frameWin();
    await start(TITLE, 'text', win);
    expect(lastReport(h.onEditingChange)).toBe(true);

    h.update({ editable: false });
    advance(999);
    expect(lastReport(h.onEditingChange)).toBe(true);
    advance(1);
    expect(lastReport(h.onEditingChange)).toBe(false);
    expect(transitions(h.log)).toEqual(['editing:true', 'editing:false']);
  });

  it('the close after a rejected save reports false', async () => {
    const s = saves();
    const h = renderEditing({ editable: true, onCommitText: s.fn });
    const win = frameWin();
    await start(TITLE, 'text', win);
    await commit(TITLE, 'Refused title', win);
    await end(TITLE, win);
    // A second box opens on the same slide while the first save is still out.
    await start(BODY, 'text', win);
    expect(lastReport(h.onEditingChange)).toBe(true);

    // C6: the refusal drops the slide's record, which closes the box built on it.
    await s.settle(0, { status: 'rejected' });
    expect(lastReport(h.onEditingChange)).toBe(false);
    expect(screen.getByTestId('editing-open')).toHaveTextContent('false');
    expect(transitions(h.log)).toEqual(['editing:true', 'editing:false', 'editing:true', 'editing:false']);
  });
});

// Final review F5: typing, keys and wheel inside the editable frame never reach the parent
// window, so the idle-lock release would count five minutes of editing as idle. The stage
// reports every message it accepts from its own frame as activity.
describe('SlideStage onActivity (final review F5)', () => {
  it('an accepted tellr:edit-selection calls onActivity; the same message from another source does not', async () => {
    const onActivity = vi.fn<() => void>();
    renderStage({ editable: true, onCommitText: saves().fn, onActivity });
    const win = frameWin();
    await start(TITLE, 'text', win);
    onActivity.mockClear();

    await select(TITLE, RECT, window);
    await select(TITLE, RECT, null);
    expect(onActivity).not.toHaveBeenCalled();

    await select(TITLE, RECT, win);
    expect(onActivity).toHaveBeenCalledTimes(1);
  });

  it('start, selection, key, wheel, commit, cancel and end each count once; edit-ready, refused and foreign messages do not', async () => {
    const onActivity = vi.fn<() => void>();
    const { update } = renderStage({ editable: true, onCommitText: saves().fn, onActivity });
    const win = frameWin();

    await post({ type: 'tellr:edit-ready', unitCount: 4 }, win);
    expect(onActivity).not.toHaveBeenCalled();

    await key('x', win);
    await wheel(1, win); // under the threshold: no page, still activity
    expect(onActivity).toHaveBeenCalledTimes(2);

    await start(TITLE, 'text', win);
    await select(TITLE, RECT, win);
    await commit(TITLE, 'New title', win);
    await cancel(TITLE, win);
    await end(TITLE, win);
    expect(onActivity).toHaveBeenCalledTimes(7);

    // Not the open box's window or id, another source, or not editable: refused, so no activity.
    await commit(TITLE, 'Again', win); // no session open any more
    await key('x', window);
    await post({ type: 'tellr:edit-key', key: 'x' }, win); // malformed
    update({ editable: false });
    await key('x', win);
    await start(TITLE, 'text', win);
    expect(onActivity).toHaveBeenCalledTimes(7);
  });

  it('is never called while the stage renders', async () => {
    const consoleError = vi.spyOn(console, 'error');
    function ActivityHost() {
      const [count, setCount] = useState(0);
      return (
        <div>
          <span data-testid="activity-count">{count}</span>
          <Harness
            slides={deck()}
            css={CSS}
            externalScripts={EXT}
            editable
            onCommitText={saves().fn}
            onActivity={() => setCount((n) => n + 1)}
          />
        </div>
      );
    }
    render(<ActivityHost />);
    const win = frameWin();
    await start(TITLE, 'text', win);
    await select(TITLE, RECT, win);
    expect(screen.getByTestId('activity-count')).toHaveTextContent('2');
    const renderPhase = consoleError.mock.calls.filter((args: unknown[]) =>
      args.some((a) => typeof a === 'string' && a.includes('while rendering a different component')),
    );
    expect(renderPhase).toEqual([]);
  });
});

// ── Ask Tellr (Task 7) ───────────────────────────────────────────────────────
//
// Contract: task-7-brief.md Step 1 as refined by the supervisor's rulings Y1–Y8
// (task-7-rulings.md), PLAN-CORRECTIONS C33–C35 and the Task 6 addendum. Each test names what it
// pins.
//
// Harness, beyond the file header's:
//   - tellr:edit-point and tellr:edit-ready are simulated like every other bridge message.
//   - A frame's point ids are read from the stage's own srcdoc (frameId), never hard-coded. Every
//     expected description is the literal the pointing rules give (path, lowercase tag, label,
//     rendered text; the fixture sanity test checks them against pointing.ts), so a stage that
//     describes another element than the one with that id fails.
//   - Raw commit HTML carries the frame's live point ids, as the bridge sends it (it strips only
//     data-tellr-pointed-on). A bullet made with Enter carries a copy of its source bullet's id (M4).
//   - The input is typed with fireEvent.change and sent with a keydown Enter on the input itself;
//     no form submission is simulated. Escape on the stage root is a keydown whose target is the
//     root.

const ASK_0 =
  '<div class="slide"><h1>Quarterly review</h1><p>Revenue grew 12%</p><ul><li>One</li><li>Two</li><li>Three</li></ul></div>';
/** ASK_0 after an AI turn reworked it: the p became a KPI box, and bullet Two changed. */
const ASK_0_REWORKED =
  '<div class="slide"><h1>Quarterly review</h1><div class="kpi"><div>12%</div></div>' +
  '<ul><li>One</li><li>Two, revised</li><li>Three</li></ul></div>';

const D_H1: PointedElement = { path: '0.0', tag: 'h1', label: 'Title', text: 'Quarterly review', name: 'Quarterly review' };
const D_P: PointedElement = { path: '0.1', tag: 'p', label: 'Text', text: 'Revenue grew 12%', name: 'Revenue grew 12%' };
const D_THREE: PointedElement = { path: '0.2.2', tag: 'li', label: 'Text', text: 'Three', name: 'Three' };
const D_TITLE_1: PointedElement = { path: '0.0', tag: 'h1', label: 'Title', text: 'Title one', name: 'Title one' };

const ASK_TITLE = unitId(ASK_0, 'h1');
const ASK_LIST = unitId(ASK_0, 'ul');

/** A deck whose first slide is ASK_0 (slides 2 and 3 as in the rest of this file). */
const askDeck = (htmlById: Record<string, string> = {}) => deck({ 'slide-0': ASK_0, ...htmlById });

/** The editable stage document of a stage with onAsk: point annotations on the unit annotations. */
function pointedDoc(html: string, scripts: string, o: DocInputs = {}): string {
  return buildSlideDocument(annotatePointables(annotateEditableUnits(html).html).html, {
    css: o.css ?? CSS,
    externalScripts: o.externalScripts ?? EXT,
    scripts,
    extraHeadStyle: reset,
    includeEditBridge: true,
  });
}

/** `selector`'s point id in a body-context parse of `html`, or null. */
function idIn(html: string, selector: string): string | null {
  const doc = new DOMParser().parseFromString('<!DOCTYPE html><body>' + html, 'text/html');
  return doc.body.querySelector(selector)?.getAttribute(POINT_ID_ATTR) ?? null;
}

/** The document the stage's frame was mounted with. */
function frameDoc(): Document {
  return new DOMParser().parseFromString(srcdoc() ?? '', 'text/html');
}

/** The point id the stage's frame document gives the element `selector` finds. */
function frameId(selector: string): string {
  const id = frameDoc().querySelector(selector)?.getAttribute(POINT_ID_ATTR);
  if (id == null) throw new Error(`the stage's frame document has no ${POINT_ID_ATTR} on ${selector}`);
  return id;
}

type AskFn = (message: string, elements: PointedElement[]) => void;

interface AskProps extends StageProps {
  /** Task 7: Ask Tellr. Without it the stage behaves exactly as before (Y1). */
  onAsk?: AskFn;
}

function AskHarness(props: AskProps) {
  return (
    <div>
      <textarea aria-label="Chat input" />
      <ViewerProvider slideCount={props.slides.length}>
        <SlideStage {...props} />
      </ViewerProvider>
    </div>
  );
}

/** An editable stage with onAsk on askDeck(), unless `initial` says otherwise. */
function renderAsk(initial: Partial<AskProps> = {}) {
  let current: AskProps = {
    slides: askDeck(),
    css: CSS,
    externalScripts: EXT,
    editable: true,
    onCommitText: saves().fn,
    onAsk: vi.fn<AskFn>(),
    ...initial,
  };
  const r = render(<AskHarness {...current} />);
  return {
    onAsk: current.onAsk as Mock<AskFn>,
    update(patch: Partial<AskProps>) {
      current = { ...current, ...patch };
      r.rerender(<AskHarness {...current} />);
    },
  };
}

const point = (
  pointId: string | null,
  source: Source,
  opts: { additive?: boolean; rect?: Rect } = {},
) =>
  post(
    {
      type: 'tellr:edit-point',
      pointId,
      rect: opts.rect !== undefined ? opts.rect : pointId === null ? null : RECT,
      additive: opts.additive ?? false,
    },
    source,
  );
const additive = (pointId: string | null, source: Source, rect?: Rect) =>
  point(pointId, source, { additive: true, rect });
const ready = (source: Source) => post({ type: 'tellr:edit-ready', unitCount: 3 }, source);

const askButton = () => screen.queryByTestId('ask-tellr-button');
const askInput = () => screen.queryByTestId('ask-tellr-input') as HTMLInputElement | null;
const askChip = () => screen.queryByTestId('ask-tellr-chip');
const askSend = () => screen.queryByTestId('ask-tellr-send');
const prevSlide = () => fireEvent.click(screen.getByTestId('stage-prev'));

/** Clicks the Ask Tellr button and returns the input it opens. */
function openAsk(): HTMLInputElement {
  const button = askButton();
  if (!button) throw new Error('no Ask Tellr button on the stage');
  press(button);
  const input = askInput();
  if (!input) throw new Error('the Ask Tellr button opened no input');
  return input;
}

function openInput(): HTMLInputElement {
  const input = askInput();
  if (!input) throw new Error('the Ask Tellr input is not open');
  return input;
}

const typeAsk = (text: string) => fireEvent.change(openInput(), { target: { value: text } });
const enter = () => fireEvent.keyDown(openInput(), { key: 'Enter' });

/** Opens the input, types `text` and presses Enter. */
function ask(text: string) {
  openAsk();
  typeAsk(text);
  enter();
}

type PostSpy = { mock: { calls: unknown[][] } };

/** The `ids` of every tellr:edit-pointed the spy saw, in order. */
function pointedPosts(spy: PostSpy): string[][] {
  return spy.mock.calls
    .map(([msg]) => msg as { type?: unknown; ids?: unknown })
    .filter((m) => m?.type === 'tellr:edit-pointed')
    .map((m) => m.ids as string[]);
}

/** pointedPosts with an unchanged re-post of the set just posted counted once. */
function pointedSets(spy: PostSpy): string[][] {
  const all = pointedPosts(spy);
  return all.filter((ids, i) => i === 0 || JSON.stringify(ids) !== JSON.stringify(all[i - 1]));
}

describe('Ask Tellr', () => {
  it('fixture sanity: the expected descriptions are what the pointing rules give', () => {
    const annotated = annotatePointables(annotateEditableUnits(ASK_0).html).html;
    const id = (html: string, selector: string) => {
      const found = idIn(html, selector);
      if (found === null) throw new Error(`no point id on ${selector}`);
      return found;
    };
    expect(describePoint(annotated, id(annotated, 'h1'))).toStrictEqual(D_H1);
    expect(describePoint(annotated, id(annotated, 'p'))).toStrictEqual(D_P);
    expect(describePoint(annotated, id(annotated, 'ul'))?.label).toBe('List');
    expect(describePoint(annotated, id(annotated, 'li:nth-child(3)'))).toStrictEqual(D_THREE);
    // The slide root (a direct child of body) is never pointable.
    expect(idIn(annotated, '.slide')).toBeNull();
    // The rework gives bullet Two a new id at the same path, and the p's (path, tag) is gone.
    const reworked = annotatePointables(annotateEditableUnits(ASK_0_REWORKED).html).html;
    expect(id(reworked, 'li:nth-child(2)')).not.toBe(id(annotated, 'li:nth-child(2)'));
    expect(pointIdAt(reworked, '0.1', 'p')).toBeNull();
    expect(describePoint(reworked, id(reworked, 'li:nth-child(2)'))).toStrictEqual({
      path: '0.2.1',
      tag: 'li',
      label: 'Text',
      text: 'Two, revised',
      name: 'Two, revised',
    });
    expect(describePoint(annotatePointables(annotateEditableUnits(HTML_1).html).html, '0')).toStrictEqual(
      D_TITLE_1,
    );
  });

  // ── the brief's tests ──

  it('the button appears after edit-point', async () => {
    renderAsk();
    expect(askButton()).toBeNull();
    await point(frameId('h1'), frameWin());
    const button = askButton();
    expect(button).not.toBeNull();
    expect(button!.textContent).toBe('✦ Ask Tellr');
  });

  it('an additive point gives the 3-items chip', async () => {
    renderAsk();
    const win = frameWin();
    await point(frameId('h1'), win);
    await additive(frameId('p'), win);
    await additive(frameId('li:nth-child(3)'), win);
    const input = openAsk();
    expect(askChip()!.textContent).toBe('Slide 1 · 3 items');
    expect(input.placeholder).toBe('Ask Tellr about these 3 items…');
  });

  it('a null point clears the set', async () => {
    renderAsk();
    const win = frameWin();
    const postSpy = vi.spyOn(win, 'postMessage');
    await point(frameId('h1'), win);
    await additive(frameId('p'), win);
    expect(askButton()).not.toBeNull();
    await point(null, win);
    expect(askButton()).toBeNull();
    expect(pointedPosts(postSpy).at(-1)).toEqual([]);
  });

  it('Enter calls onAsk with the message and exactly [{path, tag, label, text}]', async () => {
    const { onAsk } = renderAsk();
    await point(frameId('h1'), frameWin());
    ask('  Make it punchier  ');
    expect(onAsk).toHaveBeenCalledTimes(1);
    expect(onAsk.mock.calls[0]).toStrictEqual(['Make it punchier', [D_H1]]);
  });

  it('Escape closes the input', async () => {
    const { onAsk } = renderAsk();
    await point(frameId('h1'), frameWin());
    openAsk();
    typeAsk('half a thought');
    fireEvent.keyDown(openInput(), { key: 'Escape' });
    expect(askInput()).toBeNull();
    expect(onAsk).not.toHaveBeenCalled();
  });

  it('a forged source or unknown id is ignored', async () => {
    const onActivity = vi.fn<() => void>();
    const { onAsk } = renderAsk({ onActivity });
    const win = frameWin();
    const postSpy = vi.spyOn(win, 'postMessage');
    const h1 = frameId('h1');

    // Another source, with a real id: the slide's parent window, or none.
    await point(h1, window);
    await point(h1, null);
    await additive(h1, window);
    // The frame, with ids its document does not have.
    await point('999', win);
    await point('x', win);
    await additive('42', win);
    expect(askButton()).toBeNull();
    expect(onActivity).not.toHaveBeenCalled();
    expect(pointedPosts(postSpy)).toEqual([]);

    // A set in place is left alone by the same forgeries.
    await point(h1, win);
    expect(onActivity).toHaveBeenCalledTimes(1);
    await point(frameId('p'), window);
    await point(null, window);
    await point('999', win);
    await additive('999', win);
    expect(onActivity).toHaveBeenCalledTimes(1);
    expect(pointedPosts(postSpy)).toEqual([[h1]]);
    ask('Shorter');
    expect(onAsk.mock.calls[0]).toStrictEqual(['Shorter', [D_H1]]);
  });

  it('keeps the pointed set across a frame rebuild', async () => {
    const onActivity = vi.fn<() => void>();
    const { onAsk, update } = renderAsk({ onActivity });
    const win = frameWin();
    const postSpy = vi.spyOn(win, 'postMessage');
    const oldTwo = frameId('li:nth-child(2)');
    await point(frameId('p'), win);
    await additive(oldTwo, win);

    // An AI turn reworked the slide: the stage builds a new document, and the frame reloads.
    update({ slides: askDeck({ 'slide-0': ASK_0_REWORKED }) });
    expect(srcdoc()).toBe(pointedDoc(ASK_0_REWORKED, SCRIPTS_0));
    const newTwo = frameId('li:nth-child(2)');
    expect(newTwo).not.toBe(oldTwo);
    postSpy.mockClear();
    onActivity.mockClear();

    // Not from the frame: no re-map.
    await ready(window);
    expect(pointedPosts(postSpy)).toEqual([]);

    // The rebuilt frame is ready: bullet Two keeps its place at its new id, the p is gone.
    await ready(frameWin());
    expect(pointedSets(postSpy)).toEqual([[newTwo]]);
    expect(onActivity).not.toHaveBeenCalled();

    const input = openAsk();
    expect(askChip()!.textContent).toBe('Slide 1 · “Two, revised”');
    expect(input.placeholder).toBe('Ask Tellr about “Two, revised”…');
    typeAsk('Say it with a number');
    enter();
    expect(onAsk.mock.calls).toStrictEqual([
      ['Say it with a number', [{ path: '0.2.1', tag: 'li', label: 'Text', text: 'Two, revised', name: 'Two, revised' }]],
    ]);
  });

  it('there is no button without onAsk', async () => {
    renderAsk({ onAsk: undefined });
    await point('0', frameWin());
    await point('3', frameWin(), { additive: true });
    expect(askButton()).toBeNull();
    expect(askInput()).toBeNull();
  });

  // ── Y1: a stage without onAsk behaves exactly as today ──

  it("Y1: without onAsk, edit-point is ignored completely: today's document, no activity, no post, nothing rendered", async () => {
    const onActivity = vi.fn<() => void>();
    renderAsk({ onAsk: undefined, onActivity });
    expect(srcdoc()).toBe(editableDoc(ASK_0, SCRIPTS_0));
    expect(frameDoc().querySelectorAll(`[${POINT_ID_ATTR}]`)).toHaveLength(0);
    const win = frameWin();
    const postSpy = vi.spyOn(win, 'postMessage');
    const before = stage().innerHTML;

    await point('0', win);
    await point('1', win, { additive: true });
    await point(null, win);
    await point(null, win, { additive: true });
    expect(onActivity).not.toHaveBeenCalled();
    expect(postSpy).not.toHaveBeenCalled();
    expect(askButton()).toBeNull();
    expect(stage().innerHTML).toBe(before);
  });

  // ── Y2: annotation, and toggling onAsk ──

  it('Y2: with onAsk the editable document carries point annotations on the unit annotations', () => {
    renderAsk();
    expect(srcdoc()).toBe(pointedDoc(ASK_0, SCRIPTS_0));
    expect(frameDoc().querySelector('h1')?.getAttribute(EDIT_ID_ATTR)).toBe(ASK_TITLE);
    expect(frameDoc().querySelectorAll(`[${POINT_ID_ATTR}]`).length).toBeGreaterThan(0);
  });

  it("Y2: with onAsk but not editable, the stage shows today's read-only document and ignores points", async () => {
    const onActivity = vi.fn<() => void>();
    renderAsk({ editable: false, onActivity });
    expect(srcdoc()).toBe(todayDoc(ASK_0, SCRIPTS_0));
    await point('0', frameWin());
    expect(askButton()).toBeNull();
    expect(onActivity).not.toHaveBeenCalled();
  });

  it('Y2: toggling onAsk rebuilds the document and clears the set; a new onAsk identity does neither', async () => {
    const { update } = renderAsk();
    const frameBefore = frame();
    await point(frameId('h1'), frameWin());
    expect(askButton()).not.toBeNull();

    // A new function on every render is still "with onAsk".
    update({ onAsk: vi.fn<AskFn>() });
    expect(frame()).toBe(frameBefore);
    expect(srcdoc()).toBe(pointedDoc(ASK_0, SCRIPTS_0));
    expect(askButton()).not.toBeNull();

    // Off: today's editable document byte for byte, and nothing shows.
    update({ onAsk: undefined });
    expect(srcdoc()).toBe(editableDoc(ASK_0, SCRIPTS_0));
    expect(askButton()).toBeNull();

    // On again: the pointed document, and the set did not survive the toggle.
    const latest = vi.fn<AskFn>();
    update({ onAsk: latest });
    expect(srcdoc()).toBe(pointedDoc(ASK_0, SCRIPTS_0));
    const postSpy = vi.spyOn(frameWin(), 'postMessage');
    await ready(frameWin());
    expect(askButton()).toBeNull();
    expect(pointedPosts(postSpy)).toEqual([]);

    // The callback in force is the latest one.
    await point(frameId('p'), frameWin());
    ask('Why this number?');
    expect(latest.mock.calls).toStrictEqual([['Why this number?', [D_P]]]);
  });

  it('Y2: a cached record coming back on screen is point-annotated again, committed bullets included', async () => {
    const s = saves();
    const { onAsk } = renderAsk({ onCommitText: s.fn });
    const win = frameWin();
    const [one, two, three] = [1, 2, 3].map((n) => frameId(`li:nth-child(${n})`));
    await start(ASK_LIST, 'list', win);
    await commit(
      ASK_LIST,
      `<li ${POINT_ID_ATTR}="${one}">One</li><li ${POINT_ID_ATTR}="${two}">Two</li>` +
        `<li ${POINT_ID_ATTR}="${three}">Three</li><li ${POINT_ID_ATTR}="${three}">Four</li>`,
      win,
    );
    await end(ASK_LIST, win);
    const saved = ASK_0.replace('</ul>', '<li>Four</li></ul>');
    expect(s.fn.mock.calls).toEqual([['slide-0', saved]]);

    next();
    prevSlide();
    expect(position()).toHaveTextContent('1 / 3');
    expect(srcdoc()).toBe(pointedDoc(saved, SCRIPTS_0));
    expect(frameDoc().querySelectorAll(`li[${POINT_ID_ATTR}]`)).toHaveLength(4);

    // The new frame's ids are the ones the stage trusts.
    await ready(frameWin());
    await point(frameId('li:nth-child(4)'), frameWin());
    ask('Is this one needed?');
    expect(onAsk.mock.calls).toStrictEqual([
      ['Is this one needed?', [{ path: '0.2.3', tag: 'li', label: 'Text', text: 'Four', name: 'Four' }]],
    ]);
  });

  // ── Y3: the stage's annotated copy mirrors the frame on screen, commits included ──

  it('Y3 (i): a bullet added before a pointed one: Enter sends it at its new path with its committed text', async () => {
    const { onAsk } = renderAsk();
    const win = frameWin();
    const [one, two, three] = [1, 2, 3].map((n) => frameId(`li:nth-child(${n})`));
    await point(three, win);
    await start(ASK_LIST, 'list', win);
    // Enter at the end of "Two" made a new bullet that carries Two's id (M4); "Three" was retyped.
    await commit(
      ASK_LIST,
      `<li ${POINT_ID_ATTR}="${one}">One</li><li ${POINT_ID_ATTR}="${two}">Two</li>` +
        `<li ${POINT_ID_ATTR}="${two}">Two and a half</li><li ${POINT_ID_ATTR}="${three}">Three, revised</li>`,
      win,
    );
    await end(ASK_LIST, win);

    ask('Shorten it');
    expect(onAsk.mock.calls).toStrictEqual([
      ['Shorten it', [{ path: '0.2.3', tag: 'li', label: 'Text', text: 'Three, revised', name: 'Three, revised' }]],
    ]);
  });

  it('Y3: a commit that removes a pointed bullet drops it and re-sends the outlines', async () => {
    renderAsk();
    const win = frameWin();
    const postSpy = vi.spyOn(win, 'postMessage');
    const [one, two, three] = [1, 2, 3].map((n) => frameId(`li:nth-child(${n})`));
    await point(two, win);
    await start(ASK_LIST, 'list', win);
    await commit(
      ASK_LIST,
      `<li ${POINT_ID_ATTR}="${one}">One</li><li ${POINT_ID_ATTR}="${three}">Three</li>`,
      win,
    );
    await end(ASK_LIST, win);
    expect(askButton()).toBeNull();
    expect(pointedPosts(postSpy).at(-1)).toEqual([]);
  });

  it("Y3 (ii): after a list commit, a point at a bullet's frame id is accepted and describes that bullet", async () => {
    const onActivity = vi.fn<() => void>();
    const { onAsk } = renderAsk({ onActivity });
    const win = frameWin();
    const [one, two, three] = [1, 2, 3].map((n) => frameId(`li:nth-child(${n})`));
    await start(ASK_LIST, 'list', win);
    // Enter at the start of "One" split it: both bullets carry One's id (M4). "Two" was retyped.
    await commit(
      ASK_LIST,
      `<li ${POINT_ID_ATTR}="${one}">Zero</li><li ${POINT_ID_ATTR}="${one}">One</li>` +
        `<li ${POINT_ID_ATTR}="${two}">Two, edited</li><li ${POINT_ID_ATTR}="${three}">Three</li>`,
      win,
    );
    await end(ASK_LIST, win);
    onActivity.mockClear();

    await point(two, win);
    expect(onActivity).toHaveBeenCalledTimes(1);
    expect(askButton()).not.toBeNull();
    ask('Expand this');
    expect(onAsk.mock.calls).toStrictEqual([
      ['Expand this', [{ path: '0.2.2', tag: 'li', label: 'Text', text: 'Two, edited', name: 'Two, edited' }]],
    ]);
  });

  it('Y3 (iii): a pointed title retyped in its box: Enter sends the committed text', async () => {
    const { onAsk } = renderAsk();
    const win = frameWin();
    await point(frameId('h1'), win);
    await start(ASK_TITLE, 'text', win);
    await commit(ASK_TITLE, 'Quarterly results', win);
    await end(ASK_TITLE, win);
    ask('Make it bolder');
    expect(onAsk.mock.calls).toStrictEqual([
      ['Make it bolder', [{ path: '0.0', tag: 'h1', label: 'Title', text: 'Quarterly results', name: 'Quarterly results' }]],
    ]);
  });

  // ── Y4: one ordered set per slide ──

  it("Y4: a slide's set is hidden on another slide and comes back after paging back and edit-ready", async () => {
    const { onAsk } = renderAsk();
    await point(frameId('h1'), frameWin());
    expect(askButton()).not.toBeNull();

    next();
    expect(position()).toHaveTextContent('2 / 3');
    expect(askButton()).toBeNull();
    await ready(frameWin());
    expect(askButton()).toBeNull();

    // Slide 2 has its own set.
    await point(frameId('h1'), frameWin());
    openAsk();
    expect(askChip()!.textContent).toBe('Slide 2 · “Title one”');
    fireEvent.keyDown(openInput(), { key: 'Escape' });

    prevSlide();
    expect(position()).toHaveTextContent('1 / 3');
    const win0 = frameWin();
    const postSpy = vi.spyOn(win0, 'postMessage');
    await ready(win0);
    expect(pointedSets(postSpy)).toEqual([[frameId('h1')]]);
    openAsk();
    expect(askChip()!.textContent).toBe('Slide 1 · “Quarterly review”');
    typeAsk('Shorter title');
    enter();
    expect(onAsk.mock.calls).toStrictEqual([['Shorter title', [D_H1]]]);

    // Slide 2's set is still there.
    next();
    await ready(frameWin());
    openAsk();
    expect(askChip()!.textContent).toBe('Slide 2 · “Title one”');
    typeAsk('And this one');
    enter();
    expect(onAsk.mock.calls[1]).toStrictEqual(['And this one', [D_TITLE_1]]);
  });

  it('Y4: a slide that leaves the deck loses its set, even when it comes back', async () => {
    const { update } = renderAsk();
    await point(frameId('h1'), frameWin());
    update({ slides: askDeck().filter((s) => s.slide_id !== 'slide-0') });
    expect(askButton()).toBeNull();
    update({ slides: askDeck() });
    expect(position()).toHaveTextContent('1 / 3');
    const postSpy = vi.spyOn(frameWin(), 'postMessage');
    await ready(frameWin());
    expect(askButton()).toBeNull();
    expect(pointedPosts(postSpy)).toEqual([]);
  });

  // ── Y5: edit-ready re-maps the on-screen set ──

  it('Y5: edit-ready with an empty set posts nothing and is no activity', async () => {
    const onActivity = vi.fn<() => void>();
    renderAsk({ onActivity });
    const postSpy = vi.spyOn(frameWin(), 'postMessage');
    await ready(frameWin());
    expect(postSpy).not.toHaveBeenCalled();
    expect(onActivity).not.toHaveBeenCalled();
  });

  // ── Y6: edit-point semantics ──

  it('Y6: plain sets one, additive toggles in add order, a null additive changes nothing, a null plain clears; each is activity and posts the set', async () => {
    const onActivity = vi.fn<() => void>();
    const { onAsk } = renderAsk({ onActivity });
    const win = frameWin();
    const postSpy = vi.spyOn(win, 'postMessage');
    const [h1, p, ul, three] = ['h1', 'p', 'ul', 'li:nth-child(3)'].map(frameId);

    await point(h1, win); // [h1]
    await additive(three, win); // [h1, three]
    await additive(p, win); // [h1, three, p]
    await additive(three, win); // [h1, p]
    await additive(null, win); // no change
    expect(onActivity).toHaveBeenCalledTimes(5);
    expect(pointedSets(postSpy)).toEqual([[h1], [h1, three], [h1, three, p], [h1, p]]);
    for (const call of postSpy.mock.calls) expect(call[1]).toBe('*');

    // The set, in the order it was added.
    ask('Make these match');
    expect(onAsk.mock.calls).toStrictEqual([['Make these match', [D_H1, D_P]]]);
    expect(pointedPosts(postSpy).at(-1)).toEqual([]);

    // A plain point replaces the set; a plain null point clears it.
    onActivity.mockClear();
    postSpy.mockClear();
    await point(h1, win);
    await additive(p, win);
    await point(ul, win);
    expect(onActivity).toHaveBeenCalledTimes(3);
    openAsk();
    expect(askChip()!.textContent).toBe('Slide 1 · “One”');
    expect(openInput().placeholder).toBe('Ask Tellr about “One”…');
    onActivity.mockClear();
    await point(null, win);
    expect(onActivity).toHaveBeenCalledTimes(1);
    expect(askInput()).toBeNull();
    expect(askButton()).toBeNull();
    expect(pointedSets(postSpy)).toEqual([[h1], [h1, p], [ul], []]);
  });

  it('Y6: a known id with no rect is ignored', async () => {
    const { onAsk } = renderAsk();
    const win = frameWin();
    await point(frameId('h1'), win, { rect: null });
    expect(askButton()).toBeNull();
    await point(frameId('h1'), win);
    await additive(frameId('p'), win, null);
    ask('Only the title');
    expect(onAsk.mock.calls).toStrictEqual([['Only the title', [D_H1]]]);
  });

  it('Y6: a point from a frame paging replaced is ignored', async () => {
    const onActivity = vi.fn<() => void>();
    renderAsk({ onActivity });
    const oldWin = frameWin();
    next();
    expect(position()).toHaveTextContent('2 / 3');
    await point(frameId('h1'), oldWin);
    expect(askButton()).toBeNull();
    expect(onActivity).not.toHaveBeenCalled();
  });

  it('Y6 / C34: the set holds at most 20; the 21st add is ignored but is still activity', async () => {
    const MANY =
      '<div class="slide"><ul>' +
      Array.from({ length: 22 }, (_, i) => `<li>Item ${i + 1}</li>`).join('') +
      '</ul></div>';
    const onActivity = vi.fn<() => void>();
    const { onAsk } = renderAsk({ slides: deck({ 'slide-0': MANY }), onActivity });
    const win = frameWin();
    const postSpy = vi.spyOn(win, 'postMessage');
    const item = (n: number) => frameId(`li:nth-child(${n})`);

    await point(item(1), win);
    for (let n = 2; n <= 20; n++) await additive(item(n), win);
    await additive(item(21), win); // a 21st: ignored
    expect(onActivity).toHaveBeenCalledTimes(21);
    expect(pointedSets(postSpy).at(-1)).toEqual(Array.from({ length: 20 }, (_, i) => item(i + 1)));

    await additive(item(1), win); // out: 19
    await additive(item(21), win); // in: 20
    openAsk();
    expect(askChip()!.textContent).toBe('Slide 1 · 20 items');
    typeAsk('Group these');
    enter();
    expect(onAsk).toHaveBeenCalledTimes(1);
    const [, elements] = onAsk.mock.calls[0];
    expect(elements.map((e) => e.text)).toEqual(Array.from({ length: 20 }, (_, i) => `Item ${i + 2}`));
    expect(elements[19]).toStrictEqual({ path: '0.0.20', tag: 'li', label: 'Text', text: 'Item 21', name: 'Item 21' });
  });

  it('Y7: nothing renders, and points are refused, once editing is switched off (C5 grace included)', async () => {
    const onActivity = vi.fn<() => void>();
    const { update } = renderAsk({ onActivity });
    const win = frameWin();
    await point(frameId('h1'), win);
    await start(ASK_TITLE, 'text', win);
    expect(askButton()).not.toBeNull();
    onActivity.mockClear();

    // C5 grace: the box is still open, but the stage is no longer editable.
    update({ editable: false });
    expect(askButton()).toBeNull();
    await point(frameId('p'), win);
    expect(askButton()).toBeNull();
    expect(onActivity).not.toHaveBeenCalled();
  });

  // Task 7 review: SlideViewer passes onAsk only to an editable stage (Y9), so in the app editable
  // and onAsk switch off in the same render. C5's grace must still keep the open box's document.
  it('Y7 / C5: editable and onAsk switching off together keep the open box document until it ends, and its commit saves', async () => {
    useClock();
    const s = saves();
    const { update } = renderAsk({ onCommitText: s.fn });
    const win = frameWin();
    const editableSrc = srcdoc();
    expect(editableSrc).toBe(pointedDoc(ASK_0, SCRIPTS_0));
    frame().focus();
    await point(frameId('h1'), win);
    await start(ASK_TITLE, 'text', win);

    update({ editable: false, onAsk: undefined });
    expect(document.activeElement).toBe(stage());
    expect(srcdoc()).toBe(editableSrc);
    expect(askButton()).toBeNull();

    await commit(ASK_TITLE, 'New title', win);
    expect(s.fn.mock.calls).toEqual([['slide-0', ASK_0.replace('Quarterly review', 'New title')]]);
    expect(srcdoc()).toBe(editableSrc);

    await end(ASK_TITLE, win);
    expect(srcdoc()).toBe(todayDoc(ASK_0, SCRIPTS_0));
  });

  // ── Y7: the button and the input ──

  it('Y7: the input is a real focused input with its chip, its placeholder and a Send button, in place of the button', async () => {
    renderAsk();
    await point(frameId('h1'), frameWin());
    const input = openAsk();
    expect(input.tagName).toBe('INPUT');
    expect(input.getAttribute('aria-label')).toBe('Ask Tellr');
    expect(document.activeElement).toBe(input);
    expect(input.placeholder).toBe('Ask Tellr about “Quarterly review”…');
    expect(askChip()!.textContent).toBe('Slide 1 · “Quarterly review”');
    expect(askSend()!.textContent).toBe('Send');
    expect(askButton()).toBeNull();
  });

  it('Y7: the chip and placeholder follow the set while the input is open; an emptied set closes it and drops the draft', async () => {
    renderAsk();
    const win = frameWin();
    await point(frameId('h1'), win);
    openAsk();
    typeAsk('draft');
    await additive(frameId('p'), win);
    expect(askChip()!.textContent).toBe('Slide 1 · 2 items');
    expect(openInput().placeholder).toBe('Ask Tellr about these 2 items…');
    expect(openInput().value).toBe('draft');
    await additive(frameId('h1'), win);
    expect(askChip()!.textContent).toBe('Slide 1 · “Revenue grew 12%”');
    expect(openInput().placeholder).toBe('Ask Tellr about “Revenue grew 12%”…');

    await additive(frameId('p'), win); // the set is empty now
    expect(askInput()).toBeNull();
    await point(frameId('p'), win);
    expect(openAsk().value).toBe('');
  });

  it('Y7: Send sends, as Enter does, and the set clears after a send', async () => {
    const { onAsk } = renderAsk();
    const win = frameWin();
    const postSpy = vi.spyOn(win, 'postMessage');
    await point(frameId('h1'), win);
    await additive(frameId('li:nth-child(3)'), win);
    openAsk();
    typeAsk(' Align these ');
    press(askSend()!);
    expect(onAsk.mock.calls).toStrictEqual([['Align these', [D_H1, D_THREE]]]);
    expect(askInput()).toBeNull();
    expect(askButton()).toBeNull();
    expect(pointedPosts(postSpy).at(-1)).toEqual([]);
  });

  it('Y7: blank text does nothing, by Enter or by Send; Enter while composing does nothing', async () => {
    const { onAsk } = renderAsk();
    await point(frameId('h1'), frameWin());
    openAsk();
    enter();
    typeAsk('   ');
    enter();
    press(askSend()!);
    expect(onAsk).not.toHaveBeenCalled();
    expect(askInput()).not.toBeNull();

    typeAsk('こんにちは');
    const input = openInput();
    fireEvent.compositionStart(input);
    fireEvent.keyDown(input, { key: 'Enter', isComposing: true, keyCode: 229 });
    expect(onAsk).not.toHaveBeenCalled();
    expect(askInput()).not.toBeNull();
    fireEvent.compositionEnd(input);
    enter();
    expect(onAsk.mock.calls).toStrictEqual([['こんにちは', [D_H1]]]);
  });

  it.each([
    ['the chat box', () => screen.getByLabelText('Chat input')],
    ['the slide frame', () => frame()],
  ] as const)('Y7: focus moving to %s closes the input and drops the draft; the set stays', async (_label, target) => {
    const { onAsk } = renderAsk();
    await point(frameId('h1'), frameWin());
    openAsk();
    typeAsk('a draft that is dropped');
    act(() => {
      (target() as HTMLElement).focus();
    });
    expect(askInput()).toBeNull();
    expect(askButton()).not.toBeNull();
    expect(openAsk().value).toBe('');
    expect(onAsk).not.toHaveBeenCalled();
  });

  it('Y7: focus moving to its own Send button is not a click away', async () => {
    const { onAsk } = renderAsk();
    await point(frameId('h1'), frameWin());
    openAsk();
    typeAsk('Keep me');
    act(() => {
      askSend()!.focus();
    });
    expect(askInput()).not.toBeNull();
    expect(openInput().value).toBe('Keep me');
    press(askSend()!);
    expect(onAsk.mock.calls).toStrictEqual([['Keep me', [D_H1]]]);
  });

  // ── Y8: Escape ──

  it('Y8: Escape in the input closes it, drops the draft and focuses the stage root; the set stays', async () => {
    const { onAsk } = renderAsk();
    const win = frameWin();
    const postSpy = vi.spyOn(win, 'postMessage');
    await point(frameId('h1'), win);
    openAsk();
    typeAsk('never mind');
    fireEvent.keyDown(openInput(), { key: 'Escape' });
    expect(askInput()).toBeNull();
    expect(document.activeElement).toBe(stage());
    expect(askButton()).not.toBeNull();
    expect(pointedSets(postSpy)).toEqual([[frameId('h1')]]);
    expect(openAsk().value).toBe('');
    expect(onAsk).not.toHaveBeenCalled();
  });

  it('Y8: Escape on the stage root with no input open clears the set; Escape elsewhere does not', async () => {
    renderAsk();
    const win = frameWin();
    const postSpy = vi.spyOn(win, 'postMessage');
    await point(frameId('h1'), win);
    fireEvent.keyDown(chatInput(), { key: 'Escape' });
    expect(askButton()).not.toBeNull();
    act(() => stage().focus());
    fireEvent.keyDown(stage(), { key: 'Escape' });
    expect(askButton()).toBeNull();
    expect(pointedPosts(postSpy).at(-1)).toEqual([]);
  });

  // Task 7 review (sabotage R3): only a keydown whose target is the stage root itself clears it.
  it('Y8: Escape on a control inside the stage (the Ask Tellr button) does not clear the set', async () => {
    renderAsk();
    await point(frameId('h1'), frameWin());
    const button = askButton()!;
    act(() => button.focus());
    fireEvent.keyDown(button, { key: 'Escape' });
    expect(askButton()).not.toBeNull();
    expect(askInput()).toBeNull();
  });

  it('Y8: an edit-key Escape from the frame clears the set only while no box is open, and only from the frame', async () => {
    renderAsk();
    const win = frameWin();
    const postSpy = vi.spyOn(win, 'postMessage');
    await point(frameId('h1'), win);
    await key('Escape', window);
    expect(askButton()).not.toBeNull();
    await start(ASK_TITLE, 'text', win);
    await key('Escape', win);
    expect(askButton()).not.toBeNull();
    await end(ASK_TITLE, win);
    await key('Escape', win);
    expect(askButton()).toBeNull();
    expect(pointedPosts(postSpy).at(-1)).toEqual([]);
  });

  it('Y8: Escape in an open box cancels it and gives the stage root focus; a second Escape clears the set', async () => {
    renderAsk();
    const win = frameWin();
    frame().focus();
    await point(frameId('h1'), win);
    await start(ASK_TITLE, 'text', win);
    // The bridge's Escape in a box: cancel, then end.
    await cancel(ASK_TITLE, win);
    await end(ASK_TITLE, win);
    expect(document.activeElement).toBe(stage());
    expect(askButton()).not.toBeNull();
    fireEvent.keyDown(stage(), { key: 'Escape' });
    expect(askButton()).toBeNull();
  });

  // ── Y7: placement ──

  describe('placement at scale 0.5', () => {
    // The frame paints 640x360 at (180, 70); the stage root sits at (100, 50) and is 800x400.
    // So frameLeft = 80 and frameTop = 20. The button is 100x28.
    const STAGE_BOX = { left: 100, top: 50, width: 800, height: 400 };
    const FRAME_BOX = { left: 180, top: 70, width: 640, height: 360 };
    const BUTTON_BOX = { left: 0, top: 0, width: 100, height: 28 };
    const ZERO = { left: 0, top: 0, width: 0, height: 0 };

    function box(b: { left: number; top: number; width: number; height: number }): DOMRect {
      return {
        ...b,
        x: b.left,
        y: b.top,
        right: b.left + b.width,
        bottom: b.top + b.height,
        toJSON: () => b,
      } as DOMRect;
    }

    beforeEach(() => {
      vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (
        this: Element,
      ) {
        if (this.matches('[data-testid="slide-stage"]')) return box(STAGE_BOX);
        if (this.matches('[data-testid="slide-stage-frame"]')) return box(FRAME_BOX);
        const inStage = this.closest('[data-testid="slide-stage"]') !== null;
        // The fit box and the scaled wrapper: anything inside the stage that holds the frame.
        if (inStage && this.querySelector('[data-testid="slide-stage-frame"]')) return box(FRAME_BOX);
        // The button, or a wrapper inside the stage that holds it.
        if (
          this.matches('[data-testid="ask-tellr-button"]') ||
          (inStage && this.querySelector('[data-testid="ask-tellr-button"]'))
        ) {
          return box(BUTTON_BOX);
        }
        return box(ZERO);
      });
    });

    /** Where the stage put the button: its own top/left, or the nearest wrapper's that has one. */
    function placed() {
      let el: HTMLElement | null = askButton();
      if (!el) throw new Error('no Ask Tellr button on the stage');
      while (el && el !== stage() && !el.style.top) el = el.parentElement;
      if (!el || el === stage()) throw new Error('the Ask Tellr button carries no top/left');
      return { left: el.style.left, top: el.style.top, el };
    }

    async function pointAt(rect: Rect) {
      renderAsk();
      expect(frame().style.transform).toBe('scale(0.5)');
      await point(frameId('h1'), frameWin(), { rect });
    }

    it('(a) below the element: top = frameTop + (y + height) * scale + 8, left = frameLeft + x * scale', async () => {
      await pointAt({ x: 200, y: 300, width: 100, height: 40 });
      // 20 + 340 * 0.5 + 8 = 198;  80 + 200 * 0.5 = 180
      const p = placed();
      expect({ left: p.left, top: p.top }).toEqual({ left: '180px', top: '198px' });
      // At app scale: inside the stage root, with no transformed element between them.
      expect(stage().contains(p.el)).toBe(true);
      expect(frame().contains(p.el)).toBe(false);
      for (let el: HTMLElement | null = p.el; el && el !== stage(); el = el.parentElement) {
        expect(el.style.transform).toBe('');
      }
    });

    it('(b) above the element when below does not fit: top = frameTop + y * scale - height - 8', async () => {
      // Below would be 20 + 720 * 0.5 + 8 = 388, and 388 + 28 > 400.
      await pointAt({ x: 200, y: 640, width: 100, height: 80 });
      // 20 + 640 * 0.5 - 28 - 8 = 304
      const p = placed();
      expect({ left: p.left, top: p.top }).toEqual({ left: '180px', top: '304px' });
    });

    it('(c) clamped inside the stage horizontally: 0 <= left <= stageWidth - buttonWidth', async () => {
      await pointAt({ x: 1250, y: 300, width: 20, height: 40 });
      // 80 + 625 = 705 > 800 - 100
      expect(placed().left).toBe('700px');
      await point(frameId('h1'), frameWin(), { rect: { x: -400, y: 300, width: 20, height: 40 } });
      // 80 - 200 = -120 < 0
      expect(placed().left).toBe('0px');
    });

    it("(d) it follows the set's last item", async () => {
      await pointAt({ x: 100, y: 40, width: 400, height: 60 });
      // 20 + 100 * 0.5 + 8 = 78;  80 + 100 * 0.5 = 130
      expect({ left: placed().left, top: placed().top }).toEqual({ left: '130px', top: '78px' });
      await additive(frameId('p'), frameWin(), { x: 200, y: 300, width: 100, height: 40 });
      expect({ left: placed().left, top: placed().top }).toEqual({ left: '180px', top: '198px' });
      await additive(frameId('p'), frameWin());
      expect({ left: placed().left, top: placed().top }).toEqual({ left: '130px', top: '78px' });
    });
  });
});

// ── final review I4 (fix F4 b): an id two elements share points at neither ──
//
// Enter and Add bullet copy the source bullet's point id onto the new bullet (M4), and the frame
// copy keeps the raw commit (Y3). describePoint takes the FIRST element with an id, so a point at
// the new bullet was sent as its source bullet (the review's probe 10). The stage now ignores an
// edit-point whose id more than one element of the frame copy carries, as it ignores an unknown id.

describe('Ask Tellr: a point id two elements share (I4)', () => {
  /** Commits the list with Enter's copy: "Two and a half" carries Two's id. */
  async function commitCopiedBullet(win: Window, ids: string[]) {
    const [one, two, three] = ids;
    await start(ASK_LIST, 'list', win);
    await commit(
      ASK_LIST,
      `<li ${POINT_ID_ATTR}="${one}">One</li><li ${POINT_ID_ATTR}="${two}">Two</li>` +
        `<li ${POINT_ID_ATTR}="${two}">Two and a half</li><li ${POINT_ID_ATTR}="${three}">Three</li>`,
      win,
    );
    await end(ASK_LIST, win);
  }

  it('a point at the shared id is ignored: no set, no button, no activity, no outline post', async () => {
    const onActivity = vi.fn<() => void>();
    const { onAsk } = renderAsk({ onActivity });
    const win = frameWin();
    const ids = [1, 2, 3].map((n) => frameId(`li:nth-child(${n})`));
    await commitCopiedBullet(win, ids);
    const postSpy = vi.spyOn(win, 'postMessage');
    onActivity.mockClear();

    await point(ids[1], win);
    expect(askButton()).toBeNull();
    expect(onActivity).not.toHaveBeenCalled();
    expect(pointedPosts(postSpy)).toEqual([]);
    expect(onAsk).not.toHaveBeenCalled();

    // Control: a point at a bullet whose id is its own is accepted.
    await point(ids[2], win);
    expect(onActivity).toHaveBeenCalledTimes(1);
    ask('Shorten it');
    expect(onAsk.mock.calls).toStrictEqual([
      ['Shorten it', [{ path: '0.2.3', tag: 'li', label: 'Text', text: 'Three', name: 'Three' }]],
    ]);
  });

  it('the probe: a point at the second of two bullets sharing an id never describes the first', async () => {
    const { onAsk } = renderAsk();
    const win = frameWin();
    const ids = [1, 2, 3].map((n) => frameId(`li:nth-child(${n})`));
    await point(ids[2], win);
    await commitCopiedBullet(win, ids);

    // A plain point at the shared id leaves the set as it was: "Three" alone.
    await point(ids[1], win);
    ask('Expand this');
    // An additive point at it adds nothing either.
    await point(ids[2], win);
    await additive(ids[1], win);
    ask('And this');
    const three = { path: '0.2.3', tag: 'li', label: 'Text', text: 'Three', name: 'Three' };
    expect(onAsk.mock.calls).toStrictEqual([
      ['Expand this', [three]],
      ['And this', [three]],
    ]);
    const sent = JSON.stringify(onAsk.mock.calls);
    expect(sent).not.toContain('"path":"0.2.1"');
    expect(sent).not.toContain('Two');
  });
});
