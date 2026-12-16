/**
 * Tellr's deck header runs the deck's toolbar (html-it tally item 53; Tellr's host_toolbar.py and present_via_host.py
 * kit patches).
 *
 * Contract:
 *   - The header bar has, in html-it's toolbar order: Theme, Notes, Fit and Builds, then the Talk track link (Task 2b,
 *     Morgan 2026-12-10, reverses Task 2's "no Builds"). Builds shows only once the deck reports
 *     `{type:'htmlit:host-builds', version:1, has:true}` from the frame's window (builds_toggle.py), and hides again on
 *     `has:false`; a malformed report or one from another window changes nothing. It starts `Builds off`, unpressed
 *     (the frame loads `&builds=off`); its label and pressed state follow `host-state`'s `builds`, not the click. The
 *     Present rule is in HtmlitDeckFrame.builds.test.tsx. Task 12b (Morgan 2026-12-11) adds Tellr's own Edit toggle
 *     right after Builds (after Fit when Builds is hidden), for an editor only; it is not html-it's Edit (Tellr still
 *     handles no htmlit:edit-request, and the bar never posts `edit` until it is pressed; the toggle is pinned in
 *     HtmlitDeckFrame.editToggle.test.tsx). No Print and no Present (Morgan, 2026-12-09: one export and one
 *     Present, Tellr's): exports are Tellr's Export menu and Present is Tellr's page header
 *     (HtmlitDeckFrame.printMenu.test.tsx, AppLayout.htmlitExport.test.tsx).
 *   - When the frame loads, Tellr asks the deck for its state: `{type:'htmlit:host-cmd', cmd:'state'}` to '*'.
 *   - Theme and Notes post `{type:'htmlit:host-cmd', cmd}` (cmd theme, notes) to the frame's window with targetOrigin
 *     '*' (the frame's origin is opaque). Builds posts `{cmd:'builds', value}` with the opposite of the reported state.
 *     Nothing else rides along.
 *   - Fit puts the deck's frame full screen from Tellr (the frame cannot: a click in Tellr is not a click in the
 *     frame), and leaves full screen when the frame already is.
 *   - `htmlit:host-state` from the frame's window sets the pressed states: Theme (dark), Notes, Builds (and its label:
 *     Builds on / Builds off). Fit is pressed while the frame is full screen. Present opening (a report with
 *     `present: true` after one without) turns builds on once; closing puts back the person's own choice. A host-state
 *     from any other window is ignored (no pressed state, no command), and a field that is not a boolean is ignored
 *     (`present` counts only when it is `true`).
 *   - `htmlit:present` from the frame's window (the deck's own Present) calls onPresent; from any other window it
 *     does nothing.
 *
 * SABOTAGE (for the reviewer):
 *   - drop the source check on host-state       -> "another window" RED.
 *   - drop the source check on htmlit:present   -> "deck's own Present ... another window" RED.
 *   - post 'edit' unpressed, or put Edit before Builds or after Talk track -> "html-it's buttons" RED.
 *   - show Builds before host-builds has:true   -> "html-it's buttons" and "Builds shows only once" RED.
 *   - put Builds after Talk track or before Fit -> "html-it's buttons" RED.
 *   - flip the label on click                   -> "Builds posts the opposite ... follows host-state" RED.
 *   - read `present` as truthy, not `=== true`  -> "ignores fields that are not booleans" RED.
 *   - not send builds to a new version's frame  -> "starts over on a new version" RED.
 *   - keep hasBuilds across a new version       -> "starts over on a new version" RED.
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

/** The deck's builds report (builds_toggle.py): `{type:'htmlit:host-builds', version:1, has}`, or any raw data. */
function hostBuilds(source: MessageEventSource | null, data: unknown) {
  act(() => {
    window.dispatchEvent(new MessageEvent('message', { source, data }));
  });
}
const HAS = (has: boolean) => ({ type: 'htmlit:host-builds', version: 1, has });

function queryBuilds() {
  return within(bar()).queryByRole('button', { name: /builds/i });
}

afterEach(() => {
  vi.restoreAllMocks();
  document.body.innerHTML = '';
});

