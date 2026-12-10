/**
 * The wheel over the framed deck pages it one topic per gesture (Robert point 1a, Requirement 3, Task 3).
 *
 * Contract (task-3 brief, Interfaces):
 *   - The deck (host_nav.py) posts `{type:'htmlit:wheel', version:1, deltaY}` to its parent for each wheel event.
 *   - On an `htmlit:wheel` from the frame's own window with a finite numeric `deltaY`, the frame feeds one
 *     `createWheelPager` (one per frame mount, Tellr's threshold 2 and cooldown 350 ms), and each page posts exactly
 *     `{type:'htmlit:host-cmd', cmd:'page', value: 1 | -1}` to the frame's window with target '*'.
 *   - From any other window, or with a `deltaY` that is not a finite number, nothing is posted.
 *
 * The clock is `Date.now`, mocked here, so a burst and a cooldown are exact.
 *
 * SABOTAGE (for the reviewer):
 *   - no wheel branch in onMessage                     -> every "posts" case RED.
 *   - `value: data.deltaY` or no sign                  -> the exact-payload cases RED.
 *   - a new pager per message (no cooldown)            -> "a burst of five posts once" RED.
 *   - a pager that never pages twice                   -> "after the cooldown, a second wheel pages again" RED.
 *   - drop the source check                            -> "another window" RED.
 *   - accept a string or non-finite deltaY             -> "string deltaY" / "non-finite" RED.
 *   - ignore the threshold                             -> "a deltaY of 1 posts nothing" RED.
 */
import { act, render } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { HtmlitDeckFrame } from './HtmlitDeckFrame';

const INFO = { version: 3, title: 'Churn story', mode: 'demo', updated_at: '2026-12-07T10:00:00Z', kit_version: '0.5.3' };
const page = (value: 1 | -1) => ({ type: 'htmlit:host-cmd', cmd: 'page', value });

let clock = 1_000_000;

beforeEach(() => {
  clock = 1_000_000;
  vi.spyOn(Date, 'now').mockImplementation(() => clock);
});

afterEach(() => {
  vi.restoreAllMocks();
  document.body.innerHTML = '';
});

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

function wheel(source: MessageEventSource | null, deltaY: unknown) {
  act(() => {
    window.dispatchEvent(new MessageEvent('message', { source, data: { type: 'htmlit:wheel', version: 1, deltaY } }));
  });
}

/** Every page command the frame posted, as [message, target] pairs. */
function pages(post: { mock: { calls: unknown[][] } }) {
  return post.mock.calls.filter((call) => {
    const msg = call[0] as Record<string, unknown> | null;
    return !!msg && typeof msg === 'object' && msg.cmd === 'page';
  });
}

describe('a wheel from the deck pages it', () => {
  it('deltaY 4 posts exactly {type:"htmlit:host-cmd", cmd:"page", value:1} to the frame, target "*"', () => {
    const { frame, post } = mount();
    wheel(frame.contentWindow, 4);
    expect(pages(post)).toEqual([[page(1), '*']]);
    // the wheel posts nothing else
    expect(post.mock.calls.filter((c) => (c[0] as Record<string, unknown> | null)?.cmd !== 'state')).toEqual([
      [page(1), '*'],
    ]);
  });

  it('deltaY -4 posts value -1', () => {
    const { frame, post } = mount();
    wheel(frame.contentWindow, -4);
    expect(pages(post)).toEqual([[page(-1), '*']]);
  });

  it('a burst of five within 100 ms posts once', () => {
    const { frame, post } = mount();
    for (let i = 0; i < 5; i += 1) {
      clock = 1_000_000 + i * 25; // 0, 25, 50, 75, 100 ms
      wheel(frame.contentWindow, 30);
    }
    expect(pages(post)).toEqual([[page(1), '*']]);
  });

  it('after the cooldown, a second wheel pages again', () => {
    const { frame, post } = mount();
    wheel(frame.contentWindow, 30);
    clock += 100;
    wheel(frame.contentWindow, 30);
    expect(pages(post)).toEqual([[page(1), '*']]);
    clock = 1_000_000 + 400; // more than 350 ms after the first page
    wheel(frame.contentWindow, 30);
    expect(pages(post)).toEqual([[page(1), '*'], [page(1), '*']]);
    clock += 400;
    wheel(frame.contentWindow, -30);
    expect(pages(post)).toEqual([[page(1), '*'], [page(1), '*'], [page(-1), '*']]);
  });

  it("a deltaY of 1, under Tellr's threshold, posts nothing", () => {
    const { frame, post } = mount();
    wheel(frame.contentWindow, 1);
    wheel(frame.contentWindow, -1.5);
    expect(pages(post)).toEqual([]);
  });
});

describe('the frame pages only for its own deck and a real number', () => {
  it('a wheel from any other window posts nothing, to the deck or to that window', () => {
    const { post } = mount();
    const other = document.createElement('iframe');
    document.body.appendChild(other);
    const otherPost = vi.spyOn(other.contentWindow!, 'postMessage');
    for (const source of [other.contentWindow, window, null]) {
      clock += 1000;
      wheel(source, 4);
      clock += 1000;
      wheel(source, -4);
    }
    expect(pages(post)).toEqual([]);
    expect(otherPost).not.toHaveBeenCalled();
  });

  it('a string deltaY posts nothing', () => {
    const { frame, post } = mount();
    wheel(frame.contentWindow, '4');
    clock += 1000;
    wheel(frame.contentWindow, '-4');
    expect(pages(post)).toEqual([]);
  });

  it('a non-finite or missing deltaY posts nothing, and does not hold off the next real wheel', () => {
    const { frame, post } = mount();
    wheel(frame.contentWindow, Number.NaN);
    wheel(frame.contentWindow, Number.POSITIVE_INFINITY);
    wheel(frame.contentWindow, undefined);
    wheel(frame.contentWindow, null);
    expect(pages(post)).toEqual([]);
    clock += 1;
    wheel(frame.contentWindow, 4);
    expect(pages(post)).toEqual([[page(1), '*']]);
  });

  it('a message of another type carrying a deltaY posts nothing', () => {
    const { frame, post } = mount();
    act(() => {
      window.dispatchEvent(
        new MessageEvent('message', { source: frame.contentWindow, data: { type: 'htmlit:host-where', deltaY: 4 } }),
      );
    });
    expect(pages(post)).toEqual([]);
  });
});
