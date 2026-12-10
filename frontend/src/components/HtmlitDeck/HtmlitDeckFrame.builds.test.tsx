/**
 * Builds off in the editor, on in Present (Robert point 7, Task 2; revised by Task 2b, Morgan 2026-12-10).
 *
 * Contract:
 *   - The frame loads `${htmlitFileUrl(sessionId, 'deck.html')}?v=<version>&builds=off`, so the editor's deck opens on
 *     each slide's finished view (the kit reads `?builds=off`). A new version keeps the query.
 *   - Task 2b replaces Task 2's "builds = present" rule. On each `htmlit:host-state` from the frame's own window with a
 *     boolean `builds` (`present = data.present === true`):
 *       - Present opening (present, and the last report was not presenting): when builds are off, post exactly
 *         `{type:'htmlit:host-cmd', cmd:'builds', value:true}` to the frame's window with target '*'. Once.
 *       - While presenting: nothing (the presenter's own Builds toggle wins).
 *       - Present closing: when the deck differs from the person's own choice, post `{cmd:'builds', value: <choice>}`.
 *         The choice is off unless the person turned Builds on in the editor before Present; a click during Present
 *         acts on the presented deck but does not change what closing puts back.
 *       - Outside Present: nothing is enforced.
 *     A report with no boolean `builds` posts nothing and changes nothing. A host-state from any other window posts
 *     nothing at all.
 *   - A new version (a new frame) opens with builds off and forgets the person's choice and the last present.
 *   - With builds on, the Read aloud drawer shows and saves the line of the build on screen (`<slide id>/<n>`,
 *     labelled `· build <n+1>`).
 *   - Viewers (`readOnly`) get the Builds button too; it changes only their view and never saves.
 *
 * SABOTAGE (for the reviewer):
 *   - drop `&builds=off` from src                   -> "loads the deck with builds off" RED.
 *   - keep Task 2's `value: present` rule           -> the four-combination table and "outside Present" RED.
 *   - enforce builds while presenting               -> "whole presenting session" RED.
 *   - restore off whatever the person chose         -> "had turned them on before Present" RED.
 *   - set the choice on a click during Present      -> "a click during Present" RED.
 *   - keep the choice across a new version          -> "a new version opens with builds off" RED.
 *   - update wasPresent on a non-boolean report     -> "no builds field ... changes nothing" RED.
 *   - drop the source check                         -> "another window" RED.
 */
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { HtmlitDeckFrame } from './HtmlitDeckFrame';
import { api, htmlitFileUrl } from '../../services/api';

const INFO = { version: 3, title: 'Churn story', mode: 'demo', updated_at: '2026-12-07T10:00:00Z', kit_version: '0.5.3' };
const HIDE = { type: 'htmlit:host-cmd', cmd: 'toolbar', value: false };
const builds = (value: boolean) => ({ type: 'htmlit:host-cmd', cmd: 'builds', value });

function frameOf(container: HTMLElement): HTMLIFrameElement {
  const frames = container.querySelectorAll('iframe');
  expect(frames).toHaveLength(1);
  return frames[0] as HTMLIFrameElement;
}

function mount(props: Partial<React.ComponentProps<typeof HtmlitDeckFrame>> = {}) {
  const view = render(<HtmlitDeckFrame sessionId="s1" info={INFO} onPresent={vi.fn()} {...props} />);
  const frame = frameOf(view.container);
  const post = vi.spyOn(frame.contentWindow!, 'postMessage');
  return { ...view, frame, post };
}

function hostBuilds(source: MessageEventSource | null, has: boolean) {
  act(() => {
    window.dispatchEvent(new MessageEvent('message', { source, data: { type: 'htmlit:host-builds', version: 1, has } }));
  });
}

function buildsButton() {
  return within(screen.getByRole('toolbar', { name: 'Deck toolbar' })).getByRole('button', { name: /^Builds (on|off)$/ });
}

/** Tellr's Builds button: one click, which posts exactly one message. */
function clickBuilds(post: ReturnType<typeof vi.spyOn>) {
  const before = post.mock.calls.length;
  fireEvent.click(buildsButton());
  expect(post.mock.calls.length).toBe(before + 1);
}

