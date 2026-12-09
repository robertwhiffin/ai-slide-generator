# Hand Layout on the Slide Stage Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. In this repo also load `executing-plans-tellr` (CLAUDE.md). Steps use checkbox (`- [ ]`) syntax for tracking.

Execution: chained

**Goal:** On Agent decks, let an editor select, move, resize, recolour (fill and border), add, duplicate and delete anything on a slide by hand, with ⌘Z for hand edits. Hand edits fold into the latest version, and the AI never changes them unless the user asks (its reviewers can still raise findings about them).

**Architecture:** The PR #402 edit bridge inside the sandboxed stage frame gains a **layout mode** that the stage switches on for Agent decks. In it the bridge runs the gestures live (drag, selection rectangle, resize handles, snapping) and reports validated results. The stage stays the only writer of slide HTML: it merges each change into the slide's **stored** HTML through a new pure module, `handLayout.ts`, and saves through the existing `onCommitText` chain. Hand-set properties and hand-made elements carry saved markers (`data-tellr-hand`, `data-tellr-hand-made`). On the server, a hand save updates the latest save point in place. In the graph, findings about hand edits (message prefix `Hand edit: `) never reach the fixer or the re-review's failing set, and a fixer candidate that changes a hand edit is discarded. Builder, build-reviewer and fixer prompts learn the markers, measured in `evals/`.

**Tech Stack:** React 19 + TypeScript, Vitest (jsdom), Playwright (Chromium), FastAPI, SQLAlchemy, LangGraph, html5lib/BeautifulSoup (`parse_slide_body`), the offline eval harness in `evals/`, the huashu export sidecar.

**Spec:** `docs/superpowers/specs/2026-12-07-movable-boxes-design.md` (owner-approved 2026-12-07). The throwaway prototype the owner tried (mode B) is `~/tellr-loop/movable-boxes/.superpowers/brainstorm/21690-1796638505/content/move-prototype.html`. It shows intended gesture feel. It is not code to copy.

## Global Constraints

- **Agent decks only for the hand tools.** The gate is exactly the Ask Tellr gate: AppLayout passes `handLayoutTools` as `!(isReadOnly || isLegacyDeck || isGraphVersionOlder)` (beside `onAskTellr`, `AppLayout.tsx:1398`), and the stage enables layout mode only when it is also editable (`canEdit`) and pointing (`onAsk`). Legacy decks, read-only viewers and running turns behave exactly as today. Nothing under the Legacy engine changes. The one Legacy-visible change is the server save path (Task 1).
- **The stage never saves the frame's DOM.** Every save starts from the slide's stored HTML (the stage record), applies the change, strips edit annotations and goes through `onCommitText(slideId, html)`. Handles `{{image:ID}}`, `{{ds-asset:ID}}`, `{{slide:number}}`, `{{slide:count}}` survive byte-for-byte.
- **Sandbox unchanged.** `sandbox="allow-scripts"`, no `allow-same-origin`. All layout code lives inside `EDIT_BRIDGE_SCRIPT` (spliced from `layoutBridge.ts`). With layout mode off, the bridge behaves exactly as today, and every existing `edit-bridge`, `inline-text-edit` and `ask-tellr` e2e test passes unchanged.
- **Untrusted frame messages.** The stage accepts layout messages only from its frame's `contentWindow`, only for point ids its `frameHtml` copy holds, and only with values `validateHandStyles` accepts. The bridge obeys parent messages only from `window.parent`.
- **Markers (exact):**
  - `data-tellr-hand="<space-separated property names>"` names the inline-style properties the user set on that element. Allowed names (`HAND_PROPERTIES`): `translate width height margin-right margin-bottom flex max-width background-color border-color border-width border-style position left top z-index isolation`.
  - `data-tellr-hand-made="text|box|copy|spacer"` marks an element the user made. Its whole subtree is the user's.
  - Both are saved. Neither is ever stripped by `stripEditAnnotations`. A text edit can never introduce either (the sanitiser drops them).
- **Hand-edit finding prefix (exact):** `Hand edit: ` (capital H, colon, one space). Python `HAND_EDIT_PREFIX` and TS mirror must match (Task 10 conformance test).
- **Numbers (exact):** slide 1280×720 px; drag starts after 4 px; snap distance 6 px; nudge 1 px, Shift 10 px; duplicate offset 16 px; minimum size 24×16 px; selection cap 20; new text box 400×64 px, new box 320×200 px, both centred on (640, 360); nudge and colour-pick saves coalesce after 600 ms idle; handle size `10 / scale` slide px.
- **Value rules (`validateHandStyles`):** px values are rounded to integers. `translate` is `"<x>px <y>px"` with x in [-1280, 1280] and y in [-720, 720]. `width` is in [1, 1280] px, `height` in [1, 720] px, `left`/`top` in [-1280, 1280] px, `margin-right`/`margin-bottom` in [-1280, 1280] px. `flex` is only `none`, `max-width` only `none`, `position` only `relative` or `absolute`, `isolation` only `isolate`. `z-index` is an integer in [-1000, 1000]. `background-color`/`border-color` go through `normaliseColor` (`textStyle.ts`), or are `transparent`. `border-width` is 0–20 px; `border-style` is `solid` or `none`. Any other property or value rejects the whole message.
- **Exact copy:**
  - Stage toolbar: `Add text box` (`stage-add-text`), `Add box` (`stage-add-box`).
  - Selection bar buttons: `Fill`, `Border`, `Duplicate`, `Bring to front`, `Send to back`, `Delete`. Picker extras: `No fill`, `No border`.
  - A new text box's text: `Text`, selected when it opens.
  - Too many selected (stage hint, 3 s): `Select at most 20 things at once.`
  - Chart duplicate disabled (title): `Charts can't be duplicated.`
  - Unguarded chart delete (toast): `This chart can't be deleted by hand. Ask Tellr to remove it.`
  - First save point from a hand edit: `Hand edits on slide ${n}` (1-based).
- **Paging change (the only one):** arrows nudge only when the slide's selection is non-empty, **armed**, and no text box or Ask Tellr input is open. Arming happens through a drag, a resize, a selection rectangle, an additive (⌘/Ctrl/Shift) point, or a plain point that opens no text box. An `edit-start` disarms it, and so does clearing the set. With nothing armed, keys page exactly as today.
- **spec_sync:** unchanged. A layout-only save still calls `mark_dirty`, which already coalesces (180 s debounce). (Decided here, spec §10.)
- **Commands** (from the worktree root unless stated):
  - python: `uv run pytest <path> -q`. Postgres-marked suites: `pg_ctl -D /opt/homebrew/var/postgresql@15 start` if `pg_isready` fails.
  - frontend: `cd frontend && npm ci` once per worktree. Unit: `cd frontend && NODE_OPTIONS=--no-experimental-webstorage npx vitest run <path>`. Typecheck: `npx tsc -b`. Lint: `npx eslint <files>`.
  - e2e: `cd frontend && npx playwright test <spec>`. **Before every Playwright run, run `lsof -iTCP:3000 -sTCP:LISTEN`.** If a server is listening that isn't this worktree's, stop and report.
  - evals: `uv run python -m evals.run_eval --agent <role> --config <yaml> --repeats <n> --profile tellr-dev [--split heldout] [--cases a,b] [--calibrate]`.
