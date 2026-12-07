/**
 * Ask Tellr, Task 7: point at part of a slide and ask the AI, end to end in a real browser against
 * the real app (AppLayout → SlideViewer → SlideStage → the edit bridge, and ChatPanel's send path).
 *
 * Sources, later ones overriding earlier ones: task-7-brief.md Step 1 (the e2e cases), the Task 6
 * addendum of PLAN-CORRECTIONS (the bridge's edit-point / edit-pointed), C36, then the supervisor's
 * task-7-rulings.md (Y7, Y8, Y9, Y11, Y14).
 *
 * Harness (as inline-text-edit.spec.ts):
 *   - setupMocks + mockSessionWithSlides + empty contributors: the editing lock is granted, so the
 *     deck is editable. The session detail carries no deck_mode, so the deck is an Agent deck (the
 *     default selection); the Legacy case serves `deck_mode: 'legacy'` and checks the Mode select.
 *   - `GET …/sessions/<id>/slides` serves a 3-slide deck; `PATCH …/api/slides/<n>` stores the html.
 *   - `POST /api/chat/stream` (dev mode streams) records its JSON body and answers one `complete`.
 *   - Every editable case first waits for the frame's annotated document (`h1[data-tellr-edit]`).
 */
import { test, expect, type FrameLocator, type Page } from '@playwright/test';
import { setupMocks } from '../helpers/setup-mocks';
import { mockSessionDetail, mockSessionWithSlides, TEST_SESSION_ID } from '../helpers/session-helpers';
import { apiPath } from '../helpers/api-route';

const SLIDE_0 =
  '<div class="slide"><h1>Old <span class="accent">title</span></h1><p>Body text here</p>' +
  '<ul><li>One</li><li>Two</li><li>Three</li></ul></div>';
const SLIDE_1 = '<div class="slide"><h1>Second slide</h1><p>Second body</p></div>';
const SLIDE_2 = '<div class="slide"><h1>Third slide</h1><p>Third body</p></div>';

interface DeckState {
  slides: Array<{ slide_id: string; html: string }>;
  chats: Array<Record<string, unknown>>;
  /** The deck mode the session detail reports; null leaves the default (Agent) selection. */
  deckMode: 'agent' | 'legacy' | null;
}

function deckBody(state: DeckState) {
  return {
    session_id: TEST_SESSION_ID,
    slide_deck: {
      title: 'Ask Tellr deck',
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

async function mockDeck(page: Page, deckMode: DeckState['deckMode'] = null): Promise<DeckState> {
  const state: DeckState = {
    slides: [SLIDE_0, SLIDE_1, SLIDE_2].map((html, i) => ({ slide_id: `slide-${i}`, html })),
    chats: [],
    deckMode,
  };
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
    state.slides[index] = { ...state.slides[index], html: body.html };
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ index, slide_id: state.slides[index].slide_id, html: body.html }),
    });
  });
  await page.route('http://127.0.0.1:8000/api/chat/stream', async (route) => {
    state.chats.push(route.request().postDataJSON() as Record<string, unknown>);
    await route.fulfill({ status: 200, contentType: 'text/event-stream', body: 'data: {"type":"complete"}\n\n' });
  });
  return state;
}

function stageFrame(page: Page): FrameLocator {
  return page.frameLocator('[data-testid="slide-stage-frame"]');
}

const position = (page: Page) => page.getByTestId('stage-position');
const askButton = (page: Page) => page.getByTestId('ask-tellr-button');
const askInput = (page: Page) => page.getByTestId('ask-tellr-input');
const askChip = (page: Page) => page.getByTestId('ask-tellr-chip');

/** Opens the edit route and waits until the stage frame is the editable document. */
async function openEditable(page: Page) {
  await page.goto(`/sessions/${TEST_SESSION_ID}/edit`);
  await expect(page.getByTestId('slide-viewer')).toBeVisible();
  await expect(position(page)).toHaveText('1 / 3');
  // Harness check: the stage shows this spec's deck, as the editable document.
  await expect(stageFrame(page).locator('h1')).toHaveText('Old title');
  await expect(stageFrame(page).locator('h1[data-tellr-edit]')).toBeAttached();
}

