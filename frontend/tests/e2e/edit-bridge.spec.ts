/**
 * In-place text editing, Task 2: the edit bridge's contract, driven in a real browser.
 *
 * The bridge is the trusted script buildSlideDocument injects with `includeEditBridge: true`.
 * It runs inside the sandboxed slide frame (sandbox="allow-scripts", opaque origin). It makes
 * one unit at a time contenteditable and reports to the parent through postMessage, using only
 * `tellr:edit-*` types. Each test builds the real document from FIXTURE (annotated by Task 1's
 * annotateEditableUnits), mounts it in a fixed 1280x720 frame over the app page, records every
 * message the frame posts in `window.__msgs`, and drives the frame with real mouse and keyboard
 * input.
 *
 * Unit ids in FIXTURE, in document order: h1 = '0', p = '1', ul = '2' (a list unit).
 *
 * Sources, with later ones overriding earlier ones: the task-2 brief (Bridge behaviour and
 * Step 2), then PLAN-CORRECTIONS C2, C17 and C18, then supervisor rulings T2-A1..A4 and S1/S3.
 * The spec's sections 6.3-6.5 decide anything those leave open. Each test name or comment
 * names the source it pins.
 *
 * Harness rules:
 *   - The parent `message` listener is installed before the frame is appended, or edit-ready
 *     can be missed (C18).
 *   - "No message was posted" is never checked after a sleep. flush() wheels over the frame:
 *     with no box being edited, the bridge forwards the wheel. Messages from one window arrive
 *     in order, so everything posted before the wheel has arrived once its edit-wheel has.
 *   - The viewport is 1600x900 so that two parent inputs sit beside the frame:
 *     #parent-focus-target (before the frame in DOM order, for T2-A2) and #after-frame (after
 *     it, so a Tab the bridge fails to cancel would move focus there).
 *   - Ask Tellr (Task 6): `mountBridge(page, html, { points: true })` also runs pointing.ts's
 *     annotatePointables over the annotated slide (supervisor ruling X15), so pointables carry
 *     data-tellr-point. Every test written before Task 6 mounts without it, unchanged. The
 *     pointing tests are at the end of the file; their header lists their sources.
 *   - Movable boxes (Task 5, ruling L17): `mountBridge` also takes `css` (the deck CSS, passed to
 *     buildSlideDocument) and `layout` (after edit-ready, the page posts tellr:edit-layout
 *     {enabled: true, scale: 1} and settles). Every earlier call mounts without them, unchanged.
 *     The layout-mode tests are in the last describe block; its header lists their sources.
 */
import { readFileSync } from 'node:fs';
import { test, expect, type FrameLocator, type Page } from '@playwright/test';
import { setupMocks } from '../helpers/setup-mocks';

const FIXTURE =
  '<div class="slide"><h1>Old title</h1><p>Body text</p><ul><li>One</li><li>Two</li></ul><div class="chart"><canvas></canvas></div></div>';

/** Units: h1 = '0', p = '1' (b, i and u are inline, so the p is one text unit). */
const MARKS_FIXTURE =
  '<div class="slide"><h1>Marks</h1><p>Plain <b>Strong</b> <i>Lean</i> <u>Under</u></p></div>';

/**
 * Units: h1 = '0', p = '1'. #out-link is a direct child of .slide wrapping a canvas, so it is
 * outside every unit (T2-A4). #in-link sits inside the p unit (C17: every a[href]).
 */
const LINK_FIXTURE =
  '<div class="slide"><h1>Linked</h1><p>See <a id="in-link" href="https://example.com/in">the docs</a> here</p>' +
  '<a id="out-link" href="https://example.com/out"><canvas width="240" height="120"></canvas></a></div>';

/**
 * Units: h1 = '0', p = '1'. The slide's own script cancels mousedown on the h1 (as a drag
 * handler might), so the browser neither focuses the h1 nor places the caret on a click.
 */
const SWALLOW_FIXTURE =
  '<div class="slide"><h1>Old title</h1><p>Body text</p><script>' +
  'document.querySelector("h1").addEventListener("mousedown", function (e) { e.preventDefault(); });' +
  '</script></div>';

const FRAME_ID = 'bridge-under-test';

test.use({ viewport: { width: 1600, height: 900 } });

type Rect = { x: number; y: number; width: number; height: number };
type Marks = { bold: boolean; italic: boolean; underline: boolean };
type Msg = {
  type: string;
  id?: string;
  kind?: string;
  html?: string;
  unitCount?: number;
  rect?: Rect | null;
  marks?: Marks;
  key?: string;
  shiftKey?: boolean;
  deltaY?: number;
  pointId?: string | null;
  additive?: boolean;
  [field: string]: unknown;
};

// ── harness ──────────────────────────────────────────────────────────────────

/**
 * Builds a slide document and mounts it in a frame over the app page. With `points`, the
 * annotated slide also goes through pointing.ts's annotatePointables (X15). `css`, when given,
 * is the deck CSS (buildSlideDocument's `css`, L17); without it the document is as before.
 */
async function mountFrame(
  page: Page,
  frameId: string,
  slideHtml: string,
  withBridge: boolean,
  left: number,
  points = false,
  css?: string,
): Promise<void> {
  await page.evaluate(
    async ({ frameId, slideHtml, withBridge, left, points, css }) => {
      const sd = await import('/src/services/slideDocument.ts');
      const ie = await import('/src/services/inlineEdit.ts');
      let annotated = ie.annotateEditableUnits(slideHtml).html;
      if (points) {
        const pt = await import('/src/services/pointing.ts');
        annotated = pt.annotatePointables(annotated).html;
      }
      const srcdoc = sd.buildSlideDocument(annotated, {
        ...(withBridge ? { includeEditBridge: true } : {}),
        ...(css !== undefined ? { css } : {}),
        extraHeadStyle: sd.SLIDE_PREVIEW_RESET_STYLE,
      });
      const w = window as unknown as { __msgs?: unknown[] };
      const frame = document.createElement('iframe');
      frame.id = frameId;
      frame.setAttribute('sandbox', 'allow-scripts');
      frame.style.cssText =
        `position:fixed;left:${left}px;top:0;width:1280px;height:720px;border:0;margin:0;` +
        'padding:0;z-index:2147483600;background:#fff;';
      if (withBridge) {
        w.__msgs = [];
        // C18: listen before the frame exists, so edit-ready cannot be missed.
        window.addEventListener('message', (e) => {
          if (e.source === frame.contentWindow) w.__msgs!.push(e.data);
        });
        const before = document.createElement('input');
        before.id = 'parent-focus-target';
        before.style.cssText =
          'position:fixed;left:1320px;top:20px;width:200px;height:32px;z-index:2147483647;';
        document.body.appendChild(before);
      }
      frame.srcdoc = srcdoc;
      document.body.appendChild(frame);
      if (withBridge) {
        const after = document.createElement('input');
        after.id = 'after-frame';
        after.style.cssText =
          'position:fixed;left:1320px;top:80px;width:200px;height:32px;z-index:2147483647;';
        document.body.appendChild(after);
      }
    },
    { frameId, slideHtml, withBridge, left, points, css },
  );
}

/** Layout mode on and off, as the stage posts them (Task 5, L2). */
const LAYOUT_ON = { type: 'tellr:edit-layout', enabled: true, scale: 1 };
const LAYOUT_OFF = { type: 'tellr:edit-layout', enabled: false, scale: 1 };

/**
 * Mounts the bridge frame and waits for the bridge to report ready. `points: true` annotates
 * pointables too (Task 6); without it the mount is exactly as before. `css` is the deck CSS and
 * `layout: true` switches layout mode on from the page once the bridge is ready (Task 5, L17).
 */
async function mountBridge(
  page: Page,
  slideHtml: string = FIXTURE,
  opts: { points?: boolean; css?: string; layout?: boolean } = {},
): Promise<FrameLocator> {
  await setupMocks(page);
  await page.goto('/');
  await mountFrame(page, FRAME_ID, slideHtml, true, 0, opts.points ?? false, opts.css);
  const frame = page.frameLocator(`#${FRAME_ID}`);
  // Harness check first: the frame rendered the annotated slide. A failure after this line is
  // about the bridge, not the harness.
  await expect(frame.locator('[data-tellr-edit]').first()).toBeAttached();
  if (opts.points) await expect(frame.locator('[data-tellr-point]').first()).toBeAttached();
  await waitForMsg(page, 'tellr:edit-ready', isType('ready'));
  if (opts.layout) await postFromParentAndSettle(page, frame, [LAYOUT_ON]);
  return frame;
}

async function msgs(page: Page): Promise<Msg[]> {
  return page.evaluate(() => (window as unknown as { __msgs: Msg[] }).__msgs.slice());
}

function isType(type: string, id?: string): (m: Msg) => boolean {
  return (m) => m.type === `tellr:edit-${type}` && (id === undefined || m.id === id);
}

/** Waits for a message at index >= from that matches pred. Returns it and its index. */
async function waitForMsg(
  page: Page,
  what: string,
  pred: (m: Msg) => boolean,
  from = 0,
): Promise<{ msg: Msg; index: number }> {
  let hit: { msg: Msg; index: number } | undefined;
  await expect
    .poll(
      async () => {
        const all = await msgs(page);
        const index = all.findIndex((m, i) => i >= from && pred(m));
        hit = index >= 0 ? { msg: all[index], index } : undefined;
        return hit !== undefined;
      },
      { message: `the bridge should post ${what}` },
    )
    .toBe(true);
  return hit!;
}

/** start / commit / cancel / end, as "kind:id", in the order they were posted. */
function lifecycle(all: Msg[]): string[] {
  const kinds = ['start', 'commit', 'cancel', 'end'];
  return all
    .filter((m) => kinds.some((k) => m.type === `tellr:edit-${k}`))
    .map((m) => `${m.type.slice('tellr:edit-'.length)}:${m.id}`);
}

/**
 * With no box being edited, wheels over the frame and waits for the forwarded edit-wheel.
 * Every message posted before it has then arrived. Returns the wheel message's index.
 */
async function flush(page: Page): Promise<number> {
  const from = (await msgs(page)).length;
  await page.mouse.move(1100, 650);
  await page.mouse.wheel(0, 40);
  return (await waitForMsg(page, 'edit-wheel (flush)', isType('wheel'), from)).index;
}

async function innerHtml(frame: FrameLocator, selector: string): Promise<string> {
  return frame.locator(selector).first().evaluate((el) => el.innerHTML);
}

/** Every element in the frame that carries a contenteditable attribute, as "tag=value". */
async function editables(frame: FrameLocator): Promise<string[]> {
  return frame
    .locator('body')
    .evaluate(() =>
      Array.from(document.querySelectorAll('[contenteditable]')).map(
        (el) => `${el.localName}=${el.getAttribute('contenteditable')}`,
      ),
    );
}

async function selectContents(frame: FrameLocator, selector: string): Promise<void> {
  await frame
    .locator(selector)
    .first()
    .evaluate((el) => {
      const range = document.createRange();
      range.selectNodeContents(el);
      const sel = getSelection()!;
      sel.removeAllRanges();
      sel.addRange(range);
    });
}

/** Clicks the slide background, below and right of every unit. */
async function clickOutsideUnits(frame: FrameLocator): Promise<void> {
  await frame.locator('.slide').click({ position: { x: 1200, y: 690 } });
}

/** Posts a message to the frame from the parent page (e.source === window.parent). */
async function postFromParent(page: Page, data: unknown): Promise<void> {
  await page.evaluate(
    ({ id, data }) =>
      (document.getElementById(id) as HTMLIFrameElement).contentWindow!.postMessage(data, '*'),
    { id: FRAME_ID, data },
  );
}

/** Where to click to put the caret before the first character of the element's text. */
async function startOfText(frame: FrameLocator, selector: string): Promise<{ x: number; y: number }> {
  return frame
    .locator(selector)
    .first()
    .evaluate((el) => {
      const text = el.firstChild!;
      const range = document.createRange();
      range.setStart(text, 0);
      range.setEnd(text, 1);
      const glyph = range.getBoundingClientRect();
      const box = el.getBoundingClientRect();
      return { x: glyph.left - box.left + 1, y: glyph.top - box.top + glyph.height / 2 };
    });
}

/** Dispatches a synthetic paste on the element (C18). Returns dispatchEvent's result. */
async function dispatchPaste(
  frame: FrameLocator,
  selector: string,
  data: { html: string; text: string },
): Promise<boolean> {
  return frame
    .locator(selector)
    .first()
    .evaluate((el, d) => {
      const dt = new DataTransfer();
      dt.setData('text/html', d.html);
      dt.setData('text/plain', d.text);
      return el.dispatchEvent(
        new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true }),
      );
    }, data);
}

/**
 * Records [type, key, defaultPrevented] for each event of the given types, from a window
 * bubble-phase listener. It is added after the bridge's listeners, so it runs last and sees the
 * final defaultPrevented.
 */
async function recordDefaultPrevented(frame: FrameLocator, types: string[]): Promise<void> {
  await frame.locator('body').evaluate((_body, eventTypes) => {
    const w = window as unknown as { __prevented: Array<[string, string, boolean]> };
    w.__prevented = [];
    for (const type of eventTypes) {
      window.addEventListener(type, (e) =>
        w.__prevented.push([type, (e as KeyboardEvent).key ?? '', e.defaultPrevented]),
      );
    }
  }, types);
}

async function prevented(frame: FrameLocator): Promise<Array<[string, string, boolean]>> {
  return frame
    .locator('body')
    .evaluate(
      () => (window as unknown as { __prevented: Array<[string, string, boolean]> }).__prevented,
    );
}

// ── tests ────────────────────────────────────────────────────────────────────

test.describe('edit bridge contract', () => {
  test('ready reports the unit count', async ({ page }) => {
    const frame = await mountBridge(page);
    await expect(frame.locator('[data-tellr-edit]')).toHaveCount(3);
    await flush(page);
    const all = await msgs(page);
    expect(all[0]).toEqual({ type: 'tellr:edit-ready', unitCount: 3 });
    expect(all.filter(isType('ready'))).toHaveLength(1);
    expect(await editables(frame)).toEqual([]); // nothing is editable before a click
  });

  test('click → start, type, click outside → commit then end', async ({ page }) => {
    const frame = await mountBridge(page);
    await frame.locator('h1').click();
    const { msg: start } = await waitForMsg(page, 'edit-start for the h1', isType('start', '0'));
    expect(start).toEqual({ type: 'tellr:edit-start', id: '0', kind: 'text' });
    expect(await editables(frame)).toEqual(['h1=true']);
    await expect(frame.locator('h1')).toBeFocused();

    await page.keyboard.type('XYZ');
    await expect.poll(() => innerHtml(frame, 'h1')).toContain('XYZ');

    await recordDefaultPrevented(frame, ['mousedown']);
    await clickOutsideUnits(frame);
    const { msg: end } = await waitForMsg(page, 'edit-end for the h1', isType('end', '0'));
    expect(end).toEqual({ type: 'tellr:edit-end', id: '0' });

    const all = await msgs(page);
    expect(lifecycle(all)).toEqual(['start:0', 'commit:0', 'end:0']);
    const commit = all.find(isType('commit', '0'))!;
    expect(commit.html).toContain('XYZ');
    expect(commit.html).toBe(await innerHtml(frame, 'h1')); // the unit's real innerHTML
    expect(await editables(frame)).toEqual([]);
    // brief: a mousedown outside every unit is default-prevented
    expect(await prevented(frame)).toEqual([['mousedown', '', true]]);
  });

  test('no change → end without commit', async ({ page }) => {
    const frame = await mountBridge(page);
    await frame.locator('p').click();
    const { msg: start } = await waitForMsg(page, 'edit-start for the p', isType('start', '1'));
    expect(start).toEqual({ type: 'tellr:edit-start', id: '1', kind: 'text' });
    await clickOutsideUnits(frame);
    await waitForMsg(page, 'edit-end for the p', isType('end', '1'));
    await flush(page);
    expect(lifecycle(await msgs(page))).toEqual(['start:1', 'end:1']);
    expect(await innerHtml(frame, 'p')).toBe('Body text');
    expect(await editables(frame)).toEqual([]);
  });

  test('Escape reverts and reports cancel', async ({ page }) => {
    const frame = await mountBridge(page);
    await frame.locator('h1').click();
    await waitForMsg(page, 'edit-start for the h1', isType('start', '0'));
    await page.keyboard.type('XYZ');
    await expect.poll(() => innerHtml(frame, 'h1')).toContain('XYZ');

    await page.keyboard.press('Escape');
    await waitForMsg(page, 'edit-end for the h1', isType('end', '0'));
    expect(await innerHtml(frame, 'h1')).toBe('Old title');
    expect(await editables(frame)).toEqual([]);
    await expect(frame.locator('h1')).not.toBeFocused();

    // Spec 6.3.4: focus is back on the slide, so the next arrow key is forwarded again.
    const from = (await msgs(page)).length;
    await page.keyboard.press('ArrowRight');
    await waitForMsg(page, 'edit-key ArrowRight', (m) => isType('key')(m) && m.key === 'ArrowRight', from);

    const all = await msgs(page);
    // S3: the blur after Escape posts no second end, and nothing is committed.
    expect(lifecycle(all)).toEqual(['start:0', 'cancel:0', 'end:0']);
    expect(all.find(isType('cancel'))).toEqual({ type: 'tellr:edit-cancel', id: '0' });
  });

  test('Enter in a heading inserts <br>, not a block', async ({ page }) => {
    const frame = await mountBridge(page);
    await frame.locator('h1').click();
    await waitForMsg(page, 'edit-start for the h1', isType('start', '0'));
    await page.keyboard.press('End');
    await page.keyboard.type('A');
    await page.keyboard.press('Enter');
    await page.keyboard.type('B');
    await expect.poll(() => innerHtml(frame, 'h1')).toContain('B');
    expect(await innerHtml(frame, 'h1')).toMatch(/^Old titleA<br>B(<br>)?$/);
    await expect(frame.locator('h1')).toHaveCount(1);

    // Shift+Enter in a text unit is a line break too.
    await page.keyboard.press('Shift+Enter');
    await page.keyboard.type('C');
    await expect.poll(() => innerHtml(frame, 'h1')).toContain('C');
    const finalHtml = await innerHtml(frame, 'h1');
    expect(finalHtml).toMatch(/^Old titleA<br>B<br>C(<br>)?$/);

    await clickOutsideUnits(frame);
    await waitForMsg(page, 'edit-end for the h1', isType('end', '0'));
    const commit = (await msgs(page)).find(isType('commit', '0'))!;
    expect(commit.html).toBe(finalHtml);
    expect(commit.html).not.toMatch(/<(div|p|h1)\b/);
  });

  test('Enter in a list adds an li', async ({ page }) => {
    const frame = await mountBridge(page);
    await frame.locator('li', { hasText: 'Two' }).click();
    const { msg: start } = await waitForMsg(page, 'edit-start for the list', isType('start', '2'));
    expect(start).toEqual({ type: 'tellr:edit-start', id: '2', kind: 'list' });
    expect(await editables(frame)).toEqual(['ul=true']);

    await page.keyboard.press('End');
    await page.keyboard.press('Enter');
    await page.keyboard.type('Three');
    await expect(frame.locator('li')).toHaveText(['One', 'Two', 'Three']);

    await clickOutsideUnits(frame);
    await waitForMsg(page, 'edit-end for the list', isType('end', '2'));
    const commit = (await msgs(page)).find(isType('commit', '2'))!;
    expect((commit.html ?? '').match(/<li\b/g)).toHaveLength(3);
    expect(commit.html).toContain('<li>Three</li>');
  });

  test('Shift+Enter in a list breaks the line inside the bullet', async ({ page }) => {
    const frame = await mountBridge(page);
    await frame.locator('li', { hasText: 'One' }).click();
    await waitForMsg(page, 'edit-start for the list', isType('start', '2'));
    await page.keyboard.press('End');
    await page.keyboard.press('Shift+Enter');
    await page.keyboard.type('x');
    await expect.poll(() => innerHtml(frame, 'li')).toContain('x');
    await expect(frame.locator('li')).toHaveCount(2);
    expect(await innerHtml(frame, 'li')).toMatch(/^One<br>x(<br>)?$/);
  });

  test('ControlOrMeta+b bolds the selection', async ({ page }) => {
    const frame = await mountBridge(page);
    await frame.locator('p').click();
    const { index: startAt } = await waitForMsg(page, 'edit-start for the p', isType('start', '1'));
    await selectContents(frame, 'p');
    await page.keyboard.press('ControlOrMeta+b');
    // One toggle exactly: the browser's own Mod+B must not run as well.
    await expect.poll(() => innerHtml(frame, 'p')).toBe('<b>Body text</b>');

    await clickOutsideUnits(frame);
    const { index: endAt } = await waitForMsg(page, 'edit-end for the p', isType('end', '1'));
    const all = await msgs(page);
    expect(all.find(isType('commit', '1'))!.html).toBe('<b>Body text</b>');
    // No key is forwarded while editing.
    expect(all.slice(startAt, endAt).filter(isType('key'))).toEqual([]);
  });

  test('ControlOrMeta+i and ControlOrMeta+u italicise and underline the selection', async ({ page }) => {
    const frame = await mountBridge(page);
    await frame.locator('p').click();
    await waitForMsg(page, 'edit-start for the p', isType('start', '1'));
    await selectContents(frame, 'p');
    await page.keyboard.press('ControlOrMeta+i');
    await expect.poll(() => innerHtml(frame, 'p')).toBe('<i>Body text</i>');
    await page.keyboard.press('ControlOrMeta+u');
    await expect.poll(() => innerHtml(frame, 'p')).toBe('<i><u>Body text</u></i>');

    await clickOutsideUnits(frame);
    await waitForMsg(page, 'edit-end for the p', isType('end', '1'));
    expect((await msgs(page)).find(isType('commit', '1'))!.html).toBe('<i><u>Body text</u></i>');
  });

  test('a tellr:edit-format bold message from the parent bolds the selection', async ({ page }) => {
    const frame = await mountBridge(page);
    await frame.locator('p').click();
    await waitForMsg(page, 'edit-start for the p', isType('start', '1'));
    await selectContents(frame, 'p');

    let from = (await msgs(page)).length;
    await postFromParent(page, { type: 'tellr:edit-format', command: 'bold' });
    await expect.poll(() => innerHtml(frame, 'p')).toBe('<b>Body text</b>');
    // Brief: after the command the bridge posts edit-selection, so the bar's B shows active.
    const { msg: afterBold } = await waitForMsg(
      page,
      'edit-selection with bold after the format',
      (m) => isType('selection', '1')(m) && m.marks?.bold === true,
      from,
    );
    expect(afterBold.rect).not.toBeNull(); // the selection still spans the text

    // The italic and underline commands map to their own marks.
    from = (await msgs(page)).length;
    await postFromParent(page, { type: 'tellr:edit-format', command: 'italic' });
    await expect.poll(() => innerHtml(frame, 'p')).toBe('<b><i>Body text</i></b>');
    await waitForMsg(
      page,
      'edit-selection with bold and italic',
      (m) =>
        isType('selection', '1')(m) &&
        m.marks?.bold === true &&
        m.marks?.italic === true &&
        m.marks?.underline === false,
      from,
    );
    from = (await msgs(page)).length;
    await postFromParent(page, { type: 'tellr:edit-format', command: 'underline' });
    await expect.poll(() => innerHtml(frame, 'p')).toBe('<b><i><u>Body text</u></i></b>');
    await waitForMsg(
      page,
      'edit-selection with all three marks',
      (m) =>
        isType('selection', '1')(m) &&
        m.marks?.bold === true &&
        m.marks?.italic === true &&
        m.marks?.underline === true,
      from,
    );

    await clickOutsideUnits(frame);
    await waitForMsg(page, 'edit-end for the p', isType('end', '1'));
    expect((await msgs(page)).find(isType('commit', '1'))!.html).toBe(
      '<b><i><u>Body text</u></i></b>',
    );
  });

  test('a format message reports the new marks even when the selection does not move', async ({ page }) => {
    // Brief: after a tellr:edit-format command the bridge posts edit-selection. With only a
    // caret, bold changes the typing style and no selectionchange fires, so this post is the
    // only way the parent learns the new marks.
    const frame = await mountBridge(page);
    await frame.locator('p').click();
    await waitForMsg(page, 'edit-start for the p', isType('start', '1'));
    await frame.locator('p').evaluate((p) => getSelection()!.collapse(p.firstChild, 4));

    const from = (await msgs(page)).length;
    await postFromParent(page, { type: 'tellr:edit-format', command: 'bold' });
    const { msg } = await waitForMsg(
      page,
      'edit-selection with bold after the format',
      (m) => isType('selection', '1')(m) && m.marks?.bold === true,
      from,
    );
    expect(msg).toMatchObject({ rect: null, marks: { bold: true, italic: false, underline: false } });
    // The command really ran: the next character typed is bold.
    await page.keyboard.type('Z');
    await expect.poll(() => innerHtml(frame, 'p')).toBe('Body<b>Z</b> text');
  });

  test('a tellr:edit-format message that is not from the parent is ignored', async ({ page }) => {
    // T2-A3: slide scripts run in the same frame; only window.parent may drive the editor.
    const frame = await mountBridge(page);
    await frame.locator('p').click();
    await waitForMsg(page, 'edit-start for the p', isType('start', '1'));
    await selectContents(frame, 'p');

    // Posted from inside the frame, so e.source is the frame's own window. This listener is
    // added after the bridge's, so once it has seen the message the bridge has handled it.
    await frame.locator('body').evaluate(
      () =>
        new Promise<void>((resolve) => {
          window.addEventListener('message', function seen(e) {
            if ((e.data as { type?: string } | null)?.type !== 'tellr:edit-format') return;
            window.removeEventListener('message', seen);
            resolve();
          });
          window.postMessage({ type: 'tellr:edit-format', command: 'bold' }, '*');
        }),
    );
    expect(await innerHtml(frame, 'p')).toBe('Body text');
    expect(await frame.locator('p').evaluate(() => getSelection()!.toString())).toBe('Body text');

    // Control: the same message from the parent is obeyed (one toggle, so the in-frame one was
    // never applied, not even late).
    await postFromParent(page, { type: 'tellr:edit-format', command: 'bold' });
    await expect.poll(() => innerHtml(frame, 'p')).toBe('<b>Body text</b>');
  });

  test('a tellr:edit-format message with no box being edited does nothing', async ({ page }) => {
    // S1: with no active unit, a format message is a no-op and posts nothing.
    const frame = await mountBridge(page);
    await selectContents(frame, 'h1');
    const from = (await msgs(page)).length;
    await postFromParent(page, { type: 'tellr:edit-format', command: 'bold' });
    await postFromParent(page, { type: 'tellr:edit-format', command: 'addBullet' });
    const flushedAt = await flush(page);
    expect((await msgs(page)).slice(from, flushedAt)).toEqual([]);
    expect(await innerHtml(frame, 'h1')).toBe('Old title');
    await expect(frame.locator('li')).toHaveText(['One', 'Two']);
    expect(await editables(frame)).toEqual([]);
  });

  test('addBullet in a list inserts an empty bullet after the current one', async ({ page }) => {
    // Spec 6.4 + brief: caret to the end of the current li, then insertParagraph.
    const frame = await mountBridge(page);
    await frame.locator('li', { hasText: 'One' }).click();
    await waitForMsg(page, 'edit-start for the list', isType('start', '2'));
    // Caret at the START of "One": the new bullet must still come after it, not split it.
    await frame
      .locator('li')
      .first()
      .evaluate((li) => getSelection()!.collapse(li.firstChild, 0));

    const from = (await msgs(page)).length;
    await postFromParent(page, { type: 'tellr:edit-format', command: 'addBullet' });
    await expect(frame.locator('li')).toHaveText(['One', '', 'Two']);
    await waitForMsg(page, 'edit-selection after addBullet', isType('selection', '2'), from);

    // The caret is in the new bullet.
    await page.keyboard.type('New');
    await expect(frame.locator('li')).toHaveText(['One', 'New', 'Two']);

    await clickOutsideUnits(frame);
    await waitForMsg(page, 'edit-end for the list', isType('end', '2'));
    const commit = (await msgs(page)).find(isType('commit', '2'))!;
    expect((commit.html ?? '').match(/<li\b/g)).toHaveLength(3);
    expect(commit.html).toContain('New');
  });

  test('addBullet in a text box does nothing', async ({ page }) => {
    const frame = await mountBridge(page);
    await frame.locator('p').click();
    await waitForMsg(page, 'edit-start for the p', isType('start', '1'));
    await selectContents(frame, 'p');
    await postFromParent(page, { type: 'tellr:edit-format', command: 'addBullet' });
    // Handled after addBullet: messages from one window arrive in order.
    await postFromParent(page, { type: 'tellr:edit-format', command: 'bold' });
    await expect.poll(() => innerHtml(frame, 'p')).toBe('<b>Body text</b>');
    await expect(frame.locator('p')).toHaveCount(1);
    await expect(frame.locator('li')).toHaveCount(2);
  });

  test('paste of text/html inserts plain text', async ({ page }) => {
    // Review Focus 3 / spec 6.5: no span or style from the clipboard reaches the slide.
    const frame = await mountBridge(page);
    await frame.locator('p').click();
    await waitForMsg(page, 'edit-start for the p', isType('start', '1'));
    await selectContents(frame, 'p');
    const notCancelled = await dispatchPaste(frame, 'p', {
      html: '<span style="color:red">Red</span>',
      text: 'Red',
    });
    expect(notCancelled).toBe(false); // the bridge cancels the browser's own paste
    expect(await innerHtml(frame, 'p')).toBe('Red'); // replaces the selection

    await clickOutsideUnits(frame);
    await waitForMsg(page, 'edit-end for the p', isType('end', '1'));
    const commit = (await msgs(page)).find(isType('commit', '1'))!;
    expect(commit.html).toContain('Red');
    expect(commit.html).not.toContain('span');
    expect(commit.html).not.toContain('style');
  });

  test('paste of several lines from Google Docs or Word: line breaks, no spans, fonts or styles', async ({ page }) => {
    const frame = await mountBridge(page);
    await frame.locator('p').click();
    await waitForMsg(page, 'edit-start for the p', isType('start', '1'));
    await selectContents(frame, 'p');
    const notCancelled = await dispatchPaste(frame, 'p', {
      html:
        '<meta charset="utf-8"><b style="font-weight:normal;" id="docs-internal-guid-4f1c">' +
        '<p dir="ltr" style="line-height:1.38;margin-top:0pt;"><span style="font-size:11pt;' +
        'font-family:Arial,sans-serif;color:#ff0000;">Line one</span></p>' +
        '<p class="MsoNormal"><font face="Calibri" color="red">Line two</font></p>' +
        '<div><span style="font-weight:700">Line three</span></div></b>',
      text: 'Line one\r\nLine two\nLine three',
    });
    expect(notCancelled).toBe(false);
    expect(await innerHtml(frame, 'p')).toMatch(/^Line one<br>Line two<br>Line three(<br>)?$/);

    await clickOutsideUnits(frame);
    await waitForMsg(page, 'edit-end for the p', isType('end', '1'));
    const commit = (await msgs(page)).find(isType('commit', '1'))!;
    expect(commit.html).toMatch(/^Line one<br>Line two<br>Line three(<br>)?$/);
    expect(commit.html).not.toMatch(/<(span|font|meta|b|p|div)\b|style=|\r/);
  });

  test('paste into a list makes one bullet per line', async ({ page }) => {
    const frame = await mountBridge(page);
    await frame.locator('li', { hasText: 'Two' }).click();
    await waitForMsg(page, 'edit-start for the list', isType('start', '2'));
    await page.keyboard.press('End');
    const notCancelled = await dispatchPaste(frame, 'li:nth-child(2)', {
      html: '<ul><li style="color:red">Three</li><li><span>Four</span></li></ul>',
      text: 'Three\nFour',
    });
    expect(notCancelled).toBe(false);
    await expect(frame.locator('li')).toHaveText(['One', 'TwoThree', 'Four']);
    const listHtml = await innerHtml(frame, 'ul');
    expect(listHtml).not.toMatch(/<(br|span|ul)\b|style=/);
  });

  test('drop and dragover into the box being edited are cancelled', async ({ page }) => {
    const frame = await mountBridge(page);
    await frame.locator('p').click();
    await waitForMsg(page, 'edit-start for the p', isType('start', '1'));
    const result = await frame.locator('p').evaluate((el) => {
      const dt = new DataTransfer();
      dt.setData('text/html', '<span style="color:red">Dropped</span>');
      dt.setData('text/plain', 'Dropped');
      const init = { dataTransfer: dt, bubbles: true, cancelable: true };
      return {
        dragover: el.dispatchEvent(new DragEvent('dragover', init)),
        drop: el.dispatchEvent(new DragEvent('drop', init)),
      };
    });
    expect(result).toEqual({ dragover: false, drop: false });
    expect(await innerHtml(frame, 'p')).toBe('Body text');
  });

  test('keys and wheel are forwarded only when not editing', async ({ page }) => {
    const frame = await mountBridge(page);
    await frame.locator('h1').click();
    const { index: startAt } = await waitForMsg(page, 'edit-start for the h1', isType('start', '0'));

    // Spec 6.3.3: while editing, Home/End/arrows move the caret; they are not forwarded.
    await page.keyboard.press('Home');
    await page.keyboard.type('Z');
    await page.keyboard.press('End');
    await page.keyboard.press('ArrowLeft');
    await page.keyboard.type('Q');
    await expect.poll(() => innerHtml(frame, 'h1')).toBe('ZOld titlQe');
    await page.keyboard.press('PageDown');
    await page.keyboard.press('ArrowDown');
    await page.mouse.move(1100, 650);
    await page.mouse.wheel(0, 120);
    await page.keyboard.press('Escape');
    const { index: endAt } = await waitForMsg(page, 'edit-end for the h1', isType('end', '0'));
    const during = (await msgs(page)).slice(startAt, endAt);
    expect(during.filter((m) => isType('key')(m) || isType('wheel')(m))).toEqual([]);

    // Not editing: every key is forwarded with its modifiers, and navigation keys are
    // default-prevented so the frame never scrolls itself.
    await recordDefaultPrevented(frame, ['keydown']);
    for (const key of ['ArrowDown', 'ArrowUp', 'ArrowLeft', 'ArrowRight', 'PageDown', 'PageUp', 'Home', 'End']) {
      const from = (await msgs(page)).length;
      await page.keyboard.press(key);
      const { msg } = await waitForMsg(page, `edit-key ${key}`, (m) => isType('key')(m) && m.key === key, from);
      expect(msg).toMatchObject({
        type: 'tellr:edit-key',
        key,
        shiftKey: false,
        ctrlKey: false,
        metaKey: false,
        altKey: false,
      });
    }
    expect((await prevented(frame)).map(([, key, wasPrevented]) => [key, wasPrevented])).toEqual(
      ['ArrowDown', 'ArrowUp', 'ArrowLeft', 'ArrowRight', 'PageDown', 'PageUp', 'Home', 'End'].map(
        (key) => [key, true],
      ),
    );

    let from = (await msgs(page)).length;
    await page.keyboard.press('Shift+ArrowDown');
    const { msg: shifted } = await waitForMsg(
      page,
      'edit-key Shift+ArrowDown',
      (m) => isType('key')(m) && m.key === 'ArrowDown',
      from,
    );
    expect(shifted).toMatchObject({ key: 'ArrowDown', shiftKey: true, ctrlKey: false, metaKey: false, altKey: false });

    from = (await msgs(page)).length;
    await page.keyboard.press('f');
    await waitForMsg(page, 'edit-key f', (m) => isType('key')(m) && m.key === 'f', from);

    from = (await msgs(page)).length;
    await page.mouse.wheel(0, 120);
    const { msg: down } = await waitForMsg(page, 'edit-wheel down', isType('wheel'), from);
    expect(down.deltaY).toBeGreaterThan(0);
    from = (await msgs(page)).length;
    await page.mouse.wheel(0, -120);
    const { msg: up } = await waitForMsg(page, 'edit-wheel up', isType('wheel'), from);
    expect(up.deltaY).toBeLessThan(0);

    // Escape put the text back; nothing was committed.
    expect(await innerHtml(frame, 'h1')).toBe('Old title');
    expect(lifecycle(await msgs(page))).toEqual(['start:0', 'cancel:0', 'end:0']);
  });

  test('selection reports a rect and marks', async ({ page }) => {
    const frame = await mountBridge(page, MARKS_FIXTURE);
    expect((await msgs(page))[0]).toEqual({ type: 'tellr:edit-ready', unitCount: 2 });
    await frame.locator('p').click();
    await waitForMsg(page, 'edit-start for the p', isType('start', '1'));

    const cases: Array<[string, Marks]> = [
      ['p b', { bold: true, italic: false, underline: false }],
      ['p i', { bold: false, italic: true, underline: false }],
      ['p u', { bold: false, italic: false, underline: true }],
    ];
    for (const [selector, marks] of cases) {
      const expected = await frame.locator(selector).evaluate((el) => {
        const range = document.createRange();
        range.selectNodeContents(el);
        const r = range.getBoundingClientRect();
        return { x: r.x, y: r.y, width: r.width, height: r.height };
      });
      const from = (await msgs(page)).length;
      await selectContents(frame, selector);
      const { msg } = await waitForMsg(
        page,
        `edit-selection with the rect of "${selector}"`,
        (m) =>
          isType('selection', '1')(m) &&
          m.rect != null &&
          Math.abs(m.rect.x - expected.x) < 0.5 &&
          Math.abs(m.rect.y - expected.y) < 0.5 &&
          Math.abs(m.rect.width - expected.width) < 0.5 &&
          Math.abs(m.rect.height - expected.height) < 0.5,
        from,
      );
      expect(expected.width).toBeGreaterThan(0);
      expect(msg.marks).toEqual(marks);
    }

    // A collapsed selection (a caret) reports no rect, and the marks at the caret.
    const from = (await msgs(page)).length;
    await frame.locator('p').evaluate((p) => getSelection()!.collapse(p.firstChild, 2));
    const { msg: caret } = await waitForMsg(
      page,
      'edit-selection with rect null',
      (m) => isType('selection', '1')(m) && m.rect === null,
      from,
    );
    expect(caret.marks).toEqual({ bold: false, italic: false, underline: false });

    // Not editing: a selection change is not reported.
    await page.keyboard.press('Escape');
    const { index: endAt } = await waitForMsg(page, 'edit-end for the p', isType('end', '1'));
    await selectContents(frame, 'h1');
    const flushedAt = await flush(page);
    expect((await msgs(page)).slice(endAt, flushedAt).filter(isType('selection'))).toEqual([]);
  });

  test('Tab commits and ends', async ({ page }) => {
    const frame = await mountBridge(page);
    await frame.locator('h1').click();
    await waitForMsg(page, 'edit-start for the h1', isType('start', '0'));
    await page.keyboard.type('XYZ');
    await expect.poll(() => innerHtml(frame, 'h1')).toContain('XYZ');

    await page.keyboard.press('Tab');
    await waitForMsg(page, 'edit-end for the h1', isType('end', '0'));
    expect(await editables(frame)).toEqual([]);
    // Tab was cancelled: focus stayed in the slide rather than moving to the next control.
    await expect(page.locator('#after-frame')).not.toBeFocused();
    expect(await page.evaluate(() => document.activeElement?.id)).toBe(FRAME_ID);

    const from = (await msgs(page)).length;
    await page.keyboard.press('ArrowDown');
    await waitForMsg(page, 'edit-key ArrowDown', (m) => isType('key')(m) && m.key === 'ArrowDown', from);

    const all = await msgs(page);
    // S3: the blur that follows Tab's exit posts no second commit or end.
    expect(lifecycle(all)).toEqual(['start:0', 'commit:0', 'end:0']);
    const commit = all.find(isType('commit', '0'))!;
    expect(commit.html).toContain('XYZ');
    expect(commit.html).not.toContain('\t');
    expect(all.filter((m) => isType('key')(m) && m.key === 'Tab')).toEqual([]);
  });

  test('clicking from one box into another commits the first, then starts the second', async ({ page }) => {
    // T2-A1 / Review Focus 1: one mousedown yields commit(A), end(A), start(B).
    const frame = await mountBridge(page);
    await frame.locator('h1').click();
    await waitForMsg(page, 'edit-start for the h1', isType('start', '0'));
    await page.keyboard.type('XYZ');
    await expect.poll(() => innerHtml(frame, 'h1')).toContain('XYZ');

    await frame.locator('p').click();
    const { msg: startP } = await waitForMsg(page, 'edit-start for the p', isType('start', '1'));
    expect(startP).toEqual({ type: 'tellr:edit-start', id: '1', kind: 'text' });
    expect(await editables(frame)).toEqual(['p=true']);
    await expect(frame.locator('p')).toBeFocused();
    expect(lifecycle(await msgs(page))).toEqual(['start:0', 'commit:0', 'end:0', 'start:1']);

    // The p stays in edit: the h1's focusout did not end it.
    await page.keyboard.type('Q');
    await expect.poll(() => innerHtml(frame, 'p')).toContain('Q');
    await clickOutsideUnits(frame);
    await waitForMsg(page, 'edit-end for the p', isType('end', '1'));
    await flush(page);

    const all = await msgs(page);
    expect(lifecycle(all)).toEqual(['start:0', 'commit:0', 'end:0', 'start:1', 'commit:1', 'end:1']);
    const commitH1 = all.find(isType('commit', '0'))!;
    const commitP = all.find(isType('commit', '1'))!;
    expect(commitH1.html).toContain('XYZ');
    expect(commitH1.html).not.toContain('Q');
    expect(commitP.html).toContain('Q');
    expect(commitP.html).not.toContain('XYZ');
  });

  test('focus moving to the parent page commits and ends', async ({ page }) => {
    // T2-A2 / Review Focus 2: paging by thumbnail or arrow blurs the frame; that commits.
    const frame = await mountBridge(page);
    await frame.locator('h1').click();
    await waitForMsg(page, 'edit-start for the h1', isType('start', '0'));
    await page.keyboard.type('XYZ');
    await expect.poll(() => innerHtml(frame, 'h1')).toContain('XYZ');

    await page.locator('#parent-focus-target').click();
    await waitForMsg(page, 'edit-end for the h1', isType('end', '0'));
    await expect(page.locator('#parent-focus-target')).toBeFocused();
    await flush(page);

    const all = await msgs(page);
    expect(lifecycle(all)).toEqual(['start:0', 'commit:0', 'end:0']);
    const commit = all.find(isType('commit', '0'))!;
    expect(commit.html).toContain('XYZ');
    expect(commit.html).toBe(await innerHtml(frame, 'h1'));
    expect(await editables(frame)).toEqual([]);
  });

  test('a slide link never navigates the frame', async ({ page }) => {
    // T2-A4 / C17: the bridge cancels click and auxclick on every a[href].
    let navigations = 0;
    await page.route('https://example.com/**', (route) => {
      navigations++;
      return route.fulfill({ status: 200, contentType: 'text/html', body: '<p id="navigated">away</p>' });
    });
    const frame = await mountBridge(page, LINK_FIXTURE);
    expect((await msgs(page))[0]).toEqual({ type: 'tellr:edit-ready', unitCount: 2 });
    expect(await frame.locator('#out-link').getAttribute('data-tellr-edit')).toBeNull();

    await recordDefaultPrevented(frame, ['click', 'auxclick']);
    await frame.locator('#out-link').click();
    await frame.locator('#out-link').click({ button: 'middle' });
    // A link inside a unit: the click starts editing the p, and does not follow the link.
    await frame.locator('#in-link').click();
    await waitForMsg(page, 'edit-start for the p', isType('start', '1'));
    expect(await prevented(frame)).toEqual([
      ['click', '', true],
      ['auxclick', '', true],
      ['click', '', true],
    ]);

    // Still the slide document, and the bridge still answers.
    await page.keyboard.press('Escape');
    await waitForMsg(page, 'edit-end for the p', isType('end', '1'));
    await frame.locator('h1').click();
    await waitForMsg(page, 'edit-start for the h1', isType('start', '0'));
    expect(await frame.locator('body').evaluate(() => location.href)).toBe('about:srcdoc');
    await expect(frame.locator('#navigated')).toHaveCount(0);
    expect(navigations).toBe(0);
  });

  test('the caret lands at the click point', async ({ page }) => {
    // Spec 6.3.2: the caret goes into the element at the click point.
    const frame = await mountBridge(page);
    await frame.locator('h1').click({ position: await startOfText(frame, 'h1') });
    await waitForMsg(page, 'edit-start for the h1', isType('start', '0'));
    await page.keyboard.type('AB');
    await expect.poll(() => innerHtml(frame, 'h1')).toBe('ABOld title');
  });

  test('the caret lands at the click point even when a slide script cancels the mousedown', async ({ page }) => {
    // Brief: if the caret did not land in the unit after the click, the bridge places it with
    // caretRangeFromPoint. Here the slide's own script cancels the browser's mousedown handling.
    const frame = await mountBridge(page, SWALLOW_FIXTURE);
    // Just inside the left edge of the "t" of "title", so the caret goes before it. That is not
    // where a bare focus() would put it (the start of the box).
    const beforeT = await frame.locator('h1').evaluate((el) => {
      const range = document.createRange();
      range.setStart(el.firstChild!, 4);
      range.setEnd(el.firstChild!, 5);
      const glyph = range.getBoundingClientRect();
      const box = el.getBoundingClientRect();
      return { x: glyph.left - box.left + 1, y: glyph.top - box.top + glyph.height / 2 };
    });
    await frame.locator('h1').click({ position: beforeT });
    await waitForMsg(page, 'edit-start for the h1', isType('start', '0'));
    await expect(frame.locator('h1')).toBeFocused();
    await page.keyboard.type('AB');
    await expect.poll(() => innerHtml(frame, 'h1')).toBe('Old ABtitle');
  });

  test('a selection that reaches outside the box being edited reports no rect', async ({ page }) => {
    // Brief: edit-selection carries the range's rect only when the range is non-collapsed and
    // inside the unit being edited; otherwise rect is null, so no bar shows for it.
    const frame = await mountBridge(page);
    await frame.locator('p').click();
    await waitForMsg(page, 'edit-start for the p', isType('start', '1'));
    const from = (await msgs(page)).length;

    // From the start of the p to inside the last li. This listener is added after the bridge's,
    // so once it has run the bridge has posted its edit-selection for this range.
    const selected = await frame.locator('body').evaluate(
      () =>
        new Promise<string>((resolve) => {
          document.addEventListener('selectionchange', function seen() {
            document.removeEventListener('selectionchange', seen);
            resolve(getSelection()!.toString());
          });
          const p = document.querySelector('p')!;
          const li = document.querySelector('li:last-child')!;
          getSelection()!.setBaseAndExtent(p.firstChild!, 0, li.firstChild!, 3);
        }),
    );
    expect(selected).toContain('Body text'); // non-collapsed, and it leaves the p

    // Messages from one window arrive in order: once the end is in, so is that edit-selection.
    await page.keyboard.press('Escape');
    const { index: endAt } = await waitForMsg(page, 'edit-end for the p', isType('end', '1'), from);
    const selections = (await msgs(page)).slice(from, endAt).filter(isType('selection', '1'));
    expect(selections.length).toBeGreaterThan(0);
    expect(selections[selections.length - 1].rect).toBeNull();
  });

  test('clicking again inside the box being edited keeps one session', async ({ page }) => {
    // Spec 6.3.4: Escape reverts to how the box was when editing began, however often the user
    // clicked inside it since.
    const frame = await mountBridge(page);
    await frame.locator('h1').click();
    await waitForMsg(page, 'edit-start for the h1', isType('start', '0'));
    await page.keyboard.type('XYZ');
    await expect.poll(() => innerHtml(frame, 'h1')).toContain('XYZ');

    await frame.locator('h1').click({ position: await startOfText(frame, 'h1') });
    await page.keyboard.type('Q');
    await expect.poll(() => innerHtml(frame, 'h1')).toBe('QOld titleXYZ');

    await page.keyboard.press('Escape');
    await waitForMsg(page, 'edit-end for the h1', isType('end', '0'));
    expect(await innerHtml(frame, 'h1')).toBe('Old title');
    await flush(page);
    expect(lifecycle(await msgs(page))).toEqual(['start:0', 'cancel:0', 'end:0']);
  });

  test('units show a text cursor and outlines, and the outlines never move the text', async ({ page }) => {
    // Brief EDIT_BRIDGE_STYLE; spec 7: outlines only, no layout change.
    const frame = await mountBridge(page);
    // The same slide without the bridge, as the layout reference.
    await mountFrame(page, 'reference', FIXTURE, false, 1300);
    const reference = page.frameLocator('#reference');
    await expect(reference.locator('[data-tellr-edit]').first()).toBeAttached();

    const boxes = (f: FrameLocator) =>
      f.locator('body').evaluate(() =>
        Array.from(document.querySelectorAll('.slide, .slide *')).map((el) => {
          const r = el.getBoundingClientRect();
          return [el.localName, r.x, r.y, r.width, r.height];
        }),
      );
    const look = (f: FrameLocator, selector: string) =>
      f.locator(selector).evaluate((el) => {
        const cs = getComputedStyle(el);
        return {
          cursor: cs.cursor,
          outlineStyle: cs.outlineStyle,
          outlineWidth: cs.outlineWidth,
          outlineColor: cs.outlineColor,
        };
      });

    await page.mouse.move(1500, 850); // off the frame
    const referenceBoxes = await boxes(reference);
    expect(await boxes(frame)).toEqual(referenceBoxes);
    for (const unit of ['h1', 'p', 'ul']) {
      expect((await look(frame, unit)).cursor).toBe('text');
      expect((await look(frame, unit)).outlineStyle).toBe('none');
    }
    expect((await look(frame, '.chart')).cursor).not.toBe('text'); // not a unit
    expect((await look(reference, 'h1')).cursor).not.toBe('text'); // no bridge, no style

    // Hover: a light outline on the hovered unit only.
    await frame.locator('h1').hover();
    await expect.poll(async () => (await look(frame, 'h1')).outlineStyle).toBe('solid');
    expect(parseFloat((await look(frame, 'h1')).outlineWidth)).toBeGreaterThan(0);
    expect((await look(frame, 'p')).outlineStyle).toBe('none');
    expect(await boxes(frame)).toEqual(referenceBoxes);

    // Editing: the editing outline, with the mouse elsewhere.
    await frame.locator('h1').click();
    await waitForMsg(page, 'edit-start for the h1', isType('start', '0'));
    await page.mouse.move(1500, 850);
    await expect
      .poll(() => look(frame, 'h1'))
      .toEqual({ cursor: 'text', outlineStyle: 'solid', outlineWidth: '2px', outlineColor: 'rgb(37, 99, 235)' });
    expect(await boxes(frame)).toEqual(referenceBoxes);
  });

  test('every message the bridge posts is a tellr:edit-* message that parseBridgeMessage accepts', async ({ page }) => {
    // C2: never tellr:slide-key. The parent's parser and the bridge agree on every shape.
    const frame = await mountBridge(page);
    await frame.locator('h1').click(); // start (text)
    await waitForMsg(page, 'edit-start for the h1', isType('start', '0'));
    await page.keyboard.type('X');
    await selectContents(frame, 'h1'); // selection with a rect
    await waitForMsg(page, 'edit-selection', (m) => isType('selection', '0')(m) && m.rect != null);
    await page.keyboard.press('Escape'); // cancel + end
    await waitForMsg(page, 'edit-end for the h1', isType('end', '0'));
    await page.keyboard.press('ArrowDown'); // key
    await waitForMsg(page, 'edit-key', isType('key'));
    await frame.locator('li', { hasText: 'Two' }).click(); // start (list)
    await waitForMsg(page, 'edit-start for the list', isType('start', '2'));
    await page.keyboard.type('Y');
    await clickOutsideUnits(frame); // commit + end
    await waitForMsg(page, 'edit-end for the list', isType('end', '2'));
    await flush(page); // wheel

    const all = await msgs(page);
    expect([...new Set(all.map((m) => m.type))].sort()).toEqual(
      [
        'tellr:edit-cancel',
        'tellr:edit-commit',
        'tellr:edit-end',
        'tellr:edit-key',
        'tellr:edit-point',
        'tellr:edit-ready',
        'tellr:edit-selection',
        'tellr:edit-start',
        'tellr:edit-wheel',
      ].sort(),
    );
    for (const m of all) expect(m.type.startsWith('tellr:edit-'), JSON.stringify(m)).toBe(true);

    const parsed = await page.evaluate(async (messages) => {
      const protocol = await import('/src/services/editBridgeProtocol.ts');
      return messages.map((m) => protocol.parseBridgeMessage(m));
    }, all);
    parsed.forEach((result, i) => {
      expect(result, JSON.stringify(all[i])).not.toBeNull();
      expect(all[i]).toMatchObject(result as Record<string, unknown>);
    });
  });
});

