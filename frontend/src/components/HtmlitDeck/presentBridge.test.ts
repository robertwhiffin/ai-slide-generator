/**
 * Task 14: the bridge from Tellr's Present button to html-it's own presenter.
 *
 * Contract (spec "Viewing, presenting, and editing" and "Security / postMessage"; Task 14 binding ruling 4):
 *   - Tellr posts `{type: 'htmlit:host-cmd', cmd: 'state'}` to the deck frame's window, targetOrigin '*'.
 *   - It acts only on a message whose `event.source` is that frame's window and whose type is
 *     `htmlit:host-state` with a string `presenter`.
 *   - The `presenter` link is relative; Tellr resolves it against the frame's URL.
 *   - It accepts only the deck's own presenter: same origin as the frame URL, and the pathname is the frame
 *     URL's folder plus `deck_presenter.html`. Anything else is ignored (it keeps waiting, so it times out).
 *   - It removes its message listener once it resolves or times out.
 *   - `openHtmlitPresenter` opens the resolved URL with `window.open` WITHOUT noopener/noreferrer, because the
 *     presenter finds the deck through `window.opener` and the frame named `htmlit-deck`.
 *
 * SABOTAGE (for the reviewer):
 *   - drop the `event.source !== target` check                 -> "any other window" RED.
 *   - drop the type check                                       -> "not htmlit:host-state" RED.
 *   - resolve against `location.href` instead of `frame.src`    -> "resolves the relative link" RED.
 *   - drop the origin/folder check (ruling 4)                   -> every "does not accept" case RED.
 *   - never remove the listener                                 -> both "removes its listener" cases RED.
 *   - pass 'noopener' to window.open                            -> "without noopener" RED.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  HTMLIT_EXPORT_LINES,
  HTMLIT_FRAME_NAME,
  HTMLIT_FRAME_SANDBOX,
  openHtmlitPresenter,
  requestPresenterUrl,
} from './presentBridge';

const DECK_URL = 'http://localhost/api/sessions/s1/htmlit/deck.html?v=3';
const FOLDER = 'http://localhost/api/sessions/s1/htmlit/';
/** The kit's own link (DEMO_DECK.html host protocol, 0.5.3) when the frame is named `htmlit-deck`. */
const KIT_LINK = 'deck_presenter.html?htmlit=tok123&deck=htmlit-deck';

function frameAt(src: string) {
  const frame = document.createElement('iframe');
  frame.src = src;
  document.body.appendChild(frame);
  return frame;
}

function hostState(source: MessageEventSource | null, data: unknown) {
  window.dispatchEvent(new MessageEvent('message', { source, data }));
}

/**
 * A message from the frame's own window whose `type` is a getter that counts reads. Any listener still
 * attached that passes the source check reads `type`; a removed listener reads nothing.
 */
function countingMessageFrom(frame: HTMLIFrameElement) {
  let reads = 0;
  const data = {
    get type() {
      reads += 1;
      return 'htmlit:host-state';
    },
    presenter: 'deck_presenter.html',
  };
  hostState(frame.contentWindow, data);
  return () => reads;
}

