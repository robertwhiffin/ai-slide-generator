"""Turn-scoped state contract for the LangGraph deck-generation graph.

This module is the single source of truth for every key the graph reads and
writes.  Every key written by two or more concurrent branches MUST carry a
reducer; every single-writer key carries none.  The runtime silently drops
undeclared keys — ``GraphState`` is exhaustive.

Turn-scoping
------------
Most mutable keys are turn-scoped: each value is wrapped in
``{"turn": turn_id, "vals": value}``.  The reducers below discard the
accumulated value whenever the incoming ``turn_id`` differs from the stored one,
so turn 2 starts fresh even though the LangGraph checkpointer carries all of
turn 1's state forward.

``scoped_vals`` is the READ side of the same mechanism.  It checks the
wrapper's turn against ``state["turn_id"]`` BEFORE any reducer fires.  Without
that check, turn 2 reads turn 1's ``landed_positions``,
``next_dispatch_batch`` returns ``[]``, ``all_positions_committed`` is true,
and the graph goes straight to deck review having built NOTHING.

Tombstone hazard (``has_pending_fix``, ``stalled_positions``)
-------------------------------------------------------------
``turn_scoped_merge`` cannot delete a key: it can only set a value to ``None``
as a tombstone.  Two callers depend on this:

  ``has_pending_fix`` (implemented here) — must check for non-None values, not
  dict truthiness.  ``bool({0: None})`` is ``True``; routing on that loops the
  graph forever until ``GraphRecursionError``.

  ``stalled_positions`` (implemented in ``src/services/foreman_service.py``) —
  must skip ``None`` timestamps in ``dispatched_at`` for the same reason.  A
  dispatched position whose builder completed carries ``{position: None}``, not
  an absent key.
"""

from __future__ import annotations

import operator
from typing import Annotated, Any, Optional, TypedDict

from src.domain.deck_spec import DeckSpec
from src.domain.finding import Finding


def scoped(turn_id: str, value: Any) -> dict:
    """Wrap a value with the turn it belongs to.

    Returns ``{"turn": turn_id, "vals": value}``.  Pass this to every
    turn-scoped key write; the three reducers below recognise the wrapper.
    """
    return {"turn": turn_id, "vals": value}


# Per-key empty values for every key read through scoped_vals.
# This is a CLOSED mapping, never a suffix heuristic.  A heuristic returning
# {} for anything not ending in "positions" would hand emitted_style_blocks'
# list reducer a dict — survivable only by accident (round-3 finding 24).
_EMPTY_FOR: dict[str, Any] = {
    # False, not None: describe_only gates a destructive branch, so the value a
    # turn with no flag reads must be the SAFE-TO-BUILD one, and it must be a
    # bool so `if scoped_vals(...)` cannot be accidentally truthy.
    "describe_only":        False,
    # None, not {}: "no slide on stage" — the raw viewer snapshot or nothing.
    "stage_slide":          None,
    # None, not []: "nothing pointed at" — the element dicts or nothing.
    "stage_elements":       None,
    # {}: no slide is edited from its stored HTML; every target builds from the plan.
    "edit_instructions":    {},
    "landed_positions":     set(),
    "placeheld_positions":  set(),
    "reviewed_positions":   set(),
    "slides":               {},
    "dispatched_at":        {},
    "fix_map":              {},
    "fixed":                {},
    "emitted_style_blocks": [],
    "foreman_wakes":        [],
    "analyst_figures":      [],
    "analyst_rounds":       [],
    "gateway_usage":        [],
    "gateway_images":       [],
    "generated_images":     [],
    "image_tool_usage":     [],
    # html-it decks (see src/services/htmlit_deck.py). False, not None: the router's
    # html-it branch must read a bool on a turn that set nothing.
    "htmlit_deck":          False,
    "user_request":         "",
    "htmlit_saved":         None,
    "analyst_synthesis":    [],
    "htmlit_changes":       None,
}


