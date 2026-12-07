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

export async function openHtmlitPresenter(frame: HTMLIFrameElement): Promise<Window | null> {
  const url = await requestPresenterUrl(frame);
  // No noopener: html-it's presenter finds the deck through window.opener and the frame named htmlit-deck.
  return window.open(url, 'htmlit-presenter');
}
