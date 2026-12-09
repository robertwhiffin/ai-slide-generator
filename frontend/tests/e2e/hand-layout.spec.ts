/**
 * Hand layout on the slide stage (movable boxes), Task 12: the journeys, end to end in a real
 * browser against the real app (AppLayout → SlideViewer → SlideStage → the edit and layout bridge).
 *
 * Sources, later ones overriding earlier ones: task-12-brief.md Step 1, PLAN-CORRECTIONS (its
 * Addenda for Tasks 3–9 hold the marker, style-text, key, focus, history and bar rules asserted
 * here), then the supervisor's task-12-context.md rulings J3 (harness) and J4 (the journeys).
 *
 * Harness (J3, as inline-text-edit.spec.ts):
 *   - setupMocks + mockSessionWithSlides + empty contributors: the editing lock is granted. The
 *     session detail carries no deck_mode, so the deck is an Agent deck; the Legacy case serves
 *     `deck_mode: 'legacy'`. The read-only case is the `/view` route.
 *   - `GET …/sessions/<id>/slides` serves a mutable deck the way the real GET does: each stored
 *     `{{image:abc123}}` is resolved to a data: URI and `{{slide:number}}` becomes the marker span
 *     `<span data-tellr-slide="number">N</span>`. `PATCH …/api/slides/<n>` records its body, turns
 *     both back into their handles (as `_restore_asset_handles` and `retokenise_slide_numbers`
 *     do), stores that, and answers the stored form.
 *   - Geometry is read inside the frame (getBoundingClientRect, slide px: the frame is scaled from
 *     outside). A page point is the slide point × the frame's scale plus the frame's on-page origin.
 *   - Drags whose result is asserted hold Alt, so snapping is off (Addendum (Task 6)).
 *   - "Nothing was saved" is never checked after a sleep: a later save that must PATCH is the flush.
 *   - "Unchanged" for a rect means within 0.5 slide px on x, y, width and height.
 *   - Every PATCH any journey records passes the hygiene checks (J4.10) in afterEach.
 */
import { readFileSync } from 'node:fs';
import { test, expect, type FrameLocator, type Page } from '@playwright/test';
import { setupMocks } from '../helpers/setup-mocks';
import { mockSessionDetail, mockSessionWithSlides, TEST_SESSION_ID } from '../helpers/session-helpers';
import { apiPath } from '../helpers/api-route';

function handFixture(name: string): string {
  return readFileSync(new URL(`../../../tests/fixtures/hand_layout/${name}`, import.meta.url), 'utf8');
}

const SLIDE_W = 1280;

/** A 1×1 PNG: what the real GET resolves `{{image:abc123}}` to (a data: URI, no network). */
const IMAGE_URI =
  'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==';
const IMAGE_HANDLE = '{{image:abc123}}';

const FLOW_ROW = { html: handFixture('flow_row.html'), css: handFixture('flow_row.css') };
const POSITIONED_SECTION = { html: handFixture('positioned_section.html'), css: handFixture('positioned_section.css') };
const TWO_CHARTS = {
  html: handFixture('two_charts.html'),
  css: handFixture('two_charts.css'),
  js: handFixture('two_charts.js'),
};

/**
 * J4.11: the e2e frame cannot load Chart.js, so a stand-in `Chart` paints its canvas. It runs before
 * the fixture's own script, in the same slide scripts.
 */
const CHART_STAND_IN =
  'window.__charts = [];\n' +
  'window.Chart = function (canvas, config) {\n' +
  "  var ctx = canvas.getContext('2d');\n" +
  "  ctx.fillStyle = '#15846e';\n" +
  '  ctx.fillRect(0, 0, canvas.width, canvas.height);\n' +
  '  window.__charts.push(canvas.id);\n' +
  '};\n';

/** flow_row as the GET serves it as slide 1 of 3. */
const FLOW_ROW_SERVED = served(FLOW_ROW.html, 1, 3);

const SLIDE_2 = '<div class="slide"><h2 class="ad-title">Second slide</h2><p class="ad-note">Second body</p></div>';
const SLIDE_3 = '<div class="slide"><h2 class="ad-title">Third slide</h2><p class="ad-note">Third body</p></div>';

// flow_row's row holds, in order: card, chev, card, chev, card, darrow, card. The second card
// carries the deck's own inline `padding:12px`; the third holds img.ad-icon.
const ROW = '.ad-row';
const CARD_1 = '.ad-row > .ad-card:nth-child(1)';
const CARD_2 = '.ad-row > .ad-card:nth-child(3)';
const CARD_3 = '.ad-row > .ad-card:nth-child(5)';
const NOTE = '.ad-note';

const OVERLAY_ATTRS = ['data-tellr-overlay', 'data-tellr-point', 'data-tellr-pointed-on'];

interface Rect {
  x: number;
  y: number;
  width: number;
  height: number;
}

interface Point {
  x: number;
  y: number;
}

interface Patch {
  index: number;
  html: string;
}

interface StoredSlide {
  slide_id: string;
  /** The stored form: handles, never their resolved values. */
  html: string;
  scripts: string;
}

interface DeckState {
  slides: StoredSlide[];
  /** Each slide's stored html as the test began. */
  original: string[];
  css: string;
  patches: Patch[];
  deckMode: 'agent' | 'legacy' | null;
}

/** What the real GET does to a stored slide: resolve the image handle, render the page tokens. */
function served(html: string, number: number, count: number): string {
  return html
    .split(IMAGE_HANDLE)
    .join(IMAGE_URI)
    .replace(/\{\{slide:(number|count)\}\}/g, (_m, kind: string) =>
      `<span data-tellr-slide="${kind}">${kind === 'number' ? number : count}</span>`,
    );
}

