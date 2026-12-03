# In-place text editing on the slide stage — design

**Date:** 2026-12-02
**Status:** design for build. Supersedes the "inline WYSIWYG" scope of PRD §6.4 / workstream 8
(`docs/superpowers/specs/2026-07-30-tellr-agentic-rebuild-prd-design.md`) for this version.
**Branch:** `feat/inline-text-edit`

Throughout, **(owner)** marks a decision the owner made in the design conversation and
**(my call)** marks one the author made and the owner has not yet confirmed.

---

## 1. Intent

Tellr is AI-first: the AI writes the deck and the user steers it in chat. This version does not
change that. What it adds is a way to **tidy a slide by hand without leaving Tellr**.

The most common hand edit today is **rewording a title or paragraph, usually to make it sound
less like AI wrote it**. Today users do that (and rearranging boxes and lists) after exporting to
Google Slides. The existing in-app editor does not serve it: it is a pop-up with the slide's
text shown as a tree beside a half-size preview, and you edit the tree, not the slide.

So the goal is: **click the text on the slide, retype it, done**, with the small amount of
formatting a rewording needs.

## 2. Goals

1. **Text is editable in place on the stage.** Hover shows which text is editable; a click puts
   the cursor in that text on the slide itself. No mode switch, no pop-up. (owner — "option A,
   always on, like Google Slides")
2. **Saves itself.** A text box saves when the user clicks away from it (blur). (owner, via A)
3. **Basic inline formatting:** bold, italic, underline. (owner)
4. **Bullets can be added and removed.** Enter at the end of a list item adds a bullet;
   Backspace in an empty bullet removes it. (owner)
5. **Formatting is reached through a small floating bar** that appears just above selected text
   (B, I, U, and — inside a list — an "Add bullet" button), and also through ⌘B / ⌘I / ⌘U (Ctrl
   on Windows/Linux). The bar disappears when nothing is selected. (owner — "option 1"; the
   mockup showed a bullet *toggle*, narrowed to "Add bullet" in lists — see §6.4, my call)
6. **The pop-up editor is removed**, including its stage-toolbar pencil button ("Edit slide
   HTML") and its "insert image" button. (owner)
7. **Works on every deck, Agent and Legacy alike.** The Legacy freeze is about generation; this is
   a deck feature and saves through the shared slide route, so Legacy decks switch to the new
   editor too. (owner)

## 3. Non-goals (this version)

- **Moving, resizing, or rearranging** boxes, columns, or list order. (owner — "keep the scope
  slim… just in place text editing")
- **Adding or deleting elements** other than list items (no new text boxes, shapes, images).
- **Styling:** fonts, font sizes, colours, alignment, links. These stay with the AI and the deck
  template. (my call — the owner was told and did not object)
- **A raw-HTML view.** PRD §6.4 wanted one kept as a power-user escape hatch; with the pop-up
  gone there is no HTML view at all. (my call, follows from goal 6)
- **Editing charts, images, icons or SVG text.** They are not text boxes and get no outline.
- **Inserting images by hand.** Goes away with the pop-up (goal 6). Image *generation* from the
  stage toolbar is unaffected.
- **Any change to generation, the agent graph, the deck spec, or the Legacy engine.**
- **Speaker notes.** They already have their own editor in the drawer's Notes tab.

## 4. Anti-goals (would make this a failure even if it technically works)

- **Breaking slide paging or focus.** Arrow keys, wheel-over-stage paging and Escape must keep
  working exactly as `docs/technical/slide-viewer.md` "Keyboard Model and Focus Guard" and
  "Scroll Semantics — INVARIANT" describe whenever the user is *not* typing. The previous
  attempt at interactive slides killed keyboard paging permanently after one click; that must
  not come back.
- **Corrupting the slide.** Saving must change only the text (and the inline formatting / list
  items) the user touched. Layout, classes, styles, scripts, chart containers and the slide
  wrapper must survive unchanged outside the edited element — DOM-equivalent: parsing the saved
  and the original HTML gives the same tree everywhere but the edited element. (Byte identity
  is not attainable through a DOM parse, and the iframe renders the parsed tree anyway; the old
  editor round-tripped the same way.) A save must never write the
  *rendered* DOM back (chart canvases, script-mutated nodes, injected editing attributes).
- **Becoming a Google Slides clone.** No formatting toolbar beyond §2.5, no layout tools.
- **Weakening the slide sandbox.** The stage iframe stays `sandbox="allow-scripts"` (no
  `allow-same-origin`) and every slide document still goes through `buildSlideDocument` with
  its CSP (`slide-viewer.md` "Security Invariant").
- **Losing a user's typing silently.** If a save fails (version conflict, lock, 5xx), the user
  is told and the box is not quietly reverted with no message.

## 5. How the AI and hand edits interact

The owner's position: **the slides are the source of truth; the agent always works from the
latest saved slides; the deck spec does not hold the wording.** (owner) The code agrees:

- `SlideSpec` (`src/domain/deck_spec.py`) carries `purpose`, `content_brief`, `look` etc. —
  briefs, not literal text.
- `PATCH /api/slides/{index}` (`src/api/routes/slides.py::update_slide` →
  `chat_service.update_slide`) already: checks CAN_EDIT and the editing lock (423), takes the
  session lock (409 if a turn is running), honours `expected_version` (409 on conflict), keeps
  the slide's `slide_id`, scripts and notes, stamps the editor, creates a save point, and calls
  `spec_sync.mark_dirty` so the background arc review re-reads the deck's narrative.
- Verification is keyed by content hash, so an edited slide's old verification simply stops
  matching (see the comment in `SlideViewer.tsx::handleUpdateSlide`).

So **no backend change is required** for correctness. This is a front-end build.

## 6. Behaviour, in detail

### 6.1 Who can edit, and when
- Only users who can edit the deck today: the stage is editable exactly when the existing
  editing controls show (`readOnly` false and `onSlideChange` supplied — AppLayout's
  `isReadOnly` covers view-only access, version preview and not holding the editing lock).
  Read-only viewers see no outlines and the stage behaves exactly as today. (my call — mirrors
  the existing controls)
- **No editing while a chat turn is running on the deck** (`insertDisabled`, which AppLayout sets
  to `isGenerating`): outlines disappear and clicks do nothing. If the user is mid-edit when a
  turn starts, their box is saved first or, if that is refused, they get the refusal message.
  (my call — the backend would refuse with a 409 anyway)

### 6.2 What counts as editable text
- Leaf-ish text containers in the slide: headings, paragraphs, list items (and the list as a
  whole for bullet add/remove), table cells, and divs/spans whose content is text. The old
  `treeParser.ts` rule (an element with direct, non-blank text, not inside
  `canvas/script/style/svg/img`) is a reasonable starting point. The builder decides the exact
  rule; it must never offer the slide wrapper (`.slide` or its section root) itself, and never
  anything inside a chart container or SVG.
- Page-number tokens and presenter-text asides are handled by the existing server-side
  `retokenise_slide_numbers` / `extract_presenter_text`; the editor needs no special case beyond
  not breaking them.

### 6.3 The interaction (option A)
1. **Hover:** an editable element gets a light outline and a text cursor.
2. **Click:** the caret goes into that element at the click point; the outline becomes the
   "editing" outline. Only one element is being edited at a time.
3. **Typing:** while the caret is in the element, every key goes to the text. Arrow keys move
   the caret; they do not page. Home/End move within the text.
4. **Escape:** reverts the element to how it was when editing began and leaves editing. Focus
   returns to the stage so paging works again.
5. **Click away / Tab out / page to another slide:** commits the element (if changed) and
   leaves editing. A small status chip on the stage shows "Saving…" then "Saved" (not a toast:
   toasts last 5 s and would stack on every box). The thumbnail updates from the refreshed deck.
   While a box is being edited, wheel and arrow keys never page; click away first.
6. **Undo within the element** (⌘Z) is the browser's native contenteditable undo. Undo *after*
   a save is the existing save-point restore — no new undo UI. (my call)

### 6.4 Formatting bar (option 1)
- Appears above a non-empty text selection inside the element being edited; hidden otherwise.
- Buttons: **B**, *I*, U. Active state reflects the selection.
- **Inside a list only**, an "Add bullet" button inserts a new empty bullet after the current
  one. Turning a paragraph into a list (or back) is a structural change and is out for this
  version. Removing a bullet is Backspace in an empty bullet. (my call — the owner asked for
  "adding removing bullets"; Enter/Backspace already do both, the button makes adding visible)
- Same actions on ⌘B / ⌘I / ⌘U.
- The bar is rendered at a readable size regardless of the stage's scale (it must not shrink
  with a small slide).

### 6.5 Paste
- **Paste inserts plain text** (line breaks preserved as line breaks / new list items inside a
  list). Pasting from Google Docs or Word must not bring their spans and styles into the slide.
  (my call — the anti-goal "corrupting the slide" requires it)

### 6.6 What a save writes
- The builder starts from the slide's **stored HTML** (`slide.html`), not the iframe's live DOM.
- The edited element's new content is reduced to an allow-list: text, `<b>/<strong>`,
  `<i>/<em>`, `<u>`, `<br>`, and — inside lists — `<li>` items. Anything else the browser's
  editing produced (`<span style>`, `<font>`, `<div>` wrappers, `&nbsp;` runs) is normalised
  away. Markup that was *already* in the element before editing and the user did not touch
  (e.g. a styled `<span class="accent">` inside a title) is preserved. (my call on the exact
  allow-list; the builder may extend it if a real slide needs it)
- That content replaces the element at the same position in the stored HTML; everything else
  in the slide is unchanged.
- The result is saved through the existing `api.updateSlide(index, html, sessionId)` path with
  the existing 409 / 423 handling and the deck refresh that follows it.
- One save per committed element. Each save creates a save point, as today; the save point
  description should say it was a text edit ("Edited text on slide N") rather than "(HTML)".
  (my call — a one-line backend wording change; coalescing save points is out of scope)

### 6.7 Failure handling
- **409 version conflict / 423 lock / 409 busy:** show the server's message in a toast, refresh
  the deck (as `handleUpdateSlide` does today), and drop the local edit. The user's typed text
  should be recoverable — at minimum, the toast says the edit was not saved. (my call)
- **Network / 5xx:** keep the element showing the user's text, and the status chip shows
  "Not saved" with a **Retry** button that re-sends the slide.

## 7. Constraints the builder must respect

- **The stage iframe focus model** (`docs/technical/slide-viewer.md` "Iframe boundary
  (INVARIANT)"; comment above `isTypingTarget` in `SlideViewer.tsx`). The stage iframe today has
  `pointer-events: none` and `tabIndex={-1}` precisely because focus inside it never delivers
  keydown or wheel to the parent. Making text editable means the slide must take pointer input
  for editors. The builder must choose and document a design that keeps paging working when not
  typing. The two shapes on the table:
  - **Bridge inside the iframe** — a trusted script injected by `buildSlideDocument` (the
    precedent is `KEY_BRIDGE_SCRIPT`, used by presentation mode) makes the elements
    contenteditable, forwards wheel and non-typing keydown to the parent with `postMessage`,
    and posts each commit back to the parent. Keeps rendering byte-identical to today.
  - **Edit in the parent document** — render the slide into a shadow root on the stage while
    editing. Simpler focus, but a second rendering path with its own CSS/script isolation
    problems, and `slide-viewer.md` says every surface must go through `buildSlideDocument`.
  The author's lean is the bridge; the builder decides, measures, and records the decision in
  `slide-viewer.md`.
- **`postMessage` from a sandboxed (opaque-origin) iframe** arrives with origin `"null"`. The
  parent must accept edit messages only from the stage iframe's own `contentWindow`, and must
  treat their content as untrusted (the slide's own scripts run in the same frame and can post
  too). The parent re-derives the saved HTML from the stored slide HTML plus the sanitised
  element content (§6.6), so a forged message can at worst change the text of the slide the
  editor is already allowed to edit.
- **Read-only and thumbnail surfaces keep today's behaviour exactly.** The ribbon, presentation
  mode, exports and read-only stage must not gain editing attributes or the bridge.
- **Box model and frame parity:** the stage's rendering must stay byte-identical to the other
  preview surfaces when no edit is in progress (`tests/unit/test_preview_box_model_parity.py`,
  `frontend/tests/e2e/slide-surface-fidelity.spec.ts`, `slide-host-frame.spec.ts`). Editing
  outlines must not change layout (use `outline`, not `border`).
- **Legacy decks:** no change to the Legacy engine or chat path. The editor is deck-mode
  agnostic.

## 8. What gets removed

- `frontend/src/components/SlidePanel/HTMLEditorModal.tsx`, `VisualEditorPanel.tsx`,
  `ElementTreeView.tsx`, `visualEditor.types.ts`; `treeParser.ts` if nothing reusable survives.
- The stage-toolbar "Edit slide HTML" button (`data-testid="stage-edit-slide"`) and the
  `isEditing` / `indexWhenOpened` state that drives the modal in `SlideViewer.tsx`; the same
  modal usage in `SlidePanel/SlideTile.tsx` if that component is still mounted anywhere.
- Tests and docs that pin the old editor: `frontend/tests/e2e/slide-viewer.spec.ts`
  (`stage-edit-slide opens the HTML editor modal`), `slide-operations-ui.spec.ts` (edit
  section), `viewer-readonly.spec.ts` (the `stage-edit-slide` absence check becomes an
  "editing affordance absent for read-only" check), the `VisualEditorPanel` references in
  `tests/unit/test_preview_box_model_parity.py`, and `docs/technical/slide-viewer.md` /
  `docs/technical/frontend-overview.md` sections that describe the modal.

## 9. How we'll know it works

- On a real deck (Agent and Legacy), an editor can: click a title, retype it, click away, see
  "Saved", reload, and see the new title; bold a word; add a bullet with Enter; remove one with
  Backspace; Escape out of a change and see it reverted.
- After any of those, arrow keys and wheel page slides again without an extra click.
- A read-only viewer sees no outlines and cannot type.
- During a chat turn the stage shows no outlines.
- The saved HTML differs from the original only inside the edited element (assert on a diff in
  tests, using real generated slide HTML fixtures with charts and design-system wrappers).
- The chat agent, asked next to edit that slide, works from the hand-edited wording.
- Existing frame-parity and surface-fidelity tests stay green.

## 10. Left to the builder

- Bridge vs. parent-document editing (§7) — with the measurement and the `slide-viewer.md`
  write-up.
- The exact "editable element" rule (§6.2) and how elements are addressed between the rendered
  copy and the stored HTML (path, injected ids stripped on save, or another scheme).
- The exact sanitiser allow-list (§6.6) within the stated intent.
- Placement maths for the floating bar across the stage's scale transform.
- Test strategy split between Vitest (pure HTML-merge / sanitise functions, bridge message
  handling) and Playwright (the real interaction and paging regressions).

---

## Addendum — 2026-12-03: font size and text colour

After trying the build on devloop, the owner added **font size and text colour** to the floating
bar, and chose that over a full Genie-Slides-style Style pane for now. The Style pane (font
family, alignment, spacing, link, background, border) stays a separate, later project. This
narrows §3's "Styling" non-goal: size and colour of selected text are in; fonts, alignment and
links are still out.

- **Size (owner).** A trigger in the bar shows the size where the selection starts. It opens a
  menu of px presets and a field for any size from 6 to 200 px (Enter applies). **Default**
  removes a size that was set. (The preset list and the range are my call.)
- **Colour (owner: "a colour picker like this", Genie Slides' fill picker).** It has a
  saturation/brightness square, a hue slider, an opacity slider, hex and opacity fields, and
  swatches. The swatches are **the deck's own colours** (from its CSS and the slide, most used
  first, plus black and white), so a hand edit stays on palette. Genie's gradient and image
  fills and its colour search are left out because they don't apply to text. (My call.)
- **What is saved.** A `<span>` with only `color` (literal colours, saved as hex) and/or
  `font-size` (px), validated on save by the same rules the bar uses. Anything else in a style
  still unwraps the span.
- **Risk to watch.** The design reviewer treats an off-palette colour as a rogue colour, so a
  later AI pass over that slide may "fix" a colour the user chose. Picking from the swatches
  avoids this.
