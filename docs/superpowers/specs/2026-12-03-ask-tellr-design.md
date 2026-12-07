# Ask Tellr: point at part of a slide and ask the AI, with AI edits that start from the slide as it stands — design

**Date:** 2026-12-03
**Status:** design, awaiting owner review.
**Branch:** `feat/ask-tellr`
**Follows:** in-place text editing (PR #402, `docs/superpowers/specs/2026-12-02-inline-text-editing-design.md`).
**Mockup:** `~/tellr-loop/element-edit/.superpowers/brainstorm/47231-1796315689/content/ask-tellr-flow.html`
(three steps on a real slide; the owner said "this is spot on").

Throughout, **(owner)** marks a decision the owner made in the design conversation and
**(my call)** marks one the author made and the owner has not yet confirmed.

---

## 1. Intent

The conversation started from a wish to move, resize, recolour and add boxes on a slide by hand.
The owner's example: a slide whose content is right but sits in the top half, where they want to
⌘-click three boxes and drag them down. Recon showed that hand layout edits would not survive the
AI: **in Agent mode, when the AI changes a slide it rebuilds it from the deck plan and never sees
the slide's current HTML.** The builder's model payload (`_BUILDER_MODEL_PAYLOAD_KEYS`,
`src/services/graph/nodes.py:6662`) has no slide HTML, and the architect sees the plan
(`current_deck_spec`), never the slides (`nodes.py:8033`: "The builder and the fixer receive
none"). A reword "works" today only because the brief carries the wording and the look is the
same; the rest of the slide can drift, and any hand edit not folded back into the plan is lost.

The owner wants the AI to know what is on a slide, and wants to improve on what Legacy mode did
(Legacy put the selected slides' HTML into the main chat, `src/core/prompt_modules.py:209`). The
model is Genie Slides' "edit this element": point at part of a slide and talk to the AI about it.

So the work splits in two, in this order (owner agreed):

1. **This design — Ask Tellr, and AI edits that start from the slide as it stands.**
2. **Later — hand moving, resizing, recolouring and adding boxes.** It builds on (1): only once
   AI edits start from the current slide do hand layout edits survive them.

## 2. Goals

1. **Point at anything on a slide and ask about it.** (owner) Text, a box around text, an image,
   an icon, an arrow, a chart ("I don't like this visualisation"). Clicking text points at the
   text; clicking the box around it points at the box. (owner) The pointer does not need to be
   exact: the builder sees the whole slide and reads the request with it, so "make this box red"
   with the text selected means the box around it. (owner)
2. **Several things at once.** ⌘-click (Ctrl-click off macOS) adds to what is pointed at, then
   one request covers them all ("make these the same height"). (owner)
3. **The interaction extends the text editor** (owner, as in the mockup):
   - One click on text puts the cursor in it, exactly as today, and a small **"✦ Ask Tellr"**
     button appears just under the element. (owner) A button rather than an open text field, so
     it covers less of the slide. (my call, shown in the mockup, owner said "spot on")
   - Clicking the button opens a one-line box tagged with what is pointed at ("Title"), where the
     user types the request and sends it.
   - Selecting text (double-click a word, or drag) brings up the existing format bar above it, as
     today. The Ask Tellr button stays where it is. (my call, shown in the mockup)
   - Clicking a non-text element (a box's own area, an image, a chart, an icon, an arrow) gives it
     an outline and the Ask Tellr button, with no cursor.
4. **The request is an ordinary chat turn.** Once sent, it appears in the chat pane like any
   message, with a chip naming what was pointed at ("Slide 3 · Title", "Slide 3 · 3 items"), and
   the turn runs as usual. (my call, shown in the mockup)
5. **Every AI change to an existing slide starts from the slide as it stands.** (owner) This holds
   whether or not anything was pointed at, so "reword slide 3's title" typed in the chat works the
   same way. A slide is rebuilt from scratch from the plan only when the user asks for that ("redo
   this slide completely"). (owner) Layout changes on an existing slide ("split the bullets into
   two columns", "make this more visual") are edits too, not rebuilds, and a request across
   several slides ("make all the titles shorter") is one edit per slide. (my reading of the
   owner's rule)
6. **A pointed request changes only what it is about.** Point at the title and say "make this
   shorter": only the title changes. Everything else on the slide stays as it was, even where the
   AI thinks it could do better. (owner) An unpointed request ("make slide 3 more visual") may
   change what that request needs and leaves alone what it did not cover. (my call, owner said
   lgtm)
7. **The checker still fixes real problems anywhere on the slide**, such as text spilling out of a
   box, even on a pointed request. (owner — "I think fix") When it changes something outside what
   was asked about, the user is told what it fixed. (my call)
8. **The slide's HTML goes to the builder, never to the architect.** (owner) This is the
   improvement on Legacy. The architect sees the user's words, which slide, and which elements
   were pointed at (a short label, below), and writes a short instruction for the change. The
   builder gets that instruction, the current slide with the pointed elements marked, and the
   slide's plan entry, and returns the whole slide through the existing replace-a-slide path.
   (owner, with the instruction field as my call — owner said lgtm)
9. **The plan keeps describing the slides.** The architect still updates the slide's plan entry so
   it describes the slide after the change, as an update operation does today: it starts from the
   slide's current entry and revises only what the user asked for (architect prompt, EDITING).
   Because goal 6 leaves the rest of the slide unchanged, the rest of the entry still describes it.
   Hand edits keep reaching the plan only through `spec_sync` from the slide routes; its placement
   rule does not change and no new re-describe trigger is added. Checker fixes are not written
   back into the plan. (my call)

## 3. Non-goals

- **Hand moving, resizing, recolouring or adding boxes.** That is project two.
- **A faster path for small fixes.** The full loop (plan, build, per-slide checker, deck review)
  stays as it is. Skipping the review was considered and rejected: it risks the AI changing
  something unchecked, and Ask Tellr is for changes easier to say than do, not for speed. (owner)
- **Deck-wide style or design-system switches.** These change layouts as well as colours, so they
  keep rebuilding every slide from scratch and hand edits do not survive them; "it's effectively a
  new deck". (owner)
- **Sending one element in and getting one element back.** Considered by the owner and dropped in
  favour of whole slide in, whole slide out, which reuses the existing slide-replace path. (owner)
- **Legacy decks.** Legacy generation is frozen. Legacy decks keep the text editor but show no Ask
  Tellr button, and their AI edits are unchanged. (my call, from the standing freeze)
- **Read-only viewers.** No button, as with text editing. (my call)
- **While a turn is running.** The button is hidden, as text editing is. (my call)
- **Insert and replace operations.** New slides and "split this into two" keep building from the
  plan as today. (my call; the builder may pass the current slide as a reference to a replace if
  it measurably helps)
- **Pointing from MCP callers.** MCP `edit_deck` requests get goal 5 because they run through the
  same graph, but they cannot point at elements. (my call)

## 4. Anti-goals (would make this a failure even if it technically works)

All six were proposed by the author and accepted by the owner ("these are all good").

- **The AI changes things nobody asked for.** Point at the title, and the subtitle is reworded or
  a box moves with no word to the user. Checker fixes are fine, if the user is told.
- **Hand edits disappear.** An ordinary AI edit throws away wording the user retyped (and, once
  project two exists, a box they moved).
- **Slides decay with repeated edits.** After five Ask Tellr edits the slide has drifted from the
  deck's style, like a photocopy of a photocopy.
- **The text editor gets worse.** One click must still put the cursor straight into the text. The
  Ask Tellr button must not get in the way of typing, selecting, or paging. The focus and paging
  invariants in `docs/technical/slide-viewer.md` hold exactly as PR #402 left them.
- **Slide HTML leaks into the architect's context** (its payload or its chat history).
- **The plan and the slides drift apart**, so later requests are planned from a wrong picture.

## 5. How it fits the current system

What exists today, for the builder to start from:

- **Text editor (PR #402).** `frontend/src/services/inlineEdit.ts` annotates the stored slide HTML
  with document-order ids (`data-tellr-edit`) before rendering; the trusted edit bridge in
  `frontend/src/services/slideDocument.ts` runs in the sandboxed stage iframe and talks to the
  stage over `tellr:edit-*` postMessages (`frontend/src/services/editBridgeProtocol.ts`, strict
  parse; the slide's own scripts share the frame and can post too). The format bar is
  `frontend/src/components/SlideViewer/FormatBar.tsx`, the stage `SlideStage.tsx`. Pointing is a
  new kind of unit or a new message family in this same bridge; the same security rules apply
  (messages from the stage iframe's own `contentWindow` only, content treated as untrusted).
- **Chat request.** The chat call already carries `stage_slide` (`{slide_number, slide_id}`,
  `frontend/src/types/slide.ts:158`, `src/api/schemas/requests.py`), resolved for the architect by
  `resolve_stage_slide` (`src/domain/slide_numbering.py`). The pointed elements are a new optional
  field beside it.
- **Architect.** Edits are `operations` (`src/domain/slide_operations.py`); an `update` carries a
  full `SlideContent` and today means "rebuilt in place" (`src/core/skills/architect.py`, EDITING).
  The prompt's STAGE SLIDE block is where pointed elements are explained.
- **Builder.** `build_branch_payload` (`nodes.py` ~2100) builds the payload from the plan; the
  model sees only `_BUILDER_MODEL_PAYLOAD_KEYS`. The per-role key sets are pinned in
  `src/services/agent_model_payload.py` and `tests/fixtures/model_payload_keys.py`.
- **Checker.** The build reviewer and fixer already work on a slide's HTML; the fixer returns a
  `change_summary` (`nodes.py` ~7300). The deck-level review can rebuild failing slides; under goal
  5 those rebuilds also start from the slide as it stands.
- **Hand-edit plan sync.** `src/services/spec_sync.py` re-describes the plan after a hand edit
  through the slide routes. It keeps working; goal 5 does not replace it.

## 6. Constraints

- **Security.** The current slide's HTML is untrusted input (it can hold data from Genie, MCP tools
  and other sources). The builder receiving its own slide to edit is the same case as the fixer
  receiving `original_html`: see `spotlight_prior_slides` in `src/utils/graph_safety.py` for the
  call-site boundary (SDR-4437 F-TM-12) and follow the fixer's precedent. Builder output still
  goes through `gate_emitted_html` (AISEC-248). The architect's element label is user-visible
  slide text, kept short.
- **Architect sees a label, not markup.** Each pointed element reaches the architect as a short
  human label: its kind ("Title", "Text", "Box", "Chart", "Image", "Icon", "Arrow") and a short
  excerpt of its text where it has any (my call: about 80 characters). Never its HTML.
- **Image and brand-asset handles.** The stored slide carries `{{image:ID}}` and `{{ds-asset:ID}}`
  handles; the builder must edit the stored HTML (handles intact), not a rendered copy with base64
  in place of handles. PR #402's review hit exactly this (F1, fixed in `update_slide`).
- **Pointer resolution.** The frontend points at elements of the slide version it shows. If the
  slide has changed by the time the request runs and a pointer no longer resolves, the request
  proceeds as an unpointed request on that slide and the user is told. (my call)
- **When the slide is read.** The builder reads the stored slide when its build runs, not when the
  request is sent, so a hand edit saved while the request waited in the queue is included. Hand
  saves are already refused while a turn is running (409 on the session lock). The builder must
  check the window between send and build start (chat jobs can queue, PR #391) and make sure the
  whole-slide replace never overwrites a hand edit committed after the build read the slide,
  using the existing version check. (my call)
- **Prompts are measured, not guessed.** The builder and architect prompt changes go through the
  offline eval harness in `evals/` (see the `optimise-agent-prompt` skill: train/held-out split,
  spend cap). The edit cases must measure goal 6 directly: parse the slide before and after and
  compare the trees outside the pointed elements. The eval scores the builder's output alone, with
  the checker not in the loop, so checker fixes cannot be confused with builder edits. The bar is
  exact equality of the parsed trees outside the pointed elements (whitespace-normalised) on every
  held-out case. One case runs five pointed edits on a slide in sequence and applies the same bar
  after each one: that is the test for the "slides decay" anti-goal. The plan proposes a spend
  cap and the case count for the owner to approve at plan review. (my call)
- **MCP callers.** Goal 5 changes what an MCP `edit_deck` produces, not its interface: no request
  or response field changes. It is covered by the PR's What's new section, with no separate notice
  to callers. (my call)
- **Cost.** The builder's input grows by the slide's HTML on every update (typically tens of KB).
  Record the measured token change in the PR.
- **Tellr conventions.** Agent mode only; the Legacy engine is not touched. Per-worktree uv venv;
  deploy only to a `devloop` instance.

## 7. What success looks like

- On a real deck, pointing at a title and asking "make this shorter" changes only the title (plus
  any checker fix the user is told about).
- Reword a slide's body text by hand, then ask the AI in the chat to change that slide's title:
  the hand-written body text is still there afterwards.
- No architect payload or architect chat history contains slide HTML (a test pins this, as the
  payload key sets are pinned today).
- Every existing text-editing test passes unchanged, and paging, focus and Escape behave as PR
  #402 left them.
- The eval cases for edit-from-current pass, including "only the pointed elements changed".

## 8. Left to the builder

- How the builder knows to edit rather than rebuild: an instruction field on `update`, a flag, or
  a new operation kind. The architect decides edit vs rebuild from the user's words; edit is the
  default.
- How pointed elements are identified and carried (an id path computed on the stored HTML, like
  the editor's document-order ids, or something else), and how they are marked in the HTML the
  builder sees.
- Which elements count as pointable beyond text, and how a click on a box's own area is told
  apart from a click on its text. The slide wrapper itself is never pointable.
- Hover outlines for non-text elements, how ⌘-click interacts with an open text box, and what
  Escape does at each step, within the focus invariants.
- How the label is derived ("Title" vs "Text") and the exact chip wording.
- How the "checker fixed something else" message is shown.
- Whether the builder edits through the existing builder role with a new mode, or a separate
  role modelled on the fixer.
