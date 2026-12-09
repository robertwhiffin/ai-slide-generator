# Hand layout on the slide stage: move, resize, recolour and add boxes — design

**Date:** 2026-12-07
**Status:** design, awaiting owner review.
**Branch:** `feat/movable-boxes`
**Follows:** in-place text editing (PR #402,
`docs/superpowers/specs/2026-12-02-inline-text-editing-design.md`) and Ask Tellr (PR #403,
`docs/superpowers/specs/2026-12-03-ask-tellr-design.md`, where this is "project two").
**Prototype:** `~/tellr-loop/movable-boxes/.superpowers/brainstorm/21690-1796638505/content/move-prototype.html`
(a throwaway, clickable prototype on a real Agent-mode slide. The owner tried it, chose mode
**B**, and said "this is very good". It shows the interaction, not the final look or code.)

Throughout, **(owner)** marks a decision the owner made in the design conversation and
**(my call)** marks one the author made and the owner has not yet confirmed.

---

## 1. Intent

Sometimes the AI sparks an idea and it is faster to act on it than to describe it and wait for
the agent loop. The owner's example: a slide whose content is right but sits in the top half.
They want to ⌘-click the three boxes in a row and drag them down half an inch so the slide fills
its space, without changing the content.

Rearranging layout is the most common hand fix users make today, after exporting to Google
Slides. (owner) This project brings that fine-tuning into Tellr. The rule is simple: **if it's on
the slide, you can move it.** (owner)

Ask Tellr made the prerequisite true: AI edits to an existing slide start from the slide's
stored HTML, so a hand change can survive later AI edits. This design makes sure it does.

## 2. Goals

1. **Anything on the slide can be selected and moved**: text, boxes, images, icons, charts,
   arrows, the footer. The slide itself never moves. (owner) "Anything" is exactly what Ask
   Tellr can point at (`services/pointing.ts`, `annotatePointables`). Inline runs (`span`,
   `strong` and the rest) move with their block. (my call, follows from reusing pointing)
2. **Free placement, as in Google Slides.** (owner) A moved thing shifts from where the layout put
   it. Nothing else on the slide moves, the gap it leaves stays, and it may overlap other things.
   Neighbours never reflow to make room. Reordering slots in a flex/grid layout is not this
   feature.
3. **Resize** with handles. Neighbours stay put (same rule as moving), text inside rewraps, and
   font sizes do not change. (my call, owner accepted in the playback)
4. **Recolour**: **Fill** and **Border** colour on whatever is selected. (owner)
5. **Add**: a **Text box** and a **Box**, plus **Duplicate** and **Delete** of what is selected.
   (owner accepted the proposal)
6. **Undo and redo by hand**: ⌘Z / ⌘⇧Z for hand edits. Versions (save points) are for
   generations. (owner: "slide versions are for the generations, cmd z is for hand edits")
