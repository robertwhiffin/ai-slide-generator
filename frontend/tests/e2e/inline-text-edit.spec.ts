/**
 * In-place text editing, Task 4: the viewer wired to the editable stage, driven end to end in a
 * real browser against the real app (AppLayout → SlideViewer → SlideStage → the edit bridge).
 *
 * Sources, later ones overriding earlier ones: task-4-brief.md Step 2, PLAN-CORRECTIONS C1, C3,
 * C4, C27 and the Task 2 / Task 3 addenda, then the supervisor's task-4-rulings.md (T4-E1 and the
 * e2e additions). Each test name or comment names what it pins.
 *
 * Harness:
 *   - setupMocks + mockSessionWithSlides + empty contributors, as slide-viewer.spec.ts: an empty
 *     contributors list grants the editing lock, so the deck is editable.
 *   - `GET …/sessions/<id>/slides` serves a mutable 3-slide deck. `PATCH …/api/slides/<n>` records
 *     its body, writes the html into the deck and answers the stored form `{ index, slide_id,
 *     html }`. So the refreshed deck carries exactly the html the stage sent (C3's premise).
 *   - Every test first waits for the stage frame's annotated document (`h1[data-tellr-edit]`):
 *     the frame only carries unit annotations once the viewer has made the stage editable.
 *   - The stage frame is scaled to fit, so a point inside the slide is computed from the frame's
 *     on-page box (Playwright adds a click `position` unscaled).
 *   - "Nothing was saved" is never checked after a sleep. A later save that must PATCH is the
 *     flush: text saves are serialised (S1), so a wrong earlier PATCH would already be recorded.
 */
import { test, expect, type FrameLocator, type Page } from '@playwright/test';
import { setupMocks } from '../helpers/setup-mocks';
import { mockSessionWithSlides, TEST_SESSION_ID } from '../helpers/session-helpers';

const SLIDE_0 =
  '<div class="slide"><h1>Old <span class="accent">title</span></h1><p>Body text here</p>' +
  '<ul><li>One</li><li>Two</li><li>Three</li></ul>' +
  '<div class="chart"><canvas id="c1"></canvas></div>' +
  '<div class="footer">Deck · <span data-tellr-slide="number">1</span></div></div>';
const SLIDE_1 = '<div class="slide"><h1>Second slide</h1><p>Second body</p></div>';
const SLIDE_2 = '<div class="slide"><h1>Third slide</h1><p>Third body</p></div>';

const SLIDE_W = 1280;

interface Patch {
  index: number;
  html: string;
  sessionId: string;
}

interface DeckState {
  slides: Array<{ slide_id: string; html: string }>;
  patches: Patch[];
  /** 'patch-start' / 'patch-end' / 'chat', in the order the routes saw them (T4-E1). */
  events: string[];
}

function deckBody(state: DeckState) {
  return {
    session_id: TEST_SESSION_ID,
    slide_deck: {
      title: 'Inline editing deck',
      slide_count: state.slides.length,
      css: '',
      external_scripts: [],
      scripts: '',
      // No content_hash: auto-verification stays out of the way.
      slides: state.slides.map((s, index) => ({ index, slide_id: s.slide_id, html: s.html, scripts: '' })),
      findings: [],
    },
  };
}