afterEach(() => {
  document.body.innerHTML = '';
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe('the frame constants', () => {
  it('names the frame htmlit-deck, which html-it presenter looks for', () => {
    expect(HTMLIT_FRAME_NAME).toBe('htmlit-deck');
  });

  it('sandboxes the frame with scripts, popups that escape, modals and downloads, and nothing else', () => {
    expect(HTMLIT_FRAME_SANDBOX.split(/\s+/).sort()).toEqual(
      ['allow-downloads', 'allow-modals', 'allow-popups', 'allow-popups-to-escape-sandbox', 'allow-scripts'].sort(),
    );
    expect(HTMLIT_FRAME_SANDBOX).not.toContain('allow-same-origin');
    expect(HTMLIT_FRAME_SANDBOX).not.toContain('allow-forms');
  });

  it('carries the two Export menu lines', () => {
    expect([...HTMLIT_EXPORT_LINES]).toEqual([
      'Export this deck from its Print menu: PowerPoint or PDF.',
      'For Google Slides, download the PowerPoint file, then open it in Google Slides.',
    ]);
  });
});

describe('requestPresenterUrl', () => {
  it('asks the deck for state, to any origin, and resolves the relative presenter link against the frame URL', async () => {
    const frame = frameAt(DECK_URL);
    const post = vi.spyOn(frame.contentWindow!, 'postMessage');
    const p = requestPresenterUrl(frame);
    expect(post).toHaveBeenCalledTimes(1);
    expect(post).toHaveBeenCalledWith({ type: 'htmlit:host-cmd', cmd: 'state' }, '*');

    hostState(frame.contentWindow, { type: 'htmlit:host-state', version: 1, presenter: KIT_LINK });
    await expect(p).resolves.toBe(`${FOLDER}deck_presenter.html?htmlit=tok123&deck=htmlit-deck`);
  });

  it('resolves a bare deck_presenter.html with a hash', async () => {
    const frame = frameAt(DECK_URL);
    const p = requestPresenterUrl(frame);
    hostState(frame.contentWindow, { type: 'htmlit:host-state', presenter: 'deck_presenter.html#t=abc' });
    await expect(p).resolves.toBe(`${FOLDER}deck_presenter.html#t=abc`);
  });

  it('ignores a host-state message from any other window', async () => {
    const frame = frameAt(DECK_URL);
    const p = requestPresenterUrl(frame, 50);
    hostState(window, { type: 'htmlit:host-state', presenter: 'deck_presenter.html?from=tellr' });
    hostState(null, { type: 'htmlit:host-state', presenter: 'deck_presenter.html?from=nobody' });
    await expect(p).rejects.toThrow();
  });

  it('keeps waiting past a message from another window and takes the frame answer', async () => {
    const frame = frameAt(DECK_URL);
    const other = frameAt('http://localhost/api/sessions/s1/htmlit/deck.html?v=2');
    const p = requestPresenterUrl(frame, 1000);
    hostState(other.contentWindow, { type: 'htmlit:host-state', presenter: 'deck_presenter.html?from=other' });
    hostState(frame.contentWindow, { type: 'htmlit:host-state', presenter: 'deck_presenter.html?from=frame' });
    await expect(p).resolves.toBe(`${FOLDER}deck_presenter.html?from=frame`);
  });

  it('ignores a message from the frame that is not htmlit:host-state, or has no string presenter', async () => {
    const frame = frameAt(DECK_URL);
    const p = requestPresenterUrl(frame, 50);
    hostState(frame.contentWindow, { type: 'htmlit:edit-host', presenter: 'deck_presenter.html' });
    hostState(frame.contentWindow, { type: 'htmlit:host-cmd', presenter: 'deck_presenter.html' });
    hostState(frame.contentWindow, { type: 'htmlit:host-state' });
    hostState(frame.contentWindow, { type: 'htmlit:host-state', presenter: 42 });
    hostState(frame.contentWindow, null);
    hostState(frame.contentWindow, 'htmlit:host-state');
    await expect(p).rejects.toThrow();
  });

  // Binding ruling 4: the presenter opens WITHOUT noopener, so only the deck's own presenter may be opened.
  it.each([
    ['an absolute link to another origin', 'https://elsewhere.example/api/sessions/s1/htmlit/deck_presenter.html'],
    ['a protocol-relative link to another origin', '//elsewhere.example/api/sessions/s1/htmlit/deck_presenter.html'],
    ['a javascript: link', 'javascript:alert(1)'],
    ['a data: link', 'data:text/html,<p>hi</p>'],
    ['another session folder on Tellr', '../../s2/htmlit/deck_presenter.html'],
    ['a root path on Tellr', '/deck_presenter.html'],
    ['another file in the deck folder', 'runbook.html'],
    ['a look-alike file name', 'deck_presenter.html.evil'],
    ['a sub folder of the deck folder', 'x/deck_presenter.html'],
  ])('does not accept %s', async (_case, link) => {
    const frame = frameAt(DECK_URL);
    const p = requestPresenterUrl(frame, 50);
    hostState(frame.contentWindow, { type: 'htmlit:host-state', presenter: link });
    await expect(p).rejects.toThrow();
  });

  it('keeps waiting past an out-of-folder link and takes the deck own presenter after it', async () => {
    const frame = frameAt(DECK_URL);
    const p = requestPresenterUrl(frame, 1000);
    hostState(frame.contentWindow, { type: 'htmlit:host-state', presenter: 'https://elsewhere.example/' });
    hostState(frame.contentWindow, { type: 'htmlit:host-state', presenter: KIT_LINK });
    await expect(p).resolves.toBe(`${FOLDER}${KIT_LINK}`);
  });

  it('rejects at once when the frame has no window', async () => {
    const detached = document.createElement('iframe');
    detached.src = DECK_URL;
    // A long timeout: a prompt rejection, not the timer, must settle this.
    await expect(requestPresenterUrl(detached, 60_000)).rejects.toThrow();
  });

  it('times out when the deck never answers', async () => {
    vi.useFakeTimers();
    const frame = frameAt(DECK_URL);
    const p = requestPresenterUrl(frame, 200);
    const settled = vi.fn();
    p.then(settled, settled);
    await vi.advanceTimersByTimeAsync(150);
    expect(settled).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(100);
    await expect(p).rejects.toThrow();
  });

  it('removes its listener after it resolves', async () => {
    const frame = frameAt(DECK_URL);
    const p = requestPresenterUrl(frame, 1000);
    hostState(frame.contentWindow, { type: 'htmlit:host-state', presenter: KIT_LINK });
    await p;
    const reads = countingMessageFrom(frame);
    expect(reads()).toBe(0);
  });

  it('removes its listener after it times out', async () => {
    const frame = frameAt(DECK_URL);
    const p = requestPresenterUrl(frame, 30);
    await expect(p).rejects.toThrow();
    const reads = countingMessageFrom(frame);
    expect(reads()).toBe(0);
  });

  it('the listener counter detects a listener that is still attached (control)', () => {
    const frame = frameAt(DECK_URL);
    const stillAttached = (event: MessageEvent) => {
      if (event.source !== frame.contentWindow) return;
      void (event.data as { type?: string }).type;
    };
    window.addEventListener('message', stillAttached);
    try {
      expect(countingMessageFrom(frame)()).toBe(1);
    } finally {
      window.removeEventListener('message', stillAttached);
    }
  });
});

describe('openHtmlitPresenter', () => {
  it('opens the resolved presenter URL without noopener so it can find its opener, and returns the window', async () => {
    const frame = frameAt(DECK_URL);
    const presenterWindow = {} as Window;
    const open = vi.spyOn(window, 'open').mockReturnValue(presenterWindow);
    const done = openHtmlitPresenter(frame);
    hostState(frame.contentWindow, { type: 'htmlit:host-state', presenter: KIT_LINK });
    await expect(done).resolves.toBe(presenterWindow);

    expect(open).toHaveBeenCalledTimes(1);
    expect(open.mock.calls[0][0]).toBe(`${FOLDER}${KIT_LINK}`);
    const features = String(open.mock.calls[0][2] ?? '');
    expect(features).not.toMatch(/noopener|noreferrer/i);
  });

  it('opens nothing, and rejects, when the deck never answers', async () => {
    vi.useFakeTimers();
    const frame = frameAt(DECK_URL);
    const open = vi.spyOn(window, 'open').mockReturnValue(null);
    const done = openHtmlitPresenter(frame);
    const outcome = done.then(
      () => 'resolved',
      () => 'rejected',
    );
    await vi.advanceTimersByTimeAsync(30_000);
    await expect(outcome).resolves.toBe('rejected');
    expect(open).not.toHaveBeenCalled();
  });

  it('opens nothing when the frame answers with a link outside the deck folder', async () => {
    vi.useFakeTimers();
    const frame = frameAt(DECK_URL);
    const open = vi.spyOn(window, 'open').mockReturnValue(null);
    const done = openHtmlitPresenter(frame);
    const outcome = done.then(
      () => 'resolved',
      () => 'rejected',
    );
    hostState(frame.contentWindow, { type: 'htmlit:host-state', presenter: 'https://elsewhere.example/' });
    await vi.advanceTimersByTimeAsync(30_000);
    await expect(outcome).resolves.toBe('rejected');
    expect(open).not.toHaveBeenCalled();
  });
});
