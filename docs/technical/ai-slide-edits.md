# AI Slide Edits

How the assistant changes a slide that already exists, and how the user points it at the part to change. This page covers the server side of Ask Tellr. The browser side (the button, the outlines, the messages) is in [Slide Viewer](slide-viewer.md#pointing-and-ask-tellr).

**Agent decks only.** Nothing here touches the Legacy engine. The browser sends no pointers for a Legacy deck, and the graph only runs for Agent decks.

---

## Two ways an `update` is built

The architect turns a message into an ordered list of Operations (see `CONTEXT.md` and `src/domain/slide_operations.py`). An `update` Operation names a slide and carries its revised spec entry. Two things can follow:

- **Rebuild from the plan.** The builder writes the slide again from its spec entry. This is what an `update` has always done, and what one still does when it carries no instruction.
- **Edit mode.** When the `update` carries a non-blank `instruction` (at most 2000 characters; `slide_operations.py` strips it), the builder is handed the slide as it stands in the deck and the instruction, and edits that slide instead of writing a new one.

An older release whose architect prompt predates `instruction` simply never sets it, so its updates rebuild from the plan. A missing instruction is never an error, and the turn neither fails nor retries because of one.

Deck-level review edits (the instructions a re-review gives a slide it fails) also travel as edit instructions, so those builds are edit mode too.

---

## Edit mode

In `src/services/graph/nodes.py`:

1. `build_branch_payload` adds `edit_instruction` to the slide's branch payload when the plan has one for that position. The slide's HTML does not ride the payload or the checkpoint.
2. `builder_node` reads the slide's row **when its build runs**, not when the architect planned. So a hand edit saved while the request waited in the queue is included. A hand save (`PATCH /api/slides`) is refused with 409 from the moment a turn is sent until it ends, queued time included, because the session lock is taken at send.
3. It hands the builder three extra keys, all three or none: `current_html`, `current_scripts` and `edit_instruction`. `current_html` is the **stored** HTML, with its `{{image:ID}}`, `{{ds-asset:ID}}` and `{{slide:number}}` / `{{slide:count}}` handles intact, never the rendered form. It goes to the builder unframed, as the fixer's `original_html` does. The builder's answer still passes `gate_emitted_html` like any other.
4. If the row is missing or is a placeholder there is no slide to edit, and the position builds from the plan as before. If reading the row fails, the position is placeholded: building from the plan instead could drop the user's hand edits.

The architect never sees slide HTML. Its payload carries only the pointed elements' `label` and `text` (`pointed_elements`), and only when the turn pointed at something and the stage slide resolved.

---

## Pointers

The browser names each pointed element by its **path** and **tag** (`StageElement` in `src/api/schemas/requests.py`: path, lowercase tag, one of eight labels, and text of at most 120 characters). A request carries at most 20, and only an Agent turn whose `stage_slide` has a `slide_id` uses them; otherwise they are dropped.

A path is the dot-joined 0-based **element**-child indices from `<body>`, for example `"0.1.3"`. Text and comment nodes are not counted. Both sides parse the same string, `<!DOCTYPE html><body>` plus the slide's HTML, with a spec parser: `DOMParser` in the browser and `html5lib` on the server (declared in both `pyproject.toml` files). Other parsers build different trees: an implied `<tbody>`, a `<p>` closed by a `<div>` and a leading `<style>` all differ. `tests/fixtures/pointer_paths.json` pins the parity, and the Python resolver and the frontend's path code are both tested against it.

`src/domain/stage_pointers.py` finds the elements again on the stored HTML:

- `mark_pointed_elements` puts `data-tellr-pointed=""` on exactly the pointed elements and returns the body's HTML as html5lib serialises it. It does so only when the pointers are about the row being built (the stage slide's id equals the row's `slide_id`).
- The builder sees the marks only inside `current_html`. After it answers, `strip_pointer_marks` removes every mark from the answer, the safety regenerate's included, so a mark is never stored.
- Each path step is read with `int()`. The request schema admits non-ASCII digits and leading zeros, so path strings are never compared. A malformed or out-of-range path names nothing and never raises.

---

## The two notices

Both are `info` rows in the chat, surfaced while the turn runs.

- **A stale pointer.** If any pointer no longer matches the stored slide (its path is gone, or the element there has another tag), the whole slide is edited from the row's HTML, still told what to change, and the user is told once: *I couldn't find what you pointed at on slide N because the slide had changed, so I treated your request as being about the whole slide.* (`_STALE_POINTER_NOTICE` in `nodes.py`.) This is why a hand edit that moves things between the point and the build degrades to a whole-slide edit and does not fail.
- **A checker fix.** After the builder, a slide still goes through the review and fix stages. When the fixer's change lands on a slide whose build had an edit instruction, and the fixer gave a non-blank `change_summary`, the user is told: *While making your change to slide N, I also fixed this: SUMMARY.* (`_CHECKER_FIX_NOTICE`, in `fix_reviewer_node`.) It is not shown for a slide rebuilt with no edit instruction, for a blank summary, or when delivering the fix failed. An instructed slide that had to build from the plan (its stored row was missing or a placeholder) still shows it.

`N` is the slide's 1-based position.

---

## The chip

The server stores `{"pointed": {"slide_number": n, "labels": [...], "names": [...]}}` in the user row's metadata, one label and one name per element, in request order; `names` is left out when no element has one (and older rows have none). An element's `name` is its first line of words (a card's heading, a list's first item), cut at 32 characters. It is for the chip alone: the route drops it before the elements seed the graph, so the architect still reads `label` and `text` only, and both are scanned for injection patterns. The chat shows the chip as `Slide n · “name”` (the label for a nameless chart, image or shape) or `Slide n · k items`, with every element by name in its hover text. `/chat/poll` events do not carry it, so the browser builds the live row itself and reads the stored metadata after a reload.

---

## Hand edits

On an Agent deck the user can also move, resize, recolour, add, duplicate and delete boxes on the stage (see [Hand layout](slide-viewer.md#hand-layout)). The owner's rule is that hand edits are **untouchable by the AI, but the reviewers can still say what they think**: no pass of the graph may undo or rewrite one, and a reviewer may still comment on one.

**The markers.** A hand edit is recognisable in the stored HTML by two attributes (`src/domain/hand_edits.py`, mirrored from `frontend/src/services/handLayout.ts`; `tests/unit/test_hand_edit_conformance.py` pins `HAND_ATTR`, `HAND_MADE_ATTR`, `HAND_EDIT_PREFIX` and `HAND_PROPERTIES` against the TypeScript):
- `data-tellr-hand="translate width …"` on a deck element lists the inline-style properties the user set (`HAND_PROPERTIES`: `translate`, `width`, `height`, `margin-right`, `margin-bottom`, `flex`, `max-width`, `background-color`, `border-color`, `border-width`, `border-style`, `position`, `left`, `top`, `z-index`, `isolation`).
- `data-tellr-hand-made="text|box|copy|spacer"` marks an element the user created. A spacer is the invisible placeholder a delete leaves in flow (`visibility: hidden`, the deleted element's own tag and class, no children).

**The signature.** `hand_edit_signature(html)` is what "unchanged" means. `keeps_hand_edits(before, after)` is signature equality.
- A `data-tellr-hand` element counts as its tag plus, for each property its marker names (split on HTML ASCII whitespace, de-duplicated, sorted), the **last** inline declaration's value (trimmed, whitespace collapsed, ASCII lower-cased) or "absent". Its text, class, children and unlisted declarations do not count, so a builder that rewords a moved card keeps it, and one that drops the hand declaration but leaves the marker does not.
- A `data-tellr-hand-made` element counts as its whole canonical subtree (outermost only). Attribute order, re-indentation, whitespace inside attribute values and comments do not count; any text, child, attribute value or declaration does (`box-sizing`, `margin` and `visibility` included). Text is not trimmed.
- A candidate that **adds** a marker or a hand-made element is not "kept" either. Values are never validated here, because a spacer's `0px` is outside the TypeScript validator's range by design. It never raises, and its walks are iterative.
- The style text is read the way the stage writes it: split on `;` outside parentheses and quotes, with no backslash or comment handling, ASCII case-insensitive names.

**The prefix and the routing.** A reviewer finding about a hand edit starts with `HAND_EDIT_PREFIX`, `Hand edit: ` (`is_hand_edit_message` is an exact, case-sensitive `startswith`; `is_hand_edit_finding` applies it to a finding). Such a finding is shown to the user and never acted on:
- `build_reviewer_node` opens no fix for it; it is stored open, and a review with only hand-edit findings lands through the no-fix path as `surfaced`. A fix's `finding` is the first non-hand finding.
- `rereview_committed_slides` never counts it as failing (neither the `objective` arm nor the criterion arm of the test) but still surfaces it.
- `_review_edit_instructions` leaves its message out of the revise instruction it joins, so a hand edit never earns a revise.
- `fix_reviewer_node`'s `still_open` ignores it, and a winning fix never marks it `fixed`.

**The fixer guard.** After `strip_inter_tag_escapes`, a fixer candidate that fails `keeps_hand_edits(original_html, html)` becomes the whole original: `html`, `scripts`, speaker notes and talk track from the `fixed` entry's `original_*` fields, `changed` false and `change_summary` empty. One WARNING, `hand_edit_guard: the fix at position N changed a hand edit; keeping the original`, is logged (no slide content). The fix reviewer still judges the restored original. If it reports the finding again, the slide lands as the original with its finding open; if it no longer reports it, the finding is marked `fixed` although nothing changed. The guard needs no prompt, so it protects hand edits from the fixer on every install.

**The prompt rules.** Two Agent Definitions carry hand-edit rules, promoted into the Graph Version 1 manifest through `evals.harness.promote`:
- **Builder.** Three bullets in EDIT MODE: keep hand-marked properties, hand-made elements and both markers unless the instruction is about them; a `Revise this slide so it no longer fails review:` instruction is never about them; a spacer is an empty placeholder, not content.
- **Fixer.** A `HAND EDITS:` block of its own, before DECK STYLE (outside it, because that block says to skip every rule when the payload has no `deck_style`): never change a hand edit; the inline-colour rule does not apply to one; a finding only a hand edit could fix is answered with the original unchanged.

The configs are `evals/configs/{builder,fixer}/hand-edits.{yaml,md}`, scored by `hand_edits_kept` (builder and fixer) and `hand_edit_attribution` (build reviewer); see `evals/README.md`.

**Interim: nothing writes the prefix yet.** The build reviewer's hand-edit prompt (`evals/configs/build_reviewer/hand-edits.md`) is measured but not promoted: the packaged build reviewer is on protected assembly v1, and changing its prompt needs a deliberate migration, so `build_reviewer.py` is unchanged. Until that is decided no finding carries `Hand edit: `, and the routing above is dormant in production. A hand-set fill that trips a `rogue_colour` finding still reaches the fixer. What keeps hand edits intact meanwhile:
- **The fixer:** the fixer guard (any fix that touches a hand edit is discarded), plus the fixer's own rules.
- **A revise:** only the builder's prompt rules.
- **A deck re-review:** nothing. `rereview_committed_slides` (`nodes.py`) still counts an unprefixed hand-fill `rogue_colour` as a failing objective finding. With build intent, a deck-level change then rebuilds that slide from the plan and its hand edits are lost. With edit intent the slide gets a `Revise this slide so it no longer fails review:` instruction, and only the builder's prompt protects the hand edits.

**Where a hand edit meets a turn.** A hand save (`PATCH /api/slides`) is refused with 409 while a turn runs, so the builder reads the stored HTML, hand edits and markers included, as for any edit. A hand edit saved after a version is folded into the latest save point (see [Save Points / Versioning](save-points-versioning.md)), so rolling back the next generation lands on it with the hand edits intact.

---

## How a prompt change ships

The edit-mode instructions live in the architect's and builder's Agent Definitions, so changing what they say is a prompt change, not a code change alone. The path:

1. **Measure it.** Change a candidate prompt and compare it with the eval harness, under the discipline in `.claude/skills/optimise-agent-prompt/SKILL.md` and `evals/README.md` (train and held-out splits, a spend cap, no edits to cases, judges or scorers).
2. **Promote it.** `python -m evals.harness.promote --config ROLE=PATH` rewrites the v1 manifest (`src/services/agent_definition_manifest_v1.py`) and the content-hash pins in the tests. `promote` does not edit `src/core/skills/<role>.py`; keep its `INSTRUCTIONS` in step.
3. **Release it.** The manifest ships in the packaged app. On startup `ship_packaged_graph_configuration` publishes it as the next Graph Version when nobody has hand-edited a role, and otherwise inserts it for an admin to adopt. See "Prompt shipping" in [Backend Overview](backend-overview.md).
4. **Adopt it where a person owns the live graph.** A dev-loop app forks prod's releases, so after each redeploy the shipped revision has to be adopted on it before the new prompt is live there. The Adopt action is on the Agent Definitions page.

Until a release carries the new prompt, an existing install keeps its persisted prompts: it gets the code path (pointers, edit mode, the notices) at once but its architect never sets `instruction`, so its updates rebuild from the plan.

A new Graph Version does not move existing conversations. Each conversation keeps the Graph Version it was pinned to (`src/services/conversation_pins.py`); **Start latest** opens a new conversation on the active version and leaves the old one as it is. So every conversation that existed before the edit-mode prompts shipped still runs the older prompts.

- **Ask Tellr is shown only on a conversation on the active Graph Version.** `AppLayout` passes the viewer no `onAskTellr` when SessionContext's `isGraphVersionOlder` is true, as it does for a read-only or Legacy deck. On an older conversation, pointing would send pointers to an architect that never sets `instruction`, and the pointed slide would be rebuilt from its plan. The Graph Version status above the chat already tells the user the conversation is on an older version.
- **Known limit: deck-level review fixes on an older conversation.** The server does not check the pinned version. On an edit turn in an older conversation, a slide the deck-level re-review fails still gets a revise instruction, so its builder is handed the stored slide (`current_html`, `current_scripts`) and `edit_instruction` under that release's builder prompt, which predates edit mode. The builder's answer still goes through the per-slide review and fix like any other build.

---

## Cross-references

- [Slide Viewer](slide-viewer.md) — pointing and Ask Tellr in the browser, and [hand layout](slide-viewer.md#hand-layout)
- [Architect stage context](architect-stage-context.md) — the Stage Slide the architect is told about
- [Backend Overview](backend-overview.md) — prompt shipping and rollout
- `evals/README.md` — the eval harness and promotion