def scoped_vals(state: dict, key: str) -> Any:
    """Read a turn-scoped key, discarding a value from a previous turn.

    The turn comparison is HERE, not only in the reducers.  Reducers fire on a
    WRITE, but every foreman read happens BEFORE any write in the turn — so
    without this check turn 2 reads turn 1's landed positions,
    ``next_dispatch_batch`` returns ``[]``, ``all_positions_committed`` is
    true, and the graph goes straight to deck review having built NOTHING.

    Raises ``KeyError`` for any key not in ``_EMPTY_FOR``.  An unknown key is
    a programmer error; silence here would hide it rather than surface it
    early.
    """
    empty = _EMPTY_FOR[key]  # KeyError for unregistered keys — intentional
    wrapper = (state or {}).get(key)
    if not isinstance(wrapper, dict):
        return empty
    if wrapper.get("turn") != (state or {}).get("turn_id"):
        return empty  # stale: value belongs to a previous turn
    return wrapper.get("vals", empty)


# ---------------------------------------------------------------------------
# Turn-scoped reducers
# ---------------------------------------------------------------------------

def turn_scoped_union(a: Any, b: Any) -> Any:
    """Merge two turn-scoped set wrappers; discard on a turn change.

    Within a turn: returns a wrapper whose vals is ``a_vals | b_vals``.
    On a turn change (b carries a different turn): discards a, returns b.
    """
    if not isinstance(a, dict) or not isinstance(b, dict):
        return b
    if a.get("turn") != b.get("turn"):
        # New turn — discard the accumulated value; start fresh from b.
        return b
    return {
        "turn": b["turn"],
        "vals": (a.get("vals") or set()) | (b.get("vals") or set()),
    }


def turn_scoped_merge(a: Any, b: Any) -> Any:
    """Merge two turn-scoped dict wrappers; discard on a turn change.

    Within a turn: returns ``{**a_vals, **b_vals}``.
    On a turn change: discards a, returns b.

    Cannot delete a key — a completed entry is tombstoned as
    ``{key: None}``.  See the tombstone hazard note in the module docstring.
    """
    if not isinstance(a, dict) or not isinstance(b, dict):
        return b
    if a.get("turn") != b.get("turn"):
        return b
    merged = dict(a.get("vals") or {})
    merged.update(b.get("vals") or {})
    return {"turn": b["turn"], "vals": merged}


def turn_scoped_concat(a: Any, b: Any) -> Any:
    """Merge two turn-scoped list wrappers; discard on a turn change.

    Within a turn: returns ``a_vals + b_vals``.
    On a turn change: discards a, returns b.
    """
    if not isinstance(a, dict) or not isinstance(b, dict):
        return b
    if a.get("turn") != b.get("turn"):
        return b
    return {
        "turn": b["turn"],
        "vals": (a.get("vals") or []) + (b.get("vals") or []),
    }


# ---------------------------------------------------------------------------
# GraphState — the exhaustive contract
# ---------------------------------------------------------------------------

