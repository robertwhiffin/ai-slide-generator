/**
 * Task 11: saving an html-it deck's look, from the api client.
 *
 * Contract (task-11-constraints.md "api"; PLAN-CORRECTIONS Addendum (Task 10), the route):
 *   - `api.saveHtmlitLook(sessionId, designSystemId, expectedVersion?)` sends `PATCH /api/slides/htmlit/look` with the
 *     JSON body `{session_id, design_system_id, expected_version}`. `design_system_id` is always present: a number, or
 *     `null` to put back html-it's own look. Ok: the body (`{design_system_id, version}`) as sent.
 *   - Not ok: `ApiError(status, message)`: 409 "The deck changed. Reload it and try again.", 423 "Someone else is
 *     editing this deck.", 400 the response's `detail` when it is a non-empty string (else the fallback; a body that is
 *     not JSON uses the fallback and never throws past the method), anything else "Could not save the look.".
 *
 * Harness: a stubbed global `fetch` answering real `Response` objects, as api.htmlitLayout.test.ts does.
 *
 * SABOTAGE (for the reviewer):
 *   - a wrong route or method                              -> the request test RED.
 *   - `design_system_id` dropped when null                 -> "sends null" RED.
 *   - the 409 or 423 message swapped                       -> that status's test RED.
 *   - a 400's detail ignored, or a non-string detail used  -> the 400 tests RED.
 *   - a non-JSON 400 body throwing a SyntaxError           -> "a body that is not JSON" RED.
 *   - the server's detail used for any other status        -> "anything else" RED.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { api, ApiError, htmlitFileUrl } from './api';

const BASE = htmlitFileUrl('x', 'deck.html').replace('/api/sessions/x/htmlit/deck.html', '');
const LOOK_URL = `${BASE}/api/slides/htmlit/look`;
const FALLBACK = 'Could not save the look.';
const NOT_AVAILABLE = 'That design system is not available. Pick another one.';

type SaveLook = (
  sessionId: string,
  designSystemId: number | null,
  expectedVersion?: number,
) => Promise<{ design_system_id: number | null; version: number }>;

// The method under test; read through a cast so this file compiles before it exists.
function saveHtmlitLook(...args: Parameters<SaveLook>) {
  const method = (api as unknown as { saveHtmlitLook?: SaveLook }).saveHtmlitLook;
  if (typeof method !== 'function') throw new Error('api.saveHtmlitLook is not written yet');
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

describe('api.saveHtmlitLook', () => {
  it('sends PATCH to the look route with the session, design system id and expected version, and answers the body', async () => {
    const fetchMock = stubFetch(() => json({ design_system_id: 23, version: 8 }));
    const result = await saveHtmlitLook('sess-1', 23, 7);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toBe(LOOK_URL);
    expect((init?.method ?? 'GET').toUpperCase()).toBe('PATCH');
    expect(new Headers(init?.headers).get('Content-Type')).toContain('application/json');
    expect(JSON.parse(String(init?.body))).toEqual({ session_id: 'sess-1', design_system_id: 23, expected_version: 7 });
    expect(result).toEqual({ design_system_id: 23, version: 8 });
  });

  it('sends null as null (html-it own look), and no version when none is given', async () => {
    const fetchMock = stubFetch(() => json({ design_system_id: null, version: 4 }));
    const result = await saveHtmlitLook('sess-1', null);
    const body = JSON.parse(String(fetchMock.mock.calls[0][1]?.body));
    expect(body.session_id).toBe('sess-1');
    expect('design_system_id' in body).toBe(true);
    expect(body.design_system_id).toBeNull();
    expect(body.expected_version ?? null).toBeNull();
    const allowed = ['session_id', 'design_system_id', 'expected_version'];
    expect(Object.keys(body).filter((k) => !allowed.includes(k))).toEqual([]);
    expect(result).toEqual({ design_system_id: null, version: 4 });
  });

  it.each([
    [409, 'The deck changed. Reload it and try again.'],
    [423, 'Someone else is editing this deck.'],
  ])('rejects a %i with an ApiError carrying its fixed message', async (status, message) => {
    stubFetch(() => json({ detail: 'server words' }, status));
    const err = await rejection(saveHtmlitLook('sess-1', 23, 3));
    expect(err.status).toBe(status);
    expect(err.message).toBe(message);
  });

  it("rejects a 400 with the server's detail string as the message", async () => {
    stubFetch(() => json({ detail: NOT_AVAILABLE }, 400));
    const err = await rejection(saveHtmlitLook('sess-1', 23, 3));
    expect(err.status).toBe(400);
    expect(err.message).toBe(NOT_AVAILABLE);
  });

  it.each([
    ['an empty detail', { detail: '' }],
    ['a list detail', { detail: [NOT_AVAILABLE] }],
    ['an object detail', { detail: { msg: NOT_AVAILABLE } }],
    ['no detail', { error: NOT_AVAILABLE }],
  ])('rejects a 400 with %s with "Could not save the look."', async (_name, body) => {
    stubFetch(() => json(body, 400));
    const err = await rejection(saveHtmlitLook('sess-1', 23, 3));
    expect(err.status).toBe(400);
    expect(err.message).toBe(FALLBACK);
  });

  it('rejects a 400 whose body is not JSON with "Could not save the look." (no SyntaxError)', async () => {
    stubFetch(() => new Response('<html>Bad Request</html>', { status: 400, headers: { 'Content-Type': 'text/html' } }));
    const err = await rejection(saveHtmlitLook('sess-1', 23, 3));
    expect(err.status).toBe(400);
    expect(err.message).toBe(FALLBACK);
  });

  for (const status of [403, 404, 422, 500, 503]) {
    it(`rejects anything else (${status}) with "Could not save the look.", never the server's detail`, async () => {
      stubFetch(() => json({ detail: 'server words' }, status));
      const err = await rejection(saveHtmlitLook('sess-1', 23, 3));
      expect(err.status).toBe(status);
      expect(err.message).toBe(FALLBACK);
    });
  }
});
