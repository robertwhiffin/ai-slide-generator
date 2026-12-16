/**
 * Task 17b (phase 1): saving an html-it deck's builds level, from the api client.
 *
 * Contract (task-17b-constraints.md S6, S3):
 *   - (`HtmlitDeckInfo.builds_level?: 'medium' | 'on' | 'off'` is a type only: the frame and AppLayout tests feed it.)
 *   - `api.saveHtmlitBuildsLevel(sessionId, level, expectedVersion?)` sends `PATCH /api/slides/htmlit/builds` with
 *     the JSON body `{session_id, level, expected_version}` and answers the body (`{builds_level, version}`).
 *   - A failure throws `htmlitSaveError(response, 'Could not save the builds level.')`: 409 "The deck changed. Reload
 *     it and try again." (or, for the session lock's detail, "Tellr is busy with this deck. Try again in a moment."),
 *     423 "Someone else is editing this deck.", 400 the response's `detail` when it is a non-empty string (else the
 *     fallback; a body that is not JSON uses the fallback), anything else the fallback.
 *
 * Harness: a stubbed global `fetch` answering real `Response` objects, as api.htmlitLook.test.ts does.
 *
 * SABOTAGE (for the reviewer):
 *   - a wrong route or method, or another body key name   -> the request test RED.
 *   - the 409 or 423 message swapped                      -> that status's test RED.
 *   - a 400's detail ignored, or a non-string detail used -> the 400 tests RED.
 *   - another fallback text                               -> the fallback tests RED.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { api, ApiError, htmlitFileUrl } from './api';

const BASE = htmlitFileUrl('x', 'deck.html').replace('/api/sessions/x/htmlit/deck.html', '');
const BUILDS_URL = `${BASE}/api/slides/htmlit/builds`;
const FALLBACK = 'Could not save the builds level.';
const REFUSED = 'The builds level must be medium, on or off.';
const BUSY_DETAIL = 'Session is currently processing another request. Please wait.';

type Level = 'medium' | 'on' | 'off';
type SaveBuildsLevel = (
  sessionId: string,
  level: Level,
  expectedVersion?: number,
) => Promise<{ builds_level: Level; version: number }>;

// The method under test; read through a cast so this file compiles before it exists.
function saveHtmlitBuildsLevel(...args: Parameters<SaveBuildsLevel>) {
  const method = (api as unknown as { saveHtmlitBuildsLevel?: SaveBuildsLevel }).saveHtmlitBuildsLevel;
  if (typeof method !== 'function') throw new Error('api.saveHtmlitBuildsLevel is not written yet');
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

describe('api.saveHtmlitBuildsLevel', () => {
  it.each(['medium', 'on', 'off'] as Level[])(
    'sends PATCH to the builds route with the session, level %s and expected version, and answers the body',
    async (level) => {
      const fetchMock = stubFetch(() => json({ builds_level: level, version: 8 }));
      const result = await saveHtmlitBuildsLevel('sess-1', level, 7);
      expect(fetchMock).toHaveBeenCalledTimes(1);
      const [url, init] = fetchMock.mock.calls[0];
      expect(String(url)).toBe(BUILDS_URL);
      expect((init?.method ?? 'GET').toUpperCase()).toBe('PATCH');
      expect(new Headers(init?.headers).get('Content-Type')).toContain('application/json');
      expect(JSON.parse(String(init?.body))).toEqual({ session_id: 'sess-1', level, expected_version: 7 });
      expect(result).toEqual({ builds_level: level, version: 8 });
    },
  );

  it('sends no version when none is given, and no other key', async () => {
    const fetchMock = stubFetch(() => json({ builds_level: 'off', version: 4 }));
    await saveHtmlitBuildsLevel('sess-1', 'off');
    const body = JSON.parse(String(fetchMock.mock.calls[0][1]?.body));
    expect(body.session_id).toBe('sess-1');
    expect(body.level).toBe('off');
    expect(body.expected_version ?? null).toBeNull();
    const allowed = ['session_id', 'level', 'expected_version'];
    expect(Object.keys(body).filter((k) => !allowed.includes(k))).toEqual([]);
  });

  it.each([
    [409, { detail: 'Version conflict' }, 'The deck changed. Reload it and try again.'],
    [409, { detail: BUSY_DETAIL }, 'Tellr is busy with this deck. Try again in a moment.'],
    [423, { detail: 'server words' }, 'Someone else is editing this deck.'],
  ])('rejects a %i (%o) with an ApiError carrying its fixed message', async (status, body, message) => {
    stubFetch(() => json(body, status));
    const err = await rejection(saveHtmlitBuildsLevel('sess-1', 'on', 3));
    expect(err.status).toBe(status);
    expect(err.message).toBe(message);
  });

  it("rejects a 400 with the server's detail string as the message", async () => {
    stubFetch(() => json({ detail: REFUSED }, 400));
    const err = await rejection(saveHtmlitBuildsLevel('sess-1', 'on', 3));
    expect(err.status).toBe(400);
    expect(err.message).toBe(REFUSED);
  });

  it.each([
    ['an empty detail', { detail: '' }],
    ['a list detail', { detail: [REFUSED] }],
    ['an object detail', { detail: { msg: REFUSED } }],
    ['no detail', { error: REFUSED }],
  ])('rejects a 400 with %s with "Could not save the builds level."', async (_name, body) => {
    stubFetch(() => json(body, 400));
    const err = await rejection(saveHtmlitBuildsLevel('sess-1', 'on', 3));
    expect(err.status).toBe(400);
    expect(err.message).toBe(FALLBACK);
  });

  it('rejects a 400 whose body is not JSON with the fallback (no SyntaxError)', async () => {
    stubFetch(() => new Response('<html>Bad Request</html>', { status: 400, headers: { 'Content-Type': 'text/html' } }));
    const err = await rejection(saveHtmlitBuildsLevel('sess-1', 'on', 3));
    expect(err.status).toBe(400);
    expect(err.message).toBe(FALLBACK);
  });

  for (const status of [403, 404, 422, 500, 503]) {
    it(`rejects anything else (${status}) with the fallback, never the server's detail`, async () => {
      stubFetch(() => json({ detail: 'server words' }, status));
      const err = await rejection(saveHtmlitBuildsLevel('sess-1', 'on', 3));
      expect(err.status).toBe(status);
      expect(err.message).toBe(FALLBACK);
    });
  }
});