// ── text colour, font size and the hold ───────────────────────────────────────
//
// The format bar's colour and size menus send tellr:edit-style; the bridge wraps the selection
// in spans carrying only that property (execCommand marks the selection, the bridge swaps each
// own span around each selected run of text). A menu with a text field sends tellr:edit-hold first: focus may then leave
// the frame without closing the box, and the next style applies to the remembered selection.
// tellr:edit-resume gives focus back to the box; tellr:edit-exit closes it with a commit.

/** The last edit-selection for unit id, once one matching pred has arrived from index `from`. */
async function selectionAfter(page: Page, id: string, pred: (m: Msg) => boolean, from = 0): Promise<Msg> {
  return (await waitForMsg(page, `edit-selection for ${id}`, (m) => isType('selection', id)(m) && pred(m), from)).msg;
}

const hasStyle = (prop: string, value: string | number) => (m: Msg) =>
  (m.style as Record<string, unknown> | undefined)?.[prop] === value;

test.describe('edit bridge: text colour, size and the hold', () => {
  test('edit-style colour wraps the selection in one colour span, and the commit carries it', async ({ page }) => {
    const frame = await mountBridge(page);
    await frame.locator('h1').click();
    await waitForMsg(page, 'edit-start for the h1', isType('start', '0'));
    await selectContents(frame, 'h1');
    await postFromParent(page, { type: 'tellr:edit-style', property: 'color', value: '#ff3621' });
    await selectionAfter(page, '0', hasStyle('color', 'rgb(255, 54, 33)'));
    expect(await innerHtml(frame, 'h1')).toBe('<span data-tellr-style="" style="color: rgb(255, 54, 33);">Old title</span>');

    await clickOutsideUnits(frame);
    await waitForMsg(page, 'edit-end for the h1', isType('end', '0'));
    const commit = (await msgs(page)).find(isType('commit', '0'))!;
    expect(commit.html).toBe('<span data-tellr-style="" style="color: rgb(255, 54, 33);">Old title</span>');
    expect(commit.html).not.toContain('<font');
  });

  test('edit-style font-size across two bullets styles the text of each, with no <font> left', async ({ page }) => {
    const frame = await mountBridge(page);
    await frame.locator('li', { hasText: 'One' }).click();
    await waitForMsg(page, 'edit-start for the list', isType('start', '2'));
    await selectContents(frame, 'ul');
    await postFromParent(page, { type: 'tellr:edit-style', property: 'font-size', value: '40px' });
    await selectionAfter(page, '2', hasStyle('fontSize', 40));
    const html = await innerHtml(frame, 'ul');
    expect(html).not.toContain('<font');
    const items = await frame.locator('ul li').evaluateAll((lis) =>
      lis.map((li) => ({ text: li.textContent, size: getComputedStyle(li.firstElementChild ?? li).fontSize })),
    );
    expect(items).toEqual([
      { text: 'One', size: '40px' },
      { text: 'Two', size: '40px' },
    ]);
  });

  test('re-colouring styled text replaces its colour instead of nesting a second one', async ({ page }) => {
    const frame = await mountBridge(page);
    await frame.locator('h1').click();
    await waitForMsg(page, 'edit-start for the h1', isType('start', '0'));
    await selectContents(frame, 'h1');
    await postFromParent(page, { type: 'tellr:edit-style', property: 'color', value: '#ff3621' });
    const first = await waitForMsg(page, 'red', (m) => isType('selection', '0')(m) && hasStyle('color', 'rgb(255, 54, 33)')(m));
    await postFromParent(page, { type: 'tellr:edit-style', property: 'color', value: '#00a972' });
    await selectionAfter(page, '0', hasStyle('color', 'rgb(0, 169, 114)'), first.index + 1);
    const colours = await frame
      .locator('h1')
      .evaluate((h1) => Array.from(h1.querySelectorAll('*')).map((el) => (el as HTMLElement).style.color).filter(Boolean));
    expect(colours).toEqual(['rgb(0, 169, 114)']);
    expect(await frame.locator('h1').textContent()).toBe('Old title');
  });

  test('a null value clears the colour from the selected text', async ({ page }) => {
    const frame = await mountBridge(page);
    await frame.locator('h1').click();
    await waitForMsg(page, 'edit-start for the h1', isType('start', '0'));
    await selectContents(frame, 'h1');
    await postFromParent(page, { type: 'tellr:edit-style', property: 'color', value: '#ff3621' });
    const coloured = await waitForMsg(page, 'red', (m) => isType('selection', '0')(m) && hasStyle('color', 'rgb(255, 54, 33)')(m));
    await postFromParent(page, { type: 'tellr:edit-style', property: 'color', value: null });
    await selectionAfter(page, '0', (m) => !hasStyle('color', 'rgb(255, 54, 33)')(m), coloured.index + 1);
    expect(await frame.locator('h1 [style*="color"]').count()).toBe(0);
    expect(await frame.locator('h1').textContent()).toBe('Old title');
  });

  test('edit-style with an unknown property, or no box open, does nothing', async ({ page }) => {
    const frame = await mountBridge(page);
    await postFromParent(page, { type: 'tellr:edit-style', property: 'color', value: '#ff3621' }); // no box
    await frame.locator('h1').click();
    await waitForMsg(page, 'edit-start for the h1', isType('start', '0'));
    await selectContents(frame, 'h1');
    await postFromParent(page, { type: 'tellr:edit-style', property: 'background', value: '#ff3621' });
    await postFromParent(page, { type: 'tellr:edit-style', property: 'font-size', value: '30px' });
    await selectionAfter(page, '0', hasStyle('fontSize', 30));
    expect(await innerHtml(frame, 'h1')).toBe('<span data-tellr-style="" style="font-size: 30px;">Old title</span>');
  });

  test('hold keeps the box open while focus is in the parent; a style then applies to the remembered selection', async ({ page }) => {
    const frame = await mountBridge(page);
    await frame.locator('h1').click();
    await waitForMsg(page, 'edit-start for the h1', isType('start', '0'));
    await selectContents(frame, 'h1');
    await waitForMsg(page, 'edit-selection', (m) => isType('selection', '0')(m) && m.rect != null);
    await postFromParent(page, { type: 'tellr:edit-hold', seq: 1 });
    const held = await waitForMsg(page, 'edit-held for the h1', isType('held', '0'));
    expect(held.msg).toEqual({ type: 'tellr:edit-held', id: '0', seq: 1 });
    await page.locator('#parent-focus-target').click(); // focus leaves the frame (a hex field)
    await expect(page.locator('#parent-focus-target')).toBeFocused();
    await postFromParent(page, { type: 'tellr:edit-style', property: 'color', value: '#ff3621' });
    await selectionAfter(page, '0', hasStyle('color', 'rgb(255, 54, 33)'));
    // Messages from one window arrive in order: an end posted on the focus loss would be here.
    expect(lifecycle(await msgs(page))).toEqual(['start:0']);
    expect(await innerHtml(frame, 'h1')).toBe('<span data-tellr-style="" style="color: rgb(255, 54, 33);">Old title</span>');

    await postFromParent(page, { type: 'tellr:edit-resume' });
    await expect(frame.locator('h1')).toBeFocused();
    await clickOutsideUnits(frame);
    await waitForMsg(page, 'edit-end for the h1', isType('end', '0'));
    expect(lifecycle(await msgs(page))).toEqual(['start:0', 'commit:0', 'end:0']);
  });

  test('exit closes a held box and commits its change', async ({ page }) => {
    const frame = await mountBridge(page);
    await frame.locator('h1').click();
    await waitForMsg(page, 'edit-start for the h1', isType('start', '0'));
    await page.keyboard.type('X');
    await postFromParent(page, { type: 'tellr:edit-hold', seq: 1 });
    await page.locator('#parent-focus-target').click();
    await postFromParent(page, { type: 'tellr:edit-exit' });
    await waitForMsg(page, 'edit-end for the h1', isType('end', '0'));
    const all = await msgs(page);
    expect(lifecycle(all)).toEqual(['start:0', 'commit:0', 'end:0']);
    expect(all.find(isType('commit', '0'))!.html).toContain('X');
    expect(await editables(frame)).toEqual([]);
  });

  test('without a hold, focus moving to the parent still closes the box', async ({ page }) => {
    const frame = await mountBridge(page);
    await frame.locator('h1').click();
    await waitForMsg(page, 'edit-start for the h1', isType('start', '0'));
    await page.keyboard.type('X');
    await postFromParent(page, { type: 'tellr:edit-resume' }); // a stray resume holds nothing
    await page.locator('#parent-focus-target').click();
    await waitForMsg(page, 'edit-end for the h1', isType('end', '0'));
    expect(lifecycle(await msgs(page))).toEqual(['start:0', 'commit:0', 'end:0']);
  });
});

// ── review fixes: styling the deck wrote, partial clears, focus, Escape, undo ─────────────────

/** Units: h1 = '0', #p = '1', #p2 = '2'. #deck and #face carry the deck's own inline styles. */
const DECK_STYLED_FIXTURE =
  '<div class="slide"><style>.accent { color: rgb(0, 0, 255); font-size: 20px; }</style>' +
  '<h1>Old title</h1>' +
  '<p id="p">Revenue <span id="deck" style="color:#00a972;font-weight:700">23%</span> growth ' +
  '<span id="face" style="font-family: Georgia">serif</span></p>' +
  '<p id="p2">See <span class="accent">accent</span> here</p></div>';

/** Selects `word` (the first text node holding it) inside the first element `selector` finds. */
async function selectWord(frame: FrameLocator, selector: string, word: string): Promise<void> {
  await frame
    .locator(selector)
    .first()
    .evaluate((el, w) => {
      const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
      for (let n = walker.nextNode(); n; n = walker.nextNode()) {
        const at = (n.nodeValue ?? '').indexOf(w);
        if (at < 0) continue;
        const range = document.createRange();
        range.setStart(n, at);
        range.setEnd(n, at + w.length);
        const sel = getSelection()!;
        sel.removeAllRanges();
        sel.addRange(range);
        return;
      }
      throw new Error(`no "${w}"`);
    }, word);
}

/** Every non-blank text run in the element, with its computed colour, size, weight and face. */
async function runs(frame: FrameLocator, selector: string) {
  return frame
    .locator(selector)
    .first()
    .evaluate((el) => {
      const out: Array<{ text: string; color: string; size: string; weight: string; face: string }> = [];
      const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
      for (let n = walker.nextNode(); n; n = walker.nextNode()) {
        const text = (n.nodeValue ?? '').trim();
        if (!text) continue;
        const cs = getComputedStyle(n.parentElement!);
        out.push({ text, color: cs.color, size: cs.fontSize, weight: cs.fontWeight, face: cs.fontFamily });
      }
      return out;
    });
}

test.describe('edit bridge: styling keeps what the deck wrote', () => {
  test("colouring a paragraph leaves the deck's own styled words intact, and colours every word", async ({ page }) => {
    const frame = await mountBridge(page, DECK_STYLED_FIXTURE);
    await frame.locator('#p').click();
    await waitForMsg(page, 'edit-start for #p', isType('start', '1'));
    await selectContents(frame, '#p');
    await postFromParent(page, { type: 'tellr:edit-style', property: 'color', value: '#ff3621' });
    await selectionAfter(page, '1', hasStyle('color', 'rgb(255, 54, 33)'));

    expect(await frame.locator('#deck').getAttribute('style')).toBe('color:#00a972;font-weight:700');
    expect(await frame.locator('#face').getAttribute('style')).toBe('font-family: Georgia');
    const all = await runs(frame, '#p');
    expect(all.map((r) => r.color)).toEqual(all.map(() => 'rgb(255, 54, 33)'));
    expect(all.find((r) => r.text === '23%')!.weight).toBe('700');
    expect(all.find((r) => r.text === 'serif')!.face).toContain('Georgia');
    expect(await innerHtml(frame, '#p')).not.toContain('<font');
  });

  test('colouring just a deck-styled word keeps its bold', async ({ page }) => {
    const frame = await mountBridge(page, DECK_STYLED_FIXTURE);
    await frame.locator('#p').click();
    await waitForMsg(page, 'edit-start for #p', isType('start', '1'));
    await selectWord(frame, '#deck', '23%');
    await postFromParent(page, { type: 'tellr:edit-style', property: 'color', value: '#ff3621' });
    await selectionAfter(page, '1', hasStyle('color', 'rgb(255, 54, 33)'));
    expect(await frame.locator('#deck').getAttribute('style')).toBe('color:#00a972;font-weight:700');
    const word = (await runs(frame, '#p')).find((r) => r.text === '23%')!;
    expect(word).toMatchObject({ color: 'rgb(255, 54, 33)', weight: '700' });
  });

  test('words coloured and sized by a class take the new colour and size too', async ({ page }) => {
    const frame = await mountBridge(page, DECK_STYLED_FIXTURE);
    await frame.locator('#p2').click();
    await waitForMsg(page, 'edit-start for #p2', isType('start', '2'));
    await selectContents(frame, '#p2');
    await postFromParent(page, { type: 'tellr:edit-style', property: 'color', value: '#ff3621' });
    await postFromParent(page, { type: 'tellr:edit-style', property: 'font-size', value: '40px' });
    await selectionAfter(page, '2', (m) => hasStyle('fontSize', 40)(m) && hasStyle('color', 'rgb(255, 54, 33)')(m));
    const all = await runs(frame, '#p2');
    expect(all.map((r) => [r.text, r.color, r.size])).toEqual([
      ['See', 'rgb(255, 54, 33)', '40px'],
      ['accent', 'rgb(255, 54, 33)', '40px'],
      ['here', 'rgb(255, 54, 33)', '40px'],
    ]);
    expect(await frame.locator('#p2 .accent').count()).toBe(1);
  });

  test('Default clears the colour only from the selected words', async ({ page }) => {
    const frame = await mountBridge(page);
    const plain = await frame.locator('p').evaluate((p) => getComputedStyle(p).color);
    await frame.locator('p').click();
    await waitForMsg(page, 'edit-start for the p', isType('start', '1'));
    await selectContents(frame, 'p');
    await postFromParent(page, { type: 'tellr:edit-style', property: 'color', value: '#ff3621' });
    const red = await waitForMsg(page, 'red', (m) => isType('selection', '1')(m) && hasStyle('color', 'rgb(255, 54, 33)')(m));
    await selectWord(frame, 'p', 'Body');
    await postFromParent(page, { type: 'tellr:edit-style', property: 'color', value: null });
    await selectionAfter(page, '1', hasStyle('color', plain), red.index + 1);
    expect((await runs(frame, 'p')).map((r) => [r.text, r.color])).toEqual([
      ['Body', plain],
      ['text', 'rgb(255, 54, 33)'],
    ]);
  });

  test('Default leaves a colour the deck wrote alone', async ({ page }) => {
    const frame = await mountBridge(page, DECK_STYLED_FIXTURE);
    await frame.locator('#p').click();
    await waitForMsg(page, 'edit-start for #p', isType('start', '1'));
    await selectContents(frame, '#p');
    const before = (await msgs(page)).length;
    await postFromParent(page, { type: 'tellr:edit-style', property: 'color', value: null });
    await selectionAfter(page, '1', () => true, before);
    expect(await frame.locator('#deck').getAttribute('style')).toBe('color:#00a972;font-weight:700');
  });
});

test.describe('edit bridge: focus, Escape and undo with styles', () => {
  test('a style applied while held leaves focus in the parent field and the text selected', async ({ page }) => {
    const frame = await mountBridge(page);
    await frame.locator('h1').click();
    await waitForMsg(page, 'edit-start for the h1', isType('start', '0'));
    await selectContents(frame, 'h1');
    await postFromParent(page, { type: 'tellr:edit-hold', seq: 2 });
    await waitForMsg(page, 'edit-held', isType('held', '0'));
    await page.locator('#parent-focus-target').click();
    await postFromParent(page, { type: 'tellr:edit-style', property: 'color', value: '#00a972' });
    await selectionAfter(page, '0', hasStyle('color', 'rgb(0, 169, 114)'));
    await expect(page.locator('#parent-focus-target')).toBeFocused();
    expect(await frame.locator('body').evaluate(() => getSelection()!.toString())).toBe('Old title');
    // Typing goes to the parent field, not the slide.
    await page.keyboard.type('FF');
    expect(await frame.locator('h1').textContent()).toBe('Old title');
    await expect(page.locator('#parent-focus-target')).toHaveValue('FF');
  });

  test('Escape in the frame while held asks the parent to close its menu, and keeps the box', async ({ page }) => {
    const frame = await mountBridge(page);
    await frame.locator('h1').click();
    await waitForMsg(page, 'edit-start for the h1', isType('start', '0'));
    await page.keyboard.type('X');
    await postFromParent(page, { type: 'tellr:edit-hold', seq: 3 });
    await waitForMsg(page, 'edit-held', isType('held', '0'));
    await page.keyboard.press('Escape');
    const { msg } = await waitForMsg(page, 'edit-dismiss', isType('dismiss', '0'));
    expect(msg).toEqual({ type: 'tellr:edit-dismiss', id: '0' });
    expect(lifecycle(await msgs(page))).toEqual(['start:0']);
    expect(await frame.locator('h1').textContent()).toContain('X');
    expect(await editables(frame)).toEqual(['h1=true']);
  });

  test('undo and redo step back and forward through a style, and leave no stray markup', async ({ page }) => {
    const frame = await mountBridge(page);
    await frame.locator('h1').click();
    await waitForMsg(page, 'edit-start for the h1', isType('start', '0'));
    await selectContents(frame, 'h1');
    await postFromParent(page, { type: 'tellr:edit-style', property: 'color', value: '#ff3621' });
    await selectionAfter(page, '0', hasStyle('color', 'rgb(255, 54, 33)'));
    const styled = await innerHtml(frame, 'h1');
    expect(styled).toBe('<span data-tellr-style="" style="color: rgb(255, 54, 33);">Old title</span>');

    await page.keyboard.press('ControlOrMeta+z');
    await expect.poll(() => innerHtml(frame, 'h1')).toBe('Old title');
    await page.keyboard.press('ControlOrMeta+Shift+z');
    await expect.poll(() => innerHtml(frame, 'h1')).toBe(styled);
    await page.keyboard.press('ControlOrMeta+z');
    await expect.poll(() => innerHtml(frame, 'h1')).toBe('Old title');
    expect(await innerHtml(frame, 'h1')).not.toContain('<font');
    expect(await editables(frame)).toEqual(['h1=true']);
  });

  test('undo takes back typing too, a burst at a time', async ({ page }) => {
    const frame = await mountBridge(page);
    await frame.locator('h1').click();
    await waitForMsg(page, 'edit-start for the h1', isType('start', '0'));
    await page.keyboard.press('End');
    await page.keyboard.type(' new');
    await expect.poll(() => innerHtml(frame, 'h1')).toBe('Old title new');
    await page.keyboard.press('ControlOrMeta+z');
    await expect.poll(() => innerHtml(frame, 'h1')).toBe('Old title');
  });
});

// ── re-review: deck spans styled only inline, icons, list whitespace, class under an editor span ──

/**
 * Units: #p = '0', #icon = '1', ul = '2'. #p's span is the commonest deck shape: a span whose ONLY
 * attribute is a style (with a declaration the editor never writes). #icon is an editor span
 * (it carries the marker, as one saved from an earlier session would) holding an icon and text.
 */
const INLINE_DECK_FIXTURE =
  '<div class="slide"><style>.accent { color: rgb(0, 0, 255); }</style>' +
  '<p id="p">Revenue <span style="color:#00a972;font-weight:700">23%</span> growth</p>' +
  '<p id="icon"><span data-tellr-style="" style="color: rgb(0, 169, 114);"><i class="fa fa-check"></i>Done more</span></p>' +
  '<ul><li>One</li>\n  <li><span data-tellr-style="" style="color: rgb(0, 169, 114);"><span class="accent">Two</span></span></li></ul></div>';

/** What would be saved for unit `id` from its commit, run through the real merge and strip. */
async function savedFor(page: Page, slideHtml: string, id: string): Promise<string> {
  const commit = (await msgs(page)).filter(isType('commit', id)).at(-1)!;
  return page.evaluate(
    async ({ slideHtml, id, html }) => {
      const ie = await import('/src/services/inlineEdit.ts');
      const merged = ie.mergeUnitEdit(ie.annotateEditableUnits(slideHtml).html, id, html)!;
      return ie.stripEditAnnotations(merged.html);
    },
    { slideHtml, id, html: commit.html! },
  );
}

test.describe('edit bridge: deck spans styled only inline, and other re-review cases', () => {
  test('colouring a paragraph saves the deck span whole (bold kept) with the new colour inside it', async ({ page }) => {
    const frame = await mountBridge(page, INLINE_DECK_FIXTURE);
    await frame.locator('#p').click();
    await waitForMsg(page, 'edit-start for #p', isType('start', '0'));
    await selectContents(frame, '#p');
    await postFromParent(page, { type: 'tellr:edit-style', property: 'color', value: '#ff3621' });
    await selectionAfter(page, '0', hasStyle('color', 'rgb(255, 54, 33)'));
    await clickOutsideUnits(frame);
    await waitForMsg(page, 'edit-end for #p', isType('end', '0'));
    const saved = await savedFor(page, INLINE_DECK_FIXTURE, '0');
    expect(saved).toContain(
      '<span style="color:#00a972;font-weight:700"><span data-tellr-style="" style="color: #ff3621;">23%</span></span>',
    );
  });

  test('sizing exactly the deck-styled word keeps the deck span and saves the size', async ({ page }) => {
    const frame = await mountBridge(page, INLINE_DECK_FIXTURE);
    await frame.locator('#p').click();
    await waitForMsg(page, 'edit-start for #p', isType('start', '0'));
    await selectWord(frame, '#p span', '23%');
    await postFromParent(page, { type: 'tellr:edit-style', property: 'font-size', value: '40px' });
    await selectionAfter(page, '0', hasStyle('fontSize', 40));
    await clickOutsideUnits(frame);
    await waitForMsg(page, 'edit-end for #p', isType('end', '0'));
    expect(await savedFor(page, INLINE_DECK_FIXTURE, '0')).toContain(
      '<span style="color:#00a972;font-weight:700"><span data-tellr-style="" style="font-size: 40px;">23%</span></span>',
    );
  });

  test('Default on the deck-styled word changes nothing', async ({ page }) => {
    const frame = await mountBridge(page, INLINE_DECK_FIXTURE);
    await frame.locator('#p').click();
    await waitForMsg(page, 'edit-start for #p', isType('start', '0'));
    const before = await innerHtml(frame, '#p');
    await selectWord(frame, '#p span', '23');
    const from = (await msgs(page)).length;
    await postFromParent(page, { type: 'tellr:edit-style', property: 'color', value: null });
    await selectionAfter(page, '0', () => true, from);
    expect(await frame.locator('#p span').first().getAttribute('style')).toBe('color:#00a972;font-weight:700');
    expect((await innerHtml(frame, '#p')).replace(/<\/?span[^>]*>/g, '')).toBe(before.replace(/<\/?span[^>]*>/g, ''));
  });

  test('Default on part of an editor span keeps the icon beside it', async ({ page }) => {
    const frame = await mountBridge(page, INLINE_DECK_FIXTURE);
    await frame.locator('#icon').click();
    await waitForMsg(page, 'edit-start for #icon', isType('start', '1'));
    await selectWord(frame, '#icon', 'Done');
    await postFromParent(page, { type: 'tellr:edit-style', property: 'color', value: null });
    await selectionAfter(page, '1', () => true);
    await expect(frame.locator('#icon i.fa-check')).toHaveCount(1);
    expect((await runs(frame, '#icon')).map((r) => [r.text, r.color])).toEqual([
      ['Done', 'rgb(0, 0, 0)'],
      ['more', 'rgb(0, 169, 114)'],
    ]);
  });

  test('a style across bullets wraps the bullets’ text, never the whitespace between them', async ({ page }) => {
    const frame = await mountBridge(page, INLINE_DECK_FIXTURE);
    await frame.locator('li', { hasText: 'One' }).click();
    await waitForMsg(page, 'edit-start for the list', isType('start', '2'));
    await selectContents(frame, 'ul');
    await postFromParent(page, { type: 'tellr:edit-style', property: 'font-size', value: '30px' });
    await selectionAfter(page, '2', hasStyle('fontSize', 30));
    const strays = await frame.locator('ul').evaluate((ul) =>
      Array.from(ul.children).filter((c) => c.localName !== 'li').length,
    );
    expect(strays).toBe(0);
  });

  test('re-colouring a class-coloured word inside an editor span changes the word', async ({ page }) => {
    const frame = await mountBridge(page, INLINE_DECK_FIXTURE);
    await frame.locator('li', { hasText: 'Two' }).click();
    await waitForMsg(page, 'edit-start for the list', isType('start', '2'));
    await selectWord(frame, '.accent', 'Two');
    await postFromParent(page, { type: 'tellr:edit-style', property: 'color', value: '#ff3621' });
    await selectionAfter(page, '2', hasStyle('color', 'rgb(255, 54, 33)'));
    expect((await runs(frame, 'ul')).find((r) => r.text === 'Two')!.color).toBe('rgb(255, 54, 33)');
  });
});

