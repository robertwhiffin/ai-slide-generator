/**
 * The whole-branch review's frame findings (final-review.md, 2026-12-11): I1, I2, M2, M3 and M4.
 *
 * Contract:
 *   - I1. Every person-edit save the frame makes (typed text, a box, a line, the look) runs one at a time, in order.
 *     A save starts only once the one before it has settled, and it reads the latest version then: two quick edits
 *     both save, the second with the version the first returned. Each kind keeps its own revert, Retry and hold.
 *   - I2. The person's own text, layout or line save reloads that topic's ribbon thumbnail (`?v=<saved version>`),
 *     while the deck frame keeps its page and the other thumbnails stay. A new frame version resets every thumbnail.
 *   - M2. `lookDisabled` (AppLayout's isGenerating) disables the Look select.
 *   - M3. A 400 on a text or layout save is a refusal: the server's reason in the chip and `onNotice`, the slide put
 *     back, and no Retry.
 *   - M4. A text-edit or layout-edit from the deck is saved only while the person may edit (`textEditable` and not
 *     `readOnly`). Otherwise nothing is saved, the deck is told to put the element back, and the chip says why.
 *
 * SABOTAGE (for the reviewer):
 *   - saves not queued, or the queued save reading the version from when it was asked -> the I1 tests RED.
 *   - the ribbon keyed on the frame version only                                        -> the I2 tests RED.
 *   - lookDisabled not passed to the select                                             -> the M2 test RED.
 *   - a 400 treated as "Not saved" with Retry                                           -> the M3 tests RED.
 *   - edit messages saved whatever the gate                                             -> the M4 tests RED.
 */
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const h = vi.hoisted(() => ({
  lineSaver: null as ((id: string, text: string) => Promise<void>) | null,
}));

const saveHtmlitText = vi.fn();
const saveHtmlitLayout = vi.fn();
const saveHtmlitLine = vi.fn();
const saveHtmlitLook = vi.fn();
vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/api')>();
  return {
    ...actual,
    api: {
      ...actual.api,
      saveHtmlitText: (...args: unknown[]) => saveHtmlitText(...args),
      saveHtmlitLayout: (...args: unknown[]) => saveHtmlitLayout(...args),
      saveHtmlitLine: (...args: unknown[]) => saveHtmlitLine(...args),
      saveHtmlitLook: (...args: unknown[]) => saveHtmlitLook(...args),
    },
  };
});
vi.mock('../../api/config', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/config')>();
  return {
    ...actual,
    configApi: {
      listDesignSystems: vi.fn(async () => ({
        design_systems: [{ id: 23, name: 'Acme', is_active: true, deck_kind: null }],
        total: 1,
      })),
    },
  };
});
vi.mock('./presentBridge', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./presentBridge')>();
  return {
    ...actual,
    setHtmlitLineSaver: (saver: ((id: string, text: string) => Promise<void>) | null) => {
      h.lineSaver = saver;
    },
  };
});

import { HtmlitDeckFrame } from './HtmlitDeckFrame';
import { ApiError, htmlitTopicUrl } from '../../services/api';

const TOPICS = [
  { id: 'title', label: 'From a readmission spike to a plan' },
  { id: 'big-picture', label: 'One system, one rising rate' },
  { id: 'story', label: 'One hospital, one morning' },
];
const INFO = {
  version: 3, title: 'Churn story', mode: 'demo', updated_at: '2026-12-07T10:00:00Z', kit_version: '0.5.3',
  topics: TOPICS,
};
const TEXT = {
  type: 'htmlit:text-edit', version: 1, id: 'title/0.1.0', old: 'to a plan', before: 'to a plan', text: 'to a plan, today',
};
const TEXT2 = {
  type: 'htmlit:text-edit', version: 1, id: 'story/0.2', old: 'b', before: 'b', text: 'b2',
};
const LAYOUT = {
  type: 'htmlit:layout-edit', version: 1, id: 'big-picture/1.0.1', before: null, styles: { translate: '12px 0px' },
};
const REFUSED = 'A text may not hold control characters.';

