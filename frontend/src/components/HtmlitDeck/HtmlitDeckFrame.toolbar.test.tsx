/**
 * Tellr's deck header runs the deck's toolbar (html-it tally item 53; Tellr's host_toolbar.py and present_via_host.py
 * kit patches).
 *
 * Contract:
 *   - The header bar has, in html-it's toolbar order: Theme, Notes, Fit and Builds, then the Talk track link. No
 *     Edit: Tellr handles no htmlit:edit-request. No Print and no Present (Morgan, 2026-12-09: one export and one
 *     Present, Tellr's): exports are Tellr's Export menu and Present is Tellr's page header
 *     (HtmlitDeckFrame.printMenu.test.tsx, AppLayout.htmlitExport.test.tsx).
 *   - When the frame loads, Tellr asks the deck for its state: `{type:'htmlit:host-cmd', cmd:'state'}` to '*'.
 *   - Theme and Notes post `{type:'htmlit:host-cmd', cmd}` (cmd theme, notes) to the frame's window with targetOrigin
 *     '*' (the frame's origin is opaque). Builds posts `{cmd:'builds', value}` with the opposite of the reported
 *     state. Nothing else rides along.
 *   - Fit puts the deck's frame full screen from Tellr (the frame cannot: a click in Tellr is not a click in the
 *     frame), and leaves full screen when the frame already is.
 *   - `htmlit:host-state` from the frame's window sets the pressed states: Theme (dark), Notes, Builds (and
 *     its label: Builds on / Builds off). Fit is pressed while the frame is full screen. A host-state from any other
 *     window is ignored, and a field that is not a boolean is ignored.
 *   - `htmlit:present` from the frame's window (the deck's own Present) calls onPresent; from any other window it
 *     does nothing.
 *
 * SABOTAGE (for the reviewer):
 *   - drop the source check on host-state       -> "another window" RED.
 *   - drop the source check on htmlit:present   -> "deck's own Present ... another window" RED.
 *   - post 'edit', or add an Edit button        -> "no Edit" RED.
 */
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { HtmlitDeckFrame } from './HtmlitDeckFrame';

const INFO = { version: 3, title: 'Churn story', mode: 'demo', updated_at: '2026-12-07T10:00:00Z', kit_version: '0.5.3' };

function mount(onPresent: (() => void) | undefined = vi.fn()) {
  const view = render(<HtmlitDeckFrame sessionId="s1" info={INFO} onPresent={onPresent} />);
  const frame = view.container.querySelector('iframe') as HTMLIFrameElement;
  const post = vi.spyOn(frame.contentWindow!, 'postMessage');
  return { ...view, frame, post, onPresent };
}

function bar() {
  return screen.getByRole('toolbar', { name: 'Deck toolbar' });
}

function button(name: string | RegExp) {
  return within(bar()).getByRole('button', { name });
}

function hostState(source: MessageEventSource | null, data: Record<string, unknown>) {
  act(() => {
    window.dispatchEvent(new MessageEvent('message', { source, data: { type: 'htmlit:host-state', version: 1, ...data } }));
  });
}

afterEach(() => {
  vi.restoreAllMocks();
  document.body.innerHTML = '';
});

describe('the deck toolbar in the header', () => {
  it("has html-it's buttons in html-it's order, then Talk track, and no Edit", () => {
    mount();
    const names = within(bar())
      .getAllByRole('button')
      .map((b) => b.getAttribute('aria-label') || b.textContent?.trim());
    expect(names).toEqual(['Theme', 'Notes', 'Fit', 'Builds on']);
    expect(within(bar()).queryByRole('button', { name: /edit/i })).toBeNull();
    const header = screen.getByTestId('htmlit-deck').firstElementChild as HTMLElement;
    const order = [...header.querySelectorAll('button, a')].map((el) => el.textContent?.trim());
    expect(order.slice(-1)).toEqual(['Talk track']);
    expect(order.indexOf('Builds on')).toBeLessThan(order.indexOf('Talk track'));
  });

  it('asks the deck for its state when the frame loads', () => {
    const { frame, post } = mount();
    fireEvent.load(frame);
    expect(post).toHaveBeenCalledWith({ type: 'htmlit:host-cmd', cmd: 'state' }, '*');
  });

  it.each([
    ['Theme', 'theme'],
    ['Notes', 'notes'],
  ])('%s posts the %s command, and only the command, to the frame', (label, cmd) => {
    const { post } = mount();
    fireEvent.click(button(label));
    expect(post).toHaveBeenCalledTimes(1);
    expect(post).toHaveBeenCalledWith({ type: 'htmlit:host-cmd', cmd }, '*');
  });

  it('Builds turns builds off, then on, following the reported state', () => {
    const { frame, post } = mount();
    fireEvent.click(button('Builds on'));
    expect(post).toHaveBeenLastCalledWith({ type: 'htmlit:host-cmd', cmd: 'builds', value: false }, '*');
    hostState(frame.contentWindow, { builds: false });
    fireEvent.click(button('Builds off'));
    expect(post).toHaveBeenLastCalledWith({ type: 'htmlit:host-cmd', cmd: 'builds', value: true }, '*');
  });

  // Print's PDF moved to Tellr's Export menu, which posts the same pdf command to the frame
  // (AppLayout.htmlitExport.test.tsx "PDF asks the deck"); the bar has no Print and no menu
  // (HtmlitDeckFrame.printMenu.test.tsx). Present moved to Tellr's page header: the bar has none, with or without
  // onPresent (below, and HtmlitDeckFrame.printMenu.test.tsx), and the deck's own Present still calls it (below).
  it('has no Present button, with or without onPresent', () => {
    mount();
    expect(within(bar()).queryByRole('button', { name: 'Present' })).toBeNull();
    document.body.innerHTML = '';
    render(<HtmlitDeckFrame sessionId="s1" info={INFO} />);
    expect(within(bar()).queryByRole('button', { name: 'Present' })).toBeNull();
  });

  it('Fit puts the frame full screen from Tellr, and leaves full screen when the frame is', async () => {
    const { frame, post } = mount();
    const request = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(frame, 'requestFullscreen', { value: request, configurable: true });
    const exit = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(document, 'exitFullscreen', { value: exit, configurable: true });

    fireEvent.click(button('Fit'));
    expect(request).toHaveBeenCalledTimes(1);
    expect(post).not.toHaveBeenCalled();

    Object.defineProperty(document, 'fullscreenElement', { value: frame, configurable: true });
    act(() => { document.dispatchEvent(new Event('fullscreenchange')); });
    expect(button('Fit').getAttribute('aria-pressed')).toBe('true');
    fireEvent.click(button('Fit'));
    expect(exit).toHaveBeenCalledTimes(1);

    Object.defineProperty(document, 'fullscreenElement', { value: null, configurable: true });
    act(() => { document.dispatchEvent(new Event('fullscreenchange')); });
    expect(button('Fit').getAttribute('aria-pressed')).toBe('false');
  });
});