// ── Ask Tellr (Task 6): pointing at elements ──────────────────────────────────
//
// On every mousedown the bridge posts tellr:edit-point, before any edit-start: the nearest
// pointable (closest('[data-tellr-point]'), or null for the slide background), its box in slide
// px, and `additive` (Cmd/Ctrl held). An additive mousedown commits the open box, is
// default-prevented and opens none; any other mousedown behaves as before. The parent outlines
// pointed elements with tellr:edit-pointed { ids }: obeyed only from window.parent, with or
// without a box open, setting data-tellr-pointed-on on exactly the listed ids. That attribute
// never reaches a commit and survives a revert (X1).
//
// Sources, with later ones overriding earlier ones: the task-6 brief (Bridge mousedown,
// tellr:edit-pointed, EDIT_BRIDGE_STYLE, Step 1), then PLAN-CORRECTIONS C29, C30, C35 and C36,
// then supervisor rulings X1, X3, X4, X12, X13 and X15. Review Focus 4: a forged
// tellr:edit-pointed from the slide's own script is ignored. Each test name ends with its source.

/**
 * Edit units, in document order: #title = '0', #lead = '1', .v = '2', .note = '3', ul = '4' (a
 * list). Pointables, in document order: #title, #lead, .grid, .card, .v, .note, ul and both li;
 * the tests read each point id from the frame rather than assume it. .grid and .card are boxes
 * (not units) with padding, so a click 8px (4px for .grid) inside the top-left corner lands on
 * the box itself. The slide background that clickOutsideUnits clicks is not pointable.
 */
const POINT_FIXTURE =
  '<div class="slide"><h1 id="title">Old title</h1><p id="lead">Body text</p>' +
  '<div class="grid" style="padding:24px;width:600px;">' +
  '<div class="card" style="padding:32px;background:#f3f4f6;"><div class="v">42%</div>' +
  '<p class="note">Card note</p></div></div>' +
  '<ul><li>One</li><li>Two</li></ul></div>';

const POINTED_ON = 'data-tellr-pointed-on';

/** The point id the frame's element carries. A harness check: it must carry one. */
async function pointIdOf(frame: FrameLocator, selector: string): Promise<string> {
  const id = await frame.locator(selector).first().getAttribute('data-tellr-point');
  expect(id, `${selector} should carry data-tellr-point`).not.toBeNull();
  return id!;
}

/** The element's box in slide px (the frame's own viewport). */
async function rectOf(frame: FrameLocator, selector: string): Promise<Rect> {
  const rect = await frame
    .locator(selector)
    .first()
    .evaluate((el) => {
      const r = el.getBoundingClientRect();
      return { x: r.x, y: r.y, width: r.width, height: r.height };
    });
  expect(rect.width * rect.height, `${selector} has an area`).toBeGreaterThan(0);
  return rect;
}

/** X12: rect is exactly {x, y, width, height}, equal to the element's box. */
function expectRect(actual: unknown, expected: Rect, what: string): void {
  expect(actual, `${what}: rect`).not.toBeNull();
  expect(typeof actual, `${what}: rect`).toBe('object');
  const r = actual as Record<string, unknown>;
  expect(Object.keys(r).sort(), `${what}: rect keys`).toEqual(['height', 'width', 'x', 'y']);
  for (const key of ['x', 'y', 'width', 'height'] as const) {
    const got = r[key] as number;
    expect(Math.abs(got - expected[key]), `${what}: rect.${key} is ${got}, the box's is ${expected[key]}`).toBeLessThan(0.5);
  }
}

/** point / start / commit / cancel / end, in posting order, as "point:<pointId>" or "kind:id". */
function withPoints(all: Msg[]): string[] {
  const kinds = ['start', 'commit', 'cancel', 'end'];
  return all
    .filter((m) => m.type === 'tellr:edit-point' || kinds.some((k) => m.type === `tellr:edit-${k}`))
    .map((m) =>
      m.type === 'tellr:edit-point' ? `point:${m.pointId}` : `${m.type.slice('tellr:edit-'.length)}:${m.id}`,
    );
}

/** Every element carrying data-tellr-pointed-on, as "<its point id>=<attribute value>", sorted. */
async function pointedOn(frame: FrameLocator): Promise<string[]> {
  return frame.locator('body').evaluate(
    (_body, attr) =>
      Array.from(document.querySelectorAll(`[${attr}]`))
        .map((el) => `${el.getAttribute('data-tellr-point')}=${el.getAttribute(attr)}`)
        .sort(),
    POINTED_ON,
  );
}

/** What pointedOn gives when exactly `ids` are pointed (the attribute value is empty). */
function asPointed(ids: string[]): string[] {
  return ids.map((id) => `${id}=`).sort();
}

/** Every element in the slide that shows an outline, as its point id (or tag if it has none), sorted. */
async function outlined(frame: FrameLocator): Promise<string[]> {
  return frame.locator('body').evaluate(() =>
    Array.from(document.querySelectorAll('.slide, .slide *'))
      .filter((el) => getComputedStyle(el).outlineStyle !== 'none')
      .map((el) => el.getAttribute('data-tellr-point') ?? el.localName)
      .sort(),
  );
}

/** Every element's box in the slide, for the outlines-never-move check. */
async function slideBoxes(f: FrameLocator) {
  return f.locator('body').evaluate(() =>
    Array.from(document.querySelectorAll('.slide, .slide *')).map((el) => {
      const r = el.getBoundingClientRect();
      return [el.localName, r.x, r.y, r.width, r.height];
    }),
  );
}

/**
 * Posts each message from the parent, then a sentinel, and waits until a listener added in the
 * frame after the bridge's has seen the sentinel. Messages from one window arrive in order, so
 * the bridge has then handled every message before it: for checking that one changed nothing.
 */
async function postFromParentAndSettle(page: Page, frame: FrameLocator, messages: unknown[]): Promise<void> {
  const token = `settle-${Math.random().toString(36).slice(2)}`;
  await frame.locator('body').evaluate((_body, t) => {
    const w = window as unknown as { __settled?: Record<string, boolean> };
    w.__settled = { ...(w.__settled ?? {}), [t]: false };
    window.addEventListener('message', function seen(e) {
      const d = e.data as { type?: string; token?: string } | null;
      if (d?.type !== 'test:settle' || d.token !== t) return;
      window.removeEventListener('message', seen);
      w.__settled![t] = true;
    });
  }, token);
  for (const m of messages) await postFromParent(page, m);
  await postFromParent(page, { type: 'test:settle', token });
  await expect
    .poll(
      () =>
        frame
          .locator('body')
          .evaluate(
            (_body, t) => (window as unknown as { __settled?: Record<string, boolean> }).__settled?.[t] === true,
            token,
          ),
      { message: 'the frame should see the settle sentinel' },
    )
    .toBe(true);
}

/**
 * Posts from inside the frame, as the slide's own script could (e.source is the frame's own
 * window). Resolves once a listener added after the bridge's has seen it, so the bridge has too.
 */
async function postFromFrame(frame: FrameLocator, data: unknown): Promise<void> {
  await frame.locator('body').evaluate(
    (_body, d) =>
      new Promise<void>((resolve) => {
        window.addEventListener('message', function seen(e) {
          if (e.source !== window) return;
          window.removeEventListener('message', seen);
          resolve();
        });
        window.postMessage(d, '*');
      }),
    data,
  );
}

/** X13's malformed `ids`: none is an array of strings, so each is ignored. */
function malformedPointed(someId: string): unknown[] {
  return [
    { type: 'tellr:edit-pointed', ids: someId },
    { type: 'tellr:edit-pointed', ids: [Number(someId)] },
    { type: 'tellr:edit-pointed', ids: [someId, 7] },
    { type: 'tellr:edit-pointed', ids: null },
    { type: 'tellr:edit-pointed' },
    { type: 'tellr:edit-pointed', ids: { 0: someId, length: 1 } },
  ];
}

test.describe('edit bridge: pointing (Ask Tellr)', () => {
  test('every mousedown posts edit-point first; with no pointables it is null, null, not additive (X12, C30)', async ({ page }) => {
    // The mount every older test uses: annotateEditableUnits only, so nothing is pointable.
    const frame = await mountBridge(page);
    await expect(frame.locator('[data-tellr-point]')).toHaveCount(0);
    await frame.locator('h1').click();
    await waitForMsg(page, 'edit-start for the h1', isType('start', '0'));
    await frame.locator('p').click();
    await waitForMsg(page, 'edit-start for the p', isType('start', '1'));
    await clickOutsideUnits(frame);
    await waitForMsg(page, 'edit-end for the p', isType('end', '1'));
    await flush(page);

    const all = await msgs(page);
    expect(withPoints(all)).toEqual([
      'point:null',
      'start:0',
      'point:null',
      'end:0',
      'start:1',
      'point:null',
      'end:1',
    ]);
    for (const m of all.filter(isType('point'))) {
      expect(m).toEqual({ type: 'tellr:edit-point', pointId: null, rect: null, additive: false });
    }
  });

  test("a plain click on a card's padding posts edit-point with the card's id and box, and opens no box (brief Step 1, X12)", async ({ page }) => {
    const frame = await mountBridge(page, POINT_FIXTURE, { points: true });
    const cardId = await pointIdOf(frame, '.card');
    const cardBox = await rectOf(frame, '.card');
    await recordDefaultPrevented(frame, ['mousedown']);
    const from = (await msgs(page)).length;
    await frame.locator('.card').click({ position: { x: 8, y: 8 } });
    const { msg } = await waitForMsg(page, 'edit-point for the card', isType('point'), from);
    expect(msg).toMatchObject({ type: 'tellr:edit-point', pointId: cardId, additive: false });
    expect(Object.keys(msg).sort()).toEqual(['additive', 'pointId', 'rect', 'type']);
    expectRect(msg.rect, cardBox, 'the card');
    expect(await editables(frame)).toEqual([]);
    await flush(page);
    expect(withPoints((await msgs(page)).slice(from))).toEqual([`point:${cardId}`]);
    // As before Task 6: a mousedown outside every unit is default-prevented.
    expect(await prevented(frame)).toEqual([['mousedown', '', true]]);
  });

  test('a click on text posts edit-point for it, then edit-start for its box (brief Step 1, C30)', async ({ page }) => {
    const frame = await mountBridge(page, POINT_FIXTURE, { points: true });
    const leadId = await pointIdOf(frame, '#lead');
    const leadBox = await rectOf(frame, '#lead');
    await recordDefaultPrevented(frame, ['mousedown']);
    await frame.locator('#lead').click();
    await waitForMsg(page, 'edit-start for the p', isType('start', '1'));
    const all = await msgs(page);
    expect(withPoints(all)).toEqual([`point:${leadId}`, 'start:1']);
    const point = all.find(isType('point'))!;
    expect(point).toMatchObject({ pointId: leadId, additive: false });
    expectRect(point.rect, leadBox, 'the p');
    expect(await editables(frame)).toEqual(['p=true']);
    // As before Task 6: not default-prevented, so the browser puts the caret at the click.
    expect(await prevented(frame)).toEqual([['mousedown', '', false]]);
  });

  test('a ⌘/Ctrl-click on text posts an additive edit-point, is default-prevented and opens no box (brief Step 1, X12)', async ({ page }) => {
    const frame = await mountBridge(page, POINT_FIXTURE, { points: true });
    const leadId = await pointIdOf(frame, '#lead');
    const leadBox = await rectOf(frame, '#lead');
    await recordDefaultPrevented(frame, ['mousedown']);
    const from = (await msgs(page)).length;
    await frame.locator('#lead').click({ modifiers: ['ControlOrMeta'] });
    const { msg } = await waitForMsg(page, 'edit-point for the p', isType('point'), from);
    expect(msg).toMatchObject({ type: 'tellr:edit-point', pointId: leadId, additive: true });
    expectRect(msg.rect, leadBox, 'the p');
    expect(await editables(frame)).toEqual([]);
    await flush(page);
    expect(withPoints((await msgs(page)).slice(from))).toEqual([`point:${leadId}`]);
    expect(await prevented(frame)).toEqual([['mousedown', '', true]]);
  });

  test('a ⌘-click from the open h1 onto the p gives point, then the h1’s commit and end, and no start (X12, C30)', async ({ page }) => {
    const frame = await mountBridge(page, POINT_FIXTURE, { points: true });
    const leadId = await pointIdOf(frame, '#lead');
    await frame.locator('#title').click();
    await waitForMsg(page, 'edit-start for the h1', isType('start', '0'));
    await page.keyboard.type('XYZ');
    await expect.poll(() => innerHtml(frame, '#title')).toContain('XYZ');

    await recordDefaultPrevented(frame, ['mousedown']);
    const from = (await msgs(page)).length;
    await frame.locator('#lead').click({ modifiers: ['ControlOrMeta'] });
    await waitForMsg(page, 'edit-end for the h1', isType('end', '0'), from);
    expect(await editables(frame)).toEqual([]); // no box was opened on the p
    await flush(page);

    const after = (await msgs(page)).slice(from);
    expect(withPoints(after)).toEqual([`point:${leadId}`, 'commit:0', 'end:0']);
    expect(after.find(isType('point'))).toMatchObject({ pointId: leadId, additive: true });
    expect(after.find(isType('commit', '0'))!.html).toContain('XYZ');
    expect(await prevented(frame)).toEqual([['mousedown', '', true]]);
  });

  test('a ⌘-click on the open box’s own text closes it and opens no new box (X12, C30)', async ({ page }) => {
    const frame = await mountBridge(page, POINT_FIXTURE, { points: true });
    const titleId = await pointIdOf(frame, '#title');
    await frame.locator('#title').click();
    await waitForMsg(page, 'edit-start for the h1', isType('start', '0'));

    await recordDefaultPrevented(frame, ['mousedown']);
    const from = (await msgs(page)).length;
    await frame.locator('#title').click({ modifiers: ['ControlOrMeta'] });
    await waitForMsg(page, 'edit-end for the h1', isType('end', '0'), from);
    expect(await editables(frame)).toEqual([]);
    await flush(page);

    const after = (await msgs(page)).slice(from);
    expect(withPoints(after)).toEqual([`point:${titleId}`, 'end:0']); // unchanged, so no commit
    expect(after.find(isType('point'))).toMatchObject({ pointId: titleId, additive: true });
    expect(await prevented(frame)).toEqual([['mousedown', '', true]]);
  });

  test('a click inside the open box still posts edit-point first, and the box stays open (C30, X12)', async ({ page }) => {
    const frame = await mountBridge(page, POINT_FIXTURE, { points: true });
    const oneId = await pointIdOf(frame, 'li:nth-child(1)');
    const twoId = await pointIdOf(frame, 'li:nth-child(2)');
    await frame.locator('li', { hasText: 'Two' }).click();
    await waitForMsg(page, 'edit-start for the list', isType('start', '4'));

    const from = (await msgs(page)).length;
    await frame.locator('li', { hasText: 'One' }).click();
    await waitForMsg(page, 'edit-point for the li One', (m) => isType('point')(m) && m.pointId === oneId, from);
    expect(await editables(frame)).toEqual(['ul=true']);
    // Escape's cancel and end come after anything that click posted.
    await page.keyboard.press('Escape');
    await waitForMsg(page, 'edit-end for the list', isType('end', '4'));
    expect(withPoints(await msgs(page))).toEqual([
      `point:${twoId}`,
      'start:4',
      `point:${oneId}`,
      'cancel:4',
      'end:4',
    ]);
  });

  test('a click on the slide background posts edit-point null with rect null, plain or additive (X12)', async ({ page }) => {
    const frame = await mountBridge(page, POINT_FIXTURE, { points: true });
    expect(await frame.locator('.slide').getAttribute('data-tellr-point')).toBeNull();
    let from = (await msgs(page)).length;
    await clickOutsideUnits(frame);
    let { msg } = await waitForMsg(page, 'edit-point for the background', isType('point'), from);
    expect(msg).toEqual({ type: 'tellr:edit-point', pointId: null, rect: null, additive: false });

    from = (await msgs(page)).length;
    await frame.locator('.slide').click({ position: { x: 1200, y: 690 }, modifiers: ['ControlOrMeta'] });
    ({ msg } = await waitForMsg(page, 'additive edit-point for the background', isType('point'), from));
    expect(msg).toEqual({ type: 'tellr:edit-point', pointId: null, rect: null, additive: true });
    expect(await editables(frame)).toEqual([]);
    await flush(page);
    expect(lifecycle(await msgs(page))).toEqual([]);
  });

  test('tellr:edit-pointed outlines exactly the listed elements; the next one replaces them, and [] clears them (brief Step 1, X13)', async ({ page }) => {
    const frame = await mountBridge(page, POINT_FIXTURE, { points: true });
    const cardId = await pointIdOf(frame, '.card');
    const leadId = await pointIdOf(frame, '#lead');
    const twoId = await pointIdOf(frame, 'li:nth-child(2)');
    const titleId = await pointIdOf(frame, '#title');
    await page.mouse.move(1500, 850); // off the frame: no hover outline
    expect(await outlined(frame)).toEqual([]);
    expect(await pointedOn(frame)).toEqual([]);

    await postFromParent(page, { type: 'tellr:edit-pointed', ids: [cardId, leadId, twoId] });
    await expect.poll(() => pointedOn(frame)).toEqual(asPointed([cardId, leadId, twoId]));
    expect(await outlined(frame)).toEqual([cardId, leadId, twoId].sort());

    await postFromParent(page, { type: 'tellr:edit-pointed', ids: [titleId] });
    await expect.poll(() => pointedOn(frame)).toEqual(asPointed([titleId]));
    expect(await outlined(frame)).toEqual([titleId]);

    await postFromParent(page, { type: 'tellr:edit-pointed', ids: [] });
    await expect.poll(() => pointedOn(frame)).toEqual([]);
    expect(await outlined(frame)).toEqual([]);
    expect(await editables(frame)).toEqual([]);
  });

  test('tellr:edit-pointed with malformed ids changes nothing, and unknown ids are skipped (X13)', async ({ page }) => {
    const frame = await mountBridge(page, POINT_FIXTURE, { points: true });
    const cardId = await pointIdOf(frame, '.card');
    const leadId = await pointIdOf(frame, '#lead');
    await postFromParentAndSettle(page, frame, malformedPointed(cardId));
    expect(await pointedOn(frame)).toEqual([]);

    await postFromParent(page, { type: 'tellr:edit-pointed', ids: [leadId] });
    await expect.poll(() => pointedOn(frame)).toEqual(asPointed([leadId]));
    await postFromParentAndSettle(page, frame, malformedPointed(cardId));
    expect(await pointedOn(frame)).toEqual(asPointed([leadId]));

    // An unknown id (including one that is not a valid selector fragment) is skipped; the known
    // id in the same list is still applied, and the previous set is still replaced.
    await postFromParent(page, { type: 'tellr:edit-pointed', ids: ['x"]', '999', cardId, ''] });
    await expect.poll(() => pointedOn(frame)).toEqual(asPointed([cardId]));
  });

  test('tellr:edit-pointed is obeyed with a box open, and the box stays open (C29, X13)', async ({ page }) => {
    const frame = await mountBridge(page, POINT_FIXTURE, { points: true });
    const cardId = await pointIdOf(frame, '.card');
    const leadId = await pointIdOf(frame, '#lead');
    await frame.locator('#title').click();
    await waitForMsg(page, 'edit-start for the h1', isType('start', '0'));

    await postFromParent(page, { type: 'tellr:edit-pointed', ids: [cardId, leadId] });
    await expect.poll(() => pointedOn(frame)).toEqual(asPointed([cardId, leadId]));
    expect(await editables(frame)).toEqual(['h1=true']);
    await page.keyboard.type('Z');
    await expect.poll(() => innerHtml(frame, '#title')).toContain('Z');
    expect(lifecycle(await msgs(page))).toEqual(['start:0']);
  });

  test("a tellr:edit-pointed forged by the slide's own script is ignored (brief Step 1, X13, Review Focus 4)", async ({ page }) => {
    const frame = await mountBridge(page, POINT_FIXTURE, { points: true });
    const cardId = await pointIdOf(frame, '.card');
    const leadId = await pointIdOf(frame, '#lead');
    await postFromFrame(frame, { type: 'tellr:edit-pointed', ids: [leadId] });
    expect(await pointedOn(frame)).toEqual([]);

    await postFromParent(page, { type: 'tellr:edit-pointed', ids: [cardId] });
    await expect.poll(() => pointedOn(frame)).toEqual(asPointed([cardId]));
    await postFromFrame(frame, { type: 'tellr:edit-pointed', ids: [leadId] });
    await postFromFrame(frame, { type: 'tellr:edit-pointed', ids: [] });
    expect(await pointedOn(frame)).toEqual(asPointed([cardId]));

    // Control: the same message from the parent is obeyed.
    await postFromParent(page, { type: 'tellr:edit-pointed', ids: [leadId] });
    await expect.poll(() => pointedOn(frame)).toEqual(asPointed([leadId]));
  });

  test('the hover outline shows only on the innermost hovered pointable that is not a unit (X3)', async ({ page }) => {
    const frame = await mountBridge(page, POINT_FIXTURE, { points: true });
    const gridId = await pointIdOf(frame, '.grid');
    const cardId = await pointIdOf(frame, '.card');
    const valueId = await pointIdOf(frame, '.v');
    await page.mouse.move(1500, 850);
    await expect.poll(() => outlined(frame)).toEqual([]);

    // A card's padding: the card is outlined; the box around it (.grid) is not.
    await frame.locator('.card').hover({ position: { x: 8, y: 8 } });
    await expect.poll(() => outlined(frame)).toEqual([cardId]);
    // That box's own padding: only that box.
    await frame.locator('.grid').hover({ position: { x: 4, y: 4 } });
    await expect.poll(() => outlined(frame)).toEqual([gridId]);
    // Text in the card: the text unit's own hover outline, and no box outline.
    await frame.locator('.v').hover();
    await expect.poll(() => outlined(frame)).toEqual([valueId]);
  });

  test('the pointed and hover outlines never move anything (X4)', async ({ page }) => {
    const frame = await mountBridge(page, POINT_FIXTURE, { points: true });
    // The same slide without the bridge, as the layout reference.
    await mountFrame(page, 'reference', POINT_FIXTURE, false, 1300);
    const reference = page.frameLocator('#reference');
    await expect(reference.locator('[data-tellr-edit]').first()).toBeAttached();
    await page.mouse.move(1500, 850);
    const referenceBoxes = await slideBoxes(reference);
    expect(await slideBoxes(frame)).toEqual(referenceBoxes);

    const gridId = await pointIdOf(frame, '.grid');
    const cardId = await pointIdOf(frame, '.card');
    const ids = [cardId, await pointIdOf(frame, '#lead'), await pointIdOf(frame, 'li:nth-child(2)')];
    await postFromParent(page, { type: 'tellr:edit-pointed', ids });
    await expect.poll(() => pointedOn(frame)).toEqual(asPointed(ids));
    expect(await slideBoxes(frame)).toEqual(referenceBoxes);

    await frame.locator('.grid').hover({ position: { x: 4, y: 4 } }); // a hover outline
    await expect.poll(() => outlined(frame)).toEqual([gridId, ...ids].sort());
    expect(await slideBoxes(frame)).toEqual(referenceBoxes);

    await frame.locator('.card').hover({ position: { x: 8, y: 8 } }); // pointed and hovered
    await expect.poll(() => outlined(frame)).toEqual([...ids].sort());
    expect(await slideBoxes(frame)).toEqual(referenceBoxes);
  });
});

// X1: data-tellr-pointed-on never reaches a commit and never causes one. A click on a bullet
// points at the li, inside the open list unit, and the parent then outlines it.

/** Opens the list by clicking the li "Two", and points at that li from the parent (X1's setup). */
async function openListOnPointedBullet(page: Page, frame: FrameLocator): Promise<string> {
  const twoId = await pointIdOf(frame, 'li:nth-child(2)');
  await frame.locator('li', { hasText: 'Two' }).click();
  await waitForMsg(page, 'edit-start for the list', isType('start', '4'));
  // The click pointed at the li itself, not at the list unit around it.
  expect((await msgs(page)).find(isType('point'))).toMatchObject({ pointId: twoId, additive: false });
  await postFromParent(page, { type: 'tellr:edit-pointed', ids: [twoId] });
  await expect.poll(() => pointedOn(frame)).toEqual(asPointed([twoId]));
  return twoId;
}

test.describe('edit bridge: a pointed element inside the open box (Ask Tellr, X1)', () => {
  test('(a) with nothing typed, a click outside gives start and end, and no commit', async ({ page }) => {
    const frame = await mountBridge(page, POINT_FIXTURE, { points: true });
    await openListOnPointedBullet(page, frame);
    await clickOutsideUnits(frame);
    await waitForMsg(page, 'edit-end for the list', isType('end', '4'));
    await flush(page);
    expect(lifecycle(await msgs(page))).toEqual(['start:4', 'end:4']);
  });

  test('(b) after typing, the commit carries no data-tellr-pointed-on', async ({ page }) => {
    const frame = await mountBridge(page, POINT_FIXTURE, { points: true });
    await openListOnPointedBullet(page, frame);
    await page.keyboard.press('End');
    await page.keyboard.type('X');
    await expect(frame.locator('li')).toHaveText(['One', 'TwoX']);
    await clickOutsideUnits(frame);
    await waitForMsg(page, 'edit-end for the list', isType('end', '4'));

    const commit = (await msgs(page)).find(isType('commit', '4'));
    expect(commit, 'a commit for the list').toBeDefined();
    expect(commit!.html).toContain('TwoX');
    expect(commit!.html).not.toContain(POINTED_ON);
    // Exactly the unit's HTML with the outline attribute taken off every element in it.
    const expected = await frame.locator('ul').evaluate((ul, attr) => {
      const copy = ul.cloneNode(true) as Element;
      copy.querySelectorAll(`[${attr}]`).forEach((el) => el.removeAttribute(attr));
      return copy.innerHTML;
    }, POINTED_ON);
    expect(commit!.html).toBe(expected);
  });

  test('(c) after Escape, the reverted li still carries data-tellr-pointed-on', async ({ page }) => {
    const frame = await mountBridge(page, POINT_FIXTURE, { points: true });
    const twoId = await openListOnPointedBullet(page, frame);
    await page.keyboard.press('End');
    await page.keyboard.type('X');
    await expect(frame.locator('li')).toHaveText(['One', 'TwoX']);
    await page.keyboard.press('Escape');
    await waitForMsg(page, 'edit-end for the list', isType('end', '4'));
    await expect(frame.locator('li')).toHaveText(['One', 'Two']);
    await expect.poll(() => pointedOn(frame)).toEqual(asPointed([twoId]));
    expect(lifecycle(await msgs(page))).toEqual(['start:4', 'cancel:4', 'end:4']);
  });

  test('undo and redo keep the pointed li outlined, even when the step was recorded before the point', async ({ page }) => {
    const frame = await mountBridge(page, POINT_FIXTURE, { points: true });
    const twoId = await pointIdOf(frame, 'li:nth-child(2)');
    await frame.locator('li', { hasText: 'Two' }).click();
    await waitForMsg(page, 'edit-start for the list', isType('start', '4'));
    await page.keyboard.press('End');
    await page.keyboard.type('X');
    await expect(frame.locator('li')).toHaveText(['One', 'TwoX']);
    // Pointed after the typing, so the step undo returns to was recorded with no outline.
    await postFromParent(page, { type: 'tellr:edit-pointed', ids: [twoId] });
    await expect.poll(() => pointedOn(frame)).toEqual(asPointed([twoId]));

    await page.keyboard.press('ControlOrMeta+z');
    await expect(frame.locator('li')).toHaveText(['One', 'Two']);
    await expect.poll(() => pointedOn(frame)).toEqual(asPointed([twoId]));
    await page.keyboard.press('ControlOrMeta+Shift+z');
    await expect(frame.locator('li')).toHaveText(['One', 'TwoX']);
    await expect.poll(() => pointedOn(frame)).toEqual(asPointed([twoId]));
  });
});

// Final review I4 (fix F4 a): Enter and Add bullet copy the source li's attributes, its
// data-tellr-point included, so two bullets shared an id and a point at the new one was sent as
// its source. After any input in the open box the bridge takes the id (and the outline) off
// every element whose id an earlier element already carries. The new bullet then points at its
// nearest pointable ancestor, the list. Live DOM only: nothing else in a commit changes (X1).

/** Every data-tellr-point value two or more elements in the frame carry, sorted. */
async function sharedPointIds(frame: FrameLocator): Promise<string[]> {
  return frame.locator('body').evaluate(() => {
    const seen = new Map<string, number>();
    for (const el of Array.from(document.querySelectorAll('[data-tellr-point]'))) {
      const id = el.getAttribute('data-tellr-point')!;
      seen.set(id, (seen.get(id) ?? 0) + 1);
    }
    return Array.from(seen).filter(([, n]) => n > 1).map(([id]) => id).sort();
  });
}

test.describe('edit bridge: a bullet added in a pointed list carries no copied point id (Ask Tellr, I4)', () => {
  test('Enter in a pointed bullet: no two elements share a point id, the new li has none, and a point at it names the list', async ({ page }) => {
    const frame = await mountBridge(page, POINT_FIXTURE, { points: true });
    const ulId = await pointIdOf(frame, 'ul');
    const twoId = await openListOnPointedBullet(page, frame);
    await page.keyboard.press('End');
    await page.keyboard.press('Enter');
    await page.keyboard.type('Two and a half');
    await expect(frame.locator('li')).toHaveText(['One', 'Two', 'Two and a half']);

    await expect.poll(() => sharedPointIds(frame)).toEqual([]);
    expect(await frame.locator('li').nth(2).getAttribute('data-tellr-point')).toBeNull();
    expect(await frame.locator('li').nth(1).getAttribute('data-tellr-point')).toBe(twoId);
    // The source bullet keeps its outline; the new one has none.
    expect(await pointedOn(frame)).toEqual(asPointed([twoId]));

    // A click on the new bullet points at the list around it, and the box stays open.
    const from = (await msgs(page)).length;
    await frame.locator('li').nth(2).click();
    const { msg } = await waitForMsg(page, 'edit-point for the new bullet', isType('point'), from);
    expect(msg).toMatchObject({ pointId: ulId, additive: false });

    await clickOutsideUnits(frame);
    await waitForMsg(page, 'edit-end for the list', isType('end', '4'));
    const commit = (await msgs(page)).find(isType('commit', '4'));
    expect(commit, 'a commit for the list').toBeDefined();
    expect(commit!.html).toContain('Two and a half');
    expect(commit!.html).not.toContain(POINTED_ON);
    expect(commit!.html!.split(`data-tellr-point="${twoId}"`)).toHaveLength(2);
    // Exactly the unit's HTML with the outline attribute taken off (X1): nothing else differs.
    const expected = await frame.locator('ul').evaluate((ul, attr) => {
      const copy = ul.cloneNode(true) as Element;
      copy.querySelectorAll(`[${attr}]`).forEach((el) => el.removeAttribute(attr));
      return copy.innerHTML;
    }, POINTED_ON);
    expect(commit!.html).toBe(expected);
  });

  test('Add bullet in a pointed list: the new li has no point id and no id is shared', async ({ page }) => {
    const frame = await mountBridge(page, POINT_FIXTURE, { points: true });
    const oneId = await pointIdOf(frame, 'li:nth-child(1)');
    await frame.locator('li', { hasText: 'One' }).click();
    await waitForMsg(page, 'edit-start for the list', isType('start', '4'));
    const from = (await msgs(page)).length;
    await postFromParent(page, { type: 'tellr:edit-format', command: 'addBullet' });
    await expect(frame.locator('li')).toHaveText(['One', '', 'Two']);
    await waitForMsg(page, 'edit-selection after addBullet', isType('selection', '4'), from);

    await expect.poll(() => sharedPointIds(frame)).toEqual([]);
    expect(await frame.locator('li').nth(0).getAttribute('data-tellr-point')).toBe(oneId);
    expect(await frame.locator('li').nth(1).getAttribute('data-tellr-point')).toBeNull();

    await page.keyboard.type('New');
    await expect(frame.locator('li')).toHaveText(['One', 'New', 'Two']);
    expect(await sharedPointIds(frame)).toEqual([]);
  });
});

// ── layout mode (movable boxes, Task 5) ───────────────────────────────────────
//
// With tellr:edit-layout {enabled: true} from the page, a press on a box selects it and a drag
// moves it (live, through its `translate`); a click without a drag opens a text box after the
// release; a drag on the background draws a rectangle; edit-measure, edit-apply and edit-open
// serve the stage. Sources, in order of authority: the spec (§6.1–6.3, §6.6, §8), then
// PLAN-CORRECTIONS C5, C12, C13, C15–C18, C32, the Addendum (Task 3) frame-sync item and the
// Addendum (Task 4) "Owed by Task 5 (measurement)" item, then the task-5 brief (Step 1), then the
// Task 5 supervisor rulings L1–L17. Each test name ends with its sources.
//
// Harness notes:
//   - The frame sits at the page origin at scale 1, so a page coordinate is a slide px and a
//     screen px (L3). Presses are on whole px.
//   - Expected geometry is known from the fixture CSS or read from the frame's own boxes
//     (getBoundingClientRect is the ground truth). Harness checks on it come first, so a failure
//     after them is about the bridge.
//   - flush() moves the pointer, which would drag while a button is held. flushFromFrame() posts
//     a sentinel from inside the frame instead: everything the bridge posted before it has arrived
//     once it has (one window, in order). It also works with a box open, where the bridge does not
//     forward the wheel flush() relies on.

type Point = { x: number; y: number };
type Slide = { html: string; css: string };
type Edges = { left: number; top: number; right: number; bottom: number };
type MeasuredMsg = {
  pointId: string;
  rect: Rect;
  offset: { left: number; top: number };
  size: { width: number; height: number };
  margin: { top: number; right: number; bottom: number; left: number };
  border: { width: number; style: string };
  position: string;
  inFlow: boolean;
  translate: number[];
};

/** A tests/fixtures/hand_layout file (L17). */
function handFixture(name: string): string {
  return readFileSync(new URL(`../../../tests/fixtures/hand_layout/${name}`, import.meta.url), 'utf8');
}

const FLOW_ROW: Slide = { html: handFixture('flow_row.html'), css: handFixture('flow_row.css') };
const GANTT: Slide = { html: handFixture('gantt.html'), css: handFixture('gantt.css') };
const POSITIONED_SECTION: Slide = {
  html: handFixture('positioned_section.html'),
  css: handFixture('positioned_section.css'),
};

// flow_row's row holds, in order: card, chev, card, chev, card, darrow, card. The second card
// carries the deck's own inline `padding:12px`; the third holds img.ad-icon. The first card's
// left edge is the slide's 88 px padding, and the row's right edge 1280 - 88.
const CARD_1 = '.ad-row > .ad-card:nth-child(1)';
const CHEV_1 = '.ad-row > .ad-chev:nth-child(2)';
const CARD_2 = '.ad-row > .ad-card:nth-child(3)';
const CHEV_2 = '.ad-row > .ad-chev:nth-child(4)';
const CARD_3 = '.ad-row > .ad-card:nth-child(5)';
const CARD_4 = '.ad-row > .ad-card:nth-child(7)';
const CARD_2_STYLE = 'padding:12px';
const BODY_TEXT = 'Every step keeps its lineage, so a bad prediction traces back to the rows that caused it.';
const NOTE_TEXT = 'Timings are medians over the last 30 days.';

// gantt: the first bar, in `.gantt-track{position:relative}` under `.gantt-bar{position:absolute;
// top:50%;transform:translateY(-50%);height:22px}`, with the deck's inline left:0%.
const GANTT_BAR = '.gantt > .gantt-row:nth-child(2) .gantt-bar';
const GANTT_TRACK = '.gantt > .gantt-row:nth-child(2) > .gantt-track';

/**
 * Inline fixture for what the files lack (L17): a root with a border (C13), known margins, a
 * hand translate on an element, an inline <svg> with a translate (C12), a % translate (L10).
 * The root is 1280x720 at the origin (the frame contract), so its padding box is
 * {10, 10, 1260, 700} and its content starts at (50, 40).
 */
const MEASURE: Slide = {
  html:
    '<div class="slide"><div class="m-margins">Margins</div>' +
    '<div class="m-moved" style="translate: 13px -3px" data-tellr-hand="translate">Moved</div>' +
    '<div class="m-wrap"><svg class="m-icon" width="40" height="30" style="translate: 7px 5px">' +
    '<rect width="40" height="30" fill="#2563eb"></rect></svg></div>' +
    '<div class="m-pct">Percent</div></div>',
  css:
    '.slide{display:block;border:10px solid #333333;padding:30px 40px}' +
    '.m-margins{margin:7px 11px 13px 17px;height:20px}' +
    '.m-moved{width:120px;height:30px}' +
    '.m-wrap{position:relative;width:200px;height:60px;padding:5px;border:2px solid #999999}' +
    '.m-icon{display:block}' +
    '.m-pct{width:200px;height:40px;translate:10% 25%}',
};

/**
 * Inline fixture for the Addendum (Task 4) owed cases: a cell under a static table (its
 * offsetParent is the td, which does not contain an absolute copy) and a child of a transformed
 * box (the box is the containing block). The root has no border or padding, at the origin.
 */
const OWED: Slide = {
  html:
    '<div class="slide"><div class="o-tf"><div class="o-in">Inside</div></div>' +
    '<table class="o-table"><tbody><tr><td><div class="o-cell" style="translate: 4px 2px">Cell</div>' +
    '</td></tr></tbody></table></div>',
  css:
    '.slide{display:block}' +
    '.o-tf{transform:translateX(20px);padding:9px;margin-top:20px}' +
    '.o-in{height:20px}' +
    '.o-table{border-collapse:collapse;margin:30px 0 0 30px}' +
    '.o-table td{padding:6px}' +
    '.o-cell{width:100px;height:20px}',
};

