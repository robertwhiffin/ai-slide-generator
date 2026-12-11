/**
 * "deck: linked" comes back to Tellr, on the deck being presented (html-it tally item 52; Tellr's presenter_link.py
 * patch posts htmlit:host-back and opens '' in the window named htmlit-deck-<token>).
 *
 * Contract:
 *   - With `homePath`, openHtmlitPresenter names Tellr's window `htmlit-deck-<token>` (the presenter URL's `htmlit=`)
 *     BEFORE it opens the presenter, and adds `home=<Tellr's absolute URL for homePath>`, URL-encoded, before any hash.
 *   - Without options it opens the presenter URL unchanged (presentBridge.test.ts covers that).
 *   - A token that is not a plain [A-Za-z0-9_-] word names no window.
 *   - A `{type:'htmlit:host-back'}` message whose source is the presenter window Tellr opened calls `onBack(homePath)`
 *     when Tellr shows another page, and does nothing when it already shows homePath. A message from any other window,
 *     or of another type, does nothing. A later Present replaces the window that is listened to.
 *
 * SABOTAGE (for the reviewer):
 *   - name the window after window.open                    -> "names Tellr's window before" RED.
 *   - drop the source check in the back listener           -> "another window" RED.
 *   - drop the pathname check                              -> "already shows" RED.
 *   - append home after the hash                           -> "before the hash" RED.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  HTMLIT_BACK_TYPE,
  openHtmlitPresenter,
  presenterToken,
  stopWatchingPresenterBack,
  withHome,
} from './presentBridge';

const DECK_URL = 'http://localhost/api/sessions/s1/htmlit/deck.html?v=3';
const FOLDER = 'http://localhost/api/sessions/s1/htmlit/';
const KIT_LINK = 'deck_presenter.html?htmlit=tok123&deck=htmlit-deck';
const HOME = '/sessions/s1/edit';

function frameAt(src: string) {
  const frame = document.createElement('iframe');
  frame.src = src;
  document.body.appendChild(frame);
  return frame;
}

function post(source: MessageEventSource | null, data: unknown) {
  window.dispatchEvent(new MessageEvent('message', { source, data }));
}

/** Present with a home, answering the deck's state request; returns the fake presenter window. */
async function present(onBack: (path: string) => void, homePath = HOME) {
  const frame = frameAt(DECK_URL);
  const presenter = frameAt('about:blank').contentWindow!;
  const names: string[] = [];
  const open = vi.spyOn(window, 'open').mockImplementation(() => {
    names.push(window.name);
    return presenter;
  });
  const done = openHtmlitPresenter(frame, { homePath, onBack });
  post(frame.contentWindow, { type: 'htmlit:host-state', version: 1, presenter: KIT_LINK });
  await expect(done).resolves.toBe(presenter);
  return { open, presenter, names };
}

afterEach(() => {
  stopWatchingPresenterBack();
  window.name = '';
  window.history.replaceState(null, '', '/');
  document.body.innerHTML = '';
  vi.restoreAllMocks();
});

describe('presenterToken', () => {
  it('reads the htmlit= token of a presenter URL', () => {
    expect(presenterToken(`${FOLDER}${KIT_LINK}`)).toBe('tok123');
    expect(presenterToken(`${FOLDER}deck_presenter.html?htmlit=1765-ab12c`)).toBe('1765-ab12c');
  });

  it.each([
    ['no token', `${FOLDER}deck_presenter.html`],
    ['an empty token', `${FOLDER}deck_presenter.html?htmlit=`],
    ['a token with other characters', `${FOLDER}deck_presenter.html?htmlit=a%20b`],
    ['a token with a slash', `${FOLDER}deck_presenter.html?htmlit=a/b`],
    ['not a URL', 'not a url'],
  ])('is null for %s', (_case, url) => {
    expect(presenterToken(url)).toBeNull();
  });
});

describe('withHome', () => {
  it('adds home= URL-encoded, keeping the other parameters', () => {
    const url = withHome(`${FOLDER}${KIT_LINK}`, 'http://localhost/sessions/a b/edit');
    expect(url).toBe(`${FOLDER}${KIT_LINK}&home=${encodeURIComponent('http://localhost/sessions/a b/edit')}`);
    expect(new URL(url).searchParams.get('home')).toBe('http://localhost/sessions/a b/edit');
  });

  it('puts home before the hash', () => {
    expect(withHome(`${FOLDER}deck_presenter.html?htmlit=t#x`, 'http://localhost/h')).toBe(
      `${FOLDER}deck_presenter.html?htmlit=t&home=${encodeURIComponent('http://localhost/h')}#x`,
    );
  });

  it('starts the query when there is none', () => {
    expect(withHome(`${FOLDER}deck_presenter.html`, 'http://localhost/h')).toBe(
      `${FOLDER}deck_presenter.html?home=${encodeURIComponent('http://localhost/h')}`,
    );
  });
});