class GraphState(TypedDict, total=False):
    """Exhaustive state contract for the deck-generation LangGraph graph.

    Single-writer keys carry NO reducer (a reducer would silently merge where
    the semantics are "replace").  Fan-in keys (written by concurrent branches)
    MUST carry a reducer or the runtime raises
    ``InvalidUpdateError: At key 'x': Can receive only one value per step``.

    Undeclared keys returned by a node are silently dropped.  This is why this
    class is exhaustive: a key omitted here is invisible to every node that
    reads it, causing silent wrong-path behaviour rather than an error.
    """

    # -- single-writer keys (no reducer) ------------------------------------

    # Set once per session by invoke_graph.
    session_id: str

    # Immutable persisted Graph Release selected when the conversation was created.
    graph_release_id: int

    # Set at the start of each turn by invoke_graph.
    turn_id: str

    # Set by invoke_graph from its principal argument or get_current_user().
    # Carried in state AND in build_branch_payload, so a fanned branch writes
    # an author without re-reading a ContextVar (row-write rule under C4).
    initiated_by: str

    # Collaboration provenance for this turn (#262 Task 4).  ``root_session_id``
    # is the session that OWNS the deck and ``actor_session_id`` the session the
    # turn runs as; they differ on a contributor's turn and are equal on the
    # owner's own.  Both are resolved ONCE by invoke_graph, which overwrites
    # whatever the caller seeded — a caller-supplied root or actor is
    # attacker-controlled input, not provenance.
    #
    # Single-writer, NO reducer: invoke_graph is the only writer and writes once,
    # before any node runs, so there is no fan-in and a reducer could only merge
    # where the semantics are "replace".  NOT turn-scoped either: the deck's owner
    # and the session the graph runs as are properties of the thread, not of the
    # turn, and thread_id IS the actor session.
    #
    # Declared here because the runtime silently DROPS undeclared keys, and
    # because build_branch_payload reads them off state to declare them in the
    # slide pipeline's Send payload — a Send-reached node can
    # see nothing else.  Neither selects a release: the actor's persisted pin,
    # loaded by invoke_graph into graph_release_id above, does that.
    root_session_id: str
    actor_session_id: str

    # A slide's own fix target, set by the fixer stage inside its pipeline's
    # slide-local state, which keeps it there (see fix_map below).  In graph
    # state only architect_node writes it, resetting it to None each turn.
    fix_target: Optional[int]

    # Set by architect_node; updated in-place on each architect pass.
    deck_spec: Optional[DeckSpec]

    # Set by architect_node; the human-readable intent narrative.
    architect_intent: Optional[str]

    # Written by architect_node AND data_analyst_node.
    # No reducer: the two never run in the same superstep.  The analyst returns
    # {"architect_message": out.synthesis} on a static edge back to the
    # architect; that is how the analyst's synthesis reaches the architect,
    # because GraphState declares no key for the analyst's answer and the
    # runtime silently drops undeclared ones.  (Ruling C-7, corrections §11.)
    # (analyst_figures and analyst_rounds, below, carry code-built Genie One
    # figures and the round count, not the answer.)
    architect_message: Optional[str]

    # Set by architect_node (target slide positions for this turn).
    target_positions: Optional[list[int]]

    # Set by architect_node from deck_spec.title — deterministic (ws4b B1.4).
    title: Optional[str]

    # Resolved brand bytes written once per turn by architect_node (C6/§L5).
    # These four keys are what build_branch_payload extracts section HTML from
    # and copies style prose out of; without them in state each builder would
    # re-resolve from the DB inside its own branch.
    token_css: Optional[str]
    deterministic_css: Optional[str]
    template_layout_html: Optional[str]
    resolved_style: Optional[str]

    # True when a design system resolved to compiled content this turn.
    # Written once by architect_node from resolve_style_source(...).design_system_active.
    # Single-writer, NO reducer.  Must be a plain bool (not a NamedTuple) because
    # GraphState crosses the SqlAlchemyCheckpointSaver on turn 2, and langgraph
    # warns on — and will eventually block — deserialising unregistered types
    # from checkpoint (Ruling C-21, corrections §46).  build_branch_payload
    # copies this scalar into the Send payload so fanned branches can call
    # AgentRuntime can assemble the prompt without touching the DB again.
    design_system_active: Optional[bool]

    # Set by architect_node; resolved deterministically before fan-out.
    # Chart.js CDN default and deck <meta> are known before any builder runs.
    external_scripts: Optional[list[str]]
    head_meta: Optional[str]

    # Set by deck_reviewer_node post-commit (derived from SlideDeck(...).scripts,
    # not read from state).
    scripts_content: Optional[str]

    # Set by deck_reviewer_node (from SlideDeck.knit(), post-commit).
    knitted_html: Optional[str]

    # Set by architect_node or exception handlers.
    error_state: Optional[dict]

    # "This turn may re-DESCRIBE the deck but must not REBUILD it."  Set by
    # invoke_graph from its describe_only argument; read by architect_router,
    # which sends a build/edit intent to END instead of the foreman.  ws4d's
    # arc-review sweeper is the caller: it runs with no emitter and nobody
    # watching, and _INTENT_ROUTES maps both "build" and "edit" to "foreman",
    # so without this a sweeper turn dispatches builders whose reviewers
    # overwrite the very hand-edits that scheduled the review.
    #
    # TURN-SCOPED, and that is the whole difficulty.  Turn 2 state ACCUMULATES
    # (measured: turn 2 passing a fresh empty value still saw turn 1's), so a
    # plain single-writer bool set on a sweeper turn would still read True on
    # the user's next turn on the same thread and silently bar every subsequent
    # build for that deck — a worse failure than the one it fixes, and a
    # completely silent one.  So it carries a scoped() wrapper and is read
    # through scoped_vals, whose turn comparison happens on the READ.  It needs
    # NO reducer: invoke_graph is the only writer, once, before any node runs,
    # so there is no fan-in and a reducer would only be able to merge where the
    # semantics are "replace".
    #
    # JSON-native throughout ({"turn": str, "vals": bool}), per Ruling W-8(b).
    describe_only: Optional[dict]

    # The Stage Slide: the slide the viewer had on stage when the user sent this
    # turn's message, as the raw snapshot ``{"slide_number": N, "slide_id"?: str}``
    # (or ``None``).  Written by invoke_graph on EVERY invocation — omission
    # included, as ``scoped(turn_id, None)`` — and read only through scoped_vals
    # by architect_node, which resolves it against this deck's committed rows
    # before the model sees it (``{"slide_number", "position"}`` or null).
    # Turn-scoped for the reason describe_only is: turn state accumulates across
    # the thread, so a stage left from turn 1 must never read on turn 2.  The
    # architect retry and the analyst loop run inside the same turn and so keep
    # it.  Single-writer, no reducer; JSON-native ({"turn": str, "vals": dict|None}).
    stage_slide: Optional[dict]

    # The elements the user pointed at on the stage slide (``[{path, tag, label,
    # text}]`` or ``None``).  Written by invoke_graph on EVERY invocation as
    # ``scoped(turn_id, ...)`` and read only through scoped_vals, for the same
    # reason stage_slide is: a pointer from an earlier turn must never read on
    # this one.  Single-writer, no reducer; JSON-native.
    stage_elements: Optional[list]

    # The slides this turn EDITS from their stored HTML rather than rebuilding
    # from the plan (Ask Tellr): ``{position: instruction}``, with ``int`` keys
    # in the numbering of target_positions (the checkpointer keeps int keys, as
    # it does for ``slides``).  Written by architect_node only, as
    # ``scoped(turn_id, ...)``: an operations edit's instructed updates, plus,
    # on an edit turn, the deck-level re-review's failing slides; ``{}`` when the
    # turn restyles the deck.  A target without an entry builds from the plan
    # exactly as before.  Read only through scoped_vals, by build_branch_payload,
    # which copies a position's entry as ``edit_instruction``; turn-scoped so a
    # slide edited on turn 1 is not edited again on turn 2.  Single-writer, no
    # reducer (the architect never runs beside itself).
    edit_instructions: Optional[dict]

    # When this turn started, in epoch seconds: ``time.time()``, never a
    # monotonic clock, because it crosses the checkpointer and the nodes compare
    # it with ``time.time()``.  Set by invoke_graph AFTER the caller's
    # ``initial``, so a seeded value is overwritten, and rewritten every turn.
    # Read by the AI Gateway MCP tools' turn deadline: no Gateway call starts
    # 700 s into a turn.  Single-writer, no reducer, not turn-scoped.
    turn_started_at: float

    # -- fan-in keys (reducer required) ------------------------------------

    # Append-only log of review findings across ALL turns.
    # NOT turn-scoped: a finding is stamped with its id and persisted at the
    # moment its row is written, so the channel is an accumulation log rather
    # than turn state.  Turn 2 inherits turn 1's entries permanently (the
    # state-accumulation fact from runtime-facts.md).  No node may read
    # state["findings"] as *this turn's* findings: each reviewer node reads
    # only its own return value to persist.
    findings: Annotated[list[Finding], operator.add]

    # Turn-scoped set keys — positions committed, placeheld, or reviewed this turn.
    landed_positions: Annotated[Any, turn_scoped_union]
    placeheld_positions: Annotated[Any, turn_scoped_union]
    reviewed_positions: Annotated[Any, turn_scoped_union]

    # Turn-scoped dict keys — slide content, dispatch timestamps, fix state.
    # turn_scoped_merge CANNOT delete a key; completed entries are tombstoned
    # as {key: None}.  See the tombstone hazard note in the module docstring.
    slides: Annotated[Any, turn_scoped_merge]
    dispatched_at: Annotated[Any, turn_scoped_merge]
    # fix_map, fixed and fix_target are a slide's OWN fix state.  They are
    # declared because the fixer and fix-reviewer stage functions read and
    # return them, but they live in the slide-local state slide_pipeline_node
    # builds and never reach graph state (nodes._PIPELINE_LOCAL_KEYS).
    fix_map: Annotated[Any, turn_scoped_merge]
    fixed: Annotated[Any, turn_scoped_merge]

    # Turn-scoped list keys — style blocks and foreman wake signals.
    # emitted_style_blocks: each element is a CSS text string, NEVER
    # <style>-wrapped markup (deck_css_aggregator silently drops wrapped blocks).
    emitted_style_blocks: Annotated[Any, turn_scoped_concat]
    foreman_wakes: Annotated[Any, turn_scoped_concat]

    # Written by data_analyst_node, once per run (Genie One in agent mode).
    # analyst_figures: the ResolvedFigure dicts the CODE built from Genie One's
    # result rows this turn (never model-retyped); architect_node writes them
    # verbatim into resolved_data.figures.  analyst_rounds: one marker per analyst
    # run this turn, which caps the rounds (MAX_ANALYST_ROUNDS_PER_TURN).  The
    # analyst never runs concurrently with itself, but it can run twice in a turn,
    # so both accumulate with turn_scoped_concat; turn-scoped so turn 2 does not
    # inherit turn 1's figures or its round count from the checkpoint.
    analyst_figures: Annotated[Any, turn_scoped_concat]
    analyst_rounds: Annotated[Any, turn_scoped_concat]
    # html-it decks: the message the analyst handed the architect, one entry per round.
    analyst_synthesis: Annotated[Any, turn_scoped_concat]

    # html-it decks (src/services/htmlit_deck.py), all turn-scoped.
    htmlit_deck: Any
    user_request: Any
    htmlit_saved: Any
    htmlit_changes: Any

    # AI Gateway MCP connections.  Written by architect_node and
    # data_analyst_node, once per pass, and ONLY when the actor's agent config
    # has a ``gateway_mcp`` entry and a user is signed in: a deck without one
    # never carries either key.  gateway_usage: one entry per pass,
    # ``{"agent", "calls", "seconds", "notified"}``; the architect's entries are
    # summed into its per-turn call and time budget, and ``notified`` (the
    # services the user was told about, plus a consent marker) keeps each
    # notice to once per turn.  gateway_images: the image tokens the pass's
    # Gateway tools saved, which image-reference reconciliation treats as known.
    # Both accumulate across the turn's passes and start empty each turn.
    gateway_usage: Annotated[Any, turn_scoped_concat]
    gateway_images: Annotated[Any, turn_scoped_concat]

    # The architect's generate_image tool.  Written by architect_node once per
    # pass, and ONLY when image generation is available (the env flag and the
    # admin toggle) on a turn that is not describe-only: a turn without it
    # never carries either key.  generated_images: the refs the pass's tool
    # made, ``{"token", "kind", "option", "prompt", "for_slide"}``, which
    # image-reference reconciliation and the builder's allow-list treat as
    # known.  image_tool_usage: one entry per pass, ``{"calls", "images",
    # "seconds"}``, summed into the turn's image budget and its option
    # numbering.  Both accumulate across the turn's passes and start empty
    # each turn.
    generated_images: Annotated[Any, turn_scoped_concat]
    image_tool_usage: Annotated[Any, turn_scoped_concat]


# ---------------------------------------------------------------------------
# State helpers
# ---------------------------------------------------------------------------

def has_pending_fix(state: dict) -> bool:
    """Return True iff fix_map contains at least one non-tombstone entry.

    NEVER test ``bool(state.get("fix_map"))`` here.  ``turn_scoped_merge``
    cannot delete keys — a completed fix is tombstoned as ``{position: None}``,
    and ``bool({0: None})`` is ``True``.  When the foreman routed to a fixer
    node on this predicate, the truthiness test looped the graph to
    ``GraphRecursionError``; fixes now run inside each slide's pipeline, and
    this remains the stage-level statement that a fix stage tombstoned its
    entry on every path.
    """
    fix_map = scoped_vals(state, "fix_map")
    return any(v is not None for v in fix_map.values())