/** A slide with no .slide: the root is <body> (L11). Its child is stretched by the frame contract. */
const BODY_ROOT: Slide = {
  html: '<div class="b-wrap"><div class="b-box">Box</div></div>',
  css: '.b-box{margin:12px;width:100px;height:40px}',
};

const ZERO_MARGIN = { top: 0, right: 0, bottom: 0, left: 0 };
const NO_BORDER = { width: 0, style: 'none' };
const FRAME_ROOT = { rect: { x: 0, y: 0, width: 1280, height: 720 }, positioned: true };

async function mountLayout(page: Page, slide: Slide): Promise<FrameLocator> {
  return mountBridge(page, slide.html, { points: true, css: slide.css, layout: true });
}

/** The same slide with layout mode left off. */
async function mountPlain(page: Page, slide: Slide): Promise<FrameLocator> {
  return mountBridge(page, slide.html, { points: true, css: slide.css });
}

function at(x: number, y: number): Point {
  return { x: Math.round(x), y: Math.round(y) };
}

function near(actual: number, expected: number, tolerance: number, what: string): void {
  expect(Math.abs(actual - expected), `${what}: got ${actual}, expected ${expected} (±${tolerance})`).toBeLessThanOrEqual(
    tolerance,
  );
}

/** A point in the element's own top-left padding, so a press there is on the element itself. */
async function paddingPoint(frame: FrameLocator, selector: string, inset = 8): Promise<Point> {
  const r = await rectOf(frame, selector);
  return at(r.x + inset, r.y + inset);
}

/** A point on `word` in the element's text: just inside its first letter, or at its middle. */
async function pointOnText(
  frame: FrameLocator,
  selector: string,
  word: string,
  where: 'start' | 'middle' = 'start',
): Promise<Point> {
  const p = await frame
    .locator(selector)
    .first()
    .evaluate(
      (el, { word, where }) => {
        const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
        for (let node = walker.nextNode(); node; node = walker.nextNode()) {
          const index = node.nodeValue!.indexOf(word);
          if (index < 0) continue;
          const range = document.createRange();
          range.setStart(node, index);
          range.setEnd(node, index + (where === 'start' ? 1 : word.length));
          const r = range.getBoundingClientRect();
          return { x: where === 'start' ? r.left + 1 : r.left + r.width / 2, y: r.top + r.height / 2 };
        }
        return null;
      },
      { word, where },
    );
  expect(p, `"${word}" is in the text of ${selector}`).not.toBeNull();
  return at(p!.x, p!.y);
}

/**
 * Harness check: a press at p lands on `selector`, that is the element under p, or the nearest
 * pointable around it, is that element (L4f's P). With null, on the slide background.
 */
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

/**
 * Presses at `from`, moves to `to` in `steps`, and releases there unless `release` is false.
 *
 * Alt is held for the press, the moves and the release, so snapping is off (Task 6, H6) and a
 * drag is the pure move or resize its numbers say (H9). `snap: true` drags without Alt, so it
 * snaps. With `release: false` Alt is released at the end with the button still down, so any
 * mousemove a test makes after this call snaps.
 */
async function drag(
  page: Page,
  from: Point,
  to: Point,
  opts: { steps?: number; release?: boolean; snap?: boolean } = {},
): Promise<void> {
  const alt = opts.snap !== true;
  if (alt) await page.keyboard.down('Alt');
  try {
    await page.mouse.move(from.x, from.y);
    await page.mouse.down();
    await page.mouse.move(to.x, to.y, { steps: opts.steps ?? 10 });
    if (opts.release !== false) await page.mouse.up();
  } finally {
    if (alt) await page.keyboard.up('Alt');
  }
}

/** Holds the keys (e.g. 'Shift', 'ControlOrMeta') for the mouse events in `body`. */
async function withKeys(page: Page, keys: string[], body: () => Promise<void>): Promise<void> {
  for (const key of keys) await page.keyboard.down(key);
  try {
    await body();
  } finally {
    for (const key of [...keys].reverse()) await page.keyboard.up(key);
  }
}

/** flush() that never moves the pointer and works with a box open (see the block header). */
async function flushFromFrame(page: Page, frame: FrameLocator): Promise<number> {
  const token = `frame-flush-${Math.random().toString(36).slice(2)}`;
  const from = (await msgs(page)).length;
  await frame
    .locator('body')
    .evaluate((_body, t) => window.parent.postMessage({ type: 'test:frame-flush', token: t }, '*'), token);
  return (
    await waitForMsg(page, 'the frame flush sentinel', (m) => m.type === 'test:frame-flush' && m.token === token, from)
  ).index;
}

async function computedOf(frame: FrameLocator, selector: string, property: string): Promise<string> {
  return frame
    .locator(selector)
    .first()
    .evaluate((el, p) => getComputedStyle(el).getPropertyValue(p), property);
}

async function selectedText(frame: FrameLocator): Promise<string> {
  return frame.locator('body').evaluate(() => getSelection()?.toString() ?? '');
}

function layoutChanges(all: Msg[]): Msg[] {
  return all.filter(isType('layout-change'));
}

async function editIdOf(frame: FrameLocator, selector: string): Promise<string> {
  const id = await frame.locator(selector).first().getAttribute('data-tellr-edit');
  expect(id, `${selector} should be an edit unit`).not.toBeNull();
  return id!;
}

/**
 * An edit-layout-change {kind: 'move'} holding exactly these items, in this order: each with its
 * element's point id, its box now (after the release) and exactly `{translate}` as its styles.
 */
async function expectMove(
  frame: FrameLocator,
  change: Msg,
  expected: Array<{ selector: string; translate: string }>,
): Promise<void> {
  expect(Object.keys(change).sort(), 'edit-layout-change keys').toEqual(['items', 'kind', 'type']);
  expect(change.kind, 'edit-layout-change kind').toBe('move');
  const items = change.items as Array<Record<string, unknown>>;
  const ids: string[] = [];
  for (const e of expected) ids.push(await pointIdOf(frame, e.selector));
  expect(items.map((item) => item.pointId), 'the moved elements, in order').toEqual(ids);
  for (const [i, e] of expected.entries()) {
    expect(Object.keys(items[i]).sort(), `${e.selector}: item keys`).toEqual(['pointId', 'rect', 'styles']);
    expect(items[i].styles, `${e.selector}: styles`).toEqual({ translate: e.translate });
    expectRect(items[i].rect, await rectOf(frame, e.selector), `${e.selector} after the release`);
  }
}

/** Posts edit-measure from the page and returns the frame's edit-measured with that seq. */
async function measure(page: Page, seq: number, ids: string[]): Promise<Msg> {
  const from = (await msgs(page)).length;
  await postFromParent(page, { type: 'tellr:edit-measure', seq, ids });
  return (await waitForMsg(page, `edit-measured with seq ${seq}`, (m) => isType('measured')(m) && m.seq === seq, from))
    .msg;
}

/** One Measured, field by field. Offsets and sizes allow the integer rounding of offset*. */
function expectMeasured(actual: unknown, expected: MeasuredMsg, what: string): void {
  const m = actual as MeasuredMsg;
  expect(Object.keys(m).sort(), `${what}: keys`).toEqual(
    ['border', 'inFlow', 'margin', 'offset', 'pointId', 'position', 'rect', 'size', 'translate'],
  );
  expect(m.pointId, `${what}: pointId`).toBe(expected.pointId);
  expectRect(m.rect, expected.rect, what);
  expect(Object.keys(m.offset).sort(), `${what}: offset keys`).toEqual(['left', 'top']);
  near(m.offset.left, expected.offset.left, 0.75, `${what}: offset.left`);
  near(m.offset.top, expected.offset.top, 0.75, `${what}: offset.top`);
  expect(Object.keys(m.size).sort(), `${what}: size keys`).toEqual(['height', 'width']);
  near(m.size.width, expected.size.width, 0.75, `${what}: size.width`);
  near(m.size.height, expected.size.height, 0.75, `${what}: size.height`);
  expect(m.margin, `${what}: margin`).toEqual(expected.margin);
  expect(Object.keys(m.border).sort(), `${what}: border keys`).toEqual(['style', 'width']);
  near(m.border.width, expected.border.width, 0.01, `${what}: border.width`);
  expect(m.border.style, `${what}: border.style`).toBe(expected.border.style);
  expect(m.position, `${what}: position`).toBe(expected.position);
  expect(m.inFlow, `${what}: inFlow`).toBe(expected.inFlow);
  expect(m.translate, `${what}: translate`).toHaveLength(2);
  near(m.translate[0], expected.translate[0], 0.01, `${what}: translate[0]`);
  near(m.translate[1], expected.translate[1], 0.01, `${what}: translate[1]`);
}

/**
 * L7's containment rule applied to the frame's own boxes: the point ids of the pointables wholly
 * inside `r` (edges inclusive) with no pointable ancestor also wholly inside, in document order.
 * The tests also pin what this gives by hand, so it is a check on the fixture geometry.
 */
async function outermostInside(frame: FrameLocator, r: Edges): Promise<string[]> {
  return frame.locator('body').evaluate((_body, r) => {
    const inside = (el: Element) => {
      if (el.getClientRects().length === 0) return false;
      const b = el.getBoundingClientRect();
      return b.left >= r.left && b.top >= r.top && b.right <= r.right && b.bottom <= r.bottom;
    };
    const all = Array.from(document.querySelectorAll('[data-tellr-point]'));
    return all
      .filter((el) => inside(el) && !all.some((a) => a !== el && a.contains(el) && inside(a)))
      .map((el) => el.getAttribute('data-tellr-point')!);
  }, r);
}

async function slideAttr(frame: FrameLocator, selector: string, name: string): Promise<string | null> {
  return frame.locator(selector).first().evaluate((el, n) => el.getAttribute(n), name);
}

