/**
 * The bridge between Tellr's Present button and an html-it deck framed in the editor.
 *
 * The deck answers a `{type: 'htmlit:host-cmd', cmd: 'state'}` message with `htmlit:host-state`, whose
 * `presenter` link is relative to the deck. Only a link to the deck's own `deck_presenter.html` is accepted:
 * the presenter opens WITHOUT noopener, so any other link would hand Tellr's window to a foreign page.
 */
export const HTMLIT_FRAME_NAME = 'htmlit-deck';
export const HTMLIT_FRAME_SANDBOX =
  'allow-scripts allow-popups allow-popups-to-escape-sandbox allow-modals allow-downloads';
export const HTMLIT_EXPORT_LINES = [
  'Export this deck from its Print menu: PowerPoint or PDF.',
  'For Google Slides, download the PowerPoint file, then open it in Google Slides.',
] as const;

/** The presenter URL if it is the deck's own `deck_presenter.html`, else null. */
function ownPresenterUrl(link: string, frameSrc: string): string | null {
  let url: URL;
  let base: URL;
  try {
    base = new URL(frameSrc);
    url = new URL(link, base);
  } catch {
    return null;
  }
  if (url.origin !== base.origin) return null;
  const folder = base.pathname.slice(0, base.pathname.lastIndexOf('/') + 1);
  if (url.pathname !== `${folder}deck_presenter.html`) return null;
  return url.toString();
}

export function requestPresenterUrl(frame: HTMLIFrameElement, timeoutMs = 3000): Promise<string> {
  return new Promise((resolve, reject) => {
    const target = frame.contentWindow;
    if (!target) {
      reject(new Error('The deck is not loaded yet.'));
      return;
    }
    const timer = window.setTimeout(() => {
      window.removeEventListener('message', onMessage);
      reject(new Error('The deck did not answer.'));
    }, timeoutMs);
    function onMessage(event: MessageEvent) {
      if (event.source !== target) return;
      const data = event.data as { type?: string; presenter?: string } | null;
      if (!data || data.type !== 'htmlit:host-state' || typeof data.presenter !== 'string') return;
      const url = ownPresenterUrl(data.presenter, frame.src);
      if (!url) return;
      window.clearTimeout(timer);
      window.removeEventListener('message', onMessage);
      resolve(url);
    }
    window.addEventListener('message', onMessage);
    target.postMessage({ type: 'htmlit:host-cmd', cmd: 'state' }, '*');
  });
}

/**
 * "deck: linked" in the presenter (Tellr's presenter_link.py kit patch) posts this to the window that opened it, then
 * opens '' in the window named `htmlit-deck-<token>`, which brings that window forward.
 */
export const HTMLIT_BACK_TYPE = 'htmlit:host-back';
const DECK_WINDOW_PREFIX = 'htmlit-deck-';

/** The deck's link token in a presenter URL (`htmlit=`), if it is a plain word, else null. */
export function presenterToken(url: string): string | null {
  try {
    const token = new URL(url).searchParams.get('htmlit');
    return token && /^[\w-]{1,128}$/.test(token) ? token : null;
  } catch {
    return null;
  }
}

/** The presenter URL with `home=` (URL-encoded) before any hash: the page "deck: linked" opens when Tellr is gone. */
export function withHome(url: string, home: string): string {
  const hashAt = url.indexOf('#');
  const head = hashAt >= 0 ? url.slice(0, hashAt) : url;
  const hash = hashAt >= 0 ? url.slice(hashAt) : '';
  return `${head}${head.includes('?') ? '&' : '?'}home=${encodeURIComponent(home)}${hash}`;
}

/**
 * The presenter's Read aloud and notes editor (Tellr's presenter_line_edit.py kit patch) posts this to the window that
 * opened it, and waits for HTMLIT_LINE_SAVED_TYPE.
 */
export const HTMLIT_LINE_EDIT_TYPE = 'htmlit:line-edit';
export const HTMLIT_LINE_SAVED_TYPE = 'htmlit:line-saved';
/** The presenter asks whether it may show its editor; Tellr answers HTMLIT_LINE_EDIT_OK_TYPE only for an editor. */
export const HTMLIT_LINE_EDIT_ASK_TYPE = 'htmlit:line-edit-ask';
export const HTMLIT_LINE_EDIT_OK_TYPE = 'htmlit:line-edit-ok';

