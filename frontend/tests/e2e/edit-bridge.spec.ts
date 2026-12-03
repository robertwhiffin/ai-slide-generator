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
 */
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
  [field: string]: unknown;
};

// ── harness ──────────────────────────────────────────────────────────────────

/** Builds a slide document and mounts it in a frame over the app page. */
async function mountFrame(
  page: Page,
  frameId: string,
  slideHtml: string,
  withBridge: boolean,
  left: number,
): Promise<void> {
  await page.evaluate(
    async ({ frameId, slideHtml, withBridge, left }) => {
      const sd = await import('/src/services/slideDocument.ts');
      const ie = await import('/src/services/inlineEdit.ts');
      const srcdoc = sd.buildSlideDocument(ie.annotateEditableUnits(slideHtml).html, {
        ...(withBridge ? { includeEditBridge: true } : {}),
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
    { frameId, slideHtml, withBridge, left },
  );
}

/** Mounts the bridge frame and waits for the bridge to report ready. */
async function mountBridge(page: Page, slideHtml: string = FIXTURE): Promise<FrameLocator> {
  await setupMocks(page);
  await page.goto('/');
  await mountFrame(page, FRAME_ID, slideHtml, true, 0);
  const frame = page.frameLocator(`#${FRAME_ID}`);
  // Harness check first: the frame rendered the annotated slide. A failure after this line is
  // about the bridge, not the harness.
  await expect(frame.locator('[data-tellr-edit]').first()).toBeAttached();
  await waitForMsg(page, 'tellr:edit-ready', isType('ready'));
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
