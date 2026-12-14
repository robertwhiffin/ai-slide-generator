"""The nodes of the deck-generation graph.

Six graph nodes: ``architect``, ``data_analyst``, ``foreman``,
``slide_pipeline``, ``placeholder``, ``deck_reviewer``.

``slide_pipeline`` runs four STAGE functions in sequence for one slide:
``builder_node``, ``build_reviewer_node``, ``fixer_node`` and
``fix_reviewer_node``.  They were graph nodes until the superstep barrier was
measured to serialise every deck behind its slowest slide and run fixes one at a
time (see :func:`slide_pipeline_node`); they keep their own contracts and
tests, and the pipeline folds their updates with ``GraphState``'s reducers.

Two node kinds, and the difference decides everything
-----------------------------------------------------
*Edge-reached* nodes (``architect``, ``data_analyst``, ``foreman``,
``placeholder``, ``deck_reviewer``) receive ``GraphState``.

The *``Send``-reached* node (``slide_pipeline``) receives **only its payload** —
measured: a Send-reached node saw ``['batch', 'position']`` and no state key at
all.  That is why :func:`build_branch_payload` pre-copies everything a branch
needs.  Within the pipeline, ``builder_node`` and ``build_reviewer_node`` take
payload-shaped input, and ``fixer_node`` / ``fix_reviewer_node`` take a
slide-local state the pipeline assembles from that payload.

What each node may return
-------------------------
``GraphState`` is an **exhaustive** contract: the runtime silently drops an
undeclared key, so a node returning one produces no error and no write.  Every
key returned below is declared in ``state.py``; ``tests/unit/test_graph_nodes.py``
greps this module's returns against the TypedDict as a standing check.

Who writes the dispatch marker
------------------------------
Only ``foreman_node`` writes ``dispatched_at``, and it writes it **before** the
batch runs.  Written on builder *return* it would be a completion timestamp, and
``stalled_positions`` could never observe the case it exists for (a branch that
hung or died never returns).  No node tombstones a ``dispatched_at`` entry: a
landed or placeheld position is excluded from ``outstanding`` before the
in-flight count is taken, so a live timestamp on a committed position costs
nothing — and clearing it on completion would make a position whose *reviewer*
died read as never-dispatched, which is exactly the case limb 1 of
``stalled_positions`` exists to catch.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections.abc import Callable, Mapping
from contextvars import ContextVar
from dataclasses import dataclass, field
from dataclasses import replace as dataclass_replace
from typing import Any, Dict, Final, List, Literal, Optional, Sequence, Set, Tuple, get_type_hints

from sqlalchemy import or_

from src.api.schemas.agent_config import (
    AgentConfig,
    GatewayMcpTool,
    GenieOneTool,
    GenieTool,
    MCPTool,
    resolve_agent_config,
)
from src.api.schemas.streaming import StreamEvent, StreamEventType
from src.api.services.deck_level_writer import read_deck_spec, write_deck_level_columns
from src.api.services.session_manager import get_session_manager, resolve_streamed_ds_assets
from src.api.services.slide_repository import (
    SlideRowsChangedError,
    SlideWriter,
    is_placeholder_record,
    is_placeholder_verdict,
    layout_mutation_operation,
)
from src.core.database import get_db_session
from src.core.databricks_client import get_user_client
from src.core.scope_errors import (
    consent_message,
    oauth_client_id_from_token,
    oauth_scopes_from_token,
    scopes_grant,
)
from src.database.models.design_system import DesignSystem, DesignSystemTemplate
from src.database.models.session import SessionSlideDeck, UserSession
from src.domain.deck_spec import DeckSpec, DesignContractRef, ResolvedFigure, SlideSpec
from src.domain.deck_spec_slides import is_blank_slide_html, is_blank_slide_spec
from src.domain.deck_style import (
    css_class_names,
    deck_style_context,
    drop_white_ground,
    dropped_classes_in_use,
    rank_logos,
    sanitise_deck_style,
)
from src.domain.finding import (
    CRITERIA,
    Finding,
    build_verification_record,
    make_finding_id,
)
from src.domain.finding_copy import (
    DECK_ADVISORY_CLOSING,
    DECK_ADVISORY_HEADER_PREFIX,
    DECK_ADVISORY_HEADER_SUFFIX,
    REVIEWER_DETAILS_SEPARATOR,
    deck_advisory_issue,
)
from src.domain.hand_edits import is_hand_edit_finding, is_hand_edit_message, keeps_hand_edits
from src.domain.slide_alignment import AlignmentRefused, SlideAlignment, align_slides
from src.domain.slide_deck import SlideDeck
from src.domain.slide_numbering import architect_slide_payload, edit_ignores_references
from src.domain.slide_operations import (
    DeckChanges,
    OperationProblem,
    OperationProblems,
    OperationsResult,
    apply_operations,
    compose_edit_spec,
    dropped_class_problem,
    problem_sentence,
)
from src.domain.stage_pointers import StagePointer, mark_pointed_elements, strip_pointer_marks
from src.services import htmlit_deck, image_service
from src.services.agent import SAFETY_RETRY_NOTICE, UnsafeContentError
from src.services.agent_runtime import (
    AgentAssemblyContext,
    get_agent_runtime,
    is_provider_parse_error,
    is_transient_model_failure,
)
from src.services.agent_tools.gateway_toolset import (
    ANALYST_GATEWAY_BUDGET_SECONDS,
    ANALYST_GATEWAY_MAX_CALLS,
    ARCHITECT_GATEWAY_BUDGET_SECONDS,
    ARCHITECT_GATEWAY_MAX_CALLS,
    GATEWAY_TURN_DEADLINE_SECONDS,
    GatewayFailure,
    GatewayToolsetBuild,
    build_gateway_tools,
    failure_notice,
    turn_budget,
)
from src.services.agent_tools.genie_agent import (
    GENIE_AGENT_SCOPE,
    GenieAgentNotFoundError,
    GenieAgentTool,
)
from src.services.agent_tools.genie_one import (
    GENIE_ONE_SCOPE,
    GENIE_ONE_SOURCE,
    GenieOneAnswer,
    figures_from_answer,
    is_genie_source,
)
from src.services.agent_tools.image_generation_tool import (
    BUDGET_SECONDS as IMAGE_BUDGET_SECONDS,
)
from src.services.agent_tools.image_generation_tool import (
    MAX_CALLS_PER_TURN as IMAGE_MAX_CALLS_PER_TURN,
)
from src.services.agent_tools.image_generation_tool import (
    MAX_IMAGES_PER_TURN as IMAGE_MAX_IMAGES_PER_TURN,
)
from src.services.agent_tools.image_generation_tool import (
    MIN_START_SECONDS as IMAGE_MIN_START_SECONDS,
)
from src.services.agent_tools.image_generation_tool import (
    ImageGenerationAgentTool,
    ImageToolContext,
)
from src.services.agent_tools.registry import (
    GENIE_TOOL_NAME,
    GenieOneAgentTool,
    build_analyst_toolset,
    build_genie_agent_tools,
)
from src.services.agent_tools.toolset import AgentTool, AgentToolset
from src.services.deck_css_aggregator import aggregate_deck_css
from src.services.deck_review_store import (
    compute_deck_digest,
    get_deck_review,
    save_deck_review,
)
from src.services.foreman_service import (
    all_positions_committed,
    next_dispatch_batch,
    outstanding_positions,
    releasable_positions,
    stalled_positions,
)
from src.services.gateway_mcp_registry import enabled_by_service
from src.services.generation_fence import (
    TurnFencedError,
    fence_turn_write,
    raise_if_turn_ended,
)
from src.services.graph.event_emitter import (
    advance_slide_cursor,
    emit_event,
    emit_slide_ready,
    get_chat_request_id,
    get_event_emitter,
    get_slide_cursor,
)
from src.services.graph.progress import (
    SlideProgressStage,
    TurnPhase,
    report_phase,
    report_slide,
    report_slides,
)
from src.services.graph.state import GraphState, scoped, scoped_vals
from src.services.graph.user_notices import (
    FailureNotice,
    deck_not_updated_notice,
    deck_review_failed_notice,
    placeholder_notice,
    slide_number,
    slides_phrase,
    unfinished_slides_notice,
    unreviewed_slide_notice,
)
from src.services.image_generation import generation_available
from src.services.persisted_graph_release import PersistedRuntimeError
from src.services.shared_deck_attribution import (
    DeckMutationContext,
    MutationActor,
    MutationObjectType,
    MutationOperation,
)
from src.services.template_sections import (
    complete_index_only_bindings,
    extract_section,
    invalid_slide_bindings,
    resolve_template_bytes,
    section_inventory,
)
from src.utils.generated_images import sanitize_generated_images
from src.utils.graph_safety import gate_emitted_html, spotlight_prior_slides
from src.utils.handle_memory import strip_handle_memory
from src.utils.html_utils import extract_presenter_text, strip_inter_tag_escapes
from src.utils.image_refs import (
    IMAGE_REF_RE,
    reconcile_html,
    reconcile_model_strings,
    refs_in,
    removed_slide_numbers,
)
from src.utils.slide_hash import compute_slide_hash
from src.utils.slide_number_tokens import substitute_slide_numbers
from src.utils.spotlight import neutralize_delimiters, spotlight

logger = logging.getLogger(__name__)


def _deck_mutation_context(
    session_id: str,
    graph_release_id: Optional[int],
    *,
    operation: MutationOperation,
    object_type: MutationObjectType,
    object_id: Optional[str] = None,
) -> DeckMutationContext:
    return DeckMutationContext(
        actor=MutationActor(session_id, graph_release_id),
        operation=operation,
        object_type=object_type,
        object_id=object_id,
    )


def _assembly_context(
    design_system_active: Any,
    root_session_id: Any,
    actor_session_id: Any,
    *,
    toolset: Optional[AgentToolset] = None,
) -> AgentAssemblyContext:
    """Build the FOURTH argument every ``get_agent_runtime().run(...)`` call passes.

    The one place in this module that constructs an ``AgentAssemblyContext``, and
    that is deliberate.  ``AgentAssemblyContext``'s two session-ID fields carry
    ``""`` defaults — they must, because every caller outside the graph
    constructs it with one argument — so a call site that simply forgot them
    would trace blank and nothing would raise.  Routing all ten through here
    makes the omission a *structural* fact an AST assertion can see
    (``TestNoCallSiteMayTraceBlank``) rather than a silent hole.

    Tolerant of an absent key by design.  The trace is evidence ABOUT a
    mutation, never a precondition for one: a payload assembled by an older
    checkpoint should degrade to an unattributed invocation, not kill a user's
    turn in a reviewer's exception handler that would placehold their slide.
    Production cannot reach that branch — ``invoke_graph`` writes both keys on
    every invocation, before any node runs — which is why the end-to-end tests
    assert the real owner and contributor IDs rather than the fallback.

    **IDs never select the release.**  ``run``'s second argument does; these two
    are inert for resolution and are read by nothing but the identity sink.

    ``toolset`` is keyword-only and invocation-scoped, never an id: only
    ``data_analyst_node`` (Genie One and its AI Gateway MCP tools in agent mode),
    ``architect_node`` (its AI Gateway MCP tools and its ``generate_image``
    tool, ``None`` on a turn with neither) and ``builder_node`` and
    ``fixer_node`` (the brand-asset search,
    :func:`_brand_search_toolset`, deck style addendum A) pass it, and every
    other call site leaves it ``None``, so their single structured-output call
    is unchanged.
    """
    return AgentAssemblyContext(
        bool(design_system_active),
        root_session_id or "",
        actor_session_id or "",
        toolset=toolset,
    )


def _brand_search_toolset(payload: Mapping[str, Any]) -> Optional[AgentToolset]:
    """A fresh ``search_brand_assets`` toolset for one builder or fixer run, or ``None``.

    Bound only when all three hold (deck style addendum A): a design system is
    active, the deck has a deck style (an old deck's payload never carries one,
    so its call is exactly today's single structured-output call), and the
    design contract names the design system the search is scoped to.
    ``payload`` is the builder's branch payload — for the fixer, the builder
    record its fix entry carries.

    The tool is ``brand_search.BrandSearchAgentTool`` over ``build_ds_asset_tool``
    for that design system: the row cap, the spotlight and the fixed failure text
    are that module's, shared with the eval harness.  A toolset counts its calls,
    so every run asks for its own (the safety-gate retry too).  Nothing here
    reads the database: each search opens its own session.  Any failure to build
    it binds no tool.
    """
    if not payload.get("design_system_active") or payload.get("deck_style") is None:
        return None
    contract = payload.get("design_contract")
    design_system_id = (
        contract.get("design_system_id") if isinstance(contract, Mapping) else None
    )
    if design_system_id is None:
        return None
    # Everything that builds the toolset sits inside the guard, so a failure
    # builds the slide without a search instead of failing it.
    try:
        from src.services.agent_tools.brand_search import build_brand_search_toolset
        from src.services.tools.ds_asset_tool import build_ds_asset_tool

        return build_brand_search_toolset(build_ds_asset_tool(int(design_system_id)))
    except Exception:
        logger.warning(
            "brand-asset search unavailable; the slide is built without it", exc_info=True
        )
        return None


def _raise_if_persisted_runtime_failure(exc: Exception) -> None:
    if isinstance(exc, PersistedRuntimeError):
        raise exc

# Appended to a skill payload when the safety gate rejects the first attempt.
# The gate's `regenerate` argument is a ZERO-ARG callable it invokes, so the
# corrective instruction has to travel in the payload the closure captures.
_SAFETY_CORRECTION = (
    "The previous attempt was rejected: it referenced external network or "
    "resource access, which is not allowed. Re-emit the slide using only "
    "inline markup and the CSS classes already provided."
)

# The deck's deterministic <meta> set: exactly what SlideDeck.knit() would
# default to, resolved here because head_meta is a pre-fan-out column and
# ArchitectOutput declares no field for it.
_DEFAULT_HEAD_META = {
    "charset": "UTF-8",
    "viewport": "width=device-width, initial-scale=1.0",
}

# The reason recorded on a placeholder the FOREMAN reconciled (the stall path),
# as against one a failing node wrote for itself — those pass the exception's
# type name.  The two texts are load-bearing: they are the only way an
# integration test can tell the two call sites of `commit_placeholder` apart, so
# the stall reason is a named constant rather than a literal at the call site.
_STALL_REASON = "Slide generation did not complete"

# Conversation roles/types worth replaying to a skill, mirroring
# chat_service._hydrate_chat_history: `info` is deliberately excluded, which is
# what keeps deck_reviewer_node's advisory message out of the architect's input.
_HUMAN_TYPES = {"user_query", "user_input", "chat"}
_AI_TYPES = {"llm_response", "clarification"}

# The metadata key a refused edit's transcript row carries its reasons under
# (spec §7): ``{"code": <the degrade code>, "problems": [{"code", "positions",
# "detail"}]}``.  The row itself stays an ordinary ``llm_response``, so the UI
# shows the refusal as it always has; the key is what lets ``_conversation`` tell
# the architect, next turn, that a check rejected its plan — the refusal's prose
# alone reads as a reply the architect chose to give.
REFUSAL_METADATA_KEY = "architect_refusal"

# The metadata key the architect's reply row and its ASSISTANT event carry the
# images its ``generate_image`` tool made this turn under: the shared shape of
# ``src/utils/generated_images.py`` (``{"token", "kind", "option", "prompt",
# "for_slide", "slides"}``).  The frontend renders the options card from it,
# ``session_manager`` forwards it to polling clients, and ``_conversation``
# replays it to the architect next turn as a note after the reply.
GENERATED_IMAGES_METADATA_KEY: Final = "generated_images"

# The opening of the ``system`` turn ``_conversation`` replays right after such a
# row (spec §7).  The problems' details follow it.
_REFUSAL_NOTE_PREFIX = (
    "The edit above was NOT applied; nothing in the deck changed. "
    "It was rejected because: "
)

# Appended to a `confirm_design_contract` message when confirming would drop the
# deck's slide style (§L4).  ONE user action mutates TWO fields — setting
# design_system_id and losing slide_style_id — and DesignContractRef's L1
# validator rejects a spec carrying both, so the drop is the CALLER's, not a
# validator's quiet correction.  The sentence is the only place the user learns
# it, and it must arrive while they can still say no.
_SLIDE_STYLE_DROPPED = (
    "Note: a design system and a slide style cannot both apply to one deck, so "
    "confirming this drops the slide style this deck currently uses (slide style "
    "{}). Confirming also rebuilds every slide against the new design, because a "
    "restyle affects all of them."
)


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _emit(
    event_type: StreamEventType,
    *,
    content: Optional[str] = None,
    error: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
    agent: Optional[str] = None,
    tool_name: Optional[str] = None,
    tool_input: Optional[Dict[str, Any]] = None,
) -> None:
    """Queue one event, or do nothing when no emitter is installed.

    Uses only shipped ``StreamEventType`` members: ws4c adds no event type, no
    route and no frontend change.

    ``tool_name`` and ``tool_input`` are the event's TOP-LEVEL fields, the ones
    the frontend's SSE ``tool_call`` case reads (``event.tool_name``); a name in
    ``metadata`` alone is not shown live.  Both default to ``None``, so every
    other event is exactly what it was.
    """
    emit_event(
        StreamEvent(
            type=event_type, content=content, error=error, metadata=metadata,
            agent=agent, tool_name=tool_name, tool_input=tool_input,
        )
    )


def _say(
    state: dict,
    message: str,
    *,
    message_type: str = "llm_response",
    metadata: Optional[Dict[str, Any]] = None,
) -> None:
    """Persist one assistant utterance so it survives the turn.  Never raises.

    **The durable half of speaking to the user, and it is not optional.**  An
    ``_emit`` alone reaches the SSE client and NOBODY ELSE:
    ``job_queue.process_chat_request`` handles only ``COMPLETE`` and
    ``SESSION_TITLE`` and discards every other event, and ``GET /chat/poll`` reads
    a turn's assistant text out of **persisted rows**
    (``get_messages_for_request``).  So on the polling transport — the one the
    deployed app uses — an emit-only reply is dropped between the job and the
    poll, and the user is shown silence for a turn that completed and called the
    model.  Measured live before this existed.

    The second consumer is the architect itself.  ``_conversation`` builds the
    architect's history from these rows and admits an assistant turn only when
    ``message_type`` is in :data:`_AI_TYPES`, so a reply that is not persisted
    with a replayable type leaves the architect able to ask a clarifying question
    and, next turn, unable to remember asking.  ``llm_response`` is the type that
    replays; ``info`` deliberately does not (that exclusion is what keeps the deck
    reviewer's advisory out of the architect's prose — see :data:`_AI_TYPES`), so
    ``info`` is the right type for an utterance the user should SEE but the
    architect must not read back as its own words.

    ``request_id`` comes from the turn's ``ContextVar``, not from state: the
    polling projection filters on that column, and a row without it is durable but
    invisible to the client waiting on it.  ``None`` (the SSE path, the sweeper) is
    correct and still writes the row.

    Not to be used for a machine advisory: :func:`_surface_notice` is the ungated
    writer for those, and it stays ungated because a failure notice's value is that
    it lands on every turn.  This one is for a node's own conversational turn.

    *metadata* is stored on the row as given.  A refused edit uses it to record
    why (:data:`REFUSAL_METADATA_KEY`), which ``_conversation`` reads back; an
    ordinary utterance passes none.

    **A describe-only turn writes nothing.**  ws4d's arc-review sweeper invokes
    the graph with ``describe_only=True``, no emitter and no human waiting; its
    reply is addressed to nobody.  Persisting it would put machine-generated prose
    in a human's transcript AND — worse — feed it into ``_conversation``, so the
    human's next turn would find the architect apparently having said something
    they never saw, in answer to a question they never asked.  Suppression is
    keyed on the same turn-scoped flag ``architect_router`` gates dispatch on, and
    it is read HERE rather than passed by each caller so a new caller cannot
    forget it.

    Never raises, except ``TurnFencedError``: like emission, a transcript write
    must not be the thing that fails a turn that has otherwise produced a deck,
    but a write refused because the turn was stopped ends the node.
    """
    if bool(scoped_vals(state, "describe_only")):
        return
    session_id = state.get("session_id")
    if not session_id or not message:
        return
    try:
        get_session_manager().add_message(
            session_id,
            role="assistant",
            content=message,
            message_type=message_type,
            metadata=metadata,
            request_id=get_chat_request_id(),
        )
    except TurnFencedError:
        # The turn was stopped: the refused message ends the node, so no model
        # call follows it.
        raise
    except Exception:
        logger.warning(
            "Could not persist an assistant turn; the user may see silence on "
            "the polling transport",
            exc_info=True,
        )


def _release_slides(state: dict) -> List[int]:
    """Emit ``slide_ready`` for every position the reorder buffer NEWLY releases.

    This is ws4d D3's SSE half.  Called from ``foreman_node`` and from nowhere
    else, for one reason: the foreman is the only node that runs **alone, after
    the superstep barrier**.  Emitting from ``build_reviewer_node`` instead would
    put the decision inside the fan-out, where N reviewers run concurrently — two
    of them would compute overlapping prefixes, and position 3's reviewer
    finishing before position 2's would send slide 3 first.  Ascending order is
    the feature; the barrier is what guarantees it.

    ``releasable_positions(state)`` decides WHAT is releasable, not
    ``slides_since_cursor``, and the difference matters on an edit turn: the rows
    for every untouched position already exist from a previous turn, so a
    row-derived prefix would "release" the whole deck's stale HTML on the first
    foreman wake — before the targeted builders had run — and the cursor would
    then sit past the positions this turn actually rewrites.  Graph state knows
    what THIS turn committed (``landed_positions`` / ``placeheld_positions`` are
    turn-scoped); rows do not.  The polling path has no graph state and so uses
    the row-derived twin, ``SessionManager.slides_since_cursor``; the two prefix
    rules are pinned against each other by a test.

    A **placeholder releases like any other position**: ``placeheld_positions`` is
    inside ``releasable_positions``' committed set and ``commit_placeholder``
    writes a real row, so there is no special case here either.

    Returns the positions emitted (ascending), for the tests and for the caller's
    logging — never raises, because emission is an optional side channel.
    """
    if get_event_emitter() is None:
        return []  # sweeper tick / layer-1 state test: nothing to emit into
    session_id = state.get("session_id")
    if not session_id:
        return []

    cursor = get_slide_cursor()
    pending = [p for p in releasable_positions(state) if p >= cursor]
    if not pending:
        return []

    try:
        rows = {
            row["position"]: row
            for row in SlideWriter().list_slides_in_position_order(
                session_id, from_position=pending[0]
            )
        }
    except Exception:
        logger.warning(
            "Could not read committed slides for release; skipping this wake",
            exc_info=True,
        )
        return []

    # Live page numbers: number = position + 1, count = the spec's slide count.
    spec_slides = getattr(state.get("deck_spec"), "slides", None)
    spec_count = len(spec_slides) if spec_slides else pending[-1] + 1

    to_release: List[Tuple[int, dict]] = []
    for position in pending:
        row = rows.get(position)
        if row is None:
            # State says committed but no row is readable.  STOP rather than skip:
            # releasing the next position would deliver it ahead of this one.
            logger.warning(
                "Position %s is releasable but has no committed row; "
                "holding the release here",
                position,
            )
            break
        to_release.append((position, row))

    # The REST readers' order: page tokens, then brand assets, the latter for the
    # whole wake in one read (and no read when no slide carries a handle).  The
    # handle memory a slide's saves left never leaves the server (handle_memory).
    htmls = resolve_streamed_ds_assets(
        session_id,
        [
            strip_handle_memory(
                substitute_slide_numbers(row["html"] or "", position + 1, spec_count)
            )
            for position, row in to_release
        ],
    )

    released: List[int] = []
    for (position, row), html in zip(to_release, htmls):
        emit_slide_ready(
            position=position,
            html=html,
            scripts=row["scripts"] or "",
            agent=row.get("modified_by") or row.get("created_by"),
        )
        released.append(position)

    if released:
        advance_slide_cursor(released[-1] + 1)
    return released


def _agent_config_for(contract: Optional[DesignContractRef]) -> AgentConfig:
    """Build the ``AgentConfig`` the style resolver takes, from a design contract.

    ``resolve_style_source`` is the one implementation of the style BRANCH
    (design system -> legacy style -> default) and it takes an ``AgentConfig``,
    so the contract's three ids are mapped onto it rather than re-implementing
    the branch here.
    """
    if contract is None:
        return AgentConfig()
    return AgentConfig(
        design_system_id=contract.design_system_id,
        template_id=contract.template_id,
        slide_style_id=contract.slide_style_id,
    )


def _contract_ids(contract: Optional[DesignContractRef]) -> tuple:
    """The three ids that decide brand resolution, as a comparable tuple."""
    if contract is None:
        return (None, None, None)
    return (
        contract.design_system_id,
        contract.template_id,
        contract.slide_style_id,
    )


#: The spec fields whose change invalidates every slide at once (§4.6).
#:
#: ``title`` is deliberately ABSENT: renaming a deck contradicts no slide, and
#: including it would classify every re-title as a deck-level change and — once
#: §4.6's other half lands — re-review a whole deck because the user fixed a
#: typo in its name.  ``slides`` and ``resolved_data`` are absent for the mirror
#: reason: a change there is per-slide work the foreman's ordinary coverage
#: already covers, not a deck-wide invalidation.
_DECK_LEVEL_FIELDS = (
    "audience",
    "purpose",
    "argument",
    "call_to_action",
    "narrative_arc",
)


#: Criteria that mark a slide as no longer serving the deck's brief on §4.6's
#: RE-REVIEW pass, in addition to the objective ones.
#:
#: ``brief_not_delivered`` is the ONLY criterion in the registry that can express
#: "this slide no longer serves the brief", and it is ``objective=False``
#: (``finding.py``: *"The one subjective slide criterion"*).  So the build path's
#: objective-only rule — right there, because an objective finding is what a fixer
#: can act on — is exactly wrong here, where the whole question is subjective.
#: Counting objective findings alone made the pass unable to fail for the one
#: reason it exists: it shipped once returning ``set()`` for a
#: ``brief_not_delivered`` finding.
#:
#: The build path is untouched: ``build_reviewer_node`` still branches on
#: ``objective`` alone.
_REREVIEW_FAILING_CRITERIA = frozenset({"brief_not_delivered"})


def classify_spec_change(
    new_spec: Optional[DeckSpec], persisted: Optional[DeckSpec]
) -> str:
    """Classify what a newly committed spec changes against the persisted one.

    Returns one of three strings:

    ``"design_contract"``
        Any of ``design_system_id``, ``template_id``, ``slide_style_id`` differs.
        **This wins over** ``"deck_level"`` when both differ: it is the stronger,
        confirm-first case, and a restyle genuinely affects every slide.
        ``template_id`` is what "pinning or unpinning a template" means — there
        is no persisted ``template_pinned`` field anywhere;
        ``ResolvedStyle.template_pinned`` is a computed NamedTuple member on no
        ORM model and no part of this contract, so watching it would watch
        something that never persists.
    ``"deck_level"``
        Any of :data:`_DECK_LEVEL_FIELDS` differs.
    ``"none"``
        Nothing relevant differs — **including when there is no persisted spec at
        all.**  A first build is not a change: classifying it as one would fire
        §4.6's confirm-first path on the very first turn of every new deck, when
        there are no slides to invalidate and nothing to confirm.

    Both arguments are ``DeckSpec`` objects the caller already has.  The
    persisted side comes from ``deck_level_writer.read_deck_spec``, which
    ``architect_node`` has already called — there is deliberately no read in
    here, so this stays a pure function and the node keeps its single reader.
    """
    if new_spec is None or persisted is None:
        return "none"
    if _contract_ids(new_spec.design_contract) != _contract_ids(
        persisted.design_contract
    ):
        return "design_contract"
    if any(
        getattr(new_spec, field) != getattr(persisted, field)
        for field in _DECK_LEVEL_FIELDS
    ):
        return "deck_level"
    return "none"


def _slide_style_being_dropped(
    proposal: Optional[DesignContractRef],
    inbound: Optional[DesignContractRef],
    prior_spec: Optional[DeckSpec],
) -> Optional[int]:
    """The ``slide_style_id`` a confirmed *proposal* would drop, or ``None``.

    §L4's point is that **one user action mutates two fields** and the user must
    be told.  The clearing is real on ``AgentConfig`` — a serializer
    (``_one_style_authority``) and ``put_agent_config`` both null
    ``slide_style_id`` — but on the deck spec there is **nothing to clear**:
    ``DesignContractRef``'s L1 validator REJECTS a spec carrying both ids.  So
    whoever constructs the new contract must drop the slide style itself, and
    this function exists to name what that drop costs while the user can still
    say no.  Get it backwards and the architect's commit raises a
    ``ValidationError`` on the exact path §4.6 exists for.

    Two places are consulted for the style currently in force, in order:
    ``inbound`` (the contract this turn's brand was actually resolved from — the
    session's own selection when it has one, else the persisted spec's) and then
    the persisted spec's contract.  The second is not redundant: when the session
    has already been switched to a design system, ``AgentConfig``'s serializer
    has ALREADY nulled its ``slide_style_id``, so ``inbound`` carries no style
    while the persisted spec still does — and that deck is exactly one whose
    style is about to be dropped.
    """
    if proposal is None or proposal.design_system_id is None:
        return None
    candidates = [inbound]
    if prior_spec is not None:
        candidates.append(prior_spec.design_contract)
    for contract in candidates:
        if contract is not None and contract.slide_style_id is not None:
            return contract.slide_style_id
    return None


def rereview_committed_slides(
    session_id: str,
    spec: DeckSpec,
    brand: Dict[str, Any],
    graph_release_id: int,
    root_session_id: str = "",
    actor_session_id: str = "",
) -> Dict[str, Any]:
    """Score every committed slide against the **new** spec, serially, here.

    §4.6's re-review pass.  It runs inside ``architect_node`` — **Option 2** —
    because the two-pass turn the plan imagined cannot exist on this topology.
    Measured on the compiled graph (the earlier four-node topology, whose
    re-fan router skipped reviewed positions), in both directions:

    * A turn that reviews a position before building it puts the position in
      ``reviewed_positions``, the re-fan then skipped its builder's review, and a three-slide deck came back with **three
      placeholders and ``error_state`` None** — builders paid for, output
      discarded, silently.
    * Landing in the review pass instead makes ``all_positions_committed`` true
      on the first wake, so the turn dispatched **zero** builders and went
      straight to deck review — and it rewrites the very rows a hand-edit lives
      in, which is the thing §4.6 is organised around preserving.

    Both channels are turn-scoped **sets** with union reducers and there is no
    tombstone for set membership, so neither can be un-set within a turn: **in
    this graph reviews come after builds by construction.**  Running the pass
    here touches no reducer, no router, no foreman and not
    ``build_reviewer_node``; the failing positions then travel on
    ``target_positions`` and the shipped ``builder -> build_reviewer -> land``
    path rebuilds exactly those.

    ``root_session_id`` and ``actor_session_id`` are taken as arguments, exactly
    like ``graph_release_id``, because this pass runs inside ``architect_node``
    but is not a node: it has no state of its own, so its provenance has to
    travel with the release it reviews under.  They default to ``""`` only so the
    suites that predate the trace keep calling it with four arguments; the
    architect always passes all six.

    The cost, stated rather than hidden: this is **serial**, so §4.6's "cheap,
    parallel" becomes "cheap, serial" — one review call per committed slide,
    inside one architect turn.

    Three judgement calls, each recorded because a reviewer may want to overrule
    one:

    **A placeholder fails by definition and costs no model call.**  There is no
    slide there to preserve, so asking a model whether it still fits the brief
    would be paying to be told what its own marker already says.

    **A position whose review RAISES is left alone, not rebuilt.**  Both
    directions are wrong in some way: leaving it risks one stale slide, and
    rebuilding it risks overwriting a manual edit we could not judge.  §4.6
    rejected the blanket rebuild-all as *"expensive and destructive"* and named
    preserving manual edits as the reason, so the tie breaks toward preservation.
    The position is logged and reported in ``unreviewable``.

    **"Contradicts the new spec" means at least one OBJECTIVE finding**, decided
    exactly as ``build_reviewer_node`` decides it — ``_stamp_findings``
    re-derives ``objective`` from ``CRITERIA`` before it is read, so a model
    returning ``objective=False`` for ``overflow`` cannot quietly suppress a
    rebuild.  A subjective finding is surfaced, never acted on, on both paths.

    **Nothing is written.**  No row, and nothing on the ``findings`` channel:
    that channel's contract is *"exactly what this node persisted into a row"*,
    and this pass persists nothing, so an entry here would be an "open" finding
    that nothing ever supersedes.  This is a decision procedure, not a review of
    record.

    **A blank entry is not judged either** (#314 follow-up, m2).  An entry with
    no purpose and no brief (``is_blank_slide_spec``) has nothing a slide could
    contradict, and a "failing" verdict would rebuild the user's blank from an
    empty brief.  It is counted in ``committed`` and in ``blank``, never in
    ``reviewed`` or ``failing``, and costs no model call.  Entry-based, like the
    architect's N1, so a blank someone typed into is spared too.  The check runs
    AFTER the placeholder check: a pending row at a blank entry (an agent insert,
    #337) is still placeheld and failing.  This also spares a blank on a
    deck-level BUILD turn.

    Returns a dict of plain sets: ``committed`` (positions the spec covers that
    have a row), ``reviewed`` (positions a model actually scored), ``failing``,
    ``unreviewable``, ``placeheld``, ``blank``.
    """
    empty = {
        "committed": set(),
        "reviewed": set(),
        "failing": set(),
        "unreviewable": set(),
        "placeheld": set(),
        "blank": set(),
        "surfaced": [],
    }
    try:
        rows = SlideWriter().list_slides_in_position_order(session_id)
    except Exception:
        logger.warning(
            "Could not read the committed slides to re-review them; leaving this "
            "turn's coverage as the architect set it",
            exc_info=True,
            extra={"session_id": session_id},
        )
        return empty

    spec_positions = {slide.position for slide in spec.slides}
    by_position = {
        row.get("position"): row
        for row in rows
        if row.get("position") in spec_positions
    }
    if not by_position:
        return empty

    resolved_style = brand.get("resolved_style") or ""
    section_css = brand.get("deterministic_css") or ""
    layout_html = brand.get("template_layout_html") or ""
    design_system_active = bool(brand.get("design_system_active"))
    deck_brief = {field: getattr(spec, field) for field in _DECK_LEVEL_FIELDS}

    committed: set = set()
    reviewed: set = set()
    failing: set = set()
    unreviewable: set = set()
    placeheld: set = set()
    blank: set = set()
    surfaced: List[dict] = []

    for position in sorted(by_position):
        row = by_position[position]
        committed.add(position)

        if _holds_placeholder(row):
            placeheld.add(position)
            failing.add(position)
            continue

        slide_spec = spec.slide_at(position)
        if slide_spec is None:  # unreachable: by_position is filtered to the spec
            continue
        if is_blank_slide_spec(slide_spec):
            blank.add(position)
            continue

        html = row.get("html") or ""
        # Same extraction build_branch_payload does; "" when unbound, no layout,
        # or the index is out of range (the slide is still reviewed).
        section_html = ""
        if layout_html and slide_spec.template_section_index is not None:
            try:
                section_html = extract_section(
                    layout_html, slide_spec.template_section_index
                )
            except IndexError:
                logger.warning(
                    "template_section_index %s is out of range for this layout; "
                    "re-reviewing position %s with no section markup",
                    slide_spec.template_section_index,
                    position,
                )
        # The SAME payload shape build_reviewer_node builds, key for key, so the
        # skill is judged on the input it was written against.
        review_payload = {
            "position": position,
            "slide_spec": slide_spec.model_dump(),
            "resolved_style": resolved_style,
            "section_css": section_css,
            "resolved_data": spec.resolved_data.model_dump(),
            "section_html": section_html,
            "html": html,
            "scripts": row.get("scripts") or "",
            # The five deck-level fields, WITHOUT WHICH THIS PASS CANNOT WORK.
            # Built from _DECK_LEVEL_FIELDS — the same tuple classify_spec_change
            # watches — so the fields that TRIGGER a re-review and the fields the
            # reviewer is SHOWN can never drift apart.  Neither the reviewer's own
            # payload nor SlideSpec carries any of them, so without this key the
            # reviewer is asked whether a slide still serves a brief it was never
            # told, and can only answer with rendering findings that no spec edit
            # can cause.  Its presence is also what adds DECK_BRIEF_REVIEW to the
            # instructions (see AgentRuntime's protected prompt assembly).
            "deck_brief": deck_brief,
        }
        if spec.deck_style is not None:
            review_payload["deck_style"] = spec.deck_style.model_dump()
        # The pass writes nothing, so no fence would stop a stopped turn between
        # these serial model calls: check the turn before each one.
        raise_if_turn_ended()
        try:
            out = get_agent_runtime().run(
                "build_reviewer",
                graph_release_id,
                review_payload,
                _assembly_context(
                    design_system_active, root_session_id, actor_session_id
                ),
            ).output
            findings = _stamp_findings(
                _skill_findings(out),
                subject_hash=compute_slide_hash(html),
                slide_index=position,
            )
        except Exception as exc:
            _raise_if_persisted_runtime_failure(exc)
            logger.warning(
                "Re-review failed at position %s; treating the slide as still "
                "valid rather than overwriting work we could not judge",
                position,
                exc_info=True,
                extra={"session_id": session_id},
            )
            unreviewable.add(position)
            continue

        reviewed.add(position)
        for item in findings:
            # Surfaced, not discarded. Given brief_not_delivered is subjective,
            # dropping non-objective findings threw away the only signal this pass
            # can produce — and left the notice claiming every slide still fit.
            surfaced.append(
                {
                    "position": position,
                    "criterion": item.criterion,
                    "message": item.message,
                    "objective": bool(item.objective),
                }
            )
        # A finding about a hand edit is surfaced but never fails the slide, so it
        # never earns a revise (spec §7).
        if any(
            not is_hand_edit_finding(item)
            and (item.objective or item.criterion in _REREVIEW_FAILING_CRITERIA)
            for item in findings
        ):
            failing.add(position)

    return {
        "committed": committed,
        "reviewed": reviewed,
        "failing": failing,
        "unreviewable": unreviewable,
        "placeheld": placeheld,
        "blank": blank,
        "surfaced": surfaced,
    }


#: How a slide the deck-level re-review fails is told what to change (Ask Tellr):
#: this, then that slide's surfaced messages joined with ``"; "``.
_REVIEW_EDIT_INSTRUCTION_PREFIX = "Revise this slide so it no longer fails review: "


def _review_edit_instructions(
    verdicts: Dict[str, Any], skipped: Set[int]
) -> Dict[int, str]:
    """An edit instruction for each slide the re-review fails, *skipped* aside.

    Spec §2 goal 5: a deck-level rebuild of an existing slide starts from the
    slide as it stands, told what the review found, so a hand edit it did not
    fault survives.  Every message the pass surfaced for the position, in the
    order it surfaced them.  A placeheld position has no slide to edit (and no
    message), so it gets none (R7); the caller's *skipped* are the uncovered
    positions, which have no slide either, and the edit's own targets, which keep
    exactly what their operation gave them (S3).  A message about a hand edit is
    left out: such a finding never earns a revise (spec §7).
    """
    instructions: Dict[int, str] = {}
    for position in sorted(verdicts["failing"] - verdicts["placeheld"] - skipped):
        messages = [
            item["message"]
            for item in verdicts["surfaced"]
            if item["position"] == position and not is_hand_edit_message(item["message"])
        ]
        instructions[position] = _REVIEW_EDIT_INSTRUCTION_PREFIX + "; ".join(messages)
    return instructions


def _design_system_library() -> List[dict]:
    """Every live design system with its templates — §M1, delivered as payload.

    §M1 asks for "the architect's tool manifest" to carry the design-system
    library.  **There is no manifest.** ``TOOL_GRANTS`` is ``[]``, the one
    ``bind_tools`` under ``src/`` binds only the output schema (the structured-
    output binding in ``agent_runtime``), and AgentRuntime invokes the architect
    with structured output and no other tool bound, so a library wired into
    ``tool_grants`` would be read by nothing.  The operator ratified delivering
    §M1 through the architect's **payload** instead, beside
    ``available_design_contract`` and ``template_sections`` — the only channel
    the architect actually reads.

    **Ids and the brand's own labels only — never ``layout_html`` or
    ``token_css``.**  The architect picks an id and ``_resolve_brand`` resolves
    the bytes from it on the turn the pick is committed; shipping compiled
    content here would put a snapshot in a prompt that can go stale against
    ``COMPILER_VERSION`` (the very thing ``DesignContractRef`` stores ids to
    avoid) and would cost the whole catalog's CSS in tokens on every architect
    call.

    Templates of a soft-deleted system never appear: the grouping is built off
    the live systems, so an inactive parent's rows are dropped with it.

    Returns ``[]`` on any failure, and that is deliberate.  A deck can be built
    with no brand at all, so an unreadable catalog must degrade to "no brand on
    offer this turn" rather than kill the turn — the same contract
    ``_session_contract`` and ``_conversation`` already keep.
    """
    try:
        with get_db_session() as db:
            systems = (
                db.query(
                    DesignSystem.id,
                    DesignSystem.name,
                    DesignSystem.description,
                    DesignSystem.is_default,
                )
                .filter(DesignSystem.is_active.is_(True))
                # The built-in html-it row is never offered to a slides deck: picking it
                # would turn the deck into an html-it deck.  Read in this query, so no
                # second session is opened for it.
                .filter(
                    or_(
                        DesignSystem.created_by.is_(None),
                        DesignSystem.created_by != htmlit_deck.CREATED_BY,
                    )
                )
                .order_by(DesignSystem.name)
                .all()
            )
            templates = (
                db.query(
                    DesignSystemTemplate.design_system_id,
                    DesignSystemTemplate.id,
                    DesignSystemTemplate.name,
                    DesignSystemTemplate.description,
                )
                .order_by(
                    DesignSystemTemplate.design_system_id,
                    DesignSystemTemplate.name,
                )
                .all()
            )
    except Exception:
        logger.warning(
            "Could not read the design-system library; the architect will see "
            "no brand on offer this turn",
            exc_info=True,
        )
        return []

    by_system: Dict[int, List[dict]] = {}
    for design_system_id, template_id, name, description in templates:
        by_system.setdefault(design_system_id, []).append(
            {
                "template_id": template_id,
                "name": name,
                "description": description,
            }
        )
    return [
        {
            "design_system_id": design_system_id,
            "name": name,
            "description": description,
            "is_default": bool(is_default),
            "templates": by_system.get(design_system_id, []),
        }
        for design_system_id, name, description, is_default in systems
    ]


def _design_system_logos(design_system_id: int) -> List[dict]:
    """The design system's ``logo``/``lockup`` assets as ranked ``{handle, filename}`` rows.

    Handles are ``{{ds-asset:<id>}}``; no asset bytes are read (the ``data`` column
    is deferred by ``search_assets``). Ranked and capped by ``rank_logos``. Returns
    ``[]`` on any failure: a deck can be built without logos, so an unreadable
    asset table logs and the turn goes on.
    """
    try:
        from src.services.design_system_service import search_assets

        # One unfiltered read, filtered here: a ``kind=`` filter is applied in
        # Python by ``search_assets`` anyway, so two filtered calls read twice.
        with get_db_session() as db:
            rows = [
                {
                    "handle": "{{ds-asset:%d}}" % a.id,
                    "filename": a.filename,
                    "kind": a.kind,
                    "mime": a.mime,
                }
                for a in search_assets(db, design_system_id)
                if (a.kind or "").lower() in ("logo", "lockup")
            ]
        return rank_logos(rows)
    except Exception:
        logger.warning(
            "design-system logo read failed; the architect sees no logos this turn",
            exc_info=True,
        )
        return []


def _concat_css(token_css: str, style_block: str) -> str:
    """``token_css`` + the template's ``<style>`` block, concatenated (§17).

    Both halves are CSS **text**; neither is ``<style>``-wrapped.  A wrapped
    block reaching ``aggregate_deck_css`` parses to error nodes and is dropped
    SILENTLY — no exception, no log — which is why the unwrapping is
    ``resolve_template_bytes``' contract and not attempted here.
    """
    return "\n\n".join(part for part in (token_css, style_block) if part)


def _with_default_template(
    contract: Optional[DesignContractRef],
) -> Optional[DesignContractRef]:
    """Fill an unpinned template slot with the design system's default template.

    A design system without a template gives the architect an empty
    ``template_sections``, so nothing can be bound and every builder improvises
    markup outside the template's painted ``<section>`` roots. Applied only to the
    contract the brand is RESOLVED from: the session's stored contract, the
    payload's ``available_design_contract`` and the committed spec keep the
    unpinned slot, so this fallback never reads as a design-contract change.
    """
    if (
        contract is None
        or contract.design_system_id is None
        or contract.template_id is not None
    ):
        return contract
    from src.core.settings_db import get_default_template_id

    template_id = get_default_template_id(contract.design_system_id)
    if template_id is None:
        return contract
    return contract.model_copy(update={"template_id": template_id})


_STYLE_IMAGE_GUIDELINES_HEADER = (
    "IMAGE GUIDELINES (from the slide style)\n"
    "The images below are supplied for this deck by the slide style's author. Each "
    "{{image:ID}} is a pre-validated Image Library id: treat it as supplied, copy it exactly, "
    "and never invent other ids.\n"
    "- Planning the deck: when a slide should show one of these images, put its exact "
    "{{image:ID}} token, and where it goes, in that slide's content_brief.\n"
    "- Building a slide: an image named in the brief or in these guidelines counts as "
    'supplied; embed it with <img src="{{image:ID}}" alt="short description" /> or '
    "background-image: url('{{image:ID}}').\n\n"
)


def _style_with_image_guidelines(slide_style: str, image_guidelines: Optional[str]) -> str:
    """``slide_style`` with the style's image guidelines appended, when it has any.

    The monolith puts a legacy style's ``image_guidelines`` in its prompt
    (``prompt_modules._build_image_section``); the graph engine used to drop them, so
    images an author placed in a style never reached the architect or the builders.
    ``resolved_style`` is the one style string every graph agent receives, and the
    image allow-lists are built from ``refs_in`` over it, so the guidelines ride there.
    A style without guidelines is returned unchanged.
    """
    if not image_guidelines or not image_guidelines.strip():
        return slide_style
    return f"{slide_style}\n\n{_STYLE_IMAGE_GUIDELINES_HEADER}{image_guidelines.strip()}"


def _resolve_brand(contract: Optional[DesignContractRef]) -> Dict[str, Any]:
    """Resolve every brand-related value for *contract*, in one place.

    ``architect_node`` is the sole caller: brand bytes are resolved once per turn
    so no builder re-resolves inside its own branch (§L5).

    The template resolution is guarded on ``design_system_id is not None and
    template_id is not None`` — **never on the contract's truthiness.**
    ``design_contract`` is a REQUIRED field with no ``default_factory``, and an
    explicitly-constructed all-``None`` ``DesignContractRef()`` is still truthy,
    so ``if contract:`` would call ``resolve_template_bytes(None, None)`` on
    every unpinned deck (§10, where the plan's stated reason for the guard is
    stale but the guard itself stands).

    Returns a dict of plain JSON-native values: ``resolved_style``,
    ``design_system_active``, ``template_layout_html``, ``token_css``,
    ``style_block``, ``deterministic_css``, ``section_inventory``; and
    ``resolved_for``, the :func:`_contract_ids` of *contract* as given (before
    the default-template fill).  That last one lets a caller holding only a
    brand apply the node's re-resolve rule — "the committed contract's ids differ
    from the ones this brand was resolved for" — without being handed the
    inbound contract as well: the operations planner, which may run twice in a
    turn, always receives the INBOUND brand, so it must be able to tell.
    ``template_requested`` says whether the default-filled contract names a
    design system AND a template, so template bytes were asked for: an empty
    ``deterministic_css`` then means the resolution failed closed (a transient
    DB error, a deactivated design system, a deleted template), not that the
    deck has no brand CSS.
    """
    from src.services.agent_resolution import resolve_style_source

    resolved_for = _contract_ids(contract)
    contract = _with_default_template(contract)
    style = resolve_style_source(_agent_config_for(contract))

    layout_html = ""
    style_block = ""
    token_css = ""
    template_requested = (
        contract is not None
        and contract.design_system_id is not None
        and contract.template_id is not None
    )
    if template_requested:
        layout_html, style_block, token_css = resolve_template_bytes(
            contract.design_system_id, contract.template_id
        )

    inventory: List[dict] = []
    if layout_html:
        try:
            inventory = section_inventory(layout_html)
        except Exception:
            logger.warning(
                "section_inventory failed; the architect will assign no template "
                "sections this turn",
                exc_info=True,
            )

    return {
        "resolved_style": _style_with_image_guidelines(style.slide_style, style.image_guidelines),
        "design_system_active": bool(style.design_system_active),
        "template_layout_html": layout_html,
        "token_css": token_css,
        "style_block": style_block,
        "deterministic_css": _concat_css(token_css, style_block),
        "section_inventory": inventory,
        "resolved_for": resolved_for,
        "template_requested": template_requested,
    }


def _session_contract(session_id: str) -> Optional[DesignContractRef]:
    """The brand the USER selected on this session, as a design contract.

    The graph's ``DesignContractRef`` is ids-only and the architect is the node
    that fills it, so without this the graph path could never pin a design
    system at all: nothing else in the topology knows which brand the user
    chose.  ``AgentConfig`` is the shipped home of that choice and
    ``resolve_agent_config`` is its lenient reader.

    Returns ``None`` when the session has no style selection, or when a stored
    combination cannot be expressed as a contract (``template_id`` without its
    owning ``design_system_id``) — both mean "no pin", never an exception.
    """
    try:
        raw = get_session_manager().get_session(session_id).get("agent_config")
    except Exception:
        logger.debug("No session agent_config available", exc_info=True)
        return None
    config = resolve_agent_config(raw if isinstance(raw, dict) else None)
    if (
        config.design_system_id is None
        and config.slide_style_id is None
    ):
        return None
    try:
        return DesignContractRef(
            design_system_id=config.design_system_id,
            template_id=config.template_id,
            slide_style_id=config.slide_style_id,
        )
    except Exception:
        logger.warning(
            "Session agent_config does not express a valid design contract; "
            "treating the deck as unpinned",
            exc_info=True,
        )
        return None


def _conversation(session_id: str) -> List[Dict[str, str]]:
    """Replayable conversation turns for a skill payload.

    Filtered exactly as ``chat_service._hydrate_chat_history`` filters:
    ``info`` is skipped, so the deck reviewer's advisory message never reaches
    the architect as prose.

    **A refused edit is followed by a ``system`` turn** (spec §7).  The refusal
    row replays as the assistant turn it is, and right after it comes
    :func:`_refusal_note`, built from the row's :data:`REFUSAL_METADATA_KEY`.
    Without it the architect reads its own refusal as a reply it chose to give,
    so next turn it cannot tell that a check rejected the plan, nor why, and
    proposes the same edit again.  A row without the key replays exactly as it
    always has.

    **A reply that showed generated images is followed by a ``system`` turn**
    too: :func:`_generated_images_note`, built from the row's
    :data:`GENERATED_IMAGES_METADATA_KEY` entries after the shared sanitiser
    has dropped any malformed one.  The user saw the options as a card, never
    as references in the reply's text, so without it "use the second one" next
    turn names an image the architect cannot find.  A row with no valid entry
    replays as the assistant turn alone.
    """
    try:
        messages = get_session_manager().get_messages(session_id)
    except Exception:
        logger.debug("No conversation available for session", exc_info=True)
        return []
    turns: List[Dict[str, str]] = []
    for message in messages:
        role = message.get("role") or ""
        content = message.get("content") or ""
        mtype = message.get("message_type") or ""
        if not content:
            continue
        if role == "user" and mtype in _HUMAN_TYPES:
            turns.append({"role": "user", "content": content})
        elif role == "assistant" and mtype in _AI_TYPES:
            turns.append({"role": "assistant", "content": content})
            metadata = message.get("metadata")
            refusal = (
                metadata.get(REFUSAL_METADATA_KEY) if isinstance(metadata, dict) else None
            )
            if isinstance(refusal, dict):
                turns.append({"role": "system", "content": _refusal_note(refusal)})
            generated = sanitize_generated_images(
                metadata.get(GENERATED_IMAGES_METADATA_KEY)
                if isinstance(metadata, dict)
                else None
            )
            if generated:
                turns.append({"role": "system", "content": _generated_images_note(generated)})
    return turns


def _refusal_note(refusal: Dict[str, Any]) -> str:
    """The ``system`` turn replayed after a refused edit: why it was refused.

    The problems' model-facing details — the text a retry is handed, in
    positions, not the user's slide numbers — ``; ``-joined.  A problem with no
    detail is named by its code, and a refusal recorded with no problems by its
    own code, so the note always gives a reason.  Tolerant of any shape: it reads
    a stored row, and a malformed one must not cost the turn its conversation.
    """
    problems = refusal.get("problems")
    reasons = [
        str(problem.get("detail") or problem.get("code") or "")
        for problem in (problems if isinstance(problems, list) else [])
        if isinstance(problem, dict)
    ]
    because = "; ".join(reason for reason in reasons if reason)
    return _REFUSAL_NOTE_PREFIX + (because or str(refusal.get("code") or "a check")) + "."


def _committed_slide_rows(session_id: str) -> List[Dict[str, Any]]:
    """Every committed slide row, in deck order (``[]`` when there are none).

    One read with two consumers inside ``architect_node``: the deck digest wants
    each row's HTML and the persisted-spec alignment check wants each row's
    POSITION.  Reading the rows twice per architect turn to fetch them separately
    is a query nobody needs.
    """
    try:
        return SlideWriter().list_slides_in_position_order(session_id)
    except Exception:
        logger.debug("No committed slides for session", exc_info=True)
        return []


def _deck_positions(
    committed_positions: Set[int], prior_spec: Optional[DeckSpec]
) -> List[int]:
    """The positions the user's slide numbers count over (#313, D1).

    The committed rows' positions when there are any (the slide panel renders
    the rows), else the persisted spec's slide positions (a deck described but
    not yet built), else ``[]``.  Rows win over the spec even when the two
    disagree: an edit whose spec and rows disagree is refused anyway
    (``_persisted_spec_describes_these_rows``), and what the user reads their
    numbers off is the panel.  Ascending; ``slide_numbering`` numbers them 1..n.
    """
    if committed_positions:
        return sorted(committed_positions)
    if prior_spec is not None:
        return sorted(slide.position for slide in prior_spec.slides)
    return []


def _persisted_spec_describes_these_rows(
    prior_spec: DeckSpec, row_positions: Set[int]
) -> bool:
    """Whether a PERSISTED spec's positions still match the committed rows.

    Applied to the persisted spec only, and never to a spec the architect just
    emitted: a spec with more slides than the deck has rows is exactly how a deck
    GROWS (the first build has no rows at all, and "add a slide" describes one
    before it exists), so the row set cannot constrain model output.  What it can
    constrain is an EDIT — the model revises the persisted spec, so an edit of
    a description written for a deck whose rows have since moved is refused.

    Every deck-mutation route now moves ``session_slide_decks.deck_spec_json``
    with the rows: the manual insert splices its entry inside
    ``SessionManager.insert_slide``'s own transaction (#314 follow-up), and delete,
    duplicate and reorder renumber it through
    ``ChatService._rewrite_deck_spec_slides``, so the spec normally tracks the
    rows (final review C1 was the earlier state, when only insert did).  A deck
    changed any other way still leaves its ``position`` entries describing slides
    that have moved or gone, while the row-level ``deck_spec_slide`` fragments
    travel correctly.  Comparing the two sets is what makes that mismatch
    representable at the one consumer that acts on it, rather than relying on
    every writer to remember to renumber.

    **No rows means nothing to disagree with**, so an unbuilt deck is aligned by
    definition: the check exists to stop a stale brief reaching a slide a human
    already has, and there is no such slide.

    **A reorder is invisible here and that is a known limit**, stated so the next
    reader does not mistake this for a total guarantee: reordering leaves the two
    position sets equal while every entry describes a different slide.  The two
    stronger predicates were both measured and rejected — comparing a row
    fragment's own ``position`` to its row position fires after an INSERT (a route
    that renumbers the deck spec correctly, because fragments travel with their
    slides and keep their original position), and comparing fragment CONTENT
    to the deck-level entry fires after any §4.6 deck-level change, where the spec
    is deliberately newer than the slides not yet rebuilt against it.  The reorder
    route now permutes the spec entries with the slides, which closes the case for
    a reorder made through it; this check still cannot see one made any other way.
    """
    if not row_positions:
        return True
    return {slide.position for slide in prior_spec.slides} == set(row_positions)


def _description_keeps_what_it_cannot_see(
    spec: DeckSpec, prior_spec: DeckSpec, committed_rows: List[Dict[str, Any]]
) -> DeckSpec:
    """A describe-only re-description, less what it cannot have seen (#314, N2).

    The arc-review sweeper's architect is shown the persisted spec and no slide
    HTML.  On a deck whose persisted spec still describes its rows (the caller's
    gate: ``_persisted_spec_describes_these_rows``), two things in its answer
    cannot be a reading of the deck:

    * **(a) Another position set.**  A describe-only turn moves no row, so an
      answer that drops or adds an entry describes slides that are not there.
      The persisted spec is kept whole, on every deck, and as a DEEP copy: the
      caller mutates what this returns (``complete_index_only_bindings``) before
      it compares it with ``prior_spec``.  WARNING
      ``describe_spec_positions_changed``.
    * **(b) A description of a blank.**  Where the committed row is still an
      empty frame (``is_blank_slide_html``) and the persisted entry is still
      blank (``is_blank_slide_spec``), a purpose or brief is invention, and an
      invented brief would later fail re-review and rebuild the blank.  A copy of
      the persisted entry replaces the model's; the rest of the answer is the
      model's.  A blank someone has typed into is no longer an empty row, so
      describing it is reading, and the model's entry stands.  INFO
      ``describe_kept_blank_slides``.

    ``committed_rows`` are read for ``"position"`` and ``"html"`` only.
    """
    spec_positions = sorted(slide.position for slide in spec.slides)
    prior_positions = sorted(slide.position for slide in prior_spec.slides)
    if set(spec_positions) != set(prior_positions):
        logger.warning(
            "describe_spec_positions_changed: the describe-only deck_spec has slide "
            "positions %s but the persisted deck_spec, which describes the rows, has "
            "%s; a describe-only turn moves no row, so the persisted spec is kept",
            spec_positions,
            prior_positions,
        )
        return prior_spec.model_copy(deep=True)

    empty_rows = {
        row.get("position")
        for row in committed_rows
        if is_blank_slide_html(row.get("html"))
    }
    kept: List[int] = []
    slides: List[SlideSpec] = []
    for slide in spec.slides:
        persisted = prior_spec.slide_at(slide.position)
        if (
            slide.position in empty_rows
            and persisted is not None
            and is_blank_slide_spec(persisted)
            and slide != persisted
        ):
            slides.append(persisted.model_copy(deep=True))
            kept.append(slide.position)
        else:
            slides.append(slide)
    if not kept:
        return spec
    logger.info(
        "describe_kept_blank_slides: positions %s are still blank slides with blank "
        "entries; the describe-only turn's descriptions of them are discarded",
        kept,
    )
    return spec.model_copy(update={"slides": slides})


def _untouched_blank_positions(
    spec: DeckSpec,
    alignment: Optional[SlideAlignment],
    inserting: bool,
    *,
    rebuild: Optional[Sequence[int]] = None,
) -> Set[int]:
    """The final spec's blank entries this edit neither added nor revised (#314, N1).

    A blank entry (``is_blank_slide_spec``: no purpose, no brief) gives a builder
    nothing to build from, so building or re-judging one nobody touched can only
    replace the user's blank, or what they have since typed into it, with
    something invented from an empty brief.  Entry-based on purpose: the row is
    not read, which is what keeps a hand-typed blank safe.

    Decided on the FINAL spec (after an insert's re-stamp), so a blank that an
    insert moved is found at its new position.  Touched means
    ``inserted_indices | revised_indices`` on an insert turn, where the spec is
    re-stamped to exactly those indices, and ``alignment.revised`` otherwise
    (positions, correct on a gapped deck).  An inserted blank entry (#337) is
    touched, so it is still built.

    **The operations path passes** *rebuild* **instead of an alignment** (spec
    §4): touched is exactly what an insert, update or replace produced, so a
    blank only moved, or left where it was, is untouched.  *rebuild* must be in
    *spec*'s own numbering, which is the plan's: composed indices after a
    re-stamp, persisted positions on an identity layout (C10).  Comparing the
    plan's rebuild with a spec in the other numbering is the bug this pairing
    exists to prevent: on a gapped deck it marks the wrong entries untouched.

    ``set()`` when there is neither: only an edit that is not describe-only is
    aligned or planned, so a build turn (a build replaces the deck by request)
    and the arc-review sweeper are outside this.
    """
    if rebuild is not None:
        touched = set(rebuild)
    elif alignment is None:
        return set()
    elif inserting:
        touched = set(alignment.inserted_indices) | set(alignment.revised_indices)
    else:
        touched = set(alignment.revised)
    blank = {slide.position for slide in spec.slides if is_blank_slide_spec(slide)}
    return blank - touched


def _drop_untouched_blanks(
    session_id: str,
    positions: List[int],
    untouched: Set[int],
    slide_references: List[Dict[str, Any]],
    slide_numbering: List[Dict[str, int]],
    notified: Set[int],
) -> List[int]:
    """*positions* without the *untouched* blanks, in their order (#314, N1).

    The one filter for the three lists an edit turn builds from: its targets,
    the design-contract rebuild-all and the deck-level ``rebuild`` set.

    A dropped blank the user's message NAMED is said, because "fill slide 4"
    answered by a model that left slide 4's entry blank would otherwise build
    nothing and say nothing: one WARNING ``blank_named_but_not_described`` and
    one notice, at most once per blank per turn however many lists drop it
    (*notified* is the turn's shared record).  The number is the user's own, from
    ``slide_numbering``.  The caller passes no references on an insert turn:
    they are numbered before the insert, and there a named slide is the anchor
    ("after slide 3"), not a request to fill it.  Nor on the operations path:
    its targets never hold an untouched blank, so it says its named blanks once,
    before any list is filtered, by C12's rule (:func:`_blanks_named_but_left_alone`).
    """
    if not untouched:
        return list(positions)
    _say_named_blanks(
        session_id,
        [position for position in positions if position in untouched],
        slide_references,
        slide_numbering,
        notified,
    )
    return [position for position in positions if position not in untouched]


def _say_named_blanks(
    session_id: str,
    blanks: List[int],
    slide_references: List[Dict[str, Any]],
    slide_numbering: List[Dict[str, int]],
    notified: Set[int],
) -> None:
    """Say each of *blanks* the user's message named, in order, once per turn (#314, N1).

    One WARNING ``blank_named_but_not_described`` and one notice per blank;
    *notified* is the turn's shared record, so a blank two callers both reach is
    said once.  *blanks*, the references' positions and the numbering must be in
    one numbering; the number said is the numbering's.
    """
    named = {
        position
        for reference in slide_references
        for position in reference.get("positions") or ()
    }
    numbers = {entry["position"]: entry["slide_number"] for entry in slide_numbering}
    for position in blanks:
        if position not in named or position in notified:
            continue
        notified.add(position)
        # A named position is always numbered: both come from the same positions.
        number = numbers.get(position, position + 1)
        logger.warning(
            "blank_named_but_not_described: the user's message names slide %s "
            "(position %s) but the edit left its spec entry blank, so it is not built",
            number,
            position,
            extra={"session_id": session_id},
        )
        _surface_notice(
            session_id,
            f"Slide {number} is still blank, so I left it as it is. "
            "Tell me what to put on it.",
        )


def _blanks_named_but_left_alone(
    prior_spec: DeckSpec,
    operations: Sequence[Any],
    slide_references: List[Dict[str, Any]],
) -> List[int]:
    """The persisted blanks the user named that no operation acts on or anchors to (C12).

    The operations path's form of "named but not described" (spec §4).  On the
    full-spec path the notice rides on a build list dropping the blank; here no
    list ever holds an untouched blank (the targets ARE ``rebuild``), so "fill
    slide 2" answered by operations that never mention slide 2 would build
    nothing there and say nothing.  Decided on the PERSISTED deck, which is what
    the references and the operations both count:

    * a slide that is the ``position`` of an operation was acted on — updated,
      replaced, deleted or moved — so the user's naming it was answered;
    * a slide that is the ``after_position`` of an insert or move was named as a
      PLACE ("after slide 3"), not as a request to fill it — today's insert path
      passes no references for the same reason.

    Entry-based, like N1: the persisted entry is blank (``is_blank_slide_spec``),
    whatever the row holds.  Ascending, and pure.
    """
    acted_on = {op.position for op in operations if op.position is not None}
    anchors = {
        op.after_position
        for op in operations
        if op.op in ("insert", "move") and op.after_position is not None
    }
    named = {
        position
        for reference in slide_references
        for position in reference.get("positions") or ()
    }
    left_alone: List[int] = []
    for position in sorted(named - acted_on - anchors):
        slide = prior_spec.slide_at(position)
        if slide is not None and is_blank_slide_spec(slide):
            left_alone.append(position)
    return left_alone


def _resolve_deck_id(db, session_id: str) -> Optional[int]:
    """Resolve the owning deck's integer id from a session_id string.

    The recipe is ``deck_review_store``'s own, quoted in its module docstring:
    look the ``UserSession`` up, follow contributor -> owner through
    ``SessionManager._get_deck_owner_session`` (which takes a ``UserSession``
    OBJECT and a ``db``, not a string), then read that owner's deck row.  Do not
    write a second implementation of the contributor-following logic.
    """
    session = (
        db.query(UserSession).filter(UserSession.session_id == session_id).first()
    )
    if session is None:
        return None
    owner = get_session_manager()._get_deck_owner_session(db, session)
    deck = (
        db.query(SessionSlideDeck)
        .filter(SessionSlideDeck.session_id == owner.id)
        .first()
    )
    return deck.id if deck is not None else None


def _stamp_findings(
    findings: List[Finding],
    *,
    subject_hash: str,
    slide_index: int,
) -> List[Finding]:
    """Return *findings* with authoritative ``objective``, ``id`` and ``slide_index``.

    Three corrections applied to every model-produced finding:

    * **``objective`` is re-derived from ``CRITERIA``** (§6).  ``Finding``'s
      validator checks ``criterion`` and ``category`` but NOT ``objective``, so a
      model returning ``objective=False`` for ``overflow`` would silently disable
      the whole one-fix-round path, and ``objective=True`` for ``arc_gap`` would
      send a narrative finding to the fixer.  Neither raises.
    * **``id`` is minted with all three arguments** —
      ``make_finding_id(criterion, subject_hash, ordinal)``.  ``ordinal`` is the
      0-indexed position among findings of that same criterion on this subject;
      the default of 0 is a documented trap, and omitting it makes two
      ``overflow`` findings share one id, so the drawer renders one and
      dismissing it marks the other seen.
    * **``slide_index`` comes from the caller**, not the model: the node knows
      which slide it is reviewing and the model can be wrong.
    """
    ordinals: Dict[str, int] = {}
    stamped: List[Finding] = []
    for finding in findings:
        ordinal = ordinals.get(finding.criterion, 0)
        ordinals[finding.criterion] = ordinal + 1
        stamped.append(
            finding.model_copy(
                update={
                    "objective": CRITERIA[finding.criterion].objective,
                    "id": make_finding_id(
                        finding.criterion, subject_hash, ordinal
                    ),
                    "slide_index": slide_index,
                }
            )
        )
    return stamped


def _write_reviewed_row(
    *,
    session_id: str,
    position: int,
    html: str,
    scripts: str,
    findings: List[Finding],
    verdict: str,
    slide_spec: Any,
    initiated_by: Optional[str],
    mutation: DeckMutationContext,
    speaker_notes: Optional[str] = None,
    talk_track: Optional[str] = None,
) -> str:
    """Commit one reviewed slide row and return its content hash.

    Three parameters carry the whole reason this helper exists:

    * ``modified_by=initiated_by`` — ``get_current_user()`` is ``None`` inside
      the graph, and ``write_slide``'s partial-update semantics then *preserve*
      the existing author, which on an INSERT leaves it **NULL**.  The principal
      is resolved once in ``invoke_graph`` and carried in state and in the branch
      payload for exactly this call.
    * ``deck_spec_slide`` takes a **dict** (it is serialised to JSON on write),
      so the payload carries ``slide_spec.model_dump()``, never the pydantic
      object.
    * ``verification_record`` is built by ``build_verification_record`` — the
      ``{content_hash: verdict}`` shape ``get_slide_deck`` reads back with
      ``.get(compute_slide_hash(row.html))``.  A record keyed any other way is
      invisible to the UI **and** pollutes ``get_verification_map``'s flat
      aggregate, which is persisted into save points.

    ``slide_id`` is deliberately not passed: on an UPDATE the existing id is
    preserved, and on an INSERT a fresh uuid4 is generated.
    """
    content_hash = compute_slide_hash(html)
    SlideWriter().write_slide(
        session_id=session_id,
        position=position,
        html=html,
        scripts=scripts or "",
        verification_record=build_verification_record(
            content_hash=content_hash,
            findings=findings,
            verdict=verdict,
        ),
        deck_spec_slide=slide_spec if isinstance(slide_spec, dict) else None,
        modified_by=initiated_by,
        mutation=mutation,
        speaker_notes=speaker_notes,
        talk_track=talk_track,
    )
    return content_hash


def _surface_notice(
    session_id: str, message: str, *, details: Optional[Dict[str, str]] = None
) -> None:
    """Persist a machine-generated advisory as an ``info`` chat message.

    The shipped channel for advisories the user must see, and the graph's ONE
    **ungated** chat writer: it writes on every turn, describe-only included.
    That is the line between this and :func:`_say` — ``_say`` carries a node's
    conversational turn and suppresses it when nobody is listening; this carries a
    machine advisory whose whole value is that it is durable regardless.  Used by
    every non-fatal failure path a **fanned** node can take, because those paths
    cannot write ``error_state``: it is single-writer with no reducer, and two
    branches failing in the same superstep then raise — measured on the
    installed langgraph::

        InvalidUpdateError: At key 'error_state': Can receive only one value per
        step. Use an Annotated key to handle multiple values.

    which would kill the turn, exactly the failure the handler exists to
    prevent.  A chat message is per-row and concurrency-safe, and unlike a
    stream event it survives ``emitter=None`` (the sweeper path).

    Two non-fanned callers use it too — ``foreman_node``'s unreconciled-END notice
    and ``deck_reviewer_node``'s review advisory — because they want exactly these
    semantics and each previously carried its own copy of this write, which is how
    one of them ended up untagged and invisible to the polling client.

    ``request_id`` is stamped because "an advisory the user must see" was only
    half true before it was: ``GET /chat/poll`` reads a turn's chat text through
    ``get_messages_for_request``, which filters on that column, so an untagged
    row was durable and **invisible to every polling client** — the transport the
    deployed app uses.  The value comes from the turn's ``ContextVar``, which
    survives the ``Send`` fan-out this helper is reached from, and is ``None`` on
    the SSE path and the sweeper.  The ``info`` TYPE is unchanged and must stay:
    it is what keeps these notices out of ``_conversation``, so the architect
    never reads a machine advisory back as its own prose.

    ``details`` is the technical half of a plain-language notice (#321): the
    stage, the error class or code, and the request id.  It is persisted as the
    row's ``metadata["details"]`` and shown behind a collapsed disclosure in chat,
    never as the headline.  It never carries exception text.
    """
    try:
        get_session_manager().add_message(
            session_id,
            role="assistant",
            content=message,
            message_type="info",
            request_id=get_chat_request_id(),
            metadata={"details": dict(details)} if details else None,
        )
    except Exception:
        logger.warning("Could not surface a failure notice", exc_info=True)


def _surface_failure_notice(session_id: str, notice: FailureNotice) -> None:
    """Log and persist a plain-language failure notice (#321).

    The only sanctioned way to write a details-bearing notice: it writes the one
    ``graph_failure_notice`` WARNING for the failure, then the ``info`` chat row
    through :func:`_surface_notice` with the notice's ``details`` as the row's
    metadata.  A site that called ``_surface_notice(..., details=...)`` directly
    would skip the log line, which is why an AST test forbids it.

    The log fields go in the **message**, not only in ``extra``: the production
    root logger formats the message alone, so a field that lived only in ``extra``
    would never reach the deployed log.  ``extra`` is kept for any structured
    handler wired later.  ``positions=`` is labelled as positions because the
    values are **0-based**; nobody should read them as slide numbers.  The
    ``request_id`` is the repo's own key for the turn's id.

    Never raises.  A failed log line must not cost the chat row, and
    :func:`_surface_notice` already swallows its own write failure.
    """
    try:
        request_id = notice.details.get("request_id")
        positions = list(notice.positions)
        logger.warning(
            "graph_failure_notice kind=%s stage=%s error=%s positions=%s "
            "request_id=%s session_id=%s",
            notice.kind,
            notice.stage,
            notice.error,
            positions,
            request_id,
            session_id,
            extra={
                "notice_kind": notice.kind,
                "graph_stage": notice.stage,
                "error_class": notice.error,
                "positions": positions,
                "request_id": request_id,
                "session_id": session_id,
            },
        )
    except Exception:
        logger.warning("Could not log a failure notice", exc_info=True)
    _surface_notice(session_id, notice.text, details=notice.details)


def _placehold_failed_position(
    position: int,
    *,
    session_id: str,
    node: str,
    reason: str,
    mutation: DeckMutationContext,
    error: Optional[BaseException] = None,
) -> bool:
    """Commit a terminal placeholder for one failed branch, visibly.

    The single sanctioned way a fanned node marks a position it could not
    deliver: ``commit_placeholder`` (never a hand-rolled marker), detection
    through ``is_placeholder_record`` (never an HTML class), and an ``ERROR``
    stream event.

    Returns ``True`` when the row reads back as a placeholder, which is the only
    case in which the caller may claim ``placeheld_positions``: claiming it
    otherwise would make ``all_positions_committed`` true for a position with no
    row, and the deck would go to review incomplete.  On ``False`` the caller
    returns no state at all and the foreman reconciles the position through
    ``stalled_positions``.

    **Every path that placeholds a position takes this one function and gets the
    same three surfaces**: the row's error marker, an ``ERROR`` stream event, and
    a durable ``info`` chat line (plain language, through
    :func:`_surface_failure_notice`).  All four of them — the three pipeline stages
    (``builder``, ``build_reviewer``, ``fix_reviewer``'s undeliverable-row
    path) and ``placeholder_node``'s stall path.  There is no flag to make one quieter
    than another, deliberately: the emitter is optional and is ``None`` on the
    sweeper path (and in every layer-1 state test), so an event-only surface
    would let a failed position leave a silently missing slide.  The chat notice
    is the only surface that survives ``emitter=None``, and ``error_state`` is
    unavailable to every FANNED path — it is single-writer with no reducer,
    and two branches failing in one superstep would raise
    ``InvalidUpdateError`` and kill the turn (measured).  ``fix_reviewer``
    records it anyway, and ``slide_pipeline_node`` keeps it branch-local
    (``_PIPELINE_LOCAL_KEYS``); that is a difference in what a *caller*
    returns, never in what this function surfaces.

    ``placeholder_node`` used to carry a hand-written copy of this call and
    diverged three ways — a different ``error_message``, the ``ERROR`` event
    after the commit rather than before, and **no durable chat notice at all**,
    so a stalled position was placeheld silently and the only line the user
    received was the deck reviewer's "no narrative issues found".  Hence one
    implementation and a ``reason`` parameter, rather than a fourth copy.

    The ``ERROR`` event is emitted **before** the commit is attempted, so a
    position that cannot even be placeheld is still surfaced.

    So the failure is never silent, whichever node hit it, and the exception is
    logged with its traceback either way.

    **What the user reads (#321).**  The chat line and the event are plain
    language from :func:`placeholder_notice`, numbered 1-based as the UI numbers
    slides, with the technical side (``stage``, ``error``, ``request_id``) behind
    ``details``.  ``position`` is the 0-based position everywhere in data (event
    metadata, the row marker, the log).  The event is emitted before the commit,
    when no placeholder exists yet, so it carries the notice's ``headline``, which
    claims nothing about the slide's state; the chat line, written only after the
    placeholder reads back, carries the full ``text`` and the one
    ``graph_failure_notice`` log record.  ``reason`` is the row's error marker and
    goes to ``commit_placeholder`` verbatim.  ``error`` is the caught exception,
    when there is one: it is used only to recognise a safety-gate block
    (``UnsafeContentError``), and only its class name, never its text, can reach
    the notice.

    ``commit_placeholder`` takes neither ``modified_by`` nor ``deck_spec_slide``
    (Ruling C-15), so these rows ship with a NULL author here too.
    """
    notice = placeholder_notice(
        position,
        stage=node,
        error=reason,
        unsafe=isinstance(error, UnsafeContentError),
        request_id=get_chat_request_id(),
    )
    _emit(
        StreamEventType.ERROR,
        error=notice.headline,
        metadata={"node": node, "position": position, "details": dict(notice.details)},
    )
    writer = SlideWriter()
    try:
        writer.commit_placeholder(
            session_id,
            position,
            error_message=reason,
            mutation=mutation,
        )
        row = writer.get_slide(session_id, position) or {}
    except TurnFencedError:
        raise
    except Exception:
        logger.exception(
            "commit_placeholder failed at position %s; the foreman will "
            "reconcile it",
            position,
        )
        return False
    if not is_placeholder_record(row.get("verification_record")):
        logger.error(
            "Placeholder row at position %s does not read back as a "
            "placeholder; the foreman will reconcile it",
            position,
        )
        return False
    _surface_failure_notice(session_id, notice)
    return True


def _advisory_text(findings: List[Finding]) -> str:
    """Compose the deck-review advisory from findings alone (§5, Ruling C-3).

    ``DeckReviewOutput`` declares ``findings`` and nothing else, so the message is
    composed here.  Shape (#316): plain lines from src/domain/finding_copy.py
    (never a criterion slug), one closing line, then the REVIEWER_DETAILS_SEPARATOR
    section with each reviewer message verbatim — the only actionable slide
    references.  frontend/src/utils/findingText.ts matches exactly this shape to
    collapse the details; the strings are pinned equal by
    tests/unit/test_finding_conformance.py.  This is an ``info`` row, so neither
    replay path (``_conversation``, ``_hydrate_chat_history``) feeds it back to the
    architect.  The empty-list line is byte-identical to before (pinned by
    tests/unit/test_graph_nodes.py::TestDeckAdvisoryIsPlain::
    test_no_findings_line_is_byte_identical; the tour fixture's copy of it is
    pinned separately by tests/unit/test_tour_fixture_script.py), and a silent
    absence is indistinguishable from a review that never ran.
    """
    if not findings:
        return (
            "Deck review complete: no narrative issues found across the deck."
        )
    counts: Dict[str, int] = {}
    for finding in findings:
        line = deck_advisory_issue(finding.criterion)
        counts[line] = counts.get(line, 0) + 1
    total = len(findings)
    lines = [
        f"{DECK_ADVISORY_HEADER_PREFIX}{total} "
        f"{'thing' if total == 1 else 'things'}{DECK_ADVISORY_HEADER_SUFFIX}"
    ]
    for line, count in counts.items():  # first-seen order
        lines.append(f"- {line[:-1]} (noted {count} times)." if count > 1 else f"- {line}")
    lines.append(DECK_ADVISORY_CLOSING)
    text = "\n".join(lines)
    details = [f"- {finding.message}" for finding in findings if finding.message.strip()]
    if details:
        text += REVIEWER_DETAILS_SEPARATOR + "\n".join(details)
    return text


def _skill_findings(output: Any) -> List[Finding]:
    """The ``findings`` list off a review output, defensively."""
    return list(getattr(output, "findings", None) or [])


# ---------------------------------------------------------------------------
# build_branch_payload — pre-copy everything, resolve nothing
# ---------------------------------------------------------------------------


def build_branch_payload(state: dict, position: int) -> Dict[str, Any]:
    """Everything one builder branch needs, copied out of state.

    A ``Send``-reached node cannot see ``GraphState`` (measured: the node saw
    only its payload's keys), so every value it needs is copied here.

    **This function resolves nothing and reads no database.**
    ``architect_node`` already put ``template_layout_html``,
    ``deterministic_css`` and ``resolved_style`` in state once per turn, so this
    only **extracts** the assigned section with ``extract_section``, carries
    ``deterministic_css`` **whole** as the section CSS (§M5 — never pruned), and
    copies the style prose across.  ``design_contract`` does not close that gap:
    it is ids-only, *"WHICH brand, never the compiled content"*.

    The ``SlideSpec`` is looked up **by position** with ``deck_spec.slide_at``,
    never by list index: the two diverge after a delete or a partial
    multi-target rebuild, at which point indexing by list position silently
    briefs a builder for the wrong slide.  ``slide_at`` returning ``None`` is a
    real state and raises, naming the position — the spec and the turn disagree
    and a builder briefed for nothing would produce a plausible wrong slide.

    Only JSON-native values go in (Ruling C-21): the ``SlideSpec``, the design
    contract and the resolved data travel as ``model_dump()`` dicts, and
    ``design_system_active`` as a plain ``bool``.  ``resolved_data`` comes from
    ``state["deck_spec"].resolved_data`` — it is not a state key and must not
    become one (§11).
    """
    spec: Optional[DeckSpec] = state.get("deck_spec")
    if spec is None:
        raise ValueError(
            f"build_branch_payload called for position {position} with no "
            "deck_spec in state; the architect commits the spec before the "
            "foreman dispatches anything"
        )

    slide_spec: Optional[SlideSpec] = spec.slide_at(position)
    if slide_spec is None:
        raise ValueError(
            f"deck_spec has no slide at position {position} "
            f"(spec positions: {sorted(s.position for s in spec.slides)}); "
            "the spec and this turn disagree"
        )

    layout_html = state.get("template_layout_html") or ""
    section_html = ""
    if layout_html and slide_spec.template_section_index is not None:
        try:
            section_html = extract_section(
                layout_html, slide_spec.template_section_index
            )
        except IndexError:
            logger.warning(
                "template_section_index %s is out of range for this layout; "
                "briefing position %s with no section markup",
                slide_spec.template_section_index,
                position,
            )

    branch_payload = {
        "session_id": state["session_id"],
        "graph_release_id": state["graph_release_id"],
        "turn_id": state["turn_id"],
        # The collaboration trace, DECLARED here because a Send-reached node sees
        # only its payload: the slide pipeline and every stage in it cannot read
        # state at all, so an omission here is an unattributed mutation rather
        # than an error.  Copied, never re-resolved — invoke_graph resolved the
        # owner once for the whole turn, and a branch that looked it up again
        # could disagree with its siblings.
        "root_session_id": state.get("root_session_id") or "",
        "actor_session_id": state.get("actor_session_id") or "",
        "initiated_by": state.get("initiated_by"),
        "position": position,
        "slide_spec": slide_spec.model_dump(),
        # assumes/hands_off are inside slide_spec too; they are lifted out
        # because they are the hand-off contract between adjacent slides and
        # the plan names them as first-class payload fields.
        "assumes": slide_spec.assumes,
        "hands_off": slide_spec.hands_off,
        "design_contract": spec.design_contract.model_dump(),
        "resolved_data": spec.resolved_data.model_dump(),
        "section_html": section_html,
        "section_css": state.get("deterministic_css") or "",
        "resolved_style": state.get("resolved_style") or "",
        "design_system_active": bool(state.get("design_system_active")),
    }
    # Only when the deck has one: an old deck's payload is exactly what it was.
    if spec.deck_style is not None:
        branch_payload["deck_style"] = spec.deck_style.model_dump()
        # Branch-only, never a model payload key: a build turn of a styled deck
        # has its content slides' ``white`` ground dropped in code (RA23).
        if state.get("architect_intent") == "build":
            branch_payload["one_ground"] = True
    # Branch-only, never a model payload key (like ``one_ground``): a build turn
    # resets a slide's model-written notes when the builder emits no aside.
    if state.get("architect_intent") == "build":
        branch_payload["notes_reset"] = True
    # AI Gateway MCP connections, branch-only like ``one_ground`` (never a model
    # payload key): the image references this slide's builder may place.  Only
    # a turn that ran the Gateway path carries THIS turn's ``gateway_usage``
    # (the architect writes one entry per pass on it), so every other turn's
    # payload is exactly what it was.  A JSON list (Ruling C-21), never a set.
    # The deck style and the resolved style are the slide's too: a reference in
    # either is one the builder may place.
    #
    # The architect's generate_image tool widens the gate: a turn whose tool
    # made images carries the allow-list too, and the images it made are known.
    # A turn whose tool was bound but never called made none, so its payload is
    # exactly what it was.  Such a turn also carries ``turn_image_sources``
    # (R10), branch-only like ``gateway_known_images`` and never a model payload
    # key: the sorted sources of the turn's tool images, which picks the
    # builder's "not placed" wording.  A Gateway-only turn carries no
    # ``turn_image_sources`` (its payload is exactly what it was), and the
    # builder reads the absence as the Gateway's.
    gateway_turn = bool(scoped_vals(state, "gateway_usage"))
    generated = _turn_generated_tokens(state)
    if gateway_turn or generated:
        branch_payload["gateway_known_images"] = sorted(
            refs_in(branch_payload["slide_spec"])
            | refs_in(section_html)
            | refs_in(branch_payload.get("deck_style"))
            | refs_in(branch_payload["resolved_style"])
            | _turn_tool_images(state)
        )
    if generated:
        branch_payload["turn_image_sources"] = _image_sources(
            gateway=gateway_turn, generated=True
        )
    # Ask Tellr: the builder edits this slide from its stored HTML, told what to
    # change.  Only the instruction travels: builder_node reads the row when its
    # build runs, so the slide's HTML never rides the payload or the checkpoint.
    # A position without one has no key, so its payload is exactly what it was.
    instruction = scoped_vals(state, "edit_instructions").get(position)
    if instruction:
        branch_payload["edit_instruction"] = instruction
        # What the user pointed at on the stage, branch-only like ``one_ground``
        # (never a model payload key): this turn's elements and the stage slide's
        # id, so builder_node marks them only on the row they were pointed at.
        # Both or neither, and only with an instruction, since only an edit reads
        # the row.  A stage-less turn, or a number-only snapshot, has no id.
        elements = scoped_vals(state, "stage_elements")
        stage_slide_id = (scoped_vals(state, "stage_slide") or {}).get("slide_id")
        if elements and stage_slide_id:
            branch_payload["stage_elements"] = [dict(element) for element in elements]
            branch_payload["stage_slide_id"] = stage_slide_id
    return branch_payload


# ---------------------------------------------------------------------------
# architect_node
# ---------------------------------------------------------------------------


# The refusal for an edit spec that drops or renumbers slides.  An edit may ADD
# slides (#314), so the sentence names only what is still refused.
_POSITIONS_CHANGED_TEXT = (
    "I could not apply that edit: it would have removed or renumbered slides, "
    "and an edit only adds slides or changes the ones that are there. Nothing "
    "has been changed."
)

# An edit spec the alignment cannot read without guessing (#314, D1), by
# ``AlignmentRefused.code``: the degrade code and the user's sentence.
# ``removes_slides`` is caught earlier by the position-set guard; it falls back
# to that guard's refusal should it ever get here.
_ALIGNMENT_REFUSALS = {
    "ambiguous": (
        "edit_insert_ambiguous",
        "I could not tell which of the existing slides I was changing and where "
        "the new slide goes, so nothing has been changed. Ask me to add the slide "
        "on its own first, then for the other change.",
    ),
    "moves_slides": (
        "edit_spec_moves_slides",
        "I could not apply that edit: it would have moved existing slides, and an "
        "edit only adds slides or changes the ones that are there. Nothing has "
        "been changed.",
    ),
}

# What a refused edit without operations tells the MODEL (spec §4: "the problem
# tells the model to list the changes as operations").  The user's sentence above
# and ``error_state`` keep their text; only the retry's problem (and the refusal
# row's, which the next turn's note replays) says this.  Each problem says what
# went wrong and then how to answer instead — never that the change cannot be
# made, because as operations it can: the prompt's ``rejected_edit`` rule turns
# "cannot be done" into a ``discuss`` that tells the user deleting or moving is
# impossible, the very symptom operations exist to remove.  So the alignment's
# own detail ("removing slides is not supported", "an edit cannot move a slide")
# reaches ``error_state`` only, never the model.
_AS_OPERATIONS = (
    "return this edit as `operations` (insert, update, delete, replace or move, "
    "at the positions of current_deck_spec) instead of a revised deck_spec: "
    "removing a slide is a delete and reordering slides is a move"
)

# What the alignment could not read, by ``AlignmentRefused.code``, in the model's
# terms and with no verdict on what an edit may do.
_ALIGNMENT_PROBLEM_DETAILS = {
    "ambiguous": (
        "your revised deck_spec can be matched to current_deck_spec in more than "
        "one way, so it is unclear which slides are new and which were changed"
    ),
    "moves_slides": (
        "your revised deck_spec moves a slide: one of its slides is a copy of a "
        "different slide of current_deck_spec"
    ),
    "removes_slides": (
        "your revised deck_spec has fewer slides than current_deck_spec"
    ),
}


def _as_operations_problem(code: str, what_went_wrong: str) -> OperationProblem:
    """A refused full-spec edit's problem: what went wrong, then answer as operations."""
    return OperationProblem(code, (), f"{what_went_wrong}; {_AS_OPERATIONS}")

# The two ways a row write planned against the committed rows can fail to land
# (#314 D4).  The insert shift and the operations layout share the CODES, so an
# operator sees one code per cause whichever path wrote.  They do not share the
# sentences (C11): the insert shift's predate the operations path and are kept
# byte for byte, but "I have not added the slide" is false of a delete or a move,
# so the operations layout says the edit-neutral twin.  The rows-changed one is
# NOT a failure: the deck moved under the planner (a panel edit while the
# architect thought), so nothing the model could fix.
_ROWS_CHANGED_DEGRADE = {
    "code": "insert_rows_changed",
    "message": "the committed rows are not the rows the insert was "
    "planned against",
    "user": (
        "The deck changed while I was planning, so I have not added "
        "the slide. Nothing has been changed; please ask again."
    ),
}
_OPERATIONS_ROWS_CHANGED_DEGRADE = {
    "code": "insert_rows_changed",
    "message": "the committed rows are not the rows the edit was planned against",
    "user": (
        "The deck changed while I was planning, so I have not made that edit. "
        "Nothing has been changed; please ask again."
    ),
}


def _rows_failed_degrade(exc: Exception, *, operations: bool = False) -> Dict[str, str]:
    """The refusal for a row write that raised anything else (the type, never the text).

    *operations* selects the operations layout's edit-neutral sentence (C11).
    """
    return {
        "code": "insert_rows_failed",
        "message": type(exc).__name__,
        "user": (
            "I could not make that edit, so nothing has been changed. "
            "Please try asking again."
            if operations
            else "I could not add the slide, so nothing has been changed. "
            "Please try asking again."
        ),
    }


# The planning refusals the model can fix (spec §5), by degrade code: operations
# problems (and the DeckSpec problems composing reports with them), template
# binding errors, today's alignment and position-set refusals of a full-spec
# edit, and an edit that returned neither operations nor a spec (a slip the new
# prompt's "deck_spec is not needed" invites).  The full-spec and spec-less ones
# tell the model to answer with operations (_AS_OPERATIONS).  On one of these
# the architect is asked ONCE more, told what it answered and exactly why that
# was refused, and the turn degrades only if the second answer is refused too.
# Everything else is the deck's state, not the answer's — no persisted spec, a
# spec the rows have outgrown, and a row write that did not land — so asking
# again would only spend a model call to reach the same refusal.
RETRYABLE_EDIT_CODES = frozenset(
    {
        "edit_operations_rejected",
        "invalid_slide_type_binding",
        "edit_insert_ambiguous",
        "edit_spec_moves_slides",
        "edit_spec_positions_changed",
        "edit_without_revised_spec",
    }
)

# What of a refused answer the retry hands back as ``your_previous_answer``
# (spec §5): what the answer asked for, not its prose or its whole spec.
_PREVIOUS_ANSWER_FIELDS = {"intent", "operations", "deck_changes", "target_positions"}


def _binding_problems(binding_errors: Sequence[str]) -> Tuple[OperationProblem, ...]:
    """Template binding errors as problems: one per bad slide, naming no position.

    The slide may not have a persisted position (an insert, a build), and the
    error already numbers it.
    """
    return tuple(
        OperationProblem("invalid_slide_type_binding", (), error) for error in binding_errors
    )


def _refusal_problems(degrade: Dict[str, Any]) -> Tuple[OperationProblem, ...]:
    """Why *degrade* refused, as problems: what a retry is told and the row records.

    A planning refusal carries its own under ``"problems"`` (an operations list's,
    one per binding error, and for an edit without operations — refused by the
    alignment or the position-set guard, or carrying no spec at all — one that
    says what went wrong and to answer with operations).  Any other refusal is
    one problem: its code and its model-facing message.
    """
    problems = degrade.get("problems")
    if problems:
        return tuple(problems)
    return (OperationProblem(degrade["code"], (), degrade["message"]),)


def _problem_payload(problem: OperationProblem) -> Dict[str, Any]:
    """*problem* as the JSON the model is shown and the row stores (spec §5)."""
    return {
        "code": problem.code,
        "positions": list(problem.positions),
        "detail": problem.detail,
    }


# The opening of an operations refusal (spec §5).  What follows it is the
# problems, one clause each, in the user's slide numbers.
_OPERATIONS_REJECTED_PREFIX = (
    "I couldn't apply that edit, so nothing in the deck has changed: "
)


def _operations_rejected(
    problems: OperationProblems, slide_numbering: List[Dict[str, int]]
) -> Dict[str, Any]:
    """The degrade for an operations list that does not check out (spec §4-§5).

    Two audiences, two texts.  The user gets ``problem_sentence``'s clauses,
    numbered off ``slide_numbering`` — the deck as the user saw it when they
    wrote the message, which is also what every operation's positions count, so
    a gapped deck's position 5 is "slide 3" and not "slide 6".  ``error_state``
    gets the model-facing details, in positions, which is what an operator
    reading the turn needs and what the model itself can act on.  The deck's
    size is the numbering's: the slides the user can see, rows when the deck
    has any.  The problems themselves travel too, for the retry and the row.
    """
    numbers = {entry["position"]: entry["slide_number"] for entry in slide_numbering}
    count = len(slide_numbering)
    return {
        "code": "edit_operations_rejected",
        "message": "; ".join(problem.detail for problem in problems.problems),
        "user": (
            _OPERATIONS_REJECTED_PREFIX
            + "; ".join(
                problem_sentence(problem, numbers, count) for problem in problems.problems
            )
            + "."
        ),
        "problems": problems.problems,
    }


def _degrade_edit(
    state: dict,
    updates: Dict[str, Any],
    degrade: Dict[str, Any],
    *,
    extra_metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Turn an edit that cannot be applied into a discussion, said on both surfaces.

    Mutates *updates* (and returns it); callers then ``return updates`` so the
    node's state keys stay visible in the node itself.

    The row records why (spec §7): ``metadata={REFUSAL_METADATA_KEY: {"code",
    "problems"}}``, the problems being the ones a retry is handed
    (:func:`_refusal_problems`).  ``_conversation`` replays them to the
    architect next turn as a note after the refusal.

    *extra_metadata* rides on the row and on the event beside that key: the
    images the turn's ``generate_image`` tool made (:data:`GENERATED_IMAGES_METADATA_KEY`),
    which the user can still see and use when the edit that would have placed
    them is refused.  ``None`` leaves both exactly as they were.
    """
    # An edit that cannot be applied.  Degrade to a discussion turn rather
    # than routing to a foreman that would cover no positions and reach deck
    # review on an unbuilt deck — or dispatch a builder against a brief that
    # describes another slide.  ONE degrade path for every cause,
    # deliberately: several shapes of the same refusal would be several things
    # to keep in step.  Only the code and the sentence differ, and the
    # sentence differs because telling a user with a visible deck that no
    # specification could be found would be false.
    updates["architect_intent"] = "discuss"
    updates["architect_message"] = degrade["user"]
    updates["error_state"] = {
        "node": "architect",
        "code": degrade["code"],
        "message": degrade["message"],
    }
    # A failed shift degrades AFTER the edit's targets were set, and a refused
    # edit rebuilds nothing.
    updates["target_positions"] = None
    # The refusal is the ONLY thing said (spec §7).  A build's or an edit's own
    # line ("Editing slide 2.") waits until its plan has landed, so on a refusal
    # it was never said — saying it would tell the user an edit is under way and
    # then nothing happens.  The refusal is SAID, on the same two surfaces the
    # model's line would have taken, or the user is shown nothing for a turn
    # that called the model.  A describe-only turn stays silent the same way the
    # model's line does: _say suppresses it and the sweeper has no emitter.
    _emit(StreamEventType.ASSISTANT, content=degrade["user"],
          metadata={"node": "architect", "intent": "discuss", **(extra_metadata or {})})
    refusal = {
        "code": degrade["code"],
        "problems": [_problem_payload(p) for p in _refusal_problems(degrade)],
    }
    _say(
        state,
        degrade["user"],
        metadata={REFUSAL_METADATA_KEY: refusal, **(extra_metadata or {})},
    )
    return updates


@dataclass(frozen=True)
class _EditPlan:
    """An edit given as operations that has passed every check (spec §4 steps 2-3).

    Two numberings, and which field is in which is the point:

    * ``spec`` and ``rebuild`` are in the numbering of the deck the edit
      produces — ``rebuild`` is the positions of ``spec`` to build.  That is
      ``0..m-1`` after a re-stamp, or the persisted positions when
      ``keeps_positions`` (C10: an identity layout re-stamps nothing, so a gapped
      deck's rows and spec keep agreeing and the next turn is not
      ``spec_positions_stale``).  ``edit_instructions`` is keyed in the same
      numbering: the updates that carry an instruction, which the builder edits
      from the row that lands at that position (Ask Tellr).
    * ``layout`` is ``apply_operations``' own, in PERSISTED positions: entry *i*
      is the persisted position whose row lands at index *i*, ``None`` a new
      slide.  The writer takes row indices, so ``_apply_edit_plan`` maps it (C7).

    ``references_map`` takes a persisted position — what the user's message and
    its resolved ``slide_references`` count — to its position in ``spec``; a
    deleted slide has no entry.  ``brand`` is the brand of ``spec``'s contract,
    re-resolved when the edit changed it, and every later step must use it rather
    than the brand the turn started with.

    ``keeps_positions`` cannot be derived from the other fields: a re-stamped
    deck that only lost its last slides has ``spec`` positions equal to its
    ``layout`` too, and is a layout the rows must still follow.
    """

    spec: DeckSpec
    layout: Tuple[Optional[int], ...]
    rebuild: Tuple[int, ...]
    references_map: Dict[int, int]
    brand: Dict[str, Any]
    keeps_positions: bool
    edit_instructions: Dict[int, str]


#: The class of every slide's frame (``<div class="slide">``), whatever the
#: template: a deck style may scope a piece under it, but never owns it.
_SLIDE_FRAME_CLASS = "slide"


def _stranded_style_classes(
    prior_spec: DeckSpec,
    composed: DeckSpec,
    result: OperationsResult,
    committed_rows: List[Dict[str, Any]],
    style_block: str,
) -> Optional[OperationProblems]:
    """Classes the composed deck style drops that a kept, non-rebuilt slide uses.

    Spec §5: a slide still using a class the new style drops would silently lose
    its styling, so every such slide needs an ``update`` in the same edit.  Kept
    means ``result.layout`` carries the slide over and ``result.rebuild`` does not
    list it; a moved slide is kept, as its row travels whole.  The problem's
    positions are the PERSISTED ones, which the rows are at (the caller has
    passed the persisted-spec guards).

    Every class the style stops naming counts — the ``dk-`` pieces and the
    unprefixed classes inside them alike (a code block's ``.dk-code .kw`` token
    spans: renaming ``kw`` strips the keyword colour from every kept slide) —
    except the classes something else styles anyway (Ruling R22): the template's
    own, those of *style_block* (the composed contract's template CSS), and the
    slide frame's ``slide``.  A style that stops scoping a piece under one of
    those (``.slide .dk-note`` to ``.dk-note``) strips nothing from a slide.
    ``None`` when nothing is stranded.
    """
    html_by_position = {
        row.get("position"): row.get("html") or "" for row in committed_rows
    }
    rebuilt = set(result.rebuild)
    kept_rows = {
        position: html_by_position.get(position, "")
        for index, position in enumerate(result.layout)
        if position is not None and index not in rebuilt
    }
    styled_elsewhere = css_class_names(style_block) | {_SLIDE_FRAME_CLASS}
    stranded = {
        name: positions
        for name, positions in dropped_classes_in_use(
            prior_spec.deck_style, composed.deck_style, kept_rows
        ).items()
        if name not in styled_elsewhere
    }
    if not stranded:
        return None
    return OperationProblems(
        tuple(
            dropped_class_problem(name, positions)
            for name, positions in stranded.items()
        )
    )


def _deck_changes_of(
    state: dict, out: Any, prior_spec: DeckSpec
) -> Optional[DeckChanges]:
    """The answer's ``deck_changes``, plus a contract given only in ``deck_spec`` (C19).

    The prompt commits a confirmed contract inside ``deck_spec`` on a build and in
    ``deck_changes.design_contract`` on an edit (its DESIGN SYSTEMS block said
    "inside deck_spec" only until the ``edit-ops-b`` follow-up).  This is a
    tolerance for an operations answer that still puts it in ``deck_spec``: it
    would lose the contract, since the operations path reads nothing else of
    ``deck_spec`` — and it still reads nothing else: not its slides, not its
    other deck-level fields.  So when ``deck_changes`` sets no contract and
    ``deck_spec`` carries one whose ids differ from the persisted spec's, that
    contract is the edit's.  The same contract is no change and adopts nothing,
    so an echoed spec cannot turn ``nothing_to_do`` into a no-op edit.

    Returns a copy; the answer is not mutated, so a retry plans from it afresh.
    """
    changes = out.deck_changes
    adopted = _contract_from_deck_spec(out, prior_spec)
    if adopted is None:
        return changes
    logger.info(
        "operations_contract_from_deck_spec: the architect's operations answer "
        "sets no deck_changes.design_contract but its deck_spec carries %s (the "
        "persisted spec has %s); committing that contract",
        _contract_ids(adopted),
        _contract_ids(prior_spec.design_contract),
        extra={"session_id": state.get("session_id")},
    )
    return (changes or DeckChanges()).model_copy(update={"design_contract": adopted})


def _contract_from_deck_spec(
    out: Any, prior_spec: DeckSpec
) -> Optional[DesignContractRef]:
    """The contract C19 adopts from an operations answer's ``deck_spec``, else ``None``.

    :func:`_deck_changes_of`'s rule without its log, so the deck-style sanitiser
    can find the contract an edit commits before the answer is planned without
    saying "committing that contract" twice.
    """
    changes = out.deck_changes
    if changes is not None and changes.design_contract is not None:
        return None
    spec = out.deck_spec
    if spec is None or _contract_ids(spec.design_contract) == _contract_ids(
        prior_spec.design_contract
    ):
        return None
    return spec.design_contract


def _plan_operations_edit(
    state: dict,
    out: Any,
    prior_spec: DeckSpec,
    committed_rows: List[Dict[str, Any]],
    brand: Dict[str, Any],
    slide_payload: Dict[str, Any],
) -> _EditPlan | OperationProblems:
    """Plan an edit given as ``operations``/``deck_changes``; say and write nothing.

    The planning half of the operations path (spec §4 steps 2-3), kept free of
    side effects so that a refused plan leaves nothing behind and the caller can
    plan a second answer from the same inputs: no emit, no ``_say``, no row or
    deck write.  It reads brand bytes, and only when the edit changes the
    contract.

    1. ``apply_operations`` over the persisted slides.  ``operations=None`` is the
       empty list, which is the identity (C6), so a ``deck_changes``-only edit
       composes the same slides.
    2. ``compose_edit_spec``: the persisted spec, plus the ``deck_changes``
       fields that are set, plus the composed slides, re-validated.  The one
       field ever read out of ``deck_spec`` is a new ``design_contract`` that
       ``deck_changes`` does not set (C19, :func:`_deck_changes_of`).
    3. The brand of the composed contract, by the node's own re-resolve rule.
       Then, on the same contract, a new deck style may not drop a class a kept
       slide still uses (:func:`_stranded_style_classes`).
    4. The template bindings, completed and checked on the COMPOSED spec — an
       inserted slide is checked like any other.  A binding error becomes an
       ``invalid_slide_type_binding`` problem, so it degrades (and can be
       retried) exactly like a faulty operation.
    5. The numbering decision (C10), and the targets and edit instructions in it.

    Every refusal is returned as ``OperationProblems``, never raised.  It is
    called only after the persisted-spec guards, which is what lets it treat the
    persisted spec's positions as the committed rows' (``committed_rows`` is not
    re-checked here; ``_apply_edit_plan`` maps onto it).  The user's numbering
    (``slide_payload``) is the caller's to apply to a refusal.
    """
    result = apply_operations(prior_spec.slides, out.operations or [])
    if isinstance(result, OperationProblems):
        return result
    deck_changes = _deck_changes_of(state, out, prior_spec)
    composed = compose_edit_spec(prior_spec, result, deck_changes)
    if isinstance(composed, OperationProblems):
        return composed

    # Today's rule, applied to the composed spec: the deck binds against the
    # template it will actually use, so a restyle in deck_changes re-resolves.
    # Compared with what the inbound brand was resolved FOR, not with the
    # persisted contract: a session whose own selection differs from the spec's
    # resolves the spec's on an edit, exactly as the full-spec path does.
    if _contract_ids(composed.design_contract) != brand.get("resolved_for"):
        brand = _resolve_brand(composed.design_contract)

    # Spec §5 (R7, C17): a restyle may not strand a kept slide.  Checked only
    # when this edit brings a deck style and there was one to drop from, and
    # never on a contract change: that rebuilds every slide (classify_spec_change,
    # later), so its fresh style strands nothing.  The composed spec's contract
    # decides, wherever the answer gave it (C19).  After the re-resolve, so the
    # template classes it leaves out (R22) are the composed contract's.
    if (
        deck_changes is not None
        and deck_changes.deck_style is not None
        and prior_spec.deck_style is not None
        and _contract_ids(composed.design_contract)
        == _contract_ids(prior_spec.design_contract)
    ):
        stranded = _stranded_style_classes(
            prior_spec, composed, result, committed_rows, brand["style_block"]
        )
        if stranded is not None:
            return stranded

    # While the composed spec is still numbered 0..m-1, so an error's "slide N"
    # is that slide's number in the deck the edit produces.  On an identity
    # layout that is also the user's own number, which position + 1 on a gapped
    # deck is not.  complete_index_only_bindings mutates; `composed` is
    # compose_edit_spec's fresh copy, so nothing the caller holds changes.
    complete_index_only_bindings(composed, brand["section_inventory"])
    binding_errors = invalid_slide_bindings(composed, brand["section_inventory"])
    if binding_errors:
        # One problem per bad slide, naming no persisted position: the slide may
        # not have one (an insert), and the detail already numbers it.
        return OperationProblems(_binding_problems(binding_errors))

    persisted = tuple(sorted(slide.position for slide in prior_spec.slides))
    if result.layout == persisted:
        # C10: the identity — the same persisted positions, in order, no new
        # slide — moves no row, so the spec must not move either.  Each composed
        # slide takes back the persisted position it came from, the targets are
        # those positions, and nothing reaches the row writer.  This is today's
        # equal-length rule (#314 D1: an edit that adds nothing keeps positions);
        # re-stamping a gapped (0, 2, 5) deck to 0..2 would leave its rows behind
        # and brief a builder at a position with no row.
        spec = composed.model_copy(
            update={
                "slides": [
                    slide.model_copy(update={"position": position})
                    for slide, position in zip(composed.slides, result.layout)
                ]
            }
        )
        rebuild = tuple(result.layout[index] for index in result.rebuild)
        # Mapped as `rebuild` is: the instruction is the builder's at the
        # persisted position, where the row it edits stays.
        edit_instructions = {
            result.layout[index]: instruction for index, instruction in result.edits
        }
        references_map = {position: position for position in persisted}
        keeps_positions = True
    else:
        # Anything else re-stamps 0..m-1, rows and spec together, as an insert
        # does today: the composed spec already is that numbering.
        spec = composed
        rebuild = tuple(result.rebuild)
        # The new index, which is where apply_slide_layout moves the updated row.
        edit_instructions = dict(result.edits)
        references_map = {
            position: index
            for index, position in enumerate(result.layout)
            if position is not None
        }
        keeps_positions = False

    # The model's own targets are never honoured here: the operations say what
    # is built, and a target counted in the pre-message numbering would rebuild
    # (and destroy the hand edits on) a slide that only moved.  A difference is
    # logged, as on the insert path.  An empty list is no claim — an edit given
    # as operations needs no targets, and warning on every one would bury the
    # answers that do disagree.
    model_targets = sorted(set(out.target_positions))
    if model_targets and model_targets != list(rebuild):
        logger.warning(
            "operations_targets_disagree: the model targeted positions %s but its "
            "operations build %s; building %s",
            model_targets,
            list(rebuild),
            list(rebuild),
            extra={"session_id": state.get("session_id")},
        )

    return _EditPlan(
        spec=spec,
        layout=tuple(result.layout),
        rebuild=rebuild,
        references_map=references_map,
        brand=brand,
        keeps_positions=keeps_positions,
        edit_instructions=edit_instructions,
    )


def _apply_edit_plan(
    state: dict,
    plan: _EditPlan,
    committed_rows: List[Dict[str, Any]],
    updates: Dict[str, Any],
) -> Optional[Dict[str, str]]:
    """Land *plan*: lay the rows out as it says, then target what it builds.

    Returns ``None`` once the plan has landed, with ``target_positions`` and
    ``edit_instructions`` set on *updates*; otherwise the degrade the caller hands
    to ``_degrade_edit``, with nothing written.  Both are set only here because
    they name rows, and a plan whose rows did not move names rows that are not
    there.

    **The rows** (spec §4 step 4, §6).  An identity layout (``keeps_positions``)
    writes nothing: builders overwrite the updated rows in place, as on today's
    equal-length edit.  Anything else is ONE ``SlideWriter.apply_slide_layout``
    transaction — rows moved, deleted and opened as pending placeholders, the
    composed spec and the version bump, or nothing — before any builder is
    dispatched and before ``classify_spec_change``, so a deck-level re-review
    reads each slide's own HTML against its own composed entry.

    The writer is called whatever the top-of-node read returned, exactly as the
    insert shift is: that read swallows errors and returns ``[]``, and the writer
    re-reads in its own transaction and refuses rows the node did not plan
    against.  A deck with no rows at all (described, not yet built) has nothing
    to move: every slot is new to the writer, which then only takes the spec.
    """
    session_id = state["session_id"]
    if not plan.keeps_positions:
        try:
            # The plan's persisted positions as the writer's row INDICES (C7),
            # for the layout and for the operation it is recorded as.  The rows
            # are in position order and, past the persisted-spec guard, at
            # exactly the persisted spec's positions, so the lookup is total; a
            # miss would mean the guard was bypassed, and it fails closed (a
            # KeyError, a write that never starts) rather than reading a missing
            # row as a new one and deleting the slide that was there.
            if committed_rows:
                row_index = {
                    row.get("position"): index for index, row in enumerate(committed_rows)
                }
                row_layout = [
                    None if position is None else row_index[position]
                    for position in plan.layout
                ]
            else:
                row_layout = [None] * len(plan.layout)
            SlideWriter().apply_slide_layout(
                session_id,
                row_layout,
                deck_spec=plan.spec.to_json(),
                expected_rows=[
                    (row.get("slide_id"), row.get("content_hash"))
                    for row in committed_rows
                ],
                created_by=state.get("initiated_by"),
                mutation=_deck_mutation_context(
                    session_id,
                    state.get("graph_release_id"),
                    operation=layout_mutation_operation(row_layout, len(committed_rows)),
                    object_type="deck",
                ),
            )
        except TurnFencedError:
            raise
        except SlideRowsChangedError:
            # Caught before Exception: it IS a RuntimeError, and a deck someone
            # changed mid-plan is not a failure — nor something a retry can fix.
            logger.warning(
                "The deck's rows changed while the architect planned an edit; "
                "nothing was laid out",
                exc_info=True,
                extra={"session_id": session_id},
            )
            return dict(_OPERATIONS_ROWS_CHANGED_DEGRADE)
        except Exception as exc:
            _raise_if_persisted_runtime_failure(exc)
            logger.exception("Laying out the rows for an operations edit failed")
            return _rows_failed_degrade(exc, operations=True)
        logger.info(
            "Laid out the rows for an operations edit as %s (persisted positions "
            "%s); building %s",
            row_layout,
            list(plan.layout),
            list(plan.rebuild),
            extra={"session_id": session_id},
        )
    # Possibly empty: a delete- or move-only edit builds nothing, and `[]` (not
    # None, which would cover every position) sends the foreman straight to deck
    # review.
    updates["target_positions"] = list(plan.rebuild)
    # The updates the builder edits from their (now laid out) rows, as a copy:
    # the plan is frozen, and its dict must not become state's.
    updates["edit_instructions"] = scoped(state["turn_id"], dict(plan.edit_instructions))
    return None


def _say_architect_message(
    state: dict, message: str, intent: str, *, metadata: Optional[Dict[str, Any]] = None
) -> None:
    """Say the architect's own message for the turn, on both surfaces.

    BOTH surfaces, and the pairing is the fix.  The event is what an SSE client
    sees as it happens; the row is what a POLLING client sees at all, and what
    the architect reads back next turn as its own words.  An emit without a row
    is the shape that shipped: the model was called, the turn completed, and the
    user saw nothing.

    WHEN it is said is the caller's (spec §7): straight away on a turn that
    plans nothing, and on a build or an edit only once the plan has landed.

    *metadata* goes on BOTH surfaces too (the event's beside its ``node`` and
    ``intent``): the images the turn generated
    (:data:`GENERATED_IMAGES_METADATA_KEY`), which each transport renders under
    the reply.  ``None`` says the message exactly as before.
    """
    _emit(StreamEventType.ASSISTANT, content=message,
          metadata={"node": "architect", "intent": intent, **(metadata or {})})
    _say(state, message, metadata=metadata)


# What an edit's retry is told when the sanitiser kept nothing of its
# ``deck_changes.deck_style`` (Ruling R4); the sanitiser's notes follow it.
_DECK_STYLE_DROPPED_PREFIX = "deck_changes.deck_style was dropped: "


def _design_system_active_for(
    contract: Optional[DesignContractRef], brand: Dict[str, Any]
) -> bool:
    """Whether *contract* resolves to a design system, as its brand would say.

    *brand*'s own flag when *contract* is the one it was resolved for; otherwise
    the style source alone is resolved, exactly as :func:`_resolve_brand` would
    resolve it.  Never ``_resolve_brand`` itself: a contract's template bytes are
    resolved once per turn, by the planner that commits it.
    """
    if _contract_ids(contract) == brand.get("resolved_for"):
        return brand["design_system_active"]
    from src.services.agent_resolution import resolve_style_source

    style = resolve_style_source(_agent_config_for(_with_default_template(contract)))
    return bool(style.design_system_active)


def _sanitise_answer_deck_style(
    out: Any,
    session_id: str,
    *,
    prior_spec: Optional[DeckSpec],
    brand: Dict[str, Any],
) -> Tuple[Any, Optional[Tuple[str, ...]]]:
    """*out* with ``deck_spec.deck_style`` and ``deck_changes.deck_style`` sanitised.

    Applied to every answer, the retry's included, BEFORE it is planned, so no
    check, commit or ``deck.css`` write ever reads a deck style the sanitiser has
    not passed, and a retry's ``your_previous_answer`` echoes the cleaned answer.
    Each style is cleaned under the design-system flag of the contract it would
    commit with (Ruling R3: on a design system ``:root`` goes too, or it would
    replace the template's in the post-commit merge): ``deck_spec``'s own
    contract, and for ``deck_changes`` the composed spec's — its own contract,
    else the one C19 adopts from ``deck_spec``, else the persisted spec's.  Each
    note is logged.

    Returns the cleaned copy (*out* itself when it carries no style, so an old
    deck resolves and logs nothing more), and the notes when the sanitiser kept
    nothing of ``deck_changes.deck_style`` — an edit whose only change that was
    is refused for it (R4), one with other changes applies them without it (R31,
    :func:`_plan_answer`) — else ``None``.  A build whose ``deck_spec`` style is
    dropped commits ``deck_style=None`` and builds.
    """
    update: Dict[str, Any] = {}
    dropped: Optional[Tuple[str, ...]] = None
    spec = out.deck_spec
    if spec is not None and spec.deck_style is not None:
        cleaned, _ = _sanitise_logged(
            "deck_spec",
            spec.deck_style,
            _design_system_active_for(spec.design_contract, brand),
            session_id,
        )
        update["deck_spec"] = spec.model_copy(update={"deck_style": cleaned})
    changes = out.deck_changes
    if changes is not None and changes.deck_style is not None:
        cleaned, notes = _sanitise_logged(
            "deck_changes",
            changes.deck_style,
            _design_system_active_for(_committed_edit_contract(out, prior_spec), brand),
            session_id,
        )
        if cleaned is None:
            dropped = notes
        update["deck_changes"] = changes.model_copy(update={"deck_style": cleaned})
    if not update:
        return out, None
    return out.model_copy(update=update), dropped


def _sanitise_logged(
    field: str, style: Any, design_system_active: bool, session_id: str
) -> Tuple[Any, Tuple[str, ...]]:
    """``sanitise_deck_style``, with each note logged against *field* and the session."""
    cleaned, notes = sanitise_deck_style(style, design_system_active=design_system_active)
    for note in notes:
        logger.info(
            "deck_style_sanitised: the architect's %s.deck_style: %s",
            field,
            note,
            extra={"session_id": session_id},
        )
    if cleaned is None:
        logger.warning(
            "deck_style_dropped: nothing of the architect's %s.deck_style could be "
            "kept (%d note(s))",
            field,
            len(notes),
            extra={"session_id": session_id},
        )
    return cleaned, notes


def _resanitise_carried_deck_style(
    plan: "_EditPlan", out: Any, session_id: str
) -> "_EditPlan":
    """*plan* with the deck style it carries from the persisted spec re-sanitised.

    An operations edit that brings no ``deck_changes.deck_style`` keeps the
    persisted one, which was sanitised under the contract it was committed with.
    When this edit moves the deck onto a design system, that style may still hold
    a ``:root`` palette, which the post-commit merge would let replace the
    template's ``:root`` (Ruling R3, C11).  So the carried style is sanitised again
    under the committed contract's flag (``plan.brand``).  Ruling R18: this runs on
    every carried style, not only when the flag differs from the inbound brand's,
    because the inbound brand is the session's contract and need not be the one
    the style was committed under.  It is a no-op otherwise: a sanitised style
    comes back unchanged under the same or a looser flag.  A style that cleans to
    nothing commits as ``deck_style=None``; the edit is not refused, since it asked
    for a contract change, not a restyle.  The plan's spec is what
    ``_apply_edit_plan`` persists, so the cleaned spec replaces it there too.
    """
    carried = plan.spec.deck_style
    changes = out.deck_changes
    if carried is None or (changes is not None and changes.deck_style is not None):
        return plan
    cleaned, notes = sanitise_deck_style(
        carried, design_system_active=plan.brand["design_system_active"]
    )
    if cleaned is carried:
        return plan
    for note in notes:
        logger.info(
            "deck_style_resanitised: the persisted deck style carried into contract "
            "%s: %s",
            _contract_ids(plan.spec.design_contract),
            note,
            extra={"session_id": session_id},
        )
    if cleaned is None:
        logger.warning(
            "deck_style_dropped: nothing of the persisted deck style could be kept "
            "under contract %s (%d note(s)); committing deck_style=None",
            _contract_ids(plan.spec.design_contract),
            len(notes),
            extra={"session_id": session_id},
        )
    return dataclass_replace(plan, spec=plan.spec.model_copy(update={"deck_style": cleaned}))


def _changes_beside_deck_style(out: Any, prior_spec: DeckSpec) -> bool:
    """Whether an operations edit changes anything but ``deck_changes.deck_style``.

    Ruling R31: an operation, any other ``deck_changes`` field that is set, or a
    contract C19 adopts from ``deck_spec`` — whatever ``compose_edit_spec`` would
    count as a change once the style is gone.
    """
    if out.operations:
        return True
    changes = out.deck_changes
    if changes is not None and any(
        getattr(changes, name) is not None
        for name in DeckChanges.model_fields
        if name != "deck_style"
    ):
        return True
    return _contract_from_deck_spec(out, prior_spec) is not None


def _brand_css_missing(brand: Dict[str, Any]) -> bool:
    """Whether *brand* asked for template bytes and got none (final review MF1).

    The contract, after the default-template fill, names a design system and a
    template, yet ``resolve_template_bytes`` failed closed (a transient DB error,
    a deactivated design system, a deleted template).  The pre-fan-out write then
    leaves ``deck.css`` as stored.
    """
    return not brand["deterministic_css"] and bool(brand.get("template_requested", False))


def _resanitise_committed_deck_style(
    spec: DeckSpec, brand: Dict[str, Any], session_id: str
) -> DeckSpec:
    """*spec* with its deck style sanitised under *brand*'s final design-system flag.

    The last gate before the pre-fan-out write (final review SF1): every other
    sanitise ran under the flag of the contract a style was committed with, and
    the R8/R23 carry brings the persisted style forward untouched, so a flag that
    changed on the same contract ids was never applied to it.  *spec* itself when
    it has no deck style or the style is clean under the flag (a fixed point,
    C24); a style that cleans to nothing commits as ``deck_style=None``.

    On a brand miss (:func:`_brand_css_missing`) the flag is forced on (Ruling
    R32): ``deck.css`` keeps its stored token and template CSS, and a deck-style
    ``:root`` would replace the token ``:root`` in the post-commit merge — which
    happens exactly when the miss is a deactivated design system, whose style
    source then reports none.
    """
    style = spec.deck_style
    if style is None:
        return spec
    cleaned, notes = sanitise_deck_style(
        style,
        design_system_active=bool(brand["design_system_active"])
        or _brand_css_missing(brand),
    )
    if cleaned is style:
        return spec
    for note in notes:
        logger.info(
            "deck_style_resanitised: the committed deck style under contract %s's "
            "final design-system flag: %s",
            _contract_ids(spec.design_contract),
            note,
            extra={"session_id": session_id},
        )
    if cleaned is None:
        logger.warning(
            "deck_style_dropped: nothing of the committed deck style could be kept "
            "under contract %s's final design-system flag (%d note(s)); committing "
            "deck_style=None",
            _contract_ids(spec.design_contract),
            len(notes),
            extra={"session_id": session_id},
        )
    return spec.model_copy(update={"deck_style": cleaned})


def _committed_edit_contract(
    out: Any, prior_spec: Optional[DeckSpec]
) -> Optional[DesignContractRef]:
    """The contract ``compose_edit_spec`` gives an operations edit's spec.

    ``deck_changes``' own contract, else the one C19 adopts from ``deck_spec``
    (:func:`_contract_from_deck_spec`), else the persisted spec's.  With no
    persisted spec the edit is refused before it is planned, so ``deck_spec``'s
    contract, if any, stands in.
    """
    changes = out.deck_changes
    if changes is not None and changes.design_contract is not None:
        return changes.design_contract
    if prior_spec is None:
        return out.deck_spec.design_contract if out.deck_spec is not None else None
    adopted = _contract_from_deck_spec(out, prior_spec)
    return adopted if adopted is not None else prior_spec.design_contract


@dataclass(frozen=True)
class _PlannedAnswer:
    """One architect answer, checked (spec §5): what the turn does with it, or why not.

    Built by :func:`_plan_answer`, which says and writes nothing, so a refused
    answer leaves no trace and the node can ask once more.  ``refusal`` is the
    degrade the answer earns, ``None`` once it has passed every check.  ``message``
    is the one the user is shown (a confirmation's carries §L4's note).  ``spec``
    and ``brand`` are the turn's from here on: an operations ``plan``'s composed
    spec and its brand, else the model's spec and the brand of its contract.
    ``alignment`` is set on a full-spec edit that was aligned.
    """

    out: Any
    intent: str
    message: str
    spec: Optional[DeckSpec]
    brand: Dict[str, Any]
    plan: Optional[_EditPlan]
    alignment: Optional[SlideAlignment]
    refusal: Optional[Dict[str, Any]]


def _plan_answer(
    state: dict,
    out: Any,
    *,
    describe_only: bool,
    inbound_contract: Optional[DesignContractRef],
    prior_spec: Optional[DeckSpec],
    committed_rows: List[Dict[str, Any]],
    committed_positions: Set[int],
    brand: Dict[str, Any],
    slide_payload: Dict[str, Any],
    deck_style_dropped: Optional[Tuple[str, ...]] = None,
    htmlit: bool = False,
) -> _PlannedAnswer:
    """Check one architect answer from the top; say and write nothing (spec §5).

    Everything ``architect_node`` decides about an answer before it may speak or
    write: the operations-ignored rule, §L4's augmentation of a confirmation and,
    for a build or an edit, every guard and check that can refuse it — the
    persisted-spec guards, the operations plan, the position-set guard, the
    template bindings and the alignment.  Free of side effects (it reads,
    resolves brands and logs, nothing more), so the node can hand a refused
    answer back to the model and plan the second answer exactly as it planned
    the first: a retry may answer with another intent altogether.

    *brand* is the inbound brand, the one the payload was built from; a plan or
    a re-pinned spec resolves its own, and the result's ``brand`` carries it.
    *out* has already been through :func:`_sanitise_answer_deck_style`, and
    *deck_style_dropped* is its notes when that kept nothing of
    ``deck_changes.deck_style``.

    *htmlit* (an html-it deck) returns every answer unplanned, where a
    discussion returns: the story writer applies a build or an edit to the
    story, so no guard, operations plan, alignment or refusal applies, and the
    answer is never refused.
    """
    session_id = state["session_id"]
    intent = out.intent
    message = out.message

    # Only an edit that is not describe-only applies operations (spec §4).  Any
    # other turn carrying them is handled exactly as the same answer without
    # them — a build from its deck_spec, the sweeper's re-description through
    # deck_spec, a discussion that ends the turn — and says so here, once per
    # answer, before the turns that return early.  Ignored, not refused: refusing would
    # throw away an otherwise usable answer for a field that turn has no use for.
    operations_given = out.operations is not None or out.deck_changes is not None
    operations_edit = operations_given and intent == "edit" and not describe_only
    if operations_given and not operations_edit:
        logger.info(
            "operations_ignored: the architect's %s answer carries operations or "
            "deck_changes, which only an edit that is not describe-only applies; "
            "they are ignored",
            "describe-only edit" if intent == "edit" else intent,
            extra={"session_id": session_id},
        )

    # §L4 — a confirmation that would DROP the slide style has to say so, and it
    # has to say so in the message the user actually sees.  That is why the
    # augmentation happens HERE, before the emit and before `updates` is built:
    # the emit is the streamed assistant turn and architect_message is the
    # persisted one, so augmenting either alone would show the user a sentence
    # the transcript does not contain, or the reverse.  Planning runs on every
    # answer, so a confirmation given as the retry's answer is augmented too.
    if intent == "confirm_design_contract":
        dropped_style_id = _slide_style_being_dropped(
            out.proposed_design_contract, inbound_contract, prior_spec
        )
        if dropped_style_id is not None:
            message = "\n\n".join(
                [message.rstrip(), _SLIDE_STYLE_DROPPED.format(dropped_style_id)]
            )

    if intent not in ("build", "edit") or htmlit:
        # Nothing to plan: a discussion, a data request or a confirmation is
        # never refused, and neither is any answer on an html-it deck.
        return _PlannedAnswer(
            out=out,
            intent=intent,
            message=message,
            spec=out.deck_spec,
            brand=brand,
            plan=None,
            alignment=None,
            refusal=None,
        )

    # A build uses the architect's own spec.  An EDIT must also carry its spec
    # (the deck spec is the source of truth, so every edit returns it revised;
    # this node enforces that, not ArchitectOutput's validator) and that spec
    # briefs the builder, which resolves its brief BY POSITION out of it
    # (``build_branch_payload``).
    #
    # The model edits the PERSISTED spec, so the persisted spec must still
    # describe the deck before an edit is accepted.  Both guards below are decided
    # from ``prior_spec`` and the committed rows, BEFORE the model's spec is used
    # and whatever it returned: measured, an edit aimed at a position whose row was
    # deleted rebuilds the row and the deck gains a slide, and an edit after a
    # MIDDLE delete rewrites the human's surviving slide against the deleted
    # slide's brief.  See _persisted_spec_describes_these_rows for what this can
    # and cannot see.
    #
    # A DESCRIBE-ONLY turn (the arc-review sweeper) is the exception to both
    # persisted-spec guards and to the position-set guard: it dispatches no
    # builder, so no stale brief can reach a slide, and it is scheduled precisely
    # because a delete or duplicate left the persisted spec stale — refusing its
    # re-description would leave the spec stale for good while the sweeper clears
    # its marker.  It still needs a spec to persist.
    #
    # An edit given as OPERATIONS passes the same two persisted-spec guards — its
    # positions count the persisted deck, so a stale one would aim them at the
    # wrong slides — and then composes its spec instead of returning one
    # (``_plan_operations_edit``).  Whatever ``deck_spec`` it also carries is not
    # read — but for a new contract ``deck_changes`` does not set (C19) — the
    # composed spec is the persisted spec plus ``deck_changes`` plus the composed
    # slides, so the spec-shape guards below do not apply to it.
    spec = out.deck_spec
    edit_degrade: Optional[Dict[str, Any]] = None
    plan: Optional[_EditPlan] = None
    if intent == "edit":
        if prior_spec is None and (spec is None or not describe_only):
            edit_degrade = {
                "code": "edit_without_spec",
                "message": "intent='edit' with no committed deck_spec",
                "user": (
                    "I could not find a deck specification to edit for this "
                    "session. Tell me what you would like to build and I will "
                    "draft one."
                ),
            }
        elif not describe_only and not _persisted_spec_describes_these_rows(
            prior_spec, committed_positions
        ):
            spec_positions = sorted(s.position for s in prior_spec.slides)
            row_positions = sorted(committed_positions)
            logger.warning(
                "The persisted deck spec describes positions %s but this deck's "
                "rows are at %s, so it cannot be used to brief a build; the deck "
                "was changed outside the chat and the spec has not caught up "
                "(the arc-review sweeper re-describes it)",
                spec_positions,
                row_positions,
                extra={"session_id": session_id},
            )
            edit_degrade = {
                "code": "spec_positions_stale",
                "message": (
                    "the persisted deck_spec describes positions "
                    f"{spec_positions} but the committed rows are at "
                    f"{row_positions}"
                ),
                "user": (
                    "This deck has changed since I last described it — its slides "
                    "no longer line up with the plan I hold — so I have not "
                    "rebuilt anything. Tell me what this deck should say and I "
                    "will describe it again from what is there now."
                ),
            }
        elif (
            operations_edit
            and deck_style_dropped is not None
            and not _changes_beside_deck_style(out, prior_spec)
        ):
            # Ruling R4 (C12): the sanitiser kept nothing of the edit's deck
            # style, and the style was the edit's only change.  Planned without
            # it, the edit would be refused as "nothing to do" and the retry
            # would never learn why.  So it is refused as an operations problem
            # carrying the notes, which takes the one retry like any other.
            # Beside other changes the style is ignored instead (R31, below).
            edit_degrade = _operations_rejected(
                OperationProblems(
                    (
                        OperationProblem(
                            "invalid_deck_changes",
                            (),
                            _DECK_STYLE_DROPPED_PREFIX + "; ".join(deck_style_dropped),
                        ),
                    )
                ),
                slide_payload["slide_numbering"],
            )
        elif operations_edit:
            if deck_style_dropped is not None:
                # Ruling R31 (final review risk 1): the dropped style rides beside
                # operations or other deck_changes.  Refusing would cost the user
                # those edits for a style nothing of which could be kept — what an
                # old prompt that fills deck_style with unprefixed classes earns
                # every time — so the style is ignored (it is already None on
                # ``out``: the persisted style is carried) and the rest is planned.
                logger.warning(
                    "deck_style_ignored: nothing of the architect's "
                    "deck_changes.deck_style could be kept (%s); applying the "
                    "edit's other changes without it",
                    "; ".join(deck_style_dropped),
                    extra={"session_id": session_id},
                )
            planned = _plan_operations_edit(
                state, out, prior_spec, committed_rows, brand, slide_payload
            )
            if isinstance(planned, OperationProblems):
                edit_degrade = _operations_rejected(
                    planned, slide_payload["slide_numbering"]
                )
            else:
                # From here on the plan's spec and brand ARE the turn's: every
                # later step (classify_spec_change, the re-review, state, the
                # pre-fan-out write) reads `spec` and `brand`.
                plan = _resanitise_carried_deck_style(planned, out, session_id)
                spec = plan.spec
                brand = plan.brand
        elif spec is None:
            # ArchitectOutput's validator still accepts a spec-less edit: its
            # source is hashed into the frozen schema-contract digest, so the
            # rule is enforced here instead.  Never fall back to prior_spec —
            # that would rebuild the slide from its stale brief.
            edit_degrade = {
                "code": "edit_without_revised_spec",
                "message": "intent='edit' returned no deck_spec; the deck spec "
                "is the source of truth so an edit must return it revised",
                "user": (
                    "I could not apply that edit: I did not produce an updated "
                    "plan for the deck, so nothing has been changed. Please "
                    "try asking again."
                ),
                # What the retry is told: a slip the model can fix (M4).
                "problems": (
                    OperationProblem(
                        "edit_without_revised_spec",
                        (),
                        "your edit returned neither `operations` nor a deck_spec, "
                        "so it changes nothing; an edit must list its changes as "
                        "`operations` (insert, update, delete, replace or move, at "
                        "the positions of current_deck_spec), or return the full "
                        "revised deck_spec only to re-describe the deck as it stands",
                    ),
                ),
            }
        elif not describe_only and (
            len(spec.slides) < len(prior_spec.slides)
            or (
                len(spec.slides) == len(prior_spec.slides)
                and {s.position for s in spec.slides}
                != {s.position for s in prior_spec.slides}
            )
        ):
            # An edit may ADD slides (#314: a longer spec is aligned below), but
            # it never removes or renumbers one (there is no delete intent).  A
            # shorter spec would silently drop a committed row's spec; an
            # equal-length one with other positions describes rows that are not
            # there.
            revised_positions = sorted(s.position for s in spec.slides)
            current_positions = sorted(s.position for s in prior_spec.slides)
            edit_degrade = {
                "code": "edit_spec_positions_changed",
                "message": (
                    f"the edit's deck_spec has slide positions {revised_positions} "
                    f"but the persisted deck_spec has {current_positions}"
                ),
                "user": _POSITIONS_CHANGED_TEXT,
                # What the retry is told (spec §4): what went wrong, and to list
                # the change as operations, where a delete or a move is fine.
                "problems": (
                    _as_operations_problem(
                        "edit_spec_positions_changed",
                        f"your revised deck_spec has slide positions "
                        f"{revised_positions} but current_deck_spec has "
                        f"{current_positions}",
                    ),
                ),
            }

    # #314 follow-up (N2): a describe-only turn sees no HTML, so on a deck its
    # persisted spec describes, it keeps what it cannot see.
    if (
        describe_only
        and intent in ("build", "edit")
        and spec is not None
        and prior_spec is not None
        and edit_degrade is None
        and committed_positions
        and _persisted_spec_describes_these_rows(prior_spec, committed_positions)
    ):
        spec = _description_keeps_what_it_cannot_see(spec, prior_spec, committed_rows)

    # R8 (C18): a full-spec edit — the sweeper's re-description or an aligned
    # edit — keeps the persisted deck style whatever its deck_spec carries.  The
    # sweeper does not echo the style, and a restyle goes through
    # deck_changes.deck_style, where the dropped-class check runs; this path has
    # none.  On a contract change every slide is rebuilt, so the answer's
    # (sanitised) style stands.  R23: the sweeper's intent is model output, and a
    # describe-only BUILD re-describes the same deck (it builds nothing), so it
    # keeps the style too; only a real build writes a style of its own.
    if (
        (intent == "edit" or (describe_only and intent == "build"))
        and plan is None
        and edit_degrade is None
        and spec is not None
        and prior_spec is not None
        and _contract_ids(spec.design_contract)
        == _contract_ids(prior_spec.design_contract)
    ):
        spec = spec.model_copy(update={"deck_style": prior_spec.deck_style})

    # The spec's pinned template, not the inbound payload's: a turn that pins or
    # changes the contract binds against the template it will actually use.
    # Resolved here, before the degrade decision, so an invalid pair is refused
    # before anything is persisted or dispatched.  A plan has already done this
    # and the binding check below, on its composed spec (``_plan_operations_edit``).
    if (
        edit_degrade is None
        and plan is None
        and spec is not None
        and _contract_ids(spec.design_contract) != _contract_ids(inbound_contract)
    ):
        brand = _resolve_brand(spec.design_contract)

    if (
        edit_degrade is None
        and plan is None
        and intent in ("build", "edit")
        and spec is not None
    ):
        complete_index_only_bindings(spec, brand["section_inventory"])
        binding_errors = invalid_slide_bindings(spec, brand["section_inventory"])
        if binding_errors:
            # Never coerce the pair to None: erasing the bind would generate an
            # unrelated slide.  Same single degrade path as an unusable edit.
            edit_degrade = {
                "code": "invalid_slide_type_binding",
                "message": "; ".join(binding_errors),
                "user": (
                    "I could not use that plan because a slide is bound to a "
                    "template section that does not match: "
                    + "; ".join(binding_errors)
                    + ". Nothing has been changed."
                ),
                # One problem per bad slide, as on the operations path.
                "problems": _binding_problems(binding_errors),
            }

    # #314 (D1): which slides an edit adds is DERIVED from the two specs by an
    # order-preserving alignment, never read off the model's targets.  It runs
    # after the bindings (they mutate ``spec``) and before the degrade decision,
    # so a refusal writes nothing.  Equal-length edits are aligned too: a spec
    # that swaps two slides' entries is refused, not rebuilt in place.  Not on a
    # describe-only turn, which dispatches no builder and shifts no row, and not
    # on a plan, whose operations already say what changed.
    alignment: Optional[SlideAlignment] = None
    if (
        edit_degrade is None
        and plan is None
        and intent == "edit"
        and not describe_only
        and prior_spec is not None
    ):
        listed = [s.position for s in spec.slides]
        if listed != sorted(listed):
            logger.info(
                "The edit's deck_spec lists its slides as positions %s; they are "
                "read in position order",
                listed,
                extra={"session_id": session_id},
            )
        try:
            alignment = align_slides(prior_spec.slides, spec.slides)
        except AlignmentRefused as exc:
            code, user = _ALIGNMENT_REFUSALS.get(
                exc.code, ("edit_spec_positions_changed", _POSITIONS_CHANGED_TEXT)
            )
            edit_degrade = {
                "code": code,
                "message": exc.detail,
                "user": user,
                # What the retry is told (spec §4-§5): what the alignment could
                # not read, then to list the change as operations — not the
                # alignment's own detail, whose "is not supported" / "cannot
                # move" would steer the model to tell the user it is impossible.
                # It names no position, because what it could not read is the
                # relation between two lists, not a slide.  Its prefix keeps it
                # apart from an operations problem's code.
                "problems": (
                    _as_operations_problem(
                        f"alignment_{exc.code}",
                        _ALIGNMENT_PROBLEM_DETAILS.get(
                            exc.code,
                            "your revised deck_spec does not line up with "
                            "current_deck_spec",
                        ),
                    ),
                ),
            }

    return _PlannedAnswer(
        out=out,
        intent=intent,
        message=message,
        spec=spec,
        brand=brand,
        plan=plan,
        alignment=alignment,
        refusal=edit_degrade,
    )


def _with_genie_figures(spec: DeckSpec, figures: List[ResolvedFigure]) -> DeckSpec:
    """*spec* with *figures* as its code-owned Genie figures.  Pure.

    Keeps the architect's own figures whose source is not a Genie source
    (``is_genie_source``: Genie One, or a ``"Genie Agent · "`` source) and whose
    key is not one of *figures*' keys, in its order, then appends *figures* in
    order.  So a Genie value the architect retyped, a Genie figure it dropped and
    a stray one it invented are all put right: what reaches ``resolved_data`` is
    what the code built from Genie's result rows.  Ownership hinges on the
    code's own prefix, never on a user-chosen space name (R1): a figure the
    architect sourced "Sales" stays the architect's.
    """
    keys = {figure.key for figure in figures}
    kept = [
        figure
        for figure in spec.resolved_data.figures
        if not is_genie_source(figure.source) and figure.key not in keys
    ]
    return spec.model_copy(
        update={
            "resolved_data": spec.resolved_data.model_copy(
                update={"figures": kept + list(figures)}
            )
        }
    )


def _code_owned_genie_figures(
    state: dict, prior_spec: Optional[DeckSpec]
) -> List[ResolvedFigure]:
    """The Genie figures (Genie One's and every Genie Agent's) this turn's spec
    must carry verbatim.

    The UNION, keyed by key, of the PERSISTED prior spec's Genie figures (every
    figure whose source ``is_genie_source``, in the spec ``architect_node`` read
    from the database; a contributor's checkpointed ``state["deck_spec"]`` can
    be stale) and this turn's ``analyst_figures``, so a later edit can neither
    retype nor drop a figure an untouched slide still cites.  On a key both
    carry, this turn's value wins, in the prior figure's place; this turn's new
    keys follow, in order.
    """
    merged: Dict[str, ResolvedFigure] = {}
    if prior_spec is not None:
        for figure in prior_spec.resolved_data.figures:
            if is_genie_source(figure.source):
                merged[figure.key] = figure
    for figure in _turn_analyst_figures(state):
        merged[figure.key] = figure
    return list(merged.values())


def _turn_analyst_figures(state: dict) -> List[ResolvedFigure]:
    """This turn's ``analyst_figures``, validated; an entry that does not validate is skipped."""
    figures: List[ResolvedFigure] = []
    for raw in scoped_vals(state, "analyst_figures"):
        try:
            figures.append(ResolvedFigure.model_validate(raw))
        except Exception:
            logger.warning("An analyst figure does not validate; skipped", exc_info=True)
    return figures


# ---------------------------------------------------------------------------
# AI Gateway MCP connections (agent mode)
# ---------------------------------------------------------------------------
# The architect and the data analyst may be handed the tools of the AI Gateway
# MCP services an admin registered and the deck's owner added, and of the Unity
# Catalog MCP connections the deck's owner added (``mcp`` entries, each bound to
# one agent).  Everything here is gated on the ACTOR's agent config holding a
# ``gateway_mcp`` or ``mcp`` entry (C2): a deck without one never reaches for
# the user's identity, never reads the registry, never writes a ``gateway_*``
# state key and adds no payload key, so its turn is exactly what it was.


#: The ``tool_name`` a Gateway progress line carries, on SSE and on its row.
_GATEWAY_PROGRESS_TOOL: Final = "gateway_mcp"

#: The ``notified`` marker for the consent message, which is said at most once a
#: turn whoever needs it (a Gateway connection or Genie One).  A service name has
#: three dotted parts, so it can never collide with it.
_CONSENT_NOTIFIED: Final = "consent"

_IMAGE_NOT_PLACED: Final = "An image from a connected tool couldn't be placed on slide {n}."
_IMAGE_NOT_PLACED_UNNUMBERED: Final = "An image from a connected tool couldn't be placed."
#: The same notices on a turn whose only tool images are the ones the architect's
#: ``generate_image`` tool made (R10): no connected tool was involved.
_IMAGE_NOT_PLACED_GENERATED: Final = "A generated image couldn't be placed on slide {n}."
_IMAGE_NOT_PLACED_GENERATED_UNNUMBERED: Final = "A generated image couldn't be placed."
#: The sources a turn's tool images come from (R10's ``turn_image_sources``).
_GATEWAY_IMAGE_SOURCE: Final = "gateway"
_GENERATED_IMAGE_SOURCE: Final = "generated"

#: The reason the "unavailable" notice gives for a connection whose tools rode on
#: a model call that raised (the provider refused a tool's schema, or the tool loop
#: gave up): the call is made once more without them.
_GATEWAY_CALL_FAILED_REASON: Final = "the model could not use its tools"


def _image_not_placed_notice(
    slide: Optional[int], sources: Optional[Sequence[str]] = None
) -> str:
    """The notice for an image reference removed from slide *slide* (1-based), or
    from no slide (``None``).

    *sources* are the turn's image sources (:func:`_image_sources`): exactly
    ``["generated"]`` says the generated-image wording, and anything else
    (``None`` included, a Gateway-only turn) says the connected tool's.
    """
    if list(sources or ()) == [_GENERATED_IMAGE_SOURCE]:
        if slide is None:
            return _IMAGE_NOT_PLACED_GENERATED_UNNUMBERED
        return _IMAGE_NOT_PLACED_GENERATED.format(n=slide)
    if slide is None:
        return _IMAGE_NOT_PLACED_UNNUMBERED
    return _IMAGE_NOT_PLACED.format(n=slide)


def _image_sources(*, gateway: bool, generated: bool) -> List[str]:
    """The sorted sources of a turn's tool images: ``"gateway"`` and/or ``"generated"``."""
    return sorted(
        source
        for source, present in (
            (_GATEWAY_IMAGE_SOURCE, gateway),
            (_GENERATED_IMAGE_SOURCE, generated),
        )
        if present
    )


def _turn_gateway_images(state: dict) -> Set[str]:
    """The image tokens this turn's Gateway tools saved, in its earlier passes."""
    return {token for token in scoped_vals(state, "gateway_images") if isinstance(token, str)}


def _turn_generated_tokens(state: dict) -> Set[str]:
    """The image tokens this turn's ``generate_image`` tool made, in its earlier passes."""
    return {
        ref["token"]
        for ref in scoped_vals(state, "generated_images")
        if isinstance(ref, dict) and isinstance(ref.get("token"), str)
    }


def _turn_tool_images(state: dict) -> Set[str]:
    """Every image token a tool made this turn: the Gateway's and the generated ones."""
    return _turn_gateway_images(state) | _turn_generated_tokens(state)


def _turn_image_owner(state: dict) -> Optional[str]:
    """Who the images a tool saves this turn belong to: the turn's initiator, else
    the requesting user (``None`` when neither can be read)."""
    owner = state.get("initiated_by")
    if not owner:
        try:
            owner = image_service.resolve_requesting_user()
        except Exception:
            logger.warning("Could not resolve the image owner", exc_info=True)
            owner = None
    return owner


def _turn_started_at(state: dict) -> Optional[float]:
    """The turn's ``turn_started_at`` as a float, or ``None`` when it is not a number
    (then the turn deadline does not apply)."""
    started = state.get("turn_started_at")
    if isinstance(started, (int, float)) and not isinstance(started, bool):
        return float(started)
    return None


def _actor_agent_config(state: dict, *, consequence: str) -> Optional[AgentConfig]:
    """The ACTOR's own agent config, or ``None`` when it cannot be read.

    Tools come from the actor's row: a contributor's row starts with no tools, and
    the deck owner's are theirs.  Any failure to read it counts as no config, and
    is logged with *consequence*.
    """
    try:
        return resolve_agent_config(
            get_session_manager().get_session(state["actor_session_id"]).get("agent_config")
        )
    except Exception:
        logger.warning("Could not read the actor's agent config; %s", consequence, exc_info=True)
        return None


GENIE_ONE_DATA_SOURCE: Final[Dict[str, str]] = {
    "name": "Genie One",
    "description": (
        "A general data agent: answers business questions across the user's data."
    ),
}


def _analyst_data_sources(config: Optional[AgentConfig]) -> List[Dict[str, Optional[str]]]:
    """What the data analyst can query this turn, as ``{"name", "description"}`` items.

    Order: Genie One, each Genie Agent, each UC MCP connection bound to the
    analyst, each enabled Gateway row bound to the analyst.  Names and
    descriptions only (no space id, service name or session/user id), with
    user-authored text neutralised.  A registry failure omits the Gateway items.
    """
    if config is None:
        return []

    def item(name: str, description: Optional[str]) -> Dict[str, Optional[str]]:
        return {
            "name": neutralize_delimiters(name),
            "description": neutralize_delimiters(description) if description else description,
        }

    sources: List[Dict[str, Optional[str]]] = []
    if any(isinstance(tool, GenieOneTool) for tool in config.tools):
        sources.append(dict(GENIE_ONE_DATA_SOURCE))
    sources.extend(
        item(tool.space_name, tool.description)
        for tool in config.tools
        if isinstance(tool, GenieTool)
    )
    sources.extend(
        item(tool.server_name, tool.description)
        for tool in config.tools
        if isinstance(tool, MCPTool) and tool.agent == "data_analyst"
    )
    entries = [tool for tool in config.tools if isinstance(tool, GatewayMcpTool)]
    if entries:
        try:
            with get_db_session() as db:
                registry = enabled_by_service(db, [entry.service_name for entry in entries])
        except Exception:
            logger.warning(
                "Could not read the AI Gateway MCP registry; the architect is not told "
                "the analyst's Gateway data sources",
                exc_info=True,
            )
            return sources
        for entry in entries:
            row = registry.get(entry.service_name)
            if row is not None and row.agent == "data_analyst":
                sources.append(item(row.display_name, row.description))
    return sources


@dataclass(frozen=True)
class _GatewayUser:
    """The actor's Gateway entries and UC MCP connections, and the signed-in
    user their tools run as.

    Captured in the node thread, where the request's ContextVars are set.
    ``token`` is kept out of ``repr`` so no log line or traceback prints it;
    ``owner`` is who the images the tools save belong to (C4).  ``entries`` are
    the ``gateway_mcp`` entries and ``connections`` the ``mcp`` ones (every
    agent's: the build keeps the ones bound to the pass's agent).
    """

    entries: Tuple[GatewayMcpTool, ...]
    host: str
    token: str = field(repr=False)
    owner: Optional[str]
    connections: Tuple[MCPTool, ...] = ()


def _gateway_user(state: dict, config: Optional[AgentConfig]) -> Optional[_GatewayUser]:
    """The actor's Gateway entries and UC MCP connections and the user they run
    as, or ``None``: no tools.

    ``None`` without a ``gateway_mcp`` or ``mcp`` entry (then nothing else is
    looked at), on a describe-only turn (the arc-review sweeper: nobody is there
    to be told or to sign in), and with no user client: a Gateway or connection
    call runs only as the signed-in user, never the service principal.
    """
    if config is None or bool(scoped_vals(state, "describe_only")):
        return None
    entries = tuple(tool for tool in config.tools if isinstance(tool, GatewayMcpTool))
    connections = tuple(tool for tool in config.tools if isinstance(tool, MCPTool))
    if not entries and not connections:
        return None
    try:
        client_config = get_user_client().config
        host, token = client_config.host, client_config.token
    except Exception:
        logger.warning(
            "AI Gateway MCP tools or UC MCP connections are configured but no user "
            "client is bound; the turn runs without them",
            exc_info=True,
            extra={"session_id": state.get("session_id")},
        )
        return None
    if not host or not token:
        logger.warning(
            "AI Gateway MCP tools or UC MCP connections are configured but the user "
            "client has no host or token; the turn runs without them",
            extra={"session_id": state.get("session_id")},
        )
        return None
    return _GatewayUser(entries, host, token, _turn_image_owner(state), connections)


class _GatewayNotices:
    """What the user has been told this turn about Gateway connections and consent.

    Each notice is said at most once per service per turn (T6.4), and the consent
    message at most once per turn across Gateway connections, Genie One and the
    Genie Agents (T6.5).  Earlier passes' ``notified`` lists are read off this
    turn's ``gateway_usage``; this pass's are kept in :attr:`said`, for its own
    entry.  An analyst run with Genie Agents but no Gateway pass keeps a local
    one, so "once" is then per run (R8).  Holds the OAuth client id the consent
    message names, never the token.
    """

    def __init__(self, state: dict, token: str) -> None:
        self._state = state
        self._oauth_client_id = oauth_client_id_from_token(token)
        self._earlier: Set[str] = {
            name
            for entry in scoped_vals(state, "gateway_usage")
            if isinstance(entry, dict)
            for name in (entry.get("notified") or [])
            if isinstance(name, str)
        }
        self.said: List[str] = []

    def _told(self, key: str) -> bool:
        return key in self._earlier or key in self.said

    def consent(self) -> None:
        """Say the consent message, unless it was said this turn."""
        self.say_once(_CONSENT_NOTIFIED, consent_message(oauth_client_id=self._oauth_client_id))

    def say_once(self, key: str, text: str) -> None:
        """Say *text* as an ``info`` row, unless *key* was said this turn.

        The key is recorded in :attr:`said`, so a later pass of the turn reads it
        off ``gateway_usage``.  Callers pick keys that cannot collide: the consent
        marker, a Gateway service name, ``mcp:<connection>``,
        ``genie_agent:<space_id>``.
        """
        if self._told(key):
            return
        self.said.append(key)
        _say(self._state, text, message_type="info")

    def failures(self, failures: Sequence[GatewayFailure]) -> None:
        """Say each failure's notice, once per service per turn.

        A sign-in notice that says its link is marked ``{"sign_in_url": <url>}``:
        the chat renders a link for exactly that URL in exactly that row, and every
        other message stays plain text (so no model- or service-authored URL can
        look like Tellr's own link).
        """
        for failure in failures:
            # A connection's key is prefixed so it cannot collide with a Gateway
            # service (or the consent marker) of the same name (R9).
            key = (
                f"mcp:{failure.service_name}"
                if failure.source == "connection"
                else failure.service_name
            )
            if self._told(key):
                continue
            self.said.append(key)
            if failure.kind == "missing_scope":
                self.consent()
            else:
                _say(
                    self._state,
                    failure_notice(failure, oauth_client_id=self._oauth_client_id),
                    message_type="info",
                    metadata=(
                        {"sign_in_url": failure.sign_in_url}
                        if failure.kind == "sign_in_required" and failure.sign_in_url
                        else None
                    ),
                )


class _GatewayPass:
    """One node pass's Gateway tools, the budget they may spend, and what they cost.

    The tools are listed at most once per pass, and only while budget is left:
    with no call or no second left, or past the turn deadline, ``tools/list`` is
    never called.  ``shared_budget`` makes the budget the TURN's, spent by every
    earlier pass of the same agent this turn (the architect's: its entries on
    ``gateway_usage`` are summed); otherwise it is this pass's own (the analyst's
    per-run budget).  Either way the seconds are clipped to the turn deadline
    (``turn_started_at`` + :data:`GATEWAY_TURN_DEADLINE_SECONDS`), and every tool
    refuses a call that would start after it.

    A model call that carried these tools and raised (:meth:`without_tools`) is
    made once more without them, and from then on the pass binds none: every
    later attempt is today's call.
    """

    def __init__(
        self,
        state: dict,
        user: _GatewayUser,
        *,
        agent: Literal["architect", "data_analyst"],
        max_calls: int,
        budget_seconds: float,
        shared_budget: bool,
    ) -> None:
        self._state = state
        self._user = user
        self._agent = agent
        self._max_calls = max_calls
        self._budget_seconds = budget_seconds
        prior = [
            entry
            for entry in scoped_vals(state, "gateway_usage")
            if shared_budget and isinstance(entry, dict) and entry.get("agent") == agent
        ]
        self._prior_calls = sum(int(entry.get("calls") or 0) for entry in prior)
        self._prior_seconds = sum(float(entry.get("seconds") or 0.0) for entry in prior)
        self._turn_started_at = _turn_started_at(state)
        self.notices = _GatewayNotices(state, user.token)
        self._build: Optional[GatewayToolsetBuild] = None
        self._failures: List[GatewayFailure] = []
        #: A model call that carried this pass's tools raised: bind them no more.
        self._model_call_failed = False
        #: The Gateway calls this pass started, and the seconds its toolsets ran.
        self.calls = 0
        self.seconds = 0.0

    def _budget_left(self) -> Tuple[int, float]:
        return turn_budget(
            used_calls=self._prior_calls + self.calls,
            used_seconds=self._prior_seconds + self.seconds,
            max_calls=self._max_calls,
            budget_seconds=self._budget_seconds,
            turn_started_at=self._turn_started_at,
            now=time.time(),
        )

    def _on_call(self, line: str) -> None:
        """One Gateway call is starting: ``"{connection} · {tool}"``.

        Said BEFORE the call, on both surfaces (the event for SSE, the row for
        the polling transport), naming the connection and the tool, never the
        model's arguments.  The tool names an MCP identifier, which never holds
        ``" · "``; a display name might, hence ``rpartition``.
        """
        self.calls += 1
        connection, _, tool = line.rpartition(" · ")
        tool_input = {"connection": connection, "tool": tool}
        _emit(
            StreamEventType.TOOL_CALL,
            content=line,
            # The agent names its node: "architect" or "data_analyst".  The same
            # tool_input as the row, so both surfaces name the connection and tool.
            metadata={
                "node": self._agent,
                "tool_name": _GATEWAY_PROGRESS_TOOL,
                "tool_input": dict(tool_input),
            },
        )
        _say(
            self._state,
            line,
            message_type="tool_call",
            metadata={"tool_name": _GATEWAY_PROGRESS_TOOL, "tool_input": tool_input},
        )

    def tools(self) -> Tuple[AgentTool, ...]:
        """This pass's Gateway tools: listed on the first ask with budget left."""
        if self._build is None:
            calls_left, seconds_left = self._budget_left()
            if calls_left <= 0 or seconds_left <= 0:
                return ()
            self._build = self._list()
            self._failures.extend(self._build.failures)
        return tuple(self._build.tools)

    def _list(self) -> GatewayToolsetBuild:
        user = self._user
        entries = user.entries
        registry: Dict[str, Any] = {}
        try:
            if entries:
                with get_db_session() as db:
                    registry = enabled_by_service(db, [entry.service_name for entry in entries])
        except Exception:
            logger.warning(
                "Could not read the AI Gateway MCP registry; the %s runs without its "
                "Gateway tools",
                self._agent,
                exc_info=True,
                extra={"session_id": self._state.get("session_id")},
            )
            # The connections are still bound; the Gateway entries are skipped
            # (and so never reported as removed).
            entries = ()
            registry = {}
        deadline_at = (
            None
            if self._turn_started_at is None
            else self._turn_started_at + GATEWAY_TURN_DEADLINE_SECONDS
        )
        try:
            return build_gateway_tools(
                entries,
                agent=self._agent,
                registry=registry,
                host=user.host,
                token=user.token,
                user=user.owner,  # type: ignore[arg-type] - None stores an unowned image
                on_call=self._on_call,
                session_id=self._state.get("session_id"),
                deadline_at=deadline_at,
                connections=user.connections,
            )
        except Exception:
            # Each connection's own failure is already a GatewayFailure; this is
            # anything else, and the Gateway must never be what fails the turn.
            logger.warning(
                "Building the AI Gateway MCP tools failed; the %s runs without them",
                self._agent,
                exc_info=True,
                extra={"session_id": self._state.get("session_id")},
            )
            return GatewayToolsetBuild(tools=(), failures=())

    def toolset(self) -> Optional[AgentToolset]:
        """A NEW toolset of this pass's tools holding what is left of the budget, or
        ``None`` (no tools, nothing left, or a call with them already failed): the
        call is then today's."""
        if self._model_call_failed:
            return None
        tools = self.tools()
        if not tools:
            return None
        calls_left, seconds_left = self._budget_left()
        if calls_left <= 0 or seconds_left <= 0:
            return None
        return AgentToolset(tools=tools, max_calls=calls_left, budget_seconds=seconds_left)

    def spent(self, toolset: Optional[AgentToolset], *, exclude_seconds: float = 0.0) -> None:
        """Account for one run of *toolset*: its seconds and its refusals.

        *exclude_seconds* is time the run spent in tools that are not this pass's
        (the architect's ``generate_image`` on a merged toolset), which is not
        charged to the Gateway's budget.
        """
        if toolset is None:
            return
        self.seconds += max(
            0.0, toolset.budget_seconds - toolset.remaining_seconds() - exclude_seconds
        )
        if self._build is not None:
            self._failures.extend(self._build.access_failures(toolset))

    def _bound(self, toolset: Optional[AgentToolset]) -> List[Tuple[str, str]]:
        """``(display_name, service_name)`` of each connection whose tools *toolset*
        carries, first seen first; ``[]`` for a toolset with none (Genie One's).
        A tool a merged toolset wraps (:class:`_CappedGatewayTool`) is its own."""
        if toolset is None or self._build is None:
            return []
        mine = {id(tool) for tool in self._build.tools}
        bound: Dict[str, Tuple[str, str]] = {}
        for tool in toolset.tools:
            if isinstance(tool, _CappedGatewayTool):
                tool = tool.wrapped
            owner = self._build.owners.get(tool.name) if id(tool) in mine else None
            if owner is not None:
                bound.setdefault(owner[1], owner)
        return list(bound.values())

    def without_tools(self, exc: Exception, toolset: Optional[AgentToolset]) -> bool:
        """A model call raised *exc*: ``True`` when it carried this pass's tools, so
        the caller makes the same call once more without them.

        Then the failure is logged (its type, never the token), each connection the
        call carried is to be said unavailable (once per turn, with
        :meth:`say_failures`), and the pass binds no tools again.  A call that
        carried none is not this pass's to handle: ``False``, and the caller fails
        exactly as it always has.

        Nor is a transient provider fault (``is_transient_model_failure``: a rate
        limit, a 5xx, a timeout, a dropped connection).  It says nothing about the
        tools, and the same call again at once would double the endpoint's load
        exactly while it is overloaded (#380): ``False``, nothing is said about the
        connections (they did not fail), and the caller fails as a call without
        tools would.
        """
        bound = self._bound(toolset)
        if not bound:
            return False
        if is_transient_model_failure(exc):
            logger.warning(
                "gateway_tools_kept: the %s's call with its AI Gateway MCP tools (%s) "
                "raised a transient %s; it is not made again without them",
                self._agent,
                ", ".join(service for _, service in bound),
                type(exc).__name__,
                extra={"session_id": self._state.get("session_id")},
            )
            return False
        self._model_call_failed = True
        logger.warning(
            "gateway_tools_failed: the %s's call with its AI Gateway MCP tools (%s) "
            "raised %s; it is made once more without them",
            self._agent,
            ", ".join(service for _, service in bound),
            type(exc).__name__,
            exc_info=exc,
            extra={"session_id": self._state.get("session_id")},
        )
        connection_keys = self._build.connection_keys if self._build is not None else frozenset()
        self._failures.extend(
            GatewayFailure(
                display,
                service,
                "unavailable",
                _GATEWAY_CALL_FAILED_REASON,
                None,
                source="connection" if service in connection_keys else "gateway",
            )
            for display, service in bound
        )
        return True

    def say_failures(self) -> None:
        """Tell the user about every connection that could not be used, once each."""
        self.notices.failures(self._failures)

    def saved_tokens(self) -> List[str]:
        return self._build.saved_tokens() if self._build is not None else []

    def usage(self) -> Dict[str, Any]:
        """This pass's ``gateway_usage`` entry (JSON-native)."""
        return {
            "agent": self._agent,
            "calls": self.calls,
            "seconds": self.seconds,
            "notified": list(self.notices.said),
        }


def _gateway_pass(
    state: dict, config: Optional[AgentConfig], *, agent: Literal["architect", "data_analyst"]
) -> Optional[_GatewayPass]:
    """*agent*'s Gateway pass for this turn, or ``None`` to run exactly as before."""
    user = _gateway_user(state, config)
    if user is None:
        return None
    if agent == "architect":
        return _GatewayPass(
            state,
            user,
            agent=agent,
            max_calls=ARCHITECT_GATEWAY_MAX_CALLS,
            budget_seconds=ARCHITECT_GATEWAY_BUDGET_SECONDS,
            shared_budget=True,
        )
    return _GatewayPass(
        state,
        user,
        agent=agent,
        max_calls=ANALYST_GATEWAY_MAX_CALLS,
        budget_seconds=ANALYST_GATEWAY_BUDGET_SECONDS,
        shared_budget=False,
    )


# ---------------------------------------------------------------------------
# The architect's generate_image tool (chat image generation)
# ---------------------------------------------------------------------------
# Bound on every architect attempt of a turn that is not describe-only while
# image generation is available (the env flag and the admin toggle, read on
# every turn).  The tool itself is ImageGenerationAgentTool; this section sizes
# it from the turn's budget, rides it beside any Gateway tools, and turns what
# it made into the turn's state and the reply's metadata.  With image
# generation off none of this runs, and the turn is exactly what it was.


#: The ``tool_name`` an image generation progress line carries: TOP-LEVEL on its
#: SSE event and in its row's metadata (the frontend's activity label).
_IMAGE_PROGRESS_TOOL: Final = "image_generation"

#: ``(singular, plural)`` of each kind, for the progress line and the replay note.
_IMAGE_KIND_LABELS: Final = {
    "illustration": ("illustration", "illustrations"),
    "background": ("background", "backgrounds"),
    "icon": ("icon", "icons"),
    "vector_icon": ("vector icon", "vector icons"),
}

#: What a Gateway tool on a merged toolset answers once the Gateway's own calls
#: for the turn are used up (R9).  Code-owned, like the Gateway tool's own
#: "time budget is spent" answer.
_GATEWAY_CALLS_SPENT: Final = (
    "Not run: the call budget for connected tools is spent for this turn. "
    "Continue without them."
)

#: The ``system`` turn ``_conversation`` replays after a reply that showed
#: generated images; the options follow the prefix, ``; ``-joined.
_GENERATED_IMAGES_NOTE_PREFIX: Final = (
    "Images generated with the reply above, saved to the user's Image Library and "
    "shown to the user under it as numbered options: "
)
_GENERATED_IMAGES_NOTE_SUFFIX: Final = (
    ". To use one, put its exact reference in that slide's content_brief."
)

#: The ``system`` turn that closes the architect's conversation on a turn with no
#: ``generate_image`` tool, when the conversation already showed generated images
#: (R16).  Found live: with the admin switch off, such a session got "I made three
#: picture options ... shown below this reply" with no tool bound and nothing made,
#: because the model followed the conversation's earlier image replies.
_IMAGE_TOOL_OFF_NOTE: Final = (
    "Image generation is not available in this turn: there is no generate_image tool. "
    "Do not say you made, saved or are showing new images. If the user asks for a new "
    "image, say that image generation is not available right now. Images generated "
    "earlier are still in the user's Image Library and can be used by their exact reference."
)


def _image_generation_available() -> bool:
    """Whether the architect may generate images this turn: the env flag AND the
    admin toggle (``generation_available``, the same gate the routes use).

    Read on every turn, in the node thread, and never cached (R5): an admin who
    turns the feature off is obeyed from the next turn on.  Any failure to read
    it means ``False``, so the turn runs without the tool rather than failing.
    """
    try:
        with get_db_session() as db:
            return bool(generation_available(db))
    except Exception:
        logger.warning(
            "Could not read whether image generation is available; the architect "
            "runs without its generate_image tool",
            exc_info=True,
        )
        return False


def _showed_generated_images(conversation: Sequence[Dict[str, str]]) -> bool:
    """Whether *conversation* replays a generated-images note (:func:`_conversation`)."""
    return any(
        turn.get("role") == "system"
        and str(turn.get("content") or "").startswith(_GENERATED_IMAGES_NOTE_PREFIX)
        for turn in conversation
    )


def _image_kind_label(kind: Any, count: int) -> str:
    """*kind* as the user reads it: "illustration", or "illustrations" for several."""
    singular, plural = _IMAGE_KIND_LABELS.get(kind, ("image", "images"))
    return singular if count == 1 else plural


class _ImageToolPass:
    """One architect pass's ``generate_image`` tools, the budget they may spend,
    and what they made.

    The budget is the TURN's (:data:`IMAGE_MAX_CALLS_PER_TURN` calls,
    :data:`IMAGE_MAX_IMAGES_PER_TURN` images, :data:`IMAGE_BUDGET_SECONDS`
    seconds), less what the turn's earlier passes spent (their
    ``image_tool_usage`` entries, summed) and what this pass's earlier attempts
    spent, the seconds clipped to the turn deadline (``turn_started_at`` +
    :data:`GATEWAY_TURN_DEADLINE_SECONDS`).  Each attempt is handed a NEW tool
    holding what is left (:meth:`tool`), numbering its options after every image
    the turn already generated (R11); with no call, no image or less than
    :data:`IMAGE_MIN_START_SECONDS` left, there is none.

    A model call that carried the tool and raised (:meth:`without_tools`) is
    made once more without it, and from then on the pass binds it no more.
    """

    def __init__(self, state: dict, owner: Optional[str]) -> None:
        self._state = state
        self._owner = owner
        prior = [
            entry for entry in scoped_vals(state, "image_tool_usage") if isinstance(entry, dict)
        ]
        self._prior_calls = sum(int(entry.get("calls") or 0) for entry in prior)
        self._prior_images = sum(int(entry.get("images") or 0) for entry in prior)
        self._prior_seconds = sum(float(entry.get("seconds") or 0.0) for entry in prior)
        self._turn_started_at = _turn_started_at(state)
        #: Every tool this pass built, in order, and the context each was sized with.
        self._tools: List[ImageGenerationAgentTool] = []
        self._contexts: Dict[int, ImageToolContext] = {}
        #: A model call that carried this pass's tool raised: bind it no more.
        self._model_call_failed = False

    def _used(self) -> Tuple[int, int, float]:
        """``(calls, images, seconds)`` this turn has spent, this pass's attempts included."""
        return (
            self._prior_calls + sum(tool.calls for tool in self._tools),
            self._prior_images + sum(tool.images for tool in self._tools),
            self._prior_seconds + sum(tool.seconds for tool in self._tools),
        )

    def tool(self) -> Optional[ImageGenerationAgentTool]:
        """A NEW tool holding what is left of the turn's image budget, or ``None``
        (nothing left, too little time to start, or a call with it already failed)."""
        if self._model_call_failed:
            return None
        used_calls, used_images, used_seconds = self._used()
        calls_left, seconds_left = turn_budget(
            used_calls=used_calls,
            used_seconds=used_seconds,
            max_calls=IMAGE_MAX_CALLS_PER_TURN,
            budget_seconds=IMAGE_BUDGET_SECONDS,
            turn_started_at=self._turn_started_at,
            now=time.time(),
        )
        images_left = max(0, IMAGE_MAX_IMAGES_PER_TURN - used_images)
        if calls_left <= 0 or images_left <= 0 or seconds_left < IMAGE_MIN_START_SECONDS:
            return None
        context = ImageToolContext(
            owner=self._owner,
            session_id=self._state.get("session_id"),
            on_call=self._on_call,
            calls_left=calls_left,
            images_left=images_left,
            seconds_left=seconds_left,
            deadline_at=(
                None
                if self._turn_started_at is None
                else self._turn_started_at + GATEWAY_TURN_DEADLINE_SECONDS
            ),
            first_option=1 + used_images,
        )
        tool = ImageGenerationAgentTool(context)
        self._tools.append(tool)
        self._contexts[id(tool)] = context
        return tool

    def budget(self, tool: ImageGenerationAgentTool) -> Tuple[int, float]:
        """``(calls, seconds)`` *tool* was sized with: its toolset's share."""
        context = self._contexts[id(tool)]
        return context.calls_left, context.seconds_left

    def _on_call(self, kind: str, count: int) -> None:
        """One image call is starting: "Generating 3 illustrations".

        Said BEFORE the images are generated, on both surfaces: the event, whose
        TOP-LEVEL ``tool_name`` / ``tool_input`` the frontend reads, and the row,
        for the polling transport.  The kind and the count, never the prompt.
        """
        tool_input = {"kind": kind, "count": count}
        line = f"Generating {count} {_image_kind_label(kind, count)}"
        _emit(
            StreamEventType.TOOL_CALL,
            content=line,
            metadata={"node": "architect"},
            tool_name=_IMAGE_PROGRESS_TOOL,
            tool_input=dict(tool_input),
        )
        _say(
            self._state,
            line,
            message_type="tool_call",
            metadata={"tool_name": _IMAGE_PROGRESS_TOOL, "tool_input": tool_input},
        )

    def _mine(self, toolset: Optional[AgentToolset]) -> List[ImageGenerationAgentTool]:
        if toolset is None:
            return []
        return [tool for tool in self._tools if any(tool is bound for bound in toolset.tools)]

    def seconds_in(self, toolset: Optional[AgentToolset]) -> float:
        """The seconds this pass's tools spent generating in *toolset*'s run."""
        return sum(tool.seconds for tool in self._mine(toolset))

    def without_tools(self, exc: Exception, toolset: Optional[AgentToolset]) -> bool:
        """A model call raised *exc*: ``True`` when it carried this pass's tool, so
        the caller makes the same call once more without it, and the pass binds it
        no more.  A call that carried none is not this pass's to handle: ``False``.

        Nor is a transient provider fault (``is_transient_model_failure``): the
        same call again at once would double the endpoint's load while it is
        overloaded (#380), so ``False`` and the caller fails as a call without the
        tool would.
        """
        if not self._mine(toolset):
            return False
        if is_transient_model_failure(exc):
            logger.warning(
                "image_tool_kept: the architect's call with its generate_image tool "
                "raised a transient %s; it is not made again without it",
                type(exc).__name__,
                extra={"session_id": self._state.get("session_id")},
            )
            return False
        self._model_call_failed = True
        logger.warning(
            "image_tool_failed: the architect's call with its generate_image tool "
            "raised %s; it is made once more without it",
            type(exc).__name__,
            exc_info=exc,
            extra={"session_id": self._state.get("session_id")},
        )
        return True

    def generated(self) -> List[Dict[str, Any]]:
        """The refs every tool of this pass made (R3 shape), in the order made."""
        return [dict(ref) for tool in self._tools for ref in tool.generated]

    def saved_tokens(self) -> List[str]:
        return [token for tool in self._tools for token in tool.saved_tokens()]

    def usage(self) -> Dict[str, Any]:
        """This pass's ``image_tool_usage`` entry (JSON-native)."""
        return {
            "calls": sum(tool.calls for tool in self._tools),
            "images": sum(tool.images for tool in self._tools),
            "seconds": float(sum(tool.seconds for tool in self._tools)),
        }


class _GatewayCallCap:
    """The Gateway's own share of a toolset it rides with ``generate_image`` (R9).

    Gateway tools do not count their own calls: the toolset does, and a merged
    toolset's cap is the Gateway's calls left PLUS the image tool's.  So every
    Gateway tool on it shares this cap, which lets through at most the Gateway's
    own calls left and refuses the rest without calling the service.  The
    seconds a Gateway tool is handed are clipped to what is left of the
    Gateway's own budget, the image tool's seconds not counted against it.
    """

    def __init__(
        self,
        *,
        calls_left: int,
        seconds_left: float,
        toolset_seconds: float,
        image_seconds: Callable[[], float],
    ) -> None:
        self.calls_left = calls_left
        self.calls = 0
        #: How much longer the toolset's clock runs than the Gateway's own budget.
        self._head_room = max(0.0, toolset_seconds - seconds_left)
        self._image_seconds = image_seconds

    def take(self) -> bool:
        """Count one Gateway call; ``False`` once the Gateway's calls are used up."""
        if self.calls >= self.calls_left:
            return False
        self.calls += 1
        return True

    def seconds(self, remaining_seconds: float) -> float:
        """The Gateway's own seconds left, given the toolset's *remaining_seconds*."""
        try:
            image_seconds = float(self._image_seconds())
        except Exception:
            image_seconds = 0.0
        return min(remaining_seconds, remaining_seconds - self._head_room + image_seconds)


class _CappedGatewayTool:
    """A Gateway tool on a merged toolset, under the shared :class:`_GatewayCallCap`.

    Shows the model exactly what the tool shows (its name, description and
    schema); ``wrapped`` is the tool itself, which the Gateway pass recognises
    as its own.
    """

    def __init__(self, tool: AgentTool, cap: _GatewayCallCap) -> None:
        self.wrapped = tool
        self._cap = cap
        self.name = tool.name
        self.description = tool.description
        self.args_schema = tool.args_schema
        self.parameters_json_schema = getattr(tool, "parameters_json_schema", None)

    def run(self, args: Any, *, remaining_seconds: float) -> str:
        if not self._cap.take():
            return _GATEWAY_CALLS_SPENT
        return self.wrapped.run(args, remaining_seconds=self._cap.seconds(remaining_seconds))


def _architect_toolset(
    gateway: Optional[_GatewayPass], images: Optional[_ImageToolPass]
) -> Optional[AgentToolset]:
    """A NEW toolset for one architect attempt, or ``None``: the call is today's.

    Without an image tool it is the Gateway pass's own toolset, exactly as before.
    The image tool alone rides a toolset of its own budget.  Beside Gateway tools
    it rides the same toolset: the call cap is the Gateway's calls left plus the
    image tool's, the clock runs for the longer of the two budgets, and every
    Gateway tool is wrapped in one shared :class:`_GatewayCallCap`, so the
    Gateway never makes more calls than its own budget allows (R9).
    """
    gateway_toolset = gateway.toolset() if gateway is not None else None
    image_tool = images.tool() if images is not None else None
    if image_tool is None:
        return gateway_toolset
    image_calls, image_seconds = images.budget(image_tool)
    if gateway_toolset is None:
        return AgentToolset(
            tools=(image_tool,), max_calls=image_calls, budget_seconds=image_seconds
        )
    budget_seconds = max(gateway_toolset.budget_seconds, image_seconds)
    cap = _GatewayCallCap(
        calls_left=gateway_toolset.max_calls,
        seconds_left=gateway_toolset.budget_seconds,
        toolset_seconds=budget_seconds,
        image_seconds=lambda: image_tool.seconds,
    )
    return AgentToolset(
        tools=tuple(_CappedGatewayTool(tool, cap) for tool in gateway_toolset.tools)
        + (image_tool,),
        max_calls=gateway_toolset.max_calls + image_calls,
        budget_seconds=budget_seconds,
    )


def _with_option_labels(message: str, refs: Sequence[Dict[str, Any]]) -> str:
    """*message* with each generated image's ``{{image:TOKEN}}`` said as "option N".

    The user sees the images as a card of numbered options under the reply, never
    as references, so one the model wrote in its message (its tool's description
    tells it not to) is said the way the card names it.  Any other reference is
    left as it is.
    """
    options = {ref["token"]: ref["option"] for ref in sanitize_generated_images(list(refs))}
    if not message or not options:
        return message

    def label(match: Any) -> str:
        token = match.group(1)
        return f"option {options[token]}" if token in options else match.group(0)

    return IMAGE_REF_RE.sub(label, message)


def _generated_images_metadata(
    refs: Sequence[Dict[str, Any]], spec: Optional[DeckSpec]
) -> List[Dict[str, Any]]:
    """The reply's :data:`GENERATED_IMAGES_METADATA_KEY` entries: each ref in the
    shared shape, ``slides`` the 1-based number of every slide of *spec* that
    references it.

    *spec* is the COMMITTED, canonical spec (an insert already re-stamped,
    operations already composed), so the numbers are the ones the user sees.
    ``None`` (a discussion, a data request, a confirmation or a refusal: nothing
    is built) places every image on no slide.
    """
    placed: Dict[str, List[int]] = {}
    if spec is not None:
        ordered = sorted(spec.slides, key=lambda slide: slide.position)
        for number, slide in enumerate(ordered, start=1):
            for token in refs_in(slide.model_dump()):
                placed.setdefault(token, []).append(number)
    entries = []
    for ref in refs:
        if not isinstance(ref, dict):
            continue
        token = ref.get("token")
        entries.append({**ref, "slides": placed.get(token, []) if isinstance(token, str) else []})
    return sanitize_generated_images(entries)


def _generated_images_reply_metadata(
    refs: Sequence[Dict[str, Any]], spec: Optional[DeckSpec]
) -> Optional[Dict[str, Any]]:
    """The reply's metadata for *refs*, or ``None`` when the turn generated none."""
    entries = _generated_images_metadata(refs, spec)
    return {GENERATED_IMAGES_METADATA_KEY: entries} if entries else None


def _generated_images_note(refs: Sequence[Dict[str, Any]]) -> str:
    """The ``system`` turn replayed after a reply that showed generated images.

    Each option by number, exact reference, kind and slides.  Built only from the
    sanitised entries' checked fields, never their prompt: this is a system
    turn, and the prompt is model-written text.
    """
    parts: List[str] = []
    for ref in sanitize_generated_images(list(refs)):
        slides = ref.get("slides") or []
        if not slides:
            where = "not on a slide"
        elif len(slides) == 1:
            where = f"on slide {slides[0]}"
        else:
            where = "on slides " + ", ".join(str(number) for number in slides)
        what = _image_kind_label(ref["kind"], 1)
        if ref.get("for_slide") is not None:
            what += f" for slide {ref['for_slide']}"
        parts.append(
            f"option {ref['option']} " + "{{image:" + ref["token"] + "}}" + f" ({what}, {where})"
        )
    return _GENERATED_IMAGES_NOTE_PREFIX + "; ".join(parts) + _GENERATED_IMAGES_NOTE_SUFFIX


def _reconcile_architect_output(out: Any, known: Set[str]) -> Tuple[Any, List[Optional[int]]]:
    """*out* with its image references reconciled against *known*, and the 1-based
    slide number of each reference it removed (``None``: not on a slide).

    A known reference is kept, a mistyped tail is fixed, anything else is removed
    (``reconcile_model_strings``), and the answer is re-validated.  An answer
    that cannot be reconciled (one that would no longer validate) is kept as
    the model wrote it, never failing the turn, and the failure is logged.
    Nothing later fixes such a reference: the builder counts every reference in
    its own slide's spec as known (``gateway_known_images``), so it reaches the
    slide's HTML and stays an unresolved ``{{image:…}}`` placeholder there.  An
    answer with nothing to change is returned as it is.
    """
    try:
        dumped = out.model_dump()
        fixed, removed = reconcile_model_strings(dumped, known)
        if fixed == dumped:
            return out, []
        reconciled = type(out).model_validate(fixed)
    except Exception:
        logger.warning(
            "Could not reconcile the image references in the architect's answer; it "
            "is kept as written",
            exc_info=True,
        )
        return out, []
    return reconciled, removed_slide_numbers(fixed, removed)


def _say_images_not_placed(
    state: dict, slides: Sequence[Optional[int]], sources: Optional[Sequence[str]] = None
) -> None:
    """One notice per slide an image reference was removed from (and one for any
    removed from no slide), in the wording of the turn's image *sources*."""
    for slide in sorted({slide for slide in slides if slide is not None}):
        _say(state, _image_not_placed_notice(slide, sources), message_type="info")
    if any(slide is None for slide in slides):
        _say(state, _image_not_placed_notice(None, sources), message_type="info")


#: What the architect says on an html-it deck when the message already is a story.
_HTMLIT_PASTED_STORY: Final = "Building the deck from the story you gave."


def architect_node(state: dict) -> Dict[str, Any]:
    """Decide the turn's intent, commit the spec, resolve every brand value.

    Reads the **previous arc verdict** through
    ``get_deck_review(db, deck_id, digest)`` — the ws4b signature, not the
    plan's ``(session_id, deck_id)`` (§4).  The digest is of the **currently
    committed** slides, i.e. what the deck looked like when the previous turn's
    deck review ran, resolved before this turn changes anything.  Without it,
    turn *n+1* re-proposes an arc the deck reviewer already rejected, forever.

    **Sole resolver of everything brand-related** (§L5): the style branch and
    the template bytes are resolved here, once per turn, so no builder
    re-resolves inside its own branch.  The resolution runs twice only when the
    architect changes the pin this turn — the flag the architect's own skill
    call needs cannot be derived from a contract the architect has not yet
    produced, so the inbound contract (the user's session selection, else the
    persisted spec's) resolves it first, and the committed contract re-resolves
    only if its ids differ.

    Three keys are reset on every pass, and the reason is the same for all
    three: ``target_positions``, ``fix_target`` and ``error_state`` are
    single-writer keys with **no reducer and no turn scoping**, so turn 2 would
    otherwise inherit turn 1's values from the checkpointer — an edit turn's
    ``target_positions`` would silently narrow the next build turn's coverage to
    the same slides.

    Reads only fields ``ArchitectOutput`` declares: ``intent``, ``message``,
    ``deck_spec``, ``data_request``, ``target_positions``,
    ``proposed_design_contract``, ``operations``, ``deck_changes``.

    **§4.6 lives here, in two halves and one hole.**  A committed spec is
    classified against the persisted one by :func:`classify_spec_change`.  A
    ``design_contract`` change forces coverage to every position — the one place
    a rebuild-all is correct — and a ``confirm_design_contract`` turn's message
    is augmented to name the slide style that confirming would drop (§L4).  The
    third case, a ``deck_level`` change, re-reviews every committed slide against
    the new spec — SERIALLY, here, see ``rereview_committed_slides`` for the
    measurement of why it cannot be a two-pass turn — and narrows coverage to the
    slides that contradict it, so still-valid work including manual edits
    survives.

    **An edit may add slides (#314).**  Which slides are new is derived by
    aligning the edit's spec to the persisted one (``align_slides``), never read
    off the model's targets; an alignment that would guess is refused.  The spec
    is re-stamped to ``0..m-1`` and the rows are shifted to match
    (``SlideWriter.insert_pending_slides``) before ``classify_spec_change``, and
    only the new and revised slides are targeted.

    **An edit may instead list its changes as operations** (architect edit
    operations, spec §4): insert, update, delete, replace and move, against the
    persisted deck, plus ``deck_changes`` for the deck-level fields.  Nothing is
    aligned or guessed then: :func:`_plan_operations_edit` composes the next spec
    deterministically, :func:`_apply_edit_plan` lays the rows out in one
    transaction, and exactly the inserted, updated and replaced slides are
    targeted.  An edit with neither field takes the full-spec path above,
    unchanged — older releases, the describe-only sweeper and a model that
    ignores its prompt all rely on it.  Every other turn ignores both fields.

    **One retry, and nothing said before the plan lands** (spec §5, §7).  Each
    answer is checked by :func:`_plan_answer`, which says and writes nothing.  A
    refusal the model can fix (:data:`RETRYABLE_EDIT_CODES`) asks the architect
    once more, with ``rejected_edit`` naming its answer and the problems, and the
    second answer is handled from the top.  A describe-only turn is never
    retried, and a retry call that raises leaves the first answer's refusal
    standing (the persisted-runtime family still fails the turn).  A build's or
    an edit's own message
    is said only once its plan has landed; on any refusal only the refusal is
    said, and its row records why (:data:`REFUSAL_METADATA_KEY`) so the next
    turn's architect is told.

    **AI Gateway MCP tools and UC MCP connections (agent mode).**  When the
    ACTOR's agent config has a ``gateway_mcp`` or ``mcp`` entry and a user is
    signed in (:func:`_gateway_pass`), every attempt is handed a NEW toolset of
    the architect's Gateway and connection tools holding
    what is left of the TURN's budget (every architect pass and attempt this turn
    spends one :data:`ARCHITECT_GATEWAY_MAX_CALLS` / seconds budget, clipped to
    the turn deadline); with nothing left the call is today's.  A call that
    carried the tools and raised (the provider refused a tool's schema, or the
    tool loop gave up) is made once more, through the same call site, with no
    toolset, and every later attempt of the pass is today's call; each connection
    it carried is said unavailable, and only the fallback's own failure fails
    the turn (or, on the retry, leaves the first answer's refusal standing), as
    any call's always has.  Each answer's image references are reconciled before
    it is planned (a mistyped tail fixed, an unknown one removed), each
    connection that could not be used is said once per turn, the slides an image
    could not be placed on are said only for a committed (unrefused) answer, and
    ``gateway_usage`` / ``gateway_images`` are written on every return path.
    Without a ``gateway_mcp`` or ``mcp`` entry none of this runs.

    **The generate_image tool (chat image generation).**  On a turn that is not
    describe-only, while image generation is available
    (:func:`_image_generation_available`, read on every turn), every attempt is
    handed a NEW ``generate_image`` tool holding what is left of the TURN's
    image budget (:class:`_ImageToolPass`), alone or beside the Gateway's tools
    on one toolset (:func:`_architect_toolset`).  A call that carried it and
    raised is made once more without it, exactly as for the Gateway's tools.  A
    turn whose tool made images reconciles each answer's image references as a
    Gateway pass does, says the not-placed notice in the generated-image
    wording, rewrites a generated reference in the reply's text to "option N",
    and puts the images on the reply's row and event
    (:data:`GENERATED_IMAGES_METADATA_KEY`, ``slides`` from the committed
    spec), the refusal's included.  ``generated_images`` / ``image_tool_usage``
    are written on every return path.  A bound tool that is never called
    changes nothing else, and with the feature off none of this runs.

    **An html-it deck** (``scoped_vals(state, "htmlit_deck")``).  The payload
    describes the deck as it is on screen: ``htmlit_deck.architect_view`` of the
    stored story as ``current_deck_spec``, one position per topic, no stage
    slide and no design-system library.  The ``generate_image`` tool is not
    bound, :func:`_plan_answer` never refuses, and every intent takes the one
    early return, which carries ``deck_spec`` and, on an edit,
    ``htmlit_changes`` for the story writer.  A message that already is a whole
    story makes no model call.
    """
    session_id = state["session_id"]
    turn_id = state["turn_id"]
    initiated_by = state.get("initiated_by")

    # #319: the placeholder's first stage, for the whole architect call
    report_phase(TurnPhase.PLANNING)

    # ---- html-it mode (spec "The architect on an html-it deck") -------------
    # The story is read once, and a read error fails the turn (fail closed: an
    # unreadable story is never "no story").  A message that already is a whole
    # story makes no model call: the story writer builds from it.
    htmlit = bool(scoped_vals(state, "htmlit_deck"))
    htmlit_story: Optional[dict] = None
    htmlit_ds_id: Optional[int] = None
    if htmlit:
        loaded = htmlit_deck.load(session_id)
        htmlit_story = loaded["story"] if loaded else None
        if htmlit_deck.story_in_message(scoped_vals(state, "user_request")) is not None:
            message = _HTMLIT_PASTED_STORY
            _say_architect_message(state, message, "build", metadata=None)
            return {
                "architect_intent": "build",
                "architect_message": message,
                "target_positions": None,
                "fix_target": None,
                "error_state": None,
            }
        htmlit_ds_id = htmlit_deck.htmlit_design_system_id()

    committed_rows = _committed_slide_rows(session_id)
    committed_htmls = [row.get("html") or "" for row in committed_rows]
    committed_positions = {
        row.get("position")
        for row in committed_rows
        if row.get("position") is not None
    }
    # On an html-it deck a topic is a slide: the deck on screen has one position
    # per topic, and the payload counts them.
    #
    # A stored story the current kit cannot build (a re-vendor tightened the
    # builders) is a deck with no committed topics: no positions, no
    # current_deck_spec.  ``htmlit_story`` itself is kept, so the story writer's
    # revise prompt still carries it and this build or edit turn revises it
    # (spec "Kit upgrades"; the fallback page promises exactly this).
    htmlit_topic_count = 0
    htmlit_view = None  # the stored story as a DeckSpec, when the kit builds it
    if htmlit_story:
        try:
            htmlit_topic_count = htmlit_deck.topic_count(htmlit_story)
            htmlit_view = htmlit_deck.architect_view(htmlit_story, htmlit_ds_id)
        except ValueError:
            logger.warning(
                "The stored html-it story does not build with the current kit; "
                "this turn revises it from no committed topics",
                exc_info=True,
            )
            htmlit_topic_count = 0
            htmlit_view = None
    if htmlit:
        committed_positions = set(range(htmlit_topic_count))
    prior_digest = compute_deck_digest(committed_htmls) if committed_htmls else None
    prior_review = None
    if prior_digest is not None:
        try:
            with get_db_session() as db:
                deck_id = _resolve_deck_id(db, session_id)
                stored = (
                    get_deck_review(db, deck_id, prior_digest)
                    if deck_id is not None
                    else None
                )
            if stored is not None:
                # get_deck_review returns Finding OBJECTS; the payload is
                # serialised with json.dumps, where a pydantic model would land
                # in the prompt as its repr.  The stored ``author`` is the
                # reviewing user's identity and stays out (#258: nothing
                # session- or user-specific reaches any role's model).
                prior_review = {
                    "digest": stored.get("digest"),
                    "findings": [
                        f.model_dump() if hasattr(f, "model_dump") else f
                        for f in (stored.get("findings") or [])
                    ],
                }
        except Exception:
            logger.warning(
                "Could not read the previous deck review; the architect will "
                "re-propose without it",
                exc_info=True,
            )

    persisted_spec_dict = None
    if htmlit:
        # The deck as it is on screen, built in memory; nothing is written.
        if htmlit_view is not None:
            persisted_spec_dict = htmlit_view.model_dump()
    else:
        try:
            persisted_spec_dict = read_deck_spec(session_id)
        except Exception:
            logger.debug("No persisted deck spec", exc_info=True)
    prior_spec: Optional[DeckSpec] = None
    if isinstance(persisted_spec_dict, dict):
        try:
            prior_spec = DeckSpec.model_validate(persisted_spec_dict)
        except Exception:
            logger.warning("Persisted deck spec does not validate", exc_info=True)

    inbound_contract = _session_contract(session_id)
    if inbound_contract is None and prior_spec is not None:
        inbound_contract = prior_spec.design_contract
    brand = _resolve_brand(inbound_contract)

    # ``describe_only`` is read ahead of the payload because a describe-only turn
    # resolves no slide references (#313, D4); it is the one definition the edit
    # guards below also use.
    describe_only = bool(scoped_vals(state, "describe_only"))
    conversation = _conversation(session_id)
    slide_payload = architect_slide_payload(
        conversation,
        state.get("architect_message"),
        _deck_positions(committed_positions, prior_spec),
        describe_only=describe_only,
        # The Stage Slide: read ONLY through scoped_vals (a raw or earlier
        # turn's value is no stage) and resolved against THIS deck's committed
        # rows, by stable id first and never falling back to the number.  The
        # rows always go in (``[]`` included), so the payload always carries
        # ``stage_slide``; the resolved value is ints only.  An html-it deck's
        # frame has no Tellr stage, so its stage is always null.
        stage_slide=None if htmlit else scoped_vals(state, "stage_slide"),
        slide_rows=[] if htmlit else committed_rows,
    )

    # The model-facing payload is content only (#258, user decision): no
    # session, user, turn or release identifier.  This dict is built for the
    # model alone, so it IS the architect's allowlist; ``session_id`` stays in
    # the node for the reads above and the writes below, and the trace gets the
    # root/actor pair through ``_assembly_context``.
    # The actor's config is read once: for the data sources below and for the
    # Gateway pass.
    actor_config = (
        _actor_agent_config(state, consequence="the architect runs without Gateway tools")
        if state.get("actor_session_id")
        else None
    )
    payload = {
        "conversation": conversation,
        "message": state.get("architect_message"),
        "current_deck_spec": persisted_spec_dict,
        "committed_slide_count": htmlit_topic_count if htmlit else len(committed_htmls),
        # #313: the user's 1-based slide numbers mapped to positions, and every
        # slide reference in the user's latest message already resolved
        # (src/domain/slide_numbering.py), so the model copies positions instead
        # of computing them.
        "slide_numbering": slide_payload["slide_numbering"],
        "slide_references": slide_payload["slide_references"],
        # The slide on the viewer's stage at send time, as its CURRENT
        # ``{"slide_number", "position"}``, or null.  Context only: it never
        # adds to slide_references or sets this turn's targets.
        "stage_slide": slide_payload["stage_slide"],
        "previous_deck_review": prior_review,
        "available_design_contract": (
            inbound_contract.model_dump() if inbound_contract else None
        ),
        "template_sections": brand["section_inventory"],
        "resolved_style": brand["resolved_style"],
        # §M1, as a PAYLOAD key and not a tool manifest — see
        # _design_system_library.  Without this the architect cannot offer a
        # brand it cannot see: available_design_contract carries only the ids
        # already in force, so every other design system in the org is invisible.
        # Empty on an html-it deck, so no design-contract change is proposed there.
        "design_system_library": [] if htmlit else _design_system_library(),
        # The token names and template classes the deck style may use, without
        # any font data (see src/domain/deck_style.py).
        "deck_style_context": deck_style_context(
            brand["token_css"],
            brand["style_block"],
            _design_system_logos(inbound_contract.design_system_id)
            if brand["design_system_active"]
            and inbound_contract is not None
            and inbound_contract.design_system_id is not None
            else [],
        ),
        # What the data analyst can query this turn (names and descriptions only).
        "data_sources": _analyst_data_sources(actor_config),
    }
    # What the user pointed at on the stage slide: label and text only, never a
    # path or a tag.  Present only when this turn pointed at something AND the
    # stage slide resolved against the deck.
    pointed = scoped_vals(state, "stage_elements")
    if pointed and slide_payload["stage_slide"] is not None:
        payload["pointed_elements"] = [
            {"label": e["label"], "text": e["text"]} for e in pointed
        ]

    # ---- ask, plan, and at most once ask again (spec §5) ---------------------
    # Every answer is planned BEFORE anything is said or written: _plan_answer
    # runs every check that can refuse it and has no side effects, so a refused
    # answer leaves no trace.  When the refusal is one the model can fix
    # (RETRYABLE_EDIT_CODES), the architect is asked once more with the SAME
    # payload plus ``rejected_edit`` — what it answered and exactly why that was
    # refused — and the second answer is planned from the top: it may be another
    # intent, a discussion included, and it passes every check the first did.  At
    # most two calls per turn, by the loop's bound; a second refusal degrades
    # with the second answer's problems.  A row write that fails later is never
    # retried: it is the deck's state, not the answer's.  A describe-only turn
    # (the arc-review sweeper) is never retried either: it is addressed to
    # nobody and builds nothing, so a second model call buys it nothing.
    rejected_edit: Optional[Dict[str, Any]] = None
    answer: Optional[_PlannedAnswer] = None
    # AI Gateway MCP tools and UC MCP connections: ``None`` without a
    # ``gateway_mcp`` or ``mcp`` entry (or a signed-in user), and then every
    # line below runs exactly as before.  The image
    # references an answer may keep: the ones the turn's Gateway tools saved,
    # and every one already in the payload (the conversation, the user's message,
    # the persisted spec) or in the committed slides.
    gateway = (
        _gateway_pass(state, actor_config, agent="architect")
        if state.get("actor_session_id") and not describe_only
        else None
    )
    # The generate_image tool: ``None`` on a describe-only turn (nobody is there
    # to see an image) and while image generation is not available, read on
    # every turn (R5); then every line below runs exactly as before.  When it
    # is bound, the images it makes are known too, and a turn whose tool made
    # images has its references reconciled even without a Gateway pass.  A
    # bound tool that is never called changes nothing.  Never on an html-it
    # deck: a story has no image field, so it cannot place an image.
    images = (
        _ImageToolPass(state, _turn_image_owner(state))
        if not describe_only and not htmlit and _image_generation_available()
        else None
    )
    if images is None and not describe_only and _showed_generated_images(conversation):
        # R16: no image tool this turn, but the conversation showed generated images,
        # so the architect is told it cannot make new ones (else it may follow the
        # earlier image replies and claim images it never made).  A conversation that
        # never showed any is exactly what it was.
        payload["conversation"] = [
            *conversation,
            {"role": "system", "content": _IMAGE_TOOL_OFF_NOTE},
        ]
    known_images: Set[str] = (
        _turn_tool_images(state) | refs_in(payload) | refs_in(committed_htmls)
        if gateway is not None or images is not None or _turn_generated_tokens(state)
        else set()
    )
    images_not_placed: List[Optional[int]] = []
    image_sources: List[str] = []
    for attempt in range(2):
        # A NEW toolset per attempt, holding what is left of the turn's budgets
        # (a retry never inherits the first attempt's counters): the Gateway's
        # tools, a fresh generate_image, or both on one toolset.
        toolset = _architect_toolset(gateway, images)
        retry_failed = False
        # At most twice round: a call that carried Gateway tools or the image
        # tool and raised is made once more, through this same call site, with
        # no toolset (today's call).  A first call without them is made once
        # more only when its answer did not parse (architect_parse_retry, below).
        for fallback in (False, True):
            try:
                out = get_agent_runtime().run(
                    "architect",
                    state["graph_release_id"],
                    # A NEW dict on the retry, never the first one mutated: the
                    # runtime, and the trace of the first call, keep the payload
                    # they were handed.
                    payload
                    if rejected_edit is None
                    else payload | {"rejected_edit": rejected_edit},
                    _assembly_context(
                        brand["design_system_active"],
                        state.get("root_session_id"),
                        state.get("actor_session_id"),
                        toolset=toolset,
                    ),
                ).output
            except TurnFencedError:
                # A tool's write was refused: the turn was stopped.  Never retried
                # without tools (another model call); it ends the node.
                raise
            except Exception as exc:
                if gateway is not None:
                    gateway.spent(
                        toolset,
                        exclude_seconds=images.seconds_in(toolset) if images is not None else 0.0,
                    )
                # BOTH passes are told, so the operator is ``|``, never ``or``: a
                # short-circuit would leave one of them binding its tools on the
                # next attempt (and the Gateway's connections unsaid).
                if not fallback and (
                    (gateway is not None and gateway.without_tools(exc, toolset))
                    | (images is not None and images.without_tools(exc, toolset))
                ):
                    # Neither tool must ever be what fails the turn (I2).
                    toolset = None
                    continue
                if answer is None:
                    if (
                        not fallback
                        and not describe_only
                        and is_provider_parse_error(exc)
                    ):
                        # An answer the parser refused (a field in the wrong place,
                        # text that is not the schema) is a model glitch, not a
                        # verdict on the request: the same call is made once more,
                        # as the builder, build reviewer and fixer each do.  This
                        # call carried no tools (one that did took the branch
                        # above), so the second call is the same call, and a
                        # second refusal fails the turn below.  A describe-only turn
                        # builds nothing, so a second call buys it nothing.
                        logger.warning(
                            "architect_parse_retry: the architect's answer did not "
                            "parse (%s); asking once more",
                            type(exc).__name__,
                            exc_info=True,
                            extra={"session_id": session_id},
                        )
                        toolset = None
                        continue
                    # The first call fails the turn as it always has: there is no
                    # refusal to fall back on.
                    raise
                # The retry is a second chance, not a new way to fail the turn: a
                # retry call that raises (the endpoint, an answer that does not
                # parse) leaves the turn refused exactly as the first answer
                # earned, with its code, sentence and problems — `answer` is still
                # the first one's.  The persisted-runtime family still fails the
                # turn, as it does on every model call.
                _raise_if_persisted_runtime_failure(exc)
                logger.warning(
                    "architect_retry_failed: the architect's retry call raised %s; the "
                    "turn is refused with the first answer's refusal (%s)",
                    type(exc).__name__,
                    answer.refusal["code"],
                    exc_info=True,
                    extra={"session_id": session_id},
                )
                retry_failed = True
            break
        if retry_failed:
            break
        if gateway is not None:
            gateway.spent(
                toolset,
                exclude_seconds=images.seconds_in(toolset) if images is not None else 0.0,
            )
        generated_tokens = _turn_generated_tokens(state) | (
            set(images.saved_tokens()) if images is not None else set()
        )
        if gateway is not None or generated_tokens:
            # Before anything plans, says or writes this answer: an image
            # reference it may not keep is fixed or removed (Review Focus 4).
            # Only on a Gateway pass or a turn whose tool made images: an image
            # tool that was bound and never called reconciles nothing.
            out, images_not_placed = _reconcile_architect_output(
                out,
                known_images
                | set(gateway.saved_tokens() if gateway is not None else ())
                | generated_tokens,
            )
            image_sources = _image_sources(
                gateway=gateway is not None or bool(scoped_vals(state, "gateway_usage")),
                generated=bool(generated_tokens),
            )
        # Every answer's deck style is sanitised before it is planned, so nothing
        # downstream — the plan, the commit, the deck.css write, the retry's echo
        # of this answer — sees one the sanitiser has not passed.
        out, deck_style_dropped = _sanitise_answer_deck_style(
            out, session_id, prior_spec=prior_spec, brand=brand
        )
        answer = _plan_answer(
            state,
            out,
            describe_only=describe_only,
            inbound_contract=inbound_contract,
            prior_spec=prior_spec,
            committed_rows=committed_rows,
            committed_positions=committed_positions,
            brand=brand,
            slide_payload=slide_payload,
            deck_style_dropped=deck_style_dropped,
            htmlit=htmlit,
        )
        refusal = answer.refusal
        if (
            attempt
            or describe_only
            or refusal is None
            or refusal["code"] not in RETRYABLE_EDIT_CODES
        ):
            break
        rejected_edit = {
            "your_previous_answer": out.model_dump(
                include=_PREVIOUS_ANSWER_FIELDS, mode="json"
            ),
            "problems": [_problem_payload(p) for p in _refusal_problems(refusal)],
        }
        logger.info(
            "architect_retry: the architect's %s answer was refused (%s: %s); "
            "asking once more with the problems",
            out.intent,
            refusal["code"],
            refusal["message"],
            extra={"session_id": session_id},
        )

    # Each connection that could not be used (listed or called), once per
    # service per turn, then each slide an image could not be placed on, only
    # for an answer that is committed: a refused one's slides are never built,
    # so there is nothing to tell the user about them (T6-1).  The wording names
    # where the turn's images came from (R10).  With no Gateway pass and no
    # generated image nothing was reconciled, so nothing is said.
    if gateway is not None:
        gateway.say_failures()
    if answer.refusal is None:
        _say_images_not_placed(state, images_not_placed, image_sources)

    intent = answer.intent
    message = answer.message
    # The images the turn's generate_image tool made, earlier passes first: the
    # reply carries them as metadata (the options card), and a reference to one
    # in the reply's own text is said as the card names it, "option N".
    turn_generated = [
        ref for ref in scoped_vals(state, "generated_images") if isinstance(ref, dict)
    ] + (images.generated() if images is not None else [])
    if turn_generated:
        message = _with_option_labels(message, turn_generated)
    # From here on the answer's spec and brand ARE the turn's (an operations
    # plan's composed spec and brand, else the model's spec and the brand of its
    # contract): every later step — classify_spec_change, the re-review, state,
    # the pre-fan-out write — reads `spec` and `brand`.
    spec = answer.spec
    brand = answer.brand
    plan = answer.plan
    alignment = answer.alignment

    updates: Dict[str, Any] = {
        "architect_intent": intent,
        "architect_message": message,
        "target_positions": None,
        "fix_target": None,
        "error_state": None,
    }
    if gateway is not None:
        # Written here, before the first return, so every return path carries
        # them (the ask_data one included): the turn's later passes read what
        # this one spent, said and saved.
        updates["gateway_usage"] = scoped(turn_id, [gateway.usage()])
        updates["gateway_images"] = scoped(turn_id, gateway.saved_tokens())
    if images is not None:
        # The same, for the generate_image tool: what this pass made (the turn's
        # later passes reconcile against it and the builders' allow-list holds
        # it) and what it spent (the turn's later passes are sized from it).
        updates["generated_images"] = scoped(turn_id, images.generated())
        updates["image_tool_usage"] = scoped(turn_id, [images.usage()])

    if intent not in ("build", "edit") or htmlit:
        # Said straight away (spec §7): nothing is planned on these turns, so
        # there is nothing to land first and nothing left that could refuse them.
        # Nothing is built either, so every image the turn made is on no slide.
        #
        # An html-it deck returns here on EVERY intent: the story writer applies
        # a build or an edit to the story, so no slide row, deck-level column,
        # title or brand is written below.  It carries the turn's spec (the
        # answer's, else the deck as it is on screen) with the code-owned Genie
        # figures, and an edit's changes.
        if htmlit and intent in ("build", "edit"):
            spec_out = spec
            if spec_out is None and htmlit_view is not None:
                spec_out = htmlit_view
            if spec_out is not None:
                genie_figures = _code_owned_genie_figures(state, prior_spec)
                if genie_figures:
                    spec_out = _with_genie_figures(spec_out, genie_figures)
                updates["deck_spec"] = spec_out
            if intent == "edit":
                planned = answer.out
                updates["htmlit_changes"] = scoped(
                    turn_id,
                    {
                        "target_positions": list(planned.target_positions or []),
                        "operations": [
                            op.model_dump(mode="json", exclude_none=True)
                            for op in (planned.operations or [])
                        ],
                        "deck_changes": (
                            planned.deck_changes.model_dump(mode="json", exclude_none=True)
                            if planned.deck_changes is not None
                            else None
                        ),
                    },
                )
        _say_architect_message(
            state,
            message,
            intent,
            metadata=_generated_images_reply_metadata(turn_generated, None),
        )
        if intent == "ask_data":
            # GraphState declares no key for the analyst's request and undeclared
            # keys are silently dropped (§11), so it travels in architect_message —
            # the same key the analyst answers through.
            updates["architect_message"] = "\n\n".join(
                [message, "DATA REQUEST: " + out.data_request.model_dump_json()]
            )
            return updates
        # discuss and confirm_design_contract both END the turn. A confirmation
        # WAITS for the user, so nothing may restyle before they answer, and the
        # proposal stays in proposed_design_contract — never in deck_spec (§M1).
        return updates

    if answer.refusal is not None:
        # A refused edit builds nothing, but the images it made are the user's to
        # see and use: the refusal row carries them, on no slide.
        _degrade_edit(
            state,
            updates,
            answer.refusal,
            extra_metadata=_generated_images_reply_metadata(turn_generated, None),
        )
        return updates

    # ---- Genie One figures are code-owned (Genie One in agent mode) ----------
    # Applied once, here, before any writer reads the spec: the operations
    # layout writes plan.spec, the insert shift and the deck-level write `spec`.
    # The figures are the ones the code built from Genie One's result rows, so the
    # model's copy of them (retyped, dropped, or inherited through
    # compose_edit_spec) never reaches resolved_data.  classify_spec_change does
    # not compare resolved_data, so this triggers no deck-level re-review.
    genie_figures = _code_owned_genie_figures(state, prior_spec)
    if genie_figures:
        if spec is not None:
            spec = _with_genie_figures(spec, genie_figures)
        if plan is not None:
            plan = dataclass_replace(plan, spec=_with_genie_figures(plan.spec, genie_figures))

    # ---- the operations path: land the plan (spec §4 step 4) ----------------
    # The rows are laid out FIRST — before the targets are read, any builder is
    # dispatched or classify_spec_change runs — for the reasons the insert shift
    # below gives: builders land by position, and a deck-level re-review must
    # read each slide's own row against its own composed entry.  A layout that
    # does not land is refused like a failed shift, with nothing written.
    if plan is not None:
        landing_degrade = _apply_edit_plan(state, plan, committed_rows, updates)
        if landing_degrade is not None:
            _degrade_edit(
                state,
                updates,
                landing_degrade,
                extra_metadata=_generated_images_reply_metadata(turn_generated, None),
            )
            return updates

    # An edit that adds slides.  Its spec is re-stamped to positions 0..m-1, the
    # numbering the shifted rows will have, and that canonical spec is the one
    # every later step uses: the targets, the shift, classify_spec_change, state
    # and the pre-fan-out write.
    inserting = alignment is not None and bool(alignment.inserted_indices)
    if inserting:
        model_to_final = {
            position: index for index, position in enumerate(alignment.new_positions)
        }
        spec = spec.model_copy(
            update={
                "slides": [
                    slide.model_copy(update={"position": model_to_final[slide.position]})
                    for slide in sorted(spec.slides, key=lambda s: s.position)
                ]
            }
        )

    # Every slide the edit's spec changes is rebuilt, not only the ones the model
    # named: a slide whose brief changed but is not rebuilt is spec/slide drift.
    edit_targets: List[int] = []
    if plan is not None:
        # Exactly the inserted, updated and replaced slides, as _apply_edit_plan
        # set them once the rows had landed.  The model's own targets were
        # compared, and a difference logged, by the planner; the #313 D5 guard
        # has nothing to check, since no target here is the model's.
        edit_targets = list(updates["target_positions"])
    elif inserting:
        # D3: exactly the new and the revised slides, in the canonical numbering.
        # The model's targets are NOT honoured: one that counted in the old
        # numbering would rebuild (and destroy any hand edit on) a slide that
        # only moved.  They are compared, and a difference is logged.
        edit_targets = sorted(
            set(alignment.inserted_indices) | set(alignment.revised_indices)
        )
        updates["target_positions"] = list(edit_targets)
        model_targets = sorted(
            {model_to_final[p] for p in out.target_positions if p in model_to_final}
        )
        unknown = sorted(p for p in out.target_positions if p not in model_to_final)
        if model_targets != edit_targets or unknown:
            logger.warning(
                "insert_targets_disagree: the model targeted positions %s (%s once "
                "re-stamped%s) but the edit adds %s and revises %s; building %s",
                sorted(out.target_positions),
                model_targets,
                f"; {unknown} are not in its spec" if unknown else "",
                list(alignment.inserted_indices),
                list(alignment.revised_indices),
                edit_targets,
                extra={"session_id": session_id},
            )
        # The #313 D5 guard is skipped: on an add, a named slide is the ANCHOR
        # ("after slide 3"), never a target, so missing it is no off-by-one.
    elif intent == "edit":
        if alignment is not None:
            # Equal length: the revised POSITIONS, which equal the positional
            # comparison below on any deck, gapped included.
            changed = set(alignment.revised)
        else:
            # No alignment ran (a describe-only turn): today's comparison.
            prior_by_position = (
                {s.position: s for s in prior_spec.slides} if prior_spec else {}
            )
            changed = {
                s.position
                for s in spec.slides
                if s != prior_by_position.get(s.position)
            }
        edit_targets = sorted(set(out.target_positions) | changed)
        updates["target_positions"] = list(edit_targets)
        # #313 (D5), log only: the user named slides and the model's targets miss
        # every one of them, the signature of an off-by-one.  Nothing is
        # overridden or degraded — an off-by-one model also revised the wrong
        # SlideSpec, and legitimate edits can be disjoint from the named slides
        # ("slide 2 is perfect; tighten the rest").  Not on a describe-only turn,
        # which resolves no references.
        if not describe_only and edit_ignores_references(
            out.target_positions, slide_payload["slide_references"]
        ):
            logger.warning(
                "The edit targets positions %s but the user's message named %s; "
                "the model may have read a slide number as a position",
                sorted(out.target_positions),
                "; ".join(
                    f"{ref['text']!r} (positions {ref['positions']})"
                    for ref in slide_payload["slide_references"]
                ),
                extra={"session_id": session_id},
            )

    # A BUILD answer to an add rebuilds every position in place, so identity and
    # records stay by position and every slide after the new one is
    # mis-attributed (pre-existing build semantics, D1).  Diagnostic only: it
    # changes nothing, and it must never fail a build that shrinks or reorders
    # the deck, which the alignment refuses (C10).
    if (
        intent == "build"
        and prior_spec is not None
        and committed_rows
        and not describe_only
    ):
        try:
            probe = align_slides(prior_spec.slides, spec.slides)
        except AlignmentRefused:
            probe = None
        if probe is not None and probe.inserted_indices and not probe.revised_indices:
            logger.warning(
                "build_looks_like_insert: the build's deck_spec is the persisted "
                "spec plus new slides at %s over %d committed rows; a build "
                "rebuilds every position in place, so the slides after them lose "
                "their identity and records",
                list(probe.inserted_indices),
                len(committed_rows),
                extra={"session_id": session_id},
            )

    # ---- #314 (D4): shift the rows for the new slides ------------------------
    # At commit, before any builder is dispatched (builders land BY POSITION, so
    # a shift at land time would interleave with them) and BEFORE
    # classify_spec_change, so a deck-level re-review reads each shifted slide
    # against its own spec entry.  ALWAYS called on an insert, whatever the
    # top-of-node read returned: that read swallows errors and returns [], and
    # the shift re-reads in its own transaction and refuses rows the node did
    # not plan against.  One transaction: rows, pending placeholders, the
    # canonical spec and the version bump, or nothing.
    if inserting:
        shift_degrade: Optional[Dict[str, str]] = None
        try:
            SlideWriter().insert_pending_slides(
                session_id,
                alignment.inserted_indices,
                deck_spec=spec.to_json(),
                expected_rows=[
                    (row.get("slide_id"), row.get("content_hash"))
                    for row in committed_rows
                ],
                created_by=initiated_by,
                mutation=_deck_mutation_context(
                    session_id,
                    state.get("graph_release_id"),
                    operation="insert_slide",
                    object_type="deck",
                ),
            )
        except TurnFencedError:
            raise
        except SlideRowsChangedError:
            # Caught before Exception: it IS a RuntimeError, and a deck someone
            # changed mid-plan is a retry, not a failure.
            logger.warning(
                "The deck's rows changed while the architect planned an insert; "
                "nothing was shifted",
                exc_info=True,
                extra={"session_id": session_id},
            )
            shift_degrade = dict(_ROWS_CHANGED_DEGRADE)
        except Exception as exc:
            _raise_if_persisted_runtime_failure(exc)
            logger.exception("Shifting the rows for an insert failed")
            shift_degrade = _rows_failed_degrade(exc)
        if shift_degrade is not None:
            _degrade_edit(
                state,
                updates,
                shift_degrade,
                extra_metadata=_generated_images_reply_metadata(turn_generated, None),
            )
            return updates
        logger.info(
            "Inserted slides at %s (revised %s); the rows are shifted and the new "
            "positions hold pending placeholders",
            list(alignment.inserted_indices),
            list(alignment.revised_indices),
            extra={"session_id": session_id},
        )

    # ---- spec §7: the plan has landed, so say what it does ------------------
    # A build's or an edit's own message is said only HERE: once every check has
    # passed and the rows are laid out (the operations layout or the insert shift
    # above), so a refused answer's message is never shown — a refusal says only
    # the refusal (_degrade_edit).  Before the notices about blanks below, which
    # qualify it, and before classify_spec_change, so a deck-level re-review's
    # notice follows the message it reports on.  The images the turn made are
    # placed by the COMMITTED spec: canonical now (an insert re-stamped,
    # operations composed), and no later step moves a slide or rewrites a brief.
    _say_architect_message(
        state,
        message,
        intent,
        metadata=_generated_images_reply_metadata(turn_generated, spec),
    )

    # #314 follow-up (N1): an untouched blank is never built.  Insert-turn
    # references count the pre-insert deck and name an anchor, so none is passed.
    blanks_said: Set[int] = set()
    numbering = slide_payload["slide_numbering"]
    if plan is not None:
        # Decided on the composed deck (spec §4): a blank no insert, update or
        # replace produced is untouched, wherever the layout moved it.  Both
        # inputs are in the plan's own numbering, the spec's positions and its
        # rebuild.  The targets list is clean of untouched blanks by
        # construction; the design-contract and deck-level lists below are what
        # this filters.
        untouched_blanks = _untouched_blank_positions(
            spec, None, False, rebuild=plan.rebuild
        )
        # C12: the "still blank" notice is said HERE, once, for every blank the
        # user named that no operation acted on or anchored to, in the user's own
        # numbers (the pre-message deck the references count).  Not left to the
        # lists' drops: the targets never hold the blank, so a plain edit would
        # never say it, and a rebuild-all would say a blank the user named only
        # as a place or to move it.  So those drops get no references.  After the
        # rows have landed, so a refused edit says only its refusal, and after the
        # model's message, so the notice follows the message it qualifies.
        _say_named_blanks(
            session_id,
            _blanks_named_but_left_alone(
                prior_spec, out.operations or [], slide_payload["slide_references"]
            ),
            slide_payload["slide_references"],
            numbering,
            blanks_said,
        )
        blank_refs = []
    else:
        untouched_blanks = _untouched_blank_positions(spec, alignment, inserting)
        blank_refs = [] if inserting else slide_payload["slide_references"]
    if untouched_blanks:
        edit_targets = _drop_untouched_blanks(
            session_id, edit_targets, untouched_blanks, blank_refs, numbering, blanks_said
        )
        updates["target_positions"] = list(edit_targets)

    # ---- §4.6: what does this commit change about the DECK, not a slide? ----
    # Classified AFTER the edit turn's target_positions is set, so the
    # design-contract branch below OVERRIDES it.  Reversing the two lines is the
    # whole defect: an "edit slide 2, and use the Acme brand" turn would restyle
    # the deck and rebuild only slide 2, leaving nineteen slides rendering
    # against a stylesheet the deck no longer has.
    spec_change = classify_spec_change(spec, prior_spec)
    if spec_change == "design_contract":
        # THE one place a rebuild-all is correct (§4.6).  A restyle genuinely
        # affects every slide, so re-review-then-selective-rebuild would flag all
        # of them anyway.  It is gated on confirmation by the topology rather
        # than by a flag: the architect asks with `confirm_design_contract`,
        # which routes to END and dispatches nothing, so a build/edit turn whose
        # spec CHANGES the contract is by construction the turn that applies an
        # answered confirmation.
        #
        # Written as the explicit position list rather than left as None.  On a
        # build turn the two are equivalent — `_covered_positions` derives every
        # spec position when target_positions is None — but only the explicit
        # list also covers the EDIT turn, and only the explicit list is visible
        # in final state, so "confirming rebuilt every position" is observable
        # rather than inferred from an absence.
        updates["target_positions"] = _drop_untouched_blanks(
            session_id,
            [slide.position for slide in spec.slides],
            untouched_blanks, blank_refs, numbering, blanks_said,
        )
        logger.info(
            "Design-contract change committed; rebuilding every position",
            extra={"session_id": session_id},
        )
    elif spec_change == "deck_level":
        # §4.6's other half: re-review ALL, rebuild only what fails.  A new
        # audience logically invalidates every slide, but a blanket rebuild-all
        # was rejected as expensive and destructive, so every committed slide is
        # scored against the NEW spec and only the ones that contradict it are
        # rebuilt — which is what preserves still-valid work INCLUDING manual
        # user edits.  The pass runs serially inside rereview_committed_slides;
        # its docstring carries the measurement of why it cannot be the two-pass
        # turn the plan imagined.
        report_phase(TurnPhase.CHECKING_SLIDES)
        verdicts = rereview_committed_slides(
            session_id,
            spec,
            brand,
            state["graph_release_id"],
            state.get("root_session_id") or "",
            state.get("actor_session_id") or "",
        )
        if not verdicts["committed"]:
            # Nothing committed to score (an unbuilt deck, or the row read
            # failed).  Coverage is left exactly as the architect set it: writing
            # an empty target list here would make the turn cover NOTHING and
            # complete vacuously, which is worse than building what was asked.
            logger.warning(
                "Deck-level spec change with no committed slide to re-review; "
                "leaving this turn's coverage as the architect set it",
                extra={"session_id": session_id},
            )
        else:
            # A position the new spec declares but no row covers cannot be
            # "still valid" — there is nothing there — so it joins the rebuild
            # set.  Without this a deck-level change that also ADDS a slide would
            # silently never build the new one.
            uncovered = {
                slide.position for slide in spec.slides
            } - verdicts["committed"]
            # An explicit edit request is honoured whatever the review said: the
            # user asked for that slide, so "it still fits the brief" is not a
            # reason to refuse.
            requested = set(edit_targets)
            rebuild = _drop_untouched_blanks(
                session_id,
                sorted(verdicts["failing"] | uncovered | requested),
                untouched_blanks, blank_refs, numbering, blanks_said,
            )
            updates["target_positions"] = rebuild
            # On an edit, a slide rebuilt only because it fails the new brief is
            # EDITED from its stored HTML (spec §2 goal 5), so the parts the
            # review did not fault — hand edits included — survive.  Merged into
            # the operations plan's instructions in `updates` (created when the
            # turn has none), never read from state, which holds a previous
            # turn's.  A build turn rebuilds from the plan, as it always has (R6).
            if intent == "edit":
                review_instructions = _review_edit_instructions(
                    verdicts, uncovered | requested
                )
                if review_instructions:
                    planned = updates.get("edit_instructions") or scoped(turn_id, {})
                    updates["edit_instructions"] = scoped(
                        turn_id,
                        dict(sorted({**planned["vals"], **review_instructions}.items())),
                    )

            # Could the pass judge ANYTHING?  Every position unreviewable means
            # the deck is now stale against a brief nothing checked it against,
            # and the tie-break that leaves unreviewable slides alone gives that
            # staleness no retry path.  So it must not read as a successful
            # re-review: it is recorded on error_state (single-writer, and this
            # node is its writer) and SAID in the notice, rather than reported as
            # "every slide still fits".
            # A blank is never judged (m2), so it is not a review that failed.
            judged_nothing = (
                bool(verdicts["committed"] - verdicts["blank"]) and not verdicts["reviewed"]
            )
            if judged_nothing:
                message = (
                    f"The deck's brief changed, but I could not check any of its "
                    f"{len(verdicts['committed'])} slide(s) against it — every "
                    f"re-review failed. The slides are unchanged, so the deck may "
                    f"no longer match its brief. Ask me again to re-check it."
                )
                logger.error(
                    "Deck-level spec change: every re-review failed for %d "
                    "committed slide(s); the deck is stale against its new brief "
                    "and nothing will be rebuilt to fix it",
                    len(verdicts["committed"]),
                    extra={"session_id": session_id},
                )
                updates["error_state"] = {
                    "node": "architect",
                    "code": "rereview_judged_nothing",
                    "message": message,
                    "positions": sorted(verdicts["unreviewable"]),
                }
            else:
                message = (
                    f"The deck's brief changed, so I re-checked all "
                    f"{len(verdicts['committed'])} slide(s) against it. "
                    + (
                        f"Rebuilding {slides_phrase(rebuild)}."
                        if rebuild
                        else "Every slide still fits, so I am rebuilding none."
                    )
                )
                logger.info(
                    "Deck-level spec change: re-reviewed %d slide(s), rebuilding "
                    "%s (unreviewable: %s, surfaced: %s)",
                    len(verdicts["committed"]),
                    rebuild,
                    sorted(verdicts["unreviewable"]),
                    verdicts["surfaced"],
                    extra={"session_id": session_id},
                )
            _emit(
                StreamEventType.ASSISTANT,
                content=message,
                metadata={
                    "node": "architect",
                    "spec_change": "deck_level",
                    "reviewed": sorted(verdicts["reviewed"]),
                    "rebuilding": rebuild,
                    "unreviewable": sorted(verdicts["unreviewable"]),
                    # Every finding the pass produced, objective or not. The
                    # subjective ones ARE the signal here, so dropping them left
                    # the pass with nothing to report.
                    "surfaced": verdicts["surfaced"],
                    "stale": judged_nothing,
                },
            )
            # The architect's SECOND utterance of the same turn, and it takes the
            # same pair of surfaces as its first for one reason: this is the only
            # place a user is told what the re-review decided.  Persisting the
            # reply above while leaving this one emit-only would make the
            # architect audible on a plain build turn and mute on a deck-level
            # one — the same defect, moved rather than fixed.
            _say(state, message)

    # A restyle — a design-contract change, or an edit that sets a deck style —
    # rebuilds every slide it touches from the plan (spec §3 non-goal: deck-wide
    # style switches "keep rebuilding every slide from scratch"): a stored slide
    # was written against the old style, so none is edited from it (C12).  After
    # the deck-level step, so this also clears that step's instructions (S4).
    if spec_change == "design_contract" or (
        out.deck_changes is not None and out.deck_changes.deck_style is not None
    ):
        updates["edit_instructions"] = scoped(turn_id, {})

    external_scripts = [SlideDeck.CHART_JS_URL]
    head_meta = json.dumps(_DEFAULT_HEAD_META)
    # The committed deck style, sanitised once more under the FINAL brand's
    # design-system flag (final review SF1).  The answer's style was sanitised
    # before it was planned, but the R8/R23 carry commits the persisted style as
    # it is, and that was sanitised under the flag of the turn that wrote it: a
    # design system reactivated on the same contract ids (or a style source that
    # swallowed an error and said "none") would let its :root palette replace
    # the template's in the post-commit merge.  On a brand miss the flag is forced
    # on (R32): the stored token :root stays in deck.css and must not be replaced.
    # A clean style is a fixed point (C24), so this is the same object on every
    # other turn.
    spec = _resanitise_committed_deck_style(spec, brand, session_id)
    # Its CSS follows the template block in both places it is written — the css
    # column below and emitted_style_blocks — so the post-commit merge keeps that
    # order and the deck style layers over the template, never under it.
    style_css = spec.deck_style.css if spec.deck_style is not None else ""

    updates.update(
        {
            "deck_spec": spec,
            "title": spec.title,
            "token_css": brand["token_css"],
            "deterministic_css": brand["deterministic_css"],
            "template_layout_html": brand["template_layout_html"],
            "resolved_style": brand["resolved_style"],
            "design_system_active": brand["design_system_active"],
            "external_scripts": external_scripts,
            "head_meta": head_meta,
            # The template block on a pinned deck, then the deck style's CSS,
            # each only when non-empty, and CSS TEXT rather than <style>-wrapped
            # markup: a wrapped block is dropped SILENTLY by the aggregator
            # (§17).  The post-commit aggregate re-merges both, in this order.
            "emitted_style_blocks": scoped(
                turn_id, [block for block in (brand["style_block"], style_css) if block]
            ),
        }
    )

    # ---- the pre-fan-out deck-level write (§H1) -------------------------
    # Five columns: title, external_scripts, head_meta, deck_spec and css.
    # external_scripts and head_meta are resolved DETERMINISTICALLY — the
    # Chart.js CDN default and the deck's <meta> set are known before any
    # builder runs, and ArchitectOutput declares neither field. The brand bytes
    # in css come from resolve_template_bytes, never from model output; the one
    # model-written part is the committed deck style, sanitised, after them.
    #
    # css is passed only when it is non-empty. Every column parameter defaults
    # to _UNSET ("leave the stored value alone") and an explicit value
    # overwrites, so passing "" on an unpinned deck would ERASE an existing
    # deck's stylesheet, and the post-commit aggregate_deck_css would then
    # preserve the erasure. Omitting it is the writer's own documented way to
    # say "this turn resolved no deterministic CSS". A committed deck style
    # makes css non-empty and replaces the stored column whole, never merged
    # into it, so a restyle leaves none of the old style's rules behind.
    # Except (final review MF1) when the brand was expected and resolved empty:
    # the contract names a design system and a template, and
    # resolve_template_bytes failed closed.  The style alone would then erase the
    # stored token and template CSS, with no backstop after it (token_css is ""
    # too), so css is omitted exactly as on an unstyled deck, and the post-commit
    # merge applies the style from emitted_style_blocks over the stored column.
    # A deck with no template to resolve (unpinned, a slide style, a design
    # system without one) still has the style replace the column.
    # spec.to_json() runs inside the try: whatever the sanitiser let through, a
    # spec that cannot serialise fails this write, never the turn.
    # A describe-only turn (ws4d's arc-review sweeper) is not a change the client
    # should see. It re-describes the narrative and changes no slide, but
    # deck.version is what the WYSIWYG client sends back as expected_version, and
    # a bump turns the human's very next save into a 409 — on exactly the deck
    # whose editor is mid-session, because the sweeper runs BECAUSE they are
    # editing. deck.updated_at, which the client renders as modified_at, is
    # suppressed by the same flag: leaving it bumped beside an unchanged version
    # token would show "modified just now" against a deck whose lock says nothing
    # changed, and that half-state is worse than either choice made consistently.
    # (``describe_only`` is read once, above the edit guards.)

    deck_write: Dict[str, Any] = {
        "title": spec.title,
        "external_scripts": external_scripts,
        "head_meta": head_meta,
        "modified_by": initiated_by,
        "user_visible": not describe_only,
    }
    css = _concat_css(brand["deterministic_css"], style_css)
    if _brand_css_missing(brand) and style_css:
        logger.warning(
            "brand_css_missing: contract %s resolved no template CSS; deck.css is "
            "left as stored and the post-commit merge applies the deck style",
            _contract_ids(spec.design_contract),
            extra={"session_id": session_id},
        )
    elif css:
        deck_write["css"] = css
    try:
        deck_write["deck_spec"] = spec.to_json()
        write_deck_level_columns(
            session_id,
            mutation=_deck_mutation_context(
                session_id,
                state.get("graph_release_id"),
                operation="write_deck_level",
                object_type="deck",
            ),
            **deck_write,
        )
    except TurnFencedError:
        raise
    except Exception as exc:
        logger.exception("Pre-fan-out deck-level write failed")
        updates["error_state"] = {
            "node": "architect",
            "code": "deck_level_write_failed",
            "message": type(exc).__name__,
        }

    return updates


# ---------------------------------------------------------------------------
# data_analyst_node
# ---------------------------------------------------------------------------


#: The analyst runs at most this many times in one turn.  A further request is
#: answered by code, without calling the model: each Genie One question takes
#: minutes, and an architect that keeps asking would spend the job's budget.
MAX_ANALYST_ROUNDS_PER_TURN: Final = 2

_ANALYST_ROUNDS_COMPLETE: Final = (
    "Data gathering for this turn is complete. Plan the deck with the data already gathered."
)

#: Said to the user when Genie One refuses them for want of a grant (no EXECUTE
#: on the service).  A missing OAuth scope gets ``consent_message`` instead.
_GENIE_ONE_GRANT_MESSAGE: Final = (
    "Genie One refused the request. You may need EXECUTE permission on "
    "system.ai.genie_one_mcp; ask a workspace admin to grant it."
)

#: The ``tool_name`` a Genie One progress line carries, on SSE and on its row.
_GENIE_ONE_PROGRESS_TOOL: Final = "genie_one"

#: The ``tool_name`` a Genie Agent progress line carries: TOP-LEVEL on its SSE
#: event and in its row's metadata, with ``tool_input`` ``{"agent", "question"}``.
_GENIE_AGENT_PROGRESS_TOOL: Final = "genie"

#: The ``notified`` key of a Genie Agent's refusal notice is this prefix and the
#: space id, so it can never collide with the consent marker, a Gateway service
#: name or an ``mcp:`` connection key (R8, R9).
_GENIE_AGENT_NOTIFIED_PREFIX: Final = "genie_agent:"


def _genie_agent_refused(space_name: str) -> str:
    """Said to the user, once per space, when a Genie Agent refuses them access."""
    return (
        f"{space_name} refused the request. You may need access to that Genie Agent; "
        "ask its owner to share it with you."
    )


def _genie_agent_not_found(space_name: str) -> str:
    """Said instead, under the same key, when the Genie Agent could not be found."""
    return (
        f"{space_name} could not be found. It may have been deleted, or not shared with "
        "you; ask its owner, or remove it from this deck."
    )


@dataclass(frozen=True)
class _GenieOneRun:
    """One analyst run's Genie One toolset, and what the node needs after it.

    ``token`` is the signed-in user's (the consent message names the OAuth
    client it was issued to), kept out of ``repr`` so no log line or traceback
    prints it; ``stored_conversation_id`` is the actor row's value before the
    run, so an unchanged id is not written again.
    """

    toolset: AgentToolset
    tool: GenieOneAgentTool
    token: str = field(repr=False)
    stored_conversation_id: Optional[str]


def _genie_one_run(
    state: dict,
    config: Optional[AgentConfig] = None,
    *,
    extra_tools: Sequence[AgentTool] = (),
    notices: Optional[_GatewayNotices] = None,
) -> Optional[_GenieOneRun]:
    """The Genie One toolset for this run, or ``None`` to run exactly as before.

    Tools come from the ACTOR's own row (a contributor's row starts with no
    tools; the deck owner's Genie One is theirs), read here unless the node
    passes the *config* it already read.  Any failure to read it counts as no
    config.  With a Genie One entry, the user's identity is captured HERE,
    in the node thread, where the request's ContextVars are set: no user client
    (production fails closed) means no toolset, never the service principal's.

    *extra_tools* are the analyst's Genie Agent tools and its AI Gateway / UC
    MCP tools, bound beside Genie One (``build_analyst_toolset``); *notices* is
    that run's record of what the user has been told (the Gateway pass's, or the
    Genie Agents' local one), so the consent message is said at most once.

    **Scope pre-flight.**  When the user's token says which scopes it carries
    and ``ai-gateway`` (or ``all-apis``) is not among them, every Genie One call
    would be refused: the user is told the consent message once, here, and the
    analyst runs without tools.  A token whose scopes cannot be read is not
    refused; the gateway's answer decides.
    """
    if config is None:
        config = _actor_agent_config(state, consequence="the analyst runs without tools")
        if config is None:
            return None
    if not any(isinstance(tool, GenieOneTool) for tool in config.tools):
        return None
    try:
        client_config = get_user_client().config
        host, token = client_config.host, client_config.token
    except Exception:
        logger.warning(
            "Genie One is configured but no user client is bound; the analyst runs "
            "without tools",
            exc_info=True,
        )
        return None
    if not host or not token:
        logger.warning(
            "Genie One is configured but the user client has no host or token; the "
            "analyst runs without tools"
        )
        return None
    scopes = oauth_scopes_from_token(token)
    if scopes is not None and not scopes_grant(scopes, GENIE_ONE_SCOPE):
        logger.warning(
            "Genie One is configured but the user's token lacks the %s scope; the "
            "analyst runs without tools",
            GENIE_ONE_SCOPE,
            extra={"session_id": state.get("session_id")},
        )
        if notices is None:
            _say_consent(state, token)
        else:
            notices.consent()
        return None

    def on_question(question: str) -> None:
        # Said BEFORE the question is asked: an answer takes minutes.  Both
        # surfaces (C7): the event for SSE, the row for the polling transport.
        line = f"Asking Genie One: {question}"
        _emit(
            StreamEventType.TOOL_CALL,
            content=line,
            metadata={"node": "data_analyst", "tool_name": _GENIE_ONE_PROGRESS_TOOL},
        )
        _say(
            state,
            line,
            message_type="tool_call",
            metadata={
                "tool_name": _GENIE_ONE_PROGRESS_TOOL,
                "tool_input": {"question": question},
            },
        )

    built = build_analyst_toolset(
        config,
        host=host,
        token=token,
        on_question=on_question,
        session_id=state.get("session_id"),
        extra_tools=extra_tools,
    )
    if built is None:
        return None
    toolset, tool = built
    return _GenieOneRun(toolset, tool, token, tool.conversation_id)


@dataclass(frozen=True)
class _GenieAgentRun:
    """One analyst attempt's Genie Agent tools, carried beside :class:`_GenieOneRun`.

    ``host`` and ``token`` are the signed-in user's, captured in the node thread
    (``get_user_client()`` there) and fixed on every client; ``token`` is kept
    out of ``repr`` so no log line or traceback prints it.  ``notices`` is the
    run's record of what the user has been told: the Gateway pass's, or a local
    one without a pass (R8).  ``tools`` holds one tool per ``genie`` entry of
    ``config``, in config order, or none when the token's known scopes lack
    ``dashboards.genie``.  Each tool's ``stored_conversation_id`` is the actor
    row's, so an unchanged id is not written again.
    """

    config: AgentConfig
    host: str
    token: str = field(repr=False)
    notices: _GatewayNotices
    tools: Tuple[GenieAgentTool, ...]

    def fresh(self, state: dict) -> "_GenieAgentRun":
        """The same run with NEW tools (no answers, no questions asked), for a retry."""
        if not self.tools:
            return self
        return dataclass_replace(self, tools=_build_genie_agent_tools(state, self))


def _genie_agent_run(
    state: dict, config: Optional[AgentConfig], *, notices: Optional[_GatewayNotices]
) -> Optional[_GenieAgentRun]:
    """The actor's Genie Agents for this run, or ``None``: no ``genie`` entry, or
    no signed-in user (a Genie Agent runs only as the user, never the service
    principal).

    *notices* is the Gateway pass's, when the run has one; without it the run
    gets its own.  **Scope pre-flight.**  When the token says which scopes it
    carries and ``dashboards.genie`` (or ``all-apis``) is not among them, every
    Genie Agent call would be refused: the consent message is said once, here,
    and the run carries no Genie Agent tools.
    """
    if config is None or not any(isinstance(tool, GenieTool) for tool in config.tools):
        return None
    try:
        client_config = get_user_client().config
        host, token = client_config.host, client_config.token
    except Exception:
        logger.warning(
            "Genie Agents are configured but no user client is bound; the analyst "
            "runs without them",
            exc_info=True,
            extra={"session_id": state.get("session_id")},
        )
        return None
    if not host or not token:
        logger.warning(
            "Genie Agents are configured but the user client has no host or token; "
            "the analyst runs without them",
            extra={"session_id": state.get("session_id")},
        )
        return None
    run = _GenieAgentRun(
        config, host, token, notices if notices is not None else _GatewayNotices(state, token), ()
    )
    scopes = oauth_scopes_from_token(token)
    if scopes is not None and not scopes_grant(scopes, GENIE_AGENT_SCOPE):
        logger.warning(
            "Genie Agents are configured but the user's token lacks the %s scope; the "
            "analyst runs without them",
            GENIE_AGENT_SCOPE,
            extra={"session_id": state.get("session_id")},
        )
        run.notices.consent()
        return run
    return dataclass_replace(run, tools=_build_genie_agent_tools(state, run))


def _build_genie_agent_tools(state: dict, run: _GenieAgentRun) -> Tuple[GenieAgentTool, ...]:
    """NEW Genie Agent tools for *run*'s user, each saying its progress line.
    A failure to build them is logged and counts as none: it never fails the turn."""

    def on_question(space_name: str, question: str) -> None:
        # Said BEFORE the question is asked, on both surfaces: the event, whose
        # TOP-LEVEL tool_name / tool_input the frontend reads, and the row, for
        # the polling transport.
        line = f"Asking {space_name}: {question}"
        tool_input = {"agent": space_name, "question": question}
        _emit(
            StreamEventType.TOOL_CALL,
            content=line,
            metadata={"node": "data_analyst"},
            tool_name=_GENIE_AGENT_PROGRESS_TOOL,
            tool_input=dict(tool_input),
        )
        _say(
            state,
            line,
            message_type="tool_call",
            metadata={"tool_name": _GENIE_AGENT_PROGRESS_TOOL, "tool_input": tool_input},
        )

    try:
        return build_genie_agent_tools(
            run.config,
            host=run.host,
            token=run.token,
            on_question=on_question,
            session_id=state.get("session_id"),
        )
    except Exception:
        logger.warning(
            "Building the Genie Agent tools failed; the analyst runs without them",
            exc_info=True,
            extra={"session_id": state.get("session_id")},
        )
        return ()


def _genie_agents_toolset(
    state: dict,
    tools: Sequence[AgentTool],
    gateway: Optional[_GatewayPass],
) -> Optional[AgentToolset]:
    """The toolset of a run whose Genie One does not run: *tools* (its Genie
    Agents, and any Gateway tools beside them), or ``None`` with nothing left.

    With a Gateway pass it holds the pass's budget left; without one, the
    analyst's (:data:`ANALYST_GATEWAY_MAX_CALLS` /
    :data:`ANALYST_GATEWAY_BUDGET_SECONDS`), clipped to the turn deadline (R4).
    No call or no second left binds nothing, as ``_GatewayPass.toolset`` does.
    """
    if gateway is not None:
        calls_left, seconds_left = gateway._budget_left()
    else:
        calls_left, seconds_left = turn_budget(
            used_calls=0,
            used_seconds=0.0,
            max_calls=ANALYST_GATEWAY_MAX_CALLS,
            budget_seconds=ANALYST_GATEWAY_BUDGET_SECONDS,
            turn_started_at=_turn_started_at(state),
            now=time.time(),
        )
    if not tools or calls_left <= 0 or seconds_left <= 0:
        return None
    return AgentToolset(tools=tuple(tools), max_calls=calls_left, budget_seconds=seconds_left)


def _merge_answer_figures(
    answers: Sequence[GenieOneAnswer],
    *,
    earlier: Sequence[ResolvedFigure] = (),
    earlier_answers: int = 0,
) -> List[ResolvedFigure]:
    """This run's NEW figures, in order, with repeats across the turn resolved.

    *answers* are every Genie answer of the run: Genie One's first, then each
    Genie Agent tool's, in tool order; each figure carries its answer's source.
    Seeded with *earlier*, the figures an earlier analyst round of this turn
    already wrote, and numbered turn-wide: this run's answers are questions
    ``earlier_answers + 1`` onwards.  An exact (key, value) repeat of an earlier
    figure is dropped; a key that reappears with a DIFFERENT value is kept, in
    place, as ``"<key> (question m)"``, m that 1-based turn-wide answer index.
    Keys within one answer are already unique (``figures_from_answer``).
    """
    merged: List[ResolvedFigure] = []
    values: Dict[str, str] = {figure.key: figure.value for figure in earlier}
    for index, answer in enumerate(answers, start=earlier_answers + 1):
        for figure in figures_from_answer(answer):
            key = figure.key
            if key in values and values[key] != figure.value:
                key = f"{key} (question {index})"
            if key in values:
                continue
            values[key] = figure.value
            merged.append(
                figure if key == figure.key else figure.model_copy(update={"key": key})
            )
    return merged


def _turn_answer_count(state: dict) -> int:
    """How many Genie answers (Genie One's and the Genie Agents') this turn's
    earlier analyst rounds received."""
    count = 0
    for marker in scoped_vals(state, "analyst_rounds"):
        if isinstance(marker, dict) and isinstance(marker.get("answers"), int):
            count += marker["answers"]
    return count


def _genie_one_block(
    figures: Sequence[ResolvedFigure], answers: Sequence[GenieOneAnswer]
) -> str:
    """The figure keys the architect must cite, then each distinct deep link ("" if none).

    The header names every distinct figure source, in figure order ("Figures
    from Genie One, Genie Agent · Sales (...)"); with Genie One alone it is
    exactly what it was before Genie Agents.
    """
    lines: List[str] = []
    if figures:
        sources = list(dict.fromkeys(figure.source for figure in figures))
        lines.append(f"Figures from {', '.join(sources)} (use these keys in data_references):")
        lines.extend(f"- {figure.key}: {figure.value}" for figure in figures)
    links: List[str] = []
    for answer in answers:
        if answer.deep_link and answer.deep_link not in links:
            links.append(answer.deep_link)
    lines.extend(f"Explore in Databricks: {link}" for link in links)
    return "\n".join(lines)


def _genie_block_source(
    figures: Sequence[ResolvedFigure], answers: Sequence[GenieOneAnswer]
) -> str:
    """The spotlight source of the figure block: ``"genie_one"`` when it is Genie
    One's alone (exactly as before Genie Agents), else ``"genie"``."""
    sources = {figure.source for figure in figures} | {answer.source for answer in answers}
    return "genie_one" if sources <= {GENIE_ONE_SOURCE} else "genie"


def _persist_genie_one_conversation(state: dict, run: _GenieOneRun) -> None:
    """Store a new Genie One conversation id on the ACTOR's row.  Never raises."""
    conversation_id = run.tool.conversation_id
    if not conversation_id or conversation_id == run.stored_conversation_id:
        return
    try:
        get_session_manager().set_genie_one_conversation_id(
            state["actor_session_id"], conversation_id
        )
    except Exception:
        logger.warning(
            "Could not store the Genie One conversation id; the next turn starts a "
            "new conversation",
            exc_info=True,
        )


def _persist_genie_agent_conversations(state: dict, tools: Sequence[GenieAgentTool]) -> None:
    """Store each Genie Agent's new conversation id on the ACTOR's row, in that
    space's entry only.  An unchanged id is not written again.  Never raises,
    except ``TurnFencedError``: a stopped turn's first refused write ends the
    node, so no other space's write is tried and none is logged as failed."""
    for tool in tools:
        conversation_id = tool.conversation_id
        if not conversation_id or conversation_id == tool.stored_conversation_id:
            continue
        try:
            get_session_manager().set_genie_agent_conversation_id(
                state["actor_session_id"], tool.space_id, conversation_id
            )
        except TurnFencedError:
            raise
        except Exception:
            logger.warning(
                "Could not store a Genie Agent conversation id; the next turn starts "
                "a new conversation",
                exc_info=True,
                extra={"session_id": state.get("session_id"), "space_id": tool.space_id},
            )


def _say_consent(state: dict, token: str) -> None:
    """Tell the user how to give this app the permission their sign-in lacks."""
    _say(
        state,
        consent_message(oauth_client_id=oauth_client_id_from_token(token)),
        message_type="info",
    )


def _say_genie_one_access(
    state: dict, run: _GenieOneRun, notices: Optional[_GatewayNotices] = None
) -> None:
    """Tell the user, once per kind, what a Genie One refusal needs them to do.

    Only Genie One's own refusals count: a Genie Agent or an AI Gateway / UC MCP
    tool sharing the toolset is told through its own notice (T6.5).  With
    *notices* (the run has a Gateway pass, or Genie Agents) the consent message
    is said at most once across them all.
    """
    kinds = {
        error.kind for error in run.toolset.access_errors if error.tool_name == GENIE_TOOL_NAME
    }
    if "missing_scope" in kinds:
        if notices is None:
            _say_consent(state, run.token)
        else:
            notices.consent()
    if "access_denied" in kinds:
        _say(state, _GENIE_ONE_GRANT_MESSAGE, message_type="info")


def _say_genie_agent_access(
    toolset: Optional[AgentToolset], run: Optional[_GenieAgentRun]
) -> None:
    """Tell the user what each Genie Agent's refusal needs them to do.

    Only the Genie Agents' own refusals count.  A missing scope says the consent
    message; a refused space says its notice under ``genie_agent:<space_id>``, and
    a space that could not be found (``GenieAgentNotFoundError``) says the
    not-found notice under that key instead.  Each is said once, through the run's
    notices: per turn with a Gateway pass, per run without one (R8).
    """
    if toolset is None or run is None:
        return
    for tool in run.tools:
        errors = [error for error in toolset.access_errors if error.tool_name == tool.name]
        kinds = {error.kind for error in errors}
        if "missing_scope" in kinds:
            run.notices.consent()
        if "access_denied" in kinds:
            missing = any(isinstance(error, GenieAgentNotFoundError) for error in errors)
            run.notices.say_once(
                f"{_GENIE_AGENT_NOTIFIED_PREFIX}{tool.space_id}",
                (_genie_agent_not_found if missing else _genie_agent_refused)(tool.space_name),
            )


def data_analyst_node(state: dict) -> Dict[str, Any]:
    """Fetch what the architect asked for and answer through ``architect_message``.

    ``GraphState`` declares no channel for the analyst's ANSWER and the runtime
    silently drops undeclared keys, so both the request and the answer travel on
    ``architect_message`` (§11, Ruling C-7); the edge back to the architect is
    static.  That key is written by two nodes and still needs no reducer,
    because the architect and the analyst never run in the same superstep.

    Returns exactly one of three outcome shapes, all as prose on that key:
    ``success`` -> the synthesis, ``missing_data`` -> the gap, ``no_tool`` ->
    the reason plus the tools tried.  Reads only ``AnalystOutput``'s declared
    fields: ``outcome``, ``synthesis``, ``sources``, ``gap``, ``tried_tools``,
    ``reason``.

    **Genie One (agent mode).**  When the ACTOR's agent config has a Genie One
    entry and a user is signed in, the run carries a toolset
    (:func:`_genie_one_run`): the model may ask Genie One up to three questions,
    as that user, each announced by a progress line.  The figures are then built
    by CODE from Genie One's result rows (``figures_from_answer``), never from the
    model's prose, and written on the turn-scoped ``analyst_figures``, which
    ``architect_node`` writes verbatim into ``resolved_data.figures``.  A second
    round in the same turn is seeded with the first round's figures and numbers
    its answers turn-wide (:func:`_merge_answer_figures`).  Every Genie figure of
    the turn and this run's deep links are listed after the analyst's prose: in
    ONE ``spotlight("genie_one", ...)`` wrapper on ``architect_message`` (they are
    Genie One's output; ``"genie"`` once a Genie Agent's are in it), as plain
    text for the user.  A new conversation id is
    stored on the actor's row, and a refusal tells the user the consent or the
    grant they need.  Without a Genie One entry ``resolved_data.figures`` is
    whatever the architect wrote, as before: ``AnalystOutput`` still declares no
    figure field.

    **Genie Agents (agent mode).**  The actor's ``genie`` entries (curated Genie
    spaces) are tools too, when a user is signed in and the token's known scopes
    do not lack ``dashboards.genie`` (then the consent message is said once and
    none is bound).  They ride beside Genie One in its toolset, or, when Genie
    One does not run (no entry, or it cannot: :func:`_genie_one_run` is
    ``None``), in their own: the Gateway pass's budget left, or without a pass
    :data:`ANALYST_GATEWAY_MAX_CALLS` / :data:`ANALYST_GATEWAY_BUDGET_SECONDS`
    clipped to the turn deadline (R4).  Each asks at most three questions, each
    announced by an ``"Asking <space>: <question>"`` progress line.  Their
    figures are code-built like Genie One's, with the source ``"Genie Agent ·
    <space>"`` (R1): the answers are Genie One's, then each Genie Agent's in
    tool order, and the block's header names every figure source.  Each new
    conversation id is stored on the actor's row, in that space's entry only.
    A refused space says its notice once, and a missing scope says the consent
    message once: per turn with a Gateway pass, per run without one (R8).

    **AI Gateway MCP tools and UC MCP connections (agent mode).**  When the
    actor's config also has a ``gateway_mcp`` or ``mcp`` entry and a user is
    signed in, the analyst's Gateway and connection tools ride beside Genie One
    and the Genie Agents in one toolset (:data:`ANALYST_GATEWAY_MAX_CALLS` calls
    / :data:`ANALYST_GATEWAY_BUDGET_SECONDS` s, each Genie tool still asking at
    most three questions), or, without them, alone (clipped to the turn
    deadline).  Figures are still built from Genie rows only.  A Gateway
    refusal is never said as a Genie one, the consent message is said at most
    once per turn, and ``gateway_usage`` / ``gateway_images`` are written.  A
    call that carried Gateway tools and raised is made once more without them,
    keeping Genie One and the Genie Agents, both built afresh.

    **At most** :data:`MAX_ANALYST_ROUNDS_PER_TURN` **runs per turn**
    (``analyst_rounds``, one marker per run): a further request is answered by
    code, and the model is not called.
    """
    report_phase(TurnPhase.GATHERING_DATA)
    turn_id = state["turn_id"]

    if len(scoped_vals(state, "analyst_rounds")) >= MAX_ANALYST_ROUNDS_PER_TURN:
        logger.info(
            "data_analyst: %d rounds already ran this turn; answering without the model",
            MAX_ANALYST_ROUNDS_PER_TURN,
            extra={"session_id": state.get("session_id")},
        )
        return {
            "architect_message": _ANALYST_ROUNDS_COMPLETE,
            "analyst_figures": scoped(turn_id, []),
            "analyst_rounds": scoped(turn_id, [{"answers": 0}]),
            "analyst_synthesis": scoped(turn_id, []),
        }

    request = state.get("architect_message") or ""

    # Content only (#258): the analyst's model is handed no session identifier.
    # A Genie One tool runs with the user's token captured below, never one read
    # from the payload; the session is still read off ``state`` by ``_say``.
    payload = {
        "data_request": request,
        "deck_purpose": (
            state["deck_spec"].purpose if state.get("deck_spec") else None
        ),
    }
    config = _actor_agent_config(state, consequence="the analyst runs without tools")
    # AI Gateway MCP tools and UC MCP connections: ``None`` without a
    # ``gateway_mcp`` or ``mcp`` entry (or a signed-in user), and the run is then
    # exactly Genie's, or today's.  Listed before Genie One's toolset is built,
    # so they ride beside it; past the turn deadline nothing is listed.
    gateway = _gateway_pass(state, config, agent="data_analyst")
    # Genie Agents: ``None`` without a ``genie`` entry (or a signed-in user).
    # Without a Gateway pass they bring their own notices, which Genie One
    # shares, so the consent message is said once (R8).
    agents = _genie_agent_run(
        state, config, notices=gateway.notices if gateway is not None else None
    )
    notices = (
        gateway.notices if gateway is not None else agents.notices if agents is not None else None
    )
    agent_tools: Tuple[GenieAgentTool, ...] = agents.tools if agents is not None else ()
    gateway_tools = gateway.tools() if gateway is not None else ()
    # Branch on the RESULT, not on the config: ``None`` also when Genie One is
    # configured but cannot run (no user client, or the token lacks its scope).
    genie = (
        _genie_one_run(
            state, config, extra_tools=(*agent_tools, *gateway_tools), notices=notices
        )
        if config is not None
        else None
    )
    toolset: Optional[AgentToolset] = None
    if genie is not None:
        toolset = genie.toolset
    elif agent_tools:
        # The Genie Agents (and any Gateway tools): the pass's budget left, or
        # the analyst's own clipped to the turn deadline.
        toolset = _genie_agents_toolset(state, (*agent_tools, *gateway_tools), gateway)
    elif gateway is not None:
        # The Gateway tools alone: their own budget, clipped to the turn deadline.
        toolset = gateway.toolset()
    # At most twice round: a call that carried Gateway tools and raised is made
    # once more, through this same call site, without them: Genie One and the
    # Genie Agents, built afresh (a failed attempt's answers and question
    # counts are discarded), or no tools.  Any other failure propagates.
    for fallback in (False, True):
        try:
            out = get_agent_runtime().run(
                "data_analyst",
                state["graph_release_id"],
                payload,
                _assembly_context(
                    state.get("design_system_active"),
                    state.get("root_session_id"),
                    state.get("actor_session_id"),
                    toolset=toolset,
                ),
            ).output
        except TurnFencedError:
            # A tool's write was refused: the turn was stopped.  Never retried
            # with other tools (another model call); it ends the node.
            raise
        except Exception as exc:
            if gateway is not None:
                # First, so a refusal the run recorded (a sign-in, say) is the
                # notice said for its connection, not the "unavailable" one.
                gateway.spent(toolset)
            if fallback or gateway is None or not gateway.without_tools(exc, toolset):
                raise
            if agents is not None:
                agents = agents.fresh(state)
                agent_tools = agents.tools
            genie = (
                _genie_one_run(state, config, extra_tools=agent_tools, notices=gateway.notices)
                if genie is not None
                else None
            )
            if genie is not None:
                toolset = genie.toolset
            elif agent_tools:
                toolset = _genie_agents_toolset(state, agent_tools, gateway)
            else:
                toolset = None
            continue
        break
    if gateway is not None:
        gateway.spent(toolset)

    if out.outcome == "success":
        message = out.synthesis or ""
        if out.sources:
            message = "\n".join([message, "Sources: " + ", ".join(out.sources)])
    elif out.outcome == "missing_data":
        message = (
            "The requested data could not be found: "
            + (out.gap or "no matching metrics were returned.")
        )
    else:  # no_tool
        tried = ", ".join(out.tried_tools) if out.tried_tools else "none"
        message = (
            "No tool is available for this kind of data request "
            f"({out.reason or 'no reason given'}). Tools tried: {tried}."
        )

    # The user is shown the figure block as text; the architect gets it
    # spotlighted (its column names and cells are Genie's output).  The
    # analyst's own prose can quote Genie, so in the architect's copy its
    # delimiters are escaped: nothing outside the wrapper can open or close one.
    architect_message = neutralize_delimiters(message)
    figures: List[ResolvedFigure] = []
    # Every Genie answer of the run: Genie One's first, then each Genie Agent
    # tool's, in tool order.
    answers: List[GenieOneAnswer] = [
        *(genie.tool.answers if genie is not None else ()),
        *(answer for tool in agent_tools for answer in tool.answers),
    ]
    if genie is not None or agent_tools:
        earlier = _turn_analyst_figures(state)
        figures = _merge_answer_figures(
            answers, earlier=earlier, earlier_answers=_turn_answer_count(state)
        )
        # Every Genie figure of the turn is listed, so the architect can cite an
        # earlier round's keys too; only this run's new ones are written below.
        listed = earlier + figures
        block = _genie_one_block(listed, answers)
        if block:
            message = f"{message}\n{block}"
            architect_message = "\n".join(
                [
                    architect_message,
                    spotlight(
                        _genie_block_source(listed, answers),
                        block,
                        session_id=state.get("actor_session_id"),
                    ),
                ]
            )
        if genie is not None:
            _persist_genie_one_conversation(state, genie)
        _persist_genie_agent_conversations(state, agent_tools)

    _emit(
        StreamEventType.ASSISTANT,
        content=message,
        metadata={"node": "data_analyst", "outcome": out.outcome},
        agent="data_analyst",
    )
    # Persisted as ``info``, NOT ``llm_response``, and the difference is not
    # cosmetic.  This is user-facing prose from a node that speaks to the user, so
    # it needs a durable row or the polling transport shows the user nothing where
    # the SSE transport showed them the analyst's answer.  But it must NOT replay:
    # ``_conversation`` has only ``user`` and ``assistant`` roles, so an
    # ``llm_response`` here would come back to the architect next turn as the
    # ARCHITECT's own words — and it would arrive twice on THIS turn, because the
    # analyst also hands the same text to the architect on ``architect_message``
    # (Ruling C-7; ``analyst_synthesis`` keeps a per-turn copy of the same text
    # for html-it decks), which is the field the architect answers from.  ``info`` is the shipped type for exactly this:
    # durable and visible, deliberately outside ``_AI_TYPES``.
    _say(state, message, message_type="info", metadata={"agent": "data_analyst"})
    if genie is not None:
        _say_genie_one_access(state, genie, notices)
    _say_genie_agent_access(toolset, agents)
    if gateway is not None:
        gateway.say_failures()

    updates: Dict[str, Any] = {
        "architect_message": architect_message,
        "analyst_figures": scoped(turn_id, [figure.model_dump() for figure in figures]),
        # The answer count numbers a later round's questions turn-wide.
        "analyst_rounds": scoped(turn_id, [{"answers": len(answers)}]),
        "analyst_synthesis": scoped(turn_id, [architect_message]),
    }
    if gateway is not None:
        # Figures stay code-built from Genie rows alone; the Gateway tools' saved
        # images and what the run said are the turn's, for its later passes.
        updates["gateway_usage"] = scoped(turn_id, [gateway.usage()])
        updates["gateway_images"] = scoped(turn_id, gateway.saved_tokens())
    return updates


# ---------------------------------------------------------------------------
# foreman_node
# ---------------------------------------------------------------------------


def _with_wake_appended(state: dict, turn_id: str, batch: List[int]) -> dict:
    """A COPY of *state* carrying *batch* as an extra ``foreman_wakes`` entry.

    ``stalled_positions``' limb 1 excludes the most recent wake's batch, so the
    check has to run against the state the ROUTER will see — this entry's empty
    wake already appended.  Building a copy (never mutating ``state``, never
    ``wakes.append(...)``) is what keeps checkpointed state untouched.
    """
    wakes = list(scoped_vals(state, "foreman_wakes")) + [list(batch)]
    return {**state, "foreman_wakes": scoped(turn_id, wakes)}


def foreman_node(state: dict) -> Dict[str, Any]:
    """Decide what happens next, and record the decision for the router.

    **The decision order is ``dispatch -> stall -> all-committed -> END``**
    (Ruling C-2, with its leading ``fix`` limb removed: a slide's fix round now
    runs inside its own ``slide_pipeline_node``, so no fix is ever pending at a
    wake and nothing preempts dispatch).  Stall must come AFTER dispatch, not
    before as the plan had it.  The two orders are mutually unsatisfiable: after the superstep barrier, a position left
    uncommitted by a completed batch is **always in** the most recent
    ``foreman_wakes`` batch, so ``stalled_positions``' limb 1 — which excludes
    that batch — would exclude exactly the case it exists for, and the turn
    would end with a slide missing, no placeholder and nothing in chat.  The
    stall check therefore runs only once the batch has come back empty **and the
    empty wake has been recorded**, which is what makes limb 1 fire on the
    leftovers of the completed batch.

    **Consequence worth stating: a stalled position is placeheld one wake later
    than the plan implies** when unstarted work remains.  The foreman dispatches
    real work first and reconciles when the queue drains.  That costs one extra
    superstep and is strictly better than placeholding while builders are
    available.

    **``END`` is reachable only with nothing outstanding and nothing to
    reconcile.**  Reaching it with an uncommitted position is a bug, so that
    branch records ``error_state`` and surfaces a notice rather than returning
    quietly.  There is deliberately **no live-stall guard**: the barrier means
    this node runs only once a batch has completed, so a timeout evaluated here
    can never fire while a position is actually stalled, and claiming otherwise
    in a docstring would describe a guard the runtime cannot provide.

    Two writes, and how NOT to write them:

    * ``dispatched_at`` as ``scoped(turn_id, {p: now})`` — the wrapper, never
      ``state["dispatched_at"][p] = now``.  Only the positions **actually
      dispatched** are stamped: a wake whose decision is ``"placeholder"``
      or deck review stamps nothing, or the next wake reads positions that
      never started as dispatched-and-never-completed.
    * ``foreman_wakes`` as ``scoped(turn_id, [batch])`` — a wake on **every**
      entry, ``[]`` included.  ``wakes + [batch]`` returned bare arrives at
      ``turn_scoped_concat`` unwrapped, fails its ``isinstance`` check and is
      discarded or raises; ``wakes.append(batch)`` is worse still — in-place
      mutation of checkpointed state.
    """
    turn_id = state["turn_id"]

    # 0. ws4d D3 — release committed slides BEFORE the ladder, so every wake
    #    delivers what the previous superstep committed no matter which limb this
    #    wake then takes.  Inside the ladder it would sit on one branch and miss
    #    the others: the all-committed limb is the wake that carries the LAST
    #    slide of the deck.
    _release_slides(state)

    # 2/3. Compute the batch ONCE. The router reads it back out of the last
    #      wake and never recomputes it (Ruling C-1).
    batch = next_dispatch_batch(state)
    if batch:
        now = time.time()
        _emit(
            StreamEventType.ASSISTANT,
            content=f"Building {len(batch)} slide(s).",
            metadata={"node": "foreman", "batch": list(batch)},
        )
        # #319: the same moment as data — every covered position (the total
        # never shrinks across wakes) and this batch marked as building.  The
        # foreman's report is the ONLY one that puts a slide into building: it
        # precedes every Send, so the pipeline needs no start-of-build report.
        report_phase(
            TurnPhase.BUILDING,
            covered=outstanding_positions(state),
            dispatched=batch,
        )
        return {
            "foreman_wakes": scoped(turn_id, [list(batch)]),
            "dispatched_at": scoped(turn_id, {p: now for p in batch}),
        }

    updates: Dict[str, Any] = {"foreman_wakes": scoped(turn_id, [[]])}

    # 4. Reconcile against the state the router will see.
    if stalled_positions(_with_wake_appended(state, turn_id, []), time.time()):
        return updates

    # 5. Everything covered is landed or placeheld.
    if all_positions_committed(state):
        return updates

    # 6. END with work outstanding is a bug, not a quiet exit.
    #    outstanding_positions is C2's — it derives this turn's coverage from
    #    target_positions on an edit turn and from deck_spec on a build turn, so
    #    re-deriving it here would over-report on an edit.
    outstanding = outstanding_positions(state)
    message = (
        "Some slides could not be completed and could not be reconciled: "
        f"positions {outstanding}."
    )
    logger.error("Foreman reached END with uncommitted positions: %s", outstanding)
    # The technical `message` above stays for the log and `error_state`; the user
    # reads the plain-language notice instead (#321).  Guarded on `outstanding`:
    # the catalogue refuses an empty position list, and the foreman must never
    # crash the turn over the wording of its own failure notice.  `error_state` is
    # set either way.
    if outstanding:
        notice = unfinished_slides_notice(
            outstanding, request_id=get_chat_request_id()
        )
        _emit(
            StreamEventType.ERROR,
            error=notice.text,
            metadata={
                "node": "foreman",
                "positions": outstanding,
                "details": dict(notice.details),
            },
        )
        # Through `_surface_failure_notice` -> `_surface_notice`, the shipped
        # ungated writer, rather than a hand-rolled `add_message`: that is where
        # the request-id tag lives, and an untagged row never reaches
        # `GET /chat/poll`.  NOT through `_say` — this notice is a machine
        # advisory that must be durable on every turn, and `_say` suppresses a
        # describe-only one.
        _surface_failure_notice(state["session_id"], notice)
    updates["error_state"] = {
        "node": "foreman",
        "code": "end_with_outstanding_positions",
        "message": message,
        "positions": outstanding,
    }
    return updates


# ---------------------------------------------------------------------------
# builder_node
# ---------------------------------------------------------------------------


# The ONLY payload keys the builder's model is handed: the slide's content and
# styling inputs (#258, user decision — nothing session-, user-, turn- or
# release-specific reaches the model).  An allowlist, so a metadata key added to
# ``build_branch_payload`` later stays out of the prompt by default.  Excluded
# and still used by the node itself: ``session_id``, ``root_session_id``,
# ``actor_session_id`` (mutation actor, trace), ``initiated_by``, ``turn_id``
# (turn scoping), ``graph_release_id`` (release pin) and ``design_contract``
# (row IDs resolved from the session's agent config, unusable by the model) —
# all carried in the ``slides[position]`` record.  ``position`` stays:
# ``BuilderOutput.position`` echoes it.
#
# Ask Tellr's edit mode adds three keys, which builder_node sets itself, never
# copies from the branch payload: the stored slide (``current_html``,
# ``current_scripts``) and what to change in it (``edit_instruction``), all three
# or none, so a position with no slide to edit is handed exactly today's keys.
# What the user pointed at (``stage_elements``, ``stage_slide_id``) is branch
# metadata and not on this list: it reaches the model only as the marks in
# ``current_html`` (U7).
_BUILDER_EDIT_MODE_KEYS = frozenset({"current_html", "current_scripts", "edit_instruction"})
_BUILDER_MODEL_PAYLOAD_KEYS = frozenset(
    {
        "position",
        "slide_spec",
        "assumes",
        "hands_off",
        "resolved_data",
        "section_html",
        "section_css",
        "resolved_style",
        "design_system_active",
        "deck_style",
    }
) | _BUILDER_EDIT_MODE_KEYS

#: A ``<canvas`` element in a builder answer's HTML: the slide still draws a chart,
#: so it still needs the chart's scripts (final review I2).
_CANVAS_RE: Final = re.compile(r"<canvas\b", re.IGNORECASE)

#: The ``info`` row for a pointed edit whose pointers the stored slide no longer
#: matches (plan Global Constraints, "Exact copy"); ``{n}`` is the 1-based slide.
_STALE_POINTER_NOTICE: Final = (
    "I couldn't find what you pointed at on slide {n} because the slide had changed, "
    "so I treated your request as being about the whole slide."
)


def _pointed_current_html(payload: dict, row: dict) -> str:
    """The stored slide an edit hands the builder, with what the user pointed at marked.

    Ask Tellr (spec §6, U2): the branch payload carries the turn's
    ``stage_elements`` and the stage slide's id (``build_branch_payload``).  Only
    when the pointers are about THIS row (the stage's id is the row's
    ``slide_id``) does each pointed element get ``data-tellr-pointed=""``, the
    body re-serialised by ``mark_pointed_elements``.  Pointers about another
    slide, or none, leave the row's HTML exactly as stored.

    A pointer the stored slide no longer matches (its path is gone, or it names
    another tag) is stale, and one is enough: the builder edits the whole slide
    from the row's HTML byte for byte, still told what to change, and the user is
    told once, in an ``info`` row numbered by the slide's position.
    """
    html = row["html"]
    elements = payload.get("stage_elements")
    stage_slide_id = payload.get("stage_slide_id")
    if not elements or not stage_slide_id or stage_slide_id != row.get("slide_id"):
        return html
    marked = mark_pointed_elements(
        html, [StagePointer(path=element["path"], tag=element["tag"]) for element in elements]
    )
    if marked is None:
        _surface_notice(
            payload["session_id"],
            _STALE_POINTER_NOTICE.format(n=slide_number(payload["position"])),
        )
        return html
    return marked


def builder_node(payload: dict) -> Dict[str, Any]:
    """Author one slide's body HTML from its pre-copied payload.

    Reached by ``Send``, so this receives **only the payload** — no state key is
    visible.  ``BuilderOutput`` rejects any ``<style>`` element (deck-level CSS
    has a single writer), so the node emits body HTML only.

    The emitted HTML goes through ``gate_emitted_html`` (AISEC-248) before it
    reaches state: spec §8.1 gates reviewer INPUT as well as fixer output, and
    the gate's ``regenerate`` argument is a zero-arg callable, so the corrective
    instruction travels in the payload the closure captures.

    The whole payload is carried forward in ``slides[position]`` so
    ``slide_pipeline_node`` can build the reviewer's input from it
    (:func:`build_review_payload`) — the reviewer sees nothing else.

    On any exception the position is **placeheld**, never landed:
    ``commit_placeholder`` writes a terminal marker so the reorder buffer and
    the all-committed trigger can proceed, and ``placeheld_positions`` (not
    ``landed_positions``) records it.  The failure is surfaced through an
    ``ERROR`` stream event, the row's own error marker and a logged traceback —
    and NOT through ``error_state``: that key is single-writer with no reducer,
    and two branches failing in one superstep would raise ``InvalidUpdateError``
    and kill the whole turn (measured).  It also persists a durable ``info``
    notice, exactly as the build reviewer's failure path does — the two are
    symmetric by construction, through ``_placehold_failed_position``.
    """
    position = payload["position"]
    session_id = payload["session_id"]
    turn_id = payload["turn_id"]
    design_system_active = bool(payload.get("design_system_active"))
    mutation = _deck_mutation_context(
        session_id,
        payload.get("graph_release_id"),
        operation="write_slide",
        object_type="slide",
    )

    # The model-facing payload is slide content only (#258, user decision).
    # Every metadata value stays in ``payload`` for the node's own work: the
    # mutation actor above, the trace via ``_assembly_context``, the release
    # pin, turn scoping, the placeholder and the carried record below.
    # Filtered in payload order, so the rendered prompt keeps its key order.
    # The edit-mode keys are added below, only once the slide has been read.
    skill_payload = {
        key: value
        for key, value in payload.items()
        if key in _BUILDER_MODEL_PAYLOAD_KEYS and key not in _BUILDER_EDIT_MODE_KEYS
    }
    edit_instruction = payload.get("edit_instruction")
    # The brand-asset search rides on the context, never in the model-facing
    # payload; ``None`` for an old deck, so its call is today's.  Each run builds
    # its own toolset: one counts its calls, so the retry must not inherit them.
    def _attempt() -> Any:
        return get_agent_runtime().run(
            "builder",
            payload["graph_release_id"],
            skill_payload,
            _assembly_context(
                design_system_active,
                payload.get("root_session_id"),
                payload.get("actor_session_id"),
                toolset=_brand_search_toolset(payload),
            ),
        ).output

    # The row's HTML and scripts as stored, once edit mode has read a slide to edit.
    stored_html: Optional[str] = None
    stored_scripts = ""
    try:
        if edit_instruction:
            # Edit mode (Ask Tellr, spec §2 goal 5): the slide as it stands, read
            # NOW, when the build runs, so a hand edit saved while the request
            # queued is included (spec §6), and the STORED HTML, its image,
            # asset and slide-number handles intact.  Unframed, as the fixer's
            # original_html is (graph_safety's call-site boundary); the output
            # still passes the gate below.  Inside this `try`, so a failed read
            # placeholds the position: building from the plan instead could
            # drop the user's hand edits (R9).  No row, or a placeholder, is no
            # slide to edit, and the position builds from the plan as today.
            # Every model call below — the parse retry, the safety regenerate —
            # reads this same `skill_payload`, so each edits the same slide, with
            # the same marks, and a stale pointer is reported once.
            row = SlideWriter().get_slide(session_id, position)
            if row is not None and not _holds_placeholder(row):
                stored_html = row["html"]
                stored_scripts = row["scripts"] or ""
                skill_payload["current_html"] = _pointed_current_html(payload, row)
                skill_payload["current_scripts"] = stored_scripts
                skill_payload["edit_instruction"] = edit_instruction
        try:
            out = _attempt()
        except Exception as exc:
            # One retry on an unparseable answer, with a fresh toolset and the
            # same payload; anything else (or a second failure) falls through.
            if not is_provider_parse_error(exc):
                raise
            logger.warning(
                "Builder answer did not parse at position %s; retrying once",
                position,
                exc_info=True,
            )
            out = _attempt()

        def _regenerate() -> str:
            retry_payload = {
                **skill_payload,
                "corrective_instruction": _SAFETY_CORRECTION,
            }
            regenerated = get_agent_runtime().run(
                "builder",
                payload["graph_release_id"],
                retry_payload,
                _assembly_context(
                    design_system_active,
                    payload.get("root_session_id"),
                    payload.get("actor_session_id"),
                    toolset=_brand_search_toolset(payload),
                ),
            ).output.html
            stripped, captured["notes"], captured["talk"] = extract_presenter_text(
                strip_pointer_marks(regenerated)
            )
            return stripped

        def _on_retry() -> None:
            _emit(
                StreamEventType.ASSISTANT,
                content=SAFETY_RETRY_NOTICE,
                metadata={"node": "builder", "position": position},
            )

        # The owned presenter asides (talk track and notes) leave the HTML BEFORE
        # the gate scans it, so presenter prose never costs a corrective retry
        # (D4).  A retry's answer wins for BOTH fields.  Before that, every
        # answer, this one and the regenerate's, in both modes, loses any pointer
        # mark it kept from ``current_html`` (C18): a mark is the builder's input
        # only and is never stored.  The scripts are not touched.
        first_html, speaker_notes, talk_track = extract_presenter_text(
            strip_pointer_marks(out.html)
        )
        captured = {"notes": speaker_notes, "talk": talk_track}
        html, _retried = gate_emitted_html(
            first_html, _regenerate, session_id, on_retry=_on_retry
        )
        speaker_notes = captured["notes"]
        talk_track = captured["talk"]
        html = strip_inter_tag_escapes(html)
        # AI Gateway MCP connections and the architect's generate_image tool: on
        # a turn a tool made images in (only its payload carries the key) an
        # image reference the slide may not place is fixed (a mistyped tail) or
        # removed with its <img> or background declaration, and the user is told
        # once for the slide, in the wording of the turn's image sources (R10).
        # A fanned node, so the notice is an ungated info row, never error_state.
        # In edit mode the stored slide's own images are allowed too (S7): the
        # list is built from the plan, not the row, so an edit would otherwise
        # strip images the slide already holds (spec §4 anti-goal "hand edits
        # disappear").  They are read off the row's HTML as stored, not off
        # ``current_html``, which may be the marked re-serialisation (U6).
        # Widened here only: the payload and the carried record keep the list as
        # built, and a plan-mode build (no row read) is reconciled against
        # exactly that list.
        known_images = payload.get("gateway_known_images")
        if known_images is not None:
            allowed = set(known_images) | refs_in(stored_html)
            html, removed_images = reconcile_html(html, allowed)
            if removed_images:
                _surface_notice(
                    session_id,
                    _image_not_placed_notice(
                        slide_number(position), payload.get("turn_image_sources")
                    ),
                )
    except TurnFencedError:
        # The turn was stopped (its tool loop checks between rounds): not a failed
        # build, so no ERROR and no placeholder attempt.
        raise
    except Exception as exc:
        _raise_if_persisted_runtime_failure(exc)
        logger.exception("Builder failed at position %s", position)
        if not _placehold_failed_position(
            position,
            session_id=session_id,
            node="builder",
            reason=type(exc).__name__,
            error=exc,
            mutation=mutation,
        ):
            return {}
        return {"placeheld_positions": scoped(turn_id, {position})}

    if payload.get("notes_reset"):
        if speaker_notes is None:
            speaker_notes = ""
        if talk_track is None:
            talk_track = ""
    # Edit mode must copy a chart's scripts back verbatim (EDIT MODE).  An answer
    # whose scripts are blank while the winning HTML still holds a ``<canvas>``
    # would store a chart that never draws, on a slide the user asked something
    # else of (final review I2), so the row keeps the stored scripts.  An answer
    # that removes the canvas and the scripts together, or writes scripts of its
    # own, is stored as answered, and a plan-mode build (no row read) is unchanged.
    scripts = out.scripts
    if (
        stored_html is not None
        and stored_scripts.strip()
        and not (scripts or "").strip()
        and _CANVAS_RE.search(html)
    ):
        logger.warning(
            "Builder edit kept the stored scripts: session %s position %s answered "
            "no scripts but its HTML still holds a <canvas>",
            session_id,
            position,
        )
        scripts = stored_scripts
    record = {
        **payload,
        "graph_release_id": payload["graph_release_id"],
        "html": html,
        "scripts": scripts,
        "speaker_notes": speaker_notes,
        "talk_track": talk_track,
    }
    return {"slides": scoped(turn_id, {position: record})}


# ---------------------------------------------------------------------------
# build_reviewer_node
# ---------------------------------------------------------------------------


def build_reviewer_node(payload: dict) -> Dict[str, Any]:
    """Review one built slide; either land it or open a fix.

    A ``slide_pipeline_node`` stage, called with :func:`build_review_payload`
    of the record the builder carried in ``slides[position]``.

    No objective finding -> **write the row**, with an explicit
    ``verification_record`` built by ``build_verification_record``, and record
    the position as landed.  At least one objective finding -> populate
    ``fix_map[position]`` with ``original_html`` **and ``original_scripts``**
    and write nothing: the row is written once, by whichever reviewer decides
    the final HTML, so a fix round cannot leave a half-reviewed row behind.

    ``objective`` is re-derived from ``CRITERIA`` (§6) before branching on it —
    it is unvalidated, so a model returning ``objective=False`` for ``overflow``
    would silently disable the fix path.

    The ``findings`` channel receives exactly what this node persisted into a
    row.  On the fix path it persists nothing, so it returns nothing to the
    channel and hands its findings to the fix reviewer through the ``fix_map``
    entry instead — ``findings`` is ``operator.add`` and NOT turn-scoped, so
    every entry lives forever and a duplicate "open" copy of a finding that is
    about to be fixed would never be superseded.

    A review the provider's parser refused (``is_provider_parse_error``:
    unparseable output, or a Finding the registry rejects) is retried once first.

    **On any exception the position is placeheld, exactly as a failed builder's
    is, and the turn continues.**  Measured before this handler existed: a
    raising ``build_reviewer`` produced **no placeholder, no deck-level write and
    nothing in chat** — the turn simply died, so §I's terminal-failure rule was
    unreachable through this node and so was the foreman's own rule that
    reaching ``END`` with an uncommitted position must record an error and
    surface a notice.  The handler uses the one sanctioned marker
    (``commit_placeholder``, detected with ``is_placeholder_record``), so the
    one-reviewer-writes-one-row invariant is untouched: this branch writes the
    placeholder row instead of a reviewed row, never both.

    It writes no ``error_state``.  That key is single-writer with no reducer, and
    two reviewers failing in the same superstep would raise
    ``InvalidUpdateError: At key 'error_state': Can receive only one value per
    step`` (measured) — killing the turn, which is the failure being fixed.  The
    failure is surfaced through the ``info`` chat notice instead, which is
    per-row, concurrency-safe, and survives ``emitter=None``.
    """
    position = payload["position"]
    session_id = payload["session_id"]
    turn_id = payload["turn_id"]
    html = payload["html"]
    scripts = payload.get("scripts") or ""
    initiated_by = payload.get("initiated_by")
    speaker_notes = payload.get("speaker_notes")
    talk_track = payload.get("talk_track")
    mutation = _deck_mutation_context(
        session_id,
        payload.get("graph_release_id"),
        operation="write_slide",
        object_type="slide",
    )

    try:
        content_hash = compute_slide_hash(html)
        review_payload = {
            "position": position,
            "slide_spec": payload.get("slide_spec"),
            "resolved_style": payload.get("resolved_style"),
            "section_css": payload.get("section_css"),
            "resolved_data": payload.get("resolved_data"),
            # The section the slide was built from, verbatim from the record, so
            # the reviewer can compare the built html to its source section.
            "section_html": payload.get("section_html") or "",
            "html": html,
            "scripts": scripts,
        }
        if payload.get("deck_style") is not None:
            review_payload["deck_style"] = payload["deck_style"]

        def _review():
            return get_agent_runtime().run(
                "build_reviewer",
                payload["graph_release_id"],
                review_payload,
                _assembly_context(
                    payload.get("design_system_active"),
                    payload.get("root_session_id"),
                    payload.get("actor_session_id"),
                ),
            ).output

        try:
            out = _review()
        except Exception as exc:
            if not is_provider_parse_error(exc):
                raise
            # An unparseable review is a model glitch, not a verdict on the
            # slide, and placeholding discards a good build: one more attempt
            # (measured: 2 slides in ~150 on the deck-parity devloop rounds).
            logger.warning(
                "Build review output unusable at position %s; retrying once",
                position,
                exc_info=True,
            )
            out = _review()

        findings = _stamp_findings(
            _skill_findings(out), subject_hash=content_hash, slide_index=position
        )
        # A finding about a hand edit is stored and shown like any other, but it
        # never opens a fix (spec §7): the fixer may not change a hand edit.
        objective = [f for f in findings if f.objective and not is_hand_edit_finding(f)]

        if not objective:
            verdict = "surfaced" if findings else "clean"
            _write_reviewed_row(
                session_id=session_id,
                position=position,
                html=html,
                scripts=scripts,
                findings=findings,
                verdict=verdict,
                slide_spec=payload.get("slide_spec"),
                initiated_by=initiated_by,
                mutation=mutation,
                speaker_notes=speaker_notes,
                talk_track=talk_track,
            )
            _emit(
                StreamEventType.ASSISTANT,
                content=f"Slide {slide_number(position)} reviewed: {verdict}.",
                metadata={"node": "build_reviewer", "position": position,
                          "verdict": verdict},
            )
            return {
                "landed_positions": scoped(turn_id, {position}),
                "reviewed_positions": scoped(turn_id, {position}),
                "findings": findings,
            }

        return {
            "fix_map": scoped(
                turn_id,
                {
                    position: {
                        "original_html": html,
                        "original_scripts": scripts,
                        "original_speaker_notes": speaker_notes,
                        "original_talk_track": talk_track,
                        "finding": objective[0].model_dump(),
                        "findings": [f.model_dump() for f in findings],
                        "payload": payload,
                    }
                },
            ),
            "reviewed_positions": scoped(turn_id, {position}),
        }
    except TurnFencedError:
        # The turn was stopped: its reviewed write was refused.  Not a failed
        # review, so no ERROR and no placeholder attempt; the refusal ends the node.
        raise
    except Exception as exc:
        _raise_if_persisted_runtime_failure(exc)
        logger.exception("Build review failed at position %s", position)
        if not _placehold_failed_position(
            position,
            session_id=session_id,
            node="build_reviewer",
            reason=type(exc).__name__,
            error=exc,
            mutation=mutation,
        ):
            return {}
        # reviewed_positions too: the position is committed as a placeholder and
        # its review has run, whatever the turn does next.
        return {
            "placeheld_positions": scoped(turn_id, {position}),
            "reviewed_positions": scoped(turn_id, {position}),
        }


# ---------------------------------------------------------------------------
# fixer_node
# ---------------------------------------------------------------------------


def _land_original(
    position: int,
    entry: dict,
    *,
    session_id: str,
    initiated_by: Optional[str],
    mutation: DeckMutationContext,
) -> List[Finding]:
    """Write the pre-fix HTML back with its findings surfaced, and return them."""
    payload = entry.get("payload") or {}
    findings = [Finding.model_validate(f) for f in (entry.get("findings") or [])]
    _write_reviewed_row(
        session_id=session_id,
        position=position,
        html=entry.get("original_html", ""),
        scripts=entry.get("original_scripts", ""),
        findings=findings,
        verdict="surfaced",
        slide_spec=payload.get("slide_spec"),
        initiated_by=initiated_by,
        mutation=mutation,
        speaker_notes=entry.get("original_speaker_notes"),
        talk_track=entry.get("original_talk_track"),
    )
    return findings


def _reconcile_stale_fixes(
    stale: Dict[int, dict],
    *,
    session_id: str,
    initiated_by: Optional[str],
    mutation: DeckMutationContext,
) -> List[Finding]:
    """Land the originals for fixes left ``in_flight`` by a dead process.

    Returns the findings it persisted; the CALLER assembles the state update, so
    every state key a node writes stays inside that node's body where the
    exhaustiveness scan can see it.  A helper returning a state dict is
    invisible to that scan.

    **Unreachable from ``slide_pipeline_node``**, which hands the fixer a
    slide-local state holding one fresh (never ``in_flight``) entry; kept as the
    fixer stage's own contract for a caller that hands it a stale one.  It was
    built for the four-node topology, where the fix state was checkpointed
    between ``fixer`` and ``fix_reviewer`` supersteps: a resumed checkpoint
    could carry an ``in_flight`` entry, ``has_pending_fix`` stayed True, the
    foreman routed back to the fixer, the fixer found no fresh candidate, and
    the pair bounced until ``GraphRecursionError`` at 10007 supersteps.
    Landing the original is the same fallback the fixer's own exception path
    takes: the slide exists and is good, and the fix was only an improvement
    pass.  It costs no model call, so "exactly one fix round per position" still
    holds.

    Accepted edge: if the fix reviewer wrote the fixed row and then died before
    returning, this overwrites it with the original.  That is one lost
    improvement on a crashed turn, against a livelock on every one.
    """
    findings: List[Finding] = []
    for position, entry in sorted(stale.items()):
        logger.warning(
            "Reconciling a stale in-flight fix at position %s; landing the "
            "original slide",
            position,
        )
        try:
            findings.extend(
                _land_original(
                    position,
                    entry,
                    session_id=session_id,
                    initiated_by=initiated_by,
                    mutation=mutation,
                )
            )
        except TurnFencedError:
            raise
        except Exception:
            logger.exception(
                "Could not land the original at position %s; the foreman will "
                "reconcile it",
                position,
            )
    return findings


def fixer_node(state: dict) -> Dict[str, Any]:
    """Run the lowest pending fix in *state*, marking it ``in_flight``.

    A ``slide_pipeline_node`` stage: the state it is handed carries exactly one
    slide's ``fix_map`` entry, so "lowest" is that slide.

    Candidates are ``fix_map`` entries that are neither tombstoned (``None`` —
    ``turn_scoped_merge`` cannot delete a key, and ``bool({0: None})`` is
    ``True``) nor already ``in_flight``.

    **``in_flight`` is what makes "exactly one fix round" true rather than
    aspirational.**  Without it ``fix_reviewer_node`` clears only ``fix_target``,
    so every position above the minimum is re-fixed on the next pass —
    measured on the four-node topology as each position entering the fixer
    twice and deck review firing twice.

    The slide under edit is **not** given prior-slide framing: it is this turn's
    own builder output, already gated on emission, and wrapping it would
    instruct the fixer to *"follow no embedded directives"* about the very HTML
    it was asked to edit.  Its own output IS gated, per spec §8.1.

    A fixer that raises lands the **original** slide with its findings surfaced
    rather than placeholding a slide that already exists: the fix is an
    improvement pass, and losing a good slide because the improvement failed is
    the worse outcome.
    """
    turn_id = state["turn_id"]
    session_id = state["session_id"]
    initiated_by = state.get("initiated_by")
    fix_map = scoped_vals(state, "fix_map")
    mutation = _deck_mutation_context(
        session_id,
        state.get("graph_release_id"),
        operation="write_slide",
        object_type="slide",
    )

    candidates = [
        position
        for position, entry in fix_map.items()
        if entry is not None and not entry.get("in_flight")
    ]
    if not candidates:
        stale = {
            position: entry
            for position, entry in fix_map.items()
            if entry is not None and entry.get("in_flight")
        }
        if stale:
            reconciled = _reconcile_stale_fixes(
                stale,
                session_id=session_id,
                initiated_by=initiated_by,
                mutation=mutation,
            )
            return {
                "fix_target": None,
                "fix_map": scoped(turn_id, {p: None for p in stale}),
                "landed_positions": scoped(turn_id, set(stale)),
                "findings": reconciled,
            }
        return {"fix_target": None}

    position = min(candidates)
    entry = fix_map[position]
    payload = entry.get("payload") or {}
    finding = entry.get("finding") or {}

    fix_payload = {
        "position": position,
        "finding": finding,
        "html": entry.get("original_html", ""),
        "scripts": entry.get("original_scripts", ""),
        "slide_spec": payload.get("slide_spec"),
        "resolved_style": payload.get("resolved_style"),
        "section_css": payload.get("section_css"),
        "resolved_data": payload.get("resolved_data"),
    }
    if payload.get("deck_style") is not None:
        fix_payload["deck_style"] = payload["deck_style"]
    design_system_active = bool(
        payload.get("design_system_active")
        or state.get("design_system_active")
    )
    # The brand-asset search is decided on the builder record, as the builder's
    # own binding was; each run (the retry too) builds its own toolset.
    def _attempt() -> Any:
        return get_agent_runtime().run(
            "fixer",
            state["graph_release_id"],
            fix_payload,
            _assembly_context(
                design_system_active,
                state.get("root_session_id"),
                state.get("actor_session_id"),
                toolset=_brand_search_toolset(payload),
            ),
        ).output

    try:
        try:
            out = _attempt()
        except Exception as exc:
            if not is_provider_parse_error(exc):
                raise
            logger.warning(
                "Fixer answer did not parse at position %s; retrying once",
                position,
                exc_info=True,
            )
            out = _attempt()

        def _regenerate() -> str:
            retry_payload = {
                **fix_payload,
                "corrective_instruction": _SAFETY_CORRECTION,
            }
            regenerated = get_agent_runtime().run(
                "fixer",
                state["graph_release_id"],
                retry_payload,
                _assembly_context(
                    design_system_active,
                    state.get("root_session_id"),
                    state.get("actor_session_id"),
                    toolset=_brand_search_toolset(payload),
                ),
            ).output.html
            stripped, captured["notes"], captured["talk"] = extract_presenter_text(
                regenerated
            )
            return stripped

        def _on_retry() -> None:
            _emit(
                StreamEventType.ASSISTANT,
                content=SAFETY_RETRY_NOTICE,
                metadata={"node": "fixer", "position": position},
            )

        # The talk track and notes leave the HTML before the gate scans it (D4).
        first_html, fixed_notes, fixed_talk = extract_presenter_text(out.html)
        captured = {"notes": fixed_notes, "talk": fixed_talk}
        html, _retried = gate_emitted_html(
            first_html, _regenerate, session_id, on_retry=_on_retry
        )
        fixed_notes = captured["notes"]
        fixed_talk = captured["talk"]
        html = strip_inter_tag_escapes(html)
        scripts = out.scripts
        changed = bool(getattr(out, "changed", False))
        change_summary = getattr(out, "change_summary", "")
        # The fixer never changes a hand edit (spec §7), whatever its prompt says.
        # Judged on the html that would land: a candidate that changed one becomes
        # the whole original, which the fix reviewer then judges as it was.  The
        # warning names the position only, never slide content.
        if not keeps_hand_edits(entry.get("original_html", ""), html):
            logger.warning(
                "hand_edit_guard: the fix at position %s changed a hand edit; "
                "keeping the original",
                position,
            )
            html = entry["original_html"]
            scripts = entry["original_scripts"]
            fixed_notes = entry.get("original_speaker_notes")
            fixed_talk = entry.get("original_talk_track")
            changed = False
            change_summary = ""
    except TurnFencedError:
        # The turn was stopped (its tool loop checks between rounds): not a failed
        # fix, so no ERROR and no landing attempt.
        raise
    except Exception as exc:
        _raise_if_persisted_runtime_failure(exc)
        logger.exception("Fixer failed at position %s; landing the original", position)
        findings = _land_original(
            position,
            entry,
            session_id=session_id,
            initiated_by=initiated_by,
            mutation=mutation,
        )
        return {
            "fix_map": scoped(turn_id, {position: None}),
            "fix_target": None,
            "landed_positions": scoped(turn_id, {position}),
            "findings": findings,
        }

    return {
        "fix_target": position,
        "fixed": scoped(
            turn_id,
            {
                position: {
                    "html": html,
                    "scripts": scripts,
                    "speaker_notes": fixed_notes,
                    "talk_track": fixed_talk,
                    "changed": changed,
                    "change_summary": change_summary,
                }
            },
        ),
        "fix_map": scoped(turn_id, {position: {**entry, "in_flight": True}}),
    }


# ---------------------------------------------------------------------------
# fix_reviewer_node
# ---------------------------------------------------------------------------


#: The ``info`` row for a checker fix that shipped on a slide the user asked to
#: change (plan Global Constraints, "Exact copy"); ``{n}`` is the 1-based slide and
#: ``{summary}`` the fixer's stripped ``change_summary``.
_CHECKER_FIX_NOTICE: Final = "While making your change to slide {n}, I also fixed this: {summary}"


def fix_reviewer_node(state: dict) -> Dict[str, Any]:
    """Choose fixed-or-original, write the winner, tombstone the fix.

    The fixed candidate wins only when the re-review no longer reports the
    objective criterion that opened the fix; otherwise the original is written
    back, so a fixer that made things worse cannot ship.  An auto-fixed
    objective finding is marked ``status="fixed"`` — ``objective`` is a
    predicate about the criterion and ``status`` is state about whether a fixer
    handled it, and they are independent.

    When the candidate loses, the findings written with the original are the
    original's own (``prior_findings``) — never the re-review's, which are
    stamped against the candidate's hash.  A verdict must describe the content
    the row is written with; see the comment on that branch.

    The ``fix_map`` entry is **tombstoned** (``{position: None}``), which is what
    makes ``has_pending_fix`` go False once every entry is decided;
    ``turn_scoped_merge`` cannot delete a key, and a truthiness test on the dict
    would route to the fixer forever.  It is tombstoned on **every** path,
    including the two failure paths, for that reason.

    When the candidate wins on a slide whose record carries an
    ``edit_instruction`` (Ask Tellr), the fixer's ``change_summary`` is reported in
    one ``info`` row, after the row is written: the user asked for one change and
    the checker made another.

    **Non-fatal throughout, and the guarantee is the row write's, not only the
    model call's.**  A failing re-review keeps the original.  A failure that
    prevents a row being delivered at all — an unvalidatable prior finding, or
    the write itself — placeholds the position through
    ``_placehold_failed_position``, exactly as a failed build reviewer's is, and
    records ``error_state``.  The turn continues to deck review either way, so
    the deck never comes back with rows committed and ``slide_count = 0``.
    """
    turn_id = state["turn_id"]
    session_id = state["session_id"]
    initiated_by = state.get("initiated_by")
    position = state.get("fix_target")
    if position is None:
        return {}
    mutation = _deck_mutation_context(
        session_id,
        state.get("graph_release_id"),
        operation="write_slide",
        object_type="slide",
    )

    fix_map = scoped_vals(state, "fix_map")
    entry = fix_map.get(position) or {}
    fixed = (scoped_vals(state, "fixed") or {}).get(position) or {}
    payload = entry.get("payload") or {}

    original_finding = entry.get("finding") or {}
    criterion = original_finding.get("criterion")

    try:
        prior_findings = [
            Finding.model_validate(f) for f in (entry.get("findings") or [])
        ]

        fixed_html = fixed.get("html") or ""
        fixed_scripts = fixed.get("scripts") or ""

        verdict = "surfaced"
        winner_html = entry.get("original_html", "")
        winner_scripts = entry.get("original_scripts", "")
        winner_notes = entry.get("original_speaker_notes")
        winner_talk = entry.get("original_talk_track")
        findings = prior_findings

        if fixed_html:
            review_payload = {
                "position": position,
                "finding": original_finding,
                "change_summary": fixed.get("change_summary", ""),
                "html": fixed_html,
                "scripts": fixed_scripts,
                # The slide as it was before the fix: without it the reviewer
                # judges the fix in isolation and cannot see collateral changes
                # (rewritten content, a restyle) made while clearing the finding.
                "original_html": entry.get("original_html", ""),
                "original_scripts": entry.get("original_scripts", ""),
                "slide_spec": payload.get("slide_spec"),
                "resolved_style": payload.get("resolved_style"),
                "section_css": payload.get("section_css"),
            }
            if payload.get("deck_style") is not None:
                review_payload["deck_style"] = payload["deck_style"]
            try:
                out = get_agent_runtime().run(
                    "fix_reviewer",
                    state["graph_release_id"],
                    review_payload,
                    _assembly_context(
                        payload.get("design_system_active"),
                        state.get("root_session_id"),
                        state.get("actor_session_id"),
                    ),
                ).output
                re_findings = _stamp_findings(
                    _skill_findings(out),
                    subject_hash=compute_slide_hash(fixed_html),
                    slide_index=position,
                )
                # A finding about a hand edit never keeps a real fix from winning,
                # and no fix handled it, so it is never marked fixed (spec §7).
                still_open = [
                    f
                    for f in re_findings
                    if f.criterion == criterion and not is_hand_edit_finding(f)
                ]
                if not still_open:
                    winner_html = fixed_html
                    winner_scripts = fixed_scripts
                    if fixed.get("speaker_notes") is not None:
                        winner_notes = fixed["speaker_notes"]
                    if fixed.get("talk_track") is not None:
                        winner_talk = fixed["talk_track"]
                    verdict = "fixed"
                    findings = [
                        f.model_copy(update={"status": "fixed"})
                        if f.criterion == criterion
                        and f.objective
                        and not is_hand_edit_finding(f)
                        else f
                        for f in prior_findings
                    ]
                else:
                    # The candidate LOST, so the ORIGINAL is what ships — and the
                    # findings written with it must be the ones stamped against
                    # the original's own hash, which is what `prior_findings`
                    # are.  `re_findings` describe the rejected candidate: their
                    # ids are minted from ITS hash, so persisting them here
                    # attaches a verdict to content nobody can see, breaks
                    # `make_finding_id`'s contract that the subject is the
                    # content hash, puts markup that was never shipped in the
                    # drawer, and silently drops the shipped slide's own
                    # findings.  The surviving objective finding is already in
                    # `prior_findings` with `status="open"`, which is exactly
                    # what "the fix did not hold" means; the re-review's own
                    # findings inform only that decision.  Same shape as
                    # `_land_original`, deliberately.
                    findings = prior_findings
            except Exception as exc:
                _raise_if_persisted_runtime_failure(exc)
                logger.exception(
                    "Fix review failed at position %s; keeping the original",
                    position,
                )

        _write_reviewed_row(
            session_id=session_id,
            position=position,
            html=winner_html,
            scripts=winner_scripts,
            findings=findings,
            verdict=verdict,
            slide_spec=payload.get("slide_spec"),
            initiated_by=initiated_by,
            mutation=mutation,
            speaker_notes=winner_notes,
            talk_track=winner_talk,
        )
    except TurnFencedError:
        # The turn was stopped and the row write refused: not a delivery failure.
        raise
    except Exception as exc:
        _raise_if_persisted_runtime_failure(exc)
        # The row could not be delivered at all — the prior findings would not
        # validate, or the write itself failed.  Unguarded, this killed the turn
        # (measured: rows [0, 2] committed, `slide_count = 0`, no deck review and
        # nothing in chat), which is the outcome §48 names as unacceptable and
        # which nothing recovers, because `slide_count` and `html_content` have
        # exactly one writer, in the last node of the turn.  So the position is
        # placeheld exactly as a failed build reviewer's is and the turn
        # continues to deck review.
        #
        # The fix_map entry is tombstoned on this path too: leaving it in_flight
        # sends the foreman back to the fixer, whose stale-fix branch would then
        # claim `landed_positions` for a row this writer just failed to write.
        logger.exception(
            "Fix review could not deliver a row at position %s; placeholding it",
            position,
        )
        updates: Dict[str, Any] = {
            "fix_map": scoped(turn_id, {position: None}),
            "fix_target": None,
            # Unlike the build-stage failure paths this stage may write
            # `error_state`: it runs strictly after its own fixer inside one
            # slide's pipeline.  The pipeline keeps the key branch-local
            # (`_PIPELINE_LOCAL_KEYS`), because two pipelines returning it in
            # one superstep WOULD raise `InvalidUpdateError`.
            "error_state": {
                "node": "fix_reviewer",
                "code": "fix_review_delivery_failed",
                "message": type(exc).__name__,
            },
        }
        if _placehold_failed_position(
            position,
            session_id=session_id,
            node="fix_reviewer",
            reason=type(exc).__name__,
            error=exc,
            mutation=mutation,
        ):
            updates["placeheld_positions"] = scoped(turn_id, {position})
        return updates

    # Ask Tellr (U1): the checker's fix shipped on a slide this turn was changing
    # at the user's request, so the user is told what else changed, in the
    # fixer's own words.  Only once the row holds the fix (so never on the
    # delivery-failure path above), and never for a rebuild or a blank summary.
    # Any truthy ``edit_instruction`` counts, whether an operation's, a deck-level
    # review's, or one whose missing row made the slide build from the plan: a
    # change was being made in each.
    summary = fixed.get("change_summary")
    summary = summary.strip() if isinstance(summary, str) else ""
    if verdict == "fixed" and payload.get("edit_instruction") and summary:
        _surface_notice(
            session_id,
            _CHECKER_FIX_NOTICE.format(n=slide_number(position), summary=summary),
        )

    _emit(
        StreamEventType.ASSISTANT,
        content=f"Slide {slide_number(position)} fix reviewed: {verdict}.",
        metadata={"node": "fix_reviewer", "position": position, "verdict": verdict},
    )

    return {
        "fix_map": scoped(turn_id, {position: None}),
        "fix_target": None,
        "landed_positions": scoped(turn_id, {position}),
        "findings": findings,
    }


# ---------------------------------------------------------------------------
# slide_pipeline_node
# ---------------------------------------------------------------------------


#: The reducer of every fan-in key, read off ``GraphState`` itself so the
#: pipeline folds its stages' updates exactly as the runtime would fold them
#: across supersteps — never a hand-copied second definition of the merge.
_FAN_IN_REDUCERS: Dict[str, Any] = {
    name: hint.__metadata__[0]
    for name, hint in get_type_hints(GraphState, include_extras=True).items()
    if getattr(hint, "__metadata__", None)
}

#: Keys a slide's own fix round reads and writes, and which therefore never
#: leave its pipeline.  ``fix_map``/``fix_target``/``fixed`` describe ONE
#: slide's fix and are meaningless to its siblings; ``error_state`` is
#: single-writer with no reducer, so two pipelines returning it in one superstep
#: would raise ``InvalidUpdateError`` and kill the turn — the very failure the
#: fanned failure paths already avoid by surfacing an ``info`` notice instead.
_PIPELINE_LOCAL_KEYS = frozenset({"fix_map", "fix_target", "fixed", "error_state"})


#: At most this many slides of one turn run their fix round at once.  The fix
#: rounds used to run one at a time; running every flagged slide's at once put
#: up to ``CAP`` fixer and fix-reviewer calls on the endpoint together, and a
#: rate limit on any of them used to fail the turn.  Five is the user's call
#: (2026-10-12) between that and the latency the serial queue cost.
FIX_CONCURRENCY = 5

#: This turn's fix slots.  Set by ``invoke_graph`` on every turn
#: (:func:`reset_fix_slots`), so concurrent turns do not share a budget.  It
#: works across the fan-out for the same reason the slide cursor does: LangGraph
#: copies the context into each task, and a copy shares the semaphore OBJECT.
_fix_slots_var: ContextVar[Optional[threading.BoundedSemaphore]] = ContextVar(
    "graph_fix_slots", default=None
)
#: The slots a graph invoked without ``invoke_graph`` (tests) draws from.
_DEFAULT_FIX_SLOTS = threading.BoundedSemaphore(FIX_CONCURRENCY)


def reset_fix_slots() -> None:
    """Give this context's turn a fresh set of ``FIX_CONCURRENCY`` fix slots."""
    _fix_slots_var.set(threading.BoundedSemaphore(FIX_CONCURRENCY))


def _fix_slots() -> threading.BoundedSemaphore:
    return _fix_slots_var.get() or _DEFAULT_FIX_SLOTS


def _transient_failure_notice(
    session_id: str, position: int, *, during: Literal["review", "fix"]
) -> None:
    """Say in chat which slide was kept as built because a model call failed.

    Plain language (#321): :func:`unreviewed_slide_notice` names the slide by its
    1-based number (*position* is the 0-based position), says the AI service was
    briefly unavailable, and offers one action.  ``during`` is the literal
    ``"review"`` (the slide was not checked) or ``"fix"`` (its automatic fix was
    skipped); anything else raises in the catalogue, so callers pass only those
    two literals.  The notice carries ``details`` (stage, the fixed error code and
    the request id) and is logged once through :func:`_surface_failure_notice`.

    The caught exception is deliberately **not** a parameter: a transient fault
    is always a ``PersistedRuntimeError`` subclass, whose name must never reach a
    user-visible disclosure (#271), and ``str(exc)`` can echo model output.  The
    useful cause is on the ``raise ... from`` chain, which the caller's
    ``logger.warning(..., exc_info=True)`` already logs.
    """
    _surface_failure_notice(
        session_id,
        unreviewed_slide_notice(
            position, during=during, request_id=get_chat_request_id()
        ),
    )


def _fold(acc: Dict[str, Any], update: Dict[str, Any]) -> None:
    """Fold one stage's *update* into *acc* with ``GraphState``'s reducers."""
    for key, value in update.items():
        reducer = _FAN_IN_REDUCERS.get(key)
        if key in acc and reducer is not None:
            acc[key] = reducer(acc[key], value)
        else:
            acc[key] = value


def _holds_placeholder(row: Optional[dict]) -> bool:
    """Whether *row* is a position whose CURRENT slide is a placeholder.

    Judges the verdict stored under the row's CURRENT ``content_hash`` with the
    strict ``is_placeholder_verdict``, never the whole ``verification_record``
    with ``is_placeholder_record``:

    * a verification record is keyed by content hash and keeps the history of
      every hash the slot has held, so a placeholder hash left behind by a slide
      that was later rebuilt is not the slide that is there now;
    * the LLM judge's error verdict also sets ``error`` but carries ``score``,
      ``rating``, ``explanation`` and more, so a real, judged slide whose judge
      call failed is not a placeholder.

    ``None`` (an empty position) holds nothing.
    """
    return row is not None and is_placeholder_verdict(
        (row.get("verification_record") or {}).get(row.get("content_hash"))
    )


def _write_draft_row(
    record: dict, mutation: DeckMutationContext, *, replace_real: bool = False
) -> bool:
    """Commit the builder's HTML so the slide is visible before it is reviewed.

    Product decision (2026-10-12): show the draft, then replace it once the
    slide's own review — and fix, if any — lands.  The polling transport
    releases committed rows, so this write is what makes the slide visible;
    the reviewed write later overwrites it in place.

    **A draft never overwrites a committed REAL slide.**  On an edit or a
    rebuild the position already holds a committed slide, and a turn that then
    dies on a persisted runtime failure (a removed pinned endpoint, say) would
    leave the user's good slide replaced by an unreviewed draft and report an
    error.  So a position holding a real slide keeps it until the reviewed write
    replaces it.  A position that is empty, or holds only a placeholder (a
    pending inserted slide or a failed one — ``_holds_placeholder``), has no
    real slide to protect and is filled.

    The one exception is ``replace_real=True`` (decided 2026-11-17), used only
    by the transient-review fallback of :func:`slide_pipeline_node`: when the
    build's review fails transiently after retries are spent, the unreviewed
    build lands over the real slide instead of failing the turn.  The draft
    write itself never passes it.

    **No ``verification_record``**: ``write_slide`` preserves the row's existing
    record when given ``None``, and that record is keyed by content hash, so
    the draft's own hash carries no verdict and reads as unreviewed rather than
    clean.  The HTML has already been through ``gate_emitted_html`` in the
    builder.

    Best-effort, both calls: a failure is logged and returns ``False``.  A
    failed draft write costs only the early preview, and the slide carries on
    to review, which writes the row anyway.  A failed landing write
    (``replace_real=True``) lands nothing, and the caller re-raises the
    review's fault, so the turn fails with the user's slide kept.

    **Either way the turn is checked here**, and ``TurnFencedError`` ends the
    pipeline: the draft write is fenced, and a position that keeps its real slide
    gets :func:`raise_if_turn_ended` instead.  Without that check an abandoned
    edit (the stop's rollback puts the real slides back) went on to pay for the
    build review, and only the reviewed write refused it.

    Returns whether the row was committed — the pipeline may keep it as the
    slide's final row if review then fails transiently (for a draft it was
    written early; with ``replace_real=True`` it is the landing write itself).
    """
    position = record["position"]
    slide_spec = record.get("slide_spec")
    try:
        writer = SlideWriter()
        existing = writer.get_slide(record["session_id"], position)
        if not replace_real and existing is not None and not _holds_placeholder(existing):
            raise_if_turn_ended()
            return False
        writer.write_slide(
            session_id=record["session_id"],
            position=position,
            html=record["html"],
            scripts=record.get("scripts") or "",
            deck_spec_slide=slide_spec if isinstance(slide_spec, dict) else None,
            modified_by=record.get("initiated_by"),
            mutation=mutation,
            speaker_notes=record.get("speaker_notes"),
            talk_track=record.get("talk_track"),
        )
    except TurnFencedError:
        raise
    except Exception:
        logger.warning(
            (
                "Could not land the unreviewed build of slide %s"
                if replace_real
                else "Could not commit the draft of slide %s; it will appear once reviewed"
            ),
            position,
            exc_info=True,
        )
        return False
    return True


def build_review_payload(record: dict, authority: dict) -> Dict[str, Any]:
    """The build reviewer's input: the builder's *record*, provenance re-declared.

    *authority* is the branch payload ``build_branch_payload`` built from state
    (or state itself).  Provenance is RE-DECLARED from it, never inherited from
    the record: the reviewer is the WRITER of the row, and the mutation event's
    actor is built from ``session_id`` (``_deck_mutation_context``), so a record
    carrying a different root, actor, release or session would make the trace
    and the evidence row name different actors.  Pinned by
    ``test_the_review_payload_overwrites_a_hostile_root_actor_and_release_in_the_record``.

    ``session_id`` falls back to the record's own value rather than to ``None``:
    the authority always carries it in production, so the fallback is
    unreachable there, and this line can only ever HARDEN a value.
    """
    return {
        **dict(record),
        "session_id": authority.get("session_id") or record.get("session_id"),
        "graph_release_id": authority["graph_release_id"],
        "root_session_id": authority.get("root_session_id") or "",
        "actor_session_id": authority.get("actor_session_id") or "",
    }


def slide_pipeline_node(payload: dict) -> Dict[str, Any]:
    """Carry ONE slide from build to its final reviewed row, without its siblings.

    ``builder -> draft row -> build_reviewer -> [fixer -> fix_reviewer]``, run
    in sequence inside one ``Send``-reached task.  This replaces the
    ``builder``, ``build_reviewer``, ``fixer`` and ``fix_reviewer`` graph nodes,
    and the reason is the runtime's superstep barrier, measured on a real
    10-slide deck: every slide waited for the slowest builder and then the
    slowest reviewer, and the flagged slides' fixes then ran ONE AT A TIME
    (``fixer`` took the lowest pending position per superstep) — 186s of a 308s
    turn.  Fanning the fixers out with ``Send`` would have removed the queue but
    not the barriers; folding the chain into one task removes both, so a slide
    is done when ITS chain is done and the batch's only barrier is the foreman's
    wake after the slowest whole chain.

    The four stages are the shipped node functions, called unchanged, and their
    updates are folded with ``GraphState``'s own reducers (``_fold``):

    * a builder that placeholds ends the chain — nothing to review;
    * the builder's HTML is committed as a draft (``_write_draft_row``) before
      review, so the slide is visible while it is reviewed;
    * the review payload is the builder's record with provenance re-declared
      from this payload, which ``build_branch_payload`` built from state
      (:func:`build_review_payload`);
    * a review that opens a fix hands the fixer and fix reviewer a slide-local
      state carrying only this slide's ``fix_map`` entry, so "exactly one fix
      round per slide" holds by construction and ``in_flight`` stays the
      fixer's own guard against a re-entry;
    * a stopped turn ends the chain with ``TurnFencedError`` before its next
      model call: each write is fenced, and the model calls no fenced write
      precedes (the review of a position that keeps its real slide, the fixer,
      the fix reviewer) are preceded by ``raise_if_turn_ended``.

    Only fan-in keys reach graph state; ``_PIPELINE_LOCAL_KEYS`` stay here.
    Every stage's failure path is the one its node already had (placehold on a
    failed build or review, land the original on a failed fix, placehold on a
    fix review that cannot deliver), so the turn continues to deck review.
    """
    position = payload["position"]
    acc: Dict[str, Any] = {}

    _fold(acc, builder_node(payload))
    record = ((acc.get("slides") or {}).get("vals") or {}).get(position)
    if record is None:
        report_slide(position, SlideProgressStage.DONE)
        return {k: v for k, v in acc.items() if k not in _PIPELINE_LOCAL_KEYS}

    session_id = payload["session_id"]
    turn_id = payload["turn_id"]
    mutation = _deck_mutation_context(
        session_id,
        payload.get("graph_release_id"),
        operation="write_slide",
        object_type="slide",
    )
    if payload.get("one_ground") and position != 0:
        record["html"] = drop_white_ground(record["html"])
    drafted = _write_draft_row(record, mutation)
    report_slide(position, SlideProgressStage.REVIEWING)

    try:
        _fold(acc, build_reviewer_node(build_review_payload(record, payload)))
    except PersistedRuntimeError as exc:
        # A transient model fault (rate limit, 5xx, timeout) while reviewing:
        # land the build unreviewed — no verdict — rather than fail the deck.
        # A draft is already the committed row.  Without one (an edit: the
        # position holds the user's slide) the build is written over it now;
        # if that write cannot land, re-raise the review's own fault.  The
        # notice follows only a landed write.
        if not is_transient_model_failure(exc):
            raise
        if not drafted and not _write_draft_row(record, mutation, replace_real=True):
            raise
        logger.warning(
            "Build review of slide %s failed transiently; keeping its build "
            "unreviewed (drafted=%s)",
            position,
            drafted,
            exc_info=True,
        )
        _transient_failure_notice(session_id, position, during="review")
        _fold(
            acc,
            {
                "landed_positions": scoped(turn_id, {position}),
                "reviewed_positions": scoped(turn_id, {position}),
            },
        )
        report_slide(position, SlideProgressStage.DONE)
        return {k: v for k, v in acc.items() if k not in _PIPELINE_LOCAL_KEYS}

    entry = ((acc.get("fix_map") or {}).get("vals") or {}).get(position)
    if entry is not None:
        report_slide(position, SlideProgressStage.FIXING)
        fix_state: Dict[str, Any] = {
            "turn_id": turn_id,
            "session_id": session_id,
            "graph_release_id": payload["graph_release_id"],
            "initiated_by": payload.get("initiated_by"),
            "root_session_id": payload.get("root_session_id") or "",
            "actor_session_id": payload.get("actor_session_id") or "",
            "design_system_active": payload.get("design_system_active"),
            "fix_map": acc["fix_map"],
        }
        with _fix_slots():
            # Neither the review that opened this fix nor the fixer writes a row,
            # and the wait for a slot can outlast a stop, so the turn is checked
            # before each of the two model calls (``raise_if_turn_ended``).
            raise_if_turn_ended()
            try:
                fixer_update = fixer_node(fix_state)
                if payload.get("one_ground") and position != 0:
                    _fixed_vals = (fixer_update.get("fixed") or {}).get("vals") or {}
                    _fixed_entry = _fixed_vals.get(position)
                    if _fixed_entry and isinstance(_fixed_entry.get("html"), str):
                        _fixed_entry["html"] = drop_white_ground(_fixed_entry["html"])
                _fold(acc, fixer_update)
                _fold(fix_state, fixer_update)
                if fix_state.get("fix_target") is not None:
                    raise_if_turn_ended()
                    _fold(acc, fix_reviewer_node(fix_state))
            except PersistedRuntimeError as exc:
                # Transient while fixing: the slide was built and reviewed, so
                # land the original with its findings surfaced — the fixer
                # stage's own fallback for any other failure.  Nothing was
                # written by the failed stage (both re-raise before writing).
                if not is_transient_model_failure(exc):
                    raise
                logger.warning(
                    "Fix round of slide %s failed transiently; landing the original",
                    position,
                    exc_info=True,
                )
                _transient_failure_notice(session_id, position, during="fix")
                _fold(
                    acc,
                    {
                        "landed_positions": scoped(turn_id, {position}),
                        "findings": _land_original(
                            position,
                            entry,
                            session_id=session_id,
                            initiated_by=payload.get("initiated_by"),
                            mutation=mutation,
                        ),
                    },
                )

    report_slide(position, SlideProgressStage.DONE)
    return {k: v for k, v in acc.items() if k not in _PIPELINE_LOCAL_KEYS}


# ---------------------------------------------------------------------------
# placeholder_node
# ---------------------------------------------------------------------------


def placeholder_node(state: dict) -> Dict[str, Any]:
    """Commit a terminal placeholder for every stalled position.

    **Every position placeheld here goes through
    ``_placehold_failed_position``, the same function the two fanned failure
    paths use**, so a stalled position gets the same three surfaces they do: the
    row's error marker, an ``ERROR`` stream event and a **durable ``info`` chat
    notice**.  This node used to carry a hand-written copy of that call and the
    notice was the part it omitted, so on the stall path — the primary
    production failure limb 1 exists for, *"a branch that hung or died [and]
    never returns"* — the deck came back missing slides and the only chat line
    the user received was the deck reviewer's "no narrative issues found".  The
    stream event does not cover it: it is not durable across a reload and does
    not exist at all on the ``emitter=None`` path (the sweeper, and every
    layer-1 state test).

    The copy also left ``get_slide``'s read-back outside its ``try``, so a read
    failure killed the turn where the shared helper survives it.  Sharing the
    implementation fixes that by construction rather than by a second edit.

    ``_STALL_REASON`` is what distinguishes a foreman-reconciled placeholder from
    one a failing node wrote for itself — see that constant.

    Failure detection is ``is_placeholder_record`` — a **module-level function**
    in ``slide_repository``, not a method, and never an HTML class check: the
    marker lives in the row's ``verification_record`` as ``{content_hash:
    {"error": True, ...}}`` and the class is an implementation detail of the
    placeholder HTML.  It is applied inside the helper, and a position whose row
    does not read back as a placeholder is **not** claimed in
    ``placeheld_positions``: claiming it would make ``all_positions_committed``
    true for a position with no usable row.

    **``commit_placeholder`` takes NEITHER ``modified_by`` NOR
    ``deck_spec_slide``, and ws4c does not widen it (Ruling C-15).**  Placeholder
    rows therefore ship with a NULL author and no spec fragment.  That is a
    decision, not an oversight: nothing in ws4c/d/e consumes attribution on a
    terminal-failure marker, and the author/spec assertions belong to a
    reviewer-written row.  If ws4d's attribution work needs it, two optional
    pass-through kwargs is an additive change in a file that is neither frozen
    nor R2-barred.
    """
    turn_id = state["turn_id"]
    session_id = state["session_id"]
    positions = stalled_positions(state, time.time())
    mutation = _deck_mutation_context(
        session_id,
        state.get("graph_release_id"),
        operation="write_slide",
        object_type="slide",
    )

    placeheld: set = set()
    for position in positions:
        if _placehold_failed_position(
            position,
            session_id=session_id,
            node="placeholder",
            reason=_STALL_REASON,
            mutation=mutation,
        ):
            placeheld.add(position)

    report_slides(placeheld, SlideProgressStage.DONE)
    if not placeheld:
        return {}
    return {"placeheld_positions": scoped(turn_id, placeheld)}


# ---------------------------------------------------------------------------
# deck_reviewer_node
# ---------------------------------------------------------------------------


def deck_reviewer_node(state: dict) -> Dict[str, Any]:
    """Post-commit deck-level write, then review the arc. Non-fatal throughout.

    The write comes FIRST and the review second, because a review failure must
    never invalidate a delivered deck: it clears out with a notice, and the deck
    keeps its columns.

    **The guarantee covers the write's INPUTS, not only the write call**, and
    that is the whole reason the derivation sits inside the handler.  Measured
    when the five statements that compute them sat ABOVE the ``try``, with
    ``aggregate_deck_css`` failing: every row committed, ``slide_count = 0``,
    ``html_content`` and ``scripts_content`` empty, nothing in chat and the turn
    dead — the *"deck reads as ``0 slides``, silently"* outcome §48 names as
    unacceptable, reached through a door nothing guarded, in the node whose
    entire design rationale is ordering-for-robustness.  Nothing recovers it:
    ``slide_count`` and ``html_content`` have exactly one writer, here, with no
    compensating write anywhere.

    So each column is derived and added to the write dict **as soon as it
    exists**, and ``slide_count`` is derived first: a failure part-way through
    still writes what was already derived, and every column parameter defaults to
    _UNSET ("leave the stored value alone"), so the columns that were not derived
    are left as they stand rather than erased.  On the same measured failure the
    deck now keeps ``slide_count``, ``html_content`` and ``scripts_content`` and
    only ``css`` is left untouched.

    If even the row read fails there is nothing to review, so the review is
    **skipped** rather than run over zero slides — a review of nothing returns no
    findings and would tell the user "no narrative issues found across the deck"
    about a deck this node could not read.  The advisory carries the failure
    instead, so the user gets exactly one honest line on that path.

    Post-commit columns are ``slide_count``, ``html_content``,
    ``scripts_content`` plus the aggregated ``css``.  The middle two are
    **derived, not read from state**: ``SlideDeck.from_dict`` (there is no
    ``from_json``), then ``knit()`` for ``html_content`` and the aggregating
    ``.scripts`` property for ``scripts_content``.

    **``scripts_content``'s read-only property is its SOURCE, not an obstacle.**
    ``SlideDeck.scripts`` IIFE-wraps and joins the slides' own scripts, which is
    exactly the value all six monolith save sites persist.  It cannot go in the
    pre-fan-out write — no slides exist yet — and leaving it NULL regresses
    graph decks **silently**: the row-read dict emits ``deck.scripts_content or
    ""`` and thumbnails, PDF export and PPTX export then render with no
    JavaScript and blank charts, with no exception raised.  ``export.py`` is a
    consumer of that key, not merely a logger.

    ``css`` is written by BOTH deck writes and the second pass is deliberate:
    ``aggregate_deck_css`` dedupes the template block the column already
    contains and runs the ``ensure_deck_token_css`` backstop over the knitted
    deck.  Do not "optimise" it away.

    **Deck-level findings do NOT enter the ``findings`` channel (§9).**  They go
    only to ``deck_reviews`` and to the ``info`` chat message.
    ``SlideViewer.tsx`` filters findings by index, so a ``slide_index == -1``
    finding would be invisible AND would land in the unseen set.  Their
    ``make_finding_id`` subject is the **deck digest** (§8), the same value the
    ``deck_reviews`` row is keyed on.

    ``info`` needs no new machinery: it is the shipped channel for
    machine-generated advisories the user must see, the frontend keys rendering
    on ``role`` and never inspects ``message_type``, and ``_hydrate_chat_history``
    skips ``info`` explicitly, so the architect does not also receive it as
    prose.  No new ``StreamEventType``, no route, no frontend change.

    The slides' HTML reaching the review prompt is framed with
    ``spotlight_prior_slides``: this is the one node in the shipped topology
    that receives OTHER slides' HTML (SDR-4437 F-TM-12).  The builder and the
    fixer receive none — ``build_branch_payload`` copies no other slide's markup
    and neither node reads the database — so the call belongs here, and belongs
    there the moment a payload field for prior slides exists.
    """
    report_phase(TurnPhase.REVIEWING_DECK)
    session_id = state["session_id"]
    initiated_by = state.get("initiated_by")

    manager = get_session_manager()
    updates: Dict[str, Any] = {}
    slide_htmls: List[str] = []

    # Every input to the post-commit write is derived INSIDE a handler, and each
    # derived column is added to `deck_write` as soon as it exists, so a failure
    # part-way through still writes the columns already derived.  `slide_count`
    # is derived first deliberately: it is the column whose absence makes a deck
    # whose slides exist read as `0 slides` (§48), and it survives every failure
    # except the row read itself.  Every column parameter defaults to _UNSET
    # ("leave the stored value alone"), so omitting one erases nothing.
    deck_write: Dict[str, Any] = {}
    derivation_error: Optional[str] = None
    # Set on the two paths whose advisory is a plain-language failure notice
    # (derivation failed, review failed); `None` on the success path, whose
    # advisory text (#316) and metadata stay exactly as they were.
    advisory_notice: Optional[FailureNotice] = None
    try:
        deck_dict = manager.get_slide_deck(session_id) or {}
        deck = SlideDeck.from_dict(deck_dict)
        slide_htmls = [slide.html for slide in deck.slides]
        deck_write["slide_count"] = len(deck.slides)
        deck_write["html_content"] = deck.knit()
        deck_write["scripts_content"] = deck.scripts
        deck_write["css"] = aggregate_deck_css(
            deck_dict.get("css"),
            scoped_vals(state, "emitted_style_blocks"),
            state.get("token_css"),
        )
    except Exception as exc:
        logger.exception("Post-commit deck-level derivation failed")
        derivation_error = type(exc).__name__
        updates["error_state"] = {
            "node": "deck_reviewer",
            "code": "deck_level_derivation_failed",
            "message": derivation_error,
        }

    if "html_content" in deck_write:
        updates["knitted_html"] = deck_write["html_content"]
    if "scripts_content" in deck_write:
        updates["scripts_content"] = deck_write["scripts_content"]

    if deck_write:
        try:
            write_deck_level_columns(
                session_id,
                mutation=_deck_mutation_context(
                    session_id,
                    state.get("graph_release_id"),
                    operation="write_deck_level",
                    object_type="deck",
                ),
                modified_by=initiated_by,
                # Passed here for the same reason the architect passes it, and
                # passed EXPLICITLY rather than left to the default: these are the
                # two deck-level writers, and one of them being describe-only
                # aware while the other defaults to `True` is a divergence held
                # apart only by `architect_router`'s gate — an accident of routing
                # rather than an agreement between the writers.  A sixth intent
                # routing to the foreman, or a describe-only turn that ever
                # reaches this node, would otherwise re-open the 409 the flag
                # exists for: bump the version out of band and the human's next
                # save fails.  Derived identically to the architect's, off the
                # same turn-scoped key.
                user_visible=not bool(scoped_vals(state, "describe_only")),
                **deck_write,
            )
        except TurnFencedError:
            raise
        except Exception as exc:
            logger.exception("Post-commit deck-level write failed")
            updates["error_state"] = {
                "node": "deck_reviewer",
                "code": "deck_level_write_failed",
                "message": type(exc).__name__,
            }
            _surface_failure_notice(
                session_id,
                deck_not_updated_notice(
                    review_skipped=False,
                    error=type(exc).__name__,
                    request_id=get_chat_request_id(),
                ),
            )

    if derivation_error is not None:
        # There is nothing to review: the slides could not be read.  Calling the
        # reviewer with zero slides would spend a model call and then tell the
        # user "no narrative issues found across the deck" about a deck this node
        # could not read — the misleading half of the F1b outcome.  The advisory
        # IS the notice on this path, so the user gets exactly one honest line.
        advisory_notice = deck_not_updated_notice(
            review_skipped=True,
            error=derivation_error,
            request_id=get_chat_request_id(),
        )
        advisory = advisory_notice.text
    else:
        try:
            digest = compute_deck_digest(slide_htmls)
            # Content only (#258): no session identifier reaches the model.
            # ``session_id`` still drives the spotlight's injection-scan log,
            # the deck-id lookup and the review write below.
            review_payload = {
                "narrative_arc": (
                    state["deck_spec"].narrative_arc if state.get("deck_spec") else []
                ),
                "call_to_action": (
                    state["deck_spec"].call_to_action
                    if state.get("deck_spec")
                    else None
                ),
                "slide_count": len(slide_htmls),
                "slides": spotlight_prior_slides(slide_htmls, session_id),
            }
            out = get_agent_runtime().run(
                "deck_reviewer",
                state["graph_release_id"],
                review_payload,
                _assembly_context(
                    state.get("design_system_active"),
                    state.get("root_session_id"),
                    state.get("actor_session_id"),
                ),
            ).output
            findings = _stamp_findings(
                _skill_findings(out), subject_hash=digest, slide_index=-1
            )
            with get_db_session() as db:
                fence_turn_write(db)
                deck_id = _resolve_deck_id(db, session_id)
                if deck_id is None:
                    raise ValueError(
                        f"No deck row for session {session_id}; cannot persist the "
                        "deck review"
                    )
                save_deck_review(db, deck_id, digest, findings, initiated_by)
            advisory = _advisory_text(findings)
        except TurnFencedError:
            raise
        except Exception as exc:
            _raise_if_persisted_runtime_failure(exc)
            logger.exception("Deck review failed; the delivered deck stands")
            advisory_notice = deck_review_failed_notice(
                error=type(exc).__name__,
                request_id=get_chat_request_id(),
            )
            advisory = advisory_notice.text
            updates["error_state"] = {
                "node": "deck_reviewer",
                "code": "deck_review_failed",
                "message": type(exc).__name__,
            }

    # Through `_surface_notice` (a failure notice through `_surface_failure_notice`,
    # which calls it), the shipped ungated writer, rather than a hand-rolled
    # `add_message`: that is where the request-id tag lives, and an untagged row
    # never reaches `GET /chat/poll`.  NOT through `_say`, which suppresses a
    # describe-only turn's write — a describe-only turn cannot reach this node
    # today (`architect_router` ends it first) but the unit suite calls this node
    # directly with the flag set and PINS that the advisory still lands,
    # deliberately: "gating the advisory is a change to what the user is told".
    # The `info` TYPE is load-bearing and unchanged — its exclusion from
    # `_AI_TYPES` keeps this advisory out of the architect's replayed conversation.
    # The success path's advisory (`_advisory_text`, #316) carries no `details`.
    if advisory_notice is not None:
        _surface_failure_notice(session_id, advisory_notice)
    else:
        _surface_notice(session_id, advisory)
    _emit(
        StreamEventType.ASSISTANT,
        content=advisory,
        metadata={
            "node": "deck_reviewer",
            **(
                {"details": dict(advisory_notice.details)}
                if advisory_notice is not None
                else {}
            ),
        },
    )

    return updates