7. **Hand edits are untouchable by the AI**, but the AI's reviewers can still raise findings
   about them. (owner: "untouchable, but the review agents should be able to surface any
   criticisms or findings")
8. **Exports show the slide as the user left it**: PPTX, Google Slides, PDF and HTML.
   (my call; recon says the exports read where the browser drew each element. §8 says how to
   verify.)

## 3. Non-goals

- **Legacy decks.** The hand layout tools are Agent-only. (owner) On Legacy decks the text
  editor works exactly as PR #402 left it, with no move, resize, recolour, add, duplicate, delete or
  stage-level undo. The Legacy engine cannot honour goal 7, and Legacy generation is frozen. The
  one shared change that reaches Legacy decks is in the save path, not the editor: their text
  saves fold into the latest version too (§6.10).
- **Reflow or reordering** inside a flex/grid layout ("drop this card into the second slot").
  (owner, by choosing free placement)
- **Arrows following boxes.** Arrows on real slides are ordinary siblings in the row (a `→`
  character, or a CSS dashed line such as `.ad-darrow` that stretches between its two boxes). They
  are not connectors. Moving a box leaves its arrow where it was. The user moves arrows like
  anything else, by selecting them too. (owner, by choosing free placement)
- **The rest of the Style pane**: border width and style, corner rounding, shadows, font family,
  alignment, spacing, links. That stays the separate later project the inline-text addendum
  named. This project takes fill and border colour from it, nothing more. (owner)
- **Colouring a whole box's text from the selection bar.** Text colour stays in the format bar
  over selected text. (my call: deck classes set their own colours on parts of a box, so a
  box-level text colour would only partly apply)
- **Inserting images by hand, lines, arrows, other shapes, and copy/paste between slides.**
  (my call, owner accepted) Image generation from the stage toolbar is unchanged.
- **Hand slide-level operations** (insert, delete, reorder slides, notes): they keep creating
  save points as today. Only hand edits *on a slide* follow §6.10. (my call)
- **Touch and pen input.** Mouse and trackpad only. (my call)
- **Read-only viewers, and while a turn is running**: no hand tools, as with text editing.
  (my call, mirrors PR #402)
- **Any change to the Legacy engine, the MCP interface, or the architect's view of slides.**

## 4. Anti-goals (would make this a failure even if it technically works)

Carried from the two earlier designs, which the owner accepted, and extended. (my call)

- **The AI undoes a hand edit nobody asked it to.** A moved box jumps back, a fill is "fixed" to
  a palette colour, a resized box is re-laid out, without the user asking.
- **Things the user did not touch move.** Moving, resizing or recolouring one thing changes the
  position, size or look of anything else, except the contents of a box being resized.
- **Corrupting the slide.** A save changes only what the user changed. It never writes the
  rendered DOM back (chart canvases, script-mutated nodes, editing attributes, outlines,
  handles), and the `{{image:ID}}`, `{{ds-asset:ID}}`, `{{slide:number}}` and `{{slide:count}}`
  handles survive.
- **The text editor gets worse.** One click still puts the cursor straight into text. Selecting
  words, the format bar, the hold, paste, Escape and in-box undo behave as PR #402 left them.
- **Breaking paging or focus** beyond the one deliberate change in §6.6. With nothing selected,
  arrow keys, wheel and Escape behave exactly as `docs/technical/slide-viewer.md` describes.
- **Weakening the slide sandbox.** The stage iframe stays `sandbox="allow-scripts"` with no
  `allow-same-origin`, and every slide document still goes through `buildSlideDocument`.
- **Losing the user's work silently.** A failed save is shown, as for text edits.
- **Versions flooded by fine-tuning.** Ten minutes of nudging must not push generation save
  points out of the 40-per-session limit.

## 5. How it fits the current system

What exists, for the builder to start from:

- **Stage and bridge.** `frontend/src/components/SlideViewer/SlideStage.tsx` owns the stage,
  `EDIT_BRIDGE_SCRIPT` in `frontend/src/services/slideDocument.ts` runs inside the sandboxed
  frame, and they talk only through the `tellr:edit-*` messages in
  `frontend/src/services/editBridgeProtocol.ts` (strict parse). Read
  `docs/technical/slide-viewer.md` "In-place text editing" and "Pointing and Ask Tellr" first;
  every focus, hold and source-check rule there applies here.
- **Pointing.** `annotatePointables`, `describePoint` and `pointIdAt` (`pointing.ts`) already
  give every pointable element an id and a `(path, tag)` address on the stored HTML. The stage
  keeps one ordered pointed set per slide (max 20), and the bridge already reports every
  mousedown as `tellr:edit-point` with `additive` for ⌘/Ctrl. **The selection in this design is
  that same set.** (my call) Select, then Ask Tellr about it, works without a second selection
  model.
- **Saving.** `onCommitText` → `SlideViewer.handleCommitText` → `api.updateSlide` →
  `PATCH /api/slides/{index}` → `ChatService.update_slide` (`src/api/services/chat_service.py`).
  It runs one save at a time in a chain, handles 409/423 as `rejected` and network/5xx as
  `failed` with Retry, restores asset handles (`_restore_asset_handles`), keeps `slide_id`,
  scripts and notes, and today creates a save point "Edited text on slide N" on every save.
  Hand layout saves use this same path.
- **Text colour precedent.** Editor spans carry an empty `data-tellr-style` marker
  (`STYLE_MARKER_ATTR`) beside a validated `style`. `textStyle.ts` validates colours (literal hex
  or rgb/rgba, saved as lower-case hex) and sizes. `ColorPicker.tsx` with `deckSwatches` is the
  picker. Fill and border reuse the picker and the colour rules.
- **AI edit mode.** `docs/technical/ai-slide-edits.md`. The builder's EDIT MODE block
  (`src/core/skills/builder.py`) already says "keep every other element, attribute, class,
  inline style and handle exactly as written". The build reviewer (`build_reviewer.py`) has
  `overflow` and `rogue_colour`. The fixer (`fixer.py`) is MINIMAL CHANGE but forbids inline
  colour, background and border colour outright. That rule is what threatens a hand fill.
- **Real slides** are flex/grid layouts inside a 1280×720 `.slide` frame. Recon read the
  Meridian eval fixtures (`evals/fixtures/meridian/gold`) and a real Agent-mode deck exported from
  prod, `~/tellr-loop/deck-style/agent-mode-prod.html` (outside the repo; the prototype's slide
  comes from it). In that deck's CSS, `.slide` is `position:absolute; inset:0`, the footer is
  absolutely positioned, a gantt bar uses `transform: translateY(-50%)`, and a dashed arrow
  (`.ad-darrow`) is a `flex:1` element with a CSS triangle. Its flow-diagram slide puts `→`
  characters between boxes in one flex row. In generated body content, nothing else is
  absolutely positioned.
- **Chart scripts** are stored per slide in `Slide.scripts`. The builder prompt writes one block
  per canvas, starting `// Canvas: <id>`, guarded `if (c) { new Chart(c, …) }`
  (`src/core/skills/builder.py`, `src/core/defaults.py`), and all of a slide's scripts run inside
  one `try` at render (`slideDocument.ts`). `PATCH /api/slides/{index}` carries HTML only and keeps
  the slide's scripts.

## 6. Behaviour, in detail

### 6.1 Who gets the hand tools, and when
- The same gate as text editing (editable stage: not read-only, `onSlideChange`, a session, no
  turn running), **and** the deck is an Agent deck. AppLayout passes `onAskTellr` under that
  condition today, and also withholds it when `isGraphVersionOlder` (the deck was made by a newer
  graph than this release runs). The hand tools follow the same rule, so they show exactly when
  Ask Tellr does. (owner for Agent-only; my call for reusing the gate)
- Without the gate, the stage behaves exactly as today (text editing only on Legacy decks;
  nothing on a read-only stage).
- If editing is switched off mid-gesture (a turn starts), the gesture is dropped and the slide
  reverts to its last saved state. A finished gesture whose save is still queued goes through
  the save chain as text saves do. (my call)

### 6.2 Selecting
- **Click** works as today: it points at the innermost pointable element under the pointer and,
  on text, puts the cursor in it (and shows ✦ Ask Tellr). The clicked element is the selection.
- **⌘-click, Ctrl-click (any OS) and Shift-click** add or remove an element and open no text
  box. (owner for ⌘/Ctrl; Shift-click is my call, owner accepted) Inside an open text box,
  Shift-click keeps extending the text selection, as now.
- **On a Mac, Ctrl-click must not open the browser's context menu** on an editable slide. Only a
  Ctrl-held `contextmenu` is suppressed. A plain right-click inside open text still shows the
  browser menu (spelling suggestions). (my call, owner accepted)
- **Drag on empty slide background** draws a selection rectangle. On release it selects the
  outermost pointable elements whose boxes lie wholly inside it, or adds them with
  ⌘/Ctrl/Shift held. A plain click on the background still clears the selection. This is the
  quick way to grab a whole row, as in the owner's example. (my call, in the prototype the owner
  approved)
- The selection is the pointed set: at most 20 elements, kept per slide while paging, dropped
  when the slide leaves the deck. If a rectangle would select more than 20, the builder decides
  how to tell the user (§10).
- **Hover** outlines what a click or drag would grab, as today.

### 6.3 Moving
- **Press and drag moves exactly what is under the pointer**, the same element a click there
  would point at (mode B in the prototype). (owner) To move the box around some text rather than
  the text, the user grabs the box's own area (padding or edge), or draws a selection rectangle
  around it.
- If the pressed element is selected (or inside a selected element), the whole selection moves
  together. Otherwise the pressed element alone becomes the selection and moves.
- A press that moves less than a few pixels is a click (§6.2). (my call; the prototype uses 4 px)
- **Inside an open text box, a drag selects words**, as today. The open box can still be moved
  by dragging its selection outline (a grab band at its edge), as in Google Slides. Pressing
  outside the open box commits it first, as a click away does today. (my call)
- If one selected element is inside another selected element, only the outer one moves (the
  inner one goes with it). (my call)
- **Nothing can leave the slide.** The selection's bounding box is clamped to the 1280×720
  frame. (my call, owner accepted) This also keeps the AI checker's `overflow` rule from firing
  on a move.
- A moved element paints above elements that have not moved. That is how CSS offsets behave
  (they create a stacking context), and it is accepted. §6.7's Bring to front / Send to back
  controls the order explicitly. (my call)
- **One finished drag is one save** (§6.11).

### 6.4 Resizing
- With exactly one element selected, eight handles show on its outline (corners and edges).
  (my call, in the prototype)
- Dragging a handle changes the element's own width and/or height. Its neighbours do not move:
  the element keeps its footprint in the layout, and the extra size overlaps whatever is next to
  it. (my call, owner accepted)
- Text inside rewraps and keeps its font size. Children of a resized box lay out inside its new
  size, which is the one place things the user did not touch may move.
- Images and icons keep their proportions when resized from a corner. Edge handles stretch one
  dimension. (my call)
- Charts redraw at the new size (their containers are responsive today). The builder confirms
  this on a real Chart.js slide.
- Resizing is clamped to the slide frame and to a small minimum size. (my call)

### 6.5 Snapping
- While moving or resizing, edges and centres snap (within about 6 slide px) to the slide's
  edges, its centre lines, its content margins, and the edges and centres of other elements that
  are not part of the moving selection. Pink guide lines show each active snap. (my call, owner
  approved in the prototype) The builder decides whether a modifier turns snapping off.

### 6.6 Keys
- **Arrow keys nudge the selection** by 1 slide px, or 10 with Shift, when nudging is armed and
  no text box or Ask Tellr input is open. A burst of nudges is one save after a short pause.
  (my call, owner accepted)
- **Nudging is armed only by a layout selection**: a drag, a selection rectangle, a
  ⌘/Ctrl/Shift-click, or a click on a non-text element (a box's own area, an image, a chart, an
  icon). A plain click that opened a text box does not arm it. So after typing and Escape, arrows
  page exactly as today, even though the text stays pointed at for Ask Tellr. (owner) Escape with
  no box open still clears the set, and with it the arming.
- **This is the one deliberate change to paging**: after a layout selection, arrows nudge
  instead of page until Escape clears the selection. Wheel paging is unchanged.
  `slide-viewer.md` "Keyboard Model and Focus Guard" must be updated to say so.
- **Delete / Backspace** delete the selection when no text box or input is open (§6.8).
- **⌘D** duplicates the selection (§6.8). **⌘Z / ⌘⇧Z** (and Ctrl+Y off macOS) undo and redo
  hand edits (§6.9). Inside an open text box, all of these keep their text-editing meanings.
- The bridge must keep forwarding every key it does not handle (`tellr:edit-key`), so the
  viewer's other keys keep working.

### 6.7 The selection bar
- When the selection is non-empty and no text box is open, a small bar sits by the selection, at
  app scale (it must not shrink with a small stage), beside ✦ Ask Tellr. It holds **Fill**,
  **Border**, **Duplicate**, **Bring to front**, **Send to back** and **Delete**.
  (owner for Fill and Border; the rest are my call: front/back is there because moved and new
  things overlap, and a new box placed behind content needs Send to back)
- Each action applies to every selected element.
- **Fill and Border** open the existing colour picker (`ColorPicker.tsx`): the deck's own colours
  first as swatches, any colour allowed, plus **No fill** / **No border**. Picking a border colour
  for an element with no border gives it a thin solid one (1 px); No border removes the border.
  (owner for the picker and free choice; the 1 px default is my call) Colours are validated by
  `textStyle.ts`'s rules. Opening the picker uses the existing hold protocol where a text box is
  involved.
- When a text box is open, the format bar shows over selected text exactly as today, and the
  selection bar is hidden. (my call)

### 6.8 Adding, duplicating, deleting
- **Add Text box** (stage toolbar): a text box in the deck's body text style (the slide's own
  text font and ink colour when the deck has no body piece), placed in the middle of the slide,
  selected, with the cursor in it. (owner accepted)
