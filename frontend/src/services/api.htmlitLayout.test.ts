/**
 * Task 9: saving a person's moved or resized box on an html-it deck, from the api client.
 *
 * Contract (task-9-constraints.md "Frontend"):
 *   - `api.saveHtmlitLayout(sessionId, id, styles, expectedVersion?)` sends `PATCH /api/slides/htmlit/layout` with the
 *     JSON body `{session_id, id, styles, expected_version}` (`styles` an object of strings, or `null` to delete). Ok:
 *     the body (`{id, styles, version}`) as sent.
 *   - Not ok: `ApiError(status, message)`, the message fixed per status: 409 "The deck changed. Reload it and try
 *     again.", 423 "Someone else is editing this deck.", a 400 the server's string `detail` (review M3), anything else
 *     "Could not save the layout." (the server's own `detail` never becomes the message).
 *
 * Harness: a stubbed global `fetch` answering real `Response` objects, as api.htmlitText.test.ts does.
 *
 * SABOTAGE (for the reviewer):
 *   - a wrong route or method                       -> the request test RED.
 *   - `styles` left out of the body, or null dropped -> the request tests RED.
 *   - the 409 or 423 message swapped                 -> that status's test RED.
 *   - the server's detail used as the message        -> "anything else" RED.
 *   - a 400's detail dropped                         -> "a 400 with the server's detail" RED.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { api, ApiError, htmlitFileUrl } from './api';

const BASE = htmlitFileUrl('x', 'deck.html').replace('/api/sessions/x/htmlit/deck.html', '');
const LAYOUT_URL = `${BASE}/api/slides/htmlit/layout`;

type SaveLayout = (
  sessionId: string,
  id: string,
  styles: Record<string, string> | null,
  expectedVersion?: number,
) => Promise<{ id: string; styles: Record<string, string> | null; version: number }>;

// The method under test; read through a cast so this file compiles before it exists.
function saveHtmlitLayout(...args: Parameters<SaveLayout>) {
  const method = (api as unknown as { saveHtmlitLayout?: SaveLayout }).saveHtmlitLayout;
  if (typeof method !== 'function') throw new Error('api.saveHtmlitLayout is not written yet');
  return method.apply(api, args);
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

function stubFetch(answer: () => Response) {
  const fetchMock = vi.fn<(url: string | URL, init?: RequestInit) => Promise<Response>>(async () => answer());
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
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

describe('api.saveHtmlitLayout', () => {
  it('sends PATCH to the layout route with the session, id, styles and expected version, and answers the body', async () => {
    const styles = { translate: '40px -20px', height: '300px' };
    const fetchMock = stubFetch(() => json({ id: 'big-picture/1.0.1', styles, version: 8 }));
    const result = await saveHtmlitLayout('sess-1', 'big-picture/1.0.1', styles, 7);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toBe(LAYOUT_URL);
    expect((init?.method ?? 'GET').toUpperCase()).toBe('PATCH');
    expect(new Headers(init?.headers).get('Content-Type')).toContain('application/json');
    expect(JSON.parse(String(init?.body))).toEqual({
      session_id: 'sess-1',
      id: 'big-picture/1.0.1',
      styles,
      expected_version: 7,
    });
    expect(result).toEqual({ id: 'big-picture/1.0.1', styles, version: 8 });
  });

  it('sends null styles as null (the server deletes the entry) and no version when none is given', async () => {
    const fetchMock = stubFetch(() => json({ id: 'big-picture/1.0.1', styles: null, version: 4 }));
    const result = await saveHtmlitLayout('sess-1', 'big-picture/1.0.1', null);
    const body = JSON.parse(String(fetchMock.mock.calls[0][1]?.body));
    expect(body).toMatchObject({ session_id: 'sess-1', id: 'big-picture/1.0.1' });
    expect('styles' in body).toBe(true);
    expect(body.styles).toBeNull();
    expect(body.expected_version ?? null).toBeNull();
    const allowed = ['session_id', 'id', 'styles', 'expected_version'];
    expect(Object.keys(body).filter((k) => !allowed.includes(k))).toEqual([]);
    expect(result).toEqual({ id: 'big-picture/1.0.1', styles: null, version: 4 });
  });

  it.each([
    [409, 'The deck changed. Reload it and try again.'],
    [423, 'Someone else is editing this deck.'],
  ])('rejects a %i with an ApiError carrying its fixed message', async (status, message) => {
    stubFetch(() => json({ detail: 'server words' }, status));
    const err = await rejection(saveHtmlitLayout('sess-1', 'big-picture/1.0.1', { width: '300px' }, 3));
    expect(err.status).toBe(status);
    expect(err.message).toBe(message);
  });

  // Review M3 (2026-12-11): a 400 is a refusal the person can act on, so it carries the server's reason.
  it("rejects a 400 with the server's detail string as the message", async () => {
    stubFetch(() => json({ detail: 'server words' }, 400));
    const err = await rejection(saveHtmlitLayout('sess-1', 'big-picture/1.0.1', { width: '300px' }, 3));
    expect(err.status).toBe(400);
    expect(err.message).toBe('server words');
  });

  for (const status of [403, 404, 422, 500]) {
    it(`rejects anything else (${status}) with "Could not save the layout."`, async () => {
      stubFetch(() => json({ detail: 'server words' }, status));
      const err = await rejection(saveHtmlitLayout('sess-1', 'big-picture/1.0.1', { width: '300px' }, 3));
      expect(err.status).toBe(status);
      expect(err.message).toBe('Could not save the layout.');
    });
  }
});
