/**
 * Task 8: saving a person's typed slide text on an html-it deck, from the api client.
 *
 * Contract (task-8-constraints.md "Frontend"; Task 7's route as landed, PLAN-CORRECTIONS Addendum (Task 7)):
 *   - `api.saveHtmlitText(sessionId, id, old, text, expectedVersion?)` sends `PATCH /api/slides/htmlit/text` with the
 *     JSON body `{session_id, id, old, text, expected_version}`. Ok: the body (`{id, text, version}`) as sent.
 *   - Not ok: `ApiError(status, message)`, the message fixed per status as `saveHtmlitLine`'s: 409 "The deck changed.
 *     Reload it and try again.", 423 "Someone else is editing this deck.", a 400 the server's string `detail` (review
 *     M3), anything else "Could not save the text." (the server's own `detail` never becomes the message).
 *
 * Harness: a stubbed global `fetch` answering real `Response` objects, as api.htmlitStory.test.ts does. The API base
 * URL is read from `htmlitFileUrl`, so the URL check is exact in any test mode.
 *
 * SABOTAGE (for the reviewer):
 *   - a wrong route or method                       -> the request test RED.
 *   - `old` left out of the body, or renamed         -> the request test RED.
 *   - the 409 or 423 message swapped                 -> that status's test RED.
 *   - the server's detail used as the message        -> "anything else" RED.
 *   - a 400's detail dropped                         -> "a 400 with the server's detail" RED.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { api, ApiError, htmlitFileUrl } from './api';

const BASE = htmlitFileUrl('x', 'deck.html').replace('/api/sessions/x/htmlit/deck.html', '');
const TEXT_URL = `${BASE}/api/slides/htmlit/text`;

type SaveText = (
  sessionId: string,
  id: string,
  old: string,
  text: string,
  expectedVersion?: number,
) => Promise<{ id: string; text: string; version: number }>;

// The method under test; read through a cast so this file compiles before it exists.
function saveHtmlitText(...args: Parameters<SaveText>) {
  const method = (api as unknown as { saveHtmlitText?: SaveText }).saveHtmlitText;
  if (typeof method !== 'function') throw new Error('api.saveHtmlitText is not written yet');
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

describe('api.saveHtmlitText', () => {
  it('sends PATCH to the text route with the session, id, old, text and expected version, and answers the body', async () => {
    const fetchMock = stubFetch(() => json({ id: 'story/1.0.0.1.0.1', text: 'After valve surgery, day one', version: 8 }));
    const result = await saveHtmlitText('sess-1', 'story/1.0.0.1.0.1', 'After valve surgery', 'After valve surgery, day one', 7);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toBe(TEXT_URL);
    expect((init?.method ?? 'GET').toUpperCase()).toBe('PATCH');
    expect(new Headers(init?.headers).get('Content-Type')).toContain('application/json');
    expect(JSON.parse(String(init?.body))).toEqual({
      session_id: 'sess-1',
      id: 'story/1.0.0.1.0.1',
      old: 'After valve surgery',
      text: 'After valve surgery, day one',
      expected_version: 7,
    });
    expect(result).toEqual({ id: 'story/1.0.0.1.0.1', text: 'After valve surgery, day one', version: 8 });
  });

  it('sends an empty text as it is (the server deletes the override) and no version when none is given', async () => {
    const fetchMock = stubFetch(() => json({ id: 'title/0.1.0', text: '', version: 4 }));
    const result = await saveHtmlitText('sess-1', 'title/0.1.0', 'to a plan', '');
    const body = JSON.parse(String(fetchMock.mock.calls[0][1]?.body));
    expect(body).toMatchObject({ session_id: 'sess-1', id: 'title/0.1.0', old: 'to a plan', text: '' });
    expect(body.expected_version ?? null).toBeNull();
    const allowed = ['session_id', 'id', 'old', 'text', 'expected_version'];
    expect(Object.keys(body).filter((k) => !allowed.includes(k))).toEqual([]);
    expect(result).toEqual({ id: 'title/0.1.0', text: '', version: 4 });
  });

  it.each([
    [409, 'The deck changed. Reload it and try again.'],
    [423, 'Someone else is editing this deck.'],
  ])('rejects a %i with an ApiError carrying its fixed message', async (status, message) => {
    stubFetch(() => json({ detail: 'server words' }, status));
    const err = await rejection(saveHtmlitText('sess-1', 'title/0.1.0', 'to a plan', 'x', 3));
    expect(err.status).toBe(status);
    expect(err.message).toBe(message);
  });

  // Review M3 (2026-12-11): a 400 is a refusal the person can act on, so it carries the server's reason.
  it("rejects a 400 with the server's detail string as the message", async () => {
    stubFetch(() => json({ detail: 'server words' }, 400));
    const err = await rejection(saveHtmlitText('sess-1', 'title/0.1.0', 'to a plan', 'x', 3));
    expect(err.status).toBe(400);
    expect(err.message).toBe('server words');
  });

  for (const status of [403, 404, 422, 500]) {
    it(`rejects anything else (${status}) with "Could not save the text."`, async () => {
      stubFetch(() => json({ detail: 'server words' }, status));
      const err = await rejection(saveHtmlitText('sess-1', 'title/0.1.0', 'to a plan', 'x', 3));
      expect(err.status).toBe(status);
      expect(err.message).toBe('Could not save the text.');
    });
  }
});
