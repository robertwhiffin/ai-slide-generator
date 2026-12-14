/**
 * Tellr's deck header runs the deck's toolbar (html-it tally item 53; Tellr's host_toolbar.py and present_via_host.py
 * kit patches).
 *
 * Contract:
 *   - The header bar has, in html-it's toolbar order: Theme, Notes, Present, Fit, Print (a menu: PDF, PowerPoint
 *     (.pptx)) and Builds, then the Talk track link. No Edit: Tellr handles no htmlit:edit-request.
 *   - When the frame loads, Tellr asks the deck for its state: `{type:'htmlit:host-cmd', cmd:'state'}` to '*'.
 *   - Theme, Notes, Print's two items post `{type:'htmlit:host-cmd', cmd}` (cmd theme, notes, pdf, slides) to the
 *     frame's window with targetOrigin '*' (the frame's origin is opaque). Builds posts `{cmd:'builds', value}` with
 *     the opposite of the reported state. Nothing else rides along.
 *   - Present calls `onPresent` (AppLayout's Present, the same path as the page header's Present). No onPresent, no
 *     Present button.
 *   - Fit puts the deck's frame full screen from Tellr (the frame cannot: a click in Tellr is not a click in the
 *     frame), and leaves full screen when the frame already is.
 *   - `htmlit:host-state` from the frame's window sets the pressed states: Theme (dark), Notes, Present, Builds (and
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
    expect(names).toEqual(['Theme', 'Notes', 'Present', 'Fit', 'Print', 'Builds on']);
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

  it('Print opens a menu of PDF and PowerPoint (.pptx); each item posts its command and closes the menu', () => {
    const { post } = mount();
    expect(screen.queryByRole('menu')).toBeNull();
    fireEvent.click(button('Print'));
    expect(button('Print').getAttribute('aria-expanded')).toBe('true');
    const items = within(screen.getByRole('menu')).getAllByRole('menuitem');
    expect(items.map((i) => i.textContent)).toEqual(['PDF', 'PowerPoint (.pptx)']);
    fireEvent.click(items[0]);
    expect(post).toHaveBeenLastCalledWith({ type: 'htmlit:host-cmd', cmd: 'pdf' }, '*');
    expect(screen.queryByRole('menu')).toBeNull();

    fireEvent.click(button('Print'));
    fireEvent.click(within(screen.getByRole('menu')).getByRole('menuitem', { name: 'PowerPoint (.pptx)' }));
    expect(post).toHaveBeenLastCalledWith({ type: 'htmlit:host-cmd', cmd: 'slides' }, '*');
    expect(post).toHaveBeenCalledTimes(2);
  });

  it('Print closes on Escape and on a click elsewhere', () => {
    mount();
    fireEvent.click(button('Print'));
    fireEvent.keyDown(screen.getByRole('menu'), { key: 'Escape' });
    expect(screen.queryByRole('menu')).toBeNull();
    fireEvent.click(button('Print'));
    fireEvent.mouseDown(document.body);
    expect(screen.queryByRole('menu')).toBeNull();
  });

  it("Present calls Tellr's Present and posts nothing to the deck", () => {
    const { post, onPresent } = mount();
    fireEvent.click(button('Present'));
    expect(onPresent).toHaveBeenCalledTimes(1);
    expect(post).not.toHaveBeenCalled();
  });

  it('has no Present button without onPresent', () => {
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
    for (const name of ['Theme', 'Notes', 'Present', 'Fit']) {
      expect(button(name).getAttribute('aria-pressed')).toBe('false');
    }
    expect(button('Builds on').getAttribute('aria-pressed')).toBe('true');
  });

  it("shows the deck's reported state: dark theme, notes, presenter open, builds off", () => {
    const { frame } = mount();
    hostState(frame.contentWindow, { theme: 'dark', notes: true, present: true, builds: false, edit: true });
    expect(button('Theme').getAttribute('aria-pressed')).toBe('true');
    expect(button('Notes').getAttribute('aria-pressed')).toBe('true');
    expect(button('Present').getAttribute('aria-pressed')).toBe('true');
    expect(button('Builds off').getAttribute('aria-pressed')).toBe('false');

    hostState(frame.contentWindow, { theme: 'warm', notes: false, present: false, builds: true });
    expect(button('Theme').getAttribute('aria-pressed')).toBe('false');
    expect(button('Notes').getAttribute('aria-pressed')).toBe('false');
    expect(button('Present').getAttribute('aria-pressed')).toBe('false');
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
    expect(button('Present').getAttribute('aria-pressed')).toBe('false');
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