/** Opens the deck on the edit route and waits until the stage frame is the editable document. */
async function openEditableDeck(page: Page, opts: { patchDelayMs?: number } = {}): Promise<DeckState> {
  const state: DeckState = {
    slides: [SLIDE_0, SLIDE_1, SLIDE_2].map((html, i) => ({ slide_id: `slide-${i}`, html })),
    patches: [],
    events: [],
  };

  await setupMocks(page);
  await mockSessionWithSlides(page);
  await page.route(`http://127.0.0.1:8000/api/sessions/${TEST_SESSION_ID}/contributors`, (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ contributors: [] }) }),
  );
  // Registered after mockSessionWithSlides, so it wins (Playwright matches the newest route first).
  await page.route(`http://127.0.0.1:8000/api/sessions/${TEST_SESSION_ID}/slides`, (route) => {
    if (route.request().method() !== 'GET') return route.fallback();
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(deckBody(state)) });
  });
  await page.route(/^http:\/\/127\.0\.0\.1:8000\/api\/slides\/(\d+)$/, async (route) => {
    if (route.request().method() !== 'PATCH') return route.fallback();
    const index = Number(/\/api\/slides\/(\d+)$/.exec(route.request().url())![1]);
    const body = route.request().postDataJSON() as { html: string; session_id: string };
    state.events.push('patch-start');
    state.patches.push({ index, html: body.html, sessionId: body.session_id });
    if (opts.patchDelayMs) await new Promise((r) => setTimeout(r, opts.patchDelayMs));
    state.slides[index] = { ...state.slides[index], html: body.html };
    state.events.push('patch-end');
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ index, slide_id: state.slides[index].slide_id, html: body.html }),
    });
  });
  // The turn a stage action starts goes through ChatPanel's send path (dev mode streams).
  await page.route('http://127.0.0.1:8000/api/chat/stream', (route) => {
    state.events.push('chat');
    return route.fallback();
  });

  await page.goto(`/sessions/${TEST_SESSION_ID}/edit`);
  await expect(page.getByTestId('slide-viewer')).toBeVisible();
  await expect(page.getByTestId('stage-position')).toHaveText('1 / 3');
  // Harness check: the stage shows this spec's deck. A failure after this line is about editing.
  await expect(stageFrame(page).locator('h1')).toHaveText('Old title');
  // The viewer made the stage editable: its frame holds the annotated document.
  await expect(stageFrame(page).locator('h1[data-tellr-edit]')).toBeAttached();
  return state;
}

function stageFrame(page: Page): FrameLocator {
  return page.frameLocator('[data-testid="slide-stage-frame"]');
}

const position = (page: Page) => page.getByTestId('stage-position');

async function frameBox(page: Page) {
  const box = await page.getByTestId('slide-stage-frame').boundingBox();
  if (!box) throw new Error('the stage frame has no layout box');
  return { ...box, scale: box.width / SLIDE_W };
}

/** Clicks a unit and waits until it is the box being edited. */
async function openBox(page: Page, selector: string) {
  const unit = stageFrame(page).locator(selector).first();
  await unit.click();
  await expect(unit).toHaveAttribute('contenteditable', 'true');
  await expect(unit).toBeFocused();
  return unit;
}

/** Clicks the page outside the frame: the stage's own padding, top left. */
async function clickAwayOnPage(page: Page) {
  const stage = await page.getByTestId('slide-stage').boundingBox();
  if (!stage) throw new Error('the stage has no layout box');
  await page.mouse.click(stage.x + 4, stage.y + 4);
}

/** Clicks inside the slide on a spot that is no unit (below every block, toward the right). */
async function clickNoUnitInSlide(page: Page) {
  const box = await frameBox(page);
  await page.mouse.click(box.x + box.width * 0.9, box.y + box.height * 0.85);
}

/** The on-page point at the middle of `word` inside the first element `selector` finds in the frame. */
async function pointOnWord(page: Page, selector: string, word: string) {
  const inFrame = await stageFrame(page)
    .locator(selector)
    .first()
    .evaluate((el, w) => {
      const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
      for (let n = walker.nextNode(); n; n = walker.nextNode()) {
        const at = (n.textContent ?? '').indexOf(w);
        if (at < 0) continue;
        const range = document.createRange();
        range.setStart(n, at);
        range.setEnd(n, at + w.length);
        const r = range.getBoundingClientRect();
        return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
      }
      throw new Error(`no "${w}" in ${el.outerHTML}`);
    }, word);
  const box = await frameBox(page);
  return { x: box.x + inFrame.x * box.scale, y: box.y + inFrame.y * box.scale };
}

async function waitForPatches(state: DeckState, count: number) {
  await expect.poll(() => state.patches.length, { message: `${count} PATCH(es) should be sent` }).toBe(count);
}