test.describe('Ask Tellr', () => {
  test('click the title, Ask Tellr, type and Enter: the chat request names the title and the bubble shows the chip', async ({ page }) => {
    const state = await mockDeck(page);
    await openEditable(page);

    await stageFrame(page).locator('h1').click();
    await expect(askButton(page)).toBeVisible();
    await expect(askButton(page)).toHaveText('✦ Ask Tellr');
    // The pointed outline is on the title in the frame.
    await expect(stageFrame(page).locator('h1[data-tellr-pointed-on]')).toBeAttached();

    await askButton(page).click();
    await expect(askInput(page)).toBeFocused();
    await expect(askInput(page)).toHaveAttribute('placeholder', 'Ask Tellr about “Old title”…');
    await expect(askChip(page)).toHaveText('Slide 1 · “Old title”');
    await askInput(page).pressSequentially('Make it punchier');
    await askInput(page).press('Enter');

    await expect.poll(() => state.chats.length, { message: 'the Ask Tellr send should POST once' }).toBe(1);
    const body = state.chats[0];
    const elements = body.stage_elements as Array<Record<string, unknown>>;
    expect(elements[0].label).toBe('Title');
    expect(elements[0].name).toBe('Old title');
    expect(elements).toEqual([{ path: '0.0', tag: 'h1', label: 'Title', text: 'Old title', name: 'Old title' }]);
    expect(body).toMatchObject({
      message: 'Make it punchier',
      deck_mode: 'agent',
      stage_slide: { slide_number: 1, slide_id: 'slide-0' },
    });
    expect(body.slide_context ?? null).toBeNull();

    // The user's bubble shows the chip, beside the message.
    const chip = page.getByTestId('message-pointed-chip');
    await expect(chip).toHaveText('Slide 1 · “Old title”');
    await expect(page.getByTestId('chat-panel').getByText('Make it punchier')).toBeVisible();
    // The send closed the input and cleared the set.
    await expect(askInput(page)).toHaveCount(0);
    await expect(askButton(page)).toHaveCount(0);
  });

  test('⌘/Ctrl-click two boxes: both are outlined, no box opens, and the chip reads 2 items', async ({ page }) => {
    await mockDeck(page);
    await openEditable(page);

    await stageFrame(page).locator('p').click({ modifiers: ['ControlOrMeta'] });
    await stageFrame(page).locator('li', { hasText: 'Two' }).click({ modifiers: ['ControlOrMeta'] });
    await expect(stageFrame(page).locator('[data-tellr-pointed-on]')).toHaveCount(2);
    await expect(stageFrame(page).locator('p[data-tellr-pointed-on]')).toHaveCount(1);
    await expect(stageFrame(page).locator('li[data-tellr-pointed-on]')).toHaveText('Two');
    await expect(stageFrame(page).locator('[contenteditable="true"]')).toHaveCount(0);

    await askButton(page).click();
    await expect(askChip(page)).toHaveText('Slide 1 · 2 items');
    await expect(askInput(page)).toHaveAttribute('placeholder', 'Ask Tellr about these 2 items…');
  });

  test('arrow keys typed in the input do not page; after Escape the next arrow does', async ({ page }) => {
    await mockDeck(page);
    await openEditable(page);

    await stageFrame(page).locator('h1').click();
    await askButton(page).click();
    await expect(askInput(page)).toBeFocused();
    await askInput(page).pressSequentially('abc');
    for (const key of ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End', 'PageDown', 'PageUp']) {
      await page.keyboard.press(key);
    }
    await expect(askInput(page)).toBeFocused();
    await expect(askInput(page)).toHaveValue('abc');
    await expect(position(page)).toHaveText('1 / 3');

    // Escape in the input closes it and hands focus to the stage; the next arrow pages. Had any key
    // above paged, this would not land on slide 2.
    await page.keyboard.press('Escape');
    await expect(askInput(page)).toHaveCount(0);
    await expect(page.getByTestId('slide-stage')).toBeFocused();
    await page.keyboard.press('ArrowRight');
    await expect(position(page)).toHaveText('2 / 3');
  });

  test('a read-only session offers no Ask Tellr (the same deck on the edit route does)', async ({ page }) => {
    await mockDeck(page);
    // Control: on the edit route a click on the title offers it.
    await openEditable(page);
    await stageFrame(page).locator('h1').click();
    await expect(askButton(page)).toBeVisible();

    await page.goto(`/sessions/${TEST_SESSION_ID}/view`);
    await expect(page.getByTestId('slide-viewer')).toBeVisible();
    const heading = stageFrame(page).locator('h1');
    await expect(heading).toHaveText('Old title');
    // The read-only document: no bridge annotations of any kind.
    await expect(stageFrame(page).locator('[data-tellr-edit]')).toHaveCount(0);
    await expect(stageFrame(page).locator('[data-tellr-point]')).toHaveCount(0);
    // The read-only frame has pointer-events: none, so click the heading's on-page centre.
    const box = (await heading.boundingBox())!;
    await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
    await expect(askButton(page)).toHaveCount(0);
  });

  test('a Legacy deck offers no Ask Tellr, though its text stays editable (the Agent deck does)', async ({ page }) => {
    const state = await mockDeck(page);
    // Control: the Agent deck offers it.
    await openEditable(page);
    await stageFrame(page).locator('h1').click();
    await expect(askButton(page)).toBeVisible();

    state.deckMode = 'legacy';
    await page.reload();
    await expect(page.getByTestId('deck-mode-select')).toHaveValue('legacy');
    await expect(page.getByTestId('deck-mode-select')).toBeDisabled();
    await expect(stageFrame(page).locator('h1[data-tellr-edit]')).toBeAttached();
    await expect(stageFrame(page).locator('[data-tellr-point]')).toHaveCount(0);

    const h1 = stageFrame(page).locator('h1');
    await h1.click();
    await expect(h1).toHaveAttribute('contenteditable', 'true');
    // Flush: Escape's cancel and end reach the stage (it takes focus back) after the click's point.
    await page.keyboard.press('Escape');
    await expect(page.getByTestId('slide-stage')).toBeFocused();
    await expect(askButton(page)).toHaveCount(0);
  });
});
