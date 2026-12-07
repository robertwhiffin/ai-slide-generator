/**
 * Task 15 rework, ruling R-b: `switchSession`'s restore result carries the slides read's `htmlit` block.
 *
 * The defect: on a reopen `switchSession` read `result.slide_deck` from `api.getSlides` and dropped
 * `result.htmlit`, so AppLayout first rendered an html-it deck as a slides deck (and crashed on its
 * slides-less deck). The restore result now has `htmlit: HtmlitDeckInfo | null`:
 *   - the slides read's block when the session has a deck and the read carries one;
 *   - null when the read's block is null or absent, when the session has no deck (no slides read is made),
 *     and on a failed restore.
 * The deck and raw HTML the restore already returned are unchanged (controls).
 *
 * Harness as SessionContext.test.tsx: the real SessionProvider with a probe; the api calls switchSession
 * makes are spied on the real `api` object; any real fetch throws.
 *
 * SABOTAGE (for the reviewer):
 *   - switchSession still returns only `{ slideDeck, rawHtml }`   -> "carries the block" RED.
 *   - `htmlit: result.htmlit` (undefined when the key is absent)   -> "absent key" RED (null, not undefined).
 *   - the block read without the has_slide_deck guard              -> "no deck: no slides read" RED.
 */
import { act, render } from '@testing-library/react';
import type { MockInstance } from 'vitest';
import { api, type CollaborationHistory, type HtmlitDeckInfo } from '../services/api';
import type { SlideDeck } from '../types/slide';
import { SessionProvider, useSession, type OptionalSessionInfo } from './SessionContext';

type Ctx = ReturnType<typeof useSession>;

let ctx: Ctx;

function Probe() {
  ctx = useSession();
  return null;
}

const EMPTY_HISTORY: CollaborationHistory = { mixed_release_warning: false, has_legacy_evidence: false, groups: [] };

const BLOCK: HtmlitDeckInfo = {
  version: 3,
  title: 'Churn story',
  mode: 'demo',
  updated_at: '2026-12-07T10:00:00Z',
  kit_version: '0.5.3',
} as HtmlitDeckInfo;

/** The slides read's `slide_deck` for an html-it deck: no `slides` key (the third read path). */
const SLIDELESS_DECK = {
  title: 'Churn story',
  scripts_content: null,
  slide_count: 9,
  created_by: 'owner@example.com',
  created_at: '2026-12-07T10:00:00Z',
  modified_by: 'owner@example.com',
  modified_at: '2026-12-07T10:00:00Z',
  version: 1,
  deck_spec: null,
  findings: [],
} as unknown as SlideDeck;

let getSlides: MockInstance<typeof api.getSlides>;

beforeEach(() => {
  vi.spyOn(api, 'getCollaborationHistory').mockResolvedValue(EMPTY_HISTORY);
  getSlides = vi.spyOn(api, 'getSlides').mockImplementation(async (id: string) => ({ session_id: id, slide_deck: null }));
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    throw new Error(`unexpected fetch: ${String(input)}`);
  });
});

afterEach(() => {
  vi.restoreAllMocks();
});

function mount() {
  render(
    <SessionProvider>
      <Probe />
    </SessionProvider>,
  );
}

function info(has_slide_deck: boolean): OptionalSessionInfo {
  return { title: 'Churn story', has_slide_deck, deck_mode: 'agent' };
}

/** The restore result, read loosely so a missing `htmlit` key fails an assertion, not the type check. */
async function restore(id: string, sessionInfo: OptionalSessionInfo): Promise<Record<string, unknown>> {
  let result: unknown;
  await act(async () => { result = await ctx.switchSession(id, sessionInfo); });
  return result as Record<string, unknown>;
}

describe("switchSession's restore result carries the slides read's htmlit block", () => {
  it('carries the block of a reopened html-it deck, beside its deck', async () => {
    getSlides.mockImplementation(async (id: string) => ({ session_id: id, slide_deck: SLIDELESS_DECK, htmlit: BLOCK }));
    mount();
    const result = await restore('sess-a', info(true));
    expect(getSlides).toHaveBeenCalledWith('sess-a');
    expect(result).toHaveProperty('htmlit');
    expect(result.htmlit).toEqual(BLOCK);
    // Control: the deck is still returned.
    expect(result.slideDeck).toMatchObject({ title: 'Churn story', version: 1 });
  });

  it('is null when the slides read answers a null block (a slides deck)', async () => {
    const deck = { ...(SLIDELESS_DECK as unknown as Record<string, unknown>), slides: [] } as unknown as SlideDeck;
    getSlides.mockImplementation(async (id: string) => ({ session_id: id, slide_deck: deck, htmlit: null }));
    mount();
    const result = await restore('sess-a', info(true));
    expect(result).toHaveProperty('htmlit');
    expect(result.htmlit).toBeNull();
    expect(result.slideDeck).toMatchObject({ title: 'Churn story' });
  });

  it('is null, not undefined, when the slides read has no htmlit key at all (an older server)', async () => {
    getSlides.mockImplementation(async (id: string) => ({ session_id: id, slide_deck: SLIDELESS_DECK }));
    mount();
    const result = await restore('sess-a', info(true));
    expect(result).toHaveProperty('htmlit');
    expect(result.htmlit).toBeNull();
  });

  it('is null when the session has no deck: no slides read is made', async () => {
    getSlides.mockImplementation(async (id: string) => ({ session_id: id, slide_deck: SLIDELESS_DECK, htmlit: BLOCK }));
    mount();
    const result = await restore('sess-a', info(false));
    expect(getSlides).not.toHaveBeenCalled();
    expect(result).toHaveProperty('htmlit');
    expect(result.htmlit).toBeNull();
    expect(result.slideDeck).toBeNull();
  });

  it('is null on a failed restore (the slides read throws; a new session starts)', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    getSlides.mockImplementation(async () => { throw new Error('slides read failed'); });
    mount();
    const result = await restore('sess-a', info(true));
    expect(result).toHaveProperty('htmlit');
    expect(result.htmlit).toBeNull();
    expect(result.slideDeck).toBeNull();
  });
});