test.describe('edit bridge: layout mode (movable boxes, Task 5)', () => {
  // ── moving ──

  test('drags a box by 100 px (brief Step 1, L4f, L6, C5)', async ({ page }) => {
    const frame = await mountLayout(page, FLOW_ROW);
    const cardId = await pointIdOf(frame, CARD_1);
    const before = await rectOf(frame, CARD_1);
    const press = await paddingPoint(frame, CARD_1);
    await expectPressOn(frame, press, CARD_1);
    expect(await slideAttr(frame, CARD_1, 'style')).toBeNull();
    const from = (await msgs(page)).length;

    await drag(page, press, at(press.x + 100, press.y));
    const { msg: change } = await waitForMsg(page, 'edit-layout-change for the card', isType('layout-change'), from);
    // C5: the posted value is the canonical string the bridge computed.
    await expectMove(frame, change, [{ selector: CARD_1, translate: '100px 0px' }]);
    // L6: the card keeps its live position, moved by exactly 100 through `translate`.
    const after = await rectOf(frame, CARD_1);
    near(after.x, before.x + 100, 0.01, 'the card x after the drag');
    near(after.y, before.y, 0.01, 'the card y after the drag');
    expect(await computedOf(frame, CARD_1, 'translate')).toMatch(/^100px( 0px)?$/);
    expect(await computedOf(frame, CARD_1, 'transform')).toBe('none');

    await flush(page);
    const posted = (await msgs(page)).slice(from);
    expect(layoutChanges(posted)).toHaveLength(1);
    // The press posted its plain edit-point (L4); nothing opened, committed or ended.
    expect(withPoints(posted)).toEqual([`point:${cardId}`]);
    const point = posted.find(isType('point'))!;
    expect(point).toMatchObject({ pointId: cardId, additive: false });
    expectRect(point.rect, before, 'the pressed card');
    expect(await editables(frame)).toEqual([]);
  });

  test('a drag past the frame edge stops at the edge (L6)', async ({ page }) => {
    const frame = await mountLayout(page, FLOW_ROW);
    const first = await rectOf(frame, CARD_1);
    const last = await rectOf(frame, CARD_4);
    const footer = await rectOf(frame, '.footer');
    // Harness: flow_row.css puts these edges 88 px from the left and right and 28 px from the
    // bottom of the 1280x720 frame.
    near(first.x, 88, 0.01, 'the first card left edge');
    near(last.x + last.width, 1192, 0.05, 'the last card right edge');
    near(footer.y + footer.height, 692, 0.01, 'the footer bottom edge');

    // 150 px left from the first card's right padding: it stops at the left edge.
    let from = (await msgs(page)).length;
    const leftPress = at(first.x + first.width - 10, first.y + 8);
    await expectPressOn(frame, leftPress, CARD_1);
    await drag(page, leftPress, at(leftPress.x - 150, leftPress.y));
    let { msg } = await waitForMsg(page, 'edit-layout-change for the first card', isType('layout-change'), from);
    await expectMove(frame, msg, [{ selector: CARD_1, translate: '-88px 0px' }]);
    near((await rectOf(frame, CARD_1)).x, 0, 0.01, 'the first card at the left edge');

    // 150 px right from the last card: it stops at the right edge.
    from = (await msgs(page)).length;
    const rightPress = at(last.x + 10, last.y + 8);
    await expectPressOn(frame, rightPress, CARD_4);
    await drag(page, rightPress, at(rightPress.x + 150, rightPress.y));
    ({ msg } = await waitForMsg(page, 'edit-layout-change for the last card', isType('layout-change'), from));
    await expectMove(frame, msg, [{ selector: CARD_4, translate: '88px 0px' }]);
    const lastAfter = await rectOf(frame, CARD_4);
    near(lastAfter.x + lastAfter.width, 1280, 0.5, 'the last card at the right edge');

    // 30 px down from the footer's text (a text box): it stops at the bottom edge, and opens no box.
    from = (await msgs(page)).length;
    const downPress = await pointOnText(frame, '.footer', 'Meridian');
    await expectPressOn(frame, downPress, '.footer');
    await drag(page, downPress, at(downPress.x, downPress.y + 30));
    ({ msg } = await waitForMsg(page, 'edit-layout-change for the footer', isType('layout-change'), from));
    await expectMove(frame, msg, [{ selector: '.footer', translate: '0px 28px' }]);
    const footerAfter = await rectOf(frame, '.footer');
    near(footerAfter.y + footerAfter.height, 720, 0.01, 'the footer at the bottom edge');
    await flush(page);
    expect(lifecycle(await msgs(page))).toEqual([]);
  });

  test('moves the pointed set together (brief Step 1, L5)', async ({ page }) => {
    const frame = await mountLayout(page, FLOW_ROW);
    const firstId = await pointIdOf(frame, CARD_1);
    const thirdId = await pointIdOf(frame, CARD_3);
    const firstBefore = await rectOf(frame, CARD_1);
    const thirdBefore = await rectOf(frame, CARD_3);

    // ⌘/Ctrl-click both: additive points, no box and no move (L4d).
    let from = (await msgs(page)).length;
    for (const selector of [CARD_1, CARD_3]) {
      const p = await paddingPoint(frame, selector);
      await expectPressOn(frame, p, selector);
      await withKeys(page, ['ControlOrMeta'], () => page.mouse.click(p.x, p.y));
    }
    await flush(page);
    const clicks = (await msgs(page)).slice(from);
    expect(clicks.filter(isType('point')).map((m) => [m.pointId, m.additive])).toEqual([
      [firstId, true],
      [thirdId, true],
    ]);
    expect(layoutChanges(clicks)).toEqual([]);
    expect(lifecycle(clicks)).toEqual([]);
    // The stage answers with the pointed set (listed last first, as a stage may keep it).
    await postFromParent(page, { type: 'tellr:edit-pointed', ids: [thirdId, firstId] });
    await expect.poll(() => pointedOn(frame)).toEqual(asPointed([firstId, thirdId]));

    // One drag of the third card moves both by the same amount, in document order.
    from = (await msgs(page)).length;
    const press = await paddingPoint(frame, CARD_3);
    await drag(page, press, at(press.x + 100, press.y), { release: false });
    // L5: the stage's answer to the press, arriving mid-gesture, changes the outlines, never the
    // targets.
    await postFromParentAndSettle(page, frame, [{ type: 'tellr:edit-pointed', ids: [thirdId] }]);
    await page.mouse.up();
    const { msg } = await waitForMsg(page, 'edit-layout-change for the pointed set', isType('layout-change'), from);
    await expectMove(frame, msg, [
      { selector: CARD_1, translate: '100px 0px' },
      { selector: CARD_3, translate: '100px 0px' },
    ]);
    near((await rectOf(frame, CARD_1)).x, firstBefore.x + 100, 0.01, 'the first card moved with the third');
    near((await rectOf(frame, CARD_3)).x, thirdBefore.x + 100, 0.01, 'the third card');
    expect(await pointedOn(frame)).toEqual(asPointed([thirdId]));
  });

  test('a drag outside the pointed set moves that element alone; a press inside a pointed element moves the set; nested targets keep only the outermost (brief, L5, L6)', async ({ page }) => {
    const frame = await mountLayout(page, FLOW_ROW);
    const firstId = await pointIdOf(frame, CARD_1);
    const thirdId = await pointIdOf(frame, CARD_3);
    const titleId = await pointIdOf(frame, `${CARD_1} > .ad-card-title`);
    await postFromParent(page, { type: 'tellr:edit-pointed', ids: [firstId, thirdId] });
    await expect.poll(() => pointedOn(frame)).toEqual(asPointed([firstId, thirdId]));

    // The second card is not pointed: it moves alone.
    let from = (await msgs(page)).length;
    const second = await paddingPoint(frame, CARD_2);
    await drag(page, second, at(second.x + 40, second.y));
    let { msg } = await waitForMsg(page, 'edit-layout-change for the second card', isType('layout-change'), from);
    await expectMove(frame, msg, [{ selector: CARD_2, translate: '40px 0px' }]);

    // A press on the first card's title text: the card around it is pointed, so the set moves,
    // and the title is not a target of its own. No box opens.
    from = (await msgs(page)).length;
    const onTitle = await pointOnText(frame, `${CARD_1} > .ad-card-title`, 'Ingest');
    await expectPressOn(frame, onTitle, `${CARD_1} > .ad-card-title`);
    await drag(page, onTitle, at(onTitle.x + 20, onTitle.y));
    ({ msg } = await waitForMsg(page, 'edit-layout-change for the set', isType('layout-change'), from));
    await expectMove(frame, msg, [
      { selector: CARD_1, translate: '20px 0px' },
      { selector: CARD_3, translate: '20px 0px' },
    ]);

    // Pointed: the first card and its own title. Only the card moves, and from where it is (t0).
    await postFromParent(page, { type: 'tellr:edit-pointed', ids: [titleId, firstId] });
    await expect.poll(() => pointedOn(frame)).toEqual(asPointed([firstId, titleId]));
    from = (await msgs(page)).length;
    const first = await paddingPoint(frame, CARD_1);
    await drag(page, first, at(first.x + 30, first.y));
    ({ msg } = await waitForMsg(page, 'edit-layout-change for the first card', isType('layout-change'), from));
    await expectMove(frame, msg, [{ selector: CARD_1, translate: '50px 0px' }]);
    await flush(page);
    expect(lifecycle(await msgs(page))).toEqual([]);
  });

  test('a drag adds to the translate the element already has, in px or in % (L6, L10)', async ({ page }) => {
    const frame = await mountLayout(page, MEASURE);
    // Harness: .m-moved carries the hand translate 13px -3px; .m-pct the deck's 10% 25% of
    // its 200x40 box, which is 20px 10px.
    expect(await computedOf(frame, '.m-moved', 'translate')).toBe('13px -3px');
    expect(await computedOf(frame, '.m-pct', 'translate')).toBe('10% 25%');

    let from = (await msgs(page)).length;
    const moved = await pointOnText(frame, '.m-moved', 'Moved');
    await drag(page, moved, at(moved.x + 30, moved.y + 5));
    let { msg } = await waitForMsg(page, 'edit-layout-change for .m-moved', isType('layout-change'), from);
    await expectMove(frame, msg, [{ selector: '.m-moved', translate: '43px 2px' }]);

    from = (await msgs(page)).length;
    const pct = await pointOnText(frame, '.m-pct', 'Percent');
    await drag(page, pct, at(pct.x + 30, pct.y + 5));
    ({ msg } = await waitForMsg(page, 'edit-layout-change for .m-pct', isType('layout-change'), from));
    await expectMove(frame, msg, [{ selector: '.m-pct', translate: '50px 15px' }]);
  });

  test("keeps the deck's own transform when moved (brief Step 1, Review Focus 1, L6)", async ({ page }) => {
    const frame = await mountLayout(page, GANTT);
    const before = await rectOf(frame, GANTT_BAR);
    // Harness: the deck's translateY(-50%) of the 22 px bar, and no translate yet.
    expect(await computedOf(frame, GANTT_BAR, 'transform')).toBe('matrix(1, 0, 0, 1, 0, -11)');
    expect(await computedOf(frame, GANTT_BAR, 'translate')).toBe('none');
    const press = await pointOnText(frame, GANTT_BAR, 'Migration', 'middle');
    await expectPressOn(frame, press, GANTT_BAR);
    const from = (await msgs(page)).length;

    await drag(page, press, at(press.x + 100, press.y + 20));
    const { msg } = await waitForMsg(page, 'edit-layout-change for the bar', isType('layout-change'), from);
    await expectMove(frame, msg, [{ selector: GANTT_BAR, translate: '100px 20px' }]);
    expect(await computedOf(frame, GANTT_BAR, 'transform')).toBe('matrix(1, 0, 0, 1, 0, -11)');
    expect(await computedOf(frame, GANTT_BAR, 'translate')).toBe('100px 20px');
    const after = await rectOf(frame, GANTT_BAR);
    near(after.x, before.x + 100, 0.01, 'the bar x');
    near(after.y, before.y + 20, 0.01, 'the bar y');
    await flush(page);
    expect(lifecycle(await msgs(page))).toEqual([]); // the bar is a text box; a drag opens none
  });

  test('a drag on text does not open a box (brief Step 1, L4f)', async ({ page }) => {
    const frame = await mountLayout(page, FLOW_ROW);
    const press = await pointOnText(frame, '.ad-note', 'medians');
    await expectPressOn(frame, press, '.ad-note');
    const from = (await msgs(page)).length;
    await drag(page, press, at(press.x + 40, press.y + 20));
    const { msg } = await waitForMsg(page, 'edit-layout-change for the note', isType('layout-change'), from);
    await expectMove(frame, msg, [{ selector: '.ad-note', translate: '40px 20px' }]);
    await flush(page);
    expect(lifecycle((await msgs(page)).slice(from))).toEqual([]);
    expect(await editables(frame)).toEqual([]);
    expect(await selectedText(frame)).toBe(''); // the press selected no text either
  });

  test('dragging an image moves it, and never starts a native image drag (L4)', async ({ page }) => {
    const frame = await mountLayout(page, FLOW_ROW);
    const img = await rectOf(frame, '.ad-icon');
    const press = at(img.x + img.width / 2, img.y + img.height / 2);
    await expectPressOn(frame, press, '.ad-icon');
    // L4: in layout mode a dragstart outside the open box is default-prevented.
    const notPrevented = await frame
      .locator('.ad-icon')
      .evaluate((el) => el.dispatchEvent(new DragEvent('dragstart', { bubbles: true, cancelable: true })));
    expect(notPrevented, 'dispatchEvent returns false once a dragstart is default-prevented').toBe(false);

    await recordDefaultPrevented(frame, ['dragstart']);
    const from = (await msgs(page)).length;
    await drag(page, press, at(press.x + 60, press.y));
    const { msg } = await waitForMsg(page, 'edit-layout-change for the image', isType('layout-change'), from);
    await expectMove(frame, msg, [{ selector: '.ad-icon', translate: '60px 0px' }]);
    expect((await prevented(frame)).filter(([, , wasPrevented]) => !wasPrevented)).toEqual([]);
  });

  test("a slide script never sees a drag as a click (L4)", async ({ page }) => {
    const frame = await mountLayout(page, FLOW_ROW);
    // The slide's own script listens for clicks on a card and on the slide.
    await frame.locator('body').evaluate((_body, selector) => {
      const w = window as unknown as { __clicks: string[] };
      w.__clicks = [];
      document.querySelector(selector)!.addEventListener('click', () => w.__clicks.push('card'));
      document.querySelector('.slide')!.addEventListener('click', () => w.__clicks.push('slide'));
    }, CARD_1);
    const clicks = () =>
      frame.locator('body').evaluate(() => (window as unknown as { __clicks: string[] }).__clicks.slice());

    let from = (await msgs(page)).length;
    const press = await paddingPoint(frame, CARD_1);
    await drag(page, press, at(press.x + 50, press.y));
    await waitForMsg(page, 'edit-layout-change for the card', isType('layout-change'), from);
    from = (await msgs(page)).length;
    const row = await rectOf(frame, '.ad-row');
    await drag(page, at(60, row.y - 10), at(1212, row.y + row.height + 10));
    await waitForMsg(page, 'edit-marquee', isType('marquee'), from);
    await flush(page);
    expect(await clicks()).toEqual([]);

    // Control: a click with no drag still reaches the slide's script.
    const card = await paddingPoint(frame, CARD_1);
    await page.mouse.click(card.x, card.y);
    await expect.poll(clicks).toEqual(['card', 'slide']);
  });

  test('a drag starts after 4 screen px from the press, which is 8 slide px at scale 0.5 (L3, L2)', async ({ page }) => {
    const frame = await mountLayout(page, FLOW_ROW);
    const before = await rectOf(frame, CARD_1);
    const press = await paddingPoint(frame, CARD_1);

    // 3 px: a click. Nothing moves and no move is posted.
    let from = (await msgs(page)).length;
    await drag(page, press, at(press.x + 3, press.y), { steps: 3 });
    await flush(page);
    expect(layoutChanges((await msgs(page)).slice(from))).toEqual([]);
    expect(await slideAttr(frame, CARD_1, 'style')).toBeNull();
    expectRect(await rectOf(frame, CARD_1), before, 'card 1 after a 3 px press');

    // 3 px across and 3 px down is 4.24 px from the press (Euclidean): a move.
    from = (await msgs(page)).length;
    await drag(page, press, at(press.x + 3, press.y + 3), { steps: 3 });
    let { msg } = await waitForMsg(page, 'edit-layout-change after a 3+3 px drag', isType('layout-change'), from);
    await expectMove(frame, msg, [{ selector: CARD_1, translate: '3px 3px' }]);

    // Scale 0.5 (a repeat enabled: true updates it): 6 slide px is 3 screen px, a click.
    await postFromParentAndSettle(page, frame, [{ ...LAYOUT_ON, scale: 0.5 }]);
    const moved = await paddingPoint(frame, CARD_1);
    from = (await msgs(page)).length;
    await drag(page, moved, at(moved.x + 6, moved.y), { steps: 6 });
    await flush(page);
    expect(layoutChanges((await msgs(page)).slice(from))).toEqual([]);

    // Back at scale 1, the same 6 px is a move.
    await postFromParentAndSettle(page, frame, [LAYOUT_ON]);
    from = (await msgs(page)).length;
    await drag(page, moved, at(moved.x + 6, moved.y), { steps: 6 });
    ({ msg } = await waitForMsg(page, 'edit-layout-change after a 6 px drag at scale 1', isType('layout-change'), from));
    await expectMove(frame, msg, [{ selector: CARD_1, translate: '9px 3px' }]);
  });

  test('a drag brought back to where it started restores the element exactly and posts nothing (L6)', async ({ page }) => {
    const frame = await mountLayout(page, FLOW_ROW);
    expect(await slideAttr(frame, CARD_2, 'style')).toBe(CARD_2_STYLE);
    const before = await rectOf(frame, CARD_2);
    const press = await paddingPoint(frame, CARD_2);
    const from = (await msgs(page)).length;
    await drag(page, press, at(press.x + 50, press.y + 10), { release: false });
    near((await rectOf(frame, CARD_2)).x, before.x + 50, 0.01, 'the card follows the pointer');
    await page.mouse.move(press.x, press.y, { steps: 5 });
    await page.mouse.up();
    await flush(page);
    expect(layoutChanges((await msgs(page)).slice(from))).toEqual([]);
    // The snapshot, byte for byte: not a CSSOM reserialisation such as "padding: 12px; translate: 0px;".
    expect(await slideAttr(frame, CARD_2, 'style')).toBe(CARD_2_STYLE);
    expectRect(await rectOf(frame, CARD_2), before, 'card 2 after the round trip');
  });

  test('switching layout mode off mid-drag restores the element and posts nothing (brief Step 1, spec §6.1, L8)', async ({ page }) => {
    const frame = await mountLayout(page, FLOW_ROW);
    // One element with a style attribute of its own (the deck's padding:12px), one with none.
    const cases = [
      { selector: CARD_2, style: CARD_2_STYLE as string | null, press: await paddingPoint(frame, CARD_2) },
      { selector: '.ad-note', style: null, press: await pointOnText(frame, '.ad-note', 'medians') },
    ];
    for (const c of cases) {
      expect(await slideAttr(frame, c.selector, 'style'), `${c.selector}: style before`).toBe(c.style);
      await expectPressOn(frame, c.press, c.selector);
      const before = await rectOf(frame, c.selector);
      const from = (await msgs(page)).length;
      await drag(page, c.press, at(c.press.x + 60, c.press.y + 10), { release: false });
      near((await rectOf(frame, c.selector)).x, before.x + 60, 0.01, `${c.selector} follows the pointer`);

      await postFromParentAndSettle(page, frame, [LAYOUT_OFF]);
      // Exactly as before: the attribute text (or no attribute at all), and the box.
      expect(await slideAttr(frame, c.selector, 'style'), `${c.selector}: style after the cancel`).toBe(c.style);
      expectRect(await rectOf(frame, c.selector), before, `${c.selector} after the cancel`);
      await expect(frame.locator('[data-tellr-overlay]')).toHaveCount(0);

      await page.mouse.up(); // the coming release does nothing
      await flush(page);
      const posted = (await msgs(page)).slice(from);
      expect(layoutChanges(posted), `${c.selector}: no edit-layout-change`).toEqual([]);
      expect(lifecycle(posted), `${c.selector}: no box opened`).toEqual([]);
      expect(await editables(frame)).toEqual([]);
      expect(await slideAttr(frame, c.selector, 'style'), `${c.selector}: style after the release`).toBe(c.style);
      await postFromParentAndSettle(page, frame, [LAYOUT_ON]);
    }
  });

  // ── clicks, text and keys ──

  test('click without drag opens the box after release, caret at the click (brief Step 1, L4f)', async ({ page }) => {
    const frame = await mountLayout(page, FLOW_ROW);
    const unit = await editIdOf(frame, '.ad-body');
    const bodyId = await pointIdOf(frame, '.ad-body');
    const p = await pointOnText(frame, '.ad-body', 'prediction');
    await expectPressOn(frame, p, '.ad-body');
    await page.mouse.move(p.x, p.y);
    const from = (await msgs(page)).length;

    await page.mouse.down();
    await flushFromFrame(page, frame);
    const pressed = (await msgs(page)).slice(from);
    expect(pressed.filter(isType('start')), 'no box opens on the press').toEqual([]);
    expect(withPoints(pressed)).toEqual([`point:${bodyId}`]);
    expect(await editables(frame)).toEqual([]);

    await page.mouse.up();
    await waitForMsg(page, 'edit-start for the p after the release', isType('start', unit), from);
    await expect(frame.locator('.ad-body')).toBeFocused();
    await page.keyboard.type('X');
    await expect.poll(() => innerHtml(frame, '.ad-body')).toBe(BODY_TEXT.replace('prediction', 'Xprediction'));
    await flushFromFrame(page, frame);
    expect(layoutChanges(await msgs(page))).toEqual([]);
  });

  test('double-click selects a word (brief Step 1, C32)', async ({ page }) => {
    const frame = await mountLayout(page, FLOW_ROW);
    const unit = await editIdOf(frame, '.ad-body');
    const word = await pointOnText(frame, '.ad-body', 'lineage', 'middle');
    await page.mouse.dblclick(word.x, word.y);
    await waitForMsg(page, 'edit-start for the p', isType('start', unit));
    await expect(frame.locator('.ad-body')).toHaveAttribute('contenteditable', 'true');
    await expect.poll(() => selectedText(frame)).toBe('lineage');
    await flushFromFrame(page, frame);
    const all = await msgs(page);
    expect(lifecycle(all)).toEqual([`start:${unit}`]); // one box, opened once
    expect(layoutChanges(all)).toEqual([]);
  });

  test('shift-click is additive outside the open box and extends the text selection inside it (brief Step 1, C16, L4c, L4d)', async ({ page }) => {
    const frame = await mountLayout(page, FLOW_ROW);
    const unit = await editIdOf(frame, '.ad-body');
    const bodyId = await pointIdOf(frame, '.ad-body');
    const cardId = await pointIdOf(frame, CARD_1);
    const caret = await pointOnText(frame, '.ad-body', 'prediction');
    await page.mouse.click(caret.x, caret.y);
    await waitForMsg(page, 'edit-start for the p', isType('start', unit));
    await expect(frame.locator('.ad-body')).toBeFocused();

    // Inside the open box: a plain point, and the browser extends the selection to the click.
    let from = (await msgs(page)).length;
    const to = await pointOnText(frame, '.ad-body', 'traces');
    await withKeys(page, ['Shift'], () => page.mouse.click(to.x, to.y));
    await expect.poll(() => selectedText(frame)).toBe('prediction ');
    const { msg: inside } = await waitForMsg(page, 'edit-point for the shift-click inside', isType('point'), from);
    expect(inside).toMatchObject({ pointId: bodyId, additive: false });
    expect(await editables(frame)).toEqual(['p=true']);

    // Outside it: additive; the box closes (nothing typed, so no commit) and none opens.
    from = (await msgs(page)).length;
    const card = await paddingPoint(frame, CARD_1);
    await withKeys(page, ['Shift'], () => page.mouse.click(card.x, card.y));
    await waitForMsg(page, 'edit-end for the p', isType('end', unit), from);
    await flush(page);
    let after = (await msgs(page)).slice(from);
    expect(withPoints(after)).toEqual([`point:${cardId}`, `end:${unit}`]);
    expect(after.find(isType('point'))).toMatchObject({ pointId: cardId, additive: true });
    expect(await editables(frame)).toEqual([]);

    // A Shift press never starts a move (L4d).
    const before = await rectOf(frame, CARD_1);
    from = (await msgs(page)).length;
    await withKeys(page, ['Shift'], () => drag(page, card, at(card.x + 80, card.y)));
    await flush(page);
    after = (await msgs(page)).slice(from);
    expect(layoutChanges(after)).toEqual([]);
    expect(after.filter(isType('point')).map((m) => m.additive)).toEqual([true]);
    expectRect(await rectOf(frame, CARD_1), before, 'card 1 after a Shift drag');
  });

  test('ctrl-click prevents the context menu (brief Step 1, L14)', async ({ page }) => {
    const frame = await mountLayout(page, FLOW_ROW);
    await recordDefaultPrevented(frame, ['contextmenu']);
    const card = await paddingPoint(frame, CARD_1);
    // Ctrl-click opens the context menu on macOS (Chrome fires contextmenu for it there); Ctrl
    // with the right button fires it on every platform.
    await withKeys(page, ['Control'], async () => {
      await page.mouse.click(card.x, card.y);
      await page.mouse.click(card.x, card.y, { button: 'right' });
    });
    await expect.poll(async () => (await prevented(frame)).length).toBeGreaterThan(0);
    expect((await prevented(frame)).every(([type, , wasPrevented]) => type === 'contextmenu' && wasPrevented)).toBe(
      true,
    );
    const ctrlMenus = (await prevented(frame)).length;

    // A plain right-click in an open box keeps the browser's menu (L14), and the box stays open.
    const unit = await editIdOf(frame, '.ad-body');
    const word = await pointOnText(frame, '.ad-body', 'lineage', 'middle');
    await page.mouse.click(word.x, word.y);
    await waitForMsg(page, 'edit-start for the p', isType('start', unit));
    await page.mouse.click(word.x, word.y, { button: 'right' });
    await expect.poll(async () => (await prevented(frame)).length).toBe(ctrlMenus + 1);
    expect((await prevented(frame))[ctrlMenus]).toEqual(['contextmenu', '', false]);
    expect(await editables(frame)).toEqual(['p=true']);
  });

  test('with no box open, layout mode also default-prevents Delete, Backspace and ⌘/Ctrl+D, and still forwards every key (L14)', async ({ page }) => {
    const frame = await mountLayout(page, FLOW_ROW);
    // The frame needs focus with no box open: open a box with a click, then Escape.
    const unit = await editIdOf(frame, '.ad-note');
    const p = await pointOnText(frame, '.ad-note', 'medians');
    await page.mouse.click(p.x, p.y);
    await waitForMsg(page, 'edit-start for the note', isType('start', unit));
    await expect(frame.locator('.ad-note')).toBeFocused();
    await page.keyboard.press('Escape');
    await waitForMsg(page, 'edit-end for the note', isType('end', unit));

    await recordDefaultPrevented(frame, ['keydown']);
    const pressKeys = async (keys: Array<{ press: string; key: string }>) => {
      for (const { press, key } of keys) {
        const from = (await msgs(page)).length;
        await page.keyboard.press(press);
        await waitForMsg(page, `edit-key for ${press}`, (m) => isType('key')(m) && m.key === key, from);
      }
    };
    // A chord's own modifier keydowns ('Control', 'Shift', ...) are recorded too; leave them out.
    const MODIFIERS = ['Control', 'Meta', 'Shift', 'Alt'];
    const keydowns = async () =>
      (await prevented(frame))
        .filter(([, key]) => !MODIFIERS.includes(key))
        .map(([, key, wasPrevented]) => [key, wasPrevented]);
    const on = [
      { press: 'Delete', key: 'Delete', prevented: true },
      { press: 'Backspace', key: 'Backspace', prevented: true },
      { press: 'Control+d', key: 'd', prevented: true },
      { press: 'Meta+d', key: 'd', prevented: true },
      { press: 'Control+Shift+D', key: 'D', prevented: true },
      { press: 'ArrowLeft', key: 'ArrowLeft', prevented: true }, // NAV_KEYS, as today
      { press: 'd', key: 'd', prevented: false },
      { press: 'Shift+D', key: 'D', prevented: false },
      { press: 'a', key: 'a', prevented: false },
    ];
    await pressKeys(on);
    expect(await keydowns()).toEqual(on.map(({ key, prevented: p }) => [key, p]));

    // Layout mode off: the keys behave as today (only NAV_KEYS are default-prevented).
    await postFromParentAndSettle(page, frame, [LAYOUT_OFF]);
    const seen = (await keydowns()).length;
    const off = [
      { press: 'Delete', key: 'Delete', prevented: false },
      { press: 'Backspace', key: 'Backspace', prevented: false },
      { press: 'Control+d', key: 'd', prevented: false },
      { press: 'Meta+d', key: 'd', prevented: false },
      { press: 'ArrowLeft', key: 'ArrowLeft', prevented: true },
    ];
    await pressKeys(off);
    expect((await keydowns()).slice(seen)).toEqual(off.map(({ key, prevented: p }) => [key, p]));
  });

  test('the open box has a 6 px grab band that moves it, committing it first (brief, L4b, L9)', async ({ page }) => {
    const frame = await mountLayout(page, FLOW_ROW);
    const unit = await editIdOf(frame, '.ad-body');
    const bodyId = await pointIdOf(frame, '.ad-body');
    const calloutId = await pointIdOf(frame, '.ad-callout');
    const caret = await pointOnText(frame, '.ad-body', 'prediction');
    await page.mouse.click(caret.x, caret.y);
    await waitForMsg(page, 'edit-start for the p', isType('start', unit));
    await expect(frame.locator('.ad-body')).toBeFocused();
    await page.keyboard.type('Z');
    await expect.poll(() => innerHtml(frame, '.ad-body')).toContain('Zprediction');

    // L9: while the box is open, the overlay holds the band's four strips.
    const overlay = frame.locator('body > [data-tellr-overlay]');
    await expect(overlay).toHaveCount(1);
    await expect(overlay.locator('[data-tellr-band]')).toHaveCount(4);
    const box = await rectOf(frame, '.ad-body');
    const onBand = at(box.x + box.width / 2, box.y - 3);
    const hit = await frame.locator('body').evaluate((_body, p) => {
      const top = document.elementFromPoint(p.x, p.y);
      const below = document.elementsFromPoint(p.x, p.y).find((el) => el.hasAttribute('data-tellr-point'));
      return { band: !!top && top.hasAttribute('data-tellr-band'), below: below?.getAttribute('data-tellr-point') ?? null };
    }, onBand);
    // Harness: under the band, a press there would be on the callout's padding.
    expect(hit.below).toBe(calloutId);
    expect(hit.band, 'the point 3 px above the open box is on the band').toBe(true);

    let from = (await msgs(page)).length;
    await drag(page, onBand, at(onBand.x, onBand.y + 40));
    const { msg } = await waitForMsg(page, 'edit-layout-change for the open box', isType('layout-change'), from);
    await expectMove(frame, msg, [{ selector: '.ad-body', translate: '0px 40px' }]);
    let after = (await msgs(page)).slice(from);
    // The press points at the open box (not the callout), then commits it, and opens none.
    expect(withPoints(after)).toEqual([`point:${bodyId}`, `commit:${unit}`, `end:${unit}`]);
    expect(after.find(isType('point'))).toMatchObject({ pointId: bodyId, additive: false });
    expect(after.find(isType('commit', unit))!.html).toContain('Zprediction');
    await expect(overlay.locator('[data-tellr-band]')).toHaveCount(0);
    expect(await editables(frame)).toEqual([]);

    // A press on the band released without moving: nothing more, and no box opens.
    const again = await pointOnText(frame, '.ad-body', 'prediction');
    from = (await msgs(page)).length;
    await page.mouse.click(again.x, again.y);
    await waitForMsg(page, 'edit-start for the p again', isType('start', unit), from);
    const moved = await rectOf(frame, '.ad-body');
    from = (await msgs(page)).length;
    const band = at(moved.x + moved.width / 2, moved.y - 3);
    await page.mouse.click(band.x, band.y);
    await waitForMsg(page, 'edit-end for the p', isType('end', unit), from);
    await flush(page);
    after = (await msgs(page)).slice(from);
    expect(withPoints(after)).toEqual([`point:${bodyId}`, `end:${unit}`]);
    expect(layoutChanges(after)).toEqual([]);
    expect(await editables(frame)).toEqual([]);
  });

  // ── the marquee ──

  test("marquee around the flow row posts the row's outermost elements (brief Step 1, L7)", async ({ page }) => {
    const frame = await mountLayout(page, FLOW_ROW);
    const rowId = await pointIdOf(frame, '.ad-row');
    const row = await rectOf(frame, '.ad-row');
    const title = await rectOf(frame, '.ad-title');
    const callout = await rectOf(frame, '.ad-callout');
    // Harness: the gap above the row (the title's 36 px margin) and below it (the callout's 32 px)
    // is background, so a rectangle can start and end there around the row alone.
    const start = at(60, row.y - 10);
    const end = at(row.x + row.width + 20, row.y + row.height + 10);
    expect(start.y).toBeGreaterThan(title.y + title.height);
    expect(end.y).toBeLessThan(callout.y);
    await expectPressOn(frame, start, null);
    await expectPressOn(frame, end, null);
    const whole = { left: start.x, top: start.y, right: end.x, bottom: end.y };
    expect(await outermostInside(frame, whole)).toEqual([rowId]);

    // Around the whole row, no modifier: the row alone (all else in it has the row around it).
    let from = (await msgs(page)).length;
    await drag(page, start, end, { release: false });
    const drawn = frame.locator('body > [data-tellr-overlay] [data-tellr-marquee]');
    await expect(drawn).toHaveCount(1);
    const box = await drawn.evaluate((el) => {
      const r = el.getBoundingClientRect();
      return { left: r.left, top: r.top, right: r.right, bottom: r.bottom };
    });
    for (const edge of ['left', 'top', 'right', 'bottom'] as const) {
      near(box[edge], whole[edge], 2.5, `the drawn rectangle's ${edge}`);
    }
    await page.mouse.up();
    let { msg } = await waitForMsg(page, 'edit-marquee around the row', isType('marquee'), from);
    expect(msg).toEqual({ type: 'tellr:edit-marquee', ids: [rowId], additive: false });
    await expect(frame.locator('[data-tellr-marquee]')).toHaveCount(0);

    // Cutting the row through the third card's left edge, Shift held: the boxes wholly inside,
    // in document order, and not the row or the third card.
    const third = await rectOf(frame, CARD_3);
    const cutEnd = at(third.x + 10, end.y);
    const cutIds: string[] = [];
    for (const s of [CARD_1, CHEV_1, CARD_2, CHEV_2]) cutIds.push(await pointIdOf(frame, s));
    expect(await outermostInside(frame, { ...whole, right: cutEnd.x })).toEqual(cutIds);
    from = (await msgs(page)).length;
    await withKeys(page, ['Shift'], () => drag(page, start, cutEnd));
    ({ msg } = await waitForMsg(page, 'edit-marquee cutting the row', isType('marquee'), from));
    expect(msg).toEqual({ type: 'tellr:edit-marquee', ids: cutIds, additive: true });

    // ⌘/Ctrl held, drawn from the bottom-right corner up: the rectangle is normalised.
    from = (await msgs(page)).length;
    await withKeys(page, ['ControlOrMeta'], () => drag(page, end, start));
    ({ msg } = await waitForMsg(page, 'edit-marquee drawn backwards', isType('marquee'), from));
    expect(msg).toEqual({ type: 'tellr:edit-marquee', ids: [rowId], additive: true });

    // A background press that never passes the threshold posts nothing more (as today).
    from = (await msgs(page)).length;
    await page.mouse.click(start.x, start.y);
    await flush(page);
    const tail = (await msgs(page)).slice(from);
    expect(tail.filter(isType('marquee'))).toEqual([]);
    expect(withPoints(tail)).toEqual(['point:null']);
    expect(layoutChanges(await msgs(page))).toEqual([]);
  });

  // ── measure ──

  test('measure answers getBoundingClientRect, offsets, margins and root: flow_row under its absolute .slide (brief Step 1, L11)', async ({ page }) => {
    const frame = await mountLayout(page, FLOW_ROW);
    const card1 = await rectOf(frame, CARD_1);
    const card2 = await rectOf(frame, CARD_2);
    const eyebrow = await rectOf(frame, '.ad-eyebrow');
    const title = await rectOf(frame, '.ad-title');
    const note = await rectOf(frame, '.ad-note');
    // Harness: the slide sits at the frame origin with no border, so its padding edge is (0, 0)
    // and an offset is the box's own position. Its cards start at its 88 px padding.
    near(card1.x, 88, 0.01, 'the first card x');
    near(eyebrow.y, 72, 0.01, 'the eyebrow y');
    const cardBorder = await computedOf(frame, CARD_1, 'border-top-width');
    expect(cardBorder).toMatch(/^1(\.5)?px$/); // the deck's 1.5px, as the browser snaps it
    const ids = {
      card1: await pointIdOf(frame, CARD_1),
      card2: await pointIdOf(frame, CARD_2),
      eyebrow: await pointIdOf(frame, '.ad-eyebrow'),
      title: await pointIdOf(frame, '.ad-title'),
      note: await pointIdOf(frame, '.ad-note'),
    };

    // Unknown ids (one not even a valid selector fragment) are skipped; the rest keep ids order.
    const msg = await measure(page, 7, [ids.card2, '999', ids.card1, 'x"]', ids.eyebrow, ids.title, ids.note]);
    expect(Object.keys(msg).sort()).toEqual(['items', 'root', 'seq', 'type']);
    expect(msg.seq).toBe(7);
    expect(msg.root).toEqual(FRAME_ROOT);
    const items = msg.items as MeasuredMsg[];
    expect(items.map((m) => m.pointId)).toEqual([ids.card2, ids.card1, ids.eyebrow, ids.title, ids.note]);
    const card = { width: parseFloat(cardBorder), style: 'solid' };
    const flow = { position: 'static', inFlow: true, translate: [0, 0] };
    expectMeasured(items[0], {
      pointId: ids.card2, rect: card2, offset: { left: card2.x, top: card2.y },
      size: { width: card2.width, height: card2.height }, margin: ZERO_MARGIN, border: card, ...flow,
    }, 'card 2');
    expectMeasured(items[1], {
      pointId: ids.card1, rect: card1, offset: { left: 88, top: card1.y },
      size: { width: card1.width, height: card1.height }, margin: ZERO_MARGIN, border: card, ...flow,
    }, 'card 1');
    expectMeasured(items[2], {
      pointId: ids.eyebrow, rect: eyebrow, offset: { left: 88, top: 72 },
      size: { width: eyebrow.width, height: eyebrow.height }, margin: { top: 0, right: 0, bottom: 8, left: 0 },
      border: NO_BORDER, ...flow,
    }, 'the eyebrow');
    expectMeasured(items[3], {
      pointId: ids.title, rect: title, offset: { left: 88, top: title.y },
      size: { width: title.width, height: title.height }, margin: { top: 0, right: 0, bottom: 36, left: 0 },
      border: NO_BORDER, ...flow,
    }, 'the title');
    expectMeasured(items[4], {
      pointId: ids.note, rect: note, offset: { left: 88, top: note.y },
      size: { width: note.width, height: note.height }, margin: { top: 16, right: 0, bottom: 0, left: 0 },
      border: NO_BORDER, ...flow,
    }, 'the note');

    // At most the first 20 present, in ids order.
    const every = await frame.locator('[data-tellr-point]').evaluateAll((els) => els.map((el) => el.getAttribute('data-tellr-point')!));
    expect(every).toHaveLength(24);
    const reversed = [...every].reverse();
    const capped = await measure(page, 8, reversed);
    expect((capped.items as MeasuredMsg[]).map((m) => m.pointId)).toEqual(reversed.slice(0, 20));
  });

  test("measure answers getBoundingClientRect, offsets, margins and root: a gantt bar's offset is its layout top, before the deck's translateY(-50%) (brief Step 1, L11, Review Focus 1)", async ({ page }) => {
    const frame = await mountLayout(page, GANTT);
    const barId = await pointIdOf(frame, GANTT_BAR);
    const bar = await rectOf(frame, GANTT_BAR);
    const track = await frame.locator(GANTT_TRACK).evaluate((el) => {
      const r = el.getBoundingClientRect();
      return { left: r.left, top: r.top, clientLeft: el.clientLeft, clientTop: el.clientTop, clientHeight: el.clientHeight };
    });
    // Harness: top:50% of the track's 52 px puts the bar's layout top at 26 inside the track's
    // padding box, and left:0% at 0. The deck's translateY(-50%) of the 22 px bar lifts its box
    // 11 px, so a reading from the rect would give 15.
    expect(track.clientHeight).toBe(52);
    near(bar.height, 22, 0.01, 'the bar height');
    near(bar.y - (track.top + track.clientTop), 15, 0.01, "the bar's box top inside the track");
    near(bar.x - (track.left + track.clientLeft), 0, 0.01, "the bar's box left inside the track");

    const msg = await measure(page, 3, [barId]);
    expect(msg.root).toEqual(FRAME_ROOT);
    // translate is [0, 0]: the deck's transform is not a translate.
    expectMeasured((msg.items as MeasuredMsg[])[0], {
      pointId: barId, rect: bar, offset: { left: 0, top: 26 }, size: { width: bar.width, height: 22 },
      margin: ZERO_MARGIN, border: NO_BORDER, position: 'absolute', inFlow: false, translate: [0, 0],
    }, 'the gantt bar');
  });

  test('measure answers getBoundingClientRect, offsets, margins and root: a bordered root, known margins, a hand translate, an inline svg and a % translate (brief Step 1, L10, L11, C12, C13)', async ({ page }) => {
    const frame = await mountLayout(page, MEASURE);
    // Harness: every box where MEASURE's CSS puts it (content from (50, 40), the root's padding
    // edge at (10, 10)), and the svg has no offsetWidth (C12).
    expectRect(await rectOf(frame, '.slide'), { x: 0, y: 0, width: 1280, height: 720 }, 'the root border box');
    const boxes = {
      margins: await rectOf(frame, '.m-margins'),
      moved: await rectOf(frame, '.m-moved'),
      icon: await rectOf(frame, '.m-icon'),
      pct: await rectOf(frame, '.m-pct'),
    };
    expectRect(boxes.margins, { x: 67, y: 47, width: 1152, height: 20 }, '.m-margins');
    expectRect(boxes.moved, { x: 63, y: 77, width: 120, height: 30 }, '.m-moved (translated 13, -3)');
    expectRect(boxes.icon, { x: 64, y: 122, width: 40, height: 30 }, 'the svg (translated 7, 5)');
    expectRect(boxes.pct, { x: 70, y: 194, width: 200, height: 40 }, '.m-pct (translated 20, 10)');
    expect(await frame.locator('.m-icon').evaluate((el) => (el as unknown as { offsetWidth?: number }).offsetWidth)).toBeUndefined();
    const ids = {
      margins: await pointIdOf(frame, '.m-margins'),
      moved: await pointIdOf(frame, '.m-moved'),
      icon: await pointIdOf(frame, '.m-icon'),
      pct: await pointIdOf(frame, '.m-pct'),
    };

    const msg = await measure(page, 11, [ids.margins, ids.moved, ids.icon, ids.pct]);
    // C13: the root's padding box, not its border box.
    expect(msg.root).toEqual({ rect: { x: 10, y: 10, width: 1260, height: 700 }, positioned: true });
    const items = msg.items as MeasuredMsg[];
    expect(items.map((m) => m.pointId)).toEqual([ids.margins, ids.moved, ids.icon, ids.pct]);
    const flow = { border: NO_BORDER, position: 'static', inFlow: true };
    expectMeasured(items[0], {
      pointId: ids.margins, rect: boxes.margins, offset: { left: 57, top: 37 }, size: { width: 1152, height: 20 },
      margin: { top: 7, right: 11, bottom: 13, left: 17 }, translate: [0, 0], ...flow,
    }, '.m-margins');
    // The offset is the layout box's, without the element's own translate.
    expectMeasured(items[1], {
      pointId: ids.moved, rect: boxes.moved, offset: { left: 40, top: 70 }, size: { width: 120, height: 30 },
      margin: ZERO_MARGIN, translate: [13, -3], ...flow,
    }, '.m-moved');
    // C12: the svg's size from its box, its offset from .m-wrap's padding box (its containing
    // block), without its translate.
    expectMeasured(items[2], {
      pointId: ids.icon, rect: boxes.icon, offset: { left: 5, top: 5 }, size: { width: 40, height: 30 },
      margin: ZERO_MARGIN, translate: [7, 5], ...flow,
    }, 'the svg');
    // L10: 10% of 200 and 25% of 40.
    expectMeasured(items[3], {
      pointId: ids.pct, rect: boxes.pct, offset: { left: 40, top: 174 }, size: { width: 200, height: 40 },
      margin: ZERO_MARGIN, translate: [20, 10], ...flow,
    }, '.m-pct');
  });

  test('measure answers getBoundingClientRect, offsets, margins and root: a cell under a static table and a child of a transformed box (Addendum (Task 4), L11)', async ({ page }) => {
    const frame = await mountLayout(page, OWED);
    const cell = await rectOf(frame, '.o-cell');
    const inner = await rectOf(frame, '.o-in');
    // Harness: the table starts at (30, 88) and its td pads 6 px, so the cell's layout box is at
    // (36, 94), shown at (40, 96) by its translate. The cell's offsetParent is the td, which is
    // static: the containing block is the root, whose padding edge is (0, 0). The transformed box
    // is shown 20 px right of its layout position; its child sits 9 px inside its padding edge.
    expectRect(cell, { x: 40, y: 96, width: 100, height: 20 }, 'the cell');
    expect(await frame.locator('.o-cell').evaluate((el) => (el as HTMLElement).offsetParent?.localName)).toBe('td');
    expectRect(inner, { x: 29, y: 29, width: 1262, height: 20 }, 'the child of the transformed box');
    const cellId = await pointIdOf(frame, '.o-cell');
    const innerId = await pointIdOf(frame, '.o-in');

    const msg = await measure(page, 12, [cellId, innerId]);
    expect(msg.root).toEqual(FRAME_ROOT);
    const items = msg.items as MeasuredMsg[];
    const flow = { margin: ZERO_MARGIN, border: NO_BORDER, position: 'static', inFlow: true };
    // Not offsetLeft/Top (6, 6 from the td).
    expectMeasured(items[0], {
      pointId: cellId, rect: cell, offset: { left: 36, top: 94 }, size: { width: 100, height: 20 },
      translate: [4, 2], ...flow,
    }, 'the cell under a static table');
    // From the transformed box's padding edge, not from the root (29, 29).
    expectMeasured(items[1], {
      pointId: innerId, rect: inner, offset: { left: 9, top: 9 }, size: { width: 1262, height: 20 },
      translate: [0, 0], ...flow,
    }, 'the child of the transformed box');
  });

  test('measure answers getBoundingClientRect, offsets, margins and root: a child of a box moved by translate alone is measured from that box (L11 as built: translate, rotate and scale make a containing block, as transform does)', async ({ page }) => {
    // A hand move gives a static box exactly this inline translate and no transform. The box is
    // then the containing block of an absolute copy appended beside its child (CSS Transforms 2),
    // so the child's offset is from the box's padding edge, not from the root.
    const frame = await mountLayout(page, {
      html:
        '<div class="slide"><div class="h-moved" style="translate: 30px 10px" data-tellr-hand="translate">' +
        '<div class="h-child">Child</div></div></div>',
      css: '.slide{display:block}.h-moved{margin:50px 0 0 60px;padding:7px;width:300px}.h-child{height:20px}',
    });
    // Harness: the box's padding edge is laid out at (60, 50) and shown at (90, 60) by its
    // translate; the child sits 7 px inside it.
    const child = await rectOf(frame, '.h-child');
    expectRect(child, { x: 97, y: 67, width: 300, height: 20 }, 'the child of the moved box');
    expect(await computedOf(frame, '.h-moved', 'transform')).toBe('none');
    expect(await computedOf(frame, '.h-moved', 'position')).toBe('static');
    const childId = await pointIdOf(frame, '.h-child');

    const msg = await measure(page, 13, [childId]);
    expect(msg.root).toEqual(FRAME_ROOT);
    // From the moved box's padding edge, not from the root (97, 67).
    expectMeasured((msg.items as MeasuredMsg[])[0], {
      pointId: childId, rect: child, offset: { left: 7, top: 7 }, size: { width: 300, height: 20 },
      translate: [0, 0], margin: ZERO_MARGIN, border: NO_BORDER, position: 'static', inFlow: true,
    }, 'the child of a box moved by translate');
  });

  test('measure answers getBoundingClientRect, offsets, margins and root: on a slide with no .slide the root is the frame, and edit-apply never touches <body> (L11, L12, Addendum (Task 4))', async ({ page }) => {
    const frame = await mountLayout(page, BODY_ROOT);
    const boxId = await pointIdOf(frame, '.b-box');
    const box = await rectOf(frame, '.b-box');
    expect(await slideAttr(frame, '.b-wrap', 'data-tellr-point')).toBeNull(); // a child of <body>
    expectRect(box, { x: 12, y: 12, width: 100, height: 40 }, 'the box');

    const msg = await measure(page, 0, [boxId]);
    // The initial containing block, and never positioned, whatever <body>'s own style says.
    expect(msg.root).toEqual({ rect: { x: 0, y: 0, width: 1280, height: 720 }, positioned: false });
    expectMeasured((msg.items as MeasuredMsg[])[0], {
      pointId: boxId, rect: box, offset: { left: 12, top: 12 }, size: { width: 100, height: 40 },
      margin: { top: 12, right: 12, bottom: 12, left: 12 }, border: NO_BORDER, position: 'static', inFlow: true,
      translate: [0, 0],
    }, 'the box');

    await postFromParentAndSettle(page, frame, [
      {
        type: 'tellr:edit-apply',
        items: [{ pointId: boxId, style: 'translate: 5px 0px', hand: 'translate' }],
        root: { style: 'isolation: isolate', hand: 'isolation' },
      },
    ]);
    expect(await slideAttr(frame, '.b-box', 'style')).toBe('translate: 5px 0px');
    expect(await slideAttr(frame, 'body', 'style')).toBeNull();
    expect(await slideAttr(frame, 'body', 'data-tellr-hand')).toBeNull();
    expect(await slideAttr(frame, '.b-wrap', 'style')).toBeNull();
  });

  test('edit-measure is answered only in layout mode, with a non-negative integer seq and an array of string ids (L11, L2)', async ({ page }) => {
    const frame = await mountPlain(page, FLOW_ROW);
    const cardId = await pointIdOf(frame, CARD_1);
    await postFromParentAndSettle(page, frame, [{ type: 'tellr:edit-measure', seq: 1, ids: [cardId] }]);
    await flush(page);
    expect((await msgs(page)).filter(isType('measured')), 'layout mode is off').toEqual([]);

    await postFromParentAndSettle(page, frame, [
      LAYOUT_ON,
      { type: 'tellr:edit-measure', seq: -1, ids: [cardId] },
      { type: 'tellr:edit-measure', seq: 1.5, ids: [cardId] },
      { type: 'tellr:edit-measure', seq: '2', ids: [cardId] },
      { type: 'tellr:edit-measure', ids: [cardId] },
      { type: 'tellr:edit-measure', seq: 3 },
      { type: 'tellr:edit-measure', seq: 4, ids: cardId },
      { type: 'tellr:edit-measure', seq: 5, ids: [Number(cardId)] },
      { type: 'tellr:edit-measure', seq: 6, ids: [cardId, null] },
    ]);
    await flush(page);
    expect((await msgs(page)).filter(isType('measured')), 'every malformed edit-measure is ignored').toEqual([]);

    // Control: a well-formed one is answered at once; no ids gives no items.
    const msg = await measure(page, 9, []);
    expect(msg).toEqual({ type: 'tellr:edit-measured', seq: 9, items: [], root: FRAME_ROOT });
  });

  // ── apply and open ──

  test('edit-apply sets the style (brief Step 1, L12, Addendum (Task 3) frame sync)', async ({ page }) => {
    const frame = await mountLayout(page, FLOW_ROW);
    const card1Id = await pointIdOf(frame, CARD_1);
    const card2Id = await pointIdOf(frame, CARD_2);
    const before1 = await rectOf(frame, CARD_1);
    const before2 = await rectOf(frame, CARD_2);
    expect(await slideAttr(frame, CARD_1, 'style')).toBeNull();
    const from = (await msgs(page)).length;

    await postFromParentAndSettle(page, frame, [
      {
        type: 'tellr:edit-apply',
        items: [
          { pointId: card2Id, style: 'padding:12px; translate: 40px 0px' },
          { pointId: '999', style: 'translate: 500px 0px' },
          { pointId: card1Id, style: 'translate: -8px 4px' },
        ],
      },
    ]);
    // Exactly the text given, as the stored slide holds it (never reserialised by the CSSOM).
    expect(await slideAttr(frame, CARD_2, 'style')).toBe('padding:12px; translate: 40px 0px');
    expect(await slideAttr(frame, CARD_1, 'style')).toBe('translate: -8px 4px');
    near((await rectOf(frame, CARD_2)).x, before2.x + 40, 0.01, 'card 2 x');
    const after1 = await rectOf(frame, CARD_1);
    near(after1.x, before1.x - 8, 0.01, 'card 1 x');
    near(after1.y, before1.y + 4, 0.01, 'card 1 y');
    // The unknown id was skipped: only the two cards carry a style in the slide.
    const styled = await frame
      .locator('.slide [style]')
      .evaluateAll((els) => els.map((el) => el.getAttribute('data-tellr-point')));
    expect(styled).toEqual([card1Id, card2Id]);
    // Nothing is posted in answer.
    await flush(page);
    expect((await msgs(page)).slice(from).map((m) => m.type)).toEqual(['tellr:edit-wheel']);
  });

  test("edit-apply: hand sets the marker and '' removes it, style '' removes the attribute, root lands on the slide root (L12)", async ({ page }) => {
    const frame = await mountLayout(page, FLOW_ROW);
    const card1Id = await pointIdOf(frame, CARD_1);
    const card2Id = await pointIdOf(frame, CARD_2);
    await postFromParentAndSettle(page, frame, [
      {
        type: 'tellr:edit-apply',
        items: [
          { pointId: card2Id, style: 'padding:12px; translate: 5px 0px', hand: 'translate' },
          { pointId: card1Id, style: 'translate: 10px 0px; position: relative; z-index: 3', hand: 'translate position z-index' },
        ],
        root: { style: 'isolation: isolate', hand: 'isolation' },
      },
    ]);
    expect(await slideAttr(frame, CARD_2, 'style')).toBe('padding:12px; translate: 5px 0px');
    expect(await slideAttr(frame, CARD_2, 'data-tellr-hand')).toBe('translate');
    expect(await slideAttr(frame, CARD_1, 'data-tellr-hand')).toBe('translate position z-index');
    expect(await slideAttr(frame, '.slide', 'style')).toBe('isolation: isolate');
    expect(await slideAttr(frame, '.slide', 'data-tellr-hand')).toBe('isolation');
    expect(await slideAttr(frame, 'body', 'style')).toBeNull();
    expect(await slideAttr(frame, 'body', 'data-tellr-hand')).toBeNull();

    // An item without hand leaves the marker as it is.
    await postFromParentAndSettle(page, frame, [
      { type: 'tellr:edit-apply', items: [{ pointId: card1Id, style: 'translate: 12px 0px' }] },
    ]);
    expect(await slideAttr(frame, CARD_1, 'style')).toBe('translate: 12px 0px');
    expect(await slideAttr(frame, CARD_1, 'data-tellr-hand')).toBe('translate position z-index');

    // style '' removes the attribute; hand '' removes the marker; on the root too.
    await postFromParentAndSettle(page, frame, [
      { type: 'tellr:edit-apply', items: [{ pointId: card2Id, style: '', hand: '' }], root: { style: '', hand: '' } },
    ]);
    expect(await slideAttr(frame, CARD_2, 'style')).toBeNull();
    expect(await slideAttr(frame, CARD_2, 'data-tellr-hand')).toBeNull();
    expect(await slideAttr(frame, '.slide', 'style')).toBeNull();
    expect(await slideAttr(frame, '.slide', 'data-tellr-hand')).toBeNull();

    // No items, a root alone (Send to back's isolation).
    await postFromParentAndSettle(page, frame, [
      { type: 'tellr:edit-apply', items: [], root: { style: 'isolation: isolate' } },
    ]);
    expect(await slideAttr(frame, '.slide', 'style')).toBe('isolation: isolate');
    expect(await slideAttr(frame, '.slide', 'data-tellr-hand')).toBeNull();
  });

  test('edit-apply is ignored while layout mode is off, and whenever any part of it is malformed (L12, L2)', async ({ page }) => {
    const frame = await mountPlain(page, FLOW_ROW);
    const card1Id = await pointIdOf(frame, CARD_1);
    const card2Id = await pointIdOf(frame, CARD_2);
    const good = { pointId: card1Id, style: 'translate: 30px 0px' };
    await postFromParentAndSettle(page, frame, [{ type: 'tellr:edit-apply', items: [good] }]);
    expect(await slideAttr(frame, CARD_1, 'style'), 'layout mode is off').toBeNull();

    await postFromParentAndSettle(page, frame, [
      LAYOUT_ON,
      { type: 'tellr:edit-apply', items: good },
      { type: 'tellr:edit-apply', items: { 0: good, length: 1 } },
      { type: 'tellr:edit-apply' },
      { type: 'tellr:edit-apply', items: Array.from({ length: 201 }, () => good) },
      // One bad item spoils the whole message, the good item before it included.
      { type: 'tellr:edit-apply', items: [good, { pointId: card2Id, style: 5 }] },
      { type: 'tellr:edit-apply', items: [good, { pointId: 7, style: 'translate: 1px 0px' }] },
      { type: 'tellr:edit-apply', items: [good, { pointId: card2Id }] },
      { type: 'tellr:edit-apply', items: [good, null] },
      { type: 'tellr:edit-apply', items: [{ ...good, hand: 7 }] },
      { type: 'tellr:edit-apply', items: [good], root: 'isolation: isolate' },
      { type: 'tellr:edit-apply', items: [good], root: { style: 5 } },
      { type: 'tellr:edit-apply', items: [good], root: { style: 'isolation: isolate', hand: false } },
    ]);
    expect(await slideAttr(frame, CARD_1, 'style')).toBeNull();
    expect(await slideAttr(frame, CARD_2, 'style')).toBe(CARD_2_STYLE);
    expect(await slideAttr(frame, '.slide', 'style')).toBeNull();

    // Control: 200 well-formed items are applied.
    await postFromParentAndSettle(page, frame, [{ type: 'tellr:edit-apply', items: Array.from({ length: 200 }, () => good) }]);
    expect(await slideAttr(frame, CARD_1, 'style')).toBe('translate: 30px 0px');
  });

  test('edit-open opens the unit with its whole text selected, committing a different open box first (L13)', async ({ page }) => {
    const frame = await mountLayout(page, FLOW_ROW);
    const titleUnit = await editIdOf(frame, '.ad-title');
    const noteUnit = await editIdOf(frame, '.ad-note');
    const bodyUnit = await editIdOf(frame, '.ad-body');
    const noteId = await pointIdOf(frame, '.ad-note');
    const bodyId = await pointIdOf(frame, '.ad-body');
    // Give the frame focus first, as the user's own click on the stage does: open, then Escape.
    const p = await pointOnText(frame, '.ad-title', 'served');
    await page.mouse.click(p.x, p.y);
    await waitForMsg(page, 'edit-start for the title', isType('start', titleUnit));
    await page.keyboard.press('Escape');
    await waitForMsg(page, 'edit-end for the title', isType('end', titleUnit));

    let from = (await msgs(page)).length;
    await postFromParent(page, { type: 'tellr:edit-open', pointId: noteId });
    await waitForMsg(page, 'edit-start for the note', isType('start', noteUnit), from);
    expect(await editables(frame)).toEqual(['p=true']);
    await expect(frame.locator('.ad-note')).toBeFocused();
    await expect.poll(() => selectedText(frame)).toBe(NOTE_TEXT);
    // Typing replaces the whole text, because all of it was selected.
    await page.keyboard.type('Q');
    await expect.poll(() => innerHtml(frame, '.ad-note')).toBe('Q');

    // Another unit: the open one is committed first.
    from = (await msgs(page)).length;
    await postFromParent(page, { type: 'tellr:edit-open', pointId: bodyId });
    await waitForMsg(page, 'edit-start for the body', isType('start', bodyUnit), from);
    const after = (await msgs(page)).slice(from);
    expect(lifecycle(after)).toEqual([`commit:${noteUnit}`, `end:${noteUnit}`, `start:${bodyUnit}`]);
    expect(after.find(isType('commit', noteUnit))!.html).toBe('Q');
    await expect.poll(() => selectedText(frame)).toBe(BODY_TEXT);

    // The open unit itself: kept open, its whole text selected again.
    await page.keyboard.press('ArrowRight');
    await expect.poll(() => selectedText(frame)).toBe('');
    from = (await msgs(page)).length;
    await postFromParentAndSettle(page, frame, [{ type: 'tellr:edit-open', pointId: bodyId }]);
    await expect.poll(() => selectedText(frame)).toBe(BODY_TEXT);
    await flushFromFrame(page, frame);
    expect(lifecycle((await msgs(page)).slice(from))).toEqual([]);
    expect(await editables(frame)).toEqual(['p=true']);
  });

  test('edit-open on a bullet opens its list; on an element in no unit, or with layout mode off, it does nothing (L13, L2)', async ({ page }) => {
    const frame = await mountPlain(page, POSITIONED_SECTION);
    const listUnit = await editIdOf(frame, '.ps-list');
    const bulletId = await pointIdOf(frame, '.ps-list > li:nth-child(2)');
    const sectionId = await pointIdOf(frame, 'section');
    await postFromParentAndSettle(page, frame, [{ type: 'tellr:edit-open', pointId: bulletId }]);
    await flush(page);
    expect(lifecycle(await msgs(page)), 'layout mode is off').toEqual([]);

    await postFromParentAndSettle(page, frame, [
      LAYOUT_ON,
      { type: 'tellr:edit-open', pointId: sectionId }, // a box that is in no unit
      { type: 'tellr:edit-open', pointId: '999' },
      { type: 'tellr:edit-open', pointId: Number(bulletId) },
      { type: 'tellr:edit-open' },
    ]);
    await flush(page);
    expect(lifecycle(await msgs(page))).toEqual([]);
    expect(await editables(frame)).toEqual([]);

    await postFromParent(page, { type: 'tellr:edit-open', pointId: bulletId });
    await waitForMsg(page, 'edit-start for the list', isType('start', listUnit));
    expect(await editables(frame)).toEqual(['ul=true']);
    const listText = await frame.locator('.ps-list').evaluate((el) => el.textContent!.replace(/\s+/g, ' ').trim());
    await expect.poll(async () => (await selectedText(frame)).replace(/\s+/g, ' ').trim()).toBe(listText);
  });

  // ── untrusted messages ──

  test("a forged edit-apply posted by the slide's own script is ignored (brief Step 1, Global Constraints, Review Focus 5)", async ({ page }) => {
    const frame = await mountLayout(page, FLOW_ROW);
    const cardId = await pointIdOf(frame, CARD_2);
    const before = await rectOf(frame, CARD_2);
    const apply = {
      type: 'tellr:edit-apply',
      items: [{ pointId: cardId, style: 'translate: 40px 0px', hand: 'translate' }],
      root: { style: 'isolation: isolate', hand: 'isolation' },
    };
    await postFromFrame(frame, apply);
    expect(await slideAttr(frame, CARD_2, 'style')).toBe(CARD_2_STYLE);
    expect(await slideAttr(frame, CARD_2, 'data-tellr-hand')).toBeNull();
    expect(await slideAttr(frame, '.slide', 'style')).toBeNull();
    expectRect(await rectOf(frame, CARD_2), before, 'card 2 after the forged edit-apply');

    // Control: the same message from the page is obeyed.
    await postFromParentAndSettle(page, frame, [apply]);
    expect(await slideAttr(frame, CARD_2, 'style')).toBe('translate: 40px 0px');
    expect(await slideAttr(frame, CARD_2, 'data-tellr-hand')).toBe('translate');
    expect(await slideAttr(frame, '.slide', 'style')).toBe('isolation: isolate');
  });

  test("a forged edit-layout posted by the slide's own script switches layout mode neither on nor off (Global Constraints, L2)", async ({ page }) => {
    const frame = await mountPlain(page, FLOW_ROW);
    await postFromFrame(frame, LAYOUT_ON);
    await expect(frame.locator('[data-tellr-overlay]')).toHaveCount(0);
    const press = await paddingPoint(frame, CARD_1);
    let from = (await msgs(page)).length;
    await drag(page, press, at(press.x + 100, press.y));
    await flush(page);
    expect(layoutChanges((await msgs(page)).slice(from)), 'still off after the forged message').toEqual([]);
    expect(await slideAttr(frame, CARD_1, 'style')).toBeNull();

    // Control: the same message from the page switches it on.
    await postFromParentAndSettle(page, frame, [LAYOUT_ON]);
    from = (await msgs(page)).length;
    await drag(page, press, at(press.x + 100, press.y));
    let { msg } = await waitForMsg(page, 'edit-layout-change once layout mode is on', isType('layout-change'), from);
    await expectMove(frame, msg, [{ selector: CARD_1, translate: '100px 0px' }]);

    // A forged "off" leaves it on.
    await postFromFrame(frame, LAYOUT_OFF);
    from = (await msgs(page)).length;
    const moved = await paddingPoint(frame, CARD_1);
    await drag(page, moved, at(moved.x + 100, moved.y));
    ({ msg } = await waitForMsg(page, 'edit-layout-change after a forged off', isType('layout-change'), from));
    await expectMove(frame, msg, [{ selector: CARD_1, translate: '200px 0px' }]);
  });

  test("a forged edit-measure or edit-open posted by the slide's own script is ignored (Global Constraints)", async ({ page }) => {
    const frame = await mountLayout(page, FLOW_ROW);
    const cardId = await pointIdOf(frame, CARD_1);
    const noteId = await pointIdOf(frame, '.ad-note');
    const noteUnit = await editIdOf(frame, '.ad-note');
    await postFromFrame(frame, { type: 'tellr:edit-measure', seq: 5, ids: [cardId] });
    await postFromFrame(frame, { type: 'tellr:edit-open', pointId: noteId });
    await flushFromFrame(page, frame);
    const all = await msgs(page);
    expect(all.filter(isType('measured'))).toEqual([]);
    expect(lifecycle(all)).toEqual([]);
    expect(await editables(frame)).toEqual([]);

    // Control: from the page both are obeyed.
    await measure(page, 5, [cardId]);
    await postFromParent(page, { type: 'tellr:edit-open', pointId: noteId });
    await waitForMsg(page, 'edit-start for the note', isType('start', noteUnit));
  });

  test('tellr:edit-layout is obeyed only with a boolean enabled and a finite scale above 0 (L2)', async ({ page }) => {
    const frame = await mountPlain(page, FLOW_ROW);
    await postFromParentAndSettle(page, frame, [
      { type: 'tellr:edit-layout', enabled: 'true', scale: 1 },
      { type: 'tellr:edit-layout', enabled: 1, scale: 1 },
      { type: 'tellr:edit-layout', enabled: true },
      { type: 'tellr:edit-layout', enabled: true, scale: 0 },
      { type: 'tellr:edit-layout', enabled: true, scale: -1 },
      { type: 'tellr:edit-layout', enabled: true, scale: '1' },
      { type: 'tellr:edit-layout', enabled: true, scale: Infinity },
      { type: 'tellr:edit-layout', enabled: true, scale: NaN },
      { type: 'tellr:edit-layout', enabled: true, scale: null },
    ]);
    await expect(frame.locator('[data-tellr-overlay]')).toHaveCount(0);
    const press = await paddingPoint(frame, CARD_1);
    let from = (await msgs(page)).length;
    await drag(page, press, at(press.x + 100, press.y));
    await flush(page);
    expect(layoutChanges((await msgs(page)).slice(from)), 'every malformed edit-layout is ignored').toEqual([]);

    await postFromParentAndSettle(page, frame, [LAYOUT_ON]);
    await expect(frame.locator('[data-tellr-overlay]')).toHaveCount(1);
    from = (await msgs(page)).length;
    await drag(page, press, at(press.x + 100, press.y));
    let { msg } = await waitForMsg(page, 'edit-layout-change once on', isType('layout-change'), from);
    await expectMove(frame, msg, [{ selector: CARD_1, translate: '100px 0px' }]);

    // A malformed "off" leaves it on.
    await postFromParentAndSettle(page, frame, [{ type: 'tellr:edit-layout', enabled: 'false', scale: 1 }]);
    from = (await msgs(page)).length;
    const moved = await paddingPoint(frame, CARD_1);
    await drag(page, moved, at(moved.x + 100, moved.y));
    ({ msg } = await waitForMsg(page, 'edit-layout-change after a malformed off', isType('layout-change'), from));
    await expectMove(frame, msg, [{ selector: CARD_1, translate: '200px 0px' }]);
  });

  // ── the overlay, the message set, and layout mode off ──

  test('layout mode adds one inert overlay at the end of <body> that moves nothing, and switching it off removes the overlay but leaves an open box open (L9, L8, spec §8)', async ({ page }) => {
    const frame = await mountPlain(page, FLOW_ROW);
    await page.mouse.move(1500, 850); // off the frame: no hover outline
    const reference = await slideBoxes(frame);
    await expect(frame.locator('[data-tellr-overlay]')).toHaveCount(0);

    await postFromParentAndSettle(page, frame, [LAYOUT_ON, LAYOUT_ON]); // a repeat adds no second one
    const overlay = frame.locator('[data-tellr-overlay]');
    await expect(overlay).toHaveCount(1);
    const facts = await overlay.evaluate((el) => {
      const cs = getComputedStyle(el);
      const r = el.getBoundingClientRect();
      return {
        lastChildOfBody: el.parentElement === document.body && document.body.lastElementChild === el,
        tag: el.localName,
        box: [r.x, r.y, r.width, r.height],
        position: cs.position,
        pointerEvents: cs.pointerEvents,
        zIndex: cs.zIndex,
        margin: cs.margin,
        padding: cs.padding,
        borderWidth: cs.borderTopWidth,
        background: [cs.backgroundColor, cs.backgroundImage],
        marked: [el, ...Array.from(el.querySelectorAll('*'))].some(
          (n) => n.hasAttribute('data-tellr-point') || n.hasAttribute('data-tellr-edit') || n.classList.contains('slide'),
        ),
      };
    });
    expect(facts).toEqual({
      lastChildOfBody: true,
      tag: 'div',
      box: [0, 0, 1280, 720],
      position: 'fixed',
      pointerEvents: 'none',
      zIndex: '2147483647',
      margin: '0px',
      padding: '0px',
      borderWidth: '0px',
      background: ['rgba(0, 0, 0, 0)', 'none'],
      marked: false,
    });
    expect(await slideBoxes(frame)).toEqual(reference);

    // A box open in layout mode stays open when layout mode is switched off; the overlay goes.
    const unit = await editIdOf(frame, '.ad-body');
    const p = await pointOnText(frame, '.ad-body', 'prediction');
    await page.mouse.click(p.x, p.y);
    await waitForMsg(page, 'edit-start for the p', isType('start', unit));
    await expect(overlay.locator('[data-tellr-band]')).toHaveCount(4);
    const from = (await msgs(page)).length;
    await postFromParentAndSettle(page, frame, [LAYOUT_OFF]);
    await expect(frame.locator('[data-tellr-overlay]')).toHaveCount(0);
    expect(await editables(frame)).toEqual(['p=true']);
    await flushFromFrame(page, frame);
    expect(lifecycle((await msgs(page)).slice(from))).toEqual([]);
    await page.mouse.move(1500, 850);
    expect(await slideBoxes(frame)).toEqual(reference);
  });

  test('in layout mode every message the bridge posts is a tellr:edit-* message that parseBridgeMessage accepts (C17)', async ({ page }) => {
    const frame = await mountLayout(page, FLOW_ROW);
    const card = await paddingPoint(frame, CARD_1);
    await drag(page, card, at(card.x + 50, card.y)); // a move
    await waitForMsg(page, 'edit-layout-change', isType('layout-change'));
    const row = await rectOf(frame, '.ad-row');
    await drag(page, at(60, row.y - 10), at(1212, row.y + row.height + 10)); // a marquee
    await waitForMsg(page, 'edit-marquee', isType('marquee'));
    await measure(page, 1, [await pointIdOf(frame, CARD_1), await pointIdOf(frame, '.ad-body')]); // a measure
    const unit = await editIdOf(frame, '.ad-body');
    const p = await pointOnText(frame, '.ad-body', 'prediction');
    await page.mouse.click(p.x, p.y); // a box, opened by a click
    await waitForMsg(page, 'edit-start for the p', isType('start', unit));
    await page.keyboard.press('Escape');
    await waitForMsg(page, 'edit-end for the p', isType('end', unit));
    await flush(page);

    const all = await msgs(page);
    expect([...new Set(all.map((m) => m.type))]).toEqual(
      expect.arrayContaining([
        'tellr:edit-layout-change',
        'tellr:edit-marquee',
        'tellr:edit-measured',
        'tellr:edit-point',
        'tellr:edit-start',
        'tellr:edit-cancel',
        'tellr:edit-end',
      ]),
    );
    for (const m of all) expect(m.type.startsWith('tellr:edit-'), JSON.stringify(m)).toBe(true);
    const parsed = await page.evaluate(async (messages) => {
      const protocol = await import('/src/services/editBridgeProtocol.ts');
      return messages.map((m) => protocol.parseBridgeMessage(m));
    }, all);
    parsed.forEach((result, i) => {
      expect(result, JSON.stringify(all[i])).not.toBeNull();
      expect(all[i]).toMatchObject(result as Record<string, unknown>);
    });
  });

  test('with layout mode off, a press opens the box on mousedown as today (brief Step 1, Global Constraints)', async ({ page }) => {
    const frame = await mountPlain(page, FLOW_ROW);
    const unit = await editIdOf(frame, '.ad-body');
    const p = await pointOnText(frame, '.ad-body', 'prediction');
    await page.mouse.move(p.x, p.y);
    const from = (await msgs(page)).length;
    await page.mouse.down();
    await waitForMsg(page, 'edit-start on the press, before the release', isType('start', unit), from);
    expect(await editables(frame)).toEqual(['p=true']);
    await page.mouse.up();
    await page.keyboard.type('X');
    await expect.poll(() => innerHtml(frame, '.ad-body')).toBe(BODY_TEXT.replace('prediction', 'Xprediction'));
    await flushFromFrame(page, frame);
    expect(layoutChanges(await msgs(page))).toEqual([]);
  });

  test('with layout mode off, Shift is not additive and a drag moves nothing (C16, Global Constraints)', async ({ page }) => {
    const frame = await mountPlain(page, FLOW_ROW);
    const cardId = await pointIdOf(frame, CARD_1);
    const before = await rectOf(frame, CARD_1);
    const press = await paddingPoint(frame, CARD_1);
    const from = (await msgs(page)).length;
    await withKeys(page, ['Shift'], () => page.mouse.click(press.x, press.y));
    await drag(page, press, at(press.x + 100, press.y));
    await flush(page);
    const posted = (await msgs(page)).slice(from);
    expect(posted.filter(isType('point')).map((m) => [m.pointId, m.additive])).toEqual([
      [cardId, false],
      [cardId, false],
    ]);
    expect(layoutChanges(posted)).toEqual([]);
    expect(await slideAttr(frame, CARD_1, 'style')).toBeNull();
    expectRect(await rectOf(frame, CARD_1), before, 'card 1');
    await expect(frame.locator('[data-tellr-overlay]')).toHaveCount(0);
  });

  test('edit-layout {enabled: false} switches layout mode off whatever its scale, even mid-drag; {enabled: true} still needs a finite scale above 0 (L2a, L8)', async ({ page }) => {
    const frame = await mountLayout(page, FLOW_ROW);
    expect(await slideAttr(frame, CARD_2, 'style')).toBe(CARD_2_STYLE);
    const before = await rectOf(frame, CARD_2);
    const press = await paddingPoint(frame, CARD_2);
    await expectPressOn(frame, press, CARD_2);
    let from = (await msgs(page)).length;
    await drag(page, press, at(press.x + 60, press.y + 10), { release: false });
    near((await rectOf(frame, CARD_2)).x, before.x + 60, 0.01, 'the card follows the pointer');

    // Off with no scale field at all: still obeyed (L2a), so the drag is cancelled (L8).
    await postFromParentAndSettle(page, frame, [{ type: 'tellr:edit-layout', enabled: false }]);
    expect(await slideAttr(frame, CARD_2, 'style')).toBe(CARD_2_STYLE);
    expectRect(await rectOf(frame, CARD_2), before, 'card 2 after the cancel');
    await expect(frame.locator('[data-tellr-overlay]')).toHaveCount(0);
    await page.mouse.up();
    await flush(page);
    let posted = (await msgs(page)).slice(from);
    expect(layoutChanges(posted)).toEqual([]);
    expect(lifecycle(posted)).toEqual([]);
    expect(await slideAttr(frame, CARD_2, 'style')).toBe(CARD_2_STYLE);

    // On with scale 0: ignored, so a press on text still opens its box on mousedown, as today.
    await postFromParentAndSettle(page, frame, [{ type: 'tellr:edit-layout', enabled: true, scale: 0 }]);
    await expect(frame.locator('[data-tellr-overlay]')).toHaveCount(0);
    const unit = await editIdOf(frame, '.ad-body');
    const p = await pointOnText(frame, '.ad-body', 'prediction');
    await page.mouse.move(p.x, p.y);
    from = (await msgs(page)).length;
    await page.mouse.down();
    await waitForMsg(page, 'edit-start on the press, before the release', isType('start', unit), from);
    await page.mouse.up();
    await flushFromFrame(page, frame);
    posted = (await msgs(page)).slice(from);
    expect(layoutChanges(posted)).toEqual([]);
  });
});

