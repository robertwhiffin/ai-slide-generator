/**
 * The Read aloud and Notes drawer under an html-it deck (Morgan, 2026-12-07; notes-editing review Option B).
 *
 * Contract:
 *   - The drawer follows the deck: each `htmlit:host-where` from the frame (host_toolbar.py) sets the line on screen
 *     (`sayId`, `say`) and the topic's notes (`notesId`, `notes`). A report from any other window is ignored.
 *   - Tabs "Read aloud" and "Notes" (role tab). Read-only (`readOnly`): the text, and no Edit.
 *   - Edit, then Save: `api.saveHtmlitLine(sessionId, id, text, version)`. On success the frame gets
 *     `{type:'htmlit:host-cmd', cmd:'line', id, text}` so the deck and an open presenter update in place, and
 *     `onVersion(newVersion)` is called. The frame is NOT reloaded for that version: same element, same src. A version
 *     from anywhere else (a chat turn, a collaborator) still reloads it. The next save sends the new version.
 *   - A failed save keeps the editor open and shows the reason.
 *   - An editable frame registers its saver with the bridge (`setHtmlitLineSaver`) for the presenter's edits; a
 *     read-only one registers none, and unmounting clears it.
 *
 * SABOTAGE (for the reviewer):
 *   - key the frame on info.version again            -> "is not reloaded" RED.
 *   - drop the source check on host-where            -> "another window" RED.
 *   - skip the line command after a save             -> "updates the deck in place" RED.
 *   - register the saver when read-only              -> "read-only registers none" RED.
 */
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const saveHtmlitLine = vi.fn();
vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/api')>();
  return { ...actual, api: { ...actual.api, saveHtmlitLine: (...args: unknown[]) => saveHtmlitLine(...args) } };
});
const setHtmlitLineSaver = vi.fn();
vi.mock('./presentBridge', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./presentBridge')>();
  return { ...actual, setHtmlitLineSaver: (...args: unknown[]) => setHtmlitLineSaver(...args) };
});

import { HtmlitDeckFrame } from './HtmlitDeckFrame';

const INFO = { version: 3, title: 'Churn story', mode: 'demo', updated_at: '2026-12-07T10:00:00Z', kit_version: '0.5.3' };
const WHERE = {
  type: 'htmlit:host-where', version: 1, slideId: 'title', title: 'Title', build: 'settled',
  sayId: 'title/settled', say: 'Welcome, everyone.', notesId: 'title/notes', notes: 'Thank the room.\n\nThen the goal.',
};

function frameOf(container: HTMLElement) {
  return container.querySelector('iframe') as HTMLIFrameElement;
}

function where(source: MessageEventSource | null, data: Record<string, unknown> = {}) {
  act(() => {
    window.dispatchEvent(new MessageEvent('message', { source, data: { ...WHERE, ...data } }));
  });
}

function drawer() {
  return screen.getByTestId('htmlit-lines-drawer');
}

function mount(props: Partial<React.ComponentProps<typeof HtmlitDeckFrame>> = {}) {
  const onVersion = vi.fn();
  const view = render(<HtmlitDeckFrame sessionId="s1" info={INFO} onPresent={vi.fn()} onVersion={onVersion} {...props} />);
  return { ...view, onVersion };
}

beforeEach(() => {
  saveHtmlitLine.mockReset();
  setHtmlitLineSaver.mockReset();
});

afterEach(() => {
  vi.restoreAllMocks();
  document.body.innerHTML = '';
});