/** What the real PATCH stores: the data URI back to its handle, the marker spans back to tokens. */
function stored(html: string): string {
  return html
    .split(IMAGE_URI)
    .join(IMAGE_HANDLE)
    .replace(
      /<span\b[^>]*?\bdata-tellr-slide\s*=\s*(["'])(number|count)\1[^>]*>[^<]*<\/span\s*>/gi,
      (_m, _q, kind: string) => `{{slide:${kind.toLowerCase()}}}`,
    );
}

function deckBody(state: DeckState) {
  const count = state.slides.length;
  return {
    session_id: TEST_SESSION_ID,
    slide_deck: {
      title: 'Hand layout deck',
      slide_count: count,
      css: state.css,
      external_scripts: [],
      scripts: '',
      // No content_hash: auto-verification stays out of the way.
      slides: state.slides.map((s, index) => ({
        index,
        slide_id: s.slide_id,
        html: served(s.html, index + 1, count),
        scripts: s.scripts,
      })),
      findings: [],
    },
  };
}

/** The deck the spec's afterEach checks: every PATCH of the running test. */
let current: DeckState | null = null;

async function mockDeck(
  page: Page,
  opts: { slides?: Array<{ html: string; scripts?: string }>; css?: string; deckMode?: DeckState['deckMode'] } = {},
): Promise<DeckState> {
  const slides = opts.slides ?? [{ html: FLOW_ROW.html }, { html: SLIDE_2 }, { html: SLIDE_3 }];
  const state: DeckState = {
    slides: slides.map((s, i) => ({ slide_id: `slide-${i}`, html: s.html, scripts: s.scripts ?? '' })),
    original: slides.map((s) => s.html),
    css: opts.css ?? FLOW_ROW.css,
    patches: [],
    deckMode: opts.deckMode ?? null,
  };
  current = state;
  await setupMocks(page);
  await mockSessionWithSlides(page);
  // Registered after mockSessionWithSlides, so these win (Playwright matches the newest route first).
  await page.route(apiPath(`/api/sessions/${TEST_SESSION_ID}`), (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(state.deckMode ? { ...mockSessionDetail, deck_mode: state.deckMode } : mockSessionDetail),
    }),
  );
  await page.route(`http://127.0.0.1:8000/api/sessions/${TEST_SESSION_ID}/contributors`, (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ contributors: [] }) }),
  );
  await page.route(`http://127.0.0.1:8000/api/sessions/${TEST_SESSION_ID}/slides`, (route) => {
    if (route.request().method() !== 'GET') return route.fallback();
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(deckBody(state)) });
  });
  await page.route(/^http:\/\/127\.0\.0\.1:8000\/api\/slides\/(\d+)$/, async (route) => {
    if (route.request().method() !== 'PATCH') return route.fallback();
    const index = Number(/\/api\/slides\/(\d+)$/.exec(route.request().url())![1]);
    const body = route.request().postDataJSON() as { html: string };
    state.patches.push({ index, html: body.html });
    state.slides[index] = { ...state.slides[index], html: stored(body.html) };
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ index, slide_id: state.slides[index].slide_id, html: state.slides[index].html }),
    });
  });
  // No journey starts a turn; a stray one must not reach a real backend.
  await page.route('http://127.0.0.1:8000/api/chat/stream', (route) =>
    route.fulfill({ status: 200, contentType: 'text/event-stream', body: 'data: {"type":"complete"}\n\n' }),
  );
  return state;
}

function stageFrame(page: Page): FrameLocator {
  return page.frameLocator('[data-testid="slide-stage-frame"]');
}

const position = (page: Page) => page.getByTestId('stage-position');

/** Waits until the stage frame is the editable document, and, for an Agent deck, in layout mode. */
async function waitForStage(page: Page, mode: 'layout' | 'text' | 'read-only', firstSelector = '.ad-title') {
  const frame = stageFrame(page);
  await expect(page.getByTestId('slide-viewer')).toBeVisible();
  await expect(frame.locator(firstSelector).first()).toBeVisible();
  if (mode === 'read-only') {
    await expect(frame.locator('[data-tellr-edit]')).toHaveCount(0);
    return;
  }
  await expect(frame.locator(`${firstSelector}[data-tellr-edit]`).first()).toBeAttached();
  if (mode === 'layout') {
    await expect(frame.locator('[data-tellr-point]').first()).toBeAttached();
    // Layout mode is on: the bridge keeps its overlay as the last child of <body> (Addendum (Task 5)).
    await expect(frame.locator('body > [data-tellr-overlay]')).toBeAttached();
  }
}

async function openEditable(page: Page, firstSelector = '.ad-title') {
  await page.goto(`/sessions/${TEST_SESSION_ID}/edit`);
  await expect(position(page)).toHaveText('1 / 3');
  await waitForStage(page, 'layout', firstSelector);
}

async function frameBox(page: Page) {
  const box = await page.getByTestId('slide-stage-frame').boundingBox();
  if (!box) throw new Error('the stage frame has no layout box');
  return { ...box, scale: box.width / SLIDE_W };
}

/** The on-page point of slide point `p`. */
async function onPage(page: Page, p: Point): Promise<Point> {
  const box = await frameBox(page);
  return { x: box.x + p.x * box.scale, y: box.y + p.y * box.scale };
}

async function rectOf(frame: FrameLocator, selector: string): Promise<Rect> {
  return frame
    .locator(selector)
    .first()
    .evaluate((el) => {
      const r = el.getBoundingClientRect();
      return { x: r.x, y: r.y, width: r.width, height: r.height };
    });
}

/** The element's path: its 0-based element-child indices from <body>, dot-joined (pointing.ts's). */
async function pathOf(frame: FrameLocator, selector: string): Promise<string> {
  return frame
    .locator(selector)
    .first()
    .evaluate((el) => {
      const steps: number[] = [];
      for (let cur: Element = el; cur !== document.body; ) {
        const parent = cur.parentElement!;
        steps.unshift(Array.prototype.indexOf.call(parent.children, cur));
        cur = parent;
      }
      return steps.join('.');
    });
}

/** Every element under the slide root, by path, with its box (the overlay is not slide content). */
async function boxesByPath(frame: FrameLocator): Promise<Map<string, Rect>> {
  const entries = await frame.locator('body').evaluate(() => {
    const root = document.body.children[0];
    if (!root || !root.classList.contains('slide')) throw new Error('the frame body does not start with the slide');
    const out: Array<[string, { x: number; y: number; width: number; height: number }]> = [];
    for (const el of Array.from(root.querySelectorAll('*'))) {
      if (el.closest('[data-tellr-overlay]')) continue;
      const steps: number[] = [];
      for (let cur: Element = el; cur !== document.body; ) {
        const parent = cur.parentElement!;
        steps.unshift(Array.prototype.indexOf.call(parent.children, cur));
        cur = parent;
      }
      const r = el.getBoundingClientRect();
      out.push([steps.join('.'), { x: r.x, y: r.y, width: r.width, height: r.height }]);
    }
    return out;
  });
  return new Map(entries);
}

/** The paths of the elements the frame outlines as pointed (the live selection). */
async function pointedPaths(frame: FrameLocator): Promise<string[]> {
  return frame.locator('body').evaluate(() =>
    Array.from(document.querySelectorAll('[data-tellr-pointed-on]')).map((el) => {
      const steps: number[] = [];
      for (let cur: Element = el; cur !== document.body; ) {
        const parent = cur.parentElement!;
        steps.unshift(Array.prototype.indexOf.call(parent.children, cur));
        cur = parent;
      }
      return steps.join('.');
    }),
  );
}

const within = (path: string, roots: string[]) => roots.some((r) => path === r || path.startsWith(`${r}.`));