// ── resize handles and snapping (movable boxes, Task 6) ──────────────────────
//
// With exactly one element pointed and no box open, eight handles sit on its outline. Dragging
// one sets the element's own width and height and keeps its footprint (the margins, flex none,
// max-width none, and a translate that keeps the opposite edge still), so nothing else moves.
// While moving or resizing, edges (and in a move, centres) snap within 6 slide px, and a pink
// guide marks each active snap; Alt turns snapping off. Sources, in order of authority: the spec
// (§4, §6.1, §6.4, §6.5, §8), then PLAN-CORRECTIONS C5, C12, C13, C18 and the Addendum (Task 5),
// then the task-6 brief (Step 1), then the Task 5 rulings L1–L17, then the Task 6 rulings H1–H12.
// Each test name ends with its sources.
//
// Harness notes:
//   - The harness stands in for the stage: it posts tellr:edit-pointed itself (setPointed), and
//     nothing answers a press's edit-point, so the handles show on whatever a test points at.
//   - drag() holds Alt unless { snap: true } (H9), so the resize tests' numbers carry no snap. The
//     snapping tests pass snap: true, mostly on SNAP, whose boxes sit at whole px set by its CSS;
//     snapTargets() applies H6's target rule to the frame's own boxes, and each snapping test checks
//     the nearest pair it relies on first.
//   - Expected posted strings come from the element's computed style read before the drag
//     (resizeStart: S0, E, M0, t0) by H5's rules, rounded as the bridge rounds (px). "Every other
//     element where it was" is every pointable that is neither the resized element nor inside it,
//     each box within 0.5 px (H10).
//   - A handle is pressed at its centre rounded to a whole px, unless a test says otherwise;
//     handlePress checks that the frame's element there is that handle.

type HandleName = 'nw' | 'n' | 'ne' | 'e' | 'se' | 's' | 'sw' | 'w';

/** H2: the handles, in the order they are created. */
const HANDLE_ORDER: HandleName[] = ['nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w'];

const HANDLE_CURSOR: Record<HandleName, string> = {
  nw: 'nwse-resize',
  se: 'nwse-resize',
  ne: 'nesw-resize',
  sw: 'nesw-resize',
  n: 'ns-resize',
  s: 'ns-resize',
  e: 'ew-resize',
  w: 'ew-resize',
};

const HANDLE_BORDER = '1px solid rgb(37, 99, 235)'; // #2563eb
const GUIDE_PINK = 'rgb(236, 72, 153)'; // #ec4899

/** The deck's own inline style on SNAP's .s-a. */
const SNAP_A_STYLE = 'background:#dbeafe';

/**
 * Inline fixture for snapping (L17): absolute boxes at whole px set by the CSS, so every target is
 * known. The root pads 50 px top and bottom and 70 px left and right, so its content box is
 * x 70–1210, y 50–670 (C13: its padding box is the frame, inset by its padding). Each box's
 * targets, left centre right | top middle bottom:
 *   .s-a  70 150 230 | 140 180 220   (its left edge on the content box's; the deck's inline style)
 *   .s-b  860 960 1060 | 300 360 420
 *   .s-p  300 450 600 | 480 560 640   (it holds .s-c, centred in it)
 *   .s-c  400 450 500 | 520 560 600
 * `extra` adds slide HTML and its CSS.
 */
function snapSlide(extra: Slide = { html: '', css: '' }): Slide {
  return {
    html:
      `<div class="slide"><div class="s-a" style="${SNAP_A_STYLE}">A</div><div class="s-b">B</div>` +
      `<div class="s-p"><div class="s-c">C</div></div>${extra.html}</div>`,
    css:
      '.slide{display:block;padding:50px 70px}' +
      '.s-a,.s-b,.s-p,.s-c{position:absolute;margin:0;background:#e5e7eb}' +
      '.s-a{left:70px;top:140px;width:160px;height:80px}' +
      '.s-b{left:860px;top:300px;width:200px;height:120px}' +
      '.s-p{left:300px;top:480px;width:300px;height:160px}' +
      '.s-c{left:100px;top:40px;width:100px;height:80px;background:#9ca3af}' +
      extra.css,
  };
}

const SNAP: Slide = snapSlide();

/** Inline fixture: a 60×40 svg at (400, 200) and a 100 px box at (600, 330), on a root with no padding. */
const RATIO_SNAP: Slide = {
  html:
    '<div class="slide"><svg class="q-icon" width="60" height="40"><rect width="60" height="40" fill="#2563eb"></rect>' +
    '</svg><div class="q-box">Q</div></div>',
  css:
    '.slide{display:block}.q-icon{position:absolute;left:400px;top:200px}' +
    '.q-box{position:absolute;left:600px;top:330px;width:100px;height:100px;background:#e5e7eb}',
};

/**
 * Inline fixture: .c-chart holds only a canvas (with text nodes around it), .c-pair a canvas and a
 * caption. Both are 200 px wide content-box blocks with a 20 px margin-bottom, in block flow from
 * (40, 90): .c-chart is 200×100, .c-pair 200×120 below it.
 */
const CHARTS: Slide = {
  html:
    '<div class="slide"><h2 class="c-title">Charts</h2><div class="c-chart"> <canvas width="200" height="100"></canvas> </div>' +
    '<div class="c-pair"><canvas width="200" height="100"></canvas><p class="c-cap">Caption</p></div></div>',
  css:
    '.slide{display:block;padding:40px}.c-title{margin:0 0 20px;height:30px;font-size:24px}' +
    '.c-chart,.c-pair{width:200px;margin:0 0 20px}.c-chart canvas,.c-pair canvas{display:block}' +
    '.c-cap{margin:0;height:20px}',
};

/**
 * Inline fixture for the clamps: absolute content-box boxes with no padding or border, at whole px.
 *   .k-box   200×120 at (860, 300)
 *   .k-tiny  20×10 at (200, 200), smaller than the 24×16 minimum
 *   .k-lim   200×60 at (200, 400), with min-width 120, min-height 40, max-height 100, max-width 220
 */
const CLAMP: Slide = {
  html: '<div class="slide"><div class="k-box">Box</div><div class="k-tiny"></div><div class="k-lim">Limits</div></div>',
  css:
    '.slide{display:block}.k-box,.k-tiny,.k-lim{position:absolute;background:#e5e7eb}' +
    '.k-box{left:860px;top:300px;width:200px;height:120px}' +
    '.k-tiny{left:200px;top:200px;width:20px;height:10px}' +
    '.k-lim{left:200px;top:400px;width:200px;height:60px;min-width:120px;min-height:40px;max-height:100px;max-width:220px}',
};

/** Inline fixture for H3: elements that take a width and height, and elements that do not. */
const KINDS: Slide = {
  html:
    '<div class="slide"><p class="v-p">An icon <svg class="v-svg" width="30" height="20"><rect width="30" height="20" ' +
    'fill="#2563eb"></rect></svg> in text.</p><div class="v-inline">Inline box</div> <div class="v-ib">Inline block</div>' +
    '<div class="v-contents"><div class="v-in">Inside contents</div></div><div class="v-none">Hidden</div>' +
    '<table class="v-table"><tbody><tr><td class="v-td">Cell</td></tr></tbody></table></div>',
  css:
    '.slide{display:block;padding:40px}.v-inline{display:inline}.v-ib{display:inline-block;width:160px}' +
    '.v-contents{display:contents}.v-none{display:none}.v-table{margin-top:20px;border-collapse:collapse}.v-td{padding:6px}',
};

/** The stage's answer to a point (here the harness's own): tellr:edit-pointed with `ids`, settled. */
async function setPointed(page: Page, frame: FrameLocator, ids: string[]): Promise<void> {
  await postFromParentAndSettle(page, frame, [{ type: 'tellr:edit-pointed', ids }]);
}

/** Sets an element's style attribute as the stage's edit-apply does, so the next gesture starts there. */
async function applyStyle(page: Page, frame: FrameLocator, selector: string, style: string): Promise<void> {
  const pointId = await pointIdOf(frame, selector);
  await postFromParentAndSettle(page, frame, [{ type: 'tellr:edit-apply', items: [{ pointId, style }] }]);
  expect(await slideAttr(frame, selector, 'style'), `${selector}: style after edit-apply`).toBe(style === '' ? null : style);
}

/** The point of r that handle h is centred on (H2). */
function handleCentre(r: Rect, h: HandleName): Point {
  return {
    x: h.endsWith('w') ? r.x : h.endsWith('e') ? r.x + r.width : r.x + r.width / 2,
    y: h.startsWith('n') ? r.y : h.startsWith('s') ? r.y + r.height : r.y + r.height / 2,
  };
}

type HandleInfo = {
  name: string | null;
  inOverlay: boolean;
  marked: boolean;
  rect: Rect;
  look: { background: string; border: string[]; pointerEvents: string; cursor: string };
};

/** Every [data-tellr-handle] in the frame, in document order. */
async function handlesIn(frame: FrameLocator): Promise<HandleInfo[]> {
  return frame.locator('body').evaluate(() =>
    Array.from(document.querySelectorAll('[data-tellr-handle]')).map((el) => {
      const r = el.getBoundingClientRect();
      const cs = getComputedStyle(el);
      return {
        name: el.getAttribute('data-tellr-handle'),
        inOverlay: el.closest('body > [data-tellr-overlay]') !== null,
        marked:
          el.hasAttribute('data-tellr-point') || el.hasAttribute('data-tellr-edit') || el.classList.contains('slide'),
        rect: { x: r.x, y: r.y, width: r.width, height: r.height },
        look: {
          background: cs.backgroundColor,
          border: ['top', 'right', 'bottom', 'left'].map(
            (side) =>
              `${cs.getPropertyValue(`border-${side}-width`)} ${cs.getPropertyValue(`border-${side}-style`)} ` +
              cs.getPropertyValue(`border-${side}-color`),
          ),
          pointerEvents: cs.pointerEvents,
          cursor: cs.cursor,
        },
      };
    }),
  );
}

/**
 * H2: exactly the eight handles of `selector`, in the order nw n ne e se s sw w, each an overlay
 * part `size` slide px square, centred on its point of the element's box.
 */
async function expectHandles(frame: FrameLocator, selector: string, size = 10): Promise<void> {
  const box = await rectOf(frame, selector);
  const handles = await handlesIn(frame);
  expect(handles.map((h) => h.name), `${selector}: its handles, in order`).toEqual(HANDLE_ORDER);
  for (const h of handles) {
    const c = handleCentre(box, h.name as HandleName);
    const what = `${selector}: the ${h.name} handle`;
    expect(h.inOverlay, `${what} is in the overlay`).toBe(true);
    expect(h.marked, `${what} is never a pointable, a unit or the slide`).toBe(false);
    near(h.rect.width, size, 0.05, `${what} width`);
    near(h.rect.height, size, 0.05, `${what} height`);
    near(h.rect.x + h.rect.width / 2, c.x, 0.05, `${what} centre x`);
    near(h.rect.y + h.rect.height / 2, c.y, 0.05, `${what} centre y`);
  }
}

async function expectNoHandles(frame: FrameLocator, what: string): Promise<void> {
  expect((await handlesIn(frame)).map((h) => h.name), `no handles: ${what}`).toEqual([]);
}

/**
 * Where to press a handle of `selector`: its centre on the element's box, rounded to a whole px,
 * or `point` when given. A harness check: the frame's element at that point is that handle.
 */
async function handlePress(frame: FrameLocator, selector: string, handle: HandleName, point?: Point): Promise<Point> {
  let p = point;
  if (!p) {
    const c = handleCentre(await rectOf(frame, selector), handle);
    p = at(c.x, c.y);
  }
  const hit = await frame
    .locator('body')
    .evaluate((_body, q) => document.elementFromPoint(q.x, q.y)?.getAttribute('data-tellr-handle') ?? null, p);
  expect(hit, `a press at (${p.x}, ${p.y}) lands on the ${handle} handle of ${selector}`).toBe(handle);
  return p;
}

type Axis = { S0: number; E: number; B0: number; M0: number };
type ResizeStart = { rect: Rect; x: Axis; y: Axis; t0: number[]; style: string | null };

/**
 * What H5 reads as a resize goes live: the element's box; per axis the computed size S0 (the CSS
 * width / height), E (the padding and borders when box-sizing is content-box, else 0), B0 = S0 + E
 * and the computed margin-right / margin-bottom M0; its translate t0 (none or px here); and its
 * style attribute.
 */
async function resizeStart(frame: FrameLocator, selector: string): Promise<ResizeStart> {
  const s = await frame
    .locator(selector)
    .first()
    .evaluate((el) => {
      const cs = getComputedStyle(el);
      const content = cs.boxSizing === 'content-box';
      const n = (property: string) => parseFloat(cs.getPropertyValue(property));
      const axis = (size: string, a: string, b: string, margin: string) => {
        const S0 = n(size);
        const E = content
          ? n(`padding-${a}`) + n(`padding-${b}`) + n(`border-${a}-width`) + n(`border-${b}-width`)
          : 0;
        return { S0, E, B0: S0 + E, M0: n(margin) };
      };
      const r = el.getBoundingClientRect();
      const parts = cs.translate === 'none' ? [] : cs.translate.split(' ');
      const pxOf = (v: string | undefined) => (v === undefined ? 0 : v.endsWith('px') ? parseFloat(v) : NaN);
      return {
        rect: { x: r.x, y: r.y, width: r.width, height: r.height },
        x: axis('width', 'left', 'right', 'margin-right'),
        y: axis('height', 'top', 'bottom', 'margin-bottom'),
        t0: [pxOf(parts[0]), pxOf(parts[1])],
        style: el.getAttribute('style'),
      };
    });
  // Harness: every number is finite, and B0 is the element's box.
  for (const v of [s.x.S0, s.x.E, s.x.M0, s.y.S0, s.y.E, s.y.M0, ...s.t0]) {
    expect(Number.isFinite(v), `${selector}: the resize start ${JSON.stringify(s)}`).toBe(true);
  }
  near(s.x.B0, s.rect.width, 0.05, `${selector}: B0 is its box's width`);
  near(s.y.B0, s.rect.height, 0.05, `${selector}: B0 is its box's height`);
  return s;
}

/** A whole px the way the bridge writes one (H5, C5): Math.round, and never -0px. */
function px(n: number): string {
  const r = Math.round(n);
  return `${r === 0 ? 0 : r}px`;
}

/**
 * H5's posted styles: for each axis set, its whole-px size S and the margin that keeps the
 * footprint, M = round(M0 + S0 − S); flex and max-width none whenever the width is set; and the
 * translate, in whole px, only when it differs from round(t0).
 */
function resizeStyles(
  start: ResizeStart,
  set: { width?: number; height?: number; translate?: number[] },
): Record<string, string> {
  const out: Record<string, string> = {};
  if (set.width !== undefined) {
    out.width = px(set.width);
    out['margin-right'] = px(start.x.M0 + start.x.S0 - Math.round(set.width));
    out.flex = 'none';
    out['max-width'] = 'none';
  }
  if (set.height !== undefined) {
    out.height = px(set.height);
    out['margin-bottom'] = px(start.y.M0 + start.y.S0 - Math.round(set.height));
  }
  if (set.translate) {
    const [x, y] = set.translate.map((v) => Math.round(v));
    if (x !== Math.round(start.t0[0]) || y !== Math.round(start.t0[1])) out.translate = `${px(x)} ${px(y)}`;
  }
  return out;
}

/**
 * An edit-layout-change {kind: 'resize'} holding one item: the element's point id, its box now
 * (after the release) and exactly `styles` (H5, H11). The stage's own checks take it as posted:
 * parseBridgeMessage returns it whole, and validateHandStyles returns its styles unchanged, so
 * every value is already canonical (C5, Global Constraints).
 */
async function expectResize(
  page: Page,
  frame: FrameLocator,
  change: Msg,
  selector: string,
  styles: Record<string, string>,
): Promise<void> {
  expect(Object.keys(change).sort(), 'edit-layout-change keys').toEqual(['items', 'kind', 'type']);
  expect(change.kind, 'edit-layout-change kind').toBe('resize');
  const items = change.items as Array<Record<string, unknown>>;
  expect(items.map((item) => item.pointId), 'one item: the resized element').toEqual([await pointIdOf(frame, selector)]);
  expect(Object.keys(items[0]).sort(), `${selector}: item keys`).toEqual(['pointId', 'rect', 'styles']);
  expect(items[0].styles, `${selector}: styles`).toEqual(styles);
  expectRect(items[0].rect, await rectOf(frame, selector), `${selector} after the release`);
  const checked = await page.evaluate(async (m) => {
    const protocol = await import('/src/services/editBridgeProtocol.ts');
    const hand = await import('/src/services/handLayout.ts');
    const item = (m as unknown as { items: Array<{ styles: unknown }> }).items[0];
    return { parsed: protocol.parseBridgeMessage(m), styles: hand.validateHandStyles(item.styles) };
  }, change);
  expect(checked.parsed, 'parseBridgeMessage accepts it whole').toEqual(change);
  expect(checked.styles, 'validateHandStyles accepts its styles as posted').toEqual(styles);
}

/** The box of every pointable that is neither `selector` nor inside it, by point id. */
async function boxesOutside(frame: FrameLocator, selector: string): Promise<Record<string, Rect>> {
  return frame
    .locator(selector)
    .first()
    .evaluate((target) => {
      const out: Record<string, { x: number; y: number; width: number; height: number }> = {};
      for (const el of Array.from(document.querySelectorAll('[data-tellr-point]'))) {
        if (target.contains(el)) continue;
        const r = el.getBoundingClientRect();
        out[el.getAttribute('data-tellr-point')!] = { x: r.x, y: r.y, width: r.width, height: r.height };
      }
      return out;
    });
}

/** H10: the same pointables, each box within 0.5 px of where it was. */
function expectBoxesKept(after: Record<string, Rect>, before: Record<string, Rect>, what: string): void {
  expect(Object.keys(after).sort(), `${what}: the same pointables`).toEqual(Object.keys(before).sort());
  for (const [id, was] of Object.entries(before)) {
    for (const key of ['x', 'y', 'width', 'height'] as const) {
      const got = after[id][key];
      expect(Math.abs(got - was[key]), `${what}: pointable ${id} ${key} is ${got}, was ${was[key]}`).toBeLessThanOrEqual(0.5);
    }
  }
}

/** How many lines the element's text sits on: the distinct tops of its line boxes. */
async function lineCount(frame: FrameLocator, selector: string): Promise<number> {
  return frame
    .locator(selector)
    .first()
    .evaluate((el) => {
      const range = document.createRange();
      range.selectNodeContents(el);
      return new Set(Array.from(range.getClientRects()).map((r) => Math.round(r.top))).size;
    });
}

type GuideInfo = { axis: string | null; inOverlay: boolean; rect: Rect; background: string; pointerEvents: string };

/** Every [data-tellr-guide] in the frame. */
async function guidesIn(frame: FrameLocator): Promise<GuideInfo[]> {
  return frame.locator('body').evaluate(() =>
    Array.from(document.querySelectorAll('[data-tellr-guide]')).map((el) => {
      const r = el.getBoundingClientRect();
      const cs = getComputedStyle(el);
      return {
        axis: el.getAttribute('data-tellr-guide'),
        inOverlay: el.closest('body > [data-tellr-overlay]') !== null,
        rect: { x: r.x, y: r.y, width: r.width, height: r.height },
        background: cs.backgroundColor,
        pointerEvents: cs.pointerEvents,
      };
    }),
  );
}

/**
 * H7: exactly one guide per [axis, coordinate] in `expected`, each an overlay part marking that x
 * (a vertical line the slide's whole height) or that y (a horizontal line its whole width),
 * 1 screen px (1 / scale slide px) thick, centred on the coordinate and kept inside the slide,
 * #ec4899, and never hit-testable.
 */
async function expectGuides(
  frame: FrameLocator,
  expected: Array<['x' | 'y', number]>,
  what: string,
  scale = 1,
): Promise<void> {
  const t = 1 / scale;
  const want = expected.map(([axis, c]) => ({
    axis,
    rect:
      axis === 'x'
        ? { x: Math.min(Math.max(c - t / 2, 0), 1280 - t), y: 0, width: t, height: 720 }
        : { x: 0, y: Math.min(Math.max(c - t / 2, 0), 720 - t), width: 1280, height: t },
  }));
  const order = (g: { axis: string | null; rect: Rect }) => (g.axis === 'x' ? g.rect.x : 10000 + g.rect.y);
  want.sort((a, b) => order(a) - order(b));
  const got = (await guidesIn(frame)).sort((a, b) => order(a) - order(b));
  expect(
    got.map((g) => g.axis),
    `${what}: the guides' axes (wanted ${JSON.stringify(expected)}, got ${JSON.stringify(got.map((g) => g.rect))})`,
  ).toEqual(want.map((g) => g.axis));
  got.forEach((g, i) => {
    const label = `${what}: the ${g.axis} guide ${i}`;
    expect(g.inOverlay, `${label} is in the overlay`).toBe(true);
    expect(g.background, `${label} colour`).toBe(GUIDE_PINK);
    expect(g.pointerEvents, `${label} pointer-events`).toBe('none');
    for (const key of ['x', 'y', 'width', 'height'] as const) near(g.rect[key], want[i].rect[key], 0.05, `${label} ${key}`);
  });
}

/**
 * H6's snap targets for a gesture moving `moving`: x 0, 640, 1280 and y 0, 360, 720; the slide
 * root's content box edges (its padding box, C13, inset by its padding); and the left, centre and
 * right x and top, middle and bottom y of every pointable with boxes that is not a moving element,
 * around one or inside one. Used to check a test's intended nearest pair.
 */
async function snapTargets(frame: FrameLocator, moving: string[]): Promise<{ x: number[]; y: number[] }> {
  return frame.locator('body').evaluate((_body, selectors) => {
    const movers = selectors.map((s) => document.querySelector(s)!);
    const x = [0, 640, 1280];
    const y = [0, 360, 720];
    const root = document.querySelector('.slide') as HTMLElement;
    const cs = getComputedStyle(root);
    const r = root.getBoundingClientRect();
    const left = r.left + root.clientLeft + parseFloat(cs.paddingLeft);
    const top = r.top + root.clientTop + parseFloat(cs.paddingTop);
    x.push(left, r.left + root.clientLeft + root.clientWidth - parseFloat(cs.paddingRight));
    y.push(top, r.top + root.clientTop + root.clientHeight - parseFloat(cs.paddingBottom));
    for (const el of Array.from(document.querySelectorAll('[data-tellr-point]'))) {
      if (el.getClientRects().length === 0) continue;
      if (movers.some((m) => m.contains(el) || el.contains(m))) continue;
      const b = el.getBoundingClientRect();
      x.push(b.left, b.left + b.width / 2, b.right);
      y.push(b.top, b.top + b.height / 2, b.bottom);
    }
    return { x, y };
  }, moving);
}

/** The (candidate, target) pair at the smallest distance on one axis (H6). */
function nearestPair(candidates: number[], targets: number[]): { candidate: number; target: number; distance: number } {
  let best = { candidate: NaN, target: NaN, distance: Infinity };
  for (const candidate of candidates) {
    for (const target of targets) {
      const distance = Math.abs(target - candidate);
      if (distance < best.distance) best = { candidate, target, distance };
    }
  }
  return best;
}