describe('the Read aloud and Notes drawer', () => {
  it('follows the line the deck reports, and the topic notes', () => {
    const { container } = mount();
    expect(within(drawer()).getByText(/step through the deck/i)).toBeTruthy();
    where(frameOf(container).contentWindow);
    expect(within(drawer()).getByText('Welcome, everyone.')).toBeTruthy();
    where(frameOf(container).contentWindow, { sayId: 'story/0', say: 'The first build.', build: 0, title: 'The story' });
    expect(within(drawer()).getByText('The first build.')).toBeTruthy();
    fireEvent.click(within(drawer()).getByRole('tab', { name: 'Notes' }));
    expect(within(drawer()).getByText(/Thank the room\./)).toBeTruthy();
  });

  it('ignores a report from another window', () => {
    mount();
    where(window, { say: 'From elsewhere.' });
    expect(within(drawer()).queryByText('From elsewhere.')).toBeNull();
  });

  it('is read-only for a viewer, and a read-only frame registers no saver', () => {
    const { container } = mount({ readOnly: true });
    where(frameOf(container).contentWindow);
    expect(within(drawer()).getByText('Welcome, everyone.')).toBeTruthy();
    expect(within(drawer()).queryByRole('button', { name: /edit/i })).toBeNull();
    expect(setHtmlitLineSaver).not.toHaveBeenCalledWith(expect.any(Function));
  });

  it('saves an edit, updates the deck in place, and does not reload the frame for that version', async () => {
    saveHtmlitLine.mockResolvedValue({ id: 'title/settled', text: 'Good morning.', version: 4 });
    const { container, rerender, onVersion } = mount();
    const frame = frameOf(container);
    const post = vi.spyOn(frame.contentWindow!, 'postMessage');
    where(frame.contentWindow);
    fireEvent.click(within(drawer()).getByRole('button', { name: /edit read aloud/i }));
    const box = within(drawer()).getByRole('textbox');
    expect((box as HTMLTextAreaElement).value).toBe('Welcome, everyone.');
    fireEvent.change(box, { target: { value: 'Good morning.' } });
    await act(async () => {
      fireEvent.click(within(drawer()).getByRole('button', { name: 'Save' }));
    });
    expect(saveHtmlitLine).toHaveBeenCalledWith('s1', 'title/settled', 'Good morning.', 3);
    expect(post).toHaveBeenCalledWith({ type: 'htmlit:host-cmd', cmd: 'line', id: 'title/settled', text: 'Good morning.' }, '*');
    expect(onVersion).toHaveBeenCalledWith(4);
    expect(within(drawer()).queryByRole('textbox')).toBeNull();

    rerender(<HtmlitDeckFrame sessionId="s1" info={{ ...INFO, version: 4 }} onPresent={vi.fn()} onVersion={onVersion} />);
    expect(frameOf(container)).toBe(frame);
    expect(frame.getAttribute('src')).toMatch(/\?v=3&builds=off$/);
    expect(screen.getByText('Version 4')).toBeTruthy();

    // the next save sends the new version
    saveHtmlitLine.mockResolvedValue({ id: 'title/notes', text: 'x', version: 5 });
    fireEvent.click(within(drawer()).getByRole('tab', { name: 'Notes' }));
    fireEvent.click(within(drawer()).getByRole('button', { name: /edit notes/i }));
    await act(async () => {
      fireEvent.click(within(drawer()).getByRole('button', { name: 'Save' }));
    });
    expect(saveHtmlitLine).toHaveBeenLastCalledWith('s1', 'title/notes', 'Thank the room.\n\nThen the goal.', 4);
  });

  it('still reloads the frame for a version from a chat turn or a collaborator', () => {
    const { container, rerender } = mount();
    const first = frameOf(container);
    rerender(<HtmlitDeckFrame sessionId="s1" info={{ ...INFO, version: 9 }} onPresent={vi.fn()} />);
    expect(frameOf(container)).not.toBe(first);
    expect(frameOf(container).getAttribute('src')).toMatch(/\?v=9&builds=off$/);
  });

  it('keeps the editor open and shows why a save failed', async () => {
    saveHtmlitLine.mockRejectedValue(new Error('The deck changed. Reload it and try again.'));
    const { container, onVersion } = mount();
    where(frameOf(container).contentWindow);
    fireEvent.click(within(drawer()).getByRole('button', { name: /edit read aloud/i }));
    await act(async () => {
      fireEvent.click(within(drawer()).getByRole('button', { name: 'Save' }));
    });
    expect(within(drawer()).getByRole('textbox')).toBeTruthy();
    expect(within(drawer()).getByText('The deck changed. Reload it and try again.')).toBeTruthy();
    expect(onVersion).not.toHaveBeenCalled();
  });

  it("registers its saver for the presenter's edits, and clears it when it goes", async () => {
    saveHtmlitLine.mockResolvedValue({ id: 'title/settled', text: 'From the presenter.', version: 4 });
    const { container, unmount, onVersion } = mount();
    const saver = setHtmlitLineSaver.mock.calls.map((c) => c[0]).find((s) => typeof s === 'function');
    expect(saver).toBeTypeOf('function');
    const post = vi.spyOn(frameOf(container).contentWindow!, 'postMessage');
    await act(async () => {
      await saver('title/settled', 'From the presenter.');
    });
    expect(saveHtmlitLine).toHaveBeenCalledWith('s1', 'title/settled', 'From the presenter.', 3);
    expect(post).toHaveBeenCalledWith({ type: 'htmlit:host-cmd', cmd: 'line', id: 'title/settled', text: 'From the presenter.' }, '*');
    expect(onVersion).toHaveBeenCalledWith(4);
    unmount();
    expect(setHtmlitLineSaver).toHaveBeenLastCalledWith(null);
  });
});