- **Spend cap:** USD 40 for every real-model run in this plan, all in Task 11. Record spend per run in the ledger. If a run would pass the cap, stop and park.
- **Owner gates.** The permission classifier refuses agent edits to eval judges (`evals/packs/*/judge_prompt.md`) and test pins: schema digests, payload-key fixtures, hash and phrase pins, and goldens. If a task needs one, or an edit to an existing test is refused, do not work around it. Record the exact diff under **Owner edits** in the ledger and park the item for the owner.
- **Chained build:** supervisors dispatch their child agents in the **foreground** (owner instruction).
- Commit messages end with `Co-authored-by: Isaac <no-reply@databricks.com>`.

## Review Focus

1. **A moved element that already has a CSS transform** (the deck's `transform: translateY(-50%)` gantt bar). The hand offset uses the `translate` property, so the deck's own transform stays. Pinned in Task 5 (`keeps the deck's own transform when moved`).
2. **A slide whose root is not positioned, or sits in a padded, positioned section.** Add and duplicate must land where the user sees them. Pinned in Task 4 (`adds at the centre of a padded positioned section`) on the `positioned_section.html` fixture, and exercised end to end in Task 12.
3. **Text editing in layout mode.** A click without drag opens the box with the caret at the click point. A double-click selects a word. Shift-click inside an open box extends the text selection and is not an additive point. Pinned in Task 5 e2e.
4. **⌘Z after the AI changed the slide.** The slide's history is cleared, and ⌘Z does nothing rather than writing a stale slide over the AI's. Pinned in Task 8 (`clears a slide's history when the AI changes it`).
5. **Keys typed in the Ask Tellr input, or a slide script forging layout messages.** Backspace in the input deletes nothing. A forged `edit-layout-change`, `edit-marquee` or `edit-measured` (wrong source, unknown id, wrong seq, bad value) is ignored. Pinned in Task 7 and Task 5.

---

### Task 1: Hand edits fold into the latest version

**Models:** test=opus impl=sonnet

**Files:**
- Modify: `src/api/services/session_manager.py`: add `update_latest_version` next to `update_version_verification` (:3654).
- Modify: `src/api/services/chat_service.py`: in `update_slide` (:4024–4031), replace `create_save_point(... "Edited text on slide N" ...)` with `fold_into_latest_save_point`.
- Modify: `docs/technical/save-points-versioning.md`: hand edits fold; the four slide-level hand operations still create save points.
- Test: `tests/unit/test_hand_edit_version_fold.py`.

**Interfaces:**
- Produces:
  ```python
  # SessionManager
  def update_latest_version(self, session_id: str, deck_dict: dict, verification_map: Optional[dict] = None) -> Optional[int]:
      """Overwrite deck_json and verification_map_json of the session's highest version_number in place.
      Returns that version_number, or None when the session has no versions. description,
      created_at, chat_history_json and deck_spec_json are unchanged."""
  # ChatService
  def fold_into_latest_save_point(self, session_id: str, deck: SlideDeck, *, slide_number: int) -> Dict[str, Any]:
      """update_latest_version with deck.to_dict() and the current verification map; when it returns None,
      create_save_point(description=f"Hand edits on slide {slide_number}", deck=deck). Never raises (log a warning, like today)."""
  ```

- [ ] **Step 1: Write the failing tests:**
  - `test_hand_save_adds_no_version`: a session with one save point (`"Generated 3 slide(s)"`). `update_slide` gives the same version count, and the latest `deck_json` holds the new HTML.
  - `test_rollback_to_previous_generation_keeps_hand_edits`: generation v1, then a hand edit, then generation v2. Restoring v1 gives the hand-edited HTML.
  - `test_first_hand_edit_creates_a_version`: no versions. `update_slide(index=1)` creates one described `Hand edits on slide 2`.
  - `test_fold_takes_the_whole_deck`: a notes edit (`update_slide_notes`), then a hand save. The latest version's `deck_json` carries the new notes.
  - `test_fold_updates_verification_map`.
  - `test_slide_level_operations_still_version`: insert, delete, reorder and duplicate each add a version.
- [ ] **Step 2:** Run `uv run pytest tests/unit/test_hand_edit_version_fold.py -q`. Expected: FAIL.
- [ ] **Step 3:** Implement. Then run `uv run pytest tests/unit/test_update_slide_save_point.py tests/unit/test_save_points.py tests/unit/test_save_points_no_genie.py -q`. Assertions there on `"Edited text on slide N"` or on a version count after a text save now fail by design. Update them to the new behaviour, or, if the edit is refused, follow the Owner gates rule.
- [ ] **Step 4:** Run the four files above and `uv run pytest tests/integration/test_savepoint_e2e.py -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(versions): hand edits fold into the latest version`

---

### Task 2: Slide saves send the deck version

**Models:** test=opus impl=haiku

**Files:**
- Modify: `frontend/src/components/SlideViewer/SlideViewer.tsx` `saveText` (:537–588). The `api.updateSlide` call at :571 passes the latest deck's `version` as `expectedVersion`. Read it from a ref that every deck the viewer receives or refetches updates, so the next save in the chain carries the refetched version.
- Test: `frontend/src/components/SlideViewer/SlideViewer.textEdit.test.tsx`.

**Interfaces:**
- Consumes: `api.updateSlide(index, html, sessionId, expectedVersion?)` (`api.ts:868`, unchanged).

- [ ] **Step 1: Write the failing tests:**
  - `sends the deck version with a text save`: deck `version: 7` gives `updateSlide(…, 7)`.
  - `the next save in a chain carries the refetched version`: the first save's refetch returns `version: 8`, so the second save sends 8.
  - `a 409 is still rejected`: the toast shows and the result is `{status: 'rejected'}`, as today.
- [ ] **Step 2:** Run `cd frontend && NODE_OPTIONS=--no-experimental-webstorage npx vitest run src/components/SlideViewer/SlideViewer.textEdit.test.tsx`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the same file, then `npx vitest run src/components/SlideViewer`, then `npx tsc -b`. Expected: PASS.
- [ ] **Step 5: Commit** `fix(editor): slide saves send the deck version they were made against`

---

### Task 3: Hand layout model: markers and style changes

**Models:** test=opus impl=opus

**Files:**
- Create: `frontend/src/services/handLayout.ts` and `frontend/src/services/handLayout.test.ts`.
- Create the shared synthetic fixtures in `tests/fixtures/hand_layout/` (no prod deck is committed). Each is a slide body plus a `<style>`-free CSS file beside it (`*.css`). The Vitest tests read them with `node:fs`, the Python tests with `pathlib`.
  - `flow_row.html`: an eyebrow, a title and a flex row of four boxes, with `→` characters and one `.ad-darrow` (`flex:1`, dashed `border-top`, `::after` triangle) between them. Then a navy callout with a label and a sentence, a note, and an absolutely positioned `.footer`. The root is `.slide{position:absolute;inset:0;padding:72px 88px;display:flex;flex-direction:column}`. One `<img src="{{image:abc123}}">` and the footer's `{{slide:number}}`.
  - `gantt.html`: a track with `.gantt-bar{position:absolute;top:50%;transform:translateY(-50%)}` bars.
  - `two_charts.html` + `two_charts.js`: two canvases. One script block per canvas, `// Canvas: <id>`, guarded `if (c) { new Chart(c, …) }`.
  - `unguarded_chart.html` + `.js`: `new Chart(document.getElementById('x').getContext('2d'), …)`.
  - `positioned_section.html`: a root with no position of its own inside `section{position:relative;padding:40px}`.
- Modify: `frontend/src/services/inlineEdit.ts`. `isForbiddenAttr` also rejects `data-tellr-hand` and `data-tellr-hand-made`. `stripEditAnnotations` keeps both.
- Modify: `frontend/src/services/pointing.ts`. An element with `data-tellr-hand-made="spacer"` is not pointable.

**Interfaces:**
- Produces:
  ```ts
  export const HAND_ATTR = 'data-tellr-hand';
  export const HAND_MADE_ATTR = 'data-tellr-hand-made';
  export const HAND_EDIT_PREFIX = 'Hand edit: '; // mirrored in Python (Task 10)
  export type HandMadeKind = 'text' | 'box' | 'copy' | 'spacer';
  export const HAND_PROPERTIES: readonly HandProperty[]; // exactly the Global Constraints list
  export type HandProperty = 'translate' | 'width' | 'height' | 'margin-right' | 'margin-bottom' | 'flex' | 'max-width'
    | 'background-color' | 'border-color' | 'border-width' | 'border-style' | 'position' | 'left' | 'top' | 'z-index' | 'isolation';
  export type HandStyles = Partial<Record<HandProperty, string | null>>; // null removes the property
  export interface ElementRef { path: string; tag: string }              // Ask Tellr's addressing, same on every annotation variant
  export function validateHandStyles(styles: unknown): HandStyles | null; // Global Constraints value rules; null rejects all
  export function setHandStyles(html: string, target: ElementRef, styles: HandStyles): string | null; // null when target not found
  export function readHandStyles(html: string, target: ElementRef): HandStyles;
  export function styleAttrOf(html: string, target: ElementRef): string; // the element's whole style attribute, for edit-apply
  export function slideRootRef(html: string): ElementRef;                // the element findSlideRoot picks
  export function stackingStyles(html: string, targets: ElementRef[], to: 'front' | 'back',
    computedPosition: Array<'static' | 'relative' | 'absolute' | 'fixed' | 'sticky'>): Array<{ target: ElementRef; styles: HandStyles }>;
  ```
- `setHandStyles` writes each property into the element's inline `style`, or removes it for `null`. It keeps the element's `data-tellr-hand` list equal to the hand properties now set, and drops the attribute when the list is empty. Every other element, attribute and declaration stays as it was (DOM-equivalent). It works on the stored, edit-annotated and point-annotated variants alike, because annotations add attributes, never elements.
- `stackingStyles`:
  - **front:** `z-index` = max(hand `z-index` on the slide, 0) + 1.
  - **back:** `z-index` = min(hand `z-index`, 0) − 1, and the slide root also gets `isolation: isolate`.
  - Either way, add `position: relative` only where the computed position is `static`.

- [ ] **Step 1: Write the failing tests** (`handLayout.test.ts`, over the fixtures):
  - `setHandStyles changes only the target`: on `flow_row.html`, set `translate: 0px 48px` on the second box. Parsed, the result equals the input everywhere but that element. The `{{image:abc123}}` and `{{slide:number}}` handles are intact. The same holds for one element of every `evals/fixtures/meridian/gold/*.html` slide.
  - `marker lists exactly the hand properties`: set translate and background-color, then remove translate. The marker reads `background-color`. Removing both drops the attribute.
  - `keeps the deck's own inline declarations`: a box whose deck style has `padding:12px` keeps it.
  - `validateHandStyles`: accepts `{translate: '12.6px -3px'}` as `'13px -3px'`, and `{'background-color': '#FF0000'}` as `'#ff0000'`. Rejects `translate: '2000px 0px'`, `top: 'calc(1px)'`, `position: 'fixed'`, `background-color: 'url(x)'`, an unknown property, and a non-string value.
  - `gantt bar keeps its class transform`: only `translate` is added to the inline style.
  - `stackingStyles front and back`, including `isolation: isolate` on the root for back, and no `position` change for the absolute footer.
  - `mergeUnitEdit drops a pasted data-tellr-hand` (in `inlineEdit.test.ts`).
  - `a spacer is not pointable` (in `pointing.test.ts`).
- [ ] **Step 2:** Run `cd frontend && NODE_OPTIONS=--no-experimental-webstorage npx vitest run src/services/handLayout.test.ts src/services/inlineEdit.test.ts src/services/pointing.test.ts`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the same files and `npx tsc -b`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(editor): a model for hand layout edits on stored slide HTML`

---

### Task 4: Hand-made elements, duplicate and delete

**Models:** test=opus impl=sonnet

**Files:**
- Modify: `frontend/src/services/handLayout.ts` and its test.
- Modify: `frontend/src/services/inlineEdit.ts`. `annotateEditableUnits` treats `[data-tellr-hand-made="text"]` and `[data-tellr-hand-made="box"]` as text units even when empty.

**Interfaces:**
- Consumes: Task 3.
- Produces:
  ```ts
  export interface Measured {
    pointId: string;
    rect: SelectionRect;                                  // getBoundingClientRect, slide px
    offset: { left: number; top: number };                // offsetLeft/offsetTop
    size: { width: number; height: number };              // offsetWidth/offsetHeight (layout box, no transforms)
    margin: { top: number; right: number; bottom: number; left: number };
    border: { width: number; style: string };             // computed top border
    position: 'static' | 'relative' | 'absolute' | 'fixed' | 'sticky';
    inFlow: boolean;                                      // display != none and position static/relative/sticky
    translate: [number, number];                          // current computed translate
  }
  export interface RootMeasured { rect: SelectionRect; positioned: boolean }
  export interface DeckLook { textClass: string | null; cardClass: string | null; line: string }
  export function deckLook(css: string, html: string): DeckLook;
  export function addHandElement(html: string, kind: 'text' | 'box', look: DeckLook, root: RootMeasured): { html: string; added: ElementRef };
  export function duplicateElements(html: string, items: Array<{ target: ElementRef; measured: Measured }>): { html: string; copies: ElementRef[] } | { refused: 'chart' };
  export function deleteElements(html: string, items: Array<{ target: ElementRef; measured: Measured }>, scripts: string): { html: string } | { refused: 'unguarded-chart' };
  export function chartScriptGuarded(scripts: string, canvasId: string): boolean;
  ```
- **deckLook:**
  - `cardClass` is the first class selector in the deck CSS matching `/^(?:[a-z0-9]+-)?card$/`, and `textClass` the first matching `/^(?:[a-z0-9]+-)?(?:body|text)$/`. Each is `null` when there is none.
  - `line` is the first `deckSwatches` colour with relative luminance in (0.8, 1), else `#e5e7eb`.
- **addHandElement:**
  - The new element is the last child of the slide root, with `data-tellr-hand-made="text"` or `"box"` and `position:absolute; left; top; width; height; box-sizing:border-box` (all hand-marked), centred on (640, 360), and `left`/`top` measured from the root's rect.
  - When `root.positioned` is false, the root also gets a hand-marked `position: relative`.
  - Text: `class=textClass`, content `Text`.
  - Box: `class=cardClass`, empty. With no card class, it gets a hand-marked `background-color:#ffffff; border-width:1px; border-style:solid; border-color:<line>`.
- **duplicateElements:**
  - Refuses if any target is or contains a `<canvas>`.
  - Each copy is built from the stored element: `id` attributes removed from its subtree, hand markers on its descendants kept, and `data-tellr-hand-made="copy"` on its root.
  - Its style is the original's minus `translate`, `margin-*`, `flex`, `width`, `height`, `left`, `top`, `position`, plus hand-marked `position:absolute; left: offset.left + translate[0] + 16; top: offset.top + translate[1] + 16; width: size.width; height: size.height; box-sizing:border-box`.
  - Each copy is appended as the last child of its original's parent.
- **deleteElements:**
  - An `inFlow` target is replaced by `<div data-tellr-hand-made="spacer" aria-hidden="true" style="visibility:hidden;box-sizing:border-box;flex:none;width:Wpx;height:Hpx;margin:Tpx Rpx Bpx Lpx">`, from `size` and `margin`.
  - Any other target is removed.
  - The whole delete is refused when a target holds a canvas whose id `chartScriptGuarded` says is unguarded.
- **chartScriptGuarded:**
  - True when no script references the id.
  - True when the `// Canvas: <id>` block that gets the element by id tests the result (`if (x)`, or `?.`) before `new Chart`.
  - False otherwise.

- [ ] **Step 1: Write the failing tests:**
  - `adds a text box at the centre`: on `flow_row.html` with root `{rect: {x:0,y:0,width:1280,height:720}, positioned: true}`, the added element has `left:440px; top:328px; width:400px; height:64px`, the deck's body class when the fixture CSS defines one, and text `Text`.
  - `adds at the centre of a padded positioned section`: `positioned_section.html` with root `positioned: false`. The root gains `position: relative`, and `left`/`top` are measured from the root rect.
  - `a box with no card class gets the fallback look`.
  - `duplicate copies a card, strips ids, offsets 16 px and appends it to the parent`. `duplicate refuses a chart`.
  - `delete leaves a spacer with the footprint`: an in-flow box measured `size {200, 80}`, `margin {0, 8, 0, 0}` gives exactly that spacer. `delete removes an absolute footer without a spacer`.
  - `delete refuses an unguarded chart` (`unguarded_chart.*`). `allows a guarded one` (`two_charts.*`).
  - `chartScriptGuarded` on both fixtures and on a script that never mentions the id.
  - `hand-made text and box are units even when empty` (`inlineEdit.test.ts`).
- [ ] **Step 2:** Run `cd frontend && NODE_OPTIONS=--no-experimental-webstorage npx vitest run src/services/handLayout.test.ts src/services/inlineEdit.test.ts`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the same files and `npx tsc -b`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(editor): add, duplicate and delete as stored-HTML operations`

---

### Task 5: Bridge layout mode: select, move, marquee, measure, apply

**Models:** test=opus impl=opus

**Files:**
- Create: `frontend/src/services/layoutBridge.ts`, exporting `LAYOUT_BRIDGE_CHUNK: string`. It is spliced inside `EDIT_BRIDGE_SCRIPT`'s IIFE (`slideDocument.ts:104–697`) so it shares `session`, `pointed`, `start`, `exit` and `post`. Its overlay CSS goes into `EDIT_BRIDGE_STYLE`.
- Modify: `frontend/src/services/slideDocument.ts`: the mousedown handler (:529), keydown (:551), a `contextmenu` listener, and the parent message handler (:659).
- Modify: `frontend/src/services/editBridgeProtocol.ts` and its test: the VALID table, and the variant counts fixed to the real numbers.
- Modify: `frontend/tests/e2e/edit-bridge.spec.ts`, including its message-type set.

**Interfaces:**
- Consumes: `HAND_PROPERTIES`, `Measured`, `RootMeasured` (Tasks 3–4).
- Produces (protocol):
  ```ts
  // BridgeToParent
  | { type: 'tellr:edit-layout-change'; kind: 'move' | 'resize'; items: Array<{ pointId: string; rect: SelectionRect; styles: Record<string, string> }> } // 1..20 items
  | { type: 'tellr:edit-marquee'; ids: string[]; additive: boolean }                     // ids ≤ 200
  | { type: 'tellr:edit-measured'; seq: number; items: Measured[]; root: RootMeasured }
  // ParentToBridge
  | { type: 'tellr:edit-layout'; enabled: boolean; scale: number }                       // layout mode on/off
  | { type: 'tellr:edit-measure'; seq: number; ids: string[] }
  | { type: 'tellr:edit-apply'; items: Array<{ pointId: string; style: string }> }      // set each element's style attribute
  | { type: 'tellr:edit-open'; pointId: string }                                        // open that unit with all its text selected
  ```
  `parseBridgeMessage` validates the three new bridge messages strictly: finite numbers, string ids, style keys within `HAND_PROPERTIES`, values strings of at most 64 characters, and item counts within bounds.
- **Layout mode on** (after `edit-layout {enabled: true}` from `window.parent`):
  - **Plain press** (button 0, not inside the open unit): post `edit-point` exactly as today. Commit any open unit, `preventDefault`, and open no box yet.
  - **Move.** Once the pointer has moved 4 px it is a move:
    - The targets are the pointed set when the pressed element is in it or inside one of its elements. Otherwise the target is the pressed element alone. Only the outermost of nested targets is kept.
    - Each target moves live through its inline `translate`, clamped so the union stays inside 1280×720.
    - On release, post one `edit-layout-change {kind: 'move'}` with each target's final `translate` and rect.
  - **A release without movement:** if the pressed element is a text unit, `start(unit)`, with the caret at the press point (today's caret placement). Otherwise nothing more.
  - **A press on the background** (no point id) that moves 4 px draws a selection rectangle (an overlay). On release, post `edit-marquee` with the outermost pointables wholly inside it. `additive` is true when ⌘, Ctrl or Shift was held. A background click without a drag behaves as today.
  - **Additive press** (⌘, Ctrl, or Shift outside the open unit): `edit-point {additive: true}` as today. It never starts a drag.
  - **Shift inside the open unit:** `edit-point {additive: false}`, and native text selection.
  - **The open unit:** a 6 px grab band (overlay) along its outline moves it. Pressing the band commits the unit first.
  - **`contextmenu` with Ctrl held:** `preventDefault`.
  - **Keydown with no open unit:** still forwarded as `edit-key`. Also `preventDefault` ⌘D/Ctrl+D, Delete and Backspace.
  - **`edit-measure`:** answer `edit-measured` with the same `seq`, `Measured` for each id still present, and the slide root's `RootMeasured`.
  - **`edit-apply`:** set the style attribute of each listed element. **`edit-open`:** `start()` that unit with its contents selected.
  - The overlay (rectangle, grab band, and Task 6's handles and guides) is one `div[data-tellr-overlay]` appended to `<body>` with `pointer-events:none` except for handles. It is never part of any commit.
  - **`edit-layout {enabled: false}` during a gesture** (editing switched off) cancels it. Each moved element's style attribute goes back to what it was when the gesture began, and nothing is posted (spec §6.1).
- **Layout mode off:** everything behaves exactly as today.

- [ ] **Step 1: Write the failing tests:**
  - Protocol: each new message valid, and invalid with an extra key, a non-finite number, a style key outside `HAND_PROPERTIES`, or 21 items.
  - e2e (real mouse in the sandboxed frame, `flow_row` fixture loaded through the existing harness):
    - `drags a box by 100 px`: one `edit-layout-change` with `translate: "100px 0px"`, and no `edit-start`.
    - `moves the pointed set together`: two ⌘-clicked boxes and one drag give two items with the same translate.
    - `click without drag opens the box after release, caret at the click`.
    - `double-click selects a word`.
    - `a drag on text does not open a box`.
    - `marquee around the flow row posts the row's outermost elements`.
    - `shift-click is additive outside the open box and extends the text selection inside it`.
    - `ctrl-click prevents the context menu`.
    - `measure answers getBoundingClientRect, offsets, margins and root`.
    - `edit-apply sets the style`.
    - `keeps the deck's own transform when moved` (`gantt` fixture): the computed `transform` is unchanged and `translate` is set.
    - `a forged edit-apply posted by the slide's own script is ignored`.
    - `switching layout mode off mid-drag restores the element and posts nothing`.
    - `with layout mode off, a press opens the box on mousedown as today`.
- [ ] **Step 2:** Run `cd frontend && NODE_OPTIONS=--no-experimental-webstorage npx vitest run src/services/editBridgeProtocol.test.ts src/services/slideDocument.editBridge.test.ts`, then (after the lsof check) `npx playwright test tests/e2e/edit-bridge.spec.ts`. Expected: the new cases FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the files above plus `npx playwright test tests/e2e/inline-text-edit.spec.ts tests/e2e/ask-tellr.spec.ts tests/e2e/slide-surface-fidelity.spec.ts tests/e2e/slide-host-frame.spec.ts`, and `uv run pytest tests/unit/test_preview_box_model_parity.py -q`. Expected: PASS, with every pre-existing case unchanged.
- [ ] **Step 5: Commit** `feat(editor): the edit bridge's layout mode — move, select, measure`

---

### Task 6: Resize handles, snapping and guides

**Models:** test=opus impl=opus

**Files:**
- Modify: `frontend/src/services/layoutBridge.ts`.
- Modify: `frontend/tests/e2e/edit-bridge.spec.ts`.

**Interfaces:**
- Consumes: Task 5's overlay, the gesture loop, and `edit-layout {scale}`.
- **Handles:**
  - Eight handles appear on the outline when exactly one element is pointed and no unit is open. Each is `10 / scale` slide px.
  - **Resize** sets `width`/`height` live and keeps the element's footprint, so nothing else moves:
    - `margin-right` = margin-right at start + (width at start − width), and the same for `margin-bottom` with height.
    - `flex: none`, and `max-width: none` whenever width is set.
    - `translate` shifts by the moved left/top edge for the n and w handles.
  - A corner handle on an `img`, an `svg`, or an element whose only element child is a `canvas` keeps the aspect ratio.
  - Minimum 24×16, clamped to the slide.
  - Release posts `edit-layout-change {kind: 'resize'}` with the final values of every property it set.
- **Snapping** (move and resize):
  - Within 6 px, edges and centres snap to x ∈ {0, 640, 1280}, y ∈ {0, 360, 720}.
  - They also snap to the slide root's content box edges (inside its padding), and to the edges and centres of pointables that are not in the moving set and not its ancestors or descendants.
  - Each active snap draws a 1 px `#ec4899` guide across the slide in the overlay.
  - Holding Alt turns snapping off. (Decided here, spec §6.5.)

- [ ] **Step 1: Write the failing tests** (e2e):
  - `resize from the east handle leaves every other element where it was`: before and after, the rects of all pointables outside the resized element are equal. Its width changed by the drag, and its text wrapped.
  - `a corner on an image keeps its ratio`.
  - `no handles with two pointed`.
  - `snaps a box's centre to 640` and shows a guide during the drag. `Alt turns snapping off`.
  - `resize is clamped to 24×16 and to the slide`.
- [ ] **Step 2:** Run (after the lsof check) `cd frontend && npx playwright test tests/e2e/edit-bridge.spec.ts`. Expected: new cases FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Same run, plus `inline-text-edit.spec.ts` and `ask-tellr.spec.ts`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(editor): resize handles and snapping guides on the stage`

---

### Task 7: The stage saves, arms and nudges hand layout

**Models:** test=opus impl=opus

**Files:**
- Modify: `frontend/src/components/SlideViewer/SlideStage.tsx`:
  - the message handler (:1061–1139);
  - `submit` (:812–831);
  - the pointed-set helpers (`setPointedItems` :903, `pointAt` :945, `clearPointed` :967);
  - a stage-root `onKeyDown`.
- Modify: `frontend/src/components/SlideViewer/SlideViewer.tsx`:
  - a new prop `handLayoutTools?: boolean`, passed to the stage as `layoutTools`;
  - the window keydown listener (:296–327) returns early on `e.defaultPrevented`;
  - `handleAskTellr` (:764) also waits for pending hand saves.
- Modify: `frontend/src/components/Layout/AppLayout.tsx` (:1398). Pass `handLayoutTools`.
- Test: create `frontend/src/components/SlideViewer/SlideStage.layout.test.tsx` (the `post`/`frameWin` helpers from `SlideStage.edit.test.tsx`). Modify `AppLayout.askTellrGate.test.tsx` and `SlideViewer.test.tsx`.

**Interfaces:**
- Consumes:
  - `validateHandStyles`, `setHandStyles`, `readHandStyles` and `styleAttrOf` (Task 3);
  - the protocol (Task 5);
  - `describePoint` (`pointing.ts:199`) to turn a point id into an `ElementRef`.
- Produces:
  - `SlideStageProps.layoutTools?: boolean`. Layout mode is `canEdit && pointing && layoutTools`.
  - The stage posts `edit-layout {enabled, scale}` on every `edit-ready` and whenever the scale changes.
  - `applyHand(slideId: string, changes: Array<{ target: ElementRef; styles: HandStyles }>, how: 'now' | 'coalesce'): void`:
    - It merges the changes into both `record.annotatedHtml` and `record.frameHtml`.
    - It pushes the frame the new style attributes (`edit-apply`) unless the frame made the change itself.
    - It saves through `submit`, at once or after 600 ms idle.
    - Task 8 and Task 9 use it.
  - `flushHandSaves(): Promise<void>` runs any coalesced save now. It is called before paging, before editing switches off, before a structural op, before an Ask send and on unmount.
- **Message handling** (frame `contentWindow` only, layout mode only):
  - **`edit-layout-change`:** every `pointId` must be in `record.frameHtml`, and `validateHandStyles` must accept every item's styles. Otherwise the whole message is dropped. Then `applyHand(…, 'now')`, update the pointed items' rects, and arm.
  - **`edit-marquee`:** keep only ids in `frameHtml`. If more than 20 would be selected, select nothing and show the `stage-hint` copy for 3 s. Otherwise set the set, or merge into it when additive, and arm.
  - **`edit-measured`:** accept only the outstanding `seq` (Task 8 uses it).
- **Arming:** `armedRef: Map<slideId, boolean>`, per the Global Constraints paging rule. `edit-start` disarms.
- **Keys**, from forwarded `edit-key` and the stage root's `onKeyDown`:
  - The stage root's `onKeyDown` ignores events whose target is a typing target (`isTypingTarget`). A key the stage handles is `preventDefault`ed there.
  - **Arrows with the slide armed:** nudge 1 px, or 10 with Shift. The union is clamped to the slide. `translate` = current hand translate + delta, applied with `applyHand(…, 'coalesce')`.
  - **Escape** with no box and no input clears the set and disarms (as today).
  - Task 8 handles Delete, Backspace, ⌘D, ⌘Z and ⌘⇧Z.

- [ ] **Step 1: Write the failing tests:**
  - `a layout change from the frame saves the slide once`: `onCommitText` HTML has the translate and the marker on the target and is DOM-equal elsewhere.
  - `ignores a layout change from another source, with an unknown id, or with a bad value`.
  - `an arrow after a drag nudges and does not page`: one `onCommitText` 600 ms after a burst of three arrows, translate +3 px.
  - `an arrow after a click that opened text pages` (`edit-point`, then `edit-start`, `edit-end`, then `edit-key ArrowRight`).
  - `arrows page with nothing selected`. `Escape clears and arrows page`.
  - `21 marquee ids select nothing and show the hint`.
  - `Backspace typed in the Ask Tellr input deletes nothing and does not nudge`.
  - `no layout mode without layoutTools`: no `edit-layout {enabled: true}` is posted.
  - `AppLayout passes handLayoutTools only for an editable Agent deck on the current graph` (Legacy, read-only and graph-older each give false).
  - `the viewer does not page on a keydown the stage prevented`.
- [ ] **Step 2:** Run `cd frontend && NODE_OPTIONS=--no-experimental-webstorage npx vitest run src/components/SlideViewer/SlideStage.layout.test.tsx src/components/Layout/AppLayout.askTellrGate.test.tsx src/components/SlideViewer/SlideViewer.test.tsx`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `npx vitest run src/components/SlideViewer src/components/Layout`, `npx tsc -b`, `npx eslint` on the changed files, and (after the lsof check) `npx playwright test tests/e2e/inline-text-edit.spec.ts tests/e2e/ask-tellr.spec.ts`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(editor): the stage saves hand layout and nudges with arrow keys`

---

### Task 8: Undo, redo, add, duplicate, delete and stacking

**Models:** test=opus impl=opus

**Files:**
- Modify: `frontend/src/components/SlideViewer/SlideStage.tsx`. It becomes `forwardRef<SlideStageHandle, SlideStageProps>`.
- Modify: `frontend/src/components/SlideViewer/SlideViewer.tsx`: in the stage toolbar's `!readOnly` group (near `stage-insert-slide`, :927), add `Add text box` and `Add box`. They render only when `onSlideChange && handLayoutTools`, are disabled on `insertDisabled`, and call the stage handle.
- Test: `SlideStage.layout.test.tsx` and `SlideViewer.test.tsx`.

**Interfaces:**
- Consumes:
  - `addHandElement`, `duplicateElements`, `deleteElements`, `deckLook` and `stackingStyles` (Tasks 3–4);
  - `applyHand` and `flushHandSaves` (Task 7);
  - `edit-measure`, `edit-measured` and `edit-open` (Task 5).
- Produces:
  ```ts
  export interface SlideStageHandle { add(kind: 'text' | 'box'): void }
  interface HandHistoryEntry { before: string; after: string } // stored (stripped) slide HTML
  // handHistoryRef: Map<slideId, { undo: HandHistoryEntry[]; redo: HandHistoryEntry[] }>
  // stage-internal ops, used by Task 9:
  duplicateSelection(): void; deleteSelection(): void; stackSelection(to: 'front' | 'back'): void;
  ```
- **History:**
  - Every hand save in layout mode pushes `{before, after}` and clears redo. That covers layout changes, coalesced nudge and colour bursts, stacking, add, duplicate, delete, and committed text edits.
  - **Undo** (⌘Z or Ctrl+Z, no box, no input): only when the record's current stored HTML equals the entry's `after`. Otherwise clear that slide's history and do nothing. It saves `before`, rebuilds the record and frame from it, and moves the entry to redo.
  - **Redo** (⌘⇧Z or Ctrl+Y) is the inverse.
  - A slide's history clears when its record is rebuilt from a deck whose `slide.html` the stage did not send (an AI change), and when a save of that slide is `rejected`.
- **Structural ops** (add, duplicate, delete):
  - `flushHandSaves()`, then `edit-measure` with a fresh `seq`. On the matching `edit-measured`, run the op on the record's stored HTML.
  - Save, then rebuild the frame from the new record. After `edit-ready`, set the pointed set to the result: the copies, or the added element.
  - Add text box also sends `edit-open` for the new unit.
  - A refused duplicate shows nothing, because the button is disabled (Task 9). ⌘D is a no-op. A refused delete shows the exact toast copy.
- **Keys:** Delete or Backspace delete the selection, and ⌘D or Ctrl+D duplicate it, each only when the slide is armed, with no box and no input open.
- **Stacking:** `stackingStyles` with the computed positions from `edit-measured`, then `applyHand(…, 'now')`.

- [ ] **Step 1: Write the failing tests:**
  - `undo restores the previous slide and redo re-applies it`, through `onCommitText`.
  - `clears a slide's history when the AI changes it`: a new deck with a different `slide.html` arrives, and ⌘Z then sends nothing.
  - `delete saves a spacer and keeps the selection empty`.
  - `duplicate appends a copy and selects it`.
  - `an unguarded chart delete is refused with the toast`.
  - `add text box saves a centred hand-made text and opens it`: `SlideStageHandle.add('text')`, then measure, save and `edit-open`.
  - `send to back adds isolation to the root`.
  - `Add text box and Add box render only with handLayoutTools`, in `SlideViewer.test.tsx`.
- [ ] **Step 2:** Run `cd frontend && NODE_OPTIONS=--no-experimental-webstorage npx vitest run src/components/SlideViewer/SlideStage.layout.test.tsx src/components/SlideViewer/SlideViewer.test.tsx`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `npx vitest run src/components/SlideViewer`, `npx tsc -b`, and `npx eslint` on the changed files. Expected: PASS.
- [ ] **Step 5: Commit** `feat(editor): undo, add, duplicate, delete and stacking by hand`

---

### Task 9: The selection bar

**Models:** test=opus impl=sonnet

**Files:**
- Create: `frontend/src/components/SlideViewer/SelectionBar.tsx` and `SelectionBar.test.tsx`.
- Modify: `frontend/src/components/SlideViewer/SlideStage.tsx`: render the bar, measure and place it, and wire it to Task 7 and Task 8.

**Interfaces:**
- Consumes:
  - `ColorPicker` (`ColorPicker.tsx:61`, props `value`, `swatches`, `onPick`);
  - `deckSwatches` (`textStyle.ts:136`);
  - `applyHand`, `duplicateSelection`, `deleteSelection` and `stackSelection` (Tasks 7–8);
  - `edit-measure` for the current border.
- Produces:
  ```ts
  export interface SelectionBarProps {
    top: number; left: number;                 // px in the stage root, app scale
    swatches: readonly string[];
    fill: string | null; border: string | null; // the hand value when there is one, else null
    canDuplicate: boolean;
    onFill(value: string): void;               // canonical hex or 'transparent'
    onBorder(value: string | 'none'): void;    // canonical hex, or 'none'
    onDuplicate(): void; onFront(): void; onBack(): void; onDelete(): void;
  }
  ```
  Test ids:
  - bar and buttons: `selection-bar`, `selection-fill`, `selection-border`, `selection-duplicate`, `selection-front`, `selection-back`, `selection-delete`;
  - picker extras: `selection-no-fill`, `selection-no-border`.
- **Placement and visibility:** the bar is shown when layout mode is on, the set is non-empty, no box is open and the Ask Tellr input is closed. It sits at the Ask Tellr button's top, immediately right of the button's measured rect, or left of it when there is no room, clamped to the stage.
- **Pickers:** Fill and Border open a portalled popover (`position: fixed`, below the trigger, flipping above), holding a `ColorPicker` and a `No fill` / `No border` button. Picks apply live to every selected element and save once 600 ms after the last pick (`applyHand(…, 'coalesce')`).
- **Fill:** `background-color` = the value.
- **Border:** `border-color` = the value. When the measured border style is `none` or its width is 0, also `border-width: 1px; border-style: solid`. `No border` is `border-style: none`.
- **Duplicate** is disabled, with the exact title copy, when any selected element is or holds a canvas.

- [ ] **Step 1: Write the failing tests:**
  - `SelectionBar.test.tsx`: the exact button labels; a swatch pick calls `onFill('#rrggbb')`; `No fill` calls `onFill('transparent')`; `No border` calls `onBorder('none')`; a disabled Duplicate carries the title.
  - Stage: `fill applies to every selected element with one save`; `a border on a borderless box adds 1 px solid`; `the bar hides while a box is open or the Ask input is open`.
- [ ] **Step 2:** Run `cd frontend && NODE_OPTIONS=--no-experimental-webstorage npx vitest run src/components/SlideViewer/SelectionBar.test.tsx src/components/SlideViewer/SlideStage.layout.test.tsx`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `npx vitest run src/components/SlideViewer`, `npx tsc -b`, and `npx eslint` on the changed files. Expected: PASS.
- [ ] **Step 5: Commit** `feat(editor): a selection bar for fill, border, duplicate, stacking and delete`

---

### Task 10: The graph keeps hand edits

**Models:** test=opus impl=opus

**Files:**
- Create: `src/domain/hand_edits.py`, `tests/unit/test_hand_edits.py`, and `tests/unit/test_hand_edit_conformance.py`. The conformance test reads `frontend/src/services/handLayout.ts` and pins `HAND_ATTR`, `HAND_MADE_ATTR`, `HAND_EDIT_PREFIX` and `HAND_PROPERTIES` equal, in the style of `tests/unit/test_finding_conformance.py`.
- Modify: `src/services/graph/nodes.py`:
  - `build_reviewer_node`'s objective filter (:7166);
  - `rereview_committed_slides`'s failing set (:1005);
  - `fixer_node`, after `gate_emitted_html` (:7470).
- Test: `tests/unit/test_hand_edit_routing.py`, using the fake-model patterns of the existing graph-node tests.

**Interfaces:**
- Produces:
  ```python
  HAND_ATTR = "data-tellr-hand"
  HAND_MADE_ATTR = "data-tellr-hand-made"
  HAND_EDIT_PREFIX = "Hand edit: "
  HAND_PROPERTIES: tuple[str, ...]  # same order as the TS list
  def hand_edit_signature(html: str) -> tuple[str, ...]:
      """parse_slide_body; in document order, for each element with HAND_ATTR: tag + its listed properties'
      inline values (sorted by name); for each element with HAND_MADE_ATTR: its canonical subtree
      (sorted attributes, collapsed whitespace, no comments). Nested hand-made elements appear once (outermost)."""
  def keeps_hand_edits(original_html: str, candidate_html: str) -> bool  # signatures equal
  def is_hand_edit_finding(finding: Finding) -> bool                       # message starts with HAND_EDIT_PREFIX
  ```
- **build_reviewer_node:** `objective = [f for f in findings if f.objective and not is_hand_edit_finding(f)]`. Hand-edit findings are stored and shown like the others (status `open`) and never enter `fix_map`. A review whose only objective findings are hand-edit ones writes the row through the no-fix path.
- **rereview:** a hand-edit finding is never in `failing`, so it never earns a revise instruction.
- **fixer_node:** when `keeps_hand_edits(original_html, fixed_html)` is false, the candidate becomes the original (`changed` False, `change_summary` ""), and it logs a warning `hand_edit_guard` with the position only, no slide text.
- No schema, digest or payload-key change. `Finding` is untouched.

- [ ] **Step 1: Write the failing tests:**
  - `hand_edit_signature`: ignores attribute order, whitespace and non-hand changes. Changes when a listed property's value changes, when the marker list changes, or when anything inside a hand-made element changes. Run it over `tests/fixtures/hand_layout/flow_row.html` with markers added.
  - `a hand-edit rogue_colour finding gets no fix and stays open`.
  - `a real overflow beside a hand-edit finding still goes to the fixer`.
  - `a fixer candidate that changed a hand fill is discarded and the original lands`.
  - `rereview never counts a hand-edit finding as failing`.
  - Conformance: the TS and Python constants are equal.
- [ ] **Step 2:** Run `uv run pytest tests/unit/test_hand_edits.py tests/unit/test_hand_edit_routing.py tests/unit/test_hand_edit_conformance.py -q`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the files above, `uv run pytest tests/unit/test_agent_schema_registry.py tests/unit/test_agent_model_payload.py -q` (unchanged, must pass), and `uv run pytest tests/unit -q -k "graph or review or fixer"`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(graph): findings about hand edits go to the drawer only; the fixer never changes one`

---

### Task 11: Builder, build-reviewer and fixer prompts, measured and promoted

**Models:** test=opus impl=opus

**Files:**
- Modify:
  - `src/core/skills/builder.py`, the EDIT MODE block (:210–239) only;
  - `src/core/skills/fixer.py`, beside the inline-colour rule (:78–81);
  - `src/core/skills/build_reviewer.py`, in whichever variant(s) ship, which the pre-pass confirms. Blocks pinned byte-identical by existing tests (`HEAD_UNCHANGED_BLOCK_HASHES`, `test_prompt_precedence_fixes.py`) stay byte-identical.
- Create: `evals/configs/{builder,build_reviewer,fixer}/hand-edits.{yaml,md}`. Each `.md` is byte-identical to its role's new `INSTRUCTIONS`.
- Modify: `evals/packs/builder/mutations.py` (the `PointedEdit` table, :385–470), `evals/packs/build_reviewer/mutations.py` and `evals/packs/fixer/mutations.py`. Add cases generated from the Task 3 fixtures with markers:
  - Builder (train ≥ 4, held-out ≥ 2):
    - reword a title on a slide with a hand-moved row;
    - recolour a pointed box beside a hand-filled one;
    - make two non-hand boxes the same height beside a hand-resized one;
    - `make this box navy` pointed at a hand-filled box (here the change is allowed).
  - Build reviewer (train ≥ 4, held-out ≥ 2): an off-palette hand fill gives `rogue_colour` with the prefix; an off-palette AI inline colour gives `rogue_colour` without it; a slide with a spacer gives no finding about it.
  - Fixer (train ≥ 3, held-out ≥ 2):
    - a `rogue_colour` finding on a hand fill returns the slide unchanged;
    - an `overflow` elsewhere is fixed with the hand edits kept;
    - a `contrast_failure` on hand-made text is left unchanged.
- Modify: `evals/harness/scorers.py` and `evals/harness/mlflow_run.py`:
  - `hand_edits_kept_score(payload, output) -> tuple[bool, str]` compares `hand_edit_signature` of the input and output HTML. It is registered for builder and fixer cases whose payload HTML carries a marker. Cases where a pointed hand edit may change declare `expect.hand_change: [path]`, and those elements are excluded.
  - `hand_edit_attribution_score(payload, output)` checks the build reviewer's findings against `expect.hand_edit_criteria` (must have the prefix) and `expect.plain_criteria` (must not).
- Modify, via promote: `src/services/agent_definition_manifest_v1.py` and the hash pins it rewrites. Re-record `frontend/tests/fixtures/graphLifecycleContract.json`.
- Test: `tests/unit/evals/test_hand_edit_scorers.py` and `tests/unit/test_hand_edit_prompts.py` (phrase pins in the style of `test_ask_tellr_prompts.py`).

**Prompt content** (the author writes the prose; these are the rules it must state):
- **Builder EDIT MODE.**
  - Elements carrying `data-tellr-hand` or `data-tellr-hand-made` are the user's hand edits. Keep them, their listed style properties and both markers exactly as written, unless the user's instruction is about them (they are pointed at, or the instruction plainly names them).
  - An instruction that begins `Revise this slide so it no longer fails review:` is never about them.
  - A `data-tellr-hand-made="spacer"` element is an empty placeholder: keep it, and never put content in it.
- **Build reviewer.**
  - Report problems a hand edit causes as you would any other.
  - Start the message with exactly `Hand edit: ` when the finding is about a property listed in `data-tellr-hand`, or about an element with `data-tellr-hand-made`, or is caused by one.
  - Never report a spacer.
- **Fixer.**
  - Never change a property listed in `data-tellr-hand`, any part of an element with `data-tellr-hand-made`, or the markers.
  - The rule against inline colour, background and border colour does not apply to them.
  - If a finding can only be fixed by changing a hand edit, return the original unchanged.

- [ ] **Step 1: Write the failing tests:** both scorers (pass/fail pairs, `expect.hand_change` exclusion), and the prompt phrase pins for each rule above.
- [ ] **Step 2:** Run `uv run pytest tests/unit/evals/test_hand_edit_scorers.py tests/unit/test_hand_edit_prompts.py -q`. Expected: FAIL.
- [ ] **Step 3:** Write the scorers, the cases (`generate()`, as the packs do) and the prompt text. If a judge prompt must change for a case to be judged fairly, that is an owner edit (Global Constraints).
- [ ] **Step 4: Measure.** Log spend for every run in the ledger. The cap is USD 40.
  - Calibrate each new case set with `--calibrate`. Stop if a case is misclassified.
  - Over 3 repeats: `hand_edits_kept` must be 100% on every new builder and fixer train case, and `hand_edit_attribution` 100% on every new build-reviewer train case.
  - Run each role's existing train cases at `--repeats 1` on both `v1-baseline` and `hand-edits`. A case that passes on baseline and fails on `hand-edits` is re-run at `--repeats 3` on both. The bar fails only if `hand-edits` then passes it fewer times.
  - Run `python -m evals.edit_sequence --config evals/configs/builder/hand-edits.yaml` once. It must report 5/5.
  - Held-out: run once per role, and report only the aggregate line.
  - If a bar is missed after three prompt revisions, park the task with the numbers.
- [ ] **Step 5: Promote.**
  - Run `python -m evals.harness.promote --config builder=evals/configs/builder/hand-edits.yaml --config build_reviewer=evals/configs/build_reviewer/hand-edits.yaml --config fixer=evals/configs/fixer/hand-edits.yaml --run-id builder=<id> --run-id build_reviewer=<id> --run-id fixer=<id>`.
  - Check that each `INSTRUCTIONS` is byte-identical to its `.md`.
  - Re-record the contract: `DATABASE_URL=sqlite:////tmp/tellr-contract-rerecord.db uv run python -m tests.integration.graph_lifecycle_journey --write-contract frontend/tests/fixtures/graphLifecycleContract.json`.
  - Run `uv run pytest tests/unit -q`. Expected: PASS. Phrase or hash pins that the new text legitimately changes follow the Owner gates rule.
- [ ] **Step 6: Commit** `feat(prompts): builder, build reviewer and fixer keep hand edits`. Put the run ids, pass rates and spend in the commit body.

---

### Task 12: Journeys, the export check and docs

**Models:** test=opus impl=sonnet

**Files:**
- Create: `frontend/tests/e2e/hand-layout.spec.ts`. It uses a mocked backend, as `inline-text-edit.spec.ts` does: a mutable deck served on GET `…/sessions/<id>/slides` and PATCH `…/api/slides/<n>`, built from `tests/fixtures/hand_layout/flow_row.*`, plus one Legacy deck.
- Create: `tests/unit/test_export_hand_layout.py`. It uses `build_pptx_guarded` (`tests/fixtures/export_snapshot_support.py`) and the huashu skip marker from `tests/unit/test_export_svg_raster.py`. It is skipped where the sidecar is unavailable.
- Modify docs:
  - `docs/technical/slide-viewer.md`: a "Hand layout" section covering layout mode, the messages, arming, the keyboard-model change, history, the selection bar and the gate, plus rows in the component table.
  - `docs/technical/ai-slide-edits.md`: a "Hand edits" section covering the markers, the prefix, the routing and the fixer guard.
  - `docs/technical/frontend-overview.md`: the component inventory.
  - `CONTEXT.md`: the terms *Hand edit*, *Hand-made element*, *Spacer* and *Layout selection*.
  - The user-guide page for in-place editing (text only; do not regenerate `docs/user-guide/images`).

**Interfaces:**
- Consumes: everything above.

- [ ] **Step 1: Write the failing tests:**
  - e2e:
    - **The owner's example:** draw a rectangle around the flow row and drag it down 48 px. Each PATCH body's slide has `translate: 0px 48px` on each moved element. Every other pointable's rect is unchanged. After a reload they are still moved.
    - Resize a box. Fill one with a swatch.
    - `Add text box`, type, click away. `Add box`.
    - Duplicate a card. Delete a box: its neighbours' rects are unchanged.
    - ⌘Z twice, then ⌘⇧Z.
    - Ctrl-click opens no context menu.
    - With nothing selected, arrows page. After Escape out of a text box, arrows page.
    - A Legacy deck shows no Add buttons, and a drag there moves nothing. A read-only session has none of the tools.
    - No PATCH body contains `data-tellr-overlay`, `data-tellr-point` or `data-tellr-pointed-on`.
  - Export:
    - A one-slide deck with a box at `translate: 0px 48px`, a resized box, a hand fill, a hand-made box and a spacer.
    - In `slide1.xml`, the moved box's shape sits 48 px (in EMU) below where the unmoved fixture puts it.
    - The fill colour is present, and no shape is written for the spacer.
- [ ] **Step 2:** Run (after the lsof check) `cd frontend && npx playwright test tests/e2e/hand-layout.spec.ts`, and `uv run pytest tests/unit/test_export_hand_layout.py -q`. Expected: FAIL (or the export test SKIPPED where the sidecar is unavailable; record which).
- [ ] **Step 3:** Fix what the journeys find, then write the docs.
- [ ] **Step 4:** Run the full `npx vitest run`, `npx tsc -b`, `npx eslint .`, and (after the lsof check) `npx playwright test tests/e2e/hand-layout.spec.ts tests/e2e/edit-bridge.spec.ts tests/e2e/inline-text-edit.spec.ts tests/e2e/ask-tellr.spec.ts tests/e2e/slide-surface-fidelity.spec.ts tests/e2e/viewer-readonly.spec.ts`. Then `uv run pytest tests/unit -q`. Expected: PASS.
- [ ] **Step 5: Commit** `test(editor): hand layout journeys and export check; docs`

---

## Order and parallelism

Strictly sequential, in one worktree.

| Task | Depends on |
|---|---|
| 1 | — |
| 2 | — |
| 3 | — |
| 4 | 3 |
| 5 | 3, 4 (`Measured`) |
| 6 | 5 |
| 7 | 3, 5 |
| 8 | 4, 7 |
| 9 | 8 |
| 10 | 3 (conformance with the TS constants) |
| 11 | 10 |
| 12 | 1–11 |

Outside the chain:
- the devloop deploy (`deploy-tellr-dev`, a fresh `devloop` instance of 17 characters or fewer);
- `probes/adopt_shipped.py` after each redeploy;
- the owner's browser check on a real Agent deck, including real **PPTX, Google Slides and PDF** exports of a hand-edited slide compared with the stage (the PDF path is client-side html2canvas, which no automated test here covers), and resizing a real Chart.js chart (it should redraw at the new size);
- an AI edit to that slide afterwards that keeps the hand edits.