function hostState(source: MessageEventSource | null, data: Record<string, unknown>) {
  act(() => {
    window.dispatchEvent(new MessageEvent('message', { source, data: { type: 'htmlit:host-state', version: 1, ...data } }));
  });
}

/** Mount, let the deck say it has builds and send its first (not presenting, builds off) report, which hides its
 * toolbar, then watch only what follows. */
function mountPrimed(props: Partial<React.ComponentProps<typeof HtmlitDeckFrame>> = {}) {
  const mounted = mount(props);
  hostBuilds(mounted.frame.contentWindow, true);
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

describe('Present turns builds on, and closing puts back the person\'s choice', () => {
  // Replaces Task 2's table, where {present:false, builds:true} posted builds off: outside Present nothing is enforced.
  it.each([
    [{ present: true, builds: false }, [[builds(true), '*']]],
    [{ present: false, builds: true }, []],
    [{ present: false, builds: false }, []],
    [{ present: true, builds: true }, []],
  ])('after a report that was not presenting, a host-state %j posts exactly %j', (state, expected) => {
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

  // Replaces Task 2's "one command per mismatched report": while presenting the presenter's toggle wins.
  it('follows a whole presenting session: on once at opening, nothing while presenting, the choice back at closing', () => {
    const { frame, post } = mountPrimed();
    hostState(frame.contentWindow, { present: true, builds: false }); // presenter opens
    hostState(frame.contentWindow, { present: true, builds: true }); // the deck applied it
    hostState(frame.contentWindow, { present: true, builds: false }); // the presenter's toggle: off
    hostState(frame.contentWindow, { present: true, builds: false }); // a later report, nothing new
    hostState(frame.contentWindow, { present: true, builds: true }); // the presenter's toggle: on
    hostState(frame.contentWindow, { present: false, builds: true }); // presenter closes
    hostState(frame.contentWindow, { present: false, builds: false }); // the deck applied it
    hostState(frame.contentWindow, { present: false, builds: true }); // outside Present: not enforced
    expect(post.mock.calls).toEqual([[builds(true), '*'], [builds(false), '*']]);
  });

  it('closing when the presenter already turned builds off posts nothing: the deck already shows the choice', () => {
    const { frame, post } = mountPrimed();
    hostState(frame.contentWindow, { present: true, builds: false });
    hostState(frame.contentWindow, { present: true, builds: true });
    hostState(frame.contentWindow, { present: true, builds: false });
    hostState(frame.contentWindow, { present: false, builds: false });
    expect(post.mock.calls).toEqual([[builds(true), '*']]);
  });

  it('Present opening with builds already on (the person turned them on) posts nothing', () => {
    const { frame, post } = mountPrimed();
    clickBuilds(post);
    expect(post.mock.calls).toEqual([[builds(true), '*']]);
    hostState(frame.contentWindow, { present: false, builds: true });
    hostState(frame.contentWindow, { present: true, builds: true });
    expect(post.mock.calls).toEqual([[builds(true), '*']]);
  });

  it('closing puts builds back on when the person had turned them on before Present', () => {
    const { frame, post } = mountPrimed();
    clickBuilds(post); // Builds off -> on
    hostState(frame.contentWindow, { present: false, builds: true });
    hostState(frame.contentWindow, { present: true, builds: true }); // presenter opens
    hostState(frame.contentWindow, { present: true, builds: false }); // the presenter's toggle: off
    hostState(frame.contentWindow, { present: false, builds: false }); // presenter closes
    expect(post.mock.calls).toEqual([[builds(true), '*'], [builds(true), '*']]);
    hostState(frame.contentWindow, { present: false, builds: true }); // the deck applied it
    expect(post.mock.calls).toHaveLength(2);
  });

  it('a person who turned Builds on and off again gets off back at closing', () => {
    const { frame, post } = mountPrimed();
    clickBuilds(post); // on
    hostState(frame.contentWindow, { present: false, builds: true });
    clickBuilds(post); // off
    hostState(frame.contentWindow, { present: false, builds: false });
    hostState(frame.contentWindow, { present: true, builds: false }); // presenter opens
    hostState(frame.contentWindow, { present: true, builds: true });
    hostState(frame.contentWindow, { present: false, builds: true }); // presenter closes
    expect(post.mock.calls).toEqual([
      [builds(true), '*'],
      [builds(false), '*'],
      [builds(true), '*'],
      [builds(false), '*'],
    ]);
  });

  it('a click during Present acts on the presented deck but does not change what closing puts back', () => {
    // never turned on: a click on during Present, closing still puts back off
    const first = mountPrimed();
    hostState(first.frame.contentWindow, { present: true, builds: false }); // opens: on
    hostState(first.frame.contentWindow, { present: true, builds: true });
    clickBuilds(first.post); // Builds on -> off, on the presented deck
    hostState(first.frame.contentWindow, { present: true, builds: false });
    clickBuilds(first.post); // and on again
    hostState(first.frame.contentWindow, { present: true, builds: true });
    hostState(first.frame.contentWindow, { present: false, builds: true }); // closes: back to off
    expect(first.post.mock.calls).toEqual([
      [builds(true), '*'],
      [builds(false), '*'],
      [builds(true), '*'],
      [builds(false), '*'],
    ]);
    first.unmount();
    document.body.innerHTML = '';

    // turned on before Present: a click off during Present, closing still puts back on
    const second = mountPrimed();
    clickBuilds(second.post); // on, the person's own choice
    hostState(second.frame.contentWindow, { present: false, builds: true });
    hostState(second.frame.contentWindow, { present: true, builds: true }); // opens: already on
    clickBuilds(second.post); // off, during Present
    hostState(second.frame.contentWindow, { present: true, builds: false });
    hostState(second.frame.contentWindow, { present: false, builds: false }); // closes: back to on
    expect(second.post.mock.calls).toEqual([
      [builds(true), '*'],
      [builds(false), '*'],
      [builds(true), '*'],
    ]);
  });

  it('a new version opens with builds off and forgets the person\'s choice', () => {
    const { frame, post, container, rerender } = mountPrimed();
    clickBuilds(post); // on
    hostState(frame.contentWindow, { present: false, builds: true });
    expect(buildsButton().textContent?.trim()).toBe('Builds on');

    rerender(<HtmlitDeckFrame sessionId="s1" info={{ ...INFO, version: 4 }} onPresent={vi.fn()} />);
    const next = frameOf(container);
    expect(next).not.toBe(frame);
    expect(next.getAttribute('src')).toBe(`${htmlitFileUrl('s1', 'deck.html')}?v=4&builds=off`);
    const nextPost = vi.spyOn(next.contentWindow!, 'postMessage');
    hostBuilds(next.contentWindow, true);
    expect(buildsButton().textContent?.trim()).toBe('Builds off');
    expect(buildsButton().getAttribute('aria-pressed')).toBe('false');
    // the new deck's first report (builds off, from its address) is not turned back on
    hostState(next.contentWindow, { present: false, builds: false });
    expect(nextPost.mock.calls).toEqual([[HIDE, '*']]);
    // and the forgotten choice is off: Present closing puts back off
    hostState(next.contentWindow, { present: true, builds: false });
    hostState(next.contentWindow, { present: true, builds: true });
    hostState(next.contentWindow, { present: false, builds: true });
    expect(nextPost.mock.calls).toEqual([[HIDE, '*'], [builds(true), '*'], [builds(false), '*']]);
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

  it('a report from another window does not count as Present opening for the frame', () => {
    const { frame, post } = mountPrimed();
    const other = document.createElement('iframe');
    document.body.appendChild(other);
    hostState(other.contentWindow, { present: true, builds: true });
    hostState(frame.contentWindow, { present: true, builds: false });
    expect(post.mock.calls).toEqual([[builds(true), '*']]);
  });

  it('a report with no builds field posts nothing and changes nothing', () => {
    const { frame, post } = mountPrimed();
    hostState(frame.contentWindow, { present: true });
    hostState(frame.contentWindow, { theme: 'dark', notes: true, present: true });
    expect(post).not.toHaveBeenCalled();
    // the reports above did not count as Present opening: this one does
    hostState(frame.contentWindow, { present: true, builds: false });
    expect(post.mock.calls).toEqual([[builds(true), '*']]);
    hostState(frame.contentWindow, { present: false });
    expect(post.mock.calls).toEqual([[builds(true), '*']]);
    // nor did the one above count as closing: this one does
    hostState(frame.contentWindow, { present: false, builds: true });
    expect(post.mock.calls).toEqual([[builds(true), '*'], [builds(false), '*']]);
  });

  it('a report with no builds field, as the first report, only hides the toolbar', () => {
    const { frame, post } = mount();
    hostState(frame.contentWindow, { present: true });
    expect(post.mock.calls).toEqual([[HIDE, '*']]);
  });
});

describe('with builds on, the drawer follows each build', () => {
  const WHERE = { type: 'htmlit:host-where', version: 1, slideId: 'story', title: 'The story', notesId: 'story/notes', notes: '' };

  function where(source: MessageEventSource | null, data: Record<string, unknown>) {
    act(() => {
      window.dispatchEvent(new MessageEvent('message', { source, data: { ...WHERE, ...data } }));
    });
  }

  it('shows and saves the line of the build on screen, then the whole-slide line once builds are off', async () => {
    const save = vi.spyOn(api, 'saveHtmlitLine').mockResolvedValue({ id: 'story/0', text: 'First, the spike.', version: 4 });
    const { frame, post } = mountPrimed();
    clickBuilds(post);
    expect(post.mock.calls).toEqual([[builds(true), '*']]);
    hostState(frame.contentWindow, { present: false, builds: true });
    expect(buildsButton().textContent?.trim()).toBe('Builds on');
    where(frame.contentWindow, { build: 0, sayId: 'story/0', say: 'The first build.' });
    const drawer = screen.getByTestId('htmlit-lines-drawer');
    expect(within(drawer).getByText('The story · build 1')).toBeTruthy();
    expect(within(drawer).getByText('The first build.')).toBeTruthy();

    fireEvent.click(within(drawer).getByRole('button', { name: /edit read aloud/i }));
    fireEvent.change(within(drawer).getByRole('textbox'), { target: { value: 'First, the spike.' } });
    await act(async () => {
      fireEvent.click(within(drawer).getByRole('button', { name: 'Save' }));
    });
    expect(save).toHaveBeenCalledWith('s1', 'story/0', 'First, the spike.', 3);

    where(frame.contentWindow, { build: 1, sayId: 'story/1', say: 'The second build.' });
    expect(within(drawer).getByText('The story · build 2')).toBeTruthy();

    clickBuilds(post);
    hostState(frame.contentWindow, { present: false, builds: false });
    where(frame.contentWindow, { build: 'settled', sayId: 'story/whole', say: 'The whole slide.' });
    expect(within(drawer).getByText('The story · whole slide')).toBeTruthy();
    expect(within(drawer).getByText('The whole slide.')).toBeTruthy();
  });
});

describe('viewers get the Builds toggle', () => {
  it('a read-only viewer sees Builds, and it sends the command and saves nothing', () => {
    const save = vi.spyOn(api, 'saveHtmlitLine');
    const onVersion = vi.fn();
    const { frame, post } = mountPrimed({ readOnly: true, onVersion });
    expect(buildsButton().textContent?.trim()).toBe('Builds off');
    clickBuilds(post);
    expect(post.mock.calls).toEqual([[builds(true), '*']]);
    hostState(frame.contentWindow, { present: false, builds: true });
    expect(buildsButton().getAttribute('aria-pressed')).toBe('true');
    clickBuilds(post);
    expect(post.mock.calls).toEqual([[builds(true), '*'], [builds(false), '*']]);
    expect(save).not.toHaveBeenCalled();
    expect(onVersion).not.toHaveBeenCalled();
  });
});