function near(actual: number, expected: number, tolerance: number, what: string): void {
  expect(Math.abs(actual - expected), `${what}: got ${actual}, expected ${expected} (±${tolerance})`).toBeLessThanOrEqual(
    tolerance,
  );
}

function expectRect(actual: Rect, expected: Rect, what: string, tolerance = 0.5): void {
  near(actual.x, expected.x, tolerance, `${what} x`);
  near(actual.y, expected.y, tolerance, `${what} y`);
  near(actual.width, expected.width, tolerance, `${what} width`);
  near(actual.height, expected.height, tolerance, `${what} height`);
}

/** Every path of `before` that `skip` does not name keeps its box in `after`. */
function expectUnchanged(before: Map<string, Rect>, after: Map<string, Rect>, skip: (path: string) => boolean, what: string) {
  let compared = 0;
  for (const [path, rect] of before) {
    if (skip(path)) continue;
    const now = after.get(path);
    expect(now, `${what}: the element at ${path} is still there`).toBeDefined();
    expectRect(now!, rect, `${what}: the element at ${path}`);
    compared++;
  }
  expect(compared, `${what}: elements compared`).toBeGreaterThan(0);
}

/** An element of a PATCH body, parsed as HTML (body context, as the stage and the server parse). */
interface Parsed {
  path: string;
  tag: string;
  className: string | null;
  style: string | null;
  hand: string | null;
  made: string | null;
  attrs: string[];
  text: string;
  children: number;
  inner: string;
}

async function parsedAll(page: Page, html: string, selector: string): Promise<Parsed[]> {
  return page.evaluate(
    ({ html, selector }) => {
      const body = new DOMParser().parseFromString('<!DOCTYPE html><body>' + html, 'text/html').body;
      return Array.from(body.querySelectorAll(selector)).map((el) => {
        const steps: number[] = [];
        for (let cur: Element = el; cur !== body; ) {
          const parent = cur.parentElement!;
          steps.unshift(Array.prototype.indexOf.call(parent.children, cur));
          cur = parent;
        }
        return {
          path: steps.join('.'),
          tag: el.localName,
          className: el.getAttribute('class'),
          style: el.getAttribute('style'),
          hand: el.getAttribute('data-tellr-hand'),
          made: el.getAttribute('data-tellr-hand-made'),
          attrs: el.getAttributeNames(),
          text: el.textContent ?? '',
          children: el.childNodes.length,
          inner: el.innerHTML,
        };
      });
    },
    { html, selector },
  );
}

/** The element at `path` in a PATCH body, or null. */
async function parsedAt(page: Page, html: string, path: string): Promise<Parsed | null> {
  const all = await parsedAll(page, html, '*');
  return all.find((p) => p.path === path) ?? null;
}

/** A PATCH body's DOM, serialised by the browser: equal for slides that parse the same. */
async function normalised(page: Page, html: string): Promise<string> {
  return page.evaluate(
    (h) => new DOMParser().parseFromString('<!DOCTYPE html><body>' + h, 'text/html').body.innerHTML,
    html,
  );
}

/**
 * A save changes only what the user changed (spec §4, §6.11): the PATCH body, with the hand
 * declarations `props` and the hand marker taken off the elements at `paths`, is the slide as
 * served (both parsed and serialised by the browser).
 */
async function expectOnlyHandChanges(page: Page, patchHtml: string, servedHtml: string, paths: string[], props: string[]) {
  const stripped = await page.evaluate(
    ({ html, paths, props }) => {
      const body = new DOMParser().parseFromString('<!DOCTYPE html><body>' + html, 'text/html').body;
      for (const path of paths) {
        let el: Element = body;
        for (const step of path.split('.')) el = el.children[Number(step)];
        const kept = (el.getAttribute('style') ?? '')
          .split(';')
          .map((d) => d.trim())
          .filter((d) => d.length > 0 && !props.includes(d.slice(0, d.indexOf(':')).trim().toLowerCase()));
        if (kept.length > 0) el.setAttribute('style', kept.join('; '));
        else el.removeAttribute('style');
        el.removeAttribute('data-tellr-hand');
      }
      return body.innerHTML;
    },
    { html: patchHtml, paths, props },
  );
  expect(stripped, 'the PATCH is the served slide plus the hand edit, nothing else').toBe(await normalised(page, servedHtml));
}

const declarations = (style: string | null) =>
  (style ?? '')
    .split(';')
    .map((d) => d.trim())
    .filter((d) => d.length > 0);

const markerNames = (hand: string | null) => (hand ?? '').split(/[\t\n\f\r ]+/).filter((n) => n.length > 0);

async function waitForPatches(state: DeckState, count: number) {
  await expect.poll(() => state.patches.length, { message: `${count} PATCH(es) should be sent` }).toBe(count);
}

/** Presses at `from`, moves to `to` and releases, holding Alt (snapping off) unless `alt` is false. */
async function drag(page: Page, from: Point, to: Point, alt = true): Promise<void> {
  if (alt) await page.keyboard.down('Alt');
  try {
    await page.mouse.move(from.x, from.y);
    await page.mouse.down();
    await page.mouse.move(to.x, to.y, { steps: 12 });
    await page.mouse.up();
  } finally {
    if (alt) await page.keyboard.up('Alt');
  }
}

/** A slide point in the element's own top-left padding, so a press there is on the element itself. */
async function paddingPoint(frame: FrameLocator, selector: string, inset = 6): Promise<Point> {
  const r = await rectOf(frame, selector);
  return { x: r.x + inset, y: r.y + inset };
}

/** Harness check: a press at slide point `p` lands on `selector` (the nearest pointable there). */
async function expectPressOn(frame: FrameLocator, p: Point, selector: string | null): Promise<void> {
  const ok = await frame.locator('body').evaluate(
    (_body, { p, selector }) => {
      const hit = document.elementFromPoint(p.x, p.y);
      const pointable = hit?.closest('[data-tellr-point]') ?? null;
      return selector === null ? hit !== null && pointable === null : pointable === document.querySelector(selector);
    },
    { p, selector },
  );
  expect(ok, `a press at (${p.x}, ${p.y}) lands on ${selector ?? 'the slide background'}`).toBe(true);
}

/** A plain click on the element's padding: a layout selection of it (it arms, G20). */
async function selectByPadding(page: Page, selector: string) {
  const frame = stageFrame(page);
  const p = await paddingPoint(frame, selector);
  await expectPressOn(frame, p, selector);
  const at = await onPage(page, p);
  await page.mouse.click(at.x, at.y);
  await expect(frame.locator(`${selector}[data-tellr-pointed-on]`)).toBeAttached();
  await expect(frame.locator('[data-tellr-pointed-on]')).toHaveCount(1);
  await expect(page.getByTestId('selection-bar')).toBeVisible();
}

