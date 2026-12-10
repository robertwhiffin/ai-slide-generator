/**
 * Tellr's deck header runs the deck's toolbar (html-it tally item 53; Tellr's host_toolbar.py and present_via_host.py
 * kit patches).
 *
 * Contract:
 *   - The header bar has, in html-it's toolbar order: Theme, Notes and Fit, then the Talk track link. No Builds
 *     (Robert point 7, Task 2: builds only in Present; the editor's deck shows each slide finished and builds follow
 *     the deck's Present, HtmlitDeckFrame.builds.test.tsx), in any reported state. No
 *     Edit: Tellr handles no htmlit:edit-request. No Print and no Present (Morgan, 2026-12-09: one export and one
 *     Present, Tellr's): exports are Tellr's Export menu and Present is Tellr's page header
 *     (HtmlitDeckFrame.printMenu.test.tsx, AppLayout.htmlitExport.test.tsx).
 *   - When the frame loads, Tellr asks the deck for its state: `{type:'htmlit:host-cmd', cmd:'state'}` to '*'.
 *   - Theme and Notes post `{type:'htmlit:host-cmd', cmd}` (cmd theme, notes) to the frame's window with targetOrigin
 *     '*' (the frame's origin is opaque). Nothing else rides along.
 *   - Fit puts the deck's frame full screen from Tellr (the frame cannot: a click in Tellr is not a click in the
 *     frame), and leaves full screen when the frame already is.
 *   - `htmlit:host-state` from the frame's window sets the pressed states: Theme (dark), Notes. Fit is pressed while
 *     the frame is full screen. Its `builds` and `present` make the frame send `{cmd:'builds', value: present}` when
 *     they differ. A host-state from any other window is ignored (no pressed state, no command), and a field that is
 *     not a boolean is ignored (`present` counts only when it is `true`).
 *   - `htmlit:present` from the frame's window (the deck's own Present) calls onPresent; from any other window it
 *     does nothing.
 *
 * SABOTAGE (for the reviewer):
 *   - drop the source check on host-state       -> "another window" RED.
 *   - drop the source check on htmlit:present   -> "deck's own Present ... another window" RED.
 *   - post 'edit', or add an Edit button        -> "no Edit" RED.
 *   - keep a Builds button in any state         -> "html-it's buttons" and "no Builds button, whatever" RED.
 *   - read `present` as truthy, not `=== true`  -> "ignores fields that are not booleans" RED.
 *   - not send builds to a new version's frame  -> "starts over on a new version" RED.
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

const builds = (value: boolean) => ({ type: 'htmlit:host-cmd', cmd: 'builds', value });

/** Every builds command posted so far, in order. */
function buildsSent(post: ReturnType<typeof vi.spyOn>) {
  return post.mock.calls.filter(([message]) => (message as { cmd?: unknown } | null)?.cmd === 'builds');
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
    expect(names).toEqual(['Theme', 'Notes', 'Fit']);
    expect(within(bar()).queryByRole('button', { name: /edit/i })).toBeNull();
    const header = screen.getByTestId('htmlit-deck').firstElementChild as HTMLElement;
    const order = [...header.querySelectorAll('button, a')].map((el) => el.textContent?.trim());
    expect(order).toEqual(['Theme', 'Notes', 'Fit', 'Talk track']);
    expect(header.querySelector('a:last-of-type')?.textContent?.trim()).toBe('Talk track');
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

  // Replaces "Builds turns builds off, then on" (Robert point 7): nobody toggles builds from the bar now; the frame
  // follows the deck's Present instead, so builds turn on while presenting and off after, with no click.
  it('has no Builds button, whatever the deck reports, and follows Present instead', () => {
    const { frame, post } = mount();
    const header = screen.getByTestId('htmlit-deck').firstElementChild as HTMLElement;
    const noBuilds = () => {
      expect(within(bar()).queryByRole('button', { name: /builds/i })).toBeNull();
      expect(header.textContent ?? '').not.toMatch(/builds/i);
    };
    noBuilds();
    for (const state of [
      { present: false, builds: true },
      { present: true, builds: false },
      { present: true, builds: true },
      { present: false, builds: false },
    ]) {
      hostState(frame.contentWindow, state);
      noBuilds();
    }
    expect(buildsSent(post)).toEqual([[builds(false), '*'], [builds(true), '*']]);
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
  // Replaces "starts with nothing pressed and Builds on": the bar starts with every button unpressed, and there is
  // no Builds button to start on (the frame loads `&builds=off`, HtmlitDeckFrame.builds.test.tsx).
  it('starts with nothing pressed, and no Builds button', () => {
    const { post } = mount();
    for (const name of ['Theme', 'Notes', 'Fit']) {
      expect(button(name).getAttribute('aria-pressed')).toBe('false');
    }
    expect(within(bar()).queryByRole('button', { name: /builds/i })).toBeNull();
    expect(post).not.toHaveBeenCalled();
  });

  // The reported-state test: Theme and Notes still follow the deck; the reported builds and present no longer press
  // a button, they make the frame send builds = present when the two differ.
  it("shows the deck's reported state: dark theme and notes, and builds follow present", () => {
    const { frame, post } = mount();
    hostState(frame.contentWindow, { theme: 'dark', notes: true, present: true, builds: false, edit: true });
    expect(button('Theme').getAttribute('aria-pressed')).toBe('true');
    expect(button('Notes').getAttribute('aria-pressed')).toBe('true');
    expect(buildsSent(post)).toEqual([[builds(true), '*']]);

    hostState(frame.contentWindow, { theme: 'warm', notes: false, present: false, builds: true });
    expect(button('Theme').getAttribute('aria-pressed')).toBe('false');
    expect(button('Notes').getAttribute('aria-pressed')).toBe('false');
    expect(buildsSent(post)).toEqual([[builds(true), '*'], [builds(false), '*']]);
    expect(within(bar()).queryByRole('button', { name: /builds/i })).toBeNull();
  });

  it('ignores a host-state from another window', () => {
    const { post } = mount();
    const other = document.createElement('iframe');
    document.body.appendChild(other);
    const otherPost = vi.spyOn(other.contentWindow!, 'postMessage');
    for (const source of [other.contentWindow, window, null]) {
      hostState(source, { theme: 'dark', notes: true, present: true, builds: false });
      hostState(source, { theme: 'dark', notes: true, present: false, builds: true });
    }
    expect(button('Theme').getAttribute('aria-pressed')).toBe('false');
    expect(button('Notes').getAttribute('aria-pressed')).toBe('false');
    expect(post).not.toHaveBeenCalled();
    expect(otherPost).not.toHaveBeenCalled();
  });

  it('ignores fields that are not booleans', () => {
    const { frame, post } = mount();
    // builds is not a boolean: no builds command, whatever present says.
    hostState(frame.contentWindow, { theme: 42, notes: 'yes', present: 1, builds: 'off' });
    hostState(frame.contentWindow, { present: true, builds: 'on' });
    hostState(frame.contentWindow, { present: false, builds: 1 });
    expect(button('Theme').getAttribute('aria-pressed')).toBe('false');
    expect(button('Notes').getAttribute('aria-pressed')).toBe('false');
    expect(buildsSent(post)).toEqual([]);
    // present counts only when it is exactly true: 1 and 'true' are not presenting, so builds:false already agrees.
    hostState(frame.contentWindow, { present: 1, builds: false });
    hostState(frame.contentWindow, { present: 'true', builds: false });
    expect(buildsSent(post)).toEqual([]);
    // and with builds on, a present that is not exactly true turns builds off.
    hostState(frame.contentWindow, { present: 'yes', builds: true });
    expect(buildsSent(post)).toEqual([[builds(false), '*']]);
  });

  it('starts over on a new version', () => {
    const { frame, rerender, container } = mount();
    hostState(frame.contentWindow, { theme: 'dark', present: true, builds: true });
    rerender(<HtmlitDeckFrame sessionId="s1" info={{ ...INFO, version: 4 }} onPresent={vi.fn()} />);
    expect(button('Theme').getAttribute('aria-pressed')).toBe('false');
    expect(within(bar()).queryByRole('button', { name: /builds/i })).toBeNull();
    // The new frame loads with builds off; while the deck still presents, its first report turns builds back on.
    const next = container.querySelector('iframe') as HTMLIFrameElement;
    expect(next).not.toBe(frame);
    expect(next.getAttribute('src')).toMatch(/\?v=4&builds=off$/);
    const nextPost = vi.spyOn(next.contentWindow!, 'postMessage');
    hostState(next.contentWindow, { theme: 'warm', present: true, builds: false });
    expect(buildsSent(nextPost)).toEqual([[builds(true), '*']]);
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
