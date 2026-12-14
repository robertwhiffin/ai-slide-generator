/**
 * Tellr's header bar replaces the deck's own toolbar (Morgan, 2026-12-07: two bars showed at once).
 *
 * Once the deck first reports its state, which proves its host listener is running, Tellr posts
 * {type:'htmlit:host-cmd', cmd:'toolbar', value:false} once to that frame. A new version is a new frame, so
 * it is sent again. A state report from any other window sends nothing.
 *
 * Sabotage: drop the send -> "hides the deck's own toolbar" RED; send on every report -> "once" RED;
 * drop the version reset -> "a new version" RED; skip the source check -> "another window" RED.
 */
import { act, render } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { HtmlitDeckFrame } from './HtmlitDeckFrame';

const INFO = { version: 3, title: 'Churn story', mode: 'demo', updated_at: '2026-12-07T10:00:00Z', kit_version: '0.5.3' };
const HIDE = { type: 'htmlit:host-cmd', cmd: 'toolbar', value: false };

function frameOf(container: HTMLElement) {
  return container.querySelector('iframe') as HTMLIFrameElement;
}

function report(source: MessageEventSource | null) {
  act(() => {
    window.dispatchEvent(
      new MessageEvent('message', { source, data: { type: 'htmlit:host-state', version: 1, theme: 'warm', builds: true } }),
    );
  });
}

function hides(post: ReturnType<typeof vi.spyOn>) {
  return post.mock.calls.filter(([message]) => JSON.stringify(message) === JSON.stringify(HIDE)).length;
}

afterEach(() => {
  vi.restoreAllMocks();
  document.body.innerHTML = '';
});

describe("the deck's own toolbar under Tellr's header bar", () => {
  it("hides the deck's own toolbar once the deck first reports its state", () => {
    const { container } = render(<HtmlitDeckFrame sessionId="s1" info={INFO} onPresent={vi.fn()} />);
    const post = vi.spyOn(frameOf(container).contentWindow!, 'postMessage');
    expect(hides(post)).toBe(0);
    report(frameOf(container).contentWindow);
    expect(post).toHaveBeenCalledWith(HIDE, '*');
    expect(hides(post)).toBe(1);
  });

  it('sends it once, not on every later report', () => {
    const { container } = render(<HtmlitDeckFrame sessionId="s1" info={INFO} onPresent={vi.fn()} />);
    const post = vi.spyOn(frameOf(container).contentWindow!, 'postMessage');
    report(frameOf(container).contentWindow);
    report(frameOf(container).contentWindow);
    report(frameOf(container).contentWindow);
    expect(hides(post)).toBe(1);
  });

  it('sends it again to the frame of a new version', () => {
    const { container, rerender } = render(<HtmlitDeckFrame sessionId="s1" info={INFO} onPresent={vi.fn()} />);
    report(frameOf(container).contentWindow);
    rerender(<HtmlitDeckFrame sessionId="s1" info={{ ...INFO, version: 4 }} onPresent={vi.fn()} />);
    const post = vi.spyOn(frameOf(container).contentWindow!, 'postMessage');
    report(frameOf(container).contentWindow);
    expect(hides(post)).toBe(1);
  });

  it('ignores a state report from another window', () => {
    const { container } = render(<HtmlitDeckFrame sessionId="s1" info={INFO} onPresent={vi.fn()} />);
    const post = vi.spyOn(frameOf(container).contentWindow!, 'postMessage');
    report(window);
    expect(hides(post)).toBe(0);
  });
});