/** Saves one of a person's lines; rejects with a short, user-facing message. The deck frame registers it. */
export type HtmlitLineSaver = (id: string, text: string) => Promise<void>;
let lineSaver: HtmlitLineSaver | null = null;

/** The deck frame on screen registers how a line is saved, and clears it (null) when it goes. */
export function setHtmlitLineSaver(saver: HtmlitLineSaver | null): void {
  lineSaver = saver;
}

/** The presenter Tellr opened last, and where its "deck: linked" goes. One at a time: a new Present replaces it. */
let watched: { presenter: Window; homePath: string; onBack: (homePath: string) => void; canEdit: boolean } | null =
  null;
let listening = false;

function answerLineEdit(presenter: Window, id: string, text: string) {
  const reply = (ok: boolean, error?: string) => {
    // The presenter's origin is opaque, so only '*' reaches it; the answer carries no deck content.
    try {
      presenter.postMessage(
        ok ? { type: HTMLIT_LINE_SAVED_TYPE, id, ok } : { type: HTMLIT_LINE_SAVED_TYPE, id, ok, error },
        '*',
      );
    } catch {
      // a closed presenter needs no answer
    }
  };
  if (!lineSaver) {
    reply(false, 'Open the deck in Tellr to edit it.');
    return;
  }
  lineSaver(id, text).then(
    () => reply(true),
    (err: unknown) => reply(false, (err instanceof Error && err.message ? err.message : 'Could not save.').slice(0, 200)),
  );
}

function onBackMessage(event: MessageEvent) {
  if (!watched || event.source !== watched.presenter) return;
  const data = event.data as { type?: unknown; id?: unknown; text?: unknown } | null;
  if (!data || typeof data !== 'object') return;
  if (data.type === HTMLIT_LINE_EDIT_ASK_TYPE) {
    if (watched.canEdit) {
      try {
        watched.presenter.postMessage({ type: HTMLIT_LINE_EDIT_OK_TYPE, version: 1 }, '*');
      } catch {
        // a closed presenter needs no answer
      }
    }
    return;
  }
  if (data.type === HTMLIT_LINE_EDIT_TYPE) {
    if (watched.canEdit && typeof data.id === 'string' && typeof data.text === 'string') {
      answerLineEdit(watched.presenter, data.id, data.text);
    }
    return;
  }
  if (data.type !== HTMLIT_BACK_TYPE) return;
  if (window.location.pathname === watched.homePath) return;
  watched.onBack(watched.homePath);
}

export function stopWatchingPresenterBack(): void {
  watched = null;
  if (listening) {
    window.removeEventListener('message', onBackMessage);
    listening = false;
  }
}

function watchPresenterBack(
  presenter: Window,
  homePath: string,
  onBack: (homePath: string) => void,
  canEdit: boolean,
) {
  watched = { presenter, homePath, onBack, canEdit };
  if (!listening) {
    window.addEventListener('message', onBackMessage);
    listening = true;
  }
}

export interface PresentOptions {
  /** Tellr's page for the presented deck, such as `/sessions/<id>/edit`. */
  homePath: string;
  /** Opens `homePath` in Tellr; called when the presenter's "deck: linked" is clicked while Tellr shows another page. */
  onBack: (homePath: string) => void;
  /**
   * The person can edit this deck: Tellr answers the presenter's `htmlit:line-edit-ask`, so it shows its Read aloud
   * and notes editor, and takes its `htmlit:line-edit` saves. The presenter's address does not change.
   */
  canEdit?: boolean;
}

export async function openHtmlitPresenter(
  frame: HTMLIFrameElement,
  options?: PresentOptions,
): Promise<Window | null> {
  let url = await requestPresenterUrl(frame);
  if (options) {
    // "deck: linked" raises the window named htmlit-deck-<token>, so Tellr takes that name before it opens the
    // presenter. The presenter accepts home= only on its own web origin.
    const token = presenterToken(url);
    if (token) {
      try {
        window.name = DECK_WINDOW_PREFIX + token;
      } catch {
        // a window that cannot be named is only not raised
      }
    }
    url = withHome(url, new URL(options.homePath, window.location.href).toString());
  }
  // No noopener: html-it's presenter finds the deck through window.opener and the frame named htmlit-deck.
  const presenter = window.open(url, 'htmlit-presenter');
  if (presenter && options) watchPresenterBack(presenter, options.homePath, options.onBack, !!options.canEdit);
  return presenter;
}
