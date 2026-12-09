# Tellr

Tellr creates and edits slide decks through a versioned agent graph. This glossary
names the graph-configuration concepts that must remain distinct in product language,
code, and persistence.

## Language

**Agent Definition**:
The versioned instructions, model settings, output-schema overlay, and prompt-assembly rules for one model-driven graph role.
_Avoid_: Agent config, prompt config, skill config

**Graph Node**:
A named role in the execution graph. A Graph Node may use an Agent Definition or may be deterministic, as Foreman is.
_Avoid_: Agent, when the node does not invoke a model

**Graph Draft**:
The single shared, mutable candidate assembled from edits to one or more Agent Definitions.
_Avoid_: Draft release, unpublished release

**Graph Release**:
An immutable published set containing the exact Agent Definition revision used by every model-driven Graph Node.
_Avoid_: Prompt release, agent release

**Graph Version**:
The human-facing, monotonically increasing ordinal assigned to a Graph Release.
_Avoid_: Database ID, Agent Definition revision

**Conversation Pin**:
The Graph Release selected when a conversation is created and retained for that conversation's lifetime. It is selected for Agent-mode decks only. Legacy-mode decks have none.
_Avoid_: Current version, latest version

**Deck Mode**: which engine a deck's conversation runs on, **Agent mode** (the LangGraph agent) or
**Legacy mode**. It is chosen with the deck's first message and fixed for the deck's lifetime after
that. Duplicates inherit it, and collaborators share the owner's. *Avoid, in UI copy and docs:*
engine mode, graph/monolith, "USE LEGACY MODE". (`engine_mode` stays as an internal job-payload
field.)

**Agent Test Case**:
A named, versioned synthetic input and assembly context for exercising one Agent Definition in isolation.
_Avoid_: Graph test, evaluation dataset

**Agent Test Run**:
The immutable result of executing one Agent Test Case against one exact Agent Definition hash.
_Avoid_: Graph run, conversation turn

**Rollback**:
Publication of a new Graph Release whose definitions restore a selected historical Graph Release.
_Avoid_: Reopen, revert in place

**Slide Number**:
The 1-based number a user sees and says. It is the slide's place in presentation order among the deck's current slides, and it changes when a slide before it is inserted, deleted or moved.
_Avoid_: Position, index

**Slide Position**:
The 0-based identity of a slide: `SlideSpec.position` and the slide row's `position`. `target_positions` and builder briefs are keyed on it. Routes keep it contiguous from 0, but the graph maps Slide Numbers through `src/domain/slide_numbering.py` instead of assuming that.
_Avoid_: Slide number, list index