const liCount = (html: string) => (html.match(/<li\b/g) ?? []).length;

test.describe('in-place text editing in the viewer', () => {
  test('retype a paragraph and click away saves it', async ({ page }) => {
    const state = await openEditableDeck(page);
    const p = await openBox(page, 'p');
    await page.keyboard.press('ControlOrMeta+a');
    await page.keyboard.type('Rewritten');
    await expect(p).toHaveText('Rewritten');
    await clickAwayOnPage(page);

    await waitForPatches(state, 1);
    const [patch] = state.patches;
    expect(patch.index).toBe(0);
    expect(patch.sessionId).toBe(TEST_SESSION_ID);
    expect(patch.html).toContain('<p>Rewritten</p>');
    expect(patch.html).not.toContain('Body text here');
    // Everything else on the slide is kept, byte for byte.
    expect(patch.html).toContain('<canvas id="c1"></canvas>');
    expect(patch.html).toContain('<span class="accent">title</span>');
    expect(patch.html).toContain('<span data-tellr-slide="number">1</span>');
    expect(patch.html).toBe(SLIDE_0.replace('Body text here', 'Rewritten'));
    expect(patch.html).not.toContain('data-tellr-edit');
    expect(patch.html).not.toContain('contenteditable');

    await expect(page.getByTestId('stage-edit-status')).toHaveText('Saved');
    // Spec 6.3.5: the refreshed deck reaches the ribbon; slide 1's thumbnail shows the new text.
    await expect(page.frameLocator('[data-testid="ribbon-thumb-0"] iframe').locator('p')).toHaveText('Rewritten');
  });

  for (const [variant, clickAway] of [
    ['(a) click away on the page, outside the frame', clickAwayOnPage],
    ['(b) click away inside the slide on no unit, so the frame keeps focus', clickNoUnitInSlide],
  ] as const) {
    test(`arrow keys page right after an edit ${variant}`, async ({ page }) => {
      const state = await openEditableDeck(page);
      await openBox(page, 'p');
      await page.keyboard.press('End');
      await page.keyboard.type('-edited');
      await clickAway(page);

      // No extra click: the next arrow key pages.
      await page.keyboard.press('ArrowRight');
      await expect(position(page)).toHaveText('2 / 3');

      await waitForPatches(state, 1);
      expect(state.patches[0].index).toBe(0);
      expect(state.patches[0].html).toContain('<p>Body text here-edited</p>');
    });
  }

  test('Escape reverts without saving', async ({ page }) => {
    const state = await openEditableDeck(page);
    const h1 = await openBox(page, 'h1');
    await page.keyboard.press('End');
    await page.keyboard.type('XYZ');
    await expect(h1).toContainText('XYZ');

    await page.keyboard.press('Escape');
    await expect(h1).toHaveText('Old title');
    expect(await h1.innerHTML()).toBe('Old <span class="accent">title</span>');
    await expect(h1).not.toHaveAttribute('contenteditable', 'true');

    // Spec 6.3.4: right after Escape the arrow keys page again.
    await page.keyboard.press('ArrowRight');
    await expect(position(page)).toHaveText('2 / 3');

    // Flush: a save on slide 2 must PATCH, and would come after any save Escape made.
    await expect(stageFrame(page).locator('h1')).toHaveText('Second slide');
    await openBox(page, 'p');
    await page.keyboard.press('End');
    await page.keyboard.type('-two');
    await clickAwayOnPage(page);
    await waitForPatches(state, 1);
    expect(state.patches.map((p) => p.index)).toEqual([1]);
    expect(state.patches[0].html).toBe(SLIDE_1.replace('Second body', 'Second body-two'));
    expect(state.slides[0].html).toBe(SLIDE_0);
  });

  test('bold from the format bar', async ({ page }) => {
    const state = await openEditableDeck(page);
    const word = await pointOnWord(page, 'p', 'Body');
    await page.mouse.dblclick(word.x, word.y);
    const p = stageFrame(page).locator('p');
    await expect(p).toHaveAttribute('contenteditable', 'true');

    await expect(page.getByTestId('format-bar')).toBeVisible();
    await page.getByTestId('format-bold').click();
    // The bar keeps the box open (its mousedown never takes focus), so the command lands.
    await expect(p.locator('b')).toHaveText(/^Body\s?$/);
    await expect(p).toHaveAttribute('contenteditable', 'true');

    await clickAwayOnPage(page);
    await waitForPatches(state, 1);
    expect(state.patches[0].index).toBe(0);
    expect(state.patches[0].html).toMatch(/<p><b>Body\s?<\/b>\s?text here<\/p>/);
  });

  test('colour from a swatch, then a typed hex, while the box stays open', async ({ page }) => {
    const state = await openEditableDeck(page);
    const word = await pointOnWord(page, 'p', 'Body');
    await page.mouse.dblclick(word.x, word.y);
    const p = stageFrame(page).locator('p');
    await expect(p).toHaveAttribute('contenteditable', 'true');

    await page.getByTestId('format-color').click();
    await expect(page.getByTestId('format-color-menu')).toBeVisible();
    await page.getByTestId('color-swatch-000000').click();
    await expect(p.locator('span[style]')).toHaveCSS('color', 'rgb(0, 0, 0)');

    // Typing in the hex field takes focus from the frame; the menu holds the box open.
    await page.getByTestId('color-hex-input').fill('00A972');
    await page.getByTestId('color-hex-input').press('Enter');
    await expect(p.locator('span[style]')).toHaveCSS('color', 'rgb(0, 169, 114)');
    await expect(p).toHaveAttribute('contenteditable', 'true');
    // Enter applies the colour and leaves focus in the field: Tab reaches the opacity field,
    // and nothing typed lands in the slide.
    await expect(page.getByTestId('color-hex-input')).toBeFocused();
    await page.keyboard.press('Tab');
    await expect(page.getByTestId('color-alpha-input')).toBeFocused();
    await expect(p).toHaveText(/^Body\s?text here$/);
    expect(state.patches).toHaveLength(0);

    await clickAwayOnPage(page);
    await waitForPatches(state, 1);
    expect(state.patches[0].index).toBe(0);
    expect(state.patches[0].html).toMatch(/<p><span data-tellr-style="" style="color: #00a972;">Body\s?<\/span>\s?text here<\/p>/);
    expect(state.patches[0].html).not.toContain('<font');
    await expect(page.getByTestId('format-color-menu')).toHaveCount(0);
  });

  test('font size from the menu: a preset, then a typed size', async ({ page }) => {
    const state = await openEditableDeck(page);
    const word = await pointOnWord(page, 'p', 'Body');
    await page.mouse.dblclick(word.x, word.y);
    const p = stageFrame(page).locator('p');
    await expect(p).toHaveAttribute('contenteditable', 'true');

    await page.getByTestId('format-size').click();
    await page.getByTestId('format-size-option-40').click();
    await expect(p.locator('span[style]')).toHaveCSS('font-size', '40px');
    await expect(page.getByTestId('format-size')).toHaveText(/40/);

    await page.getByTestId('format-size').click();
    await page.getByTestId('format-size-input').fill('30');
    await page.getByTestId('format-size-input').press('Enter');
    await expect(p.locator('span[style]')).toHaveCSS('font-size', '30px');
    await expect(p).toHaveAttribute('contenteditable', 'true');

    await clickAwayOnPage(page);
    await waitForPatches(state, 1);
    expect(state.patches[0].html).toMatch(/<p><span data-tellr-style="" style="font-size: 30px;">Body\s?<\/span>\s?text here<\/p>/);
  });

  for (const [what, target] of [
    ['the Next button', 'stage-next'],
    ['a thumbnail', 'ribbon-thumb-2'],
  ] as const) {
    test(`clicking ${what} while a menu holds the box saves the edit and closes it; the next click pages`, async ({ page }) => {
      const state = await openEditableDeck(page);
      const word = await pointOnWord(page, 'p', 'Body');
      await page.mouse.dblclick(word.x, word.y);
      await expect(stageFrame(page).locator('p')).toHaveAttribute('contenteditable', 'true');
      await page.getByTestId('format-size').click();
      await page.getByTestId('format-size-option-40').click();
      await page.getByTestId('format-size').click();
      await page.getByTestId('format-size-input').click(); // focus on the page; the box is held

      await page.getByTestId(target).click();
      await waitForPatches(state, 1);
      expect(state.patches[0].index).toBe(0);
      expect(state.patches[0].html).toContain('font-size: 40px;');
      await expect(position(page)).toHaveText('1 / 3'); // that click only closed the menu and the box
      await expect(page.getByTestId('format-size-menu')).toHaveCount(0);

      await page.getByTestId(target).click();
      await expect(position(page)).not.toHaveText('1 / 3');
    });
  }

  test('Enter adds a bullet and Backspace removes an empty one', async ({ page }) => {
    const state = await openEditableDeck(page);
    const ul = stageFrame(page).locator('ul');

    // C27: a blank bullet is dropped on save, so the new bullet gets text.
    await stageFrame(page).locator('li', { hasText: 'Three' }).click();
    await expect(ul).toHaveAttribute('contenteditable', 'true');
    await page.keyboard.press('End');
    await page.keyboard.press('Enter');
    await page.keyboard.type('Four');
    await expect(ul.locator('li')).toHaveText(['One', 'Two', 'Three', 'Four']);
    await clickAwayOnPage(page);

    await waitForPatches(state, 1);
    expect(liCount(state.patches[0].html)).toBe(4);
    expect(state.patches[0].html).toContain('<ul><li>One</li><li>Two</li><li>Three</li><li>Four</li></ul>');
    await expect(page.frameLocator('[data-testid="ribbon-thumb-0"] iframe').locator('li')).toHaveCount(4);

    // Empty that bullet, then Backspace it away.
    await stageFrame(page).locator('li', { hasText: 'Four' }).click();
    await expect(ul).toHaveAttribute('contenteditable', 'true');
    await page.keyboard.press('End');
    for (let i = 0; i < 'Four'.length; i++) await page.keyboard.press('Backspace');
    await page.keyboard.press('Backspace');
    await clickAwayOnPage(page);

    await waitForPatches(state, 2);
    expect(liCount(state.patches[1].html)).toBe(3);
    expect(state.patches[1].html).toContain('<ul><li>One</li><li>Two</li><li>Three</li></ul>');
    expect(state.patches[1].html).not.toContain('Four');
  });

  test('two boxes in a row', async ({ page }) => {
    const state = await openEditableDeck(page);
    // Review Focus 1: the frame must never reload under the second box. A reload loses this.
    await stageFrame(page)
      .locator('body')
      .evaluate(() => {
        (window as unknown as { __t4?: number }).__t4 = 1;
      });

    await openBox(page, 'h1');
    await page.keyboard.press('Home');
    await page.keyboard.type('Fresh-');
    // Straight from the h1 into the p: one mousedown commits the h1 and opens the p.
    await openBox(page, 'p');
    await waitForPatches(state, 1);
    expect(state.patches[0].html).toContain('<h1>Fresh-Old <span class="accent">title</span></h1>');
    expect(state.patches[0].html).toContain('<p>Body text here</p>');
    // The first save's refreshed deck has landed (the ribbon shows it) while the p is open.
    await expect(page.frameLocator('[data-testid="ribbon-thumb-0"] iframe').locator('h1')).toHaveText(
      'Fresh-Old title',
    );

    // The p is still the open box, with the caret in it.
    await expect(stageFrame(page).locator('p')).toBeFocused();
    await page.keyboard.press('End');
    await page.keyboard.type('-plus');
    await clickAwayOnPage(page);

    await waitForPatches(state, 2);
    expect(state.patches[1].html).toContain('<h1>Fresh-Old <span class="accent">title</span></h1>');
    expect(state.patches[1].html).toContain('<p>Body text here-plus</p>');
    expect(state.patches.map((p) => p.index)).toEqual([0, 0]);

    // The second save's refreshed deck has landed, and the frame is still the same document.
    await expect(page.frameLocator('[data-testid="ribbon-thumb-0"] iframe').locator('p')).toHaveText(
      'Body text here-plus',
    );
    await expect(page.getByTestId('stage-edit-status')).toHaveText('Saved');
    expect(
      await stageFrame(page)
        .locator('body')
        .evaluate(() => (window as unknown as { __t4?: number }).__t4),
    ).toBe(1);
  });

  test('paging mid-edit saves to the slide it was typed on', async ({ page }) => {
    const state = await openEditableDeck(page);
    await openBox(page, 'p');
    await page.keyboard.press('End');
    await page.keyboard.type('-paged');

    // Review Focus 2: the thumbnail click pages first; the frame's commit arrives after it.
    await page.getByTestId('ribbon-thumb-1').click();
    await expect(position(page)).toHaveText('2 / 3');
    await expect(stageFrame(page).locator('h1')).toHaveText('Second slide');

    await waitForPatches(state, 1);
    expect(state.patches[0].index).toBe(0);
    expect(state.patches[0].html).toBe(SLIDE_0.replace('Body text here', 'Body text here-paged'));

    // Flush, and the slide now shown keeps its own text: its own save carries only its own edit.
    await expect(stageFrame(page).locator('h1[data-tellr-edit]')).toBeAttached();
    await openBox(page, 'p');
    await page.keyboard.press('End');
    await page.keyboard.type('-own');
    await clickAwayOnPage(page);
    await waitForPatches(state, 2);
    expect(state.patches.map((p) => p.index)).toEqual([0, 1]);
    expect(state.patches[1].html).toBe(SLIDE_1.replace('Second body', 'Second body-own'));
  });

  test('wheel over the slide pages one slide per gesture when not editing', async ({ page }) => {
    await openEditableDeck(page);
    const box = await frameBox(page);
    // Over the slide itself: the editable frame takes the wheel, and the bridge forwards it.
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);

    // One gesture: a burst of events.
    await page.mouse.wheel(0, 120);
    await page.mouse.wheel(0, 120);
    await page.mouse.wheel(0, 120);
    await expect(position(page)).toHaveText('2 / 3');
    await page.waitForTimeout(150);
    await expect(position(page)).toHaveText('2 / 3');

    // The next gesture, after the cooldown, over the next slide's editable frame.
    await expect(stageFrame(page).locator('h1')).toHaveText('Second slide');
    await expect(stageFrame(page).locator('h1[data-tellr-edit]')).toBeAttached();
    await page.waitForTimeout(400);
    await page.mouse.wheel(0, 120);
    await expect(position(page)).toHaveText('3 / 3');
  });

  test('typing then clicking Optimize saves the text before the turn starts', async ({ page }) => {
    // T4-E1 / Review Focus 4: the PATCH takes ~300 ms. The turn takes the session lock, so a turn
    // that starts before the PATCH answers makes the PATCH 409 on the real server.
    const state = await openEditableDeck(page, { patchDelayMs: 300 });
    await openBox(page, 'p');
    await page.keyboard.press('End');
    await page.keyboard.type('-optimised');

    // Playwright's default click (0 ms press): the frame's commit arrives AFTER the click.
    await page.getByTestId('stage-optimize-layout').click();

    await expect
      .poll(() => state.events.includes('chat'), { message: 'the Optimize turn should start', timeout: 10_000 })
      .toBe(true);
    expect(state.events.filter((e) => ['patch-start', 'patch-end', 'chat'].includes(e)).slice(0, 3)).toEqual([
      'patch-start',
      'patch-end',
      'chat',
    ]);
    expect(state.patches).toHaveLength(1);
    expect(state.patches[0].index).toBe(0);
    expect(state.patches[0].html).toContain('<p>Body text here-optimised</p>');
  });
});
