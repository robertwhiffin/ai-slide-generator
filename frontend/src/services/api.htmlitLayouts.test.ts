/**
 * Task 16a: saving a multi-element hand layout gesture (a move or a nudge burst of 2 to 20 elements) on an html-it
 * deck, from the api client, in one request.
 *
 * Contract (task-16a-constraints.md rule 18, with rule 16 for the route):
 *   - `api.saveHtmlitLayouts(sessionId, items, expectedVersion?)` sends `PATCH /api/slides/htmlit/layouts` with the
 *     JSON body `{session_id, items, expected_version}`, `items` exactly as given (`[{id, styles}]`, each `styles` an
 *     object of strings or `null`). Ok: the body (`{items, version}`) as sent.
 *   - Not ok: `ApiError(status, message)` with the same texts as `saveHtmlitLayout`: 409 "The deck changed. Reload it
 *     and try again.", 423 "Someone else is editing this deck.", a 400 the server's string `detail` (as
 *     `saveHtmlitLayout` does since review M3), anything else "Could not save the layout.".
 *
 * GAP RULING (test author): rule 18 lists 409, 423 and "else"; "the same error texts as saveHtmlitLayout" is read to
 * include its 400 rule (the server's reason), which is what saveHtmlitLayout does today.
 *
 * Harness: a stubbed global `fetch` answering real `Response` objects, as api.htmlitLayout.test.ts does.
 *
 * SABOTAGE (for the reviewer):
 *   - the single-item route, or a wrong method             -> the request test RED.
 *   - items reshaped (wrapped, renamed, null styles dropped) -> the request tests RED.
 *   - the 409 or 423 message swapped                        -> that status's test RED.
 *   - the server's detail used for anything but a 400       -> "anything else" RED.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { api, ApiError, htmlitFileUrl } from './api';

const BASE = htmlitFileUrl('x', 'deck.html').replace('/api/sessions/x/htmlit/deck.html', '');
const LAYOUTS_URL = `${BASE}/api/slides/htmlit/layouts`;

type Item = { id: string; styles: Record<string, string> | null };
type SaveLayouts = (
  sessionId: string,
  items: Item[],
  expectedVersion?: number,
) => Promise<{ items: Item[]; version: number }>;

// The method under test; read through a cast so this file compiles before it exists.
function saveHtmlitLayouts(...args: Parameters<SaveLayouts>) {
  const method = (api as unknown as { saveHtmlitLayouts?: SaveLayouts }).saveHtmlitLayouts;
  if (typeof method !== 'function') throw new Error('api.saveHtmlitLayouts is not written yet');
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

const ITEMS: Item[] = [
  { id: 'big-picture/1.0.0', styles: { translate: '40px -20px' } },
  { id: 'big-picture/1.0.2', styles: { translate: '40px -20px', height: '300px' } },
];

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('api.saveHtmlitLayouts', () => {
  it('sends PATCH to the layouts route with the session, the items as given and the version, and answers the body', async () => {
    const fetchMock = stubFetch(() => json({ items: ITEMS, version: 8 }));
    const result = await saveHtmlitLayouts('sess-1', ITEMS, 7);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toBe(LAYOUTS_URL);
    expect((init?.method ?? 'GET').toUpperCase()).toBe('PATCH');
    expect(new Headers(init?.headers).get('Content-Type')).toContain('application/json');
    expect(JSON.parse(String(init?.body))).toEqual({ session_id: 'sess-1', items: ITEMS, expected_version: 7 });
    expect(result).toEqual({ items: ITEMS, version: 8 });
  });

  it('keeps a null styles as null in its item, and sends no version when none is given', async () => {
    const items: Item[] = [
      { id: 'intro/1.0.0.0.0.2', styles: null },
      { id: 'intro/1.0.0.0.0.3', styles: { width: '240px' } },
    ];
    const fetchMock = stubFetch(() => json({ items, version: 4 }));
    const result = await saveHtmlitLayouts('sess-1', items);
    const body = JSON.parse(String(fetchMock.mock.calls[0][1]?.body));
    expect(body.session_id).toBe('sess-1');
    expect(body.items).toEqual(items);
    expect('styles' in body.items[0]).toBe(true);
    expect(body.items[0].styles).toBeNull();
    expect(body.expected_version ?? null).toBeNull();
    const allowed = ['session_id', 'items', 'expected_version'];
    expect(Object.keys(body).filter((k) => !allowed.includes(k))).toEqual([]);
    expect(result).toEqual({ items, version: 4 });
  });

  it.each([
    [409, 'The deck changed. Reload it and try again.'],
    [423, 'Someone else is editing this deck.'],
  ])('rejects a %i with an ApiError carrying its fixed message', async (status, message) => {
    stubFetch(() => json({ detail: 'server words' }, status));
    const err = await rejection(saveHtmlitLayouts('sess-1', ITEMS, 3));
    expect(err.status).toBe(status);
    expect(err.message).toBe(message);
  });

  it("rejects a 400 with the server's detail string as the message, as saveHtmlitLayout does", async () => {
    stubFetch(() => json({ detail: 'server words' }, 400));
    const err = await rejection(saveHtmlitLayouts('sess-1', ITEMS, 3));
    expect(err.status).toBe(400);
    expect(err.message).toBe('server words');
  });

  for (const status of [403, 404, 422, 500]) {
    it(`rejects anything else (${status}) with "Could not save the layout."`, async () => {
      stubFetch(() => json({ detail: 'server words' }, status));
      const err = await rejection(saveHtmlitLayouts('sess-1', ITEMS, 3));
      expect(err.status).toBe(status);
      expect(err.message).toBe('Could not save the layout.');
    });
  }

  it('leaves saveHtmlitLayout (one element) on its own route', async () => {
    const fetchMock = stubFetch(() => json({ id: ITEMS[0].id, styles: ITEMS[0].styles, version: 8 }));
    await api.saveHtmlitLayout('sess-1', ITEMS[0].id, ITEMS[0].styles, 7);
    expect(String(fetchMock.mock.calls[0][0])).toBe(`${BASE}/api/slides/htmlit/layout`);
  });
});