/** Clicks the page outside the frame: the stage's own padding, top left. */
async function clickAwayOnPage(page: Page) {
  const stage = await page.getByTestId('slide-stage').boundingBox();
  if (!stage) throw new Error('the stage has no layout box');
  await page.mouse.click(stage.x + 4, stage.y + 4);
}

/** J4.10, for every PATCH of a test: no editing annotation, and the slide's handles as served. */
async function expectHygiene(state: DeckState) {
  for (const [n, patch] of state.patches.entries()) {
    const what = `PATCH ${n + 1} (slide ${patch.index + 1})`;
    for (const attr of [...OVERLAY_ATTRS, 'data-tellr-edit', 'contenteditable', 'data-tellr-handle']) {
      expect(patch.html, `${what} carries no ${attr}`).not.toContain(attr);
    }
    // The stage saves the slide as the GET served it, as its text saves do: the resolved forms,
    // never a raw handle.
    expect(patch.html, `${what} carries no raw handle`).not.toMatch(/\{\{(image|ds-asset|slide):/);
    const original = state.original[patch.index];
    if (original.includes('{{slide:number}}')) {
      expect(patch.html, `${what} keeps the page-number marker as served`).toContain(
        `<span class="footer-page"><span data-tellr-slide="number">${patch.index + 1}</span></span>`,
      );
    }
    const sources = Array.from(patch.html.matchAll(/<img\b[^>]*?\bsrc="([^"]*)"/g), (m) => m[1]);
    for (const src of sources) expect(src, `${what}: an image keeps the URI the GET served`).toBe(IMAGE_URI);
    if (original.includes(IMAGE_HANDLE)) expect(sources.length, `${what} keeps the slide's image`).toBeGreaterThan(0);
  }
}

test.beforeEach(() => {
  current = null;
});

test.afterEach(async () => {
  if (current) await expectHygiene(current);
});

test.describe('hand layout on the stage', () => {
  test("the owner's example: a rectangle around the flow row, dragged down 48 px, saved and still moved after a reload", async ({ page }) => {
    const state = await mockDeck(page);
    await openEditable(page);
    const frame = stageFrame(page);
    await page.mouse.move(2, 2); // off the frame: no hover outline
    const before = await boxesByPath(frame);
    const row = await rectOf(frame, ROW);

    // A rectangle from the slide background around the whole row.
    const start = { x: 40, y: row.y - 14 };
    const end = { x: SLIDE_W - 40, y: row.y + row.height + 14 };
    await expectPressOn(frame, start, null);
    await drag(page, await onPage(page, start), await onPage(page, end), false);
    // The bridge's marquee picks the set (the outermost pointables wholly inside); read it.
    await expect(frame.locator('[data-tellr-pointed-on]').first()).toBeAttached();
    const moved = await pointedPaths(frame);
    expect(moved.length, 'the rectangle selects something').toBeGreaterThan(0);
    const rowPath = await pathOf(frame, ROW);
    for (const p of moved) expect(within(p, [rowPath]), `the selected ${p} is the row or inside it`).toBe(true);
    expect(state.patches, 'a selection rectangle saves nothing').toHaveLength(0);

    // Drag the selection down 48 slide px, by a card's own padding inside it (Alt: no snapping).
    // The card's bottom padding, mid-width: clear of the selected row's resize handles.
    const card = await rectOf(frame, CARD_1);
    const press = { x: card.x + card.width / 2, y: card.y + card.height - 6 };
    await expectPressOn(frame, press, CARD_1);
    const box = await frameBox(page);
    const from = await onPage(page, press);
    await drag(page, from, { x: from.x, y: from.y + 48 * box.scale });

    await waitForPatches(state, 1);
    for (const patch of state.patches) {
      for (const p of moved) {
        const el = await parsedAt(page, patch.html, p);
        expect(el, `the moved ${p} is in the PATCH`).not.toBeNull();
        expect(declarations(el!.style), `the moved ${p}: its style`).toContain('translate: 0px 48px');
        expect(markerNames(el!.hand), `the moved ${p}: its hand marker`).toContain('translate');
      }
    }
    // Nothing else was hand-marked, and nothing else in the slide changed.
    const marked = await parsedAll(page, state.patches[0].html, '[data-tellr-hand]');
    expect(marked.map((m) => m.path).sort()).toEqual([...moved].sort());
    await expectOnlyHandChanges(page, state.patches[0].html, FLOW_ROW_SERVED, moved, ['translate']);

    // In the frame: the moved elements and everything inside them are 48 px lower, and nothing else moved.
    await expect.poll(async () => (await rectOf(frame, ROW)).y).toBeCloseTo(row.y + 48, 1);
    const after = await boxesByPath(frame);
    for (const [path, rect] of before) {
      if (!within(path, moved)) continue;
      expectRect(after.get(path)!, { ...rect, y: rect.y + 48 }, `the moved element at ${path}`);
    }
    expectUnchanged(before, after, (path) => within(path, moved), 'after the move');

    // After a reload the stored slide shows them where they were left.
    await page.reload();
    await waitForStage(page, 'layout');
    const reloaded = await boxesByPath(stageFrame(page));
    for (const [path, rect] of after) expectRect(reloaded.get(path)!, rect, `after the reload: the element at ${path}`);
  });

  test('resize a card by its se handle: the PATCH carries the new size and footprint margins, and its neighbours stay put', async ({ page }) => {
    const state = await mockDeck(page);
    await openEditable(page);
    const frame = stageFrame(page);
    await selectByPadding(page, CARD_1);
    // A plain point on a non-text part arms the card and shows its eight handles (G20).
    await expect(frame.locator('[data-tellr-handle]')).toHaveCount(8);

    const cardPath = await pathOf(frame, CARD_1);
    const start = await frame.locator(CARD_1).evaluate((el) => {
      const cs = getComputedStyle(el);
      return {
        width: parseFloat(cs.width),
        height: parseFloat(cs.height),
        marginRight: parseFloat(cs.marginRight),
        marginBottom: parseFloat(cs.marginBottom),
      };
    });
    await page.mouse.move(2, 2);
    const before = await boxesByPath(frame);
    const card = before.get(cardPath)!;
    const se = { x: card.x + card.width, y: card.y + card.height };
    const hit = await frame
      .locator('body')
      .evaluate((_b, q) => document.elementFromPoint(q.x, q.y)?.getAttribute('data-tellr-handle') ?? null, se);
    expect(hit, 'a press at the card corner lands on its se handle').toBe('se');

    const box = await frameBox(page);
    const delta = { x: 60, y: 40 };
    const from = await onPage(page, se);
    await drag(page, from, { x: from.x + delta.x * box.scale, y: from.y + delta.y * box.scale });

    await waitForPatches(state, 1);
    const el = (await parsedAt(page, state.patches[0].html, cardPath))!;
    const decl = declarations(el.style);
    const value = (name: string) => {
      const d = decl.find((x) => x.startsWith(`${name}:`));
      expect(d, `the resized card declares ${name}`).toBeDefined();
      return d!.slice(name.length + 1).trim();
    };
    const pxOf = (name: string) => {
      const v = value(name);
      expect(v, `${name} is whole px`).toMatch(/^-?\d+px$/);
      return Number(v.slice(0, -2));
    };
    const width = pxOf('width');
    const height = pxOf('height');
    // Start size plus the delta, whole px (the page-to-slide scaling allows 1 px of rounding).
    near(width, start.width + delta.x, 1, 'the new width');
    near(height, start.height + delta.y, 1, 'the new height');
    // The footprint margins keep the card's place in the row (Addendum (Task 6)).
    expect(pxOf('margin-right')).toBe(Math.round(start.marginRight + start.width - width));
    expect(pxOf('margin-bottom')).toBe(Math.round(start.marginBottom + start.height - height));
    expect(value('flex')).toBe('none');
    expect(value('max-width')).toBe('none');
    expect(markerNames(el.hand)).toEqual(['width', 'height', 'margin-right', 'margin-bottom', 'flex', 'max-width']);
    await expectOnlyHandChanges(page, state.patches[0].html, FLOW_ROW_SERVED, [cardPath], markerNames(el.hand));

    // The frame shows the saved size, and nothing outside the card moved.
    const live = await frame.locator(CARD_1).evaluate((e) => {
      const cs = getComputedStyle(e);
      return { width: parseFloat(cs.width), height: parseFloat(cs.height) };
    });
    expect(live).toEqual({ width, height });
    const after = await boxesByPath(frame);
    expectUnchanged(before, after, (path) => within(path, [cardPath]), 'after the resize');
  });

  test('fill a card from a deck swatch: one PATCH after the pause; Escape closes the picker and the arrows then nudge', async ({ page }) => {
    const state = await mockDeck(page);
    await openEditable(page);
    const frame = stageFrame(page);
    await selectByPadding(page, CARD_1);
    const cardPath = await pathOf(frame, CARD_1);

    await page.getByTestId('selection-fill').click();
    const menu = page.getByTestId('selection-fill-menu');
    await expect(menu).toBeVisible();
    await menu.getByTestId('color-swatch-15846e').click();

    await waitForPatches(state, 1);
    const filled = (await parsedAt(page, state.patches[0].html, cardPath))!;
    expect(declarations(filled.style)).toContain('background-color: #15846e');
    expect(markerNames(filled.hand)).toEqual(['background-color']);
    await expectOnlyHandChanges(page, state.patches[0].html, FLOW_ROW_SERVED, [cardPath], ['background-color']);
    await expect(frame.locator(CARD_1)).toHaveCSS('background-color', 'rgb(21, 132, 110)');

    // Escape closes only the picker and hands focus back to its trigger (Addendum (Task 9) I1).
    await page.keyboard.press('Escape');
    await expect(menu).toHaveCount(0);
    await expect(page.getByTestId('selection-fill')).toBeFocused();
    await expect(frame.locator(`${CARD_1}[data-tellr-pointed-on]`)).toBeAttached();

    // The card is still selected and armed: ArrowDown nudges it, and does not page.
    await page.keyboard.press('ArrowDown');
    await waitForPatches(state, 2);
    await expect(position(page)).toHaveText('1 / 3');
    const nudged = (await parsedAt(page, state.patches[1].html, cardPath))!;
    expect(declarations(nudged.style)).toEqual(['background-color: #15846e', 'translate: 0px 1px']);
    expect(markerNames(nudged.hand)).toEqual(['translate', 'background-color']);
    await expectOnlyHandChanges(page, state.patches[1].html, FLOW_ROW_SERVED, [cardPath], ['translate', 'background-color']);
  });

  test('Add text box opens with "Text" selected and saves what is typed; Add box is selected and armed, so ArrowRight nudges it', async ({ page }) => {
    const state = await mockDeck(page);
    await openEditable(page);
    const frame = stageFrame(page);
    await page.mouse.move(2, 2);
    const before = await boxesByPath(frame);

    // ── Add text box ──
    await page.getByTestId('stage-add-text').click();
    const textBox = frame.locator('[data-tellr-hand-made="text"]');
    await expect(textBox).toHaveAttribute('contenteditable', 'true');
    await expect(textBox).toBeFocused();
    expect(await frame.locator('body').evaluate(() => getSelection()?.toString() ?? '')).toBe('Text');
    await page.keyboard.type('Hand note');
    await expect(textBox).toHaveText('Hand note');
    await clickAwayOnPage(page);

    await expect.poll(() => state.patches.at(-1)?.html.includes('Hand note') ?? false, {
      message: 'the typed text is saved',
    }).toBe(true);
    const texts = await parsedAll(page, state.patches.at(-1)!.html, '[data-tellr-hand-made="text"]');
    expect(texts, 'one hand-made text box').toHaveLength(1);
    expect(texts[0].text).toBe('Hand note');
    // Centred on the slide (640, 360): 400×64 at (440, 328) from the root's padding box (Addendum (Task 4)).
    const textDecl = declarations(texts[0].style);
    for (const d of ['width: 400px', 'height: 64px', 'position: absolute', 'left: 440px', 'top: 328px']) {
      expect(textDecl, `the text box declares ${d}`).toContain(d);
    }
    // It lands where the user sees it: centred on the slide in the frame.
    expectRect(await rectOf(frame, '[data-tellr-hand-made="text"]'), { x: 440, y: 328, width: 400, height: 64 }, 'the text box');
    const textCount = state.patches.length;

    // ── Add box ──
    await page.getByTestId('stage-add-box').click();
    await expect.poll(() => state.patches.length, { message: 'Add box saves' }).toBe(textCount + 1);
    const boxes = await parsedAll(page, state.patches.at(-1)!.html, '[data-tellr-hand-made="box"]');
    expect(boxes, 'one hand-made box').toHaveLength(1);
    const boxDecl = declarations(boxes[0].style);
    for (const d of ['width: 320px', 'height: 200px', 'position: absolute', 'left: 480px', 'top: 260px']) {
      expect(boxDecl, `the box declares ${d}`).toContain(d);
    }
    const boxEl = frame.locator('[data-tellr-hand-made="box"]');
    await expect(boxEl).toHaveAttribute('data-tellr-pointed-on', /.*/);
    expectRect(await rectOf(frame, '[data-tellr-hand-made="box"]'), { x: 480, y: 260, width: 320, height: 200 }, 'the box');
    // New things push nothing aside.
    const afterAdds = await boxesByPath(frame);
    expectUnchanged(before, afterAdds, () => false, 'after both adds');

    // Selected and armed in the replaced frame: ArrowRight nudges it (focus came back to the stage).
    await page.keyboard.press('ArrowRight');
    await expect.poll(() => state.patches.length, { message: 'the nudge saves' }).toBe(textCount + 2);
    await expect(position(page)).toHaveText('1 / 3');
    const nudged = await parsedAll(page, state.patches.at(-1)!.html, '[data-tellr-hand-made="box"]');
    expect(declarations(nudged[0].style)).toContain('translate: 1px 0px');
    expect(markerNames(nudged[0].hand)).toContain('translate');
  });

  test('⌘/Ctrl+D duplicates a card 16 px down and right, nothing else moves; Delete leaves a spacer and its neighbours stay put', async ({ page }) => {
    const state = await mockDeck(page);
    await openEditable(page);
    const frame = stageFrame(page);

    // ── Duplicate (the keyboard path) ──
    await selectByPadding(page, CARD_3);
    const cardPath = await pathOf(frame, CARD_3);
    const rowPath = await pathOf(frame, ROW);
    const rowChildren = await frame.locator(ROW).evaluate((el) => el.children.length);
    const measured = await frame.locator(CARD_3).evaluate((el) => {
      const h = el as HTMLElement;
      return { width: h.offsetWidth, height: h.offsetHeight, left: h.offsetLeft, top: h.offsetTop };
    });
    await page.mouse.move(2, 2);
    const before = await boxesByPath(frame);
    const original = before.get(cardPath)!;

    await page.keyboard.press('ControlOrMeta+d');
    await waitForPatches(state, 1);
    const copyPath = `${rowPath}.${rowChildren}`;
    const copies = await parsedAll(page, state.patches[0].html, '[data-tellr-hand-made="copy"]');
    expect(copies.map((c) => c.path), 'one copy, appended to the row').toEqual([copyPath]);
    const copy = copies[0];
    expect(copy.className).toBe('ad-card');
    // A copy of it, styling and all: the original's own contents, byte for byte.
    const originalInPatch = (await parsedAt(page, state.patches[0].html, cardPath))!;
    expect(originalInPatch.style, 'the original is untouched').toBeNull();
    expect(copy.inner).toBe(originalInPatch.inner);
    expect(copy.text).toContain('Train');
    expect(declarations(copy.style)).toEqual([
      'box-sizing: border-box',
      'margin: 0px',
      `width: ${measured.width}px`,
      `height: ${measured.height}px`,
      'position: absolute',
      `left: ${measured.left + 16}px`,
      `top: ${measured.top + 16}px`,
    ]);
    expect(markerNames(copy.hand)).toEqual(['width', 'height', 'position', 'left', 'top']);
    // Its image keeps the slide's image (the copy is made from the stored slide).
    const copyImages = await parsedAll(page, state.patches[0].html, '[data-tellr-hand-made="copy"] img');
    expect(copyImages).toHaveLength(1);

    // In the rebuilt frame the copy sits 16 px down and right at the original's size, and selected.
    const copyInFrame = frame.locator('[data-tellr-hand-made="copy"]');
    await expect(copyInFrame).toHaveAttribute('data-tellr-pointed-on', /.*/);
    expectRect(
      await rectOf(frame, '[data-tellr-hand-made="copy"]'),
      { x: original.x + 16, y: original.y + 16, width: original.width, height: original.height },
      'the copy',
      0.6,
    );
    const afterCopy = await boxesByPath(frame);
    expectUnchanged(before, afterCopy, () => false, 'after the duplicate');

    // ── Delete an in-flow card ──
    await selectByPadding(page, CARD_2);
    const deletedPath = await pathOf(frame, CARD_2);
    const deleted = await frame.locator(CARD_2).evaluate((el) => {
      const h = el as HTMLElement;
      const cs = getComputedStyle(h);
      return {
        width: h.offsetWidth,
        height: h.offsetHeight,
        margin: [cs.marginTop, cs.marginRight, cs.marginBottom, cs.marginLeft].map((m) => `${Math.round(parseFloat(m))}px`),
      };
    });
    await page.mouse.move(2, 2);
    const beforeDelete = await boxesByPath(frame);

    await page.keyboard.press('Delete');
    await waitForPatches(state, 2);
    const spacer = (await parsedAt(page, state.patches[1].html, deletedPath))!;
    expect(spacer.tag).toBe('div');
    expect(spacer.made).toBe('spacer');
    expect(spacer.className).toBe('ad-card');
    expect(spacer.children, 'the spacer is empty').toBe(0);
    expect(spacer.attrs.sort()).toEqual(['aria-hidden', 'class', 'data-tellr-hand', 'data-tellr-hand-made', 'style']);
    expect(declarations(spacer.style)).toEqual([
      'visibility: hidden',
      'box-sizing: border-box',
      `margin: ${deleted.margin.join(' ')}`,
      `width: ${deleted.width}px`,
      `height: ${deleted.height}px`,
      'flex: none',
    ]);
    expect(markerNames(spacer.hand)).toEqual(['width', 'height', 'flex']);
    expect(state.patches[1].html).not.toContain('Prepare');

    await expect(frame.locator('[data-tellr-hand-made="spacer"]')).toHaveCount(1);
    const afterDelete = await boxesByPath(frame);
    expectUnchanged(beforeDelete, afterDelete, (path) => within(path, [deletedPath]), 'after the delete');
  });

  test('⌘Z twice then ⌘⇧Z walks back through two hand edits and forward again', async ({ page }) => {
    const state = await mockDeck(page);
    await openEditable(page);
    const frame = stageFrame(page);
    const servedFirst = deckBody(state).slide_deck.slides[0].html;
    const card1 = await pathOf(frame, CARD_1);
    const box = await frameBox(page);

    // A: move card 1 down 30 px. B: move card 3 down 20 px.
    const pressA = await onPage(page, await paddingPoint(frame, CARD_1));
    await drag(page, pressA, { x: pressA.x, y: pressA.y + 30 * box.scale });
    await waitForPatches(state, 1);
    const pressB = await onPage(page, await paddingPoint(frame, CARD_3));
    await drag(page, pressB, { x: pressB.x, y: pressB.y + 20 * box.scale });
    await waitForPatches(state, 2);
    const [afterA, afterB] = state.patches.map((p) => p.html);
    expect(afterB).not.toBe(afterA);

    await page.keyboard.press('ControlOrMeta+z');
    await waitForPatches(state, 3);
    expect(state.patches[2].html, 'the first ⌘Z saves the slide after A').toBe(afterA);

    await page.keyboard.press('ControlOrMeta+z');
    await waitForPatches(state, 4);
    const beforeA = state.patches[3].html;
    expect(beforeA).not.toContain('data-tellr-hand');
    const restored = (await parsedAt(page, beforeA, card1))!;
    expect(restored.style, 'card 1 is back with no style of its own').toBeNull();
    expect(await normalised(page, beforeA), 'the second ⌘Z saves the slide before A').toBe(
      await normalised(page, servedFirst),
    );

    await page.keyboard.press('ControlOrMeta+Shift+z');
    await waitForPatches(state, 5);
    expect(state.patches[4].html, '⌘⇧Z saves the slide after A, byte for byte').toBe(afterA);
    expect(state.patches.map((p) => p.index)).toEqual([0, 0, 0, 0, 0]);
  });

  test('a Ctrl-held click opens no context menu and saves nothing', async ({ page }) => {
    const state = await mockDeck(page);
    await openEditable(page);
    const frame = stageFrame(page);
    // Every contextmenu the frame's window sees, after the bridge's capture listener has run.
    await frame.locator('body').evaluate(() => {
      const w = window as unknown as { __contextMenus: boolean[] };
      w.__contextMenus = [];
      window.addEventListener('contextmenu', (e) => w.__contextMenus.push(e.defaultPrevented));
    });

    const a = await onPage(page, await paddingPoint(frame, CARD_1));
    const b = await onPage(page, await paddingPoint(frame, CARD_3));
    await page.keyboard.down('Control');
    try {
      await page.mouse.click(a.x, a.y); // the Mac's Ctrl-click
      await page.mouse.click(b.x, b.y, { button: 'right' }); // a Ctrl-held contextmenu, whatever the OS
    } finally {
      await page.keyboard.up('Control');
    }
    const menus = await frame
      .locator('body')
      .evaluate(() => (window as unknown as { __contextMenus: boolean[] }).__contextMenus);
    expect(menus.length, 'the frame saw a Ctrl-held contextmenu').toBeGreaterThan(0);
    expect(menus.every(Boolean), `every Ctrl-held contextmenu is prevented: ${JSON.stringify(menus)}`).toBe(true);
    // Ctrl-click is additive: both cards are selected, and no box opened.
    await expect(frame.locator('[data-tellr-pointed-on]')).toHaveCount(2);
    await expect(frame.locator('[contenteditable="true"]')).toHaveCount(0);

    // Flush: a nudge must PATCH, after anything the clicks would have saved.
    await page.keyboard.press('ArrowRight');
    await waitForPatches(state, 1);
    const marked = await parsedAll(page, state.patches[0].html, '[data-tellr-hand]');
    expect(marked.map((m) => m.path).sort()).toEqual([await pathOf(frame, CARD_1), await pathOf(frame, CARD_3)].sort());
    for (const m of marked) expect(declarations(m.style)).toContain('translate: 1px 0px');
  });

  test('with nothing selected, ArrowRight pages on a fresh load', async ({ page }) => {
    await mockDeck(page);
    await openEditable(page);
    await expect(stageFrame(page).locator('[data-tellr-pointed-on]')).toHaveCount(0);
    await page.keyboard.press('ArrowRight');
    await expect(position(page)).toHaveText('2 / 3');
  });

  test('after typing in a text box and Escape, ArrowRight pages (the text click does not arm)', async ({ page }) => {
    const state = await mockDeck(page);
    await openEditable(page);
    const frame = stageFrame(page);
    const note = frame.locator(NOTE);
    await note.click();
    await expect(note).toHaveAttribute('contenteditable', 'true');
    await expect(note).toBeFocused();
    await page.keyboard.press('End');
    await page.keyboard.type(' typed');
    await page.keyboard.press('Escape');
    await expect(note).not.toHaveAttribute('contenteditable', 'true');
    // The text stays pointed at for Ask Tellr, but its set is not armed.
    await expect(frame.locator(`${NOTE}[data-tellr-pointed-on]`)).toBeAttached();

    await page.keyboard.press('ArrowRight');
    await expect(position(page)).toHaveText('2 / 3');
    expect(state.patches).toHaveLength(0);
  });

  test('a Legacy deck has no Add buttons, and a drag over a card moves nothing', async ({ page }) => {
    const state = await mockDeck(page, { deckMode: 'legacy' });
    await page.goto(`/sessions/${TEST_SESSION_ID}/edit`);
    await expect(position(page)).toHaveText('1 / 3');
    await expect(page.getByTestId('deck-mode-select')).toHaveValue('legacy');
    await waitForStage(page, 'text');
    const frame = stageFrame(page);
    await expect(frame.locator('[data-tellr-point]')).toHaveCount(0);
    await expect(frame.locator('[data-tellr-overlay]')).toHaveCount(0);
    await expect(page.getByTestId('stage-add-text')).toHaveCount(0);
    await expect(page.getByTestId('stage-add-box')).toHaveCount(0);

    const before = await rectOf(frame, CARD_1);
    const press = await onPage(page, await paddingPoint(frame, CARD_1));
    const box = await frameBox(page);
    await drag(page, press, { x: press.x + 60 * box.scale, y: press.y + 40 * box.scale });
    expectRect(await rectOf(frame, CARD_1), before, 'the card after the drag');
    await expect(page.getByTestId('selection-bar')).toHaveCount(0);
    await expect(frame.locator('[data-tellr-handle]')).toHaveCount(0);

    // Flush: a text edit still saves on a Legacy deck, after anything the drag would have saved.
    const note = frame.locator(NOTE);
    await note.click();
    await expect(note).toHaveAttribute('contenteditable', 'true');
    await page.keyboard.press('End');
    await page.keyboard.type(' (legacy)');
    await clickAwayOnPage(page);
    await waitForPatches(state, 1);
    expect(state.patches[0].html).toContain('the last 30 days. (legacy)</p>');
    expect(state.patches[0].html).not.toContain('data-tellr-hand');
  });

  test('a read-only session has none of the tools: no Add buttons, no selection bar, and a drag moves nothing', async ({ page }) => {
    const state = await mockDeck(page);
    await page.goto(`/sessions/${TEST_SESSION_ID}/view`);
    await waitForStage(page, 'read-only');
    const frame = stageFrame(page);
    await expect(frame.locator('[data-tellr-point]')).toHaveCount(0);
    await expect(page.getByTestId('stage-add-text')).toHaveCount(0);
    await expect(page.getByTestId('stage-add-box')).toHaveCount(0);

    const before = await rectOf(frame, CARD_1);
    const press = await onPage(page, await paddingPoint(frame, CARD_1));
    await page.mouse.click(press.x, press.y);
    await expect(page.getByTestId('selection-bar')).toHaveCount(0);
    const box = await frameBox(page);
    await drag(page, press, { x: press.x + 60 * box.scale, y: press.y + 40 * box.scale });
    expectRect(await rectOf(frame, CARD_1), before, 'the card after the drag');
    await expect(page.getByTestId('selection-bar')).toHaveCount(0);

    // Flush: the same deck on the edit route saves a nudge; it is the only PATCH.
    await page.goto(`/sessions/${TEST_SESSION_ID}/edit`);
    await waitForStage(page, 'layout');
    await selectByPadding(page, CARD_1);
    await page.keyboard.press('ArrowRight');
    await waitForPatches(state, 1);
    const marked = await parsedAll(page, state.patches[0].html, '[data-tellr-hand]');
    expect(marked.map((m) => m.path)).toEqual([await pathOf(stageFrame(page), CARD_1)]);
    expect(declarations(marked[0].style)).toEqual(['translate: 1px 0px']);
  });
});

test.describe('hand layout in a padded, positioned section (Review Focus 2)', () => {
  test('a duplicate inside the section and a new box land where the user sees them', async ({ page }) => {
    // The fixture's section sits at the frame's origin, where an offset taken from the wrong
    // origin (the frame, the slide root) equals the right one. A padded slide root moves the
    // section off it, so a copy placed from anything but the section's padding box lands elsewhere.
    const state = await mockDeck(page, {
      slides: [{ html: POSITIONED_SECTION.html }, { html: SLIDE_2 }, { html: SLIDE_3 }],
      css: `${POSITIONED_SECTION.css}\n.slide{padding:48px 64px}`,
    });
    await openEditable(page, '.ps-title');
    const frame = stageFrame(page);
    // Harness check: the note's containing block is the padded, positioned section, away from the
    // frame's origin.
    expect(
      await frame.locator('.ps-note').evaluate((el) => (el as HTMLElement).offsetParent?.localName ?? null),
    ).toBe('section');
    const section = await rectOf(frame, 'section');
    expect(section.x, 'the section sits right of the frame origin').toBeGreaterThan(32);
    expect(section.y, 'the section sits below the frame origin').toBeGreaterThan(32);

    // ⌘/Ctrl-click: a layout selection of the note that opens no box.
    await frame.locator('.ps-note').click({ modifiers: ['ControlOrMeta'] });
    await expect(frame.locator('.ps-note[data-tellr-pointed-on]')).toBeAttached();
    await expect(frame.locator('[contenteditable="true"]')).toHaveCount(0);
    await page.mouse.move(2, 2);
    const before = await boxesByPath(frame);
    const note = await rectOf(frame, '.ps-note');

    await page.keyboard.press('ControlOrMeta+d');
    await waitForPatches(state, 1);
    const copies = await parsedAll(page, state.patches[0].html, '[data-tellr-hand-made="copy"]');
    expect(copies, 'one copy').toHaveLength(1);
    expect(copies[0].tag).toBe('p');
    const copy = frame.locator('[data-tellr-hand-made="copy"]');
    await expect(copy).toHaveAttribute('data-tellr-pointed-on', /.*/);
    expectRect(
      await rectOf(frame, '[data-tellr-hand-made="copy"]'),
      { x: note.x + 16, y: note.y + 16, width: note.width, height: note.height },
      'the copy of the note',
      0.6,
    );
    expectUnchanged(before, await boxesByPath(frame), () => false, 'after the duplicate');

    await page.getByTestId('stage-add-box').click();
    await waitForPatches(state, 2);
    await expect(frame.locator('[data-tellr-hand-made="box"]')).toHaveAttribute('data-tellr-pointed-on', /.*/);
    expectRect(
      await rectOf(frame, '[data-tellr-hand-made="box"]'),
      { x: 480, y: 260, width: 320, height: 200 },
      'the new box, centred on the slide',
    );
    expectUnchanged(before, await boxesByPath(frame), () => false, 'after the add');
  });
});

test.describe('hand layout on a two-chart slide', () => {
  test('deleting one chart leaves the other drawing (spec §6.8)', async ({ page }) => {
    const state = await mockDeck(page, {
      slides: [{ html: TWO_CHARTS.html, scripts: CHART_STAND_IN + TWO_CHARTS.js }, { html: SLIDE_2 }, { html: SLIDE_3 }],
      css: TWO_CHARTS.css,
    });
    await openEditable(page, '.tc-title');
    const frame = stageFrame(page);
    // Harness check: the stand-in ran and painted both canvases.
    await expect
      .poll(() => frame.locator('body').evaluate(() => (window as unknown as { __charts: string[] }).__charts))
      .toEqual(['revenueChart', 'marginChart']);

    // Select the revenue chart's wrapper by its own area (below the canvas), then Delete.
    const wrapper = '.tc-panel:nth-child(1) > .tc-chart';
    const r = await rectOf(frame, wrapper);
    const p = { x: r.x + r.width - 10, y: r.y + r.height - 10 };
    await expectPressOn(frame, p, wrapper);
    const wrapperPath = await pathOf(frame, wrapper);
    const at = await onPage(page, p);
    await page.mouse.click(at.x, at.y);
    await expect(frame.locator(`${wrapper}[data-tellr-pointed-on]`)).toBeAttached();
    await page.keyboard.press('Delete');

    await waitForPatches(state, 1);
    const html = state.patches[0].html;
    expect(html).not.toContain('id="revenueChart"');
    expect(html).toContain('<canvas id="marginChart"></canvas>');
    const spacer = (await parsedAt(page, html, wrapperPath))!;
    expect(spacer.made).toBe('spacer');
    expect(spacer.className).toBe('tc-chart');
    expect(spacer.children).toBe(0);

    // The rebuilt frame runs the slide's scripts again: the other chart still draws.
    await expect(frame.locator('#revenueChart')).toHaveCount(0);
    await expect(frame.locator('#marginChart')).toHaveCount(1);
    await expect
      .poll(() => frame.locator('body').evaluate(() => (window as unknown as { __charts?: string[] }).__charts))
      .toEqual(['marginChart']);
    const painted = await frame.locator('#marginChart').evaluate((c) => {
      const canvas = c as HTMLCanvasElement;
      const data = canvas.getContext('2d')!.getImageData(0, 0, canvas.width, canvas.height).data;
      let n = 0;
      for (let i = 3; i < data.length; i += 4) if (data[i] > 0) n++;
      return n;
    });
    expect(painted, 'the margin chart has painted pixels').toBeGreaterThan(0);
  });
});
