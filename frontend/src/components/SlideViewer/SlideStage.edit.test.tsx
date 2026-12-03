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