describe('the deck toolbar in the header', () => {
  // Task 2b reverses Task 2's "Theme, Notes, Fit only": Builds is back, fourth, once the deck says it has builds.
  // Task 12b reverses this test's "no Edit": Tellr's own Edit toggle follows Builds (Fit when Builds is hidden) for an
  // editor, and a viewer still has no Edit. Replaces "has html-it's buttons in html-it's order, Builds once the deck
  // has builds, then Talk track, and no Edit".
  it("has html-it's buttons in html-it's order, Builds once the deck has builds, Tellr's Edit, then Talk track", () => {
    const { frame, post } = mount();
    const names = () =>
      within(bar())
        .getAllByRole('button')
        .map((b) => b.getAttribute('aria-label') || b.textContent?.trim());
    const header = screen.getByTestId('htmlit-deck').firstElementChild as HTMLElement;
    const order = () => [...header.querySelectorAll('button, a')].map((el) => el.textContent?.trim());
    expect(names()).toEqual(['Theme', 'Notes', 'Fit', 'Edit']);
    expect(order()).toEqual(['Theme', 'Notes', 'Fit', 'Edit', 'Talk track']);

    hostBuilds(frame.contentWindow, HAS(true));
    expect(names()).toEqual(['Theme', 'Notes', 'Fit', 'Builds off', 'Edit']);
    expect(within(bar()).getAllByRole('button', { name: /edit/i })).toHaveLength(1);
    expect(order()).toEqual(['Theme', 'Notes', 'Fit', 'Builds off', 'Edit', 'Talk track']);
    expect(header.querySelector('a:last-of-type')?.textContent?.trim()).toBe('Talk track');
    // the bar posts no edit command until Edit is pressed
    expect(post.mock.calls.filter(([m]) => (m as { cmd?: unknown } | null)?.cmd === 'edit')).toEqual([]);

    // a viewer has no Edit
    document.body.innerHTML = '';
    const viewer = render(<HtmlitDeckFrame sessionId="s1" info={INFO} onPresent={vi.fn()} readOnly />);
    const viewerFrame = viewer.container.querySelector('iframe') as HTMLIFrameElement;
    hostBuilds(viewerFrame.contentWindow, HAS(true));
    expect(names()).toEqual(['Theme', 'Notes', 'Fit', 'Builds off']);
    expect(within(bar()).queryByRole('button', { name: /edit/i })).toBeNull();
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

  // Replaces Task 2's "has no Builds button, whatever the deck reports, and follows Present instead" (Task 2b): the
  // button is back, but only for a deck that reports it has builds; host-state alone never shows it.
  it('Builds shows only once the deck reports host-builds has:true from its own frame', () => {
    const { frame, post } = mount();
    const header = screen.getByTestId('htmlit-deck').firstElementChild as HTMLElement;
    const noBuilds = () => {
      expect(queryBuilds()).toBeNull();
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
    // Present opened once (builds were off): one builds on. Closing with builds already off sends nothing.
    expect(buildsSent(post)).toEqual([[builds(true), '*']]);

    // has:false, malformed reports, and reports from any other window show nothing
    const other = document.createElement('iframe');
    document.body.appendChild(other);
    hostBuilds(frame.contentWindow, HAS(false));
    noBuilds();
    for (const bad of [
      { type: 'htmlit:host-builds', version: 2, has: true },
      { type: 'htmlit:host-builds', version: '1', has: true },
      { type: 'htmlit:host-builds', has: true },
      { type: 'htmlit:host-builds', version: 1, has: 'true' },
      { type: 'htmlit:host-builds', version: 1, has: 1 },
      { type: 'htmlit:host-builds', version: 1 },
      { type: 'htmlit:host-build', version: 1, has: true },
      { type: 'htmlit:host-state', version: 1, has: true, hasBuilds: true },
      'htmlit:host-builds',
      null,
    ]) {
      hostBuilds(frame.contentWindow, bad);
      noBuilds();
    }
    for (const source of [other.contentWindow, window, null]) {
      hostBuilds(source, HAS(true));
      noBuilds();
    }

    hostBuilds(frame.contentWindow, HAS(true));
    expect(queryBuilds()?.textContent?.trim()).toBe('Builds off');
    // a later has:false hides it again; a malformed one leaves it as it is
    hostBuilds(frame.contentWindow, { type: 'htmlit:host-builds', version: 1, has: 'no' });
    expect(queryBuilds()).not.toBeNull();
    hostBuilds(frame.contentWindow, HAS(false));
    noBuilds();
    // the report itself posts nothing
    expect(buildsSent(post)).toEqual([[builds(true), '*']]);
  });

  it('Builds posts the opposite of the reported state, and its label follows host-state, not the click', () => {
    const { frame, post } = mount();
    hostBuilds(frame.contentWindow, HAS(true));
    expect(post).not.toHaveBeenCalled();
    fireEvent.click(button('Builds off'));
    expect(post).toHaveBeenCalledTimes(1);
    expect(post).toHaveBeenCalledWith({ type: 'htmlit:host-cmd', cmd: 'builds', value: true }, '*');
    // nothing changes until the deck reports it
    expect(button('Builds off').getAttribute('aria-pressed')).toBe('false');
    hostState(frame.contentWindow, { present: false, builds: true });
    expect(button('Builds on').getAttribute('aria-pressed')).toBe('true');
    // that first report also hid the deck's own toolbar; nothing else was sent
    expect(post.mock.calls).toEqual([
      [{ type: 'htmlit:host-cmd', cmd: 'builds', value: true }, '*'],
      [{ type: 'htmlit:host-cmd', cmd: 'toolbar', value: false }, '*'],
    ]);
    post.mockClear();
    fireEvent.click(button('Builds on'));
    expect(post.mock.calls).toEqual([[{ type: 'htmlit:host-cmd', cmd: 'builds', value: false }, '*']]);
    expect(button('Builds on').getAttribute('aria-pressed')).toBe('true');
    hostState(frame.contentWindow, { present: false, builds: false });
    expect(button('Builds off').getAttribute('aria-pressed')).toBe('false');
    expect(post).toHaveBeenCalledTimes(1);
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
  // Replaces Task 2's "starts with nothing pressed, and no Builds button" (Task 2b): every button starts unpressed,
  // and Builds, once the deck reports it has builds, starts off (the frame loads `&builds=off`).
  it('starts with nothing pressed, and Builds off once the deck has builds', () => {
    const { frame, post } = mount();
    for (const name of ['Theme', 'Notes', 'Fit']) {
      expect(button(name).getAttribute('aria-pressed')).toBe('false');
    }
    expect(queryBuilds()).toBeNull();
    hostBuilds(frame.contentWindow, HAS(true));
    expect(button('Builds off').getAttribute('aria-pressed')).toBe('false');
    expect(within(bar()).queryByRole('button', { name: 'Builds on' })).toBeNull();
    expect(post).not.toHaveBeenCalled();
  });

  // The reported-state test (Task 2b): Theme, Notes and Builds follow the deck; Present opening turns builds on, and
  // closing puts back the person's own choice (off: they never pressed Builds).
  it("shows the deck's reported state: dark theme, notes, builds; Present opening and closing", () => {
    const { frame, post } = mount();
    hostBuilds(frame.contentWindow, HAS(true));
    hostState(frame.contentWindow, { theme: 'dark', notes: true, present: true, builds: false, edit: true });
    expect(button('Theme').getAttribute('aria-pressed')).toBe('true');
    expect(button('Notes').getAttribute('aria-pressed')).toBe('true');
    expect(button('Builds off').getAttribute('aria-pressed')).toBe('false');
    expect(buildsSent(post)).toEqual([[builds(true), '*']]);

    hostState(frame.contentWindow, { theme: 'warm', notes: false, present: false, builds: true });
    expect(button('Theme').getAttribute('aria-pressed')).toBe('false');
    expect(button('Notes').getAttribute('aria-pressed')).toBe('false');
    expect(button('Builds on').getAttribute('aria-pressed')).toBe('true');
    expect(buildsSent(post)).toEqual([[builds(true), '*'], [builds(false), '*']]);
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
    hostBuilds(frame.contentWindow, HAS(true));
    // builds is not a boolean: no builds command, whatever present says, and the label stays as it was.
    hostState(frame.contentWindow, { theme: 42, notes: 'yes', present: 1, builds: 'off' });
    hostState(frame.contentWindow, { present: true, builds: 'on' });
    hostState(frame.contentWindow, { present: false, builds: 1 });
    expect(button('Theme').getAttribute('aria-pressed')).toBe('false');
    expect(button('Notes').getAttribute('aria-pressed')).toBe('false');
    expect(button('Builds off').getAttribute('aria-pressed')).toBe('false');
    expect(buildsSent(post)).toEqual([]);
    // present counts only when it is exactly true: 1, 'true' and 'yes' are not presenting, and outside Present
    // nothing is enforced (Task 2b: Task 2 turned builds off here).
    hostState(frame.contentWindow, { present: 1, builds: false });
    hostState(frame.contentWindow, { present: 'true', builds: false });
    hostState(frame.contentWindow, { present: 'yes', builds: true });
    expect(buildsSent(post)).toEqual([]);
    // the `present: true` with builds 'on' above did not count as Present opening: this one does.
    hostState(frame.contentWindow, { present: true, builds: false });
    expect(buildsSent(post)).toEqual([[builds(true), '*']]);
    // and a present of 1 is not presenting: Present closes, and builds go back off.
    hostState(frame.contentWindow, { present: 1, builds: true });
    expect(buildsSent(post)).toEqual([[builds(true), '*'], [builds(false), '*']]);
  });

  it('starts over on a new version', () => {
    const { frame, rerender, container } = mount();
    hostBuilds(frame.contentWindow, HAS(true));
    hostState(frame.contentWindow, { theme: 'dark', present: true, builds: true });
    expect(button('Builds on').getAttribute('aria-pressed')).toBe('true');
    rerender(<HtmlitDeckFrame sessionId="s1" info={{ ...INFO, version: 4 }} onPresent={vi.fn()} />);
    expect(button('Theme').getAttribute('aria-pressed')).toBe('false');
    // the new frame has not said it has builds yet
    expect(queryBuilds()).toBeNull();
    // The new frame loads with builds off; while the deck still presents, its first report turns builds back on.
    const next = container.querySelector('iframe') as HTMLIFrameElement;
    expect(next).not.toBe(frame);
    expect(next.getAttribute('src')).toMatch(/\?v=4&builds=off$/);
    const nextPost = vi.spyOn(next.contentWindow!, 'postMessage');
    hostState(next.contentWindow, { theme: 'warm', present: true, builds: false });
    expect(buildsSent(nextPost)).toEqual([[builds(true), '*']]);
    // its own report shows Builds again, off until the deck says otherwise; the old frame's report does nothing
    hostBuilds(frame.contentWindow, HAS(true));
    expect(queryBuilds()).toBeNull();
    hostBuilds(next.contentWindow, HAS(true));
    expect(button('Builds off').getAttribute('aria-pressed')).toBe('false');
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