- **Add Box** (stage toolbar): a box in the deck's own card look (its card piece or class when the
  deck style has one; otherwise a white fill and a 1 px hairline border in the deck's colours),
  placed in the middle of the slide and selected. The user can click into it and type. (owner
  accepted; the fallback look is my call)
- **Duplicate** copies the selected elements, styling and all, slightly offset (about 16 slide
  px), and selects the copies. (owner accepted) The copy is taken from the **stored** HTML, so
  handles survive. A copy must look the same as its original. In flow layout that means keeping
  it where the same CSS still applies (for example as a positioned sibling inside the same
  parent) and fixing its size to the original's rendered size.
- **New and duplicated things push nothing aside.** They sit freely on the slide, like moved
  ones. (owner accepted)
- **Charts are not duplicated**: their scripts bind by canvas id. Duplicate is unavailable when a
  chart is selected. (my call)
- **Delete** removes the selected elements from the stored HTML. (owner accepted) **The gap
  stays**: nothing else moves, as with free placement and Google Slides. (owner) An element in
  flow leaves an invisible, hand-marked spacer with its footprint, so its neighbours keep their
  places. An element that takes no space in the flow (a hand-made one) leaves none. The builder
  designs the spacer within §8. It must render nothing, and it must not be selectable, and the AI
  must not read it as content.
