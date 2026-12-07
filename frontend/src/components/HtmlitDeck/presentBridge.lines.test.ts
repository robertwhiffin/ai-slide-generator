/**
 * The presenter's Read aloud and notes edits reach Tellr (Tellr's presenter_line_edit.py kit patch).
 *
 * Contract:
 *   - The presenter's address never changes. With `canEdit`, Tellr answers the presenter's
 *     `{type:'htmlit:line-edit-ask'}` with `{type:'htmlit:line-edit-ok'}`; without it, never, and its edits are ignored.
 *   - A `{type:'htmlit:line-edit', id, text}` from the presenter window Tellr opened goes to the line saver the deck
 *     frame registered (`setHtmlitLineSaver`). Tellr answers the presenter with
 *     `{type:'htmlit:line-saved', id, ok, error?}`, to '*' (the presenter's origin is opaque); `error` is the saver's
 *     short message. With no saver, the answer is ok:false. A message from any other window, or with a non-string
 *     id or text, is ignored and never answered.
 *
 * SABOTAGE (for the reviewer):
 *   - answer the ask without canEdit             -> "without canEdit" RED.
 *   - drop the presenter-source check             -> "another window" RED.
 *   - answer ok:true on a refused save            -> "a refused save" RED.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  HTMLIT_LINE_EDIT_ASK_TYPE,
  HTMLIT_LINE_EDIT_OK_TYPE,
  HTMLIT_LINE_EDIT_TYPE,
  HTMLIT_LINE_SAVED_TYPE,
  openHtmlitPresenter,
  setHtmlitLineSaver,
  stopWatchingPresenterBack,
} from './presentBridge';

const DECK_URL = 'http://localhost/api/sessions/s1/htmlit/deck.html?v=3';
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

async function present(canEdit: boolean | undefined) {
  const frame = frameAt(DECK_URL);
  const presenter = frameAt('about:blank').contentWindow!;
  const reply = vi.spyOn(presenter, 'postMessage');
  const open = vi.spyOn(window, 'open').mockImplementation(() => presenter);
  const done = openHtmlitPresenter(frame, { homePath: HOME, onBack: vi.fn(), canEdit });
  post(frame.contentWindow, { type: 'htmlit:host-state', version: 1, presenter: KIT_LINK });
  await expect(done).resolves.toBe(presenter);
  return { presenter, reply, url: String(open.mock.calls[0][0]) };
}

async function settle() {
  for (let i = 0; i < 5; i += 1) await Promise.resolve();
}

afterEach(() => {
  stopWatchingPresenterBack();
  setHtmlitLineSaver(null);
  window.name = '';
  document.body.innerHTML = '';
  vi.restoreAllMocks();
});

describe("the presenter's ask to edit", () => {
  it('leaves the presenter address unchanged', async () => {
    const { url } = await present(true);
    expect(new URL(url).searchParams.has('edit')).toBe(false);
  });

  it('is answered yes with canEdit, to the presenter Tellr opened only', async () => {
    const { presenter, reply } = await present(true);
    post(frameAt('about:blank').contentWindow!, { type: HTMLIT_LINE_EDIT_ASK_TYPE, version: 1 });
    expect(reply).not.toHaveBeenCalled();
    post(presenter, { type: HTMLIT_LINE_EDIT_ASK_TYPE, version: 1 });
    expect(reply).toHaveBeenCalledWith({ type: HTMLIT_LINE_EDIT_OK_TYPE, version: 1 }, '*');
  });

  it('is never answered, and an edit never saved, without canEdit', async () => {
    const saver = vi.fn().mockResolvedValue(undefined);
    setHtmlitLineSaver(saver);
    for (const canEdit of [false, undefined]) {
      const { presenter, reply } = await present(canEdit);
      post(presenter, { type: HTMLIT_LINE_EDIT_ASK_TYPE, version: 1 });
      post(presenter, { type: HTMLIT_LINE_EDIT_TYPE, version: 1, id: 'title/settled', text: 'x' });
      await settle();
      expect(reply).not.toHaveBeenCalled();
      stopWatchingPresenterBack();
    }
    expect(saver).not.toHaveBeenCalled();
  });
});

describe("the presenter's line edits", () => {
  it('reach the registered saver, and the presenter hears it saved', async () => {
    const saver = vi.fn().mockResolvedValue(undefined);
    setHtmlitLineSaver(saver);
    const { presenter, reply } = await present(true);
    post(presenter, { type: HTMLIT_LINE_EDIT_TYPE, version: 1, id: 'title/settled', text: 'Good morning.' });
    await settle();
    expect(saver).toHaveBeenCalledWith('title/settled', 'Good morning.');
    expect(reply).toHaveBeenCalledWith({ type: HTMLIT_LINE_SAVED_TYPE, id: 'title/settled', ok: true }, '*');
  });

  it("tell the presenter a refused save's reason", async () => {
    setHtmlitLineSaver(vi.fn().mockRejectedValue(new Error('The deck changed. Reload it and try again.')));
    const { presenter, reply } = await present(true);
    post(presenter, { type: HTMLIT_LINE_EDIT_TYPE, version: 1, id: 'title/notes', text: 'x' });
    await settle();
    expect(reply).toHaveBeenCalledWith(
      { type: HTMLIT_LINE_SAVED_TYPE, id: 'title/notes', ok: false, error: 'The deck changed. Reload it and try again.' },
      '*',
    );
  });

  it('are refused when no deck frame can save', async () => {
    const { presenter, reply } = await present(true);
    post(presenter, { type: HTMLIT_LINE_EDIT_TYPE, version: 1, id: 'title/notes', text: 'x' });
    await settle();
    expect(reply).toHaveBeenCalledWith(expect.objectContaining({ id: 'title/notes', ok: false }), '*');
  });

  it('from another window, or not plain text, are ignored', async () => {
    const saver = vi.fn().mockResolvedValue(undefined);
    setHtmlitLineSaver(saver);
    const { presenter, reply } = await present(true);
    const other = frameAt('about:blank').contentWindow!;
    post(other, { type: HTMLIT_LINE_EDIT_TYPE, version: 1, id: 'title/settled', text: 'x' });
    post(presenter, { type: HTMLIT_LINE_EDIT_TYPE, version: 1, id: 'title/settled', text: 42 });
    post(presenter, { type: HTMLIT_LINE_EDIT_TYPE, version: 1, id: ['title/settled'], text: 'x' });
    await settle();
    expect(saver).not.toHaveBeenCalled();
    expect(reply).not.toHaveBeenCalled();
  });
});
