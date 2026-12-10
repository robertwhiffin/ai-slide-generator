/**
 * Builds only in Present (Robert point 7, Requirement 2, Task 2).
 *
 * Contract:
 *   - The frame loads `${htmlitFileUrl(sessionId, 'deck.html')}?v=<version>&builds=off`, so the editor's deck opens on
 *     each slide's finished view (the kit reads `?builds=off`). A new version keeps the query.
 *   - On each `htmlit:host-state` from the frame's own window: `present = data.present === true`; when
 *     `typeof data.builds === 'boolean' && data.builds !== present`, the frame posts exactly
 *     `{type:'htmlit:host-cmd', cmd:'builds', value: present}` to the frame's window with target '*'. So builds turn on
 *     while a presenter is linked, and off again when it closes; a frame reload while presenting heals on its first
 *     report.
 *   - When the two agree, or `builds` is missing or not a boolean, no builds command is posted. A host-state from any
 *     other window posts nothing at all.
 *
 * SABOTAGE (for the reviewer):
 *   - drop `&builds=off` from src                   -> "loads the deck with builds off" RED.
 *   - send `value: !data.builds` or a constant      -> the four-combination table RED.
 *   - send on every report, not only a mismatch     -> "agree" rows and "one command per report" RED.
 *   - drop the `typeof data.builds` check           -> "no builds field" RED.
 *   - drop the source check                         -> "another window" RED.
 */
import { act, render } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { HtmlitDeckFrame } from './HtmlitDeckFrame';
import { htmlitFileUrl } from '../../services/api';

const INFO = { version: 3, title: 'Churn story', mode: 'demo', updated_at: '2026-12-07T10:00:00Z', kit_version: '0.5.3' };
const HIDE = { type: 'htmlit:host-cmd', cmd: 'toolbar', value: false };
const builds = (value: boolean) => ({ type: 'htmlit:host-cmd', cmd: 'builds', value });

function frameOf(container: HTMLElement): HTMLIFrameElement {
  const frames = container.querySelectorAll('iframe');
  expect(frames).toHaveLength(1);
  return frames[0] as HTMLIFrameElement;
}

function mount() {
  const view = render(<HtmlitDeckFrame sessionId="s1" info={INFO} onPresent={vi.fn()} />);
  const frame = frameOf(view.container);
  const post = vi.spyOn(frame.contentWindow!, 'postMessage');
  return { ...view, frame, post };
}

function hostState(source: MessageEventSource | null, data: Record<string, unknown>) {
  act(() => {
    window.dispatchEvent(new MessageEvent('message', { source, data: { type: 'htmlit:host-state', version: 1, ...data } }));
  });
}

/** Mount, let the deck's first (agreeing) report hide its toolbar, then watch only what follows. */
function mountPrimed() {
  const mounted = mount();
  hostState(mounted.frame.contentWindow, { theme: 'warm', notes: false, present: false, builds: false });
  expect(mounted.post.mock.calls).toEqual([[HIDE, '*']]);
  mounted.post.mockClear();
  return mounted;
}

afterEach(() => {
  vi.restoreAllMocks();
  document.body.innerHTML = '';
});

describe('the frame loads the deck with builds off', () => {
  it('frames ?v=<version>&builds=off, and keeps the query after a version bump', () => {
    const { container, rerender } = render(<HtmlitDeckFrame sessionId="s1" info={INFO} />);
    const first = frameOf(container);
    expect(first.getAttribute('src')).toBe(`${htmlitFileUrl('s1', 'deck.html')}?v=3&builds=off`);

    rerender(<HtmlitDeckFrame sessionId="s1" info={{ ...INFO, version: 4 }} />);
    const second = frameOf(container);
    expect(second).not.toBe(first);
    expect(second.getAttribute('src')).toBe(`${htmlitFileUrl('s1', 'deck.html')}?v=4&builds=off`);

    rerender(<HtmlitDeckFrame sessionId="s1" info={{ ...INFO, version: 12 }} />);
    expect(frameOf(container).getAttribute('src')).toBe(`${htmlitFileUrl('s1', 'deck.html')}?v=12&builds=off`);
  });
});

describe('builds follow Present', () => {
  it.each([
    [{ present: true, builds: false }, [[builds(true), '*']]],
    [{ present: false, builds: true }, [[builds(false), '*']]],
    [{ present: false, builds: false }, []],
    [{ present: true, builds: true }, []],
  ])('a host-state %j posts exactly %j', (state, expected) => {
    const { frame, post } = mountPrimed();
    hostState(frame.contentWindow, state);
    expect(post.mock.calls).toEqual(expected);
  });

  it("heals a frame that reloads while presenting: the deck's first report hides its toolbar and turns builds on", () => {
    const { frame, post } = mount();
    hostState(frame.contentWindow, { present: true, builds: false });
    expect(post).toHaveBeenCalledTimes(2);
    expect(post.mock.calls).toContainEqual([HIDE, '*']);
    expect(post.mock.calls).toContainEqual([builds(true), '*']);
  });

  it('follows a whole presenting session: one command per mismatched report, none once the deck agrees', () => {
    const { frame, post } = mountPrimed();
    hostState(frame.contentWindow, { present: true, builds: false }); // presenter opens
    hostState(frame.contentWindow, { present: true, builds: true }); // the deck applied it
    hostState(frame.contentWindow, { present: true, builds: true }); // a later report, nothing new
    hostState(frame.contentWindow, { present: false, builds: true }); // presenter closes
    hostState(frame.contentWindow, { present: false, builds: false }); // the deck applied it
    expect(post.mock.calls).toEqual([[builds(true), '*'], [builds(false), '*']]);
  });

  it('a host-state from any other window posts nothing', () => {
    const { post } = mount();
    const other = document.createElement('iframe');
    document.body.appendChild(other);
    const otherPost = vi.spyOn(other.contentWindow!, 'postMessage');
    for (const source of [other.contentWindow, window, null]) {
      hostState(source, { present: true, builds: false });
      hostState(source, { present: false, builds: true });
    }
    expect(post).not.toHaveBeenCalled();
    expect(otherPost).not.toHaveBeenCalled();
  });

  it('a report with no builds field posts nothing', () => {
    const { frame, post } = mountPrimed();
    hostState(frame.contentWindow, { present: true });
    hostState(frame.contentWindow, { present: false });
    hostState(frame.contentWindow, { theme: 'dark', notes: true, present: true });
    expect(post).not.toHaveBeenCalled();
  });

  it('a report with no builds field, as the first report, only hides the toolbar', () => {
    const { frame, post } = mount();
    hostState(frame.contentWindow, { present: true });
    expect(post.mock.calls).toEqual([[HIDE, '*']]);
  });
});
