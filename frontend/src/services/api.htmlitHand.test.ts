/**
 * Task 16b: saving one Duplicate or Delete gesture on an html-it deck (its layout, added and deleted items) from the
 * api client, in one request.
 *
 * Contract (task-16b-constraints.md rule 17, with rule 16 for the route):
 *   - `api.saveHtmlitHand(sessionId, {layout, added, deleted}, expectedVersion?)` sends `PATCH /api/slides/htmlit/hand`
 *     with the JSON body `{session_id, layout, added, deleted, expected_version}`, each list exactly as given
 *     (`layout: [{id, styles}]`, `added: [{id, entry}]`, `deleted: [{id, entry}]`, a `null` kept as `null`). Ok: the
 *     body (`{layout, added, deleted, version}`) as sent.
 *   - Not ok: `ApiError(status, message)`: 409 "The deck changed. Reload it and try again.", 423 "Someone else is
 *     editing this deck.", a 400 the server's string `detail`, anything else "Could not save the layout.".
 *
 * Harness: a stubbed global `fetch` answering real `Response` objects, as api.htmlitLayouts.test.ts does.
 *
 * SABOTAGE (for the reviewer):
 *   - the layouts route, or a wrong method                     -> the request test RED.
 *   - a list renamed, wrapped or dropped, or a null entry dropped -> the request tests RED.
 *   - the 409 or 423 message swapped                            -> that status's test RED.
 *   - the server's detail used for anything but a 400           -> "anything else" RED.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { api, ApiError, htmlitFileUrl } from './api';

const BASE = htmlitFileUrl('x', 'deck.html').replace('/api/sessions/x/htmlit/deck.html', '');
const HAND_URL = `${BASE}/api/slides/htmlit/hand`;

type Styles = Record<string, string> | null;
type Entry = Record<string, unknown> | null;
type Hand = {
  layout: { id: string; styles: Styles }[];
  added: { id: string; entry: Entry }[];
  deleted: { id: string; entry: Entry }[];
};
type SaveHand = (sessionId: string, hand: Hand, expectedVersion?: number) => Promise<Hand & { version: number }>;

// The method under test; read through a cast so this file compiles before it exists.
function saveHtmlitHand(...args: Parameters<SaveHand>) {
  const method = (api as unknown as { saveHtmlitHand?: SaveHand }).saveHtmlitHand;
  if (typeof method !== 'function') throw new Error('api.saveHtmlitHand is not written yet');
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

const COPY_ENTRY = { kind: 'copy', of: 'intro/1.0.0.0.0.1', tag: 'div', texts: { '0': 'Cause in minutes' } };
const DUPLICATE: Hand = {
  layout: [
    {
      id: 'intro/h1',
      styles: { position: 'absolute', left: '37px', top: '59px', width: '420px', height: '48px' },
    },
  ],
  added: [{ id: 'intro/h1', entry: COPY_ENTRY }],
  deleted: [],
};
const DELETE_COPY: Hand = {
  layout: [{ id: 'intro/h1', styles: null }],
  added: [{ id: 'intro/h1', entry: null }],
  deleted: [{ id: 'intro/1.0.0.0.0.2', entry: { tag: 'div' } }],
};

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('api.saveHtmlitHand', () => {
  it('sends PATCH to the hand route with the session, the three lists as given and the version, and answers the body', async () => {
    const answer = { ...DUPLICATE, version: 8 };
    const fetchMock = stubFetch(() => json(answer));
    const result = await saveHtmlitHand('sess-1', DUPLICATE, 7);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toBe(HAND_URL);
    expect((init?.method ?? 'GET').toUpperCase()).toBe('PATCH');
    expect(new Headers(init?.headers).get('Content-Type')).toContain('application/json');
    expect(JSON.parse(String(init?.body))).toEqual({
      session_id: 'sess-1',
      layout: DUPLICATE.layout,
      added: DUPLICATE.added,
      deleted: DUPLICATE.deleted,
      expected_version: 7,
    });
    expect(result).toEqual(answer);
  });

  it('keeps null styles and null entries as null, keeps an empty list, and sends no version when none is given', async () => {
    const fetchMock = stubFetch(() => json({ ...DELETE_COPY, version: 4 }));
    const result = await saveHtmlitHand('sess-1', DELETE_COPY);
    const body = JSON.parse(String(fetchMock.mock.calls[0][1]?.body));
    expect(body.session_id).toBe('sess-1');
    expect(body.layout).toEqual([{ id: 'intro/h1', styles: null }]);
    expect('styles' in body.layout[0]).toBe(true);
    expect(body.added).toEqual([{ id: 'intro/h1', entry: null }]);
    expect('entry' in body.added[0]).toBe(true);
    expect(body.deleted).toEqual(DELETE_COPY.deleted);
    expect(body.expected_version ?? null).toBeNull();
    const allowed = ['session_id', 'layout', 'added', 'deleted', 'expected_version'];
    expect(Object.keys(body).filter((k) => !allowed.includes(k))).toEqual([]);
    expect(result).toEqual({ ...DELETE_COPY, version: 4 });

    const only = { layout: [], added: [], deleted: [{ id: 'intro/1.0.0.0.0.2', entry: { tag: 'div' } }] };
    stubFetch(() => json({ ...only, version: 5 }));
    const again = vi.mocked(fetch);
    await saveHtmlitHand('sess-1', only, 4);
    expect(JSON.parse(String(again.mock.calls[0][1]?.body))).toEqual({ session_id: 'sess-1', ...only, expected_version: 4 });
  });

  it.each([
    [409, 'The deck changed. Reload it and try again.'],
    [423, 'Someone else is editing this deck.'],
  ])('rejects a %i with an ApiError carrying its fixed message', async (status, message) => {
    stubFetch(() => json({ detail: 'server words' }, status));
    const err = await rejection(saveHtmlitHand('sess-1', DUPLICATE, 3));
    expect(err.status).toBe(status);
    expect(err.message).toBe(message);
  });

  it("rejects a 400 with the server's detail string as the message", async () => {
    stubFetch(() => json({ detail: 'That copy is not of this topic.' }, 400));
    const err = await rejection(saveHtmlitHand('sess-1', DUPLICATE, 3));
    expect(err.status).toBe(400);
    expect(err.message).toBe('That copy is not of this topic.');
  });

  for (const status of [403, 404, 422, 500]) {
    it(`rejects anything else (${status}) with "Could not save the layout."`, async () => {
      stubFetch(() => json({ detail: 'server words' }, status));
      const err = await rejection(saveHtmlitHand('sess-1', DUPLICATE, 3));
      expect(err.status).toBe(status);
      expect(err.message).toBe('Could not save the layout.');
    });
  }

  it('leaves saveHtmlitLayouts on its own route', async () => {
    const fetchMock = stubFetch(() => json({ items: [], version: 8 }));
    await api.saveHtmlitLayouts('sess-1', [{ id: 'intro/h1', styles: null }], 7);
    expect(String(fetchMock.mock.calls[0][0])).toBe(`${BASE}/api/slides/htmlit/layouts`);
  });
});
