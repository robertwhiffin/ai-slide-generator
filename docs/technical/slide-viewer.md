# Slide Viewer

A flip-through viewer that shows one slide at a time, a vertical thumbnail ribbon for navigation and reordering, and a collapsible drawer surfacing per-slide AI feedback. It replaces the former scrolling slide list and checkbox-based selection model.

---

## Stack & Entry Points

- **Components:** `frontend/src/components/SlideViewer/` (see component table below)
- **Context:** `frontend/src/contexts/ViewerContext.tsx` — current-slide index, drawer open/height/tab
- **Types:** `frontend/src/types/finding.ts` — `SlideFinding`, `DrawerCallbacks`
- **Finding text:** `frontend/src/utils/findingText.ts` — plain-language drawer text, the Apply/Discuss chat text, and the parsers that fold the reviewer's details in chat. Its copy is derived server-side by `src/domain/finding_copy.py`.
- **Seen-state:** `frontend/src/components/SlideViewer/seenState.ts` — localStorage helpers
- **Slide rendering:** `frontend/src/services/slideDocument.ts` — shared `buildSlideDocument` (see Security Invariant below)
- **Export handlers:** `frontend/src/hooks/useDeckExport.ts` — extracted from `AppLayout`
- **Wired in:** `frontend/src/components/Layout/AppLayout.tsx`

---

## Architecture Snapshot

```
AppLayout
├── ChatPanel (32% width, collapsible)          ← chat history, slide generation
└── SlideViewer (flex-1)
    ├── ThumbnailRibbon (w-40, fixed left)       ← thumbnails, drag-reorder, unseen dots, insert gaps, New chips
    └── [stage column]
        ├── stage toolbar                        ← verify / new slide / delete (edit mode only)
        ├── SlideStage (flex-1)                  ← single slide iframe + prev/next arrows + in-place text editing (format bar, save chip)
        └── FeedbackDrawer (collapsible bottom)  ← tabbed shell: AI feedback, Notes
```

`SlideViewer` is the public surface. It wraps `ViewerProvider` around `ViewerBody`, which composes the above. An empty deck renders a placeholder instead of the full shell.

**Chat panel collapse:** `AppLayout` hides the chat panel by collapsing its width to `w-10` but does **not** unmount it, so conversation state is preserved. The collapse toggle is persisted to `localStorage` under key `tellr-panel-collapsed`.

**Presentation mode:** `SlideViewer` exposes a `SlideViewerHandle` ref. `AppLayout` holds this ref and triggers `openPresentationMode()` from the page header's Present button. The `PresentationMode` component is an overlay rendered by `ViewerBody` — it is not part of the viewer's layout column. See [Presentation Mode](presentation-mode.md) for full details.

---

## Key Concepts

### Scroll Semantics — INVARIANT

**These three rules must not be broken by future edits:**

1. Wheel over the **stage** pages exactly one slide per gesture (`WHEEL_THRESHOLD = 2`, and a cooldown of 350 ms, `WHEEL_COOLDOWN_MS`). The cooldown is what stops a trackpad flick from skipping slides; the threshold only rejects sub-pixel noise, and a larger one would ignore mouse wheels.
2. Wheel over the **thumbnail ribbon** scrolls the thumbnail list only and does **not** change the current slide. `ThumbnailRibbon` intentionally has no `onWheel` handler; adding one that calls `setCurrentIndex` would break this invariant.
3. The current slide is **always revealed** in the ribbon — when the current index changes, the corresponding thumbnail scrolls into view via `scrollIntoView({ block: 'nearest' })`.

The constants (`WHEEL_THRESHOLD`, `WHEEL_COOLDOWN_MS`) and `createWheelPager` live in `frontend/src/services/wheelPaging.ts`; `SlideStage` imports the constants.