**Slide Reference**:
A phrase naming existing slides by number or ordinal ("slide 2", "slides 4-6", "the last slide"). `src/domain/slide_numbering.py` resolves it to Slide Positions before the architect runs. It does not decide the intent, and an indefinite ordinal ("a final slide") is not one.
_Avoid_: Slide context (the monolith's UI selection)

**Stage Slide**:
The slide the viewer had on stage when the user sent an Agent-mode message, captured at send time as its Slide Number and stable slide id. It is scoped to that one turn. `src/domain/slide_numbering.py` resolves it against this deck's current slides: a supplied id must match exactly one slide, and a deleted, duplicated or foreign id is no Stage Slide (it never falls back to the number). The architect sees only the slide's current Slide Number and Slide Position, as context: "this slide" and an edit that names no slide mean it, a Slide Reference or a deck-wide request wins for the slides it names (in "move this slide after slide 5", "this slide" is still the Stage Slide and slide 5 is the anchor), and it never sets the edit's targets.
_Avoid_: Selection, slide context

See [stage-context exposure trade-off](docs/technical/architect-stage-context.md) for the current default and the future on-demand-tool alternative.

**Ask Tellr**:
The way a user points at parts of the slide on the stage and asks Tellr to change them: click an element (⌘/Ctrl-click for several), press `✦ Ask Tellr` and type. It sends an ordinary Agent-mode chat turn that also carries the Pointed Elements, and shows a chip naming what was pointed at (`Slide 4 · “Drukhari”`) on the user's message. It is offered only on an editable stage of an Agent-mode deck. The change is made by the builder editing the slide's stored HTML, and the architect never sees that HTML. See [AI slide edits](docs/technical/ai-slide-edits.md).
_Avoid_: Slide selection, slide context (the monolith's UI selection)

**Pointed element**:
One part of the stage slide the user pointed at, sent as `{ path, tag, label, text }`. The `path` is the dot-joined 0-based element-child indices from `<body>`, in the tree html5lib and the browser both build from `<!DOCTYPE html><body>` plus the slide's HTML, and the `tag` must match the element found there. The `label` is `Title`, `Text`, `List`, `Table`, `Chart`, `Image`, `Shape` or `Box`, and `text` is at most 80 characters (code points), with `…` added when it was cut. A request carries at most 20. When the stored slide no longer holds an element at that path with that tag, the pointer is stale and the whole slide is edited instead.
_Avoid_: Selection, target (an Operation's target is a Slide Position)

**Hand edit**:
A change the user made by hand on the stage of an Agent deck: moving, resizing, recolouring, adding, duplicating or deleting a box. The stored HTML records it in two attributes, `data-tellr-hand` (the inline-style properties the user set on a deck element) and `data-tellr-hand-made` (an element the user created). No pass of the graph may change one unless the user's instruction is about it: the fixer's result is discarded when it does (`keeps_hand_edits`), and the builder is told to keep them. A reviewer may still comment on one, with a finding that starts `Hand edit: `; such a finding is shown and never acted on (no reviewer prompt writes the prefix yet, so until one does a deck re-review can still fail a slide on a hand fill's colour and rebuild it; see AI slide edits). Hand edits fold into the latest save point and make no version of their own. See [AI slide edits](docs/technical/ai-slide-edits.md) and [Slide Viewer](docs/technical/slide-viewer.md).
_Avoid_: Manual edit, user edit, override

**Hand-made element**:
An element the user created on the stage, marked `data-tellr-hand-made` with its kind: `text` or `box` (from Add text box and Add box), `copy` (from Duplicate) or `spacer`. Its whole subtree is protected as a hand edit. A text box, box or copy is positioned freely (`position: absolute`) and pushes nothing aside; a spacer stays in flow, holding a deleted element's place.
_Avoid_: Added element, custom box

**Spacer**:
The invisible, empty, hand-made element a delete leaves in place of an element in flow, so nothing around it moves. It keeps the deleted element's own tag and `class` (so a table row stays a row and a list item stays an item), is `visibility: hidden` and `aria-hidden`, holds the deleted element's footprint, and is never pointable, never read as content and never exported as a shape. An element that was not in flow (a hand-made one) leaves none.
_Avoid_: Placeholder, gap, Pending Slide

**Layout selection**:
The Pointed elements the user chose by a layout gesture (a drag, a selection rectangle, a ⌘/Ctrl/Shift-click, or a click on a non-text element) rather than by clicking text. It arms the arrow keys to nudge the selection instead of paging, shows the selection bar (and resize handles for one element), and lasts until Escape or an empty click clears it. A text click leaves the same Pointed elements for Ask Tellr but does not arm.
_Avoid_: Selection (alone: the monolith's UI selection), armed set

**Edit instruction**:
The `instruction` of an `update` Operation: what to change in the slide, in the user's words. When it is present and non-blank, the builder edits the slide from its stored HTML instead of rebuilding it from the plan. An `update` without one rebuilds from the plan, as releases written before it do.
_Avoid_: Brief (the plan's description of a slide), prompt

**Slide Insertion**:
An edit whose revised spec has more slides than the deck. New slides go where the user asked, later slides take a higher Slide Position and Slide Number (by the number of slides inserted before them) but keep their identity and records, and only new and revised slides are built. `architect_node` derives it from the edit's insert and replace Operations, or, for an edit with no Operations, by aligning the revised spec to the current one (`src/domain/slide_alignment.py`) and refusing when the alignment is ambiguous. It never uses the model's targets.
_Avoid_: Add intent, build

**Operation**:
One step of an architect edit: `insert`, `update`, `delete`, `replace` or `move`, naming Slide Positions of the deck as it was before the message. The architect returns an ordered list of them and `src/domain/slide_operations.py` checks the whole list and composes the new deck, so the edit lands whole or not at all. Only inserted, updated and replaced slides are built.
_Avoid_: Tool call, step

**Replace**:
The Operation "slide N becomes these M slides" (expand, split). The first new slide takes over the old slide's row and is rebuilt; the rest are new slides directly after it.
_Avoid_: Delete and insert

**Move**:
The Operation that puts an existing slide directly after another (or at the start). It is a database change: the slide keeps its HTML, identity and records, is not rebuilt, and its spec entry moves with it.
_Avoid_: Reorder (the slide panel's own action)

**Rejected Edit**:
An edit whose Operations or composed spec failed a check. Nothing is applied. The architect is asked once more with `rejected_edit` naming its answer and the problems, and if that fails too the user gets a sentence naming them. The refusal is saved with its problems, and next turn the architect is told by a system note that the edit was not applied and why.
_Avoid_: Failed edit (a build or a write that failed after the plan was accepted)

**Pending Slide**:
The placeholder row an insertion commits at a new Slide Position until its slide lands. It reads "New slide — not built yet." If the build fails it becomes the failed placeholder.
_Avoid_: Blank slide

**Blank Slide**:
A slide a person inserts by hand. Its HTML is the deck's own frame: the most common root-to-`.slide` wrapper chain among the deck's slides, with only `class`, `data-label` and `style` kept and no content (the bare `<div class="slide"></div>` when no slide offers a usable frame). Its spec entry has no purpose and no brief. The architect fills it when asked; no turn builds, re-reviews or re-describes it otherwise.
_Avoid_: Pending Slide, empty slide

**Deck Spec**:
The definition of a presentation (`DeckSpec`), written by the architect: audience, purpose, argument, call to action, narrative arc, design contract, resolved data, deck style and one slide spec per slide. It is meant to be complete: another agent given only the spec should build a similar presentation. Every slide is built from it. People read it in the Spec view and change it only through the conversation. Legacy-mode and older decks have none.
_Avoid_: Plan, outline

**Deck style**:
The architect-authored CSS and component catalogue that gives a deck its own look on top of the brand (`DeckSpec.deck_style`). Its classes all start `dk-`. It is sanitised before it is saved, sits after the template in `deck.css`, and is handed to builders, fixers and reviewers. It adds pieces (code block, badge, callout) and never restyles the brand's tokens, fonts or template classes. An older deck has none.
_Avoid_: Theme, house style

**Page tokens**:
The text `{{slide:number}}` and `{{slide:count}}` in a graph slide's footer. The stored HTML keeps them. Every reader (UI, exports, MCP, thumbnails) swaps each for a `data-tellr-slide` span holding the slide's Slide Number and the deck's slide count, and each save turns such spans back into tokens, so numbers stay right after inserts, deletes and moves. Only deck-style decks carry them; the cover has none.
_Avoid_: Page number field, placeholder

**Look**:
A slide's own recipe for the deck style (`SlideSpec.look`): a sentence naming the pieces it uses and how they are composed. The builder follows it; a slide without one is built as before.
_Avoid_: Layout, style