- **Deleting a chart is allowed.** Its script stays in `Slide.scripts`: the save path carries HTML
  only, and the builder's guarded, per-canvas pattern makes a script whose canvas is gone do
  nothing. (my call) The builder confirms on a real two-chart slide that deleting one chart
  leaves the other drawing. If a stored slide's script is not guarded, deleting its chart is
  refused with a short message rather than risking the other charts. The builder may prune the
  orphaned `// Canvas: <id>` block if it extends the save contract to carry scripts, but this
  design does not require it.

### 6.9 Undo and redo
- ⌘Z / ⌘⇧Z on the stage (no text box open) undo and redo hand edits on the current slide: move,
  resize, nudge, fill, border, front/back, add, duplicate, delete, and committed text edits.
  (owner for ⌘Z owning hand edits; including committed text edits is my call)
- The history is per slide and runs back to when the user opened the deck. It clears for a slide
  when the AI changes that slide, and for every slide on a deck switch or reload. Going back past
  an AI turn is what versions are for. (my call, owner accepted)
- Each undo or redo is saved like any hand edit, through the same save chain.
- Inside an open text box, ⌘Z stays that box's own undo (PR #402), unchanged.

### 6.10 Versions (save points)
- **Hand edits on a slide never add an entry to the versions list.** That includes text edits,
  which today create "Edited text on slide N". (owner: versions are for generations)