**html-it decks follow rules 1 to 3**, with the same threshold and cooldown. See [html-it decks](#html-it-decks).

### Keyboard Model and Focus Guard

Keyboard navigation is driven by a `window`-level `keydown` listener in `SlideViewer`:

| Key | Action |
|-----|--------|
| `ArrowRight` / `ArrowDown` / `PageDown` | Next slide |
| `ArrowLeft` / `ArrowUp` / `PageUp` | Previous slide |
| `Home` | First slide |
| `End` | Last slide |
| `Escape` | Return focus to the stage (from drawer or any other widget) |
| Arrow keys, with an armed layout selection | Nudge the selection 1 slide px (10 with Shift) instead of paging |
| `Delete` / `Backspace` | Delete the armed selection (layout mode, no box or input open) |
| `⌘D` / `Ctrl+D` | Duplicate the armed selection |
| `⌘Z`, `⌘⇧Z` (`Ctrl+Z`, `Ctrl+⇧Z`, `Ctrl+Y`) | Undo and redo hand edits on the current slide (layout mode, no box or Ask input open) |

**Focus guard — WHY it tests `document.activeElement`:** The guard calls `isTypingTarget(document.activeElement)` before paging. It does **not** rely on `stopPropagation`.

The reason matters: the stage has editable regions (see [In-place text editing](#in-place-text-editing)). If the guard used propagation-stopping, events inside an editable element would stop propagating before reaching the window listener, which would silently break paging the moment an element captured keydown for its own editing. The `document.activeElement` check covers any such element without any change to the guard. (The text boxes themselves live inside the slide frame, so their keys never reach the window at all; the edit bridge forwards keys only while no box is open.)

**Hand layout changes this model in one place: arrows.** With an armed layout selection (see [Hand layout](#hand-layout)), an arrow key nudges the selection and does not page. That is the only change to paging, and it lasts until Escape clears the set or something disarms it; with nothing selected, or after a text click (which does not arm), arrows page exactly as before. Wheel paging is unchanged. The rules, in the order the stage applies them to a key (a key the bridge forwards as `edit-key`, or one that reaches the stage root as a keydown):
- The stage root's `onKeyDown` returns at once for a typing target (`isTypingTarget`, now in `SlideViewer/typingTarget.ts` so the stage and the viewer share it). Keys typed in the Ask Tellr input or in a colour picker's fields never nudge, delete, undo or page.
- Order for a forwarded key: Escape, then undo/redo/delete/duplicate, then nudge, then page. Delete, Backspace and ⌘/Ctrl+D act only on an armed, non-empty set with no box and no Ask input open; undo and redo need no arming. The stage root `preventDefault`s a key only when it acts on it.
- **The window listener returns first on `e.defaultPrevented`.** A nudge, delete or undo the stage handled therefore never also pages. A refused nudge (clamped to zero, or an unparseable stored `translate`) is still `preventDefault`ed, so it does not page either.
- **Escape.** With no box and no input open it clears the set (and with it the arming), whether it arrives as `edit-key` or as a keydown on the stage root. While a colour picker is open, a document capture listener takes Escape (`preventDefault` and `stopPropagation`) and closes only the picker; if focus was inside its panel it goes back to the picker's trigger button, so a pick, Escape, then arrows nudges. An Escape whose target is a selection-bar button, with no picker open, moves focus to the stage root and clears the set. Escape on any other control (the Ask Tellr button, Previous or Next) keeps the rule that it acts only when `e.target === e.currentTarget`.
- The picker panel stops the propagation of every keydown, so nothing typed in it reaches the stage or the viewer.

### In-place text editing

Text on the stage is edited where it sits: click a box, type, click away. The code is in `frontend/src/components/SlideViewer/SlideStage.tsx` (the stage), `FormatBar.tsx` (the floating bar), `frontend/src/services/inlineEdit.ts` (the editing model and sanitiser), `frontend/src/services/editBridgeProtocol.ts` (the message types) and the edit bridge, `EDIT_BRIDGE_SCRIPT`, in `frontend/src/services/slideDocument.ts`.

**Why the bridge runs inside the frame.** The other option was to render the slide into a shadow root on the parent page while editing. That is a second rendering path with its own CSS and script isolation problems, and every surface must go through `buildSlideDocument`. `buildSlideDocument` adds the bridge only when the stage is editable, so the read-only stage, the thumbnail ribbon, presentation mode and exports render as before.

**The editable gate.** `SlideViewer` makes the stage editable only when the viewer is not read-only, the deck has an `onSlideChange` handler, there is a session, and no turn is running (`insertDisabled`, which AppLayout sets from `isGenerating`). The stage also needs `onCommitText`. Without both it renders the read-only document, so editing is off for people who can only view the deck and while the AI is working. If editing is switched off with a box open, the stage keeps that box's document for up to one second so the box can save first, then closes it. The save still goes through, and the server decides whether to accept it.

**Pointer and focus.** The stage's iframe always has `sandbox="allow-scripts"` and `tabIndex={-1}`. Its `pointer-events` is `auto` only while the stage is editable and `none` otherwise, so a read-only slide takes no clicks or wheel and they reach the stage container. `sandbox` does not stop a frame taking focus; `tabIndex={-1}` and the pointer rule do. Keydown and wheel inside the frame never reach the viewer's `window` listener, which is why the bridge forwards them while no box is open (see Boxes and keys). A read-only slide therefore still cannot be selected, its chart tooltips do not show, and its links do not work. Links in an editable slide never navigate the frame.

**The message protocol.** The bridge and the stage talk only through the `tellr:edit-*` messages typed in `editBridgeProtocol.ts`. The bridge posts `edit-ready`, `edit-start`, `edit-commit`, `edit-cancel`, `edit-end`, `edit-held`, `edit-dismiss`, `edit-selection`, `edit-key`, `edit-wheel` and `edit-point`. The stage posts `edit-format`, `edit-style`, `edit-hold`, `edit-resume`, `edit-exit` and `edit-pointed` back. The stage reads every message through `parseBridgeMessage`, which rejects anything that is not exactly one of the bridge messages (fourteen, the layout ones included: see [Hand layout](#hand-layout)). The presentation-mode `tellr:slide-key` message is not part of this protocol.

**Font size and colour.** The format bar's size menu and colour picker (`TextStyleMenus.tsx`, `ColorPicker.tsx`) send `edit-style` with `color` or `font-size` and a canonical value, or `null` to clear it. The bridge does this as DOM work, not with `execCommand`: it splits the text nodes at the selection's ends and treats each selected run of text on its own. It only ever changes an *editor span*: a `<span>` the editor made. Editor spans carry an empty `data-tellr-style` marker (`STYLE_MARKER_ATTR`, saved with the slide) beside a `style` of editor properties. A deck span never carries the marker, so the bridge never changes it, even one whose only attribute is a `style`, which is the commonest deck shape. Because the marker is saved, a colour set in an earlier session can still be cleared.

If an editor span holds exactly the run, with only plain `b`/`strong`/`i`/`em`/`u` marks between, the bridge sets the property on it, so re-colouring replaces a colour instead of nesting another. Otherwise it wraps the run in a new editor span inside whatever the deck wrote. A class or a deck style then keeps all its other declarations, and the new value wins over it.

Clearing removes the property from editor spans around the selected runs only. It splits a span that reaches beyond them (`Range.extractContents`), keeping any icon or image beside the words. The whitespace between bullets is never wrapped.

Styling the deck wrote is never touched. Two earlier versions lost it on save: one used `execCommand('fontName')`, the next treated any style-only span as the editor's.

The sanitiser keeps the marker only when it is empty and sits beside nothing but the `style`. `edit-selection` reports the computed colour and px size where the selection starts, which the bar shows.

**Undo in a box.** The bridge keeps its own history of the box's `innerHTML`: one step per format or style command, per paste, and per burst of typing. It handles Mod+Z, Mod+Shift+Z, Ctrl+Y and the browser's `historyUndo`/`historyRedo` itself. The browser's own undo stack doesn't know about the DOM work above, and replaying it over that work corrupts the text. `textStyle.ts` decides what a value may be: literal hex or `rgb()`/`rgba()` colours only, written back as lower-case hex, and px sizes from 6 to 200. The sanitiser keeps a `<span>` whose only attribute is a `style` made solely of mark resets, colour and size, each valid and named once; anything else unwraps it. The picker's swatches are the deck's own colours (`deckSwatches`: its CSS and the slide's HTML, most used first, plus black and white).

**The hold.** The size and colour menus have text fields, and focusing one takes focus from the frame, which would close the box. So opening a menu sends `edit-hold` with a sequence number. While held, the bridge:
- ignores focusout;
- remembers the selection, keeping it current while the frame has focus;
- answers `edit-held` with the same number.

The menus' text fields stay disabled until the answer to the hold in force arrives. A focus loss the bridge sees before the hold would close the box, and a programmatic focus straight after the click does exactly that. A late answer to a menu already closed doesn't count, because the stage bumps the number whenever a hold starts or ends.

A style command works on the remembered selection without taking focus, so after Enter in the hex field, focus stays in that field. A format command (Bold and the rest) needs `execCommand`, so it restores focus to the box first.

How the hold ends:
- **The menu closes**, for any reason: the stage sends `edit-resume`, which gives the box its focus and selection back.
- **A press outside the format bar and its menus**: the stage sends `edit-exit` first, which closes the box with a commit. The click that follows that press is swallowed (a capture-phase listener on `window`). Next, a thumbnail or a toolbar action would otherwise replace the slide's frame before the box committed, and a held box ignores the blur that would normally make it commit. The user's next click acts as usual.
- **Escape in the frame**: the bridge posts `edit-dismiss` instead of reverting the box, and the stage closes its menu.
- **Editing is switched off**: the stage sends `edit-exit` too, because a held box ignores the blur that would otherwise make it commit.

While a menu holds a box, the viewer doesn't page on arrow, Page, Home or End keys (`onHoldChange`). Focus is on the page then, and paging would unmount the box's frame before it commits. Navigation keys pressed inside a menu also stop at the menu. The menus are positioned by hand in a portal rather than with Radix Popover, whose positioning never settles under jsdom and hangs the unit tests.

**Source checks.** The stage acts on bridge messages only when they come from its own frame's `contentWindow`. `edit-commit`, `edit-cancel` and `edit-end` must also come from the window the open box was opened in, and must name that box. The bridge obeys `edit-format` only from `window.parent`, and only while a box is open. The slide's own scripts share the frame and can post too, so commit content is untrusted: `edit-commit` carries the box's raw `innerHTML`, and `mergeUnitEdit` sanitises it before it is merged into the slide.

**Boxes and keys.** Each text block or list is a unit. Clicking one opens it as a box, and only one box is open at a time. Clicking another box commits the first and opens the second. Clicking outside every box commits and closes the open one, and so does moving focus out of the frame. Tab commits. Escape restores the box to how it was when it opened and sends no commit. ⌘/Ctrl+B, I and U toggle bold, italic and underline. Enter adds a line break, or a new bullet in a list. While a box is open nothing is forwarded, so typing never pages. With no box open, the bridge forwards every key (`edit-key`) and wheel (`edit-wheel`), and the stage pages from them with the viewer's key map and the same wheel threshold and cooldown as its own wheel.

**Focus after a box.** After Tab, focus stays in the frame, so the next key is forwarded. After Escape, the stage moves focus to its root (`data-testid="slide-stage"`, `tabIndex={-1}`) if the frame still held it, so the viewer's key handler pages at once. Losing editability with a box open, or with the frame focused, does the same. A click into another box or out of the slide leaves focus where the user put it.

**Format bar.** Selecting text inside an open box shows a floating bar above the selection: Bold, Italic, Underline and, in a list, Add bullet. The bar's mousedown is cancelled, so a click keeps focus and the box in the frame. After each command the bridge reports the marks at the selection, which set the buttons' pressed state.

**Saving.** When a box closes with a change, the stage sends the whole slide's HTML to `onCommitText`: the slide as stored, with every box edited on it so far, saved or not. The viewer's `handleCommitText` runs saves one at a time, in commit order, because the server's session lock does not wait and a second save in flight would get a 409. Each save finds the slide by its id in the latest deck, PATCHes it, and refetches the deck. The server folds each save into the latest save point, creating the first one ("Hand edits on slide N") only when the deck has none (see [Save Points / Versioning](save-points-versioning.md)). The result decides what the save chip in the top right of the stage shows:
- `saved`: "Saving…" while the save is in flight, then "Saved" for 1.5 seconds.
- `rejected` (the server answered 409, 423, 403 or another 4xx that sending the same HTML again cannot change, or the slide was removed): the viewer shows a toast and refreshes the deck. The refresh changes the deck only if no later deck edit, session switch or unmount has superseded the save (`deckEditCounterRef`, as for a saved edit). The stage drops that slide's record, closes any box still open on it, and rebuilds the frame from the refreshed deck. A save of the same slide that was already queued behind the refused one was built from the same stale copy, so it is not sent: `saveText` answers it `rejected` with no second toast (`refusalsRef` counts each slide's refusals, per session; `handleCommitText` takes the count when it queues a save). Saves queued after the refusal are built from the refreshed slide and carry the refetched version, and a refusal of one slide drops nothing of another.
- `failed` (a network error, a 5xx, or 401, 408 or 429, which a later try can pass): the chip shows "Not saved" with a Retry button. Retry sends each slide's failed edits again. When the failed save's record has been rebuilt since, Retry writes each failed box edit into the slide's latest HTML, but only into a box that still holds what it held before the edit (or already holds the edit). An edit whose box an AI turn has reworked or removed is written nowhere, and the viewer shows "Your edit to slide N couldn't be reapplied because the slide changed." A failed hand save (see [Hand layout](#hand-layout)) gets the same message once its record is gone, rebuilt or dropped by a refusal, because its moves, fills and structural changes lived only in that record; Retry still rebases any box edits it carried, with one message for both.
- A save still queued when the user switches decks is not sent, and the viewer says so ("Your edit to slide N wasn't saved because you left the deck.").

**Images in a saved slide.** The deck the viewer edits comes from `GET /slides`, which resolves each `{{image:ID}}` and `{{ds-asset:ID}}` handle to a base64 data URI, so the stage's copy of a slide, and every step of its undo history, holds data URIs. Before storing a save, `ChatService.update_slide` turns each data URI back into the handle a candidate resolves to, exactly as the GET resolves it (images for the requesting user, ds-assets for the session's active design system), so the stored slide, the agent's context and the save points keep the handles. The candidates are the handles the stored slide holds, plus the handles its earlier saves dropped: a save that drops a slide's last reference to a handle (a hand delete of an image, of a card holding one, or of a logo) leaves that handle in the slide's **handle memory** (`src/utils/handle_memory.py`), so an undo or redo that sends its data URI back stores the handle again, never the base64. A data URI no candidate produced (a pasted image) is stored as it is.
- The memory is one trailing comment in the stored html, `<!--tellr-dropped-handles image:<token> ds-asset:<id> -->`, with no handle syntax, so no substitution resolves it. It travels with the slide (rows, the deck cache, save points, a restore) and `compute_slide_hash` ignores it.
- Only `update_slide` writes it, from the stored slide's own handles. It and `insert_slide` drop any memory comment in the html a client sends before storing it, so a client cannot name candidates. It keeps the 50 most recently dropped handles and forgets one the slide holds again.
- It never reaches a reader: the session and slides GETs, `ChatService`'s responses (and so every export), the version preview and restore responses, MCP `get_deck`, `slide_ready`, `/chat/poll` and the PATCH answer all drop it from their outgoing copy (`tests/unit/test_handle_memory_boundaries.py`), so the stage is served exactly the html it sent and keeps its record and undo history.

**What the sanitiser keeps.** `mergeUnitEdit` keeps an element only when it matches one already in the unit (same tag and attributes), a bare `b`, `strong`, `i`, `em`, `u` or `br`, a new `li` in a list, or a `span` whose only attribute is a `style` made solely of mark resets (`font-weight: normal` or `400`, `font-style: normal`, `text-decoration[-line]: none`). Chrome writes that span when the user un-bolds a word in a heading the deck's CSS makes bold; it is stored in one canonical form. Everything else is unwrapped, and scripts, frames, media and form controls are dropped with their content.

**Idle lock.** Typing, keys and wheel inside the frame never reach the window listeners AppLayout uses to tell an idle user. The stage reports every message it accepts from its frame through `onActivity`, which the viewer passes up as `onStageActivity`, so editing inside the slide keeps a shared deck's editing lock.

**Own saves keep the frame.** After the stage's own save, the refreshed deck carries the HTML the stage sent. The stage keeps the frame, so the next box opens without a reload, when that `slide.html` is the HTML it sent (or one it already holds for the slide) and the css, scripts and external scripts are unchanged. Otherwise the frame reloads from the refreshed deck.

**Records and paging.** The stage keeps one edit record per slide for its lifetime, so edits survive paging away and back. A record is dropped when its slide leaves the deck or a save is rejected. The viewer keys the stage on the deck key, so a session switch starts with no records and no pending Retry.

**Optimize layout and Generate image.** Both wait for an open box to close (at most one second) and for the save chain to finish, so the request sees the text the user has just typed. With nothing pending they act at once.

### Pointing and Ask Tellr

On an editable stage the user can point at parts of the slide and ask Tellr about them. The stage, the edit bridge and the chat share the work. This section covers the stage and the bridge; what the server does with a pointer is in [AI slide edits](ai-slide-edits.md).

**What can be pointed at.** `services/pointing.ts` decides. `annotatePointables` puts `data-tellr-point="<id>"` on every pointable element of the slide, with ids counted in document order over pointables only. An element is pointable unless it is a direct child of `<body>` or has class `slide`, its tag is inline (the `INLINE` set in `inlineEdit.ts`) or one of `script`, `style`, `template`, `noscript` and `br`, or it sits inside an `<svg>` (the `<svg>` itself is pointable). It runs on a slide `annotateEditableUnits` has already annotated, in that order. `describePoint(annotated, id)` gives `{ path, tag, label, text, name }`, where `path` is the dot-joined 0-based element-child indices from `<body>` (`"0.1.3"`), `label` is one of `Title`, `Text`, `List`, `Table`, `Chart`, `Image`, `Shape` and `Box`, `text` is the rendered text, with a space between blocks, whitespace collapsed and cut at 80 characters, and `name` is the words of the block holding the element's first words (a card's heading, a list's first item, a paragraph itself), cut at the last space within 32 characters, and empty for a chart, image or shape. `pointIdAt(annotated, path, tag)` finds the id of the element at a path; `chipLabel`, `chipTooltip` and `askPlaceholder` write the chip, its hover text and the input's placeholder. None of these attributes is ever saved: `stripEditAnnotations` removes them.

**Only with `onAsk`.** The stage points at nothing unless it is given `onAsk`. Without it its documents are byte-identical to the text-editing stage's, and it ignores `tellr:edit-point` completely. `SlideViewer` passes `onAsk` only to an editable stage, and `AppLayout` passes `onAskTellr` only when the viewer is not read-only and the deck is not a Legacy deck. A record built under one setting is stale under the other, so turning `onAsk` on or off rebuilds every record and clears every pointed set.

**The messages.** Two messages carry pointing, on top of the protocol in [In-place text editing](#in-place-text-editing).
- `tellr:edit-point` (bridge to stage) is posted on every mousedown in an editable frame, before anything else: `{ pointId, rect, additive }`. `pointId` is the innermost pointable element under the click, or `null` for a click on the slide background. `rect` is that element's `getBoundingClientRect()` in slide px. `additive` is true when ⌘ or Ctrl was held, and such a mousedown opens no box. It carries no mouse button, so a right-click counts as a point too.
- `tellr:edit-pointed` (stage to bridge) is `{ ids }`: outline exactly these elements, with or without a box open. The bridge sets `data-tellr-pointed-on` on them and keeps that attribute out of every commit. It obeys the message only from `window.parent`.

**The pointed set.** The stage keeps one ordered set per slide (keyed by `slide_id`), holding each element's frame id, rect and description. A plain click sets the set to that element alone, and a click on text also opens its box as before. A ⌘/Ctrl-click toggles the element in or out. A click on the slide background clears the set. The set holds at most 20 elements, the most the server accepts, and an additive point past that is ignored. Every accepted point counts as activity for the idle lock. The stage posts `edit-pointed` after every change. A slide's set is kept while the user pages away and back, and dropped when the slide leaves the deck.

**The gates.** The stage accepts `edit-point` only from its own frame's `contentWindow`, only while it is editable, and only for an id its own copy of the frame's HTML holds. The slide's own scripts share the frame and can post anything, so a forged source or an unknown id is ignored without a trace. That copy is not the edit record's HTML: a commit strips the point ids of a committed box's descendants from the record, but the frame is not reloaded and keeps them. So the stage keeps, per record, a copy of what the frame on screen holds (the point-annotated HTML it was mounted with, plus the raw HTML of each of its own commits), and validates and describes points against that. After a commit the set is described again from it, and an element whose id is gone drops out.

**A rebuilt frame.** When the frame reloads (an AI turn reworked the slide, or the user paged back), its point ids are new. On the next `tellr:edit-ready` from the frame on screen the stage looks each pointed element up again by `(path, tag)`, drops those that no longer exist, describes the rest from the new frame and re-sends `edit-pointed`. A cached record coming back on screen is point-annotated again, since commits stripped some ids from it.

**The button and the input.** `AskTellr.tsx` is presentational. The stage renders it only when it is editable, has `onAsk`, shows its record (not the one kept during the switch-off grace) and the on-screen slide's set is not empty. It is a child of the stage root, at app scale, placed like the format bar but below the last-pointed element's rect, and above it when there is no room. The button reads `✦ Ask Tellr`. Pressing it shows, in its place, a chip (`Slide 4 · “Drukhari”`, the label for a nameless element, or `Slide 4 · 2 items`, with every element in its hover text), a real `<input>` and a `Send` button. The placeholder is `Ask Tellr about “Drukhari”…` for one element (`Ask Tellr about this chart…` when it has no name) and `Ask Tellr about these 3 items…` for several. The chip and placeholder follow the set while the input is open.
- Enter (not while composing an IME character) or Send, with non-blank text, calls `onAsk(trimmedMessage, elements)`. Each element is exactly `{ path, tag, label, text }`, in the order they were pointed at. The input then closes and the set clears.
- The input is a real input, so `isTypingTarget` stops the viewer paging from keys typed in it.
- Moving focus anywhere outside the control closes the input and drops the draft. The set stays. Focus moving to its own Send button is not a click away.

**Escape.** In the input, Escape closes it, drops the draft and gives the stage root focus; the set stays. In an open text box, Escape cancels the box as before and focus goes to the stage root. With no box and no input open, Escape clears the set, whether it arrives as `tellr:edit-key` from the frame or as a keydown on the stage root itself. So a box needs one Escape, and a second clears the set.

**The send.** `onAsk` reaches `SlideViewer`'s `onAskTellr`, then `AppLayout`, which calls the chat panel's `sendMessage(message, undefined, { stageElements })`. That is an ordinary chat turn. For an Agent deck the request also carries `stage_elements`, next to `stage_slide`. The user's bubble shows the same chip, `Slide 4 · “Drukhari”` or `Slide 4 · 2 items`, built from the elements' names and labels at send. `/chat/poll` does not carry it, so the live row is built in the browser, and a reload reads it from the stored message's `metadata.pointed`.

### Hand layout

On an Agent deck the stage also lets the user move, resize, recolour, add, duplicate and delete boxes by hand. This is **layout mode**, built on the pointing machinery above. The code is in `SlideStage.tsx` (the stage), `SelectionBar.tsx` (the icon bar), `frontend/src/services/layoutBridge.ts` (`LAYOUT_BRIDGE_CHUNK`, the in-frame half, spliced into `EDIT_BRIDGE_SCRIPT`), `handLayout.ts` (the pure model that writes the stored HTML), `stageLayout.ts` (placement and nudge maths) and `typingTarget.ts`. What the server does with a hand edit is in [AI slide edits](ai-slide-edits.md#hand-edits); how a hand save is versioned is in [Save Points / Versioning](save-points-versioning.md).

**The gate.** Layout mode is on when the stage is editable (the text-editing gate above), has `onAsk` (pointing), and `layoutTools` is true. `AppLayout` passes `layoutTools` as `!(isReadOnly || isLegacyDeck || isGraphVersionOlder)`, the same rule as `onAskTellr`, so the tools show exactly when Ask Tellr does. With layout mode off the stage posts no `tellr:edit-layout`, its `tellr:edit-pointed` is exactly `{ type, ids }`, and the documents are byte-identical to the text-editing stage's. A Legacy deck, a read-only session and an older Graph Version therefore get text editing (or nothing) as before, with no Add buttons, no bar and no drag. If layout mode turns off mid-gesture (a turn starts), the bridge restores every moved element's style exactly and posts nothing.

**What is saved.** The frame never sends HTML. It tells the stage which elements changed and the canonical values it computed; the stage re-derives the slide from its own copy of the slide with `handLayout.ts`, strips every annotation, and sends the whole slide through the same versioned save chain as a text save (it carries the `expected_version` of the deck it was made against, so a hand save made against a deck that has moved gets a 409 and the usual "busy or had changed" copy, and a save of that slide queued behind the refusal is dropped). The stage's copy is the slide as `GET /slides` served it, with every image and design-system handle resolved to a data URI, not the stored form: `update_slide` turns those back into handles, including the handles an earlier save of the slide dropped (see [Images in a saved slide](#in-place-text-editing)). The properties a hand edit may write are `HAND_PROPERTIES` in `handLayout.ts`, in this order: `translate`, `width`, `height`, `margin-right`, `margin-bottom`, `flex`, `max-width`, `background-color`, `border-color`, `border-width`, `border-style`, `position`, `left`, `top`, `z-index`, `isolation`. `validateHandStyles` is the only gate on values: px values are whole numbers with the unit, colours are literal hex or `transparent`, and a `translate` lies within `TRANSLATE_LIMIT` (±1280 by ±720 slide px), the range a translate may take. Keeping things on the slide is done before that: the bridge clamps a drag so the selection's bounding box stays inside the 1280×720 frame, and the stage clamps a nudge with `nudgeStep` (`stageLayout.ts`) from the set's measured rects. `box-sizing`, and a spacer's `visibility` and `margin`, are written into the inline style but are never listed in `data-tellr-hand`.

Styles are written as **text**, never through the CSSOM (jsdom and Chrome reserialise `style` differently). `setHandStyles` splits the `style` attribute on `;` outside parentheses and quotes, removes every declaration of the properties in the call, appends the new ones in `HAND_PROPERTIES` order, and leaves every other declaration byte-for-byte. Two markers, both saved with the slide, record what the user did:
- `data-tellr-hand="translate width …"` on a deck element lists the hand-set properties in its inline style. A deck's own declaration of a property is never listed.
- `data-tellr-hand-made="text|box|copy|spacer"` marks an element the user's actions created.

`inlineEdit.ts` keeps both markers on an element a text edit keeps by signature, so a moved list item survives a text edit of its list, and never puts a marker on an element that had none.

**The messages.** Layout adds three bridge messages and four stage messages to the protocol, taking the bridge's side to fourteen (`parseBridgeMessage` still returns null for anything else; extra top-level keys are dropped, and a `styles` key outside `HAND_PROPERTIES`, a value over 64 characters, a non-finite number or an item count out of bounds rejects the message).
- `tellr:edit-layout-change` (bridge to stage): `{ kind: 'move' | 'resize', items }`, 1 to 20 items of `{ pointId, rect, styles }`, document order, outermost elements only. A move carries `styles: { translate: 'Xpx Ypx' }`; a resize carries `width`, `height`, `margin-right`, `margin-bottom`, `flex: 'none'` and `max-width: 'none'`, plus `translate` when the handle moved it. A drag brought back to its start posts nothing.
- `tellr:edit-marquee` (bridge to stage): `{ ids, additive }`, at most 200 ids, the outermost pointables wholly inside the rectangle. `additive` is ⌘, Ctrl or Shift. The stage applies the 20 cap.
- `tellr:edit-measured` (bridge to stage): `{ seq, items, root }`, the answer to `edit-measure`, at most 20 items.
- `tellr:edit-layout` (stage to bridge): `{ enabled, scale }`. It is sent on every `edit-ready` from the frame on screen and on a scale change; `{ enabled: false }` is sent once when layout mode turns off. The drag threshold is 4 screen px and the grab band 6 screen px, both divided by the scale.
- `tellr:edit-measure` (stage to bridge): `{ seq, ids }`, answered synchronously; one request is outstanding at a time. Duplicate, delete, front/back and the border picker use it to read sizes, offsets (`Measured`) and the slide root's padding box (`RootMeasured`).
- `tellr:edit-apply` (stage to bridge): `{ items: [{ pointId, style, hand? }], root?: { style, hand? } }`, setting each element's `style` attribute to exactly that text (`''` removes it) and `data-tellr-hand` (`''` removes it). `root` reaches the slide root, which has no point id (Send to back's `isolation`). It never touches `data-tellr-hand-made`, and it is ignored when any part is malformed or layout mode is off.
- `tellr:edit-open` (stage to bridge): `{ pointId }`, opens that element's unit with its contents selected (Add text box).
- `tellr:edit-pointed` gains `handles?: boolean`: in layout mode the stage always sends whether the slide is armed, and the bridge shows resize handles only for exactly one pointed element, with no box open, that has a box and takes a size.

**Frame sync.** After every `edit-layout-change` the stage answers with `edit-apply` for each item: the stored `styleAttrOf` text and stored `data-tellr-hand`, or the pre-gesture ones when it refuses the change. Otherwise the frame keeps the CSSOM's reserialised style, and `mergeUnitEdit` (which keeps an element only when the frame's copy carries exactly the stored attributes) would rebuild a moved list item bare on the next text edit. An `edit-apply` with `style: ''` always leaves no `style` attribute.

**Gestures in the frame.** The bridge draws an overlay, `div[data-tellr-overlay]`, as the last child of `<body>` while layout mode is on, with every declaration inline and `!important` (the host frame contract gives each child of `<body>` `position: absolute !important`, and deck CSS may style any `div`). It holds four `[data-tellr-band]` grab strips around an open box, the `[data-tellr-marquee]` rectangle, the resize handles and the snap guides. None of these attributes is ever saved.
- **Move.** Press and drag moves exactly what is under the pointer, or the whole selection when the pressed element is in it. The move is the individual `translate` property, so it composes with a deck `transform` and does not disturb `position: absolute` elements. The selection's bounding box is clamped to the 1280×720 frame. A press that moves less than the threshold is a click, and opens a text box on release, not on press. An open box can be moved by dragging its outline's grab band.
- **Select.** ⌘-click, Ctrl-click and Shift-click add or remove an element and open no box (Shift is additive in layout mode only, and inside the open box it extends the text selection). Dragging on empty background draws the rectangle; a plain click there clears the selection. The set holds at most 20; over that the set stays as it is and the stage shows `stage-hint`, "Select at most 20 things at once.", for three seconds.
- **Resize.** With exactly one element selected, eight handles. Dragging a handle sets the element's own `width` and `height`; its neighbours do not move, because the footprint margins (`margin-right`, `margin-bottom`) keep its place in the flow. A corner keeps the proportions of an `img`, `svg`, `canvas` or a box holding only a canvas. There is a minimum size (24 by 16 slide px, or the element's own size if smaller) and the slide clamp. Both dimensions are always pinned (an undragged dimension whose start size rounds outside the valid range, such as a 0 px rule line's height, is not posted).
- **Snap.** Within about 6 slide px, edges and centres snap to the slide's edges, centre lines, content margins and the other elements. Holding Alt turns snapping off. A press on a handle posts a plain `edit-point` first, and a release without a drag posts nothing more.
- **Ctrl-click.** A Ctrl-held `contextmenu` is default-prevented in the frame, so Ctrl-click on a Mac opens no browser menu; a plain right-click inside open text still does.
- **Focus.** A press outside a box is default-prevented and does not focus the frame. In layout mode a click on text focuses its unit and puts the caret at the press. With no box open, Delete, Backspace and ⌘/Ctrl+D are default-prevented in the frame and also forwarded as `edit-key`; keys after a drag may reach the parent document instead, so the stage handles both paths.

**Arming.** `armedRef` (per slide) decides whether arrows nudge. A layout selection arms it: an accepted drag or resize, a rectangle or an additive click that leaves the set non-empty, or a plain click on something that is not text. A plain click that opens a text box does not arm (`edit-start` disarms), so after typing and Escape the arrows page as before even though the text is still pointed at for Ask Tellr. An empty set disarms. With no box open, an accepted layout change, a marquee, a null or additive point, or a point on a non-text element moves focus to the stage root (unless focus is already in the stage), so keys reach the stage. A plain click shows the resize handles for the length of the click, because it arms before `edit-start` disarms.

**Nudging.** An armed arrow key moves the set 1 slide px (10 with Shift) and is `preventDefault`ed. A burst of nudges is one save 600 ms after the last (`applyHand(…, 'coalesce')`). A nudge that would leave the frame, or whose stored `translate` cannot be parsed, is refused and swallows the arrow (it does not page). A `translate` the deck wrote itself is replaced by the first nudge.

**History.** ⌘Z, ⌘⇧Z (Ctrl+Z, Ctrl+⇧Z and Ctrl+Y, never with Alt) undo and redo hand edits on the current slide: move, resize, nudge, fill, border, front/back, add, duplicate, delete, and committed text edits. They need layout mode, the live record, no open box and no Ask input; no arming. The history is per slide (`handHistoryRef`: stripped slide HTML, undo and redo stacks and a base). A step is pushed only when its HTML differs from the base, and only for a hand save or a text box committed in layout mode; a burst of colour picks or nudges is one save, so it is one step. Undo and redo flush pending saves first (`flushHandSaves`), compare the slide the stage holds now (not `record.storedHtml`, which lags an in-flight save) with the entry's `after`, rebuild the frame from the entry (`rebuildSlide`, which retires the old frame window so its late messages are ignored) and save through the same chain; they push nothing themselves. The set and its arming survive an undo or redo, and the first `edit-ready` after one re-measures the remapped set so the Ask button, the bar and the nudge clamp follow the restored slide. The history clears when a record built from the deck is committed (any rebuild, including an AI turn), when a save of the slide is rejected, and when the slide leaves the deck. Inside an open text box, ⌘Z stays that box's own undo. `rebuildSlide` keeps only the box edits (`unitEdits`) the restored html still carries, so a later Retry can only resend what the slide holds and an undone text edit never comes back through it; a whole-slide save from the same record (a hand save, an undo or a redo) that succeeds settles an earlier failed text save from that record, since it carried the whole slide.

**Add, duplicate, delete, front and back.** `SlideStage` is a `forwardRef` exposing `SlideStageHandle`: `add('text' | 'box')`, `duplicateSelection()`, `deleteSelection()` and `stackSelection('front' | 'back')`. Each does nothing unless layout mode is on and the live record is pointing; the three selection ops also need a non-empty set and no box open. The selection bar and the keys call the same functions. All flush pending saves first, write through `handLayout.ts` on the stored HTML, rebuild the frame, and on the rebuilt frame's first `edit-ready` select the result. A refused or empty op saves nothing.
- **Add text box / Add box** (`stage-add-text`, `stage-add-box` in the viewer's toolbar, before New slide, disabled while a turn runs). `addHandElement` appends a `<div data-tellr-hand-made="text|box">` as the last child of the slide root, centred on (640, 360): a text box is 400×64 holding the text `Text`, in the deck's body text look; a box is 320×200 in the deck's card look (`deckLook`: its card class and colours, or a white fill with a hairline border). Its `left` and `top` are measured from the root's padding box, and its style is `box-sizing: border-box; margin: 0px` then the hand properties. The stage sends `edit-open` so the new text box opens with `Text` selected, and typing replaces it. A new box is selected and armed. Nothing else moves.
- **Duplicate** (`selection-duplicate`, ⌘/Ctrl+D). `duplicateElements` appends a copy as the last child of its original's parent: `position: absolute` at the original's offset plus 16 slide px each way, the original's measured size, `data-tellr-hand-made="copy"` (a copy of a hand-made text or box keeps that kind), with `data-tellr-edit*`, point attributes, `contenteditable` and every `id` dropped from its subtree, so deck CSS that styles an element by its id (`#total`) does not style its copy. It works from the stage's copy of the slide, never the frame's, so the copy's image and page-number handles come back as handles on save, like the original's. Charts cannot be duplicated: their scripts bind by canvas id, and the bar's Duplicate is disabled with the title `Charts can't be duplicated.` (`holdsChart`, pinned against `duplicateElements`' own refusal).
- **Delete** (`selection-delete`, Delete or Backspace). `deleteElements` removes the elements. An element in flow leaves a **spacer**: an empty element of the deleted element's own tag and namespace (a `td` stays a `td`, so the table does not re-parse; an `li` stays an `li`, so numbering holds) that keeps only `class`, `colspan`, `rowspan` and `value`, plus `data-tellr-hand-made="spacer"`, `aria-hidden="true"` and `data-tellr-hand="width height flex"`, with style `visibility: hidden; box-sizing: border-box; margin: T R B L; width; height; flex: none`, so nothing around it moves. A spacer's width or height may be `0px`, which `validateHandStyles` refuses, by design. An out-of-flow element (a hand-made one) is removed with no spacer. Deleting a chart is allowed when its script is guarded (`chartScriptGuarded`: each reference to the canvas id must be a `getElementById` or `querySelector` lookup that is null-checked before the block's first `new Chart`); the script stays in `Slide.scripts` and does nothing. Otherwise the delete is refused with the toast "This chart can't be deleted by hand. Ask Tellr to remove it." (`onNotice`). A canvas with no id is always deletable.
- **Bring to front / Send to back** (`selection-front`, `selection-back`). `stackingStyles` gives every target the same `z-index`: one above every hand-set z-index on the slide (at least 1) for front, one below (at most −1) for back, kept within ±1000. It adds `position: relative` where the computed position is `static`. Send to back also sets `isolation: isolate` on the slide root, through `edit-apply`'s `root`, so a negative z-index stays inside the slide. Only hand-set z-index values count, so a deck z-index of 1 or more can still sit above Bring to front.

**The selection bar.** `SelectionBar.tsx` is a child of the stage root, at app scale (it does not shrink with a small stage), shown when layout mode is on, the live record is pointing, the set is non-empty, no box is open and the Ask input is closed. Arming is not needed, so it also shows for the length of a text click. It is an icon bar: six buttons with test ids `selection-fill`, `selection-border`, `selection-duplicate`, `selection-front`, `selection-back` and `selection-delete`, in that order, each with the same `aria-label` and `title` (`Fill`, `Border`, `Duplicate`, `Bring to front`, `Send to back`, `Delete`) and no visible text. Find them by test id or accessible name, never by visible text. `placeSelectionBar` (`stageLayout.ts`) puts it on the far side of the Ask control from the set's last item, 8 px away, so the line under a selection stays clickable; when that side does not fit the stage it sits 8 px right of the Ask control (left when there is no room), clamped on each axis. It can still cover nearby lines on a small stage, and it can sit over the stage's Previous and Next buttons (the bar is `z-20`, the buttons `z-10`).
- **Fill and Border** open portalled `role="dialog"` pickers (`selection-fill-menu`, `selection-border-menu`) with the existing `ColorPicker`: the deck's own colours as swatches, any colour, plus `No fill` (`selection-no-fill`) and `No border` (`selection-no-border`), which do show text. Fill sets `background-color` on every item, nested ones included. A border colour first measures the set and sets `border-color`, plus `border-width: 1px; border-style: solid` where the measured top border's style is `none` or its width is 0; `No border` sets `border-style: none`. Every pick goes through `applyHand(…, 'coalesce')`: one save 600 ms after the last pick and one undo step per burst. The picker shows the hand colour every selected element shares, or none.

**Keyboard and Escape.** See [Keyboard Model and Focus Guard](#keyboard-model-and-focus-guard).

**Known limits.**
- *Resize pins both dimensions.* Text typed into a resized box later overflows it instead of growing it. In block flow, shrinking an element's height when its `margin-bottom` collapses with a following positive `margin-top` moves the content below by up to that margin (flex and grid do not collapse). A deck `!important` width or height, a deck `scale` transform on the element, or a deck percentage `translate` defeat the footprint maths (no repo deck uses one). A pinned edge can land up to 0.5 px past the slide edge.
- *Charts.* Chart.js rewrites a canvas's own inline size, so resizing the canvas itself, rather than its wrapper, may not stick. Charts redrawing at the new size is a check on a real Chart.js slide; no automated test covers it. Deleting one of two charts is covered with a stand-in `Chart`.
- *The slide root.* On the stage the slide root is always positioned by the frame contract (`slideHostFrameStyle` in `slideDocument.ts`), so `addHandElement`'s branch that gives a static root a hand-marked `position: relative` never runs there. Where it does run, it re-anchors absolute descendants that were anchored to the initial containing block. A slide with no `.slide` would get its added element as a child of `<body>`, which is not pointable; Agent decks always carry `div.slide`.
- *Rules that depend on tree position.* Appending copies and new elements last changes which element matches `:last-child`, and the overlay changes which element `body > div:last-of-type` matches while layout mode is on. Neither occurs in the repo's slides. A deck `transition: all` makes the posted rect a mid-transition box. A target removed from the DOM mid-drag posts a zero-size rect.
- *Spacers.* A spacer drops the deleted element's inline grid placement, `order`, `float` and inline `display`. An SVG copy that refers to its own `url(#…)` or `<use>` ids goes blank once the original is deleted. A spacer that keeps its class's background still exports no shape: the huashu snapshot engine (`services/pptx-emit-huashu/snapshot.mjs`), which builds the PPTX export and the PPTX the Google Slides export uploads, draws a box only for a `visibility: visible` element, and the records pipeline's walker (`exportWalkerSource.ts`, the fallback when huashu is unavailable) skips `visibility: hidden` elements. `tests/unit/test_export_hand_layout.py` pins the snapshot engine's PPTX: the spacer, and the moved, resized, filled and hand-made shapes. The records fallback, PDF (client-side html2canvas) and the Google Slides import of a hand-edited slide are checked by hand.
- *Stacking.* A moved element paints above elements that have not moved (an individual `translate` creates a stacking context); Bring to front and Send to back set the order explicitly.
- *Retry after a rebuild.* A failed hand save's moves, fills and structural changes cannot be reapplied once the slide's record was rebuilt from the deck (an AI turn, a refused save, a deck CSS change) or dropped by a refusal: Retry shows "couldn't be reapplied because the slide changed" and resends only the box edits it carried. The user does the hand edit again.
- *Copies and ids.* A copy drops every `id` in its subtree (canvases and SVG references must not be duplicated), so deck CSS that styles an element by id does not style its copy, and the copy can look different from its original.
- *Version windows.* A save sends the version the viewer last learnt, from the deck prop or the last save's refetch. Two narrow windows remain: a pending nudge that a record rebuild flushes (another writer's change to the slide arrived in an incidental refetch within the 600 ms of the nudge) carries the new deck's version, and a refetch that lands after another writer's save hands that version to the next save as if the stage had seen the change.
- *Cost.* Every live write re-places the handles, which queries every pointable and calls `getComputedStyle`; watch for drag lag on large slides.

### html-it decks

An html-it deck is shown whole in one sandboxed frame (`HtmlitDeckFrame`), not on the stage. html-it's own engine runs inside it, and Tellr and the deck talk only by `postMessage`: Tellr sends `{type: 'htmlit:host-cmd', cmd, ...}`, and the deck posts `htmlit:*` reports, whose source the frame checks. `scripts/html_it_kit_patches/README.md` lists the kit patch behind each command.

**Paging follows rules 1 to 3.** The wheel never reaches Tellr directly, because the deck runs in a sandboxed frame. The deck reports each wheel over it as `{type: 'htmlit:wheel', version: 1, deltaY}` (kit patch `host_nav.py`). It reports only after Tellr's `state` ask, never over the notes or the detail and edit panels, and never while a `contenteditable` element has focus. `HtmlitDeckFrame` runs one `createWheelPager` per mount, with the stage's threshold and cooldown, and answers `{cmd: 'page', value: 1 | -1}`. The deck does no throttling of its own. The topic ribbon (`HtmlitTopicRibbon`) has no `onWheel`, and the current topic's thumbnail scrolls into view when it changes. A click on a thumbnail sends `{cmd: 'goto', id}`.

**Edit and Builds.** Typing and box moves work only with Edit on, and Edit needs builds off.
- *Builds.* The deck bar's Builds toggle shows only when the deck reports builds (`htmlit:host-builds`). It starts off: the frame loads `deck.html?v=<version>&builds=off`, so every slide shows whole, and a reload opens with builds off again.
- *Edit.* The Edit button shows for an editor only, never for a viewer, and is disabled while a turn runs. It starts off on every load. With it off, the typing and box patches act on no click, key or wheel, so every click reaches html-it's own handlers (inspect cards, simulate and compare controls, advancing the deck).
- *One command.* The gate is `textEditable`, which `AppLayout` sets for an editor when no turn is running, plus Edit on and builds off. Once the deck has sent its first state report, the frame sends `{cmd: 'edit', value}` each time the value changes, so a deck whose Edit is never pressed gets none. Both `text_edit.py` and `box_layout.py` hear it. The deck reports `tellrEdit` in `htmlit:host-state` (kit patch `edit_state.py`, from the `tellr-edit-on` class on `<body>`), and the button's pressed state follows that report, not the click.
- *Each turns the other off.* Pressing Edit with Builds on sends `{cmd: 'builds', value: false}` first, and `edit` once the deck reports builds off. Pressing Builds with Edit on sends `edit` false first. A chat turn starting, or builds turning on from anywhere, also turns Edit off.
- *Present.* Opening Present turns builds on and Edit off. Closing Present puts back the person's own Builds choice and leaves Edit off.
- Edit never disables or gates the chat, and its state stays in the frame.

**Typing.** An editor can type on a slide (kit patch `text_edit.py`), with Edit on. While someone types, the deck reports no wheel, and no key reaches its paging: `text_edit.py`'s capture-phase listeners call `stopImmediatePropagation` on every `keydown`, `keypress` and `keyup`. Enter or a click away saves; Escape puts the text back. The deck posts each typed text as `htmlit:text-edit` (`{version, id, old, before, text}`), and the frame saves it with `PATCH /api/slides/htmlit/text` into the story's `deck.text`. The bar shows Saving…, Saved, or Not saved with Retry. A conflict, a lock or a refusal (a 400, which carries the server's reason) puts the slide's text back, with no Retry.

**Moving and resizing.** The same editor can select, move, resize and nudge what is on a slide (kit patch `box_layout.py`), under the same Edit gate as typing, with the rules of [Hand layout](#hand-layout) (#406). Anything [Pointing](#pointing-and-ask-tellr) could point at is selectable: any element of the topic except the section itself, an inline tag (`INLINE` in `inlineEdit.ts`, such as `a`, `span` or `strong`), `script`, `style`, `template`, `noscript`, `br`, anything inside the notes or the deck's controls and panels, and the inside of an `<svg>` (the `<svg>` itself is selectable). Buttons are selectable. The element's look plays no part, so a row inside a card can be selected and moved on its own. With Edit on every selectable of the topic carries `data-tellr-box`, only the innermost one under the pointer shows a hover outline, and selected elements carry `data-tellr-selected` and a solid outline.
- *Selecting.* Cmd, Ctrl or Shift and a click toggle an element in or out of the selection. A drag that starts on the slide's own area draws a marquee, which selects (with a modifier: adds) the outermost elements wholly inside it. Escape clears the selection. The selection holds at most 20 elements; a click or marquee past that changes nothing, and the deck posts `htmlit:select-limit`, so the frame shows "Select at most 20 things at once." in the deck bar for 3 seconds.
- *Moving.* A drag past 4 screen px on a selected element moves the whole selection; on another element it moves that element alone. Each element gets its own `translate` in whole canvas px: the pointer's offset divided by that element's own screen px per canvas px (the deck's `--fit`, times the settled stage's `scale(1.02)`, times any topic zoom), no longer by the deck's `--fit` alone. The moving elements are clamped to the 1360x765 canvas as one union. Of a selected element and one inside it, only the outer one moves.
- *Resizing.* A single selection made by a click (not one made by a click on text, which types) shows eight handles, nw, n, ne, e, se, s, sw and w, on `<body>`, outside every section. The dragged edge or corner follows the pointer and the opposite edge stays where it was on screen, which may take a `translate` too. A corner keeps an image's, svg's or canvas's proportions. A resize never goes below 24 by 16 canvas px or past the canvas. Neighbours reflow around it: the footprint-keeping margins of [Hand layout](#hand-layout) are not used on html-it decks.
- *Nudging.* With such a selection the arrow keys move it 1 canvas px, or 10 with Shift, and do not page. With nothing selected they page as before.
- *Snapping.* A move or a resize snaps within 6 canvas px to the canvas's edges and centre and to the edges and centres of the topic's other elements (never its own ancestors or descendants), with a pink guide line. Holding Alt turns snapping off. Nudges and marquees never snap.
- *Saving.* Escape during a drag puts everything back. A gesture that changed one element posts `htmlit:layout-edit`, `{version, id, before, styles}`, which the frame saves with `PATCH /api/slides/htmlit/layout`. One that changed 2 to 20 elements posts `htmlit:layout-edits`, `{version, items: [{id, before, styles}]}`, which the frame saves in one request with `PATCH /api/slides/htmlit/layouts` (`htmlit_deck.save_layouts`): one version, all or nothing, and a refusal puts every item back. A burst of nudges is one save, 600 ms after the last key, or at once on a new press, Escape or Edit off. Both routes store `deck.layout`'s properties (below). A move uses the Cascading Style Sheets (CSS) `translate` property, so it composes with the kit's own `transform`. A width on a flex card also sets `flex: none`, which is never stored.

**The selection bar.** While Edit is on and something is selected, the deck bar shows #406's selection bar (`SelectionBar`, with its `inline` prop) between the select hint and the toolbar group: Fill, Border, Duplicate, Bring to front, Send to back and Delete. It hides while someone types, for a viewer, and on every reload. The deck tells the frame what is selected with `htmlit:selection`, `{version, count, fill, border, canDuplicate, swatches}`: the hand fill and border colour every selected element shares (else null), whether Duplicate is allowed, and the deck's own colours by `deckSwatches`' rule (the deck's style text and the topic on screen, at most 10, black and white last). Each button posts `{cmd: 'hand', op, value?}` to the deck, which acts only with Edit on, builds off, no typing and something selected. After Duplicate, Bring to front, Send to back or Delete the frame focuses the deck, so it keeps the keys.
- *Fill and Border.* Each opens the colour picker: the deck's colours as swatches, any colour, and No fill or No border. Fill writes `background-color` (a lower-case `#rrggbb`, `#rrggbbaa` or `transparent`) on every selected element. Border writes `border-color`, plus `border-width: 1px` and `border-style: solid` on an element that shows no top line; No border writes `border-style: none`. Both save as a move does, with `htmlit:layout-edit` or `htmlit:layout-edits`.
- *Front and back.* Bring to front gives every selected element the same `z-index`, one above every hand `z-index` on the topic (at least 1); Send to back one below (at most -1). A static element also gets `position: relative`. While an element holds a negative hand `z-index`, its section and its own parent get `isolation: isolate`, which is derived, never stored and removed once no longer needed. So an element sent to back goes behind its overlapping siblings but never behind its own container's background or the slide's. This differs from Tellr's own slides, which isolate only the slide root.
- *Duplicate* (also Cmd or Ctrl+D). Each outermost selected element gets a copy, 16 canvas px right of and below it at its rendered size, placed absolutely (`position`, `left`, `top`, `width`, `height`, measured after the copy is in) with the element's own hand fill, line and `z-index`. A copy pushes nothing aside. The copy is a clone of the element, the last child of its parent, with its ids, `contenteditable` and `data-tellr-*` attributes removed, and `data-tellr-added="<topic>/h<n>"` on its root. The story keeps it in `deck.added` as `{kind: 'copy', of, tag, texts, hidden}`: the path of the element it copies, its tag, a snapshot of its text when it was made, so a later retype of the source does not change the copy, and the paths inside the copy (outermost only) of what was deleted in the source then. Those parts stay hidden in the copy on every load, keeping their footprint and holding no text, even after the source shows them again. The copy's place and look live in `deck.layout` under its id. Nothing inside a copy is selectable or typeable yet (Task 16c may add typing). A selection that is or holds a `<canvas>` cannot be duplicated, and the button says "Charts can't be duplicated."; html-it's svg charts duplicate. The selection becomes the copies.
- *Delete* (also Delete or Backspace). Each outermost selected element is hidden in place: `data-tellr-deleted` and `aria-hidden="true"`, and it and everything inside it render nothing (`visibility: hidden`), keeping its footprint so its neighbours stay where they are. A deleted element is not selectable, typeable or a snap target. The story keeps it in `deck.deleted` as `{tag}`. A copy is deleted by removing its `deck.added` and `deck.layout` entries. A copy outlives a deleted source, and hides with a deleted parent.
- *Keys.* Delete, Backspace and Cmd or Ctrl+D act only on a selection made by a click (armed), never while typing, and are stopped before html-it's own handlers. Otherwise they keep their usual meaning.
- *Saving.* A Duplicate or a Delete posts one `htmlit:hand-edit`, `{version, layout: [{id, before, styles}], added: [{id, before, entry}], deleted: [{id, before, entry}]}`, which the frame saves in one request with `PATCH /api/slides/htmlit/hand` (`htmlit_deck.save_hand_edits`): the copies first, then the layouts, then the deletes, in one story save with one version, all or nothing. A refusal puts every item back with `{cmd: 'added', id, entry}`, then `{cmd: 'deleted', id, entry}`, then `{cmd: 'layout', id, styles}`.
- *Stored values.* `deck.layout` holds, per element (a path id, or a copy's id while its copy exists), `translate`, `width`, `height`, `background-color`, `border-color`, `border-width`, `border-style`, `position`, `left`, `top` and `z-index` (`htmlit_deck.LAYOUT_PROPERTIES`). `htmlit_deck.canonical_layout_value` is the one server rule, a mirror of #406's `handLayout.ts` and `textStyle.ts`: canonical whole canvas px for `translate` (within 1360 by 765), `width` (8 to 1360) and `height` (8 to 765); colours stored as lower-case hex or `transparent`; `border-width` 0 to 20 px; `border-style` `solid` or `none`; `position` `relative` or `absolute`; `left` and `top` within 1360 px; `z-index` within 1000. `margin-right`, `margin-bottom`, `max-width`, `flex` and `isolation` are never stored. The deck applies only canonical values at boot.

**Clicks with Edit on.** A click on a selectable selects it and never reaches html-it, so a link or a button (an inspect card, say) does nothing until Edit is off (`box_layout.py`'s capture-phase click). A click on slide text still starts typing, and selects the innermost selectable around it without handles, so the arrows still page; a second click on selected text types in it too. Inside the text being typed a press is the browser's, and Cmd or Ctrl there saves the typing and toggles. A drag, a marquee, a click on a selectable and a nudge never page. A click that ends a typing session is swallowed, unless it starts typing elsewhere. A plain click on the slide's own area clears the selection and still reaches html-it's own click, which advances the deck. With Edit on, a Ctrl-held context menu is suppressed. Edit off, builds on and a topic change clear the selection.

**Saving a person's edits.** Typed text, box layout, copies, deletes, Read aloud lines and notes, and the Look are a person's edits (`PERSON_EDIT_KEYS`: `lines`, `text`, `layout`, `look`, `added`, `deleted`), which a chat turn keeps. The server puts the stored ones back when the turn writes, inside `save_story`'s transaction (`keep_person_edits`), and the Story view neither shows nor writes them. Every person-edit save in the frame waits for the one before it to settle and then sends the latest version, so two quick edits both save. A text, box or line save keeps the frame on its page, because the deck already shows the change, and reloads only that topic's ribbon thumbnail. An edit the deck posts while the person may not edit (a viewer, or a turn that started mid-typing) is not saved and is put back. Every context applies the stored copies, deletes, layout and text when the deck boots, in that order, the presenter's previews, the topic thumbnails, the single file and the exports included: `render()` writes the `tellr-layout`, `tellr-added` and `tellr-deleted` JSON blocks before `</head>`.

**Docs links on the platform topic.** Every Databricks name in Tellr's list links to its own docs page on the platform topic, in a new tab (`target="_blank" rel="noopener"`). The pages come from one list, `_PRODUCT_DOC_ENTRIES` in `src/services/htmlit_deck.py`: each entry has a name, an Amazon Web Services (AWS) page under `https://docs.databricks.com/aws/en/`, an Azure page, and aliases. Every page was checked live, and the `network`-marked `test_every_registry_page_loads` checks them again. The app never fetches the docs sites during a turn.
- *Products.* A row whose layer the story uses lists its products. Code sets each product's `docs` from its name (`with_product_docs`), whatever URL the model wrote. Matching folds case, reads a hyphen as a space and collapses runs of spaces, so "Workspace catalog binding" matches "Workspace-catalog binding". A longer name that holds exactly one listed name takes that page, so "Delta tables in open formats" gets the Delta Lake page. There is no layer-page fallback, and a product never keeps another product's page. This runs on every model answer, on a pasted story and on a Story view save.
- *Quiet rows.* A row the story does not use shows html-it's fixed names, such as "Lakeflow · Lakehouse · Lakebase". The kit patch `platform_docs.py` links each name in it on its own from the kit's `NAME_DOCS`, which `htmlit_deck.kit()` fills once from the same list. The visible text and the separators stay html-it's own.
- *Azure.* Links go to the AWS docs unless the request asks for Azure Databricks docs. Then the model sets `deck.docs_cloud: "azure"`, every link goes to Microsoft Learn (`https://learn.microsoft.com/en-us/azure/databricks/`), and later turns keep the choice until a request switches back. Azure Databricks docs live on Learn, because `https://docs.databricks.com/azure/en/` redirects to a missing page.
- *The gentle rule for unlisted names.* A name gets a link only when Databricks documents it as a Databricks feature, so a deck that names no Databricks feature gets no links and no findings. A product name the list does not hold shows without a link, and the reply lists it under "These names on the platform slide have no docs page in Tellr's list, so they show without a link:". It is never an error and never triggers a retry. A link a person put on such a name is kept, but a model can never add or change one. This rule is specific to Databricks, so a later setting can turn it off for decks about other platforms.
- *The hard check.* `check_story(story, links=True)` refuses a listed product whose `docs` is not its own page for the deck's cloud, a `deck.docs_cloud` other than `"aws"` or `"azure"`, and, after the build, a listed name on the platform topic that is not inside a link to its own page (`platform: "<name>" has no docs link`). The last one catches a re-vendored kit that dropped `platform_docs.py`. The story writer and the Story view save run the check with `links=True` after setting the links. A person's line, text, layout or look save runs it without, so a deck saved before these links is never refused.
- *Typed text on a quiet row.* A typed text stored on a quiet row's `.lp` span no longer shows, because the span now has link children and `text_edit.py` never types in an element with element children. html-it's own text shows instead, with no error.

**A revise reply says what changed.** After a chat edit, the story writer builds the deck from the stored story and from the saved one (both cached) and compares them topic by topic, with no model call. The reply keeps its first line, then lists `Changed: slide <N>, <headline>.` for each changed topic, adding `Links added:` and `Links changed:` on the platform topic. A topic the edit targeted that did not change gets `Slide <N>, <headline>, did not change.`, and an edit that changed nothing gets `Nothing on the slides changed.` A first build and a pasted story keep the one-line reply.

**The retry also carries html-it's findings.** When a story builds, Tellr also collects html-it's writer-fixable findings: the hard prose-lint results (a long or short dash, a "+" for "and", a hard banned word, an acronym of two or more capitals not spelled out) and html-it's own story warnings (the company name matches the worked example, topics left on the default headline). Soft lint results, such as the context-only banned words and acronyms like `S3`, are never fed back and never shown. If the first answer has errors, gaps or findings, the story writer makes its one retry with all of them in the feedback. There is still at most one retry, and a clean story makes no extra model call. Findings left after the retry are listed in the reply under "html-it's writing check still flags these on the slides or the talk track:", in plain words, and never fail the turn. A pasted story is never sent to the model, so its findings are listed but never retried. The findings come from the model's answer, before `keep_person_edits` puts the person's stored edits back, and those edits are put back after a retry as before.

**The talk track prints on the light theme.** Whatever theme is on screen, printing the talk track (the deck bar's Talk track link, then Print, or save as a Portable Document Format (PDF) file) gives dark ink on a white page. The kit patch `reading_doc_print.py` adds a white `html, body` to html-it's reading-doc print rule, and a `beforeprint` listener that switches to the light theme. An `afterprint` listener puts the reader's own theme back. The deck already printed light, so every html-it print now matches.

### Security Invariant — `buildSlideDocument`

All slide iframes — both the full-size stage iframe and each ribbon thumbnail — are rendered via `buildSlideDocument` in `frontend/src/services/slideDocument.ts`. This function injects a Content-Security-Policy `<meta>` tag that blocks outbound network requests from LLM-generated slide content (`connect-src 'none'`, `form-action 'none'`, restricted `script-src`).

**The viewer did not introduce a new rendering path.** It reuses the same `buildSlideDocument` function used by `PresentationMode`. Any future rendering surface must route through this function — bypassing it removes the CSP protection.

### Drawer State

| Behaviour | Detail |
|-----------|--------|
| **Sticky tab** | The active tab is remembered in `ViewerContext` and persisted to `localStorage`. Navigating between slides does not reset it. |
| **Stays-on-empty** | When a slide has no findings, the drawer shows an empty state message. It never auto-switches tabs or auto-closes. |
| **Persisted open/height** | `drawerOpen` (boolean) and `drawerHeight` (px, clamped 96–480) are written to `localStorage` key `tellr-viewer-view-state` on every change. |
| **Tabbed shell** | The drawer is a tabbed shell with two tabs: `feedback` (AI findings) and `notes` (speaker notes). A stored tab value the viewer does not know falls back to `feedback`. |

### Notes Tab

The **Notes** tab shows the current slide's `speaker_notes`. Notes are plain text and are never rendered as HTML.

| Viewer | What the tab shows |
|--------|--------------------|
| **Editor** | A text box and a **Save notes** button. The button is disabled until the text differs from the saved notes, and a failed save shows "Could not save the notes." |
| **Read-only viewer** | The notes as text, or "No speaker notes for this slide." The tab has no editor. |

- **Save path:** `handleSaveNotes` in `SlideViewer.tsx` calls `api.updateSlideNotes`, which sends `PATCH /api/slides/{index}/notes`. The route changes only the notes, not the slide HTML. The viewer then reloads the deck. A version conflict refreshes the deck and shows the usual alert.
- **Draft resets per slide:** the text box reloads whenever the current slide or its saved notes change. An unsaved draft is discarded when the user moves to another slide.
- **Typed notes are kept on rebuild:** notes saved here stay when the slide is rebuilt. New model-written notes replace earlier model-written notes, but they do not replace typed ones. A whole-deck regenerate in Legacy mode makes new slides, so it starts with new notes.
- **Chat does not edit notes in this release.** Notes are never sent to a model. The editor says so in its hint.
- The unread dot and seen-state belong to the `feedback` tab only.

### Seen-State

AI feedback findings display an amber unseen dot on the thumbnail and the drawer tab when unread. Reading is defined as: the drawer is open on the `feedback` tab while the slide is current.

| Property | Value |
|----------|-------|
| **Storage** | `localStorage` key `tellr-viewer-seen-findings` |
| **Per-user** | Per browser profile by construction — one user reading a finding does not clear the highlight for another user on a shared deck |
| **Scoping** | `Record<deckKey, string[]>` — the key is the session ID (passed as `deckKey` prop); finding IDs are deck-specific strings |
| **Growth bound** | `MAX_DECKS = 50` — when the store exceeds 50 deck keys, the oldest insertion-ordered keys are pruned |
| **Trade-off** | Seen-state does not follow the user to another browser or device |

---

## Data Contracts

### `SlideFinding` (`frontend/src/types/finding.ts`)

```typescript
export type FindingCategory = 'content' | 'design' | 'narrative';
export type FindingStatus = 'open' | 'fixed';

export interface SlideFinding {
  id: string;
  slideIndex: number;   // 0-based, matches Slide.index; -1 for deck-level findings
  category: FindingCategory;
  criterion: string;    // key into the Python CRITERIA registry
  message: string;      // the reviewer's technical note, verbatim
  plainMessage: string; // issue + status in plain words; derived at read time, NOT a Python Finding field
  plainIssue: string;   // the issue sentence alone (tense by status); same derivation
  objective: boolean;   // could an automated fixer handle this?
  status: FindingStatus; // open = unaddressed; fixed = handled by the auto-fixer
  seen: boolean;        // initial value only; lifecycle owned client-side
}
```

### `DrawerCallbacks` (`frontend/src/types/finding.ts`)

```typescript
export interface DrawerCallbacks {
  onApplyFinding: (findingId: string) => void;
  onDismissFinding: (findingId: string) => void;
  onDiscussFinding: (findingId: string) => void;
}
```

**Findings arrive in the deck.** The viewer never fetches them. `SessionManager.get_slide_deck` projects each stored `Finding` through `_finding_to_camel` (`src/api/services/session_manager.py`) onto the `SlideFinding` shape and returns them as `slideDeck.findings`. `AppLayout` passes that list, plus `callbacks: DrawerCallbacks`, to `SlideViewer`, which scopes it to the current slide and drops deck-level criteria (`DECK_LEVEL_CRITERIA`; those go to chat). The projection is generic over `Finding.model_dump()` (snake_case to camelCase) plus two read-time keys, `plainMessage` and `plainIssue`. `src/domain/finding_copy.py` derives both from the finding's `criterion`, the registry's `objective` and its `status`, and never from `message`. They are not `Finding` fields and are never persisted, so findings stored before they existed read the same as new ones. They stay off `Finding` because it is nested in the reviewers' output schemas, and a new field would move the schema digests pinned in `src/services/agent_schema_registry.py`.

### Plain message and details

A reviewer's `message` is written for the fixer and is technical (hex codes, sizes, contrast ratios). The user sees plain words first, and the technical text one click away.

- **Drawer.** Each finding leads with `plainMessage` (`finding-plain-<id>`). A per-finding **Show details** / **Hide details** toggle (`finding-details-toggle-<id>`) reveals `message` verbatim. It is collapsed by default, keyed by finding id, held in component state and not persisted, and the technical text is absent from the DOM until opened. It is not rendered when `message` is blank. A finding that arrives without `plainMessage` or `plainIssue` falls back to `PLAIN_MESSAGE_FALLBACK`.
- **Apply and Discuss.** `AppLayout`'s `handleApplyFinding` and `handleDiscussFinding` post `applyFindingRequest(f)` / `discussFindingRequest(f)` from `findingText.ts`: `<lead> <slideIndex + 1>: <plainIssue>`, then `REVIEWER_DETAILS_SEPARATOR` and `message` verbatim (omitted when `message` is blank). The lead uses `plainIssue`, not `plainMessage`, because only open findings show these buttons and a status sentence would contradict the request. The technical message is sent in full because the architect acts on it.
- **Chat bubble.** `Message.tsx` folds everything after the separator behind a native `<details>` labelled "Reviewer's details", closed by default. It does so only for a user Apply/Discuss request (`splitFindingRequest`) and the assistant deck-review advisory (`splitDeckAdvisory`), and only when the text matches that exact shape. Anything else, including chat messages stored before this change, renders as it was. This is render-only: the sent, stored and polled content is unchanged.
- **Deck advisory.** `_advisory_text` in `src/services/graph/nodes.py` writes plain lines (one per deck-level criterion, repeats merged as "(noted N times)"; a non-deck criterion gets a generic "one of the slides" line), a closing line, then the same separator and one bullet per reviewer message verbatim. The no-findings sentence ("Deck review complete: no narrative issues found across the deck.") is unchanged and has no details section.
- **Deck-level findings** appear only in that advisory, never in the drawer. Their detail also reaches the architect on the next turn as `previous_deck_review`. The advisory is an `info` row, which neither replay path feeds back to the architect.
- **Agents still get the technical text.** The fixer, fix reviewer and architect still receive the full technical `message`. No prompt, schema, agent payload or replayed advisory carries the plain copy. The one route to a model is the user's own Apply/Discuss message, which leads with `plainIssue` and carries `message` verbatim after the separator, so editing `PLAIN_ISSUES` changes what the architect reads on those turns.

---

## Component Responsibilities

| File | Responsibility |
|------|----------------|
| `frontend/src/components/SlideViewer/SlideViewer.tsx` | Public entry point. Wraps `ViewerProvider`. Renders empty state when deck is null or has no slides. Owns keyboard listener, seen-state lifecycle, stage CRUD (including the manual insert), the new-slide indicator effect, presentation-mode handle (`SlideViewerHandle` ref). |
| `frontend/src/components/SlideViewer/SlideStage.tsx` | Renders the single current slide in a sandboxed iframe via `buildSlideDocument`. Handles wheel-paging (threshold + cooldown). Shows prev/next arrow controls and slide position counter. When the viewer makes it editable, it runs in-place text editing: opens and closes text boxes from the bridge's messages, keeps one edit record per slide, sends each save through `onCommitText`, shows the save chip (Saving…, Saved, or Not saved with Retry) and places the format bar. On an Agent deck it also runs hand layout (selecting, moving, resizing, arming, nudging, undo, structural ops) and renders the selection bar. See [In-place text editing](#in-place-text-editing) and [Hand layout](#hand-layout). |
| `frontend/src/components/SlideViewer/FormatBar.tsx` | Floating Bold, Italic, Underline and (in a list) Add bullet buttons over the selection in an open text box. Its mousedown is cancelled, so the slide frame keeps focus. |
| `frontend/src/services/inlineEdit.ts` | Editing model (pure DOM, no React). `annotateEditableUnits` marks the editable text and list units of a slide, `mergeUnitEdit` sanitises one unit's edited HTML into the slide, and `stripEditAnnotations` gives the HTML that is saved. |
| `frontend/src/services/editBridgeProtocol.ts` | The `tellr:edit-*` message types between the edit bridge in the slide frame and the stage, and `parseBridgeMessage`, which accepts only the exact shape of each message. |
| `frontend/src/components/SlideViewer/SelectionBar.tsx` | The icon bar over a layout selection: Fill, Border, Duplicate, Bring to front, Send to back, Delete (`selection-*` test ids, labels and titles are the copy). Owns the two colour pickers. Presentational: the stage owns the set and calls its own `duplicateSelection`, `deleteSelection` and `stackSelection`. See [Hand layout](#hand-layout). |
| `frontend/src/services/layoutBridge.ts` | `LAYOUT_BRIDGE_CHUNK`: the in-frame half of hand layout (drag, marquee, resize handles, snapping, guides, measuring, `edit-apply`), spliced into `EDIT_BRIDGE_SCRIPT`. Plain browser JS in a TS template string. |
| `frontend/src/services/handLayout.ts` | The hand-layout model (pure DOM, no React): `HAND_PROPERTIES`, `validateHandStyles`, `setHandStyles`, `readHandStyles`, `styleAttrOf`, `stackingStyles`, `addHandElement`, `duplicateElements`, `deleteElements`, `holdsChart`, `chartScriptGuarded`, `deckLook`. Imports nothing from `slideDocument.ts` (the bridge interpolates its constants at load). |
| `frontend/src/components/SlideViewer/stageLayout.ts` | Pure helpers for hand layout on the stage: `outermost`, `parseTranslate`, `nudgeStep`, `unitPlace`, `handCommand` (the key to undo, redo, delete or duplicate), `addedRect`, `copyRect`, `placeSelectionBar` and `sharedHandColor`. |
| `frontend/src/components/SlideViewer/typingTarget.ts` | `isTypingTarget`, shared by the viewer's window key listener and the stage root's key handler. |
| `frontend/src/components/SlideViewer/AskTellr.tsx` | The `✦ Ask Tellr` button over the pointed elements and the one-line input it opens (chip, text field, Send). Presentational: the stage owns the pointed set. See [Pointing and Ask Tellr](#pointing-and-ask-tellr). |
| `frontend/src/services/pointing.ts` | Pointing model (pure DOM, no React). `annotatePointables`, `describePoint`, `pointIdAt`, `chipLabel`, `chipTooltip` and `askPlaceholder`. |
| `frontend/src/components/HtmlitDeck/HtmlitDeckFrame.tsx` | An html-it deck in one sandboxed frame, under a deck bar (Theme, Notes, Fit, Builds, Edit, Look, the save status). Turns the deck's `htmlit:wheel` into one page per gesture, sets typing and box editing on or off with the Edit button, and saves a person's text, boxes, lines and Look one at a time. Holds a reload while someone types or a save runs. Renders the topic ribbon and the Read aloud and Notes drawer. See [html-it decks](#html-it-decks). |
| `frontend/src/components/HtmlitDeck/HtmlitTopicRibbon.tsx` | The ribbon beside an html-it deck: one thumbnail per topic, each framing that topic's settled page, in the look of `ThumbnailRibbon`. A click sends `goto`. No `onWheel`, no reorder; the current thumbnail scrolls into view. A topic the person's own save changed shows that save's version. |
| `frontend/src/services/wheelPaging.ts` | The one-page-per-gesture rule: `WHEEL_THRESHOLD` and `WHEEL_COOLDOWN_MS`, which `SlideStage` imports, and `createWheelPager`, which `HtmlitDeckFrame` runs on the deck's `htmlit:wheel` reports. |
| `frontend/src/components/SlideViewer/ThumbnailRibbon.tsx` | Vertical ribbon of scaled slide thumbnails (each at `134/1280 ≈ 10.5%` scale). Drives current-slide selection on click. Supports drag-reorder via `@dnd-kit`. Shows amber unseen dot per slide, the insert gaps ("+") between thumbnails, and the "New" chip and ring on slides the indicator flags. Wheel events scroll the list only. |
| `frontend/src/components/SlideViewer/FeedbackDrawer.tsx` | Collapsible tabbed drawer docked to the bottom of the stage column. One `feedback` tab today; tabbed shell ready for `notes`. Drag-resize handle (pointer capture). Shows per-slide findings led by their plain message, with a per-finding Show details toggle and Apply / Dismiss / Discuss actions. |
| `frontend/src/components/SlideViewer/newSlides.ts` | Pure half of the new-slide indicator: `diffNewSlides`, `syntheticSlideId`, `NEW_SLIDE_INDICATOR_MS`. |
| `frontend/src/components/SlideViewer/seenState.ts` | `localStorage` read/write for seen finding IDs. Exports `loadSeen(deckKey)` and `markSeen(deckKey, ids[])`. Enforces `MAX_DECKS = 50` growth bound. |
| `frontend/src/contexts/ViewerContext.tsx` | Current-slide index (with deck-shrink clamping), next/prev/first/last helpers, drawer open/height/tab. Height clamped to 96–480 px. Persists drawer state to `localStorage`. |
| `frontend/src/types/finding.ts` | `SlideFinding` and `DrawerCallbacks` type definitions. |
| `frontend/src/utils/findingText.ts` | Pure helpers for finding text: `findingPlainText`, `findingPlainIssue`, `applyFindingRequest`, `discussFindingRequest`, and the `splitFindingRequest` / `splitDeckAdvisory` parsers `Message.tsx` uses to fold the reviewer's details. Holds the request leads and the TS mirrors of the separator and deck-advisory strings. |
| `frontend/src/hooks/useDeckExport.ts` | PDF, PPTX, and HTML export handlers, extracted from `AppLayout`. |

---

## State & Data Flow

### Initialisation

1. `AppLayout` renders `SlideViewer` with `slideDeck`, `deckKey` (session ID), `findings`, and `callbacks`.
2. `SlideViewer` wraps the content in `ViewerProvider`, which reads persisted drawer state from `localStorage` and starts `currentIndex` at 0.
3. Seen-state is loaded from `localStorage` keyed on `deckKey`.

### Navigating Slides

1. User clicks a thumbnail → `ThumbnailRibbon` calls `setCurrentIndex(index)` on `ViewerContext`.
2. User wheels over the stage → `SlideStage.handleWheel` calls `next()` or `prev()`.
3. User presses arrow/page keys → `SlideViewer` keyboard listener calls `next()`, `prev()`, `first()`, or `last()`.
4. `ViewerContext` updates `currentIndex` (clamped to deck bounds).
5. `SlideStage` re-renders the new slide; `ThumbnailRibbon` scrolls the new entry into view.

### Marking Findings as Seen

When the drawer is open on the `feedback` tab and the current slide changes, the `useEffect` in `SlideViewer` computes which finding IDs are newly unread, calls `markSeen(deckKey, ids)` to persist them, and updates the `seen` Set — removing the amber dot from that slide's thumbnail and the drawer tab badge.

### Per-Slide CRUD (edit mode)

The stage toolbar (visible only when `readOnly=false`) provides:

- **Verify** — calls `api.verifySlide(sessionId, currentIndex)`, updates the verification badge.
- **New slide** (`stage-insert-slide`) — inserts a blank slide after the current one: `api.insertSlide(currentIndex + 1, sessionId)` posts to `POST /api/slides` with no HTML, so the server builds the deck's own blank frame (see [Backend Overview](backend-overview.md), "Inserting a blank slide by hand"). The viewer then refetches the deck with `api.getSlides`, hands it up through `onSlideChange`, and selects the new slide (see "New-slide indicator" below).
- **Edit text** — not a button: click text on the slide to edit it in place. See [In-place text editing](#in-place-text-editing).
- **Delete** — confirms via `ConfirmDialog`, calls `api.deleteSlide(currentIndex, sessionId)`, then refreshes the deck.

All CRUD handlers guard against concurrent edits with a monotonic `deckEditCounterRef` and surface 409 conflicts to the user with a refresh. A `deckKey` change (a session switch) and unmounting the viewer also move the counter on, so an in-flight refetch never hands the old session's deck to the new one (AppLayout's version gate resets on a switch and would accept it).

**Ribbon "+" gaps.** `ThumbnailRibbon` renders an insert gap before every thumbnail and after the last (`ribbon-insert-0` to `ribbon-insert-n`; gap k inserts at position k, so the new slide lands where the gap is). The "+" shows when the pointer is over the gap. While a drag-reorder is active the gaps are hidden but still laid out (`invisible pointer-events-none`, never unmounted: `@dnd-kit` measures the sortable rects at drag start, and collapsing the gaps then would shift every thumbnail under the pointer). The gaps are `tabIndex={-1}`: they are pointer affordances. The keyboard path is the toolbar's **New slide**, which inserts after the current slide, so there is no keyboard way to insert before slide 1.

**Who sees them, and when they are off.** Both controls are for editors only: they render when `readOnly` is false and `onSlideChange` is supplied, so they are hidden for read-only viewers, view-only access, a version preview, and anyone who does not hold the editing lock (AppLayout's `isReadOnly`). They are disabled while a turn is running (`insertDisabled`, which AppLayout sets to `isGenerating`) or while an insert is in flight (`inserting` state, plus a synchronous `insertingRef` so two clicks in one tick make one insert).

**Refusals.** The server can refuse an insert with a 409 (something is still running on the deck, or the deck changed under the insert) or a 423 (another user holds the editing lock). The viewer shows the server's own sentence in a toast and refetches the deck so the view is not stale; any other failure of the insert request shows "Failed to insert slide". Once the insert has succeeded the slide is in the deck, so a failed refetch is never reported as a failed insert (the user would click again and get a second blank): the refetch is retried once, and if that fails too the viewer shows "Slide added. Refresh to see it." (an `info` toast), keeps the inserted slide's id pending so the next deck that holds it selects it, and never re-sends the insert. An insert superseded by a later deck edit, a session switch or an unmount is dropped, like the other handlers'.

### New-slide indicator

Slides that just appeared are marked so the eye finds them: a green "New" chip on the thumbnail (`ribbon-new-${index}`), a ring around it, and a screen-reader status line (`new-slide-status`, "Slide 4 added" or "Slides 2, 4 added"). It runs for every way a slide can appear: a manual insert, the assistant's insert, a duplicate, and a deck growing under a read-only viewer. Nothing in it looks at `readOnly`.

**What counts as new.** `diffNewSlides(baseline, slides)` (`newSlides.ts`, pure) is the only place that decides. The baseline is the `slide_id`s of the last server deck the viewer saw.
- A mid-turn view (built from `slide_ready` events, with synthetic `build-N` ids) flags nothing and does not replace the baseline, so the end-of-turn refetch is diffed against the deck from before the turn.
- With no baseline (first load) or an empty one (a first generation, 0 to N slides), nothing is flagged and the deck becomes the baseline. A `deckKey` change (a session switch) resets the baseline in the same effect, before diffing, and drops any pending selection and the current chips: nothing is new in a deck you have only just switched to.
- Only pure growth flags: every baseline id is still present, and the new ids are flagged in deck order. If a baseline id is gone (a replace or a shrink), nothing is flagged. Null or empty ids are ignored.

**Selection.** One effect in `SlideViewer`, after the new deck has rendered (the viewer's `setCurrentIndex` clamps to the slide count of the render it was created in, so selecting from the insert handler would clamp an append to the old last slide). The slide a manual insert just created wins whenever it is in the deck: its `slide_id` comes from the insert response and is held in a pending ref that is set only once the refetched deck is handed up (or once the refetch has failed twice, so a later deck can select it); a superseded insert never sets it. Otherwise the first new slide is selected.

**How long.** The chips, ring and status line last `NEW_SLIDE_INDICATOR_MS` (5 s) from the latest growth. The timer is cleared when the viewer unmounts.

**Both transports.** SSE and polling both deliver mid-turn slides through `handleSlideReady` (synthetic ids) and both end in the same `complete` refetch, so the indicator behaves the same on each.

**An errored turn.** `ChatPanel` refetches the deck after a failed turn (`refetchDeckAfterError`) and hands it to its optional `onDeckRefetched` prop, so the viewer does not keep a stale mid-turn view. It is called from the SSE `error` event and from the transport's `onError` callback, because polling, the production transport, never emits an `error` event. AppLayout wires it to `setSlideDeckGated(deck, deck.version)` and nothing else; it is deliberately not `onSlidesGenerated`, the success path (survey trigger, "saved just now", versions reload). A per-slide mid-turn error notice (an `error` event carrying `metadata.position`) does not refetch: the turn carries on to `complete`, whose own refetch is the right one. A newer send or a session switch drops the result, and a failed or empty refetch changes nothing.

### Blank slides in the frontend

A blank slide is decided structurally by `frontend/src/services/blankSlide.ts` (`isBlankSlideHtml` for a row, `isBlankSlideSpec` for a spec entry), the twin of the backend predicates. `tests/fixtures/blank_slide_cases.json` is the case table both languages are tested against.
- **Auto-verification** skips a blank slide (`useAutoVerification`, judged on the slide's current HTML): there is nothing on it to check against an empty brief. A blank the assistant later fills in place is verified then.
- **Spec view** labels a blank entry "Blank slide" (`spec-slide-blank-${position}`) in place of its empty purpose and brief, which would read as a broken plan.
- **Spec export** prints "Blank slide." in place of the entry's Purpose and Content brief lines. The view and the export use the same predicate, so they always agree on which slides are blank.

---

## Extension Guidance

### Editing finding copy

1. Edit `PLAIN_ISSUES` in `src/domain/finding_copy.py`: one present-tense and one past-tense sentence per criterion. `GENERIC_ISSUE` covers an unknown or retired criterion. The status sentences and deck-advisory strings are module constants in the same file.
2. A new `CRITERIA` entry in `src/domain/finding.py` needs a `PLAIN_ISSUES` entry, or `tests/unit/test_finding_copy.py` goes red.
3. The deck-advisory strings, `REVIEWER_DETAILS_SEPARATOR` and `PLAIN_MESSAGE_FALLBACK` are mirrored in `frontend/src/utils/findingText.ts` and `frontend/src/types/finding.ts`. `tests/unit/test_finding_conformance.py` pins each pair equal, so editing one side alone fails it.
4. Follow the style rules, which `test_finding_copy.py` enforces. Whole sentences start with a capital and end with a full stop. No digits, `%`, hex colours, `px`, `rgb(`/`hsl(`, contrast ratios, `WCAG`, underscores, backticks, criterion names, or agent role names. Issue sentences describe the slide in the third person; the second person is for action lines such as the closing line and the judgement-call sentence. A finding's full plain message is at most 140 characters.
5. Keep the copy out of `CRITERIA`: that registry is rendered into the build reviewer's prompt, so a separate mapping means editing copy never edits a prompt or a schema digest.

### Adding a drawer tab

1. Add the new tab name to `DrawerTab` in `frontend/src/contexts/ViewerContext.tsx` (currently `type DrawerTab = 'feedback'`).
2. Add the tab button in `FeedbackDrawer.tsx` alongside the existing `feedback` button.
3. Render the tab body inside the `{drawerOpen && ...}` block in `FeedbackDrawer`.
4. The `activeTab` value is already persisted to `localStorage` — no changes needed in `ViewerContext`.

Speaker notes are the first planned second tab (PRD workstream TBD).

### Inline WYSIWYG editor

The in-place text editor (PRD workstream 8) is documented in [In-place text editing](#in-place-text-editing), under Key Concepts. Read its pointer and focus rules before changing how the stage takes pointer input or keyboard focus: paging depends on them.

---

## Cross-References

- [Frontend Overview](frontend-overview.md) — component inventory, context model, backend endpoints
- [AI slide edits](ai-slide-edits.md) — what happens to an Ask Tellr request on the server
- [Presentation Mode](presentation-mode.md) — adjacent single-slide surface (full-window / fullscreen overlay)
- [Slide Parser & Script Management](slide-parser-and-script-management.md) — `buildSlideDocument` rendering pipeline and CSP
- [Save Points / Versioning](save-points-versioning.md) — how `SlideViewer` is remounted on version preview switches (`key={versionKey}`)
