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

1. Wheel over the **stage** pages exactly one slide per gesture (`WHEEL_THRESHOLD = 2`, cooldown 350 ms (`WHEEL_COOLDOWN_MS`). The cooldown is what stops a trackpad flick from skipping slides; the threshold only rejects sub-pixel noise, and a larger one would ignore mouse wheels).
2. Wheel over the **thumbnail ribbon** scrolls the thumbnail list only and does **not** change the current slide. `ThumbnailRibbon` intentionally has no `onWheel` handler; adding one that calls `setCurrentIndex` would break this invariant.
3. The current slide is **always revealed** in the ribbon — when the current index changes, the corresponding thumbnail scrolls into view via `scrollIntoView({ block: 'nearest' })`.

### Keyboard Model and Focus Guard

Keyboard navigation is driven by a `window`-level `keydown` listener in `SlideViewer`:

| Key | Action |
|-----|--------|
| `ArrowRight` / `ArrowDown` / `PageDown` | Next slide |
| `ArrowLeft` / `ArrowUp` / `PageUp` | Previous slide |
| `Home` | First slide |
| `End` | Last slide |
| `Escape` | Return focus to the stage (from drawer or any other widget) |

**Focus guard — WHY it tests `document.activeElement`:** The guard calls `isTypingTarget(document.activeElement)` before paging. It does **not** rely on `stopPropagation`.

The reason matters: the stage has editable regions (see [In-place text editing](#in-place-text-editing)). If the guard used propagation-stopping, events inside an editable element would stop propagating before reaching the window listener, which would silently break paging the moment an element captured keydown for its own editing. The `document.activeElement` check covers any such element without any change to the guard. (The text boxes themselves live inside the slide frame, so their keys never reach the window at all; the edit bridge forwards keys only while no box is open.)

### In-place text editing

Text on the stage is edited where it sits: click a box, type, click away. The code is in `frontend/src/components/SlideViewer/SlideStage.tsx` (the stage), `FormatBar.tsx` (the floating bar), `frontend/src/services/inlineEdit.ts` (the editing model and sanitiser), `frontend/src/services/editBridgeProtocol.ts` (the message types) and the edit bridge, `EDIT_BRIDGE_SCRIPT`, in `frontend/src/services/slideDocument.ts`.

**Why the bridge runs inside the frame.** The other option was to render the slide into a shadow root on the parent page while editing. That is a second rendering path with its own CSS and script isolation problems, and every surface must go through `buildSlideDocument`. `buildSlideDocument` adds the bridge only when the stage is editable, so the read-only stage, the thumbnail ribbon, presentation mode and exports render as before.

**The editable gate.** `SlideViewer` makes the stage editable only when the viewer is not read-only, the deck has an `onSlideChange` handler, there is a session, and no turn is running (`insertDisabled`, which AppLayout sets from `isGenerating`). The stage also needs `onCommitText`. Without both it renders the read-only document, so editing is off for people who can only view the deck and while the AI is working. If editing is switched off with a box open, the stage keeps that box's document for up to one second so the box can save first, then closes it. The save still goes through, and the server decides whether to accept it.

**Pointer and focus.** The stage's iframe always has `sandbox="allow-scripts"` and `tabIndex={-1}`. Its `pointer-events` is `auto` only while the stage is editable and `none` otherwise, so a read-only slide takes no clicks or wheel and they reach the stage container. `sandbox` does not stop a frame taking focus; `tabIndex={-1}` and the pointer rule do. Keydown and wheel inside the frame never reach the viewer's `window` listener, which is why the bridge forwards them while no box is open (see Boxes and keys). A read-only slide therefore still cannot be selected, its chart tooltips do not show, and its links do not work. Links in an editable slide never navigate the frame.

**The message protocol.** The bridge and the stage talk only through the `tellr:edit-*` messages typed in `editBridgeProtocol.ts`. The bridge posts `edit-ready`, `edit-start`, `edit-commit`, `edit-cancel`, `edit-end`, `edit-held`, `edit-dismiss`, `edit-selection`, `edit-key`, `edit-wheel` and `edit-point`. The stage posts `edit-format`, `edit-style`, `edit-hold`, `edit-resume`, `edit-exit` and `edit-pointed` back. The stage reads every message through `parseBridgeMessage`, which rejects anything that is not exactly one of the eleven bridge messages. The presentation-mode `tellr:slide-key` message is not part of this protocol.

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
- `rejected` (the server answered 409, 423, 403 or another 4xx that sending the same HTML again cannot change, or the slide was removed): the viewer shows a toast and refreshes the deck. The refresh changes the deck only if no later deck edit, session switch or unmount has superseded the save (`deckEditCounterRef`, as for a saved edit). The stage drops that slide's record, closes any box still open on it, and rebuilds the frame from the refreshed deck.
- `failed` (a network error, a 5xx, or 401, 408 or 429, which a later try can pass): the chip shows "Not saved" with a Retry button. Retry sends each slide's failed edits again. When the failed save's record has been rebuilt since, Retry writes each failed box edit into the slide's latest HTML, but only into a box that still holds what it held before the edit (or already holds the edit). An edit whose box an AI turn has reworked or removed is written nowhere, and the viewer shows "Your edit to slide N couldn't be reapplied because the slide changed."
- A save still queued when the user switches decks is not sent, and the viewer says so ("Your edit to slide N wasn't saved because you left the deck.").

**Images in a saved slide.** The deck the viewer edits comes from `GET /slides`, which resolves each `{{image:ID}}` and `{{ds-asset:ID}}` handle to a base64 data URI. Before storing a text save, `ChatService.update_slide` turns each data URI that one of the original slide's handles resolves to back into that handle, so the stored slide, the agent's context and the save points keep the handles.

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
| `frontend/src/components/SlideViewer/SlideStage.tsx` | Renders the single current slide in a sandboxed iframe via `buildSlideDocument`. Handles wheel-paging (threshold + cooldown). Shows prev/next arrow controls and slide position counter. When the viewer makes it editable, it runs in-place text editing: opens and closes text boxes from the bridge's messages, keeps one edit record per slide, sends each save through `onCommitText`, shows the save chip (Saving…, Saved, or Not saved with Retry) and places the format bar. See [In-place text editing](#in-place-text-editing). |
| `frontend/src/components/SlideViewer/FormatBar.tsx` | Floating Bold, Italic, Underline and (in a list) Add bullet buttons over the selection in an open text box. Its mousedown is cancelled, so the slide frame keeps focus. |
| `frontend/src/services/inlineEdit.ts` | Editing model (pure DOM, no React). `annotateEditableUnits` marks the editable text and list units of a slide, `mergeUnitEdit` sanitises one unit's edited HTML into the slide, and `stripEditAnnotations` gives the HTML that is saved. |
| `frontend/src/services/editBridgeProtocol.ts` | The `tellr:edit-*` message types between the edit bridge in the slide frame and the stage, and `parseBridgeMessage`, which accepts only the exact shape of each message. |
| `frontend/src/components/SlideViewer/AskTellr.tsx` | The `✦ Ask Tellr` button over the pointed elements and the one-line input it opens (chip, text field, Send). Presentational: the stage owns the pointed set. See [Pointing and Ask Tellr](#pointing-and-ask-tellr). |
| `frontend/src/services/pointing.ts` | Pointing model (pure DOM, no React). `annotatePointables`, `describePoint`, `pointIdAt`, `chipLabel`, `chipTooltip` and `askPlaceholder`. |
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