- **They fold into the latest version instead**: that save point's snapshot is updated in place
  to the deck as it now stands, with its current verification results. So a version holds a
  generation plus the hand edits made on top of it, and rolling back the next generation lands on
  it with those hand edits intact. (owner heard this in the conversation and did not object; the
  details here are my call)
- The fold writes the **whole current deck**, so anything else changed since that version and
  never versioned on its own (speaker notes, which create no save point today) is folded in too.
  "The latest version is the deck as it stands, until the next generation." (my call)
- If the session has no save point yet, a hand edit creates the first one. (my call)
- This applies to every deck's text edits, Legacy included, because it is the shared save path
  and not the Legacy engine. (my call, following the owner's "versions are for generations")
- Slide-level hand operations (insert, delete, reorder, notes) are unchanged.

### 6.11 What a save writes
- As for text: the stage starts from the slide's **stored** HTML, applies the change, strips every
  editing annotation, and sends the whole slide through `api.updateSlide`. The frame's live DOM
  is never saved.
- A move or resize adds inline layout properties to the touched elements only. The prototype used
  the CSS `translate` property for the offset (it composes with an existing `transform`, such as
  the deck's `translateY(-50%)` gantt bars, and does not disturb `position:absolute` elements
  like the footer), plus `width`/`height` and footprint-compensating margins for resize. The
  builder chooses the final properties within §8.
- Fill and border add `background-color` / `border-color` (and, for a new border, width and
  style) on the selected elements.
- Every hand-set property is **marked as the user's** (goal 7, §7): the hand-made elements and
  the hand-set properties on deck elements can be told apart from the AI's in the stored HTML.
  The marker is saved, like `data-tellr-style`. The builder designs it (§10).
- The frame tells the stage *what* changed (which element, which validated values), never the
  HTML to store. The stage re-derives the saved HTML from the stored HTML, as `mergeUnitEdit`
  does. New elements are built by the stage from trusted templates, never from frame content.
- **Every hand save sends the deck version it was made against** (`expected_version`, which
  `api.updateSlide` already accepts; the stage holds `deck.version`). **Text saves start sending it
  too.** Today they send none, so a stage holding a stale copy of a slide (another tab, after an AI
  turn there) writes its whole-slide HTML over the newer slide. With the version sent, that save
  gets a 409 and takes the existing `rejected` path instead. Because each save refetches the deck,
  the next save in the chain carries the new version. (my call)
- Failure handling is exactly as for text saves: `rejected` → toast, refresh, drop the slide's
  record (and that slide's hand-edit undo history); `failed` → "Not saved" with Retry.

## 7. The AI and hand edits

The owner's rule: **untouchable, but the reviewers can still say what they think.**

- **The builder (edit mode)** keeps every hand-marked property and every hand-made element
  exactly as written, as it already does for inline styles. It may change one only when the
  user's request is about it: the user pointed at it, or the instruction plainly names it. An
  explicit request is the user's decision. (owner's rule; the "explicit request" reading is my
  call)
- **The build reviewer and the deck reviewer may report any finding about a hand edit**
  (`rogue_colour` on a hand fill, text spilling out of a box the user shrank, an overlap that
  hurts legibility). Such a finding is shown in the feedback drawer as usual, and is **never
  fixed automatically**. (owner) Today `objective=True` is what sends a finding to the fixer
  (`src/domain/finding.py`), and an objective finding puts its slide in the deck re-review's
  failing set, which earns it a revise instruction (`nodes.py`, `ai-slide-edits.md`). A finding
  about a hand edit must do neither: it goes to the drawer only. It never sends the slide to the
  fixer, and never marks it failing for re-review or a revise. The mechanism is the builder's
  (§10).
- **The fixer never changes a hand-marked property or a hand-made element.** Its rule against
  inline colour, background and border colour gets an exception for hand-marked ones. A finding
  that could only be fixed by changing a hand edit stays open in the drawer. (owner's rule)
- **Apply** on such a finding is the user asking for the change, so that turn may change the hand
  edit. **Dismiss** leaves it. (owner accepted)
- **Rebuilds still start over.** "Redo this slide completely" and deck-wide style or
  design-system switches rebuild from the plan, and hand edits do not survive them. (owner, from
  the Ask Tellr design)
- The architect still never sees slide HTML. MCP `edit_deck` runs through the same graph, so it
  honours the markers too, with no interface change.
- **Measured, not guessed.** The builder, build reviewer, fixer (and deck reviewer, if touched)
  prompt changes go through the offline eval harness in `evals/` (the `optimise-agent-prompt`
  skill: train/held-out split, spend cap). The cases must show: hand-marked properties and
  hand-made elements survive an unrelated edit mode build byte-for-byte (parsed-tree equality,
  as the Ask Tellr evals do), the fixer leaves them alone, and the reviewer still reports a real
  problem in one. The plan proposes the case count and spend cap for the owner to approve.
  **Any change to an eval judge, and any test pin that moves (schema digests in
  `agent_schema_registry.py`, `tests/fixtures/model_payload_keys.py`), goes to the owner:** the
  permission classifier refuses agent edits to them.

## 8. Constraints

- **Security.** Bridge messages are accepted only from the stage frame's own `contentWindow`, and
  their content is untrusted (the slide's scripts share the frame). Every value in a layout,
  colour or create message is validated by the stage: numbers within the slide's bounds, colours
  by `textStyle.ts`, element ids that the stage's copy of the frame actually holds. A forged
  message can at worst move or recolour elements on a slide the user can already edit.
- **Sandbox and rendering.** No new rendering path, no `allow-same-origin`, and
  `buildSlideDocument` adds the new bridge code only to the editable Agent stage. The read-only
  stage, thumbnails, presentation mode and exports render the stored HTML exactly as before.
- **Selection drawing is never saved and never changes layout**: outlines, handles, guides and
  the rectangle use `outline` or an overlay, never `border` or layout properties on slide
  elements. The frame-parity tests (`tests/unit/test_preview_box_model_parity.py`,
  `frontend/tests/e2e/slide-surface-fidelity.spec.ts`, `slide-host-frame.spec.ts`) stay green.
- **"Nothing else moves" is testable**: after a move or resize, every element outside the
  selection (and outside a resized element) has the same bounding box as before. Tests assert it
  on real generated slides, including the Lakebase flow slide from the prototype and the
  Meridian fixtures (`evals/fixtures/meridian/gold`).
- **Exports.** Recon: the PPTX and Google Slides exports render each slide in headless Chromium
  and write every item where the browser drew it (`getBoundingClientRect`, which includes CSS
  offsets). That must be verified, not assumed: export a slide with moved, resized, recoloured,
  added and duplicated elements to PPTX, Google Slides, PDF and HTML on a devloop instance, and
  compare with the stage. The huashu probe is known to mislead, so use a real export.
- **Focus and paging.** All of `slide-viewer.md`'s invariants hold except §6.6's deliberate
  change, which is documented there.
- **Concurrency.** Hand saves are refused while a turn runs (409 on the session lock) and send
  `expected_version` (§6.11; text saves do not today, and start to). A hand edit must never
  overwrite an AI edit committed after the stage last loaded the slide, and the AI's edit mode
  already reads the stored slide when its build runs, so it sees every committed hand edit.
- **Test fixtures.** The tests need slides with the structures recon found: a flow row of boxes
  with `→` characters and a stretching dashed arrow between them, a gantt-style bar under
  `transform: translateY(-50%)`, an absolutely positioned footer, a two-chart slide, and a
  design-system wrapper. The builder writes small synthetic fixtures with those structures,
  modelled on `agent-mode-prod.html`, rather than committing a deck exported from prod, and uses
  the Meridian gold slides as they are. No new generation is needed. (my call)
- **Tellr conventions.** Agent mode only for the tools; the Legacy engine untouched; per-worktree
  uv venv; deploy only to a `devloop` instance.

## 9. How we'll know it works

- **The owner's example on a real Agent deck**: draw a rectangle around a row of boxes (or
  ⌘-click them), drag them down, see "Saved", reload, and they are where they were left. Nothing
  else on the slide moved.
- Resize a box: its neighbours do not move, its text rewraps.
- Fill a box with an off-palette colour, then ask the AI in chat to reword a different element
  on that slide. The fill, the moved boxes and the resized box are all still there. The drawer
  may show a rogue-colour finding on the fill, and it is not fixed until the user presses Apply.
- Add a text box and a box, duplicate a card, delete something, Send to back: each saves,
  reloads correctly, and exports correctly.
- ⌘Z walks back through the hand edits; ⌘⇧Z redoes them. The versions list gains no entries from
  hand edits, and rolling back the next generation keeps them.
- PPTX, Google Slides, PDF and HTML exports place every moved, resized, recoloured and new
  element where the stage shows it.
- With nothing selected, arrows and wheel page as today. Every existing text-editing and Ask
  Tellr test passes unchanged, except tests that pin the behaviour §6.6 or §6.10 deliberately
  changes (each such change listed in the PR).
- A Legacy deck and a read-only viewer get none of the new tools.
- The eval cases in §7 pass.

## 10. Left to the builder

- The exact CSS properties for an offset and a resize (§6.11), and how a resize keeps the
  element's footprint across flex, grid, block and absolutely positioned contexts.
- The hand-edit marker: its form (an attribute listing hand-set properties, a marker per element,
  or another scheme), how it survives the sanitiser, the builder's edit mode and the save path,
  and how the AI prompts read it.
- How hand-made elements are positioned (relative to the slide root, giving the root a
  positioning context only if it has none, without changing its layout).
- Where the selection outlines, handles, guides and rectangle are drawn (inside the frame by the
  bridge, or over it at app scale like the format bar), within §8.
- The new bridge messages (their names, shapes and the strict parse), and how drag events in the
  frame become one save.
- How a burst of nudges, and a colour picker being dragged, coalesce into one save.
- What happens when a rectangle selects more than 20 elements.
- How a new element's body-text and card look is found for a given deck (deck-style catalogue,
  bound template, or the deck CSS), with the fallback in §6.8.
- How the versions fold (§6.10) is implemented, including verification results stored with a
  save point.
- Whether a layout-only hand save should still call `spec_sync.mark_dirty` (it changes no content).
- How a finding about a hand edit is kept from the fixer (a finding field, a check against the
  marker, or another way), noting that schema changes move pinned digests (§7).
- Test split between Vitest (pure merge, validation, marker and snapping functions; bridge
  message handling) and Playwright (the real gestures, paging and focus regressions, saves).

## 11. Open questions for the owner

None. Both the builder check's owner questions were answered (delete keeps the gap, §6.8; a
click into text does not arm nudging, §6.6).