describe('openHtmlitPresenter with a home', () => {
  it("names Tellr's window htmlit-deck-<token> before it opens the presenter", async () => {
    const { names } = await present(vi.fn());
    expect(names).toEqual(['htmlit-deck-tok123']);
    expect(window.name).toBe('htmlit-deck-tok123');
  });

  it("opens the presenter with home= Tellr's own URL for the session, in the window named htmlit-presenter", async () => {
    const { open } = await present(vi.fn());
    expect(open).toHaveBeenCalledTimes(1);
    const [url, name, features] = open.mock.calls[0];
    expect(name).toBe('htmlit-presenter');
    expect(String(features ?? '')).not.toMatch(/noopener|noreferrer/i);
    expect(url).toBe(withHome(`${FOLDER}${KIT_LINK}`, `${window.location.origin}${HOME}`));
    expect(new URL(String(url)).searchParams.get('home')).toBe(`${window.location.origin}${HOME}`);
    expect(new URL(String(url)).searchParams.get('htmlit')).toBe('tok123');
    expect(new URL(String(url)).searchParams.get('deck')).toBe('htmlit-deck');
  });

  it('names no window when the token is not a plain word', async () => {
    const frame = frameAt(DECK_URL);
    vi.spyOn(window, 'open').mockReturnValue(null);
    const done = openHtmlitPresenter(frame, { homePath: HOME, onBack: vi.fn() });
    post(frame.contentWindow, { type: 'htmlit:host-state', presenter: 'deck_presenter.html?htmlit=a%22b' });
    await done;
    expect(window.name).toBe('');
  });
});

describe('the back message', () => {
  it('is htmlit:host-back', () => {
    expect(HTMLIT_BACK_TYPE).toBe('htmlit:host-back');
  });

  it('from the presenter Tellr opened, opens the presented session when Tellr shows another page', async () => {
    window.history.replaceState(null, '', '/sessions/other/edit');
    const onBack = vi.fn();
    const { presenter } = await present(onBack);
    post(presenter, { type: 'htmlit:host-back', version: 1 });
    expect(onBack).toHaveBeenCalledTimes(1);
    expect(onBack).toHaveBeenCalledWith(HOME);
  });

  it('does nothing when Tellr already shows the presented session', async () => {
    window.history.replaceState(null, '', HOME);
    const onBack = vi.fn();
    const { presenter } = await present(onBack);
    post(presenter, { type: 'htmlit:host-back', version: 1 });
    expect(onBack).not.toHaveBeenCalled();
  });

  it('is ignored from another window, or with another type', async () => {
    const onBack = vi.fn();
    const { presenter } = await present(onBack);
    const other = frameAt('about:blank').contentWindow!;
    post(other, { type: 'htmlit:host-back' });
    post(window, { type: 'htmlit:host-back' });
    post(null, { type: 'htmlit:host-back' });
    post(presenter, { type: 'htmlit:host-state' });
    post(presenter, 'htmlit:host-back');
    post(presenter, null);
    expect(onBack).not.toHaveBeenCalled();
  });

  it('follows the latest presenter only', async () => {
    const first = vi.fn();
    const one = await present(first);
    const second = vi.fn();
    const two = await present(second, '/sessions/s2/edit');
    post(one.presenter, { type: 'htmlit:host-back' });
    expect(first).not.toHaveBeenCalled();
    expect(second).not.toHaveBeenCalled();
    post(two.presenter, { type: 'htmlit:host-back' });
    expect(second).toHaveBeenCalledWith('/sessions/s2/edit');
    expect(first).not.toHaveBeenCalled();
  });

  it('stops after stopWatchingPresenterBack', async () => {
    const onBack = vi.fn();
    const { presenter } = await present(onBack);
    stopWatchingPresenterBack();
    post(presenter, { type: 'htmlit:host-back' });
    expect(onBack).not.toHaveBeenCalled();
  });
});
