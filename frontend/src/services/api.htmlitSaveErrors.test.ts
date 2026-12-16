/**
 * The whole-branch review's M2 and M3 (final-review.md, 2026-12-11): how every html-it save maps a refusal.
 *
 * Contract:
 *   - A 409 whose `detail` is the session lock's "Session is currently processing another request. Please wait."
 *     (slides.py, every html-it save route) is busy, not stale: "Tellr is busy with this deck. Try again in a
 *     moment." Any other 409 stays "The deck changed. Reload it and try again." This holds for the line, text,
 *     layout, look and story saves.
 *   - A 400 with a non-empty string `detail` carries that detail as its message for the line, text and layout saves,
 *     as the look save already does. A 400 with no string detail, or a body that is not JSON, keeps the fallback.
 *
 * SABOTAGE (for the reviewer):
 *   - the busy detail not told apart from a stale one     -> the busy rows RED.
 *   - every 409 read as busy                               -> the stale rows RED.
 *   - a 400's detail dropped for lines, text or layout     -> the 400 rows RED.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { api, ApiError } from './api';

const BUSY_DETAIL = 'Session is currently processing another request. Please wait.';
const BUSY = 'Tellr is busy with this deck. Try again in a moment.';
const STALE = 'The deck changed. Reload it and try again.';

type Save = () => Promise<unknown>;

const SAVES: [string, Save, string][] = [
  ['line', () => api.saveHtmlitLine('s1', 'title/settled', 'A line.', 3), 'Could not save the line.'],
  ['text', () => api.saveHtmlitText('s1', 'title/0.1.0', 'to a plan', 'x', 3), 'Could not save the text.'],
  ['layout', () => api.saveHtmlitLayout('s1', 'title/0.1', { translate: '4px 0px' }, 3), 'Could not save the layout.'],
  ['look', () => api.saveHtmlitLook('s1', 23, 3), 'Could not save the look.'],
  ['story', () => api.saveHtmlitStory('s1', { title: 'T' }, 3), 'Could not save the story.'],
];

function json(body: unknown, status: number): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

function stubFetch(answer: () => Response) {
  vi.stubGlobal('fetch', vi.fn(async () => answer()));
}

async function rejection(promise: Promise<unknown>): Promise<ApiError> {
  try {
    await promise;
  } catch (err) {
    expect(err).toBeInstanceOf(ApiError);
    return err as ApiError;
  }
  throw new Error('expected the call to reject');
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('a 409 from an html-it save', () => {
  it.each(SAVES)('the %s save tells busy from stale', async (_name, save) => {
    stubFetch(() => json({ detail: BUSY_DETAIL }, 409));
    const busy = await rejection(save());
    expect(busy.status).toBe(409);
    expect(busy.message).toBe(BUSY);

    for (const detail of ['Deck was modified', 'This is not an html-it deck.', 'This deck has no html-it story yet.']) {
      stubFetch(() => json({ detail }, 409));
      const stale = await rejection(save());
      expect(stale.status).toBe(409);
      expect(stale.message).toBe(STALE);
    }
    stubFetch(() => new Response('<html>Conflict</html>', { status: 409, headers: { 'Content-Type': 'text/html' } }));
    expect((await rejection(save())).message).toBe(STALE);
  });
});

describe('a 400 from a line, text or layout save', () => {
  it.each(SAVES.slice(0, 3))("the %s save carries the server's reason", async (_name, save) => {
    stubFetch(() => json({ detail: 'A text may not hold control characters.' }, 400));
    const err = await rejection(save());
    expect(err.status).toBe(400);
    expect(err.message).toBe('A text may not hold control characters.');
  });

  it.each(SAVES.slice(0, 3))('the %s save keeps its fallback with no string reason', async (_name, save, fallback) => {
    for (const body of [{}, { detail: '' }, { detail: ['a list'] }, { detail: 42 }]) {
      stubFetch(() => json(body, 400));
      expect((await rejection(save())).message).toBe(fallback);
    }
    stubFetch(() => new Response('<html>Bad Request</html>', { status: 400, headers: { 'Content-Type': 'text/html' } }));
    expect((await rejection(save())).message).toBe(fallback);
  });
});