describe('the bar reflects the deck', () => {
  it('starts with nothing pressed and Builds on', () => {
    mount();
    for (const name of ['Theme', 'Notes', 'Fit']) {
      expect(button(name).getAttribute('aria-pressed')).toBe('false');
    }
    expect(button('Builds on').getAttribute('aria-pressed')).toBe('true');
  });

  it("shows the deck's reported state: dark theme, notes, builds off", () => {
    const { frame } = mount();
    hostState(frame.contentWindow, { theme: 'dark', notes: true, present: true, builds: false, edit: true });
    expect(button('Theme').getAttribute('aria-pressed')).toBe('true');
    expect(button('Notes').getAttribute('aria-pressed')).toBe('true');
    expect(button('Builds off').getAttribute('aria-pressed')).toBe('false');

    hostState(frame.contentWindow, { theme: 'warm', notes: false, present: false, builds: true });
    expect(button('Theme').getAttribute('aria-pressed')).toBe('false');
    expect(button('Notes').getAttribute('aria-pressed')).toBe('false');
    expect(button('Builds on').getAttribute('aria-pressed')).toBe('true');
  });

  it('ignores a host-state from another window', () => {
    mount();
    const other = document.createElement('iframe');
    document.body.appendChild(other);
    hostState(other.contentWindow, { theme: 'dark', notes: true, builds: false });
    hostState(window, { theme: 'dark', notes: true, builds: false });
    hostState(null, { theme: 'dark', notes: true, builds: false });
    expect(button('Theme').getAttribute('aria-pressed')).toBe('false');
    expect(button('Notes').getAttribute('aria-pressed')).toBe('false');
    expect(button('Builds on').getAttribute('aria-pressed')).toBe('true');
  });

  it('ignores fields that are not booleans', () => {
    const { frame } = mount();
    hostState(frame.contentWindow, { theme: 42, notes: 'yes', present: 1, builds: 'off' });
    expect(button('Theme').getAttribute('aria-pressed')).toBe('false');
    expect(button('Notes').getAttribute('aria-pressed')).toBe('false');
    expect(button('Builds on').getAttribute('aria-pressed')).toBe('true');
  });

  it('starts over on a new version', () => {
    const { frame, rerender } = mount();
    hostState(frame.contentWindow, { theme: 'dark', builds: false });
    rerender(<HtmlitDeckFrame sessionId="s1" info={{ ...INFO, version: 4 }} onPresent={vi.fn()} />);
    expect(button('Theme').getAttribute('aria-pressed')).toBe('false');
    expect(button('Builds on').getAttribute('aria-pressed')).toBe('true');
  });
});

describe("the deck's own Present", () => {
  it("asks Tellr's Present", () => {
    const { frame, onPresent } = mount();
    act(() => {
      window.dispatchEvent(new MessageEvent('message', { source: frame.contentWindow, data: { type: 'htmlit:present', version: 1 } }));
    });
    expect(onPresent).toHaveBeenCalledTimes(1);
  });

  it('is ignored from another window, or with another type', () => {
    const { frame, onPresent } = mount();
    const other = document.createElement('iframe');
    document.body.appendChild(other);
    act(() => {
      window.dispatchEvent(new MessageEvent('message', { source: other.contentWindow, data: { type: 'htmlit:present' } }));
      window.dispatchEvent(new MessageEvent('message', { source: window, data: { type: 'htmlit:present' } }));
      window.dispatchEvent(new MessageEvent('message', { source: frame.contentWindow, data: { type: 'htmlit:presents' } }));
      window.dispatchEvent(new MessageEvent('message', { source: frame.contentWindow, data: 'htmlit:present' }));
    });
    expect(onPresent).not.toHaveBeenCalled();
  });
});
