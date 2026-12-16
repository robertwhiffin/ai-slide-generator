/**
 * Task 6: the story read and save on an html-it deck, from the api client.
 *
 * Contract (task-6-constraints.md "api.ts"; Task 5's routes as landed, PLAN-CORRECTIONS Addendum (Task 5) and
 * Correction 15):
 *   - `api.getHtmlitStory(sessionId)` sends `GET /api/slides/htmlit/story?session_id=<encoded id>`. Ok: the body
 *     (`{story, version}`) as sent. Not ok: `ApiError(status, 'Could not load the story.')`.
 *   - `api.saveHtmlitStory(sessionId, story, expectedVersion?)` sends `PUT /api/slides/htmlit/story`, JSON body
 *     `{session_id, story, expected_version}` (no `expected_version` key when none is given). Ok: the body
 *     (`{version}`). Not ok: `ApiError(status, message)`, where the message is fixed per status (409, 423, 413),
 *     a 400's `detail` list joined with "\n", and "Could not save the story." for anything else, including a 400
 *     whose body is not JSON or whose `detail` is not a non-empty list of strings.
 *
 * Harness: a stubbed global `fetch` answering real `Response` objects (precedent: __tests__/chat503.test.ts).
 * The API base URL is read from `htmlitFileUrl`, so the URL check is exact in any test mode.
 *
 * SABOTAGE (for the reviewer):
 *   - a wrong route, method or an unencoded session id                       -> the request tests RED.
 *   - `expected_version: expectedVersion ?? null`                            -> "no expected_version key" RED.
 *   - the 409 or 423 message swapped, or read from the body's `detail`       -> that status's test RED.
 *   - the 400 reasons joined with ", " or only the first reason kept          -> "joins the reasons" RED.
 *   - `detail.join('\n')` without checking it is a non-empty list of strings  -> the 400 fallback cases RED.
 *   - `await response.json()` on a 400 without a catch                       -> "a 400 that is not JSON" RED.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { api, ApiError, htmlitFileUrl } from './api';

const BASE = htmlitFileUrl('x', 'deck.html').replace('/api/sessions/x/htmlit/deck.html', '');
const STORY_URL = `${BASE}/api/slides/htmlit/story`;

const STORY = {
  title: 'Readmissions: from a spike to a plan',
  story: { company: 'Meridian Regional Health', journey: ['One', 'Two'] },
  key_numbers: [{ label: 'Baseline', value: '11%', illustrative: true }],
  deck: { title_lead: 'From a readmission spike' },
};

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

describe('api.getHtmlitStory', () => {
  it('sends GET to the story route with the session id encoded, and answers the body', async () => {
    const fetchMock = stubFetch(() => json({ story: STORY, version: 7 }));
    const result = await api.getHtmlitStory('sess a/1');
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toBe(`${STORY_URL}?session_id=sess%20a%2F1`);
    expect((init?.method ?? 'GET').toUpperCase()).toBe('GET');
    expect(result).toEqual({ story: STORY, version: 7 });
  });

  for (const status of [403, 404, 409, 500]) {
    it(`rejects a ${status} with an ApiError "Could not load the story."`, async () => {
      stubFetch(() => json({ detail: 'server words' }, status));
      const err = await rejection(api.getHtmlitStory('sess-1'));
      expect(err.status).toBe(status);
      expect(err.message).toBe('Could not load the story.');
    });
  }
});

describe('api.saveHtmlitStory: the request', () => {
  it('sends PUT with the session id, the whole story and the expected version as JSON, and answers the body', async () => {
    const fetchMock = stubFetch(() => json({ version: 8 }));
    const result = await api.saveHtmlitStory('sess-1', STORY, 7);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toBe(STORY_URL);
    expect(init?.method).toBe('PUT');
    expect(new Headers(init?.headers).get('Content-Type')).toBe('application/json');
    expect(JSON.parse(String(init?.body))).toStrictEqual({ session_id: 'sess-1', story: STORY, expected_version: 7 });
    expect(result).toEqual({ version: 8 });
  });

  it('sends no expected_version key when none is given', async () => {
    const fetchMock = stubFetch(() => json({ version: 2 }));
    await api.saveHtmlitStory('sess-1', STORY);
    const body = JSON.parse(String(fetchMock.mock.calls[0][1]?.body));
    expect(body).toStrictEqual({ session_id: 'sess-1', story: STORY });
    expect('expected_version' in body).toBe(false);
  });
});

describe('api.saveHtmlitStory: each refusal has its own message', () => {
  const FIXED: Array<[number, string]> = [
    [409, 'The deck changed. Reload it and try again.'],
    [423, 'Someone else is editing this deck.'],
    [413, 'The story is too long to save.'],
  ];
  for (const [status, message] of FIXED) {
    it(`a ${status} says "${message}", whatever the body says`, async () => {
      stubFetch(() => json({ detail: ['server words'] }, status));
      const err = await rejection(api.saveHtmlitStory('sess-1', STORY, 7));
      expect(err.status).toBe(status);
      expect(err.message).toBe(message);
    });
  }

  it("a 400 joins the server's reasons with a new line, in order", async () => {
    stubFetch(() => json({ detail: ['The title is empty.', 'Act 2 has no name.', 'A source is too long.'] }, 400));
    const err = await rejection(api.saveHtmlitStory('sess-1', STORY, 7));
    expect(err.status).toBe(400);
    expect(err.message).toBe('The title is empty.\nAct 2 has no name.\nA source is too long.');
  });

  it('a 400 with one reason says just that reason', async () => {
    stubFetch(() => json({ detail: ['The title is empty.'] }, 400));
    const err = await rejection(api.saveHtmlitStory('sess-1', STORY, 7));
    expect(err.message).toBe('The title is empty.');
  });

  const BAD_DETAIL: Array<[string, unknown]> = [
    ['an empty list', { detail: [] }],
    ['a string', { detail: 'The title is empty.' }],
    ['a list holding a non-string', { detail: ['The title is empty.', 3] }],
    ['no detail at all', { message: 'nope' }],
    ['a validation object list', { detail: [{ loc: ['body', 'story'], msg: 'field required' }] }],
  ];
  for (const [name, body] of BAD_DETAIL) {
    it(`a 400 whose detail is ${name} says "Could not save the story."`, async () => {
      stubFetch(() => json(body, 400));
      const err = await rejection(api.saveHtmlitStory('sess-1', STORY, 7));
      expect(err.status).toBe(400);
      expect(err.message).toBe('Could not save the story.');
    });
  }

  it('a 400 that is not JSON says "Could not save the story."', async () => {
    stubFetch(() => new Response('<html>Bad Request</html>', { status: 400, headers: { 'Content-Type': 'text/html' } }));
    const err = await rejection(api.saveHtmlitStory('sess-1', STORY, 7));
    expect(err.status).toBe(400);
    expect(err.message).toBe('Could not save the story.');
  });

  for (const status of [403, 404, 422, 500, 503]) {
    it(`a ${status} says "Could not save the story."`, async () => {
      stubFetch(() => json({ detail: ['server words'] }, status));
      const err = await rejection(api.saveHtmlitStory('sess-1', STORY, 7));
      expect(err.status).toBe(status);
      expect(err.message).toBe('Could not save the story.');
    });
  }
});