type Props = Partial<React.ComponentProps<typeof HtmlitDeckFrame>> & Record<string, unknown>;

function element(props: Props = {}, info: Record<string, unknown> = INFO) {
  const Frame = HtmlitDeckFrame as unknown as React.ComponentType<Record<string, unknown>>;
  return <Frame sessionId="s1" info={info} onPresent={vi.fn()} {...props} />;
}

function deckFrame(): HTMLIFrameElement {
  return screen.getByTestId('htmlit-deck-frame') as HTMLIFrameElement;
}

function fromDeck(source: MessageEventSource | null, data: Record<string, unknown>) {
  act(() => {
    window.dispatchEvent(new MessageEvent('message', { source, data }));
  });
}

function mount(props: Props = {}) {
  const view = render(element({ textEditable: true, ...props }));
  const frame = deckFrame();
  const post = vi.spyOn(frame.contentWindow!, 'postMessage');
  fromDeck(frame.contentWindow, {
    type: 'htmlit:host-state', version: 1, theme: 'warm', notes: false, present: false, builds: false,
  });
  post.mockClear();
  return { ...view, frame, post };
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

async function flush() {
  await act(async () => {
    for (let i = 0; i < 6; i += 1) await Promise.resolve();
  });
}

function chipText(): string {
  return (screen.queryByTestId('htmlit-text-status')?.textContent ?? '').trim();
}

function thumbSrcs(): (string | null)[] {
  return within(screen.getByTestId('htmlit-topic-ribbon'))
    .getAllByRole('button')
    .map((b) => b.querySelector('iframe')?.getAttribute('src') ?? null);
}

const thumb = (id: string, v: number) => `${htmlitTopicUrl('s1', id)}?v=${v}`;

beforeEach(() => {
  saveHtmlitText.mockReset();
  saveHtmlitLayout.mockReset();
  saveHtmlitLine.mockReset();
  saveHtmlitLook.mockReset();
  h.lineSaver = null;
});

afterEach(() => {
  vi.restoreAllMocks();
  document.body.innerHTML = '';
});

describe('I1: person-edit saves run one at a time', () => {
  it('two typed texts back to back both save, the second with the version the first returned', async () => {
    const first = deferred<{ id: string; text: string; version: number }>();
    saveHtmlitText.mockReturnValueOnce(first.promise);
    saveHtmlitText.mockResolvedValueOnce({ id: TEXT2.id, text: TEXT2.text, version: 5 });
    const onVersion = vi.fn();
    const onNotice = vi.fn();
    const { frame, post } = mount({ onVersion, onNotice });

    fromDeck(frame.contentWindow, TEXT);
    fromDeck(frame.contentWindow, TEXT2);
    await flush();
    // The second waits for the first.
    expect(saveHtmlitText.mock.calls).toEqual([['s1', TEXT.id, TEXT.old, TEXT.text, 3]]);
    expect(chipText()).toBe('Saving…');

    await act(async () => {
      first.resolve({ id: TEXT.id, text: TEXT.text, version: 4 });
      await first.promise;
    });
    await flush();
    expect(saveHtmlitText.mock.calls).toEqual([
      ['s1', TEXT.id, TEXT.old, TEXT.text, 3],
      ['s1', TEXT2.id, TEXT2.old, TEXT2.text, 4],
    ]);
    expect(onVersion.mock.calls).toEqual([[4], [5]]);
    expect(onNotice).not.toHaveBeenCalled();
    expect(post.mock.calls.filter((c) => (c[0] as { cmd?: string }).cmd === 'text')).toEqual([]);
    expect(chipText()).toBe('Saved');
  });

  it('a box moved while a typed text saves waits for it and saves with its version', async () => {
    const first = deferred<{ id: string; text: string; version: number }>();
    saveHtmlitText.mockReturnValueOnce(first.promise);
    saveHtmlitLayout.mockResolvedValueOnce({ id: LAYOUT.id, styles: LAYOUT.styles, version: 5 });
    const { frame } = mount({ onVersion: vi.fn() });
    fromDeck(frame.contentWindow, TEXT);
    fromDeck(frame.contentWindow, LAYOUT);
    await flush();
    expect(saveHtmlitLayout).not.toHaveBeenCalled();
    await act(async () => {
      first.resolve({ id: TEXT.id, text: TEXT.text, version: 4 });
      await first.promise;
    });
    await flush();
    expect(saveHtmlitLayout.mock.calls).toEqual([['s1', LAYOUT.id, LAYOUT.styles, 4]]);
  });

  it('a refused first save still lets the second run, and each keeps its own revert', async () => {
    const first = deferred<{ id: string; text: string; version: number }>();
    saveHtmlitText.mockReturnValueOnce(first.promise);
    saveHtmlitLayout.mockRejectedValueOnce(new ApiError(409, 'The deck changed. Reload it and try again.'));
    const { frame, post } = mount({ onNotice: vi.fn() });
    fromDeck(frame.contentWindow, TEXT);
    fromDeck(frame.contentWindow, LAYOUT);
    await act(async () => {
      first.reject(new ApiError(423, 'Someone else is editing this deck.'));
      await first.promise.catch(() => {});
    });
    await flush();
    expect(saveHtmlitText).toHaveBeenCalledTimes(1);
    expect(saveHtmlitLayout.mock.calls).toEqual([['s1', LAYOUT.id, LAYOUT.styles, 3]]);
    expect(post.mock.calls.map((c) => c[0])).toEqual([
      { type: 'htmlit:host-cmd', cmd: 'text', id: TEXT.id, text: TEXT.before },
      { type: 'htmlit:host-cmd', cmd: 'layout', id: LAYOUT.id, styles: null },
    ]);
  });

  it('a line saved from the drawer or presenter waits for a text save and uses its version', async () => {
    const first = deferred<{ id: string; text: string; version: number }>();
    saveHtmlitText.mockReturnValueOnce(first.promise);
    saveHtmlitLine.mockResolvedValueOnce({ id: 'title/settled', text: 'Good morning.', version: 5 });
    const { frame } = mount({ onVersion: vi.fn() });
    fromDeck(frame.contentWindow, TEXT);
    expect(h.lineSaver).not.toBeNull();
    let lineDone = false;
    const line = h.lineSaver!('title/settled', 'Good morning.').then(() => {
      lineDone = true;
    });
    await flush();
    expect(saveHtmlitLine).not.toHaveBeenCalled();
    await act(async () => {
      first.resolve({ id: TEXT.id, text: TEXT.text, version: 4 });
      await first.promise;
    });
    await act(async () => {
      await line;
    });
    expect(saveHtmlitLine.mock.calls).toEqual([['s1', 'title/settled', 'Good morning.', 4]]);
    expect(lineDone).toBe(true);
  });

  it('a refused line still rejects its caller with the message, and the next save runs', async () => {
    saveHtmlitLine.mockRejectedValueOnce(new ApiError(409, 'The deck changed. Reload it and try again.'));
    saveHtmlitText.mockResolvedValueOnce({ id: TEXT.id, text: TEXT.text, version: 4 });
    const { frame } = mount({ onVersion: vi.fn() });
    const line = h.lineSaver!('title/settled', 'Good morning.');
    fromDeck(frame.contentWindow, TEXT);
    await expect(line).rejects.toThrow('The deck changed. Reload it and try again.');
    await flush();
    expect(saveHtmlitText.mock.calls).toEqual([['s1', TEXT.id, TEXT.old, TEXT.text, 3]]);
  });

  it('a typed text after a look change waits for the look and saves with the look\'s version', async () => {
    const look = deferred<{ design_system_id: number | null; version: number }>();
    saveHtmlitLook.mockReturnValueOnce(look.promise);
    saveHtmlitText.mockResolvedValueOnce({ id: TEXT.id, text: TEXT.text, version: 5 });
    const onBlockChanged = vi.fn();
    const { frame } = mount({ onBlockChanged, onVersion: vi.fn() });
    await flush();
    const select = within(screen.getByTestId('htmlit-deck')).getByRole('combobox', { name: 'Look' });
    await act(async () => {
      fireEvent.change(select, { target: { value: '23' } });
    });
    fromDeck(frame.contentWindow, TEXT);
    await flush();
    expect(saveHtmlitLook.mock.calls).toEqual([['s1', 23, 3]]);
    expect(saveHtmlitText).not.toHaveBeenCalled();
    await act(async () => {
      look.resolve({ design_system_id: 23, version: 4 });
      await look.promise;
    });
    await flush();
    expect(saveHtmlitText.mock.calls).toEqual([['s1', TEXT.id, TEXT.old, TEXT.text, 4]]);
    expect(onBlockChanged).toHaveBeenCalledTimes(1);
  });
});

describe("I2: the ribbon follows the person's own saves", () => {
  it("a typed text reloads its topic's thumbnail at the saved version; the frame and other thumbs stay", async () => {
    saveHtmlitText.mockResolvedValueOnce({ id: TEXT.id, text: TEXT.text, version: 4 });
    const onVersion = vi.fn();
    const { frame, rerender } = mount({ onVersion });
    expect(thumbSrcs()).toEqual([thumb('title', 3), thumb('big-picture', 3), thumb('story', 3)]);
    fromDeck(frame.contentWindow, TEXT);
    await flush();
    rerender(element({ textEditable: true, onVersion }, { ...INFO, version: 4 }));
    expect(deckFrame()).toBe(frame);
    expect(thumbSrcs()).toEqual([thumb('title', 4), thumb('big-picture', 3), thumb('story', 3)]);
  });

  it('a box move and a line save reload their own topics', async () => {
    saveHtmlitLayout.mockResolvedValueOnce({ id: LAYOUT.id, styles: LAYOUT.styles, version: 4 });
    saveHtmlitLine.mockResolvedValueOnce({ id: 'story/notes', text: 'Notes.', version: 5 });
    const { frame } = mount({ onVersion: vi.fn() });
    fromDeck(frame.contentWindow, LAYOUT);
    await flush();
    expect(thumbSrcs()).toEqual([thumb('title', 3), thumb('big-picture', 4), thumb('story', 3)]);
    await act(async () => {
      await h.lineSaver!('story/notes', 'Notes.');
    });
    expect(thumbSrcs()).toEqual([thumb('title', 3), thumb('big-picture', 4), thumb('story', 5)]);
    expect(deckFrame()).toBe(frame);
  });

  it('a refused save leaves the thumbnail, and a new frame version resets every thumbnail', async () => {
    saveHtmlitText.mockRejectedValueOnce(new ApiError(409, 'The deck changed. Reload it and try again.'));
    saveHtmlitLayout.mockResolvedValueOnce({ id: LAYOUT.id, styles: LAYOUT.styles, version: 4 });
    const { frame, rerender } = mount({ onNotice: vi.fn(), onVersion: vi.fn() });
    fromDeck(frame.contentWindow, TEXT);
    await flush();
    expect(thumbSrcs()).toEqual([thumb('title', 3), thumb('big-picture', 3), thumb('story', 3)]);
    fromDeck(frame.contentWindow, LAYOUT);
    await flush();
    rerender(element({ textEditable: true }, { ...INFO, version: 9 }));
    expect(deckFrame()).not.toBe(frame);
    expect(thumbSrcs()).toEqual([thumb('title', 9), thumb('big-picture', 9), thumb('story', 9)]);
  });
});

describe('M2: the Look waits while a chat turn runs', () => {
  it('lookDisabled disables the Look select, and it comes back when the turn ends', async () => {
    const { rerender } = mount({ lookDisabled: true });
    await flush();
    const select = () => within(screen.getByTestId('htmlit-deck')).getByRole('combobox', { name: 'Look' });
    expect((select() as HTMLSelectElement).disabled).toBe(true);
    rerender(element({ textEditable: true, lookDisabled: false }));
    expect((select() as HTMLSelectElement).disabled).toBe(false);
  });
});

describe('M3: a 400 on a text or layout save is a refusal', () => {
  it("a refused text shows the server's reason, puts the slide back, and offers no Retry", async () => {
    saveHtmlitText.mockRejectedValueOnce(new ApiError(400, REFUSED));
    const onNotice = vi.fn();
    const onVersion = vi.fn();
    const { frame, post } = mount({ onNotice, onVersion });
    fromDeck(frame.contentWindow, TEXT);
    await flush();
    expect(chipText()).toBe(REFUSED);
    expect(within(screen.getByTestId('htmlit-text-status')).queryByRole('button')).toBeNull();
    expect(onNotice).toHaveBeenCalledWith(REFUSED, 'error');
    expect(post.mock.calls).toEqual([[{ type: 'htmlit:host-cmd', cmd: 'text', id: TEXT.id, text: TEXT.before }, '*']]);
    expect(onVersion).not.toHaveBeenCalled();
  });

  it("a refused layout shows the server's reason, puts the box back, and offers no Retry", async () => {
    saveHtmlitLayout.mockRejectedValueOnce(new ApiError(400, 'That box size is out of range.'));
    const onNotice = vi.fn();
    const { frame, post } = mount({ onNotice });
    fromDeck(frame.contentWindow, LAYOUT);
    await flush();
    expect(chipText()).toBe('That box size is out of range.');
    expect(within(screen.getByTestId('htmlit-text-status')).queryByRole('button')).toBeNull();
    expect(onNotice).toHaveBeenCalledWith('That box size is out of range.', 'error');
    expect(post.mock.calls).toEqual([[{ type: 'htmlit:host-cmd', cmd: 'layout', id: LAYOUT.id, styles: null }, '*']]);
  });

  it('a 500 still offers Retry (positive control)', async () => {
    saveHtmlitText.mockRejectedValueOnce(new ApiError(500, 'Could not save the text.'));
    const { frame } = mount();
    fromDeck(frame.contentWindow, TEXT);
    await flush();
    expect(chipText()).toContain('Not saved');
    expect(within(screen.getByTestId('htmlit-text-status')).getByRole('button', { name: 'Retry' })).toBeTruthy();
  });
});

describe('M4: edits are saved only while the person may edit', () => {
  const NOT_ON = 'Editing is off, so this change was not saved.';

  it.each([
    ['textEditable false', { textEditable: false }],
    ['readOnly', { textEditable: true, readOnly: true }],
  ])('with %s a text-edit and a layout-edit save nothing and are put back', async (_label, props) => {
    const { frame, post } = mount(props as Props);
    fromDeck(frame.contentWindow, TEXT);
    fromDeck(frame.contentWindow, LAYOUT);
    await flush();
    expect(saveHtmlitText).not.toHaveBeenCalled();
    expect(saveHtmlitLayout).not.toHaveBeenCalled();
    expect(post.mock.calls.map((c) => c[0])).toEqual([
      { type: 'htmlit:host-cmd', cmd: 'text', id: TEXT.id, text: TEXT.before },
      { type: 'htmlit:host-cmd', cmd: 'layout', id: LAYOUT.id, styles: null },
    ]);
    expect(chipText()).toBe(NOT_ON);
  });

  it('a turn that starts while someone types: the commit the deck posts is not saved and is put back', async () => {
    const { frame, post, rerender } = mount();
    rerender(element({ textEditable: false }));
    post.mockClear();
    fromDeck(frame.contentWindow, TEXT);
    await flush();
    expect(saveHtmlitText).not.toHaveBeenCalled();
    expect(post.mock.calls.map((c) => c[0])).toEqual([
      { type: 'htmlit:host-cmd', cmd: 'text', id: TEXT.id, text: TEXT.before },
    ]);
  });

  it('builds turning on while someone types still saves the commit the deck posts (editing was on)', async () => {
    saveHtmlitText.mockResolvedValueOnce({ id: TEXT.id, text: TEXT.text, version: 4 });
    const { frame } = mount({ onVersion: vi.fn() });
    fromDeck(frame.contentWindow, {
      type: 'htmlit:host-state', version: 1, theme: 'warm', notes: false, present: false, builds: true,
    });
    fromDeck(frame.contentWindow, TEXT);
    await flush();
    expect(saveHtmlitText.mock.calls).toEqual([['s1', TEXT.id, TEXT.old, TEXT.text, 3]]);
  });
});