test.describe('edit bridge: resize handles and snapping (movable boxes, Task 6)', () => {
  // ── handles ──

  test('no handles with two pointed; eight with one, on its box, and none while a box is open, after edit-pointed [] or with layout mode off (brief Step 1, spec §6.4, §8, H2, L1)', async ({ page }) => {
    const frame = await mountLayout(page, FLOW_ROW);
    const cardId = await pointIdOf(frame, CARD_1);
    const thirdId = await pointIdOf(frame, CARD_3);
    const noteId = await pointIdOf(frame, '.ad-note');
    const noteUnit = await editIdOf(frame, '.ad-note');
    await page.mouse.move(1500, 850); // off the frame: no hover outline
    const reference = await slideBoxes(frame);
    await expectNoHandles(frame, 'nothing pointed');

    await setPointed(page, frame, [cardId]);
    await expectHandles(frame, CARD_1);
    // H2's look, inline on overlay parts (L1): a white square with a 1 px #2563eb border,
    // hit-testable, with its resize cursor. Drawing them moves nothing (spec §8).
    for (const h of await handlesIn(frame)) {
      expect(h.look, `the ${h.name} handle's look`).toEqual({
        background: 'rgb(255, 255, 255)',
        border: [HANDLE_BORDER, HANDLE_BORDER, HANDLE_BORDER, HANDLE_BORDER],
        pointerEvents: 'auto',
        cursor: HANDLE_CURSOR[h.name as HandleName],
      });
    }
    expect(await slideBoxes(frame)).toEqual(reference);

    await setPointed(page, frame, [cardId, thirdId]);
    await expectNoHandles(frame, 'two pointed');
    await setPointed(page, frame, [thirdId]);
    await expectHandles(frame, CARD_3);
    await setPointed(page, frame, []);
    await expectNoHandles(frame, 'after edit-pointed []');
    await setPointed(page, frame, ['999']);
    await expectNoHandles(frame, 'an id no element carries');

    // A box open: no handles, the grab band instead. Closed again: the handles are back.
    await setPointed(page, frame, [noteId]);
    await expectHandles(frame, '.ad-note');
    const p = await pointOnText(frame, '.ad-note', 'medians');
    await page.mouse.click(p.x, p.y);
    await waitForMsg(page, 'edit-start for the note', isType('start', noteUnit));
    await expectNoHandles(frame, 'a box is open');
    await expect(frame.locator('[data-tellr-band]')).toHaveCount(4);
    await page.keyboard.press('Escape');
    await waitForMsg(page, 'edit-end for the note', isType('end', noteUnit));
    await expect(frame.locator('[data-tellr-band]')).toHaveCount(0);
    await expectHandles(frame, '.ad-note');

    // Layout mode off: none. On again: back.
    await postFromParentAndSettle(page, frame, [LAYOUT_OFF]);
    await expectNoHandles(frame, 'layout mode off');
    await postFromParentAndSettle(page, frame, [LAYOUT_ON]);
    await expectHandles(frame, '.ad-note');
  });

  test('the handles follow their element: every live write of a move, its release and an edit-apply (H2)', async ({ page }) => {
    const frame = await mountLayout(page, FLOW_ROW);
    const thirdId = await pointIdOf(frame, CARD_3);
    await setPointed(page, frame, [thirdId]);
    await expectHandles(frame, CARD_3);
    const before = await rectOf(frame, CARD_3);
    const press = await paddingPoint(frame, CARD_3);
    await expectPressOn(frame, press, CARD_3);
    const from = (await msgs(page)).length;

    await drag(page, press, at(press.x + 40, press.y + 20), { release: false });
    near((await rectOf(frame, CARD_3)).x, before.x + 40, 0.01, 'the card follows the pointer');
    await expectHandles(frame, CARD_3);
    await page.mouse.up();
    await waitForMsg(page, 'edit-layout-change for the card', isType('layout-change'), from);
    await expectHandles(frame, CARD_3);

    await postFromParentAndSettle(page, frame, [
      { type: 'tellr:edit-apply', items: [{ pointId: thirdId, style: 'translate: -30px 10px' }] },
    ]);
    near((await rectOf(frame, CARD_3)).x, before.x - 30, 0.01, 'the card after edit-apply');
    await expectHandles(frame, CARD_3);
  });

  test('a handle is 10 screen px: 20 slide px at scale 0.5 and 5 at scale 2, and a press anywhere on it resizes (H2, Global Constraints)', async ({ page }) => {
    const frame = await mountLayout(page, FLOW_ROW);
    const cardId = await pointIdOf(frame, CARD_1);
    await setPointed(page, frame, [cardId]);
    await expectHandles(frame, CARD_1, 10);

    await postFromParentAndSettle(page, frame, [{ ...LAYOUT_ON, scale: 0.5 }]);
    await expectHandles(frame, CARD_1, 20);
    // 8 px right of the e handle's centre is on a 20 px handle; a 10 px one ends 5 px from it.
    const start = await resizeStart(frame, CARD_1);
    const c = handleCentre(start.rect, 'e');
    const press = await handlePress(frame, CARD_1, 'e', at(c.x + 8, c.y));
    const from = (await msgs(page)).length;
    await drag(page, press, at(press.x - 60, press.y));
    const { msg } = await waitForMsg(page, 'edit-layout-change at scale 0.5', isType('layout-change'), from);
    await expectResize(
      page,
      frame,
      msg,
      CARD_1,
      resizeStyles(start, { width: Math.round(start.x.B0 - 60 - start.x.E), height: Math.round(start.y.S0) }),
    );

    await postFromParentAndSettle(page, frame, [{ ...LAYOUT_ON, scale: 2 }]);
    await expectHandles(frame, CARD_1, 5);
  });

  test('no handles on an element that takes no width or height: a table part, a non-replaced inline box, display contents or none (H3)', async ({ page }) => {
    const frame = await mountLayout(page, KINDS);
    const cases: Array<{ selector: string; display: string; resizable: boolean }> = [
      { selector: '.v-p', display: 'block', resizable: true },
      { selector: '.v-svg', display: 'inline', resizable: true }, // replaced: it takes a size
      { selector: '.v-inline', display: 'inline', resizable: false },
      { selector: '.v-ib', display: 'inline-block', resizable: true },
      { selector: '.v-contents', display: 'contents', resizable: false },
      { selector: '.v-in', display: 'block', resizable: true },
      { selector: '.v-none', display: 'none', resizable: false },
      { selector: '.v-table', display: 'table', resizable: true },
      { selector: '.v-table > tbody', display: 'table-row-group', resizable: false },
      { selector: '.v-table tr', display: 'table-row', resizable: false },
      { selector: '.v-td', display: 'table-cell', resizable: false },
    ];
    for (const c of cases) {
      // Harness: the computed display each case is about.
      expect(await computedOf(frame, c.selector, 'display'), `${c.selector}: display`).toBe(c.display);
      const id = await pointIdOf(frame, c.selector);
      await setPointed(page, frame, [id]);
      // Its pointed outline is as it always is.
      expect(await pointedOn(frame), `${c.selector}: pointed`).toEqual(asPointed([id]));
      if (c.resizable) await expectHandles(frame, c.selector);
      else await expectNoHandles(frame, `${c.selector}, display ${c.display}`);
    }
  });

  test('a press on a handle points at its element, is never additive, opens no box, and the click that ends a resize is swallowed (H4, L3, L4)', async ({ page }) => {
    const frame = await mountLayout(page, FLOW_ROW);
    const noteId = await pointIdOf(frame, '.ad-note');
    await setPointed(page, frame, [noteId]);
    await expectHandles(frame, '.ad-note');
    const note = await rectOf(frame, '.ad-note');
    const press = await handlePress(frame, '.ad-note', 'e');

    // A click on the handle, plain, with Shift and with ⌘/Ctrl, and a 3 px drag (under the
    // threshold): one plain edit-point each, for the note, and nothing more.
    let from = (await msgs(page)).length;
    await page.mouse.click(press.x, press.y);
    await withKeys(page, ['Shift'], () => page.mouse.click(press.x, press.y));
    await withKeys(page, ['ControlOrMeta'], () => page.mouse.click(press.x, press.y));
    await drag(page, press, at(press.x - 3, press.y), { steps: 3 });
    await flush(page);
    let posted = (await msgs(page)).slice(from);
    expect(withPoints(posted)).toEqual([`point:${noteId}`, `point:${noteId}`, `point:${noteId}`, `point:${noteId}`]);
    for (const point of posted.filter(isType('point'))) {
      expect(point).toMatchObject({ pointId: noteId, additive: false });
      expectRect(point.rect, note, 'the note, pressed on its handle');
    }
    expect(layoutChanges(posted)).toEqual([]);
    expect(await editables(frame)).toEqual([]);
    expect(await slideAttr(frame, '.ad-note', 'style')).toBeNull();
    await expectHandles(frame, '.ad-note');

    // The slide's own script listens for clicks.
    await frame.locator('body').evaluate(() => {
      const w = window as unknown as { __clicks: string[] };
      w.__clicks = [];
      document.addEventListener('click', () => w.__clicks.push('document'));
    });
    const clicks = () =>
      frame.locator('body').evaluate(() => (window as unknown as { __clicks: string[] }).__clicks.slice());

    // A resize with Shift held: Shift changes nothing (H4), and the click that ends it is swallowed.
    const start = await resizeStart(frame, '.ad-note');
    from = (await msgs(page)).length;
    await withKeys(page, ['Shift'], () => drag(page, press, at(press.x - 400, press.y)));
    const { msg } = await waitForMsg(page, 'edit-layout-change for the note', isType('layout-change'), from);
    await expectResize(
      page,
      frame,
      msg,
      '.ad-note',
      resizeStyles(start, { width: Math.round(start.x.B0 - 400 - start.x.E), height: Math.round(start.y.S0) }),
    );
    await flush(page);
    posted = (await msgs(page)).slice(from);
    expect(withPoints(posted)).toEqual([`point:${noteId}`]);
    expect(posted.find(isType('point'))).toMatchObject({ pointId: noteId, additive: false });
    expect(await editables(frame)).toEqual([]);
    expect(await clicks()).toEqual([]);

    // Control: a click on the slide background still reaches the slide's script.
    await expectPressOn(frame, at(1200, 700), null);
    await page.mouse.click(1200, 700);
    await expect.poll(clicks).toEqual(['document']);
  });

  // ── resizing ──

  test('resize from the east handle leaves every other element where it was (brief Step 1, spec §4, §6.4, H4, H5, H10, H11, C5)', async ({ page }) => {
    const frame = await mountLayout(page, FLOW_ROW);
    const cardId = await pointIdOf(frame, CARD_1);
    const caption = `${CARD_1} > .ad-cap`;
    await setPointed(page, frame, [cardId]);
    await expectHandles(frame, CARD_1);
    const start = await resizeStart(frame, CARD_1);
    // Harness: the deck's content-box flex item (flex: 1), padded and bordered, with no margin,
    // translate or style of its own.
    expect(await computedOf(frame, CARD_1, 'flex')).toBe('1 1 0%');
    expect(start.style).toBeNull();
    expect(start.t0).toEqual([0, 0]);
    expect([start.x.M0, start.y.M0]).toEqual([0, 0]);
    expect(start.x.E).toBeGreaterThan(36);
    const others = await boxesOutside(frame, CARD_1);
    expect(Object.keys(others).length, 'pointables outside the card').toBeGreaterThan(15);
    const captionLines = await lineCount(frame, caption);
    const captionBox = await rectOf(frame, caption);
    const captionFont = await computedOf(frame, caption, 'font-size');
    const press = await handlePress(frame, CARD_1, 'e');
    const from = (await msgs(page)).length;

    // 111 px left: the right edge follows, so B = B0 − 111 and S = round(B − E). The height is
    // pinned at round(S0) (H5).
    const d = -111;
    await drag(page, press, at(press.x + d, press.y));
    const { msg } = await waitForMsg(page, 'edit-layout-change for the resize', isType('layout-change'), from);
    const width = Math.round(start.x.B0 + d - start.x.E);
    await expectResize(page, frame, msg, CARD_1, resizeStyles(start, { width, height: Math.round(start.y.S0) }));
    // Its width changed by the drag; its left edge and height stayed.
    const after = await rectOf(frame, CARD_1);
    near(after.width, width + start.x.E, 0.05, 'the card width after the resize');
    near(after.x + after.width, start.rect.x + start.rect.width + d, 0.5, 'the right edge followed the pointer');
    near(after.x, start.rect.x, 0.01, 'the left edge stayed');
    near(after.height, start.rect.height, 0.5, 'the height stayed');
    // Its text rewrapped inside the new width, at the same size (spec §6.4).
    expect(await lineCount(frame, caption), 'the caption wraps onto more lines').toBeGreaterThan(captionLines);
    expect((await rectOf(frame, caption)).height).toBeGreaterThan(captionBox.height);
    expect(await computedOf(frame, caption, 'font-size')).toBe(captionFont);
    // Every other element where it was (spec §4, H10).
    expectBoxesKept(await boxesOutside(frame, CARD_1), others, 'after the resize');

    // The press posted a plain edit-point for the card (H4), and nothing opened.
    await flush(page);
    const posted = (await msgs(page)).slice(from);
    expect(withPoints(posted)).toEqual([`point:${cardId}`]);
    const point = posted.find(isType('point'))!;
    expect(point).toMatchObject({ pointId: cardId, additive: false });
    expectRect(point.rect, start.rect, 'the pressed card');
    expect(layoutChanges(posted)).toHaveLength(1);
    expect(await editables(frame)).toEqual([]);
    // The handles followed the card (H2).
    await expectHandles(frame, CARD_1);
  });

  test('an edge drag pins the other dimension: a narrowed title keeps its height, so the content below stays (spec §4, §6.4, H5)', async ({ page }) => {
    const frame = await mountLayout(page, FLOW_ROW);
    const titleId = await pointIdOf(frame, '.ad-title');
    await setPointed(page, frame, [titleId]);
    await expectHandles(frame, '.ad-title');
    const start = await resizeStart(frame, '.ad-title');
    // Harness: the title spans the content box, with the deck's 36 px margin-bottom.
    near(start.rect.width, 1104, 0.01, 'the title width');
    expect(start.y.M0).toBe(36);
    const linesBefore = await lineCount(frame, '.ad-title');
    const fontSize = await computedOf(frame, '.ad-title', 'font-size');
    const others = await boxesOutside(frame, '.ad-title');
    const press = await handlePress(frame, '.ad-title', 'e');
    const from = (await msgs(page)).length;

    await drag(page, press, at(press.x - 500, press.y));
    const { msg } = await waitForMsg(page, 'edit-layout-change for the title', isType('layout-change'), from);
    const width = Math.round(start.x.B0 - 500 - start.x.E);
    // The height is posted too, at round(S0), its margin-bottom kept at M0 + S0 − S.
    await expectResize(page, frame, msg, '.ad-title', resizeStyles(start, { width, height: Math.round(start.y.S0) }));
    expect(await lineCount(frame, '.ad-title'), 'the title rewraps').toBeGreaterThan(linesBefore);
    expect(await computedOf(frame, '.ad-title', 'font-size'), 'at its font size').toBe(fontSize);
    near((await rectOf(frame, '.ad-title')).height, start.rect.height, 0.5, 'the title keeps its height');
    expectBoxesKept(await boxesOutside(frame, '.ad-title'), others, 'the content around the title');
  });

  test('the w and n handles keep the opposite edge where it was through translate, and nothing else moves (spec §4, H5 anchor)', async ({ page }) => {
    const frame = await mountLayout(page, FLOW_ROW);
    const cardId = await pointIdOf(frame, CARD_1);
    await setPointed(page, frame, [cardId]);
    await expectHandles(frame, CARD_1);
    let start = await resizeStart(frame, CARD_1);
    let others = await boxesOutside(frame, CARD_1);
    let press = await handlePress(frame, CARD_1, 'w');
    let from = (await msgs(page)).length;

    // 50 px right: the left edge follows, B = B0 − 50. In flow the card's layout left stays, so the
    // translate moves it by the right edge's drift, B0 − (S + E).
    await drag(page, press, at(press.x + 50, press.y));
    let { msg } = await waitForMsg(page, 'edit-layout-change for the w handle', isType('layout-change'), from);
    const width = Math.round(start.x.B0 - 50 - start.x.E);
    const shift = start.x.B0 - (width + start.x.E);
    await expectResize(
      page,
      frame,
      msg,
      CARD_1,
      resizeStyles(start, { width, height: Math.round(start.y.S0), translate: [shift, 0] }),
    );
    expect(Math.round(shift), 'harness: the translate is posted').toBe(50);
    let after = await rectOf(frame, CARD_1);
    near(after.x + after.width, start.rect.x + start.rect.width, 0.5, 'the right edge stayed');
    near(after.x, start.rect.x + 50, 0.5, 'the left edge followed the pointer');
    near(after.y, start.rect.y, 0.01, 'the top stayed');
    expectBoxesKept(await boxesOutside(frame, CARD_1), others, 'after the w handle');

    // The note's n handle, 20 px up: the top follows, B = B0 + 20. Its layout top stays, so the
    // translate lifts it by the bottom edge's drift, B0 − (S + E).
    const noteId = await pointIdOf(frame, '.ad-note');
    await setPointed(page, frame, [noteId]);
    await expectHandles(frame, '.ad-note');
    start = await resizeStart(frame, '.ad-note');
    others = await boxesOutside(frame, '.ad-note');
    press = await handlePress(frame, '.ad-note', 'n');
    from = (await msgs(page)).length;
    await drag(page, press, at(press.x, press.y - 20));
    ({ msg } = await waitForMsg(page, 'edit-layout-change for the n handle', isType('layout-change'), from));
    const height = Math.round(start.y.B0 + 20 - start.y.E);
    const lift = start.y.B0 - (height + start.y.E);
    await expectResize(
      page,
      frame,
      msg,
      '.ad-note',
      resizeStyles(start, { width: Math.round(start.x.S0), height, translate: [0, lift] }),
    );
    after = await rectOf(frame, '.ad-note');
    near(after.y + after.height, start.rect.y + start.rect.height, 0.5, 'the bottom edge stayed');
    near(after.y, start.rect.y - 20, 0.5, 'the top edge followed the pointer');
    near(after.x, start.rect.x, 0.01, 'the left edge stayed');
    expectBoxesKept(await boxesOutside(frame, '.ad-note'), others, 'after the n handle');
    await flush(page);
    expect(lifecycle(await msgs(page))).toEqual([]);
  });

  test("the gantt bar's s handle keeps its top edge under the deck's translateY(-50%) (H5 anchor, Review Focus 1)", async ({ page }) => {
    const frame = await mountLayout(page, GANTT);
    const barId = await pointIdOf(frame, GANTT_BAR);
    await setPointed(page, frame, [barId]);
    await expectHandles(frame, GANTT_BAR);
    // Harness: the deck's transform lifts the 22 px bar by half its height; it has no translate.
    expect(await computedOf(frame, GANTT_BAR, 'transform')).toBe('matrix(1, 0, 0, 1, 0, -11)');
    const start = await resizeStart(frame, GANTT_BAR);
    expect(start.t0).toEqual([0, 0]);
    expect(start.y.B0).toBe(22);
    const others = await boxesOutside(frame, GANTT_BAR);
    const press = await handlePress(frame, GANTT_BAR, 's');
    const from = (await msgs(page)).length;

    await drag(page, press, at(press.x, press.y + 20));
    const { msg } = await waitForMsg(page, 'edit-layout-change for the bar', isType('layout-change'), from);
    // B = 22 + 20. The taller bar's translateY(-50%) would lift its top by half the growth; the
    // translate puts it back down by that much.
    const height = Math.round(start.y.B0 + 20 - start.y.E);
    const drop = (height + start.y.E - start.y.B0) / 2;
    await expectResize(
      page,
      frame,
      msg,
      GANTT_BAR,
      resizeStyles(start, { width: Math.round(start.x.S0), height, translate: [0, drop] }),
    );
    const after = await rectOf(frame, GANTT_BAR);
    near(after.y, start.rect.y, 0.5, 'the top edge stayed');
    near(after.height, 42, 0.01, 'the bar is 42 px tall');
    near(after.x, start.rect.x, 0.01, 'the left edge stayed');
    // The deck's own transform stays: now half of 42.
    expect(await computedOf(frame, GANTT_BAR, 'transform')).toBe('matrix(1, 0, 0, 1, 0, -21)');
    expect(await slideAttr(frame, GANTT_BAR, 'style')).not.toContain('transform');
    expectBoxesKept(await boxesOutside(frame, GANTT_BAR), others, 'after the bar resize');
  });

  test('a corner on an image keeps its ratio, and an edge stretches one dimension (brief Step 1, spec §6.4, H5, C12)', async ({ page }) => {
    const frame = await mountLayout(page, MEASURE);
    const iconId = await pointIdOf(frame, '.m-icon');
    await setPointed(page, frame, [iconId]);
    await expectHandles(frame, '.m-icon');
    // Harness: the 40×30 svg with its translate of 7px 5px, shown at (64, 122).
    const style = (await slideAttr(frame, '.m-icon', 'style'))!;
    expectRect(await rectOf(frame, '.m-icon'), { x: 64, y: 122, width: 40, height: 30 }, 'the svg');
    let start = await resizeStart(frame, '.m-icon');
    expect(start.t0).toEqual([7, 5]);

    // se by (20, 3): x's candidate ratio, 60/40, is farther from 1 than y's, 33/30, so it sets the
    // scale for both: 1.5, so 60×45. The left and top stay: no translate is posted.
    let press = await handlePress(frame, '.m-icon', 'se');
    let from = (await msgs(page)).length;
    await drag(page, press, at(press.x + 20, press.y + 3));
    let { msg } = await waitForMsg(page, 'edit-layout-change for se', isType('layout-change'), from);
    await expectResize(page, frame, msg, '.m-icon', resizeStyles(start, { width: 60, height: 45, translate: [7, 5] }));
    expectRect(await rectOf(frame, '.m-icon'), { x: 64, y: 122, width: 60, height: 45 }, 'the svg after se');

    // nw by (−20, 2): the same scale from the other corner. The right and bottom stay, so the
    // translate moves it by their drift: 7 − 20 and 5 − 15.
    await applyStyle(page, frame, '.m-icon', style);
    await expectHandles(frame, '.m-icon');
    start = await resizeStart(frame, '.m-icon');
    press = await handlePress(frame, '.m-icon', 'nw');
    from = (await msgs(page)).length;
    await drag(page, press, at(press.x - 20, press.y + 2));
    ({ msg } = await waitForMsg(page, 'edit-layout-change for nw', isType('layout-change'), from));
    await expectResize(page, frame, msg, '.m-icon', resizeStyles(start, { width: 60, height: 45, translate: [-13, -10] }));
    expectRect(await rectOf(frame, '.m-icon'), { x: 44, y: 107, width: 60, height: 45 }, 'the svg after nw');

    // e by 20: an edge stretches one dimension; the height stays 30.
    await applyStyle(page, frame, '.m-icon', style);
    start = await resizeStart(frame, '.m-icon');
    press = await handlePress(frame, '.m-icon', 'e');
    from = (await msgs(page)).length;
    await drag(page, press, at(press.x + 20, press.y));
    ({ msg } = await waitForMsg(page, 'edit-layout-change for e', isType('layout-change'), from));
    await expectResize(page, frame, msg, '.m-icon', resizeStyles(start, { width: 60, height: 30 }));
    expectRect(await rectOf(frame, '.m-icon'), { x: 64, y: 122, width: 60, height: 30 }, 'the svg after e');
  });

  test('a corner keeps the ratio of an element whose only element child is a canvas, and of no other box (H5)', async ({ page }) => {
    const frame = await mountLayout(page, CHARTS);
    const chartId = await pointIdOf(frame, '.c-chart');
    const pairId = await pointIdOf(frame, '.c-pair');
    // Harness: where CHARTS' CSS puts them.
    expectRect(await rectOf(frame, '.c-chart'), { x: 40, y: 90, width: 200, height: 100 }, '.c-chart');
    expectRect(await rectOf(frame, '.c-pair'), { x: 40, y: 210, width: 200, height: 120 }, '.c-pair');

    // se by (100, 10) on the chart: x's 300/200 drives, so the scale is 1.5 for both: 300×150. The
    // margin-bottom (M0 = 20) keeps its footprint, so the pair below stays.
    await setPointed(page, frame, [chartId]);
    await expectHandles(frame, '.c-chart');
    let start = await resizeStart(frame, '.c-chart');
    const others = await boxesOutside(frame, '.c-chart');
    let press = await handlePress(frame, '.c-chart', 'se');
    let from = (await msgs(page)).length;
    await drag(page, press, at(press.x + 100, press.y + 10));
    let { msg } = await waitForMsg(page, 'edit-layout-change for the chart', isType('layout-change'), from);
    await expectResize(page, frame, msg, '.c-chart', resizeStyles(start, { width: 300, height: 150 }));
    expectBoxesKept(await boxesOutside(frame, '.c-chart'), others, 'after the chart resize');

    // The same corner on a box holding a canvas and a caption: each axis follows the pointer.
    await setPointed(page, frame, [pairId]);
    await expectHandles(frame, '.c-pair');
    start = await resizeStart(frame, '.c-pair');
    press = await handlePress(frame, '.c-pair', 'se');
    from = (await msgs(page)).length;
    await drag(page, press, at(press.x + 100, press.y + 10));
    ({ msg } = await waitForMsg(page, 'edit-layout-change for the pair', isType('layout-change'), from));
    await expectResize(page, frame, msg, '.c-pair', resizeStyles(start, { width: 300, height: 130 }));
  });

  test('resize is clamped to 24×16 and to the slide (brief Step 1, H5 clamps)', async ({ page }) => {
    const frame = await mountLayout(page, CLAMP);
    const boxId = await pointIdOf(frame, '.k-box');
    await setPointed(page, frame, [boxId]);
    await expectHandles(frame, '.k-box');
    expectRect(await rectOf(frame, '.k-box'), { x: 860, y: 300, width: 200, height: 120 }, 'harness: .k-box');
    const cases: Array<{
      what: string;
      handle: HandleName;
      press?: Point;
      to: Point;
      set: { width?: number; height?: number; translate?: number[] };
      box: Rect;
    }> = [
      // Far up and left: the border box stops at 24×16.
      { what: 'se, far up-left', handle: 'se', to: at(560, 120), set: { width: 24, height: 16 }, box: { x: 860, y: 300, width: 24, height: 16 } },
      // Far right: the right edge stops at 1280.
      { what: 'e, far right', handle: 'e', to: at(1460, 360), set: { width: 420, height: 120 }, box: { x: 860, y: 300, width: 420, height: 120 } },
      // Far down: the bottom edge stops at 720.
      { what: 's, far down', handle: 's', to: at(960, 820), set: { width: 200, height: 420 }, box: { x: 860, y: 300, width: 200, height: 420 } },
      // Pressed 4 px right of the w handle's centre, so the pointer at x 0 is 4 px past the edge:
      // the left edge stops at 0, and the translate keeps the right edge.
      { what: 'w, past the left edge', handle: 'w', press: at(864, 360), to: at(0, 360), set: { width: 1060, height: 120, translate: [-860, 0] }, box: { x: 0, y: 300, width: 1060, height: 120 } },
      // Likewise at the top.
      { what: 'n, past the top edge', handle: 'n', press: at(960, 304), to: at(960, 0), set: { width: 200, height: 420, translate: [0, -300] }, box: { x: 860, y: 0, width: 200, height: 420 } },
    ];
    for (const c of cases) {
      await applyStyle(page, frame, '.k-box', '');
      await expectHandles(frame, '.k-box');
      const start = await resizeStart(frame, '.k-box');
      const press = await handlePress(frame, '.k-box', c.handle, c.press);
      const from = (await msgs(page)).length;
      await drag(page, press, c.to);
      const { msg } = await waitForMsg(page, `edit-layout-change for ${c.what}`, isType('layout-change'), from);
      await expectResize(page, frame, msg, '.k-box', resizeStyles(start, c.set));
      expectRect(await rectOf(frame, '.k-box'), c.box, `.k-box after ${c.what}`);
    }

    // An element already smaller than the minimum can grow, but never shrinks.
    const tinyId = await pointIdOf(frame, '.k-tiny');
    await setPointed(page, frame, [tinyId]);
    await expectHandles(frame, '.k-tiny');
    const start = await resizeStart(frame, '.k-tiny');
    expectRect(start.rect, { x: 200, y: 200, width: 20, height: 10 }, 'harness: .k-tiny');
    const press = await handlePress(frame, '.k-tiny', 'se');
    let from = (await msgs(page)).length;
    await drag(page, press, at(press.x - 50, press.y - 50));
    await flush(page);
    expect(layoutChanges((await msgs(page)).slice(from)), 'a shrink below 20×10 changes nothing').toEqual([]);
    expect(await slideAttr(frame, '.k-tiny', 'style')).toBeNull();
    expectRect(await rectOf(frame, '.k-tiny'), start.rect, '.k-tiny after the shrink');
    from = (await msgs(page)).length;
    await drag(page, press, at(press.x + 30, press.y + 20));
    const { msg } = await waitForMsg(page, 'edit-layout-change for .k-tiny growing', isType('layout-change'), from);
    await expectResize(page, frame, msg, '.k-tiny', resizeStyles(start, { width: 50, height: 30 }));
  });

  test("a resize keeps to the element's own px min-width, min-height and max-height, and lifts its max-width (H5 clamps)", async ({ page }) => {
    const frame = await mountLayout(page, CLAMP);
    const limId = await pointIdOf(frame, '.k-lim');
    await setPointed(page, frame, [limId]);
    expectRect(await rectOf(frame, '.k-lim'), { x: 200, y: 400, width: 200, height: 60 }, 'harness: .k-lim');
    const cases: Array<{ what: string; handle: HandleName; by: Point; width: number; height: number }> = [
      { what: 'e by −150: min-width 120', handle: 'e', by: { x: -150, y: 0 }, width: 120, height: 60 },
      { what: "e by +100: past the deck's max-width 220", handle: 'e', by: { x: 100, y: 0 }, width: 300, height: 60 },
      { what: 's by +100: max-height 100', handle: 's', by: { x: 0, y: 100 }, width: 200, height: 100 },
      { what: 's by −50: min-height 40', handle: 's', by: { x: 0, y: -50 }, width: 200, height: 40 },
    ];
    for (const c of cases) {
      await applyStyle(page, frame, '.k-lim', '');
      await expectHandles(frame, '.k-lim');
      const start = await resizeStart(frame, '.k-lim');
      const press = await handlePress(frame, '.k-lim', c.handle);
      const from = (await msgs(page)).length;
      await drag(page, press, at(press.x + c.by.x, press.y + c.by.y));
      const { msg } = await waitForMsg(page, `edit-layout-change for ${c.what}`, isType('layout-change'), from);
      await expectResize(page, frame, msg, '.k-lim', resizeStyles(start, { width: c.width, height: c.height }));
      // What is posted is what renders.
      expectRect(await rectOf(frame, '.k-lim'), { x: 200, y: 400, width: c.width, height: c.height }, `.k-lim after ${c.what}`);
    }
  });

  test("an undragged dimension outside the value range is neither pinned nor posted: the dashed arrow's 0 px height (H5)", async ({ page }) => {
    const frame = await mountLayout(page, FLOW_ROW);
    const arrowId = await pointIdOf(frame, '.ad-darrow');
    await setPointed(page, frame, [arrowId]);
    await expectHandles(frame, '.ad-darrow');
    const start = await resizeStart(frame, '.ad-darrow');
    // Harness: a 0 px tall flex item under a 2 px dashed top border.
    expect(start.y.S0).toBe(0);
    expect(start.x.E).toBe(0);
    const others = await boxesOutside(frame, '.ad-darrow');
    // The box is 2 px tall, so its right-hand handles overlap: ne, e and se are centred 1 px apart,
    // and a later one lies over an earlier one. Hit testing uses their pixel-snapped boxes, whose
    // tops are round(top − 5), round(top − 4) and round(top − 3), so the px row round(top − 4) is on
    // the e handle and not yet on se.
    const c = handleCentre(start.rect, 'e');
    const press = await handlePress(frame, '.ad-darrow', 'e', { x: Math.round(c.x), y: Math.round(start.rect.y - 4) });
    const from = (await msgs(page)).length;
    await drag(page, press, at(press.x - 40, press.y));
    const { msg } = await waitForMsg(page, 'edit-layout-change for the arrow', isType('layout-change'), from);
    // Width only: no height and no margin-bottom.
    await expectResize(page, frame, msg, '.ad-darrow', resizeStyles(start, { width: Math.round(start.x.B0 - 40) }));
    expectBoxesKept(await boxesOutside(frame, '.ad-darrow'), others, 'after the arrow resize');
  });

  test('switching layout mode off mid-resize restores the element exactly, takes its guides and handles away, and posts nothing (H8, spec §6.1, L8)', async ({ page }) => {
    const frame = await mountLayout(page, SNAP);
    // One element with the deck's own style attribute, one with none (restored as none, not as an
    // empty attribute).
    const cases = [
      // 67 px right: the right edge, 297, snaps to .s-p's left, 300.
      { selector: '.s-a', style: SNAP_A_STYLE as string | null, by: 67, edge: 297, target: 300 },
      // 147 px right: the right edge, 1207, snaps to the content box's right edge, 1210.
      { selector: '.s-b', style: null, by: 147, edge: 1207, target: 1210 },
    ];
    for (const c of cases) {
      const id = await pointIdOf(frame, c.selector);
      await setPointed(page, frame, [id]);
      await expectHandles(frame, c.selector);
      expect(await slideAttr(frame, c.selector, 'style'), `${c.selector}: style before`).toBe(c.style);
      const before = await rectOf(frame, c.selector);
      expect(nearestPair([c.edge], (await snapTargets(frame, [c.selector])).x)).toEqual({
        candidate: c.edge,
        target: c.target,
        distance: 3,
      });
      const press = await handlePress(frame, c.selector, 'e');
      const from = (await msgs(page)).length;

      await drag(page, press, at(press.x + c.by, press.y), { snap: true, release: false });
      near((await rectOf(frame, c.selector)).width, c.target - before.x, 0.01, `${c.selector}: mid-resize, snapped`);
      await expectGuides(frame, [['x', c.target]], `${c.selector}: mid-resize`);
      await expectHandles(frame, c.selector);

      await postFromParentAndSettle(page, frame, [LAYOUT_OFF]);
      expect(await slideAttr(frame, c.selector, 'style'), `${c.selector}: the style attribute, byte for byte`).toBe(c.style);
      expectRect(await rectOf(frame, c.selector), before, `${c.selector} after the cancel`);
      await expect(frame.locator('[data-tellr-overlay]')).toHaveCount(0);
      await expectGuides(frame, [], `${c.selector}: after the cancel`);
      await expectNoHandles(frame, `${c.selector}: after the cancel`);

      await page.mouse.up(); // the coming release does nothing
      await flush(page);
      const posted = (await msgs(page)).slice(from);
      expect(layoutChanges(posted), `${c.selector}: no edit-layout-change`).toEqual([]);
      expect(lifecycle(posted)).toEqual([]);
      expect(await slideAttr(frame, c.selector, 'style'), `${c.selector}: style after the release`).toBe(c.style);

      // On again: the handles are back on the element as it was, and no guide.
      await postFromParentAndSettle(page, frame, [LAYOUT_ON]);
      await expectHandles(frame, c.selector);
      await expectGuides(frame, [], `${c.selector}: layout mode back on`);
    }
  });

  test('a resize brought back to where it started restores the element exactly and posts nothing (H5 release)', async ({ page }) => {
    const frame = await mountLayout(page, SNAP);
    let press: Point;
    let from: number;
    // One element with the deck's own style attribute, one with none.
    for (const c of [
      { selector: '.s-a', style: SNAP_A_STYLE as string | null },
      { selector: '.s-b', style: null },
    ]) {
      await setPointed(page, frame, [await pointIdOf(frame, c.selector)]);
      await expectHandles(frame, c.selector);
      const before = await rectOf(frame, c.selector);
      // Harness: nothing to snap to within 6 px of the right edge's start, where the pointer returns.
      expect(
        nearestPair([before.x + before.width], (await snapTargets(frame, [c.selector])).x).distance,
      ).toBeGreaterThan(6);
      press = await handlePress(frame, c.selector, 'e');
      from = (await msgs(page)).length;
      await drag(page, press, at(press.x + 60, press.y), { release: false });
      near((await rectOf(frame, c.selector)).width, before.width + 60, 0.01, `${c.selector}: the right edge follows`);
      await page.mouse.move(press.x, press.y, { steps: 5 });
      await page.mouse.up();
      await flush(page);
      expect(layoutChanges((await msgs(page)).slice(from)), `${c.selector}: nothing posted`).toEqual([]);
      // The snapshot, byte for byte: not a CSSOM reserialisation, and no empty attribute.
      expect(await slideAttr(frame, c.selector, 'style'), `${c.selector}: style`).toBe(c.style);
      expectRect(await rectOf(frame, c.selector), before, `${c.selector} after the round trip`);
      await expectHandles(frame, c.selector);
      await expectGuides(frame, [], `${c.selector}: after the round trip`);
    }

    // In flow, with fractional sizes: card 2's sizes come back to round(S0), which counts as where it
    // started, though S0 itself is not whole.
    const mount = await mountLayout(page, FLOW_ROW);
    const cardId = await pointIdOf(mount, CARD_2);
    await setPointed(page, mount, [cardId]);
    await expectHandles(mount, CARD_2);
    const start = await resizeStart(mount, CARD_2);
    expect(start.style).toBe(CARD_2_STYLE);
    expect(nearestPair([start.rect.x + start.rect.width], (await snapTargets(mount, [CARD_2])).x).distance).toBeGreaterThan(6);
    const others = await boxesOutside(mount, CARD_2);
    press = await handlePress(mount, CARD_2, 'e');
    from = (await msgs(page)).length;
    await drag(page, press, at(press.x - 40, press.y), { release: false });
    near((await rectOf(mount, CARD_2)).width, start.rect.width - 40, 0.5, 'card 2 follows the pointer');
    await page.mouse.move(press.x, press.y, { steps: 5 });
    await page.mouse.up();
    await flush(page);
    expect(layoutChanges((await msgs(page)).slice(from))).toEqual([]);
    expect(await slideAttr(mount, CARD_2, 'style')).toBe(CARD_2_STYLE);
    expectBoxesKept(await boxesOutside(mount, CARD_2), others, 'after the round trip');
    expectRect(await rectOf(mount, CARD_2), start.rect, 'card 2 after the round trip');
  });

  // ── snapping and guides ──

  test("snaps a box's centre to 640 and shows a guide during the drag, gone at the release (brief Step 1, spec §6.5, H6, H7)", async ({ page }) => {
    const frame = await mountLayout(page, SNAP);
    // Harness: the boxes where SNAP's CSS puts them, and the nearest pair of this drag.
    expectRect(await rectOf(frame, '.s-a'), { x: 70, y: 140, width: 160, height: 80 }, '.s-a');
    expectRect(await rectOf(frame, '.s-b'), { x: 860, y: 300, width: 200, height: 120 }, '.s-b');
    expectRect(await rectOf(frame, '.s-p'), { x: 300, y: 480, width: 300, height: 160 }, '.s-p');
    expectRect(await rectOf(frame, '.s-c'), { x: 400, y: 520, width: 100, height: 80 }, '.s-c');
    const targets = await snapTargets(frame, ['.s-a']);
    expect(nearestPair([557, 637, 717], targets.x)).toEqual({ candidate: 637, target: 640, distance: 3 });
    expect(nearestPair([140, 180, 220], targets.y).distance).toBeGreaterThan(6);
    const press = at(150, 180);
    await expectPressOn(frame, press, '.s-a');
    const from = (await msgs(page)).length;

    // 487 px right: the centre, at 637, snaps 3 px on to 640.
    await drag(page, press, at(press.x + 487, press.y), { snap: true, release: false });
    near((await rectOf(frame, '.s-a')).x, 560, 0.01, 'during the drag, the centre is on 640');
    await expectGuides(frame, [['x', 640]], 'during the drag');
    await page.mouse.up();
    const { msg } = await waitForMsg(page, 'edit-layout-change for the snapped move', isType('layout-change'), from);
    await expectMove(frame, msg, [{ selector: '.s-a', translate: '490px 0px' }]);
    await expectGuides(frame, [], 'after the release');
  });

  test('Alt turns snapping off: the same drag with Alt is not snapped and draws no guide, read on every mousemove, in a move and a resize (brief Step 1, H6, H7)', async ({ page }) => {
    const frame = await mountLayout(page, SNAP);
    const press = at(150, 180);
    await expectPressOn(frame, press, '.s-a');

    // The same 487 px drag with Alt held throughout (drag's default): unsnapped, no guide.
    let from = (await msgs(page)).length;
    await drag(page, press, at(press.x + 487, press.y), { release: false });
    near((await rectOf(frame, '.s-a')).x, 557, 0.01, 'during the Alt drag, unsnapped');
    await expectGuides(frame, [], 'during the Alt drag');
    await page.mouse.up();
    let { msg } = await waitForMsg(page, 'edit-layout-change for the Alt drag', isType('layout-change'), from);
    await expectMove(frame, msg, [{ selector: '.s-a', translate: '487px 0px' }]);
    await expectGuides(frame, [], 'after the Alt drag');

    // Alt pressed and released mid-drag: each mousemove reads it.
    await applyStyle(page, frame, '.s-a', SNAP_A_STYLE);
    from = (await msgs(page)).length;
    await drag(page, press, at(press.x + 487, press.y), { snap: true, release: false });
    near((await rectOf(frame, '.s-a')).x, 560, 0.01, 'snapped');
    await expectGuides(frame, [['x', 640]], 'snapped');
    await page.keyboard.down('Alt');
    await page.mouse.move(press.x + 488, press.y);
    near((await rectOf(frame, '.s-a')).x, 558, 0.01, 'Alt down: unsnapped');
    await expectGuides(frame, [], 'Alt down');
    await page.keyboard.up('Alt');
    await page.mouse.move(press.x + 487, press.y);
    near((await rectOf(frame, '.s-a')).x, 560, 0.01, 'Alt up: snapped again');
    await expectGuides(frame, [['x', 640]], 'Alt up');
    await page.mouse.up();
    ({ msg } = await waitForMsg(page, 'edit-layout-change after the Alt toggle', isType('layout-change'), from));
    await expectMove(frame, msg, [{ selector: '.s-a', translate: '490px 0px' }]);

    // A resize with Alt: the right edge, 297, stays where the pointer puts it.
    await applyStyle(page, frame, '.s-a', SNAP_A_STYLE);
    await setPointed(page, frame, [await pointIdOf(frame, '.s-a')]);
    await expectHandles(frame, '.s-a');
    const start = await resizeStart(frame, '.s-a');
    const handle = await handlePress(frame, '.s-a', 'e');
    from = (await msgs(page)).length;
    await drag(page, handle, at(handle.x + 67, handle.y), { release: false });
    await expectGuides(frame, [], 'during the Alt resize');
    await page.mouse.up();
    ({ msg } = await waitForMsg(page, 'edit-layout-change for the Alt resize', isType('layout-change'), from));
    await expectResize(page, frame, msg, '.s-a', resizeStyles(start, { width: 227, height: 80 }));
  });

  test('snapping is 6 slide px at any scale, and a guide is 1 screen px thick (spec §6.5, H6, H7, L3)', async ({ page }) => {
    const frame = await mountLayout(page, SNAP);
    const press = at(150, 180);
    await expectPressOn(frame, press, '.s-a');
    const targets = await snapTargets(frame, ['.s-a']);
    const cases: Array<{ scale: number; dx: number; distance: number; translate: string }> = [
      // Scale 0.5: 6 slide px are 3 screen px. A centre 9 slide px from 640 is not snapped...
      { scale: 0.5, dx: 481, distance: 9, translate: '481px 0px' },
      // ...and one exactly 6 slide px away is, with a guide 2 slide px thick.
      { scale: 0.5, dx: 484, distance: 6, translate: '490px 0px' },
      // Scale 2: 6 slide px are 12 screen px. A centre 5 slide px away is snapped, its guide 0.5
      // slide px thick.
      { scale: 2, dx: 485, distance: 5, translate: '490px 0px' },
    ];
    for (const c of cases) {
      const what = `scale ${c.scale}, ${c.distance} px from 640`;
      expect(nearestPair([70 + c.dx, 150 + c.dx, 230 + c.dx], targets.x), `harness: ${what}`).toEqual({
        candidate: 150 + c.dx,
        target: 640,
        distance: c.distance,
      });
      await applyStyle(page, frame, '.s-a', SNAP_A_STYLE);
      await postFromParentAndSettle(page, frame, [{ ...LAYOUT_ON, scale: c.scale }]);
      const from = (await msgs(page)).length;
      await drag(page, press, at(press.x + c.dx, press.y), { snap: true, release: false });
      await expectGuides(frame, c.distance <= 6 ? [['x', 640]] : [], what, c.scale);
      await page.mouse.up();
      const { msg } = await waitForMsg(page, `edit-layout-change at ${what}`, isType('layout-change'), from);
      await expectMove(frame, msg, [{ selector: '.s-a', translate: c.translate }]);
    }
  });

  test('a guide for each target coordinate a candidate lies within 0.5 px of, one per coordinate, in x and y; the marquee never snaps (H6, H7, L7)', async ({ page }) => {
    // .s-d's left edge is at 560.25, a quarter px from where .s-a's left lands when its centre snaps to 640.
    const frame = await mountLayout(
      page,
      snapSlide({
        html: '<div class="s-d">D</div>',
        css: '.s-d{position:absolute;left:560.25px;top:620px;width:40px;height:30px;background:#e5e7eb}',
      }),
    );
    expectRect(await rectOf(frame, '.s-d'), { x: 560.25, y: 620, width: 40, height: 30 }, 'harness: .s-d');
    const pressA = at(150, 180);
    await expectPressOn(frame, pressA, '.s-a');

    // .s-a by 487: the centre (3 px off) snaps to 640, which leaves the left edge 0.25 px from
    // .s-d's 560.25 (it was 3.25): that alignment shows too.
    let targets = await snapTargets(frame, ['.s-a']);
    expect(nearestPair([557, 637, 717], targets.x)).toEqual({ candidate: 637, target: 640, distance: 3 });
    let from = (await msgs(page)).length;
    await drag(page, pressA, at(pressA.x + 487, pressA.y), { snap: true, release: false });
    await expectGuides(frame, [['x', 560.25], ['x', 640]], 'a snap and an alignment');
    await page.mouse.up();
    let { msg } = await waitForMsg(page, 'edit-layout-change for .s-a', isType('layout-change'), from);
    await expectMove(frame, msg, [{ selector: '.s-a', translate: '490px 0px' }]);
    await expectGuides(frame, [], 'after the release');

    // .s-a by 298: the centre (2 px off) snaps to 450, where both .s-p's and .s-c's centres are:
    // one guide.
    await applyStyle(page, frame, '.s-a', SNAP_A_STYLE);
    expect(nearestPair([368, 448, 528], targets.x)).toEqual({ candidate: 448, target: 450, distance: 2 });
    from = (await msgs(page)).length;
    await drag(page, pressA, at(pressA.x + 298, pressA.y), { snap: true, release: false });
    await expectGuides(frame, [['x', 450]], 'two targets on one coordinate');
    await page.mouse.up();
    ({ msg } = await waitForMsg(page, 'edit-layout-change for .s-a again', isType('layout-change'), from));
    await expectMove(frame, msg, [{ selector: '.s-a', translate: '300px 0px' }]);
    await applyStyle(page, frame, '.s-a', SNAP_A_STYLE);

    // .s-b 82 px up: its top (2 px off) snaps to .s-a's bottom, 220, and a y guide marks it.
    targets = await snapTargets(frame, ['.s-b']);
    expect(nearestPair([218, 278, 338], targets.y)).toEqual({ candidate: 218, target: 220, distance: 2 });
    expect(nearestPair([860, 960, 1060], targets.x).distance).toBeGreaterThan(6);
    const pressB = at(900, 380);
    await expectPressOn(frame, pressB, '.s-b');
    from = (await msgs(page)).length;
    await drag(page, pressB, at(pressB.x, pressB.y - 82), { snap: true, release: false });
    await expectGuides(frame, [['y', 220]], 'a y snap');
    await page.mouse.up();
    ({ msg } = await waitForMsg(page, 'edit-layout-change for .s-b', isType('layout-change'), from));
    await expectMove(frame, msg, [{ selector: '.s-b', translate: '0px -80px' }]);
    await expectGuides(frame, [], 'after the y snap');

    // The marquee never snaps: drawn to 3 px short of .s-a's right and bottom edges, it holds
    // nothing, and draws no guide.
    const start = at(40, 100);
    await expectPressOn(frame, start, null);
    from = (await msgs(page)).length;
    await drag(page, start, at(227, 217), { snap: true, release: false });
    await expectGuides(frame, [], 'during the marquee');
    await page.mouse.up();
    ({ msg } = await waitForMsg(page, 'edit-marquee', isType('marquee'), from));
    expect(msg).toEqual({ type: 'tellr:edit-marquee', ids: [], additive: false });
  });

  test('a resize snaps its moving edge to another element, the root content box or the slide edge, with a guide; centres and the edge that stays never snap (spec §6.5, H6, H7)', async ({ page }) => {
    const frame = await mountLayout(page, SNAP);
    const aId = await pointIdOf(frame, '.s-a');
    await setPointed(page, frame, [aId]);
    await expectHandles(frame, '.s-a');
    const targets = await snapTargets(frame, ['.s-a']);
    // Harness: .s-a's left edge, which an e drag leaves where it is, sits on a target (the content
    // box's left edge, 70).
    expect(targets.x).toContain(70);
    const cases: Array<{
      what: string;
      handle: HandleName;
      by: Point;
      nearest: { candidate: number; target: number; distance: number } | 'none';
      guides: Array<['x' | 'y', number]>;
      set: { width: number; height: number; translate?: number[] };
    }> = [
      // The right edge, 297, snaps to .s-p's left, 300. One guide: the edge that stays is no candidate.
      { what: "e to .s-p's left edge", handle: 'e', by: { x: 67, y: 0 }, nearest: { candidate: 297, target: 300, distance: 3 }, guides: [['x', 300]], set: { width: 230, height: 80 } },
      // The right edge, 733, is far from every target; the centre, 401.5, is 1.5 px from .s-c's
      // left, but centres do not snap in a resize.
      { what: 'e with only its centre near a target', handle: 'e', by: { x: 503, y: 0 }, nearest: 'none', guides: [], set: { width: 663, height: 80 } },
      // The right edge, 1207, snaps to the content box's right edge, 1210.
      { what: "e to the content box's right edge", handle: 'e', by: { x: 977, y: 0 }, nearest: { candidate: 1207, target: 1210, distance: 3 }, guides: [['x', 1210]], set: { width: 1140, height: 80 } },
      // The top, 4, snaps to the slide's top edge, 0; its guide is kept inside the slide.
      { what: "n to the slide's top edge", handle: 'n', by: { x: 0, y: -136 }, nearest: { candidate: 4, target: 0, distance: 4 }, guides: [['y', 0]], set: { width: 160, height: 220, translate: [0, -140] } },
    ];
    expect(nearestPair([401.5], targets.x).distance, 'harness: the centre of the second case is near a target').toBeLessThan(6);
    for (const c of cases) {
      const axis = c.handle === 'n' ? targets.y : targets.x;
      const edge = c.handle === 'n' ? 140 + c.by.y : 230 + c.by.x;
      if (c.nearest === 'none') expect(nearestPair([edge], axis).distance, `harness: ${c.what}`).toBeGreaterThan(6);
      else expect(nearestPair([edge], axis), `harness: ${c.what}`).toEqual(c.nearest);
      await applyStyle(page, frame, '.s-a', SNAP_A_STYLE);
      await expectHandles(frame, '.s-a');
      const start = await resizeStart(frame, '.s-a');
      const press = await handlePress(frame, '.s-a', c.handle);
      const from = (await msgs(page)).length;
      await drag(page, press, at(press.x + c.by.x, press.y + c.by.y), { snap: true, release: false });
      await expectGuides(frame, c.guides, c.what);
      await page.mouse.up();
      const { msg } = await waitForMsg(page, `edit-layout-change for ${c.what}`, isType('layout-change'), from);
      await expectResize(page, frame, msg, '.s-a', resizeStyles(start, c.set));
      await expectGuides(frame, [], `after ${c.what}`);
    }
  });

  test('a ratio corner snaps only its driving edge (H5 aspect ratio, H6)', async ({ page }) => {
    const frame = await mountLayout(page, RATIO_SNAP);
    const iconId = await pointIdOf(frame, '.q-icon');
    await setPointed(page, frame, [iconId]);
    await expectHandles(frame, '.q-icon');
    const start = await resizeStart(frame, '.q-icon');
    expectRect(start.rect, { x: 400, y: 200, width: 60, height: 40 }, 'harness: the svg');
    // se by (137, 10): x's candidate ratio, 197/60, is farther from 1 than y's, 50/40, so x drives.
    // Its edge, 597, snaps to .q-box's left, 600: the scale is 200/60, so the height is 40 × 10/3,
    // whose bottom edge, 333.3, is 3.3 px from .q-box's top. It follows the ratio, not a snap.
    const targets = await snapTargets(frame, ['.q-icon']);
    expect(nearestPair([597], targets.x)).toEqual({ candidate: 597, target: 600, distance: 3 });
    expect(nearestPair([200 + (40 * 200) / 60], targets.y).distance).toBeLessThan(6);
    const press = await handlePress(frame, '.q-icon', 'se');
    let from = (await msgs(page)).length;
    await drag(page, press, at(press.x + 137, press.y + 10), { snap: true, release: false });
    await expectGuides(frame, [['x', 600]], 'the driving edge only');
    await page.mouse.up();
    let { msg } = await waitForMsg(page, 'edit-layout-change for the snapped corner', isType('layout-change'), from);
    await expectResize(page, frame, msg, '.q-icon', resizeStyles(start, { width: 200, height: Math.round((40 * 200) / 60) }));

    // With Alt, nothing snaps: the scale is 197/60.
    await applyStyle(page, frame, '.q-icon', '');
    await expectHandles(frame, '.q-icon');
    from = (await msgs(page)).length;
    await drag(page, press, at(press.x + 137, press.y + 10));
    ({ msg } = await waitForMsg(page, 'edit-layout-change for the Alt corner', isType('layout-change'), from));
    await expectResize(page, frame, msg, '.q-icon', resizeStyles(start, { width: 197, height: Math.round((40 * 197) / 60) }));
  });

  test('a ratio corner stops at the slide edge and at the minimum size with its ratio kept (H5 aspect ratio, clamps)', async ({ page }) => {
    // H5: the scale is clamped so both axes satisfy every clamp; clamping each axis on its own
    // would stretch the image at the slide edge or the minimum.
    const frame = await mountLayout(page, RATIO_SNAP);
    const iconId = await pointIdOf(frame, '.q-icon');
    await setPointed(page, frame, [iconId]);
    await expectHandles(frame, '.q-icon');
    let start = await resizeStart(frame, '.q-icon');
    expectRect(start.rect, { x: 400, y: 200, width: 60, height: 40 }, 'harness: the svg');
    // se 1000 px right and 60 down, past the frame: x's 1060/60 drives, but the bottom may grow only
    // 480 px (to 720), so the scale stops at 520/40 = 13 for both: 780×520. Its right edge, 1180,
    // is inside the slide.
    let press = await handlePress(frame, '.q-icon', 'se');
    let from = (await msgs(page)).length;
    await drag(page, press, at(press.x + 1000, press.y + 60));
    let { msg } = await waitForMsg(page, 'edit-layout-change at the slide edge', isType('layout-change'), from);
    await expectResize(page, frame, msg, '.q-icon', resizeStyles(start, { width: 780, height: 520 }));
    expectRect(await rectOf(frame, '.q-icon'), { x: 400, y: 200, width: 780, height: 520 }, 'the svg at the bottom edge');

    // MEASURE's 40×30 svg, se far up and left: the 24 px minimum width stops the scale at 0.6, so
    // it is 24×18, above the 16 px minimum height.
    const measure = await mountLayout(page, MEASURE);
    await setPointed(page, measure, [await pointIdOf(measure, '.m-icon')]);
    await expectHandles(measure, '.m-icon');
    start = await resizeStart(measure, '.m-icon');
    expectRect(start.rect, { x: 64, y: 122, width: 40, height: 30 }, 'harness: the MEASURE svg');
    press = await handlePress(measure, '.m-icon', 'se');
    from = (await msgs(page)).length;
    await drag(page, press, at(press.x - 84, press.y - 92));
    ({ msg } = await waitForMsg(page, 'edit-layout-change at the minimum', isType('layout-change'), from));
    await expectResize(page, measure, msg, '.m-icon', resizeStyles(start, { width: 24, height: 18, translate: [7, 5] }));
    expectRect(await rectOf(measure, '.m-icon'), { x: 64, y: 122, width: 24, height: 18 }, 'the svg at the minimum');
  });

  test("a moving element never snaps to its own ancestor's or descendant's edges (spec §6.5, H6)", async ({ page }) => {
    const frame = await mountLayout(page, SNAP);
    // Harness: .s-c is centred in .s-p, so their centres (450, 560) coincide; after a 5 px move
    // nothing else is within 6 px of either.
    expectRect(await rectOf(frame, '.s-p'), { x: 300, y: 480, width: 300, height: 160 }, '.s-p');
    expectRect(await rectOf(frame, '.s-c'), { x: 400, y: 520, width: 100, height: 80 }, '.s-c');
    let targets = await snapTargets(frame, ['.s-c']);
    expect(nearestPair([405, 455, 505], targets.x).distance).toBeGreaterThan(6);
    expect(nearestPair([520, 560, 600], targets.y).distance).toBeGreaterThan(6);

    // The child, 5 px right: its parent's centre, 5 px away, is no target, so it stays where the
    // pointer put it. (Were it one, the centre would snap back and the move would post nothing.)
    let press = at(420, 540);
    await expectPressOn(frame, press, '.s-c');
    let from = (await msgs(page)).length;
    await drag(page, press, at(press.x + 5, press.y), { snap: true, release: false });
    await expectGuides(frame, [], 'moving the child');
    await page.mouse.up();
    let { msg } = await waitForMsg(page, 'edit-layout-change for the child', isType('layout-change'), from);
    await expectMove(frame, msg, [{ selector: '.s-c', translate: '5px 0px' }]);

    // Control: the same child, 158 px up, does snap: its top (2 px off) to the slide's centre line.
    await applyStyle(page, frame, '.s-c', '');
    expect(nearestPair([362, 402, 442], targets.y)).toEqual({ candidate: 362, target: 360, distance: 2 });
    from = (await msgs(page)).length;
    await drag(page, press, at(press.x, press.y - 158), { snap: true, release: false });
    await expectGuides(frame, [['y', 360]], 'the child near the centre line');
    await page.mouse.up();
    ({ msg } = await waitForMsg(page, 'edit-layout-change for the child, snapped', isType('layout-change'), from));
    await expectMove(frame, msg, [{ selector: '.s-c', translate: '0px -160px' }]);

    // The parent, 5 px right: its child's centre is no target either.
    await applyStyle(page, frame, '.s-c', '');
    targets = await snapTargets(frame, ['.s-p']);
    expect(nearestPair([305, 455, 605], targets.x).distance).toBeGreaterThan(6);
    expect(nearestPair([480, 560, 640], targets.y).distance).toBeGreaterThan(6);
    press = at(320, 500);
    await expectPressOn(frame, press, '.s-p');
    from = (await msgs(page)).length;
    await drag(page, press, at(press.x + 5, press.y), { snap: true, release: false });
    await expectGuides(frame, [], 'moving the parent');
    await page.mouse.up();
    ({ msg } = await waitForMsg(page, 'edit-layout-change for the parent', isType('layout-change'), from));
    await expectMove(frame, msg, [{ selector: '.s-p', translate: '5px 0px' }]);

    // Control: the same parent, 58 px up, does snap: its top (2 px off) to .s-b's bottom, 420.
    await applyStyle(page, frame, '.s-p', '');
    expect(nearestPair([422, 502, 582], targets.y)).toEqual({ candidate: 422, target: 420, distance: 2 });
    from = (await msgs(page)).length;
    await drag(page, press, at(press.x, press.y - 58), { snap: true, release: false });
    await expectGuides(frame, [['y', 420]], "the parent near .s-b's bottom");
    await page.mouse.up();
    ({ msg } = await waitForMsg(page, 'edit-layout-change for the parent, snapped', isType('layout-change'), from));
    await expectMove(frame, msg, [{ selector: '.s-p', translate: '0px -60px' }]);
  });

  // ── the shared restore ──

  test('a move brought back to its start on an element with no style attribute leaves none, not an empty one, and posts nothing (H13, L6)', async ({ page }) => {
    // A dragged-back move posts nothing, so the stage sends no edit-apply: the frame must hold the
    // stored element exactly, or the next text edit of a list rebuilds it bare (mergeUnitEdit,
    // Addendum (Task 3)). The gesture reads nothing in the frame between the press and the
    // release, as a user's drag does not.
    const frame = await mountLayout(page, FLOW_ROW);
    expect(await slideAttr(frame, '.ad-note', 'style')).toBeNull();
    const before = await rectOf(frame, '.ad-note');
    const press = await pointOnText(frame, '.ad-note', 'medians');
    await expectPressOn(frame, press, '.ad-note');
    const from = (await msgs(page)).length;

    // 50 px right and 10 down, then back to the press, snapping off throughout.
    await withKeys(page, ['Alt'], async () => {
      await page.mouse.move(press.x, press.y);
      await page.mouse.down();
      await page.mouse.move(press.x + 50, press.y + 10, { steps: 10 });
      await page.mouse.move(press.x, press.y, { steps: 5 });
      await page.mouse.up();
    });
    await flush(page);
    const posted = (await msgs(page)).slice(from);
    expect(layoutChanges(posted), 'nothing posted').toEqual([]);
    expect(lifecycle(posted), 'no box opened').toEqual([]);
    expect(await slideAttr(frame, '.ad-note', 'style'), 'no style attribute at all').toBeNull();
    expectRect(await rectOf(frame, '.ad-note'), before, '.ad-note after the round trip');
  });

  test("edit-apply's empty style after a posted move or resize of an element with no style attribute leaves none, not an empty one (L12, H13)", async ({ page }) => {
    // The stage refuses a change by answering with the pre-gesture style text, '' for an element
    // that had none (Addendum (Task 5) frame sync). Nothing in the frame reads the attribute
    // between the gesture's CSSOM writes and the edit-apply, as in the app.
    const frame = await mountLayout(page, FLOW_ROW);
    const noteId = await pointIdOf(frame, '.ad-note');
    expect(await slideAttr(frame, '.ad-note', 'style'), 'harness: the note has no style attribute').toBeNull();
    const before = await rectOf(frame, '.ad-note');
    const press = await pointOnText(frame, '.ad-note', 'medians');
    await expectPressOn(frame, press, '.ad-note');
    let from = (await msgs(page)).length;
    await drag(page, press, at(press.x + 50, press.y + 10));
    await waitForMsg(page, 'edit-layout-change for the move', isType('layout-change'), from);
    await postFromParentAndSettle(page, frame, [{ type: 'tellr:edit-apply', items: [{ pointId: noteId, style: '' }] }]);
    expect(await slideAttr(frame, '.ad-note', 'style'), 'after a refused move: no style attribute at all').toBeNull();
    expectRect(await rectOf(frame, '.ad-note'), before, '.ad-note after the refused move');

    // The same for a resize from its e handle.
    await setPointed(page, frame, [noteId]);
    await expectHandles(frame, '.ad-note');
    const handle = await handlePress(frame, '.ad-note', 'e');
    from = (await msgs(page)).length;
    await drag(page, handle, at(handle.x - 300, handle.y));
    await waitForMsg(page, 'edit-layout-change for the resize', isType('layout-change'), from);
    await postFromParentAndSettle(page, frame, [{ type: 'tellr:edit-apply', items: [{ pointId: noteId, style: '' }] }]);
    expect(await slideAttr(frame, '.ad-note', 'style'), 'after a refused resize: no style attribute at all').toBeNull();
    expectRect(await rectOf(frame, '.ad-note'), before, '.ad-note after the refused resize');
  });
});

