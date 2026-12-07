# In-place Text Editing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. In this repo also load `executing-plans-tellr` (CLAUDE.md). Steps use checkbox (`- [ ]`) syntax for tracking.

Execution: chained

**Goal:** Replace the slide editor pop-up with always-on, in-place text editing on the slide stage: click text, type, click away to save; B/I/U and Add-bullet from a floating bar; Enter/Backspace add and remove bullets.

**Architecture:** The stage iframe stays sandboxed (`allow-scripts`, opaque origin). When the viewer may edit, the parent annotates the stored slide HTML with `data-tellr-edit` ids on each editable unit and `buildSlideDocument` adds a trusted **edit bridge** script that makes one unit `contenteditable` at a time and talks to the parent over `postMessage` (`tellr:edit-*`). On commit the parent merges the unit's sanitised content into its **annotated copy of the stored HTML** — never the live DOM — strips the annotations and saves through the existing `PATCH /api/slides/{index}`. The ribbon, presentation mode, exports and read-only stage are untouched.

**Tech Stack:** React 19 + TypeScript, Vite, Vitest (jsdom), Playwright (Chromium), FastAPI (one string change).

**Spec:** `docs/superpowers/specs/2026-12-02-inline-text-editing-design.md`

## Global Constraints

- Every slide iframe document goes through `buildSlideDocument` (`frontend/src/services/slideDocument.ts`); its `SLIDE_CSP` is not changed.
- The stage iframe keeps `sandbox="allow-scripts"` (never `allow-same-origin`) and `tabIndex={-1}`. Only its `pointerEvents` changes, and only while editable.
- When the stage is **not** editable its `srcDoc` is byte-identical to today's: `buildSlideDocument(slide.html, { css, externalScripts, scripts: slide.scripts || '', extraHeadStyle: SLIDE_PREVIEW_RESET_STYLE })`.
- All bridge messages use the `tellr:edit-` type prefix. Never post `tellr:slide-key` from the stage: `PresentationMode.tsx:353` consumes that type without a source check.
- `ThumbnailRibbon`, `PresentationMode`, exports and every read-only surface get no annotation and no bridge.
- Editable ⇔ `!readOnly && !!onSlideChange && !!sessionId && !insertDisabled` (the same gate as the existing editing controls; `insertDisabled` is AppLayout's `isGenerating`).
- Deck-mode agnostic: Agent and Legacy decks behave the same. No change to the Legacy engine, the agent graph or the deck spec.
- The only backend change is the save-point description in `chat_service.update_slide`: `f"Edited slide {index + 1}"`.
- Exact copy (n is the slide's 1-based position at save time):
  - status chip: `Saving…` · `Saved` · `Not saved` with a `Retry` button
  - 409: `Your edit to slide ${n} wasn't saved because the deck was busy or had changed. Showing the latest version.`
  - 423: `Your edit to slide ${n} wasn't saved because someone else is editing this deck.`
  - slide gone: `Your edit wasn't saved because the slide was removed.`
- Commands (run from the worktree root unless stated):
  - unit: `cd frontend && NODE_OPTIONS=--no-experimental-webstorage npx vitest run <path>` (Node 26 has no `localStorage` in jsdom without the flag)
  - e2e: `cd frontend && npx playwright test <spec>`. **Before every Playwright run, `lsof -iTCP:3000 -sTCP:LISTEN`**: `playwright.config.ts` has `reuseExistingServer: true`, so a dev server from another worktree on :3000 would be tested instead of this one. If one is listening and is not this worktree's, stop and report.
  - typecheck `cd frontend && npx tsc -b` · lint `cd frontend && npx eslint <files>` · python `uv run pytest <path> -q`
- Commit messages end with `Co-authored-by: Isaac <no-reply@databricks.com>`.

## Review Focus

1. **Click from one box straight into another on the same slide** — the first box saves, the iframe must NOT reload (a reload kills the second box's caret). Pinned in Task 3 (own-save keeps `srcDoc`) and Task 4 e2e (`two boxes in a row`).
2. **Click a thumbnail or the next arrow while a box is being edited** — the edit saves to the slide it was typed on, not the newly shown slide. Pinned in Task 3 (`commit from a replaced iframe`) and Task 4 e2e (`paging mid-edit`).
3. **Paste from Google Docs/Word** — arrives as plain text; no `<span style>`/`<font>` reaches the saved HTML. Pinned in Task 2 bridge contract and Task 1 sanitiser.
4. **Clicking Optimize / Generate image right after typing** — the text save completes before the turn starts (else the save 409s against the turn's session lock). Pinned in Task 4 (`optimize waits for the text save`).
5. **Real generated slides** — charts (SVG/canvas), design-system `<section>` wrappers, page-number marker spans (`<span data-tellr-slide="number">`), accent spans inside titles all survive an edit elsewhere on the slide. Pinned in Task 1 over all 18 fixtures in `tests/fixtures/export_fidelity/slides/`.

---

### Task 1: The editing model — annotate, sanitise, merge

**Models:** test=opus impl=sonnet

**Files:**
- Create: `frontend/src/services/inlineEdit.ts`
- Test: `frontend/src/services/inlineEdit.test.ts`

**Interfaces:**
- Produces:
  ```ts
  export const EDIT_ID_ATTR = 'data-tellr-edit';
  export const EDIT_KIND_ATTR = 'data-tellr-edit-kind';
  export const MAX_UNIT_HTML_LENGTH = 20_000;
  export type UnitKind = 'text' | 'list';
  export interface AnnotatedSlide { html: string; unitCount: number }
  export function annotateEditableUnits(html: string): AnnotatedSlide;
  export function mergeUnitEdit(annotatedHtml: string, id: string, editedInnerHtml: string):
    { html: string; changed: boolean } | null;
  export function stripEditAnnotations(annotatedHtml: string): string;
  ```

**The unit rule** (decides which elements are editable; ids are document-order indices `"0"`, `"1"`, …):
- `SKIP` = `script style svg canvas img video audio iframe object embed picture math template noscript input textarea select button`.
- `INLINE` = `a abbr b bdi bdo br cite code data del dfn em font i ins kbd label mark q s samp small span strong sub sup time u var wbr`.
- An element is **inline-only** when every child element is in `INLINE` and itself inline-only, and no descendant is in `SKIP`.
- **Text unit:** not in `INLINE`/`SKIP`, not `ul`/`ol`, inline-only, non-blank `textContent`, not a direct child of `<body>`, not carrying class `slide`, and not inside a list unit.
- **List unit:** a `ul`/`ol` whose element children are all `li` (≥ 1), each `li` inline-only, non-blank text, not inside another unit. Its `li`s are not units.
- Parse with `new DOMParser().parseFromString(html, 'text/html')` and serialise `doc.body.innerHTML`.

**The sanitiser** (applied by `mergeUnitEdit` to `editedInnerHtml`, with the original unit element in hand):
- Signature of an element = lower-case tag + its attributes sorted by name. An element whose signature matches an element in the original unit's subtree is kept as is.
- Otherwise: `b strong i em u` kept with no attributes; `br` kept; in a list unit, top-level `li` kept (attributes dropped unless the signature matches an original `li`); `div`/`p` unwrapped, with a `<br>` inserted where one separated content; anything else unwrapped (children kept).
- In a list unit, top-level text or inline content outside an `li` is wrapped in a new `<li>`; `li`s whose text is blank are dropped.
- `data-tellr-edit*` and `contenteditable` attributes are removed everywhere.
- `U+00A0` becomes `U+0020` unless the original unit's `textContent` contained `U+00A0`.
- `editedInnerHtml.length > MAX_UNIT_HTML_LENGTH` or an unknown `id` → `null`.
- `changed` is `false` when the sanitised content serialises equal to the unit's current `innerHTML`.

- [ ] **Step 1: Write the failing tests** in `inlineEdit.test.ts`. Load the 18 fixtures with `fs.readdirSync(path.resolve(__dirname, '../../../tests/fixtures/export_fidelity/slides'))`. Helper `canon(html) = new DOMParser().parseFromString(html,'text/html').body.innerHTML`.
  - `annotate then strip is DOM-equivalent for every fixture`: `canon(stripEditAnnotations(annotateEditableUnits(f).html)) === canon(f)`.
  - `every fixture has at least one unit, and no unit is or contains svg/canvas/img`: `unitCount > 0`; for each `[data-tellr-edit]`, `el.querySelector('svg,canvas,img') === null` and `el.closest('svg') === null`.
  - `ids are 0..n-1 in document order and the slide root is never a unit`.
  - `editing unit k changes only unit k` (for each fixture, k = first and last unit): merge `'Replaced'`, strip, then compare `canon` of both trees with unit k's children removed from each — equal; unit k's `textContent === 'Replaced'`.
  - `a list is one unit; its li are not`: `<div class="slide"><ul><li>a</li><li>b</li></ul></div>` → one unit, kind `list`; `li` has no `data-tellr-edit`.
  - `nested lists are not list units`; `a div with a canvas child is not a unit`; `a heading containing an accent span is one unit`.
  - sanitiser cases (each asserts the stripped saved HTML):
    - `<span style="font-weight:700">x</span>` pasted into `<h1>Title</h1>` → `<h1>Titlex</h1>` style-free.
    - `<b class="z">B</b>` → `<b>B</b>`; existing `<span class="accent">Q3</span>` in the original title survives a retype of the other words.
    - `<span data-tellr-slide="number">3</span>` in a footer unit survives an edit to the footer text.
    - `Line<div>two</div>` in a text unit → `Line<br>two`.
    - list edit `<li>a</li><li><br></li>stray` → `<li>a</li><li>stray</li>`.
    - `a b` → `a b`; but when the original had ` `, it is kept.
    - unchanged content → `changed === false`; unknown id → `null`; 20 001-char content → `null`.
- [ ] **Step 2: Run to verify they fail.** Run: `cd frontend && NODE_OPTIONS=--no-experimental-webstorage npx vitest run src/services/inlineEdit.test.ts` — Expected: FAIL, module `./inlineEdit` not found.
- [ ] **Step 3: Implement** the three functions and constants in `frontend/src/services/inlineEdit.ts` to the rules above.
- [ ] **Step 4: Run to verify they pass.** Same command — Expected: PASS. Then `cd frontend && npx tsc -b && npx eslint src/services/inlineEdit.ts src/services/inlineEdit.test.ts` — clean.
- [ ] **Step 5: Commit** `feat(editor): editable-unit model — annotate, sanitise, merge slide text edits`.

---

### Task 2: The edit bridge and its message protocol

**Models:** test=opus impl=opus

**Files:**
- Create: `frontend/src/services/editBridgeProtocol.ts`
- Modify: `frontend/src/services/slideDocument.ts` (new constants + one option)
- Test: `frontend/src/services/editBridgeProtocol.test.ts`, `frontend/src/services/slideDocument.editBridge.test.ts`, `frontend/tests/e2e/edit-bridge.spec.ts`

**Interfaces:**
- Consumes: `annotateEditableUnits`, `EDIT_ID_ATTR`, `EDIT_KIND_ATTR` (Task 1).
- Produces:
  ```ts
  // editBridgeProtocol.ts
  export type FormatCommand = 'bold' | 'italic' | 'underline' | 'addBullet';
  export interface SelectionRect { x: number; y: number; width: number; height: number } // slide CSS px
  export type BridgeToParent =
    | { type: 'tellr:edit-ready'; unitCount: number }
    | { type: 'tellr:edit-start'; id: string; kind: 'text' | 'list' }
    | { type: 'tellr:edit-commit'; id: string; html: string }
    | { type: 'tellr:edit-cancel'; id: string }
    | { type: 'tellr:edit-end'; id: string }
    | { type: 'tellr:edit-selection'; id: string; rect: SelectionRect | null;
        marks: { bold: boolean; italic: boolean; underline: boolean } }
    | { type: 'tellr:edit-key'; key: string; shiftKey: boolean; ctrlKey: boolean; metaKey: boolean; altKey: boolean }
    | { type: 'tellr:edit-wheel'; deltaY: number };
  export type ParentToBridge = { type: 'tellr:edit-format'; command: FormatCommand };
  export function parseBridgeMessage(data: unknown): BridgeToParent | null; // strict shape check
  // slideDocument.ts
  export const EDIT_BRIDGE_SCRIPT: string;   // <script id="tellr-edit-bridge">…</script>
  export const EDIT_BRIDGE_STYLE: string;
  // SlideDocumentOptions gains: includeEditBridge?: boolean
  ```

**Bridge behaviour** (the script is authored here and trusted; it runs inside the sandboxed slide):
- On load: `execCommand('styleWithCSS', false, false)`; post `edit-ready` with the count of `[data-tellr-edit]`.
- `mousedown` inside a unit (`closest('[data-tellr-edit]')`): exit any other active unit first (with commit); set `contenteditable="true"`, remember `innerHTML`, post `edit-start {id, kind}`. If the caret did not land in the unit after the click, place it with `document.caretRangeFromPoint`.
- `mousedown` outside every unit: exit the active unit (with commit); `preventDefault()`.
- Exit with commit (on `focusout` of the unit, Tab, outside mousedown): if `innerHTML` differs from the remembered value, post `edit-commit {id, html: innerHTML}`; remove `contenteditable`; post `edit-end`. Idempotent per unit.
- While editing — `Escape`: restore the remembered `innerHTML`, post `edit-cancel` then `edit-end`, remove `contenteditable`, blur. `Enter`/`Shift+Enter` in a text unit and `Shift+Enter` in a list: `preventDefault` + `insertLineBreak`. `Enter` in a list: native (new `li`). `Mod+B/I/U` (`metaKey||ctrlKey`): `preventDefault` + `execCommand('bold'|'italic'|'underline')`. `Tab`: `preventDefault` + exit with commit. No key or wheel is forwarded while editing.
- Not editing — `keydown`: post `edit-key` (and `preventDefault` for arrow/Page/Home/End). `wheel`: post `edit-wheel {deltaY}`.
- `paste` while editing: `preventDefault`; take `text/plain`; split on `\r?\n`; join segments with `insertLineBreak` (text unit) or `insertParagraph` (list unit), inserting each with `insertText`. `drop`/`dragover` into units: `preventDefault`.
- `selectionchange` while editing: post `edit-selection` with the range's `getBoundingClientRect()` when non-collapsed and inside the unit (else `rect: null`), and `queryCommandState` marks.
- `message` with `e.source === window.parent` and type `tellr:edit-format`, while editing: run the command (`addBullet` only in a list unit: caret to end of the current `li`, `insertParagraph`), then post `edit-selection`.
- `EDIT_BRIDGE_STYLE`: `[data-tellr-edit]{cursor:text}` · `[data-tellr-edit]:hover{outline:1.5px solid rgba(59,130,246,.55);outline-offset:2px}` · `[data-tellr-edit][contenteditable="true"]{outline:2px solid #2563eb;outline-offset:2px}` — outlines only, no layout-affecting properties.

- [ ] **Step 1: Write the failing unit tests.**
  - `editBridgeProtocol.test.ts`: `parseBridgeMessage` accepts one valid sample of each of the 8 variants (returns it); rejects a wrong `type`, the `tellr:slide-key` type, a missing/ill-typed field (`id: 3`, `html: null`, `rect: {x:'1'}`), `null`, a string.
  - `slideDocument.editBridge.test.ts`: with `includeEditBridge: true` the document contains `id="tellr-edit-bridge"` and `EDIT_BRIDGE_STYLE`, after the slide body, and the CSP meta string is exactly `SLIDE_CSP`; without the option (and with `includeKeyBridge`) neither appears; the bridge never posts `tellr:slide-key` (`EDIT_BRIDGE_SCRIPT` does not contain that string).
- [ ] **Step 2: Write the failing bridge contract spec** `frontend/tests/e2e/edit-bridge.spec.ts`. `setupMocks(page)`, `page.goto('/')`, then in `page.evaluate` import `/src/services/slideDocument.ts` and `/src/services/inlineEdit.ts`, build `buildSlideDocument(annotateEditableUnits(FIXTURE).html, { includeEditBridge: true, extraHeadStyle: SLIDE_PREVIEW_RESET_STYLE })`, append a fixed 1280×720 `<iframe id="bridge-under-test" sandbox="allow-scripts" srcdoc=…>` on top of the page, and push every `message` into `window.__msgs`. `FIXTURE` = `<div class="slide"><h1>Old title</h1><p>Body text</p><ul><li>One</li><li>Two</li></ul><div class="chart"><canvas></canvas></div></div>`. Drive it with `page.frameLocator('#bridge-under-test')`. Tests:
  - `ready reports the unit count` (3).
  - `click → start, type, click outside → commit then end` (commit `html` contains the typed text; `contenteditable` gone).
  - `no change → end without commit`.
  - `Escape reverts and reports cancel` (innerHTML restored; messages `edit-cancel`, `edit-end`; no commit).
  - `Enter in a heading inserts <br>, not a block`; `Enter in a list adds an li`.
  - `ControlOrMeta+b bolds the selection` (commit html contains `<b>`).
  - `a tellr:edit-format bold message from the parent bolds the selection`.
  - `paste of text/html inserts plain text` (dispatch a `ClipboardEvent('paste')` with a `DataTransfer` holding `text/html` `<span style="color:red">Red</span>` and `text/plain` `Red`; commit html contains `Red`, no `span`).
  - `keys and wheel are forwarded only when not editing`.
  - `selection reports a rect and marks` (select a bold word → `rect` non-null, `marks.bold === true`).
  - `Tab commits and ends`.
- [ ] **Step 3: Run to verify they fail.** `cd frontend && NODE_OPTIONS=--no-experimental-webstorage npx vitest run src/services/editBridgeProtocol.test.ts src/services/slideDocument.editBridge.test.ts` — FAIL (missing exports). Check :3000 (Global Constraints), then `cd frontend && npx playwright test tests/e2e/edit-bridge.spec.ts` — FAIL.
- [ ] **Step 4: Implement** `editBridgeProtocol.ts`, `EDIT_BRIDGE_SCRIPT`, `EDIT_BRIDGE_STYLE` and the `includeEditBridge` option (append the style inside `<style>` after `extraHeadStyle`, and the script after the slide scripts and any key bridge).
- [ ] **Step 5: Run to verify they pass.** Both commands — PASS. `npx tsc -b` and eslint on the touched files — clean. Run `uv run pytest tests/unit/test_export_csp.py tests/unit/test_preview_box_model_parity.py -q` — PASS (the CSP and reset literals are unchanged).
- [ ] **Step 6: Commit** `feat(editor): sandboxed edit bridge and its postMessage protocol`.

---

### Task 3: An editable stage

**Models:** test=opus impl=opus

**Files:**
- Modify: `frontend/src/components/SlideViewer/SlideStage.tsx`
- Create: `frontend/src/components/SlideViewer/FormatBar.tsx`
- Test: `frontend/src/components/SlideViewer/SlideStage.edit.test.tsx`

**Interfaces:**
- Consumes: Task 1 (`annotateEditableUnits`, `mergeUnitEdit`, `stripEditAnnotations`), Task 2 (`parseBridgeMessage`, `ParentToBridge`, `includeEditBridge`).
- Produces:
  ```ts
  export type TextCommitResult =
    | { status: 'saved'; html: string }   // html = what the server stored (PATCH response .html)
    | { status: 'rejected' }              // 409/423/slide gone: the viewer already told the user and refreshed
    | { status: 'failed' };               // network/5xx: the stage offers Retry
  interface SlideStageProps {
    slides: Slide[]; css: string; externalScripts: string[];
    editable?: boolean;                                           // default false
    onCommitText?: (slideId: string, html: string) => Promise<TextCommitResult>;
  }
  // FormatBar.tsx
  export const FormatBar: React.FC<{
    top: number; left: number;                                    // px, relative to the stage root
    marks: { bold: boolean; italic: boolean; underline: boolean };
    showAddBullet: boolean;
    onCommand: (command: FormatCommand) => void;
  }>;
  ```
  Test ids: `format-bar`, `format-bold`, `format-italic`, `format-underline`, `format-add-bullet` (buttons carry `aria-label` Bold/Italic/Underline/Add bullet and `aria-pressed`); status chip `stage-edit-status`; retry button `stage-edit-retry`.

**Behaviour to implement:**
- Editable: annotate the current slide's `html`, build with `includeEditBridge: true`, iframe `pointerEvents: 'auto'`. Not editable: exactly today's `srcDoc` and `pointerEvents: 'none'`.
- Keep a live record for the shown slide: `{ slideId, annotatedHtml, storedHtml, srcDoc }`. When the incoming `slide.slide_id` and `slide.html` equal the record's `slideId` and `storedHtml`, reuse the record's `srcDoc` (no reload). Anything else re-annotates.
- `message` listener: `parseBridgeMessage(e.data)`; `edit-ready/start/selection/key/wheel` accepted only when `e.source === iframe.contentWindow`. `edit-start` opens a session `{ source, slideId, unitId, kind, baseAnnotatedHtml }` from the live record. `edit-commit/cancel/end` accepted only when `e.source === session.source` and `id === session.unitId`, **even if the iframe has since been replaced** (paging mid-edit).
- On commit: `mergeUnitEdit(session.baseAnnotatedHtml, id, html)`; `null` or `!changed` → nothing. Else update the live record's `annotatedHtml` if it is still that slide, chip `Saving…`, `await onCommitText(session.slideId, stripEditAnnotations(merged.html))`: `saved` → record `storedHtml = result.html` (if still that slide), chip `Saved` (hide after 1500 ms); `rejected` → hide chip; `failed` → chip `Not saved` + `Retry`, which re-sends `stripEditAnnotations(record.annotatedHtml)` for that slide.
- `edit-end`: close the session, hide the bar, focus the stage root (give it `tabIndex={-1}` and `outline-none`) so window-level paging works at once.
- `edit-key`: the same key map as `SlideViewer`'s window handler (`ArrowRight/ArrowDown/PageDown` → `next`, `ArrowLeft/ArrowUp/PageUp` → `prev`, `Home` → `first`, `End` → `last`). `edit-wheel`: through the existing threshold + cooldown logic. The stage's own `onWheel` does nothing while a session is open.
- `edit-selection`: show `FormatBar` above the rect: `left = frameLeft + rect.x * scale`, `top = frameTop + rect.y * scale - barHeight - 8`, clamped inside the stage (below the rect if it would go above the top). The bar renders at app scale (not inside the transformed frame). Buttons use `onMouseDown={e => e.preventDefault()}` so the iframe keeps focus and selection; `onCommand` posts `{ type: 'tellr:edit-format', command }` to `iframe.contentWindow` with target origin `'*'`. `showAddBullet` = session kind is `list`.

- [ ] **Step 1: Write the failing tests** in `SlideStage.edit.test.tsx` (render inside `ViewerProvider`; post bridge messages with `window.dispatchEvent(new MessageEvent('message', { data, source: frame.contentWindow }))`; `vi.useFakeTimers()` where the chip timeout matters):
  - `not editable: srcDoc equals today's document and pointer-events is none`.
  - `editable: srcDoc carries data-tellr-edit ids and the bridge; pointer-events is auto`.
  - `start + commit calls onCommitText with the merged, stripped html` (contains new text; no `data-tellr-edit`).
  - `messages from another source are ignored` (`source: null` and `source: window`).
  - `commit from a replaced iframe still saves the slide it was typed on` (start on slide 0, rerender at index 1, commit with the old window as source → `onCommitText('slide-0', …)`).
  - `own save keeps the iframe` (after `saved`, rerender with `slide.html === result.html` → `srcDoc` unchanged; a different `html` → `srcDoc` changes).
  - `status chip shows Saving…, then Saved, then hides`; `failed shows Not saved and Retry re-sends the same html`; `rejected hides the chip`.
  - `edit-key ArrowRight pages; edit-wheel pages once per cooldown; stage wheel does nothing while editing`.
  - `edit-end focuses the stage root`.
  - `selection shows the format bar; Bold posts tellr:edit-format to the frame` (spy `frame.contentWindow.postMessage`); `Add bullet shows only for list units`; `mousedown on a bar button is default-prevented`.
- [ ] **Step 2: Run to verify they fail.** `cd frontend && NODE_OPTIONS=--no-experimental-webstorage npx vitest run src/components/SlideViewer/SlideStage.edit.test.tsx` — FAIL.
- [ ] **Step 3: Implement** `FormatBar.tsx` and the `SlideStage` changes above.
- [ ] **Step 4: Run to verify they pass**, plus the existing viewer suite `npx vitest run src/components/SlideViewer` — all PASS. `npx tsc -b`, eslint on touched files — clean.
- [ ] **Step 5: Commit** `feat(editor): editable slide stage with floating format bar`.

---

### Task 4: Wire the viewer; retire the pop-up's entry point

**Models:** test=opus impl=sonnet

**Files:**
- Modify: `frontend/src/components/SlideViewer/SlideViewer.tsx`
- Modify: `frontend/tests/e2e/slide-viewer.spec.ts`, `frontend/tests/e2e/slide-operations-ui.spec.ts`, `frontend/tests/e2e/viewer-readonly.spec.ts`
- Create: `frontend/tests/e2e/inline-text-edit.spec.ts`
- Test: `frontend/src/components/SlideViewer/SlideViewer.textEdit.test.tsx`

**Interfaces:**
- Consumes: `SlideStage` `editable` / `onCommitText`, `TextCommitResult` (Task 3); `api.updateSlide(index, html, sessionId)` (returns the server's `{ index, slide_id, html }`), `api.getSlides`, `isVersionConflict`.
- Produces: `handleCommitText(slideId: string, html: string): Promise<TextCommitResult>` inside `ViewerBody`.

**Behaviour to implement:**
- Remove the "Edit slide HTML" toolbar button (`stage-edit-slide`), the `HTMLEditorModal` render and import, `isEditing` state, and `handleUpdateSlide`. Keep `indexWhenOpened` (the delete dialog uses it). Drop `isEditing` from the keyboard effect.
- Pass `editable={!readOnly && !!onSlideChange && !!sessionId && !insertDisabled}` and `onCommitText={handleCommitText}` to `SlideStage`.
- `handleCommitText`: index = position of `slideId` in the current deck; `-1` → error toast (slide gone copy), `rejected`. Else bump `deckEditCounterRef`, `api.updateSlide(index, html, sessionId)`, refetch with `api.getSlides`, `onSlideChange` when the counter still matches, `onVerificationComplete?.()`, return `{ status: 'saved', html: response.html }`. `ApiError` 409 → 409 toast, `refreshDeck()`, `rejected`; 423 → 423 toast, `refreshDeck()`, `rejected`; anything else → `failed` (no toast; the stage chip says it).
- Track the in-flight save in `pendingTextSaveRef: Promise<unknown> | null`; `handleOptimize` and the Generate-image open handler `await` it before acting.

- [ ] **Step 1: Write the failing unit tests** in `SlideViewer.textEdit.test.tsx` (harness as `SlideViewer.imageAction.test.tsx`: api mocked, ToastProvider, in-memory localStorage):
  - `no Edit slide HTML button`.
  - `editable only for an editor outside a turn` (frame `pointer-events` `auto` vs `none` for `readOnly`, missing `onSlideChange`, `insertDisabled`).
  - `a commit saves by slide id, refreshes, returns saved` (reorder the deck so the slide's position differs from where editing began → `updateSlide` gets the new index).
  - `409 shows the busy copy and refreshes`; `423 shows the lock copy`; `500 returns failed without a toast`; `slide gone shows its copy`.
  - `optimize waits for the text save` (deferred `updateSlide`; click `stage-optimize-layout`; `onSendMessage` not called until resolved).
- [ ] **Step 2: Write the failing e2e spec** `inline-text-edit.spec.ts`: `setupMocks`, `mockSessionWithSlides`, empty contributors (as `slide-viewer.spec.ts`), and routes for `GET …/slides` (serves a mutable 3-slide deck) and `PATCH …/api/slides/*` (records the body, writes it into the deck, replies `{ index, slide_id, html }`). Slide 0: `<div class="slide"><h1>Old <span class="accent">title</span></h1><p>Body text here</p><ul><li>One</li><li>Two</li><li>Three</li></ul><div class="chart"><canvas id="c1"></canvas></div><div class="footer">Deck · <span data-tellr-slide="number">1</span></div></div>`. Tests:
  - `retype a paragraph and click away saves it` — PATCH `/api/slides/0` html has the new text, still has `<canvas id="c1">`, the accent span and the marker span; chip `Saved`.
  - `arrow keys page right after an edit` — `stage-position` reads `2 / 3` after `ArrowRight` with no extra click.
  - `Escape reverts without saving` — no PATCH.
  - `bold from the format bar` — double-click a word, `format-bar` visible, click `format-bold`, click away → html has `<b>`.
  - `Enter adds a bullet and Backspace removes an empty one` — 4 `li` saved, then back to 3.
  - `two boxes in a row` — edit the `h1`, click straight into the `p`, type, click away → 2 PATCHes; the second contains both edits.
  - `paging mid-edit saves to the slide it was typed on` — type in slide 0, click `ribbon-thumb-1` → PATCH `/api/slides/0`.
  - `wheel over the slide pages one slide per gesture when not editing`.
- [ ] **Step 3: Update the existing e2e specs.** `slide-viewer.spec.ts`: delete `stage-edit-slide opens the HTML editor modal`. `slide-operations-ui.spec.ts`: replace the `EditSlide` describe with one test, `clicking slide text makes it editable` (frame `h1` gets `contenteditable="true"`). `viewer-readonly.spec.ts:58`: replace the `stage-edit-slide` count check with: clicking the frame's first heading leaves no `[contenteditable="true"]` and no `[data-tellr-edit]` in the frame.
- [ ] **Step 4: Run to verify the new tests fail.** Vitest on `SlideViewer.textEdit.test.tsx` — FAIL; check :3000, then `npx playwright test tests/e2e/inline-text-edit.spec.ts` — FAIL.
- [ ] **Step 5: Implement** the `SlideViewer` changes.
- [ ] **Step 6: Run to verify they pass.** Vitest on `src/components/SlideViewer` — PASS. Playwright on `inline-text-edit.spec.ts slide-viewer.spec.ts slide-operations-ui.spec.ts viewer-readonly.spec.ts edit-bridge.spec.ts` — PASS (record any pre-existing failure by cause, per the skill's §3). `npx tsc -b` and eslint — clean.
- [ ] **Step 7: Commit** `feat(editor): edit slide text in place; drop the pop-up editor button`.

---

### Task 5: Remove the old editor, reword the save point, update the docs

**Models:** test=sonnet impl=haiku

**Files:**
- Delete: `frontend/src/components/SlidePanel/HTMLEditorModal.tsx`, `VisualEditorPanel.tsx`, `ElementTreeView.tsx`, `visualEditor.types.ts`, `treeParser.ts`, `SlidePanel.tsx`, `SlideTile.tsx` (the last two are imported nowhere — `grep -rn "SlidePanel/SlidePanel\|SlidePanel/SlideTile" frontend/src` is empty; keep `VerificationBadge.tsx`)
- Modify: `tests/unit/test_preview_box_model_parity.py` (consumer set and surface labels), `src/api/services/chat_service.py:3961`, `tests/unit/test_save_points_no_genie.py:284`, `frontend/tests/e2e/save-points-versioning.spec.ts` (fixture strings)
- Modify docs: `docs/technical/slide-viewer.md`, `docs/technical/frontend-overview.md`, `docs/user-guide/01-generating-slides.md`

- [ ] **Step 1: Update the tests first.** In `test_preview_box_model_parity.py`, `test_the_preview_reset_has_exactly_four_consumers` expects `{"SlideStage.tsx", "SlideStylePreviewFrame.tsx"}` (rename it `…_has_exactly_its_consumers`), and the `"SlideTile+VisualEditorPanel"` label becomes `"SlideStage"`. Add `tests/unit/test_update_slide_save_point.py::test_update_slide_save_point_says_edited_slide_n`: call `ChatService.update_slide` with `create_save_point` patched and assert `description == "Edited slide 2"` for index 1 (model the setup on `tests/unit/test_speaker_notes_save.py`, which already drives `update_slide`). Change the `"(HTML)"` fixture strings in the two files above to `"Edited slide N"`.
- [ ] **Step 2: Run to verify they fail.** `uv run pytest tests/unit/test_preview_box_model_parity.py tests/unit/test_update_slide_save_point.py -q` — FAIL.
- [ ] **Step 3: Delete the files, change the description** to `f"Edited slide {index + 1}"`.
- [ ] **Step 4: Run to verify they pass.** The pytest command — PASS. `cd frontend && npx tsc -b && npx eslint . && NODE_OPTIONS=--no-experimental-webstorage npx vitest run` — clean/PASS. `grep -rn "HTMLEditorModal\|VisualEditorPanel\|treeParser\|stage-edit-slide" frontend/src frontend/tests` — empty.
- [ ] **Step 5: Docs.** `slide-viewer.md`: replace the "Edit HTML" CRUD bullet and the iframe-boundary invariant with the editing model (editable gate, bridge, `tellr:edit-*` protocol, source checks, why the iframe takes pointer input only while editable, paging while not editing, own-save no-reload rule); update the architecture snapshot line. `frontend-overview.md`: replace the pop-up editor entries with the stage editor files. `01-generating-slides.md`: add "Editing text yourself" — click text, type, click away saves; ⌘/Ctrl+B/I/U or the bar; Enter/Backspace for bullets; Escape undoes the box; Restore points undo a save; not while the AI is working; charts and images are not editable.
- [ ] **Step 6: Commit** `chore(editor): remove the pop-up editor; save points read "Edited slide N"; docs`.