// ── movable boxes, Task 7 round 2: rulings G19 and G20 (task-7-context.md) ───────────────────
//
// G19: in layout mode the press on text is default-prevented and the box opens on release. A key
// pressed right after the click reached the parent page while start() focused the unit only in a
// setTimeout(0) (inline-text-edit.spec.ts:354, Defect A). So the release of a click on text focuses
// the unit and puts the caret at the press point synchronously, inside that mouseup handler. The
// test records the frame's state from a window bubble-phase mouseup listener added before the
// click: the bridge's mouseup listener is a document capture-phase one, so it has run by then, in
// the same dispatch, and a setTimeout(0) has not.
// G20: tellr:edit-pointed gains an optional `handles`. With `handles: false` the bridge draws no
// resize handles on the one pointed element (the outline stays); absent or true keeps H2 exactly.

type MouseupState = {
  editable: string | null;
  /** The frame's focus is on some unit (any data-tellr-edit element). */
  unitFocused: boolean;
  /** The frame's focus is on the recorded unit. */
  focused: boolean;
  inUnit: boolean;
  collapsed: boolean;
  text: string | null;
  offset: number;
};

/** Records, at each mouseup, the unit's state and where the selection starts (G19). */
async function recordAtMouseup(frame: FrameLocator, unitSelector: string): Promise<void> {
  await frame.locator('body').evaluate((_body, selector) => {
    const w = window as unknown as { __atMouseup: unknown[] };
    w.__atMouseup = [];
    window.addEventListener('mouseup', () => {
      const unit = document.querySelector(selector)!;
      const sel = getSelection();
      const r = sel && sel.rangeCount > 0 ? sel.getRangeAt(0) : null;
      w.__atMouseup.push({
        editable: unit.getAttribute('contenteditable'),
        unitFocused: !!document.activeElement && document.activeElement.hasAttribute('data-tellr-edit'),
        focused: document.activeElement === unit,
        inUnit: !!r && unit.contains(r.startContainer),
        collapsed: !!r && r.collapsed,
        text: r && r.startContainer.nodeType === Node.TEXT_NODE ? r.startContainer.nodeValue : null,
        offset: r ? r.startOffset : -1,
      });
    });
  }, unitSelector);
}

async function atMouseup(frame: FrameLocator): Promise<MouseupState[]> {
  return frame.locator('body').evaluate(() => (window as unknown as { __atMouseup: MouseupState[] }).__atMouseup);
}

async function clearAtMouseup(frame: FrameLocator): Promise<void> {
  await frame.locator('body').evaluate(() => {
    (window as unknown as { __atMouseup: unknown[] }).__atMouseup.length = 0;
  });
}

test.describe('edit bridge: Task 7 round 2 (movable boxes, G19, G20)', () => {
  test('G19: a click on text in layout mode focuses its box with the caret at the press during the mouseup itself', async ({ page }) => {
    const frame = await mountLayout(page, FLOW_ROW);
    const unit = await editIdOf(frame, '.ad-body');
    await recordAtMouseup(frame, '.ad-body');

    // Control: a click on a box, and a press on text that becomes a move, open no box and focus no
    // unit at their release.
    const card = await paddingPoint(frame, CARD_1);
    await expectPressOn(frame, card, CARD_1);
    await page.mouse.click(card.x, card.y);
    const note = await pointOnText(frame, '.ad-note', 'medians');
    await expectPressOn(frame, note, '.ad-note');
    await drag(page, note, at(note.x + 40, note.y + 20));
    await flushFromFrame(page, frame);
    expect((await atMouseup(frame)).map((r) => r.unitFocused)).toEqual([false, false]);
    expect(await editables(frame)).toEqual([]);
    await clearAtMouseup(frame);

    const p = await pointOnText(frame, '.ad-body', 'prediction');
    await expectPressOn(frame, p, '.ad-body');
    await page.mouse.click(p.x, p.y);
    await waitForMsg(page, 'edit-start for the p', isType('start', unit));
    expect(await atMouseup(frame)).toEqual([
      {
        editable: 'true',
        unitFocused: true,
        focused: true,
        inUnit: true,
        collapsed: true,
        text: BODY_TEXT,
        offset: BODY_TEXT.indexOf('prediction'),
      },
    ]);
    // And it is the box the user then types into, where they clicked.
    await page.keyboard.type('X');
    await expect.poll(() => innerHtml(frame, '.ad-body')).toBe(BODY_TEXT.replace('prediction', 'Xprediction'));
  });

  test('G19: the same for a bullet: the list box has focus and the caret is in that bullet at the press, during the mouseup', async ({ page }) => {
    const frame = await mountLayout(page, POSITIONED_SECTION);
    const unit = await editIdOf(frame, '.ps-list');
    const BULLET = 'Median query latency under 400 ms';
    const p = await pointOnText(frame, '.ps-list > li:nth-child(2)', 'latency');
    await expectPressOn(frame, p, '.ps-list > li:nth-child(2)');
    await recordAtMouseup(frame, '.ps-list');

    await page.mouse.click(p.x, p.y);
    await waitForMsg(page, 'edit-start for the list', isType('start', unit));
    expect(await atMouseup(frame)).toEqual([
      {
        editable: 'true',
        unitFocused: true,
        focused: true,
        inUnit: true,
        collapsed: true,
        text: BULLET,
        offset: BULLET.indexOf('latency'),
      },
    ]);
  });

  test('G20: edit-pointed with handles: false shows no resize handles on its element, and the outline stays; absent or true shows them (H2 unchanged)', async ({ page }) => {
    const frame = await mountLayout(page, FLOW_ROW);
    const cardId = await pointIdOf(frame, CARD_3);
    const noteUnit = await editIdOf(frame, '.ad-note');
    await page.mouse.move(1500, 850); // off the frame: no hover outline

    await postFromParentAndSettle(page, frame, [{ type: 'tellr:edit-pointed', ids: [cardId], handles: false }]);
    expect(await pointedOn(frame)).toEqual(asPointed([cardId]));
    expect(await outlined(frame)).toEqual([cardId]);
    await expectNoHandles(frame, 'edit-pointed with handles: false');
    // Nothing that places the overlay again brings them back while that edit-pointed is the latest:
    // layout mode posted again, an edit-apply on the element, a box opening and closing.
    await postFromParentAndSettle(page, frame, [LAYOUT_ON]);
    await expectNoHandles(frame, 'after layout mode is posted again');
    await postFromParentAndSettle(page, frame, [{ type: 'tellr:edit-apply', items: [{ pointId: cardId, style: '' }] }]);
    await expectNoHandles(frame, 'after an edit-apply');
    const p = await pointOnText(frame, '.ad-note', 'medians');
    await page.mouse.click(p.x, p.y);
    await waitForMsg(page, 'edit-start for the note', isType('start', noteUnit));
    await page.keyboard.press('Escape');
    await waitForMsg(page, 'edit-end for the note', isType('end', noteUnit));
    await expectNoHandles(frame, 'after a box opened and closed');
    expect(await pointedOn(frame)).toEqual(asPointed([cardId]));

    // Absent: H2's rule, exactly.
    await setPointed(page, frame, [cardId]);
    await expectHandles(frame, CARD_3);
    await postFromParentAndSettle(page, frame, [{ type: 'tellr:edit-pointed', ids: [cardId], handles: false }]);
    await expectNoHandles(frame, 'handles: false again');
    await postFromParentAndSettle(page, frame, [{ type: 'tellr:edit-pointed', ids: [cardId], handles: true }]);
    await expectHandles(frame, CARD_3);
    await page.mouse.move(1500, 850);
    expect(await outlined(frame)).toEqual([cardId]);
  });
});

// ── movable boxes, Task 7 fix round 1: ruling G21 (task-7-context.md, review I1) ─────────────
//
// Chart.js writes a chart canvas's display size into the canvas's own inline style at runtime
// (display, box-sizing, width, height). A stage-made edit-apply sets the whole style attribute to
// the stored text, which has none of that, so the live chart lost its size until the frame
// reloaded. G21: on a canvas that is not inside a text unit, each of display, box-sizing, width and
// height that the live inline style declares and the new text does not is kept, with its value and
// priority. Everything else, on that canvas and on every other element, is exactly the new text.
//
// Translates here have a non-zero y: Chrome's CSSOM reads `translate: 1px 0px` back as `1px`.
//
// The fixture's slide script stands in for Chart.js. Canvas #c1 gets the four declarations; #c2 gets
// them with height !important; #c3 gets them plus an opacity, which is not carried. The .tile div
// gets a script-written opacity, the scope control. The empty #p1 div (not a canvas, outside every
// text unit) gets the same four declarations as #c1, the canvas-only control.

const CHART_SCRIPT =
  '<script>(function () {' +
  'function sized(id) { var c = document.getElementById(id); c.style.display = "block";' +
  ' c.style.boxSizing = "border-box"; c.style.width = "300px"; c.style.height = "150px"; return c; }' +
  'sized("c1");' +
  'sized("c2").style.setProperty("height", "150px", "important");' +
  'sized("c3").style.opacity = "0.5";' +
  'document.querySelector(".tile").style.opacity = "0.5";' +
  'sized("p1");' +
  '})();</script>';

const CHART_SLIDE: Slide = {
  html:
    '<div class="slide">' +
    '<div class="chart-box"><canvas id="c1" width="600" height="300"></canvas></div>' +
    '<div class="chart-box"><canvas id="c2" width="600" height="300"></canvas></div>' +
    '<div class="chart-box"><canvas id="c3" width="600" height="300"></canvas></div>' +
    '<div class="tile"><h3>Tile</h3><p>Tile body</p></div>' +
    '<div id="p1"></div>' +
    CHART_SCRIPT +
    '</div>',
  css: '.slide{padding:40px}.chart-box{width:400px;margin-bottom:10px}.tile{padding:20px}',
};

/** Every declaration of the element's live inline style: property → [value, priority]. */
async function inlineDecls(frame: FrameLocator, selector: string): Promise<Record<string, [string, string]>> {
  return frame
    .locator(selector)
    .first()
    .evaluate((el) => {
      const style = (el as HTMLElement).style;
      const out: Record<string, [string, string]> = {};
      for (let i = 0; i < style.length; i++) {
        const p = style.item(i);
        out[p] = [style.getPropertyValue(p), style.getPropertyPriority(p)];
      }
      return out;
    });
}

async function sizeOf(frame: FrameLocator, selector: string): Promise<{ width: number; height: number }> {
  const r = await rectOf(frame, selector);
  return { width: r.width, height: r.height };
}

const CHART_SIZE: Record<string, [string, string]> = {
  display: ['block', ''],
  'box-sizing': ['border-box', ''],
  width: ['300px', ''],
  height: ['150px', ''],
};

/** Mounts CHART_SLIDE in layout mode and checks the stand-in script ran (a harness check). */
async function mountCharts(page: Page): Promise<FrameLocator> {
  const frame = await mountLayout(page, CHART_SLIDE);
  expect(await inlineDecls(frame, '#c1'), 'harness: the script sized #c1').toEqual(CHART_SIZE);
  expect(await sizeOf(frame, '#c1'), 'harness: #c1 renders at its inline size').toEqual({ width: 300, height: 150 });
  for (const sel of ['#c1', '#c2', '#c3']) {
    const inUnit = await frame
      .locator(sel)
      .evaluate((el) => el.closest('[data-tellr-edit]') !== null || el.parentElement!.closest('[data-tellr-edit]') !== null);
    expect(inUnit, `harness: ${sel} is not inside a text unit`).toBe(false);
  }
  return frame;
}

async function applyText(page: Page, frame: FrameLocator, selector: string, style: string, hand?: string): Promise<void> {
  const pointId = await pointIdOf(frame, selector);
  const item = hand === undefined ? { pointId, style } : { pointId, style, hand };
  await postFromParentAndSettle(page, frame, [{ type: 'tellr:edit-apply', items: [item] }]);
}

test.describe('edit bridge: edit-apply keeps a chart canvas’s runtime size (movable boxes, Task 7, G21)', () => {
  test('G21: an edit-apply on a chart canvas sets the new text and keeps its runtime display, box-sizing, width and height; its size does not change', async ({ page }) => {
    const frame = await mountCharts(page);
    const before = await sizeOf(frame, '#c1');
    await applyText(page, frame, '#c1', 'translate: 1px 2px', 'translate');
    expect(await inlineDecls(frame, '#c1')).toEqual({ translate: ['1px 2px', ''], ...CHART_SIZE });
    expect(await slideAttr(frame, '#c1', 'data-tellr-hand')).toBe('translate');
    expect(await sizeOf(frame, '#c1')).toEqual(before);
  });

  test('G21: only those four are carried: another script-written declaration on the canvas is replaced like any other', async ({ page }) => {
    const frame = await mountCharts(page);
    expect(await inlineDecls(frame, '#c3'), 'harness: #c3 also has an opacity').toEqual({
      ...CHART_SIZE,
      opacity: ['0.5', ''],
    });
    await applyText(page, frame, '#c3', 'translate: 1px 2px', 'translate');
    expect(await inlineDecls(frame, '#c3')).toEqual({ translate: ['1px 2px', ''], ...CHART_SIZE });
  });

  test('G21: a declaration the new text makes wins over the live one: a hand width of 200px, the other three carried', async ({ page }) => {
    const frame = await mountCharts(page);
    await applyText(page, frame, '#c1', 'translate: 1px 2px; width: 200px', 'translate width');
    expect(await inlineDecls(frame, '#c1')).toEqual({
      translate: ['1px 2px', ''],
      width: ['200px', ''],
      display: ['block', ''],
      'box-sizing': ['border-box', ''],
      height: ['150px', ''],
    });
    expect(await slideAttr(frame, '#c1', 'data-tellr-hand')).toBe('translate width');
    expect(await sizeOf(frame, '#c1')).toEqual({ width: 200, height: 150 });
  });

  test('G21: a carried !important keeps its priority', async ({ page }) => {
    const frame = await mountCharts(page);
    expect((await inlineDecls(frame, '#c2')).height, 'harness: the script set height !important').toEqual([
      '150px',
      'important',
    ]);
    await applyText(page, frame, '#c2', 'translate: 2px 3px', 'translate');
    expect(await inlineDecls(frame, '#c2')).toEqual({
      translate: ['2px 3px', ''],
      display: ['block', ''],
      'box-sizing': ['border-box', ''],
      width: ['300px', ''],
      height: ['150px', 'important'],
    });
    expect(await sizeOf(frame, '#c2')).toEqual({ width: 300, height: 150 });
  });

  test("G21: style '' on the canvas leaves only the carried declarations, and the marker goes", async ({ page }) => {
    const frame = await mountCharts(page);
    await applyText(page, frame, '#c1', 'translate: 3px 4px', 'translate');
    await applyText(page, frame, '#c1', '', '');
    expect(await inlineDecls(frame, '#c1')).toEqual(CHART_SIZE);
    expect(await slideAttr(frame, '#c1', 'data-tellr-hand')).toBeNull();
    expect(await sizeOf(frame, '#c1')).toEqual({ width: 300, height: 150 });
  });

  test('G21 scope (a pin): any other element gets exactly the new text, a script-written declaration included', async ({ page }) => {
    const frame = await mountCharts(page);
    expect(await inlineDecls(frame, '.tile'), 'harness: the script set the tile’s opacity').toEqual({
      opacity: ['0.5', ''],
    });
    await applyText(page, frame, '.tile', 'translate: 1px 2px', 'translate');
    expect(await slideAttr(frame, '.tile', 'style')).toBe('translate: 1px 2px');
    expect(await slideAttr(frame, '.tile', 'data-tellr-hand')).toBe('translate');
    await applyText(page, frame, '.tile', '', '');
    expect(await slideAttr(frame, '.tile', 'style')).toBeNull();
  });

  test('G21 scope (a pin): only a canvas carries: a div outside every text unit loses a script-written display, box-sizing, width and height', async ({ page }) => {
    const frame = await mountCharts(page);
    const p1 = frame.locator('#p1');
    expect(await p1.evaluate((el) => el.tagName), 'harness: #p1 is not a canvas').toBe('DIV');
    expect(
      await p1.evaluate((el) => el.closest('[data-tellr-edit]') !== null),
      'harness: #p1 is not inside a text unit',
    ).toBe(false);
    expect(await inlineDecls(frame, '#p1'), 'harness: the script sized #p1 like #c1').toEqual(CHART_SIZE);
    await applyText(page, frame, '#p1', 'translate: 1px 2px', 'translate');
    expect(await slideAttr(frame, '#p1', 'style')).toBe('translate: 1px 2px');
    expect(await inlineDecls(frame, '#p1')).toEqual({ translate: ['1px 2px', ''] });
    expect(await slideAttr(frame, '#p1', 'data-tellr-hand')).toBe('translate');
    await applyText(page, frame, '#p1', '', '');
    expect(await slideAttr(frame, '#p1', 'style')).toBeNull();
  });
});
