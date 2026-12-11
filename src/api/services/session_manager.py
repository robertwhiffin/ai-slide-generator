"""Database-backed session manager for persistent multi-session support.

This service handles CRUD operations for sessions stored in the database,
supporting both local PostgreSQL and Databricks Lakebase deployments.
"""
import json
import logging
import os
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, NamedTuple, Optional, Sequence, Tuple

from sqlalchemy import and_, delete, func, or_, text, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, joinedload

from src.api.schemas.agent_config import (
    GenieOneTool,
    GenieTool,
    normalize_agent_config_dict,
    resolve_agent_config,
    sanitize_agent_config_for_persist,
)
from src.core.database import get_db_session
from src.database.models import HtmlitDeck
from src.database.models.generation_snapshot import GenerationSnapshot
from src.database.models.profile_contributor import PermissionLevel
from src.database.models.session import (
    ChatRequest,
    SessionMessage,
    SessionSlideDeck,
    SessionSlide,
    SlideDeckVersion,
    UserSession,
)
from src.domain.conversation_engine import (
    DECK_MODE_AGENT,
    DECK_MODE_LEGACY,
    DECK_MODES,
    is_transcript_message,
)
from src.domain.finding import findings_from_record
from src.domain.finding_copy import plain_finding_issue, plain_finding_message
from src.services import htmlit_deck
from src.services.conversation_pins import (
    get_conversation_graph_version,
    get_conversation_graph_versions,
    lock_active_graph_release,
)
from src.services.generation_fence import (
    LIVE_STATUSES,
    claim_turn_row,
    generation_hold_clause,
    fence_turn_write,
    start_chat_request as _start_chat_request,
)
from src.services.shared_deck_attribution import (
    DeckMutationContext,
    MutationActor,
    MutationObjectType,
    MutationOperation,
    record_shared_deck_mutation,
)
from src.utils.generated_images import sanitize_generated_images

logger = logging.getLogger(__name__)

_MAX_SESSION_TITLE_LEN = 255
_DUPLICATE_TITLE_PREFIX = "Copy of "

#: How long a turn-progress write waits for its request row's lock on PostgreSQL
#: before giving up (#319).  A progress write is a side channel running on a
#: slide's own thread; it must never hold that slide up for long.
_PROGRESS_LOCK_TIMEOUT = "2s"


def _truncate_session_title(title: str, max_len: int = _MAX_SESSION_TITLE_LEN) -> str:
    """Truncate a title to fit the user_sessions.title column."""
    return title[:max_len] if len(title) > max_len else title


def _default_duplicate_title(base_title: str, max_len: int = _MAX_SESSION_TITLE_LEN) -> str:
    """Build a default duplicate title, preserving the ``Copy of `` prefix when truncating."""
    full = f"{_DUPLICATE_TITLE_PREFIX}{base_title or 'Untitled'}"
    if len(full) <= max_len:
        return full
    max_base_len = max_len - len(_DUPLICATE_TITLE_PREFIX)
    return f"{_DUPLICATE_TITLE_PREFIX}{base_title[:max_base_len]}"


def _deck_content_fields_from_dict(deck_dict: Dict[str, Any]) -> tuple[str, Optional[str], int]:
    """Derive persisted deck columns from a deck JSON snapshot."""
    from src.domain.slide_deck import SlideDeck

    slides = deck_dict.get("slides") or []
    slide_count = deck_dict.get("slide_count", len(slides))

    if slides:
        deck = SlideDeck.from_dict(deck_dict)
        return deck.knit(), deck.scripts or "", slide_count

    html_content = deck_dict.get("html_content") or ""
    scripts_content = deck_dict.get("scripts_content") or deck_dict.get("scripts") or ""
    return html_content, scripts_content, slide_count


# ---------------------------------------------------------------------------
# Shared session_slides row writer
#
# ONE helper owns writing a session_slides row for a (deck_owner.id, position)
# pair.  Before this existed there were four hand-copied row-writers
# (save_slide_deck's dual-write, backfill_session, restore_version and
# SlideWriter.write_slide), and the whole-branch final review found five
# divergences between them — four of them defects, one a merge blocker (F1/F2).
#
# THE INVARIANT THIS HELPER ENFORCES
# ----------------------------------
# A row describes the slide CURRENTLY AT that position.  Every identity field
# (slide_id, created_by, created_at) and the verification record therefore move
# WITH the slide, never stay behind with the position.  The old dual-write
# UPDATE branch rewrote only html/scripts/modified_*, which is correct only if a
# position always holds the same slide — but reorder, insert-at-front and
# delete-middle are all first-class mutations (spec §4.4) that shift slides
# between positions.
# ---------------------------------------------------------------------------


def _to_naive_utc(value: Any) -> Optional[datetime]:
    """Parse an ISO-8601 string (or pass through a datetime) as NAIVE UTC.

    ``SessionSlide.created_at``/``modified_at`` are ``TIMESTAMP WITHOUT TIME
    ZONE`` and the rest of the codebase writes ``datetime.utcnow()`` (naive UTC,
    57 call sites in ``src/``).  A tz-aware value must therefore be converted to
    the same instant in UTC and stripped of tzinfo, not stored verbatim.

    Before F10 was fixed only the backfill did this, so the same input
    ``2026-03-04T05:06:07+05:30`` was stored as ``05:06:07`` by the dual-write
    and ``23:36:07`` by the backfill — a 5.5h skew in one column.

    Returns None when *value* is empty or unparseable, so callers can apply
    their own fallback.
    """
    if value is None or value == "":
        return None

    dt: Optional[datetime] = None
    if isinstance(value, datetime):
        dt = value
    else:
        try:
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except (ValueError, TypeError):
            return None

    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _read_head_meta(deck: Any) -> Dict[str, str]:
    """Read a deck's ``head_meta`` for the row read path (F5).

    Prefers the dedicated ``head_meta_json`` column.  When that is NULL — a deck
    backfilled before this column existed, or one whose rows were written by an
    older build — falls back to the ``head_meta`` still inside ``deck_json`` so
    the first row-path read does not silently drop it.  Returns ``{}`` when
    neither carries it, matching ``SlideDeck.head_meta``'s default.

    ``getattr`` is used for the column so that pre-existing unit-test mocks of
    ``SessionSlideDeck`` (which predate this column) keep working.
    """
    raw = getattr(deck, "head_meta_json", None)
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            logger.warning("Invalid head_meta_json — falling back to deck_json")

    deck_json = getattr(deck, "deck_json", None)
    if deck_json:
        try:
            blob = json.loads(deck_json)
            if isinstance(blob, dict) and isinstance(blob.get("head_meta"), dict):
                return blob["head_meta"]
        except json.JSONDecodeError:
            pass

    return {}


def _read_deck_spec(deck: Any) -> Optional[Dict[str, Any]]:
    """Read a deck's parsed ``deck_spec`` for the read paths (B3.2).

    Returns ``None`` when ``deck_spec_json`` is absent, empty, not valid JSON, or
    does not parse to a JSON object.  It NEVER raises, for the same reason
    ``_read_head_meta`` never raises: this runs on every deck read, and a
    malformed spec blob must degrade the spec view alone, not fail the whole
    deck read for every consumer of the dict.

    ``getattr`` is used for the column so that pre-existing unit-test mocks of
    ``SessionSlideDeck`` (which predate this column) keep working.
    """
    raw = getattr(deck, "deck_spec_json", None)
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):  # ValueError covers json.JSONDecodeError
        logger.warning("Invalid deck_spec_json — serving deck_spec as None")
        return None
    return parsed if isinstance(parsed, dict) else None


def _finding_to_camel(finding: Any) -> Dict[str, Any]:
    """Project one domain ``Finding`` onto the frontend ``SlideFinding`` shape.

    snake_case -> camelCase is done generically over ``model_dump()`` so a field
    added to ``Finding`` mirrors automatically;
    ``tests/unit/test_finding_conformance.py`` is the guard that the TypeScript
    declaration gained the same field.

    ``plainMessage`` and ``plainIssue`` are the two projection-only keys: they are
    derived here at read time (``src/domain/finding_copy.py``), are not ``Finding``
    fields, and are never persisted.  ``PROJECTION_ONLY_FIELDS`` in
    ``tests/unit/test_finding_conformance.py`` pins them.
    """
    camel: Dict[str, Any] = {}
    for key, value in finding.model_dump().items():
        head, *rest = key.split("_")
        camel[head + "".join(part.capitalize() for part in rest)] = value
    # Derived, read-time only (#316): never Finding fields (that would move the
    # reviewers' output-schema digests) and never persisted.  See
    # src/domain/finding_copy.py.
    camel["plainMessage"] = plain_finding_message(finding)
    camel["plainIssue"] = plain_finding_issue(finding)
    return camel


def _deck_findings(
    pairs: List[Tuple[Any, str]],
    *,
    slide_indices: Optional[List[int]] = None,
) -> List[Dict[str, Any]]:
    """Flatten review findings out of ``(record, content_hash)`` pairs (B3.2).

    Returns ONE FLAT deck-level list of ``SlideFinding``-shaped dicts, never a
    per-position index.  The flat shape is forced three ways: each entry already
    carries its own ``slideIndex`` (``Finding.slide_index``), the legacy read
    path has no ``slides`` array to key an index against, and the feedback drawer
    holds a single flat list which it filters by ``slideIndex``.

    ``slide_indices`` is given on the ROW path only: the list index of each
    pair's row, parallel to *pairs*.  A finding is minted for a slide's content
    and lives in that content hash's slot of the row's record, so the row it was
    read from IS its slide; the stamped ``slideIndex`` is only where the reviewer
    saw it.  Each finding with ``slide_index != -1`` is therefore projected with
    ``slide_index`` replaced by its row's list index, BEFORE ``_finding_to_camel``
    (#314, D7), so an insert, reorder, delete or duplicate shows a slide's
    findings on that slide.  A deck-level finding's ``-1`` sentinel survives the
    projection, and the stored record is never rewritten.

    On the blob and no-rows paths ``slide_indices`` is not given and ``slideIndex``
    is projected verbatim from what the reviewer stamped.  A consequence, stated
    because it is a real limit rather than a measured behaviour of any current
    writer: on those two paths a finding whose slide was reordered after the
    review carries the index it was stamped with.

    Two slides with identical HTML share a content hash, so on the ``deck_json``
    blob path (where one deck-wide ``verification_map`` is consulted per slide)
    their findings appear once per such slide.

    It NEVER raises: an unreadable record contributes nothing rather than failing
    the deck read.
    """
    findings: List[Dict[str, Any]] = []
    for pair_index, (record, content_hash) in enumerate(pairs):
        try:
            for finding in findings_from_record(record, content_hash):
                if slide_indices is not None and finding.slide_index != -1:
                    finding = finding.model_copy(
                        update={"slide_index": slide_indices[pair_index]}
                    )
                findings.append(_finding_to_camel(finding))
        except Exception:
            logger.warning("findings: unreadable verification record, skipping")
    return findings


def _parse_record(raw: Optional[str]) -> Dict[str, Any]:
    """Parse a verification_record JSON string into a dict; {} on anything odd."""
    if not raw or not isinstance(raw, str):
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("verification_record: invalid JSON in row, treating as empty")
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _merge_verdict_slots(
    base: Optional[Dict[str, Any]],
    incoming: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """Merge ``{content_hash: verdict}`` dicts ONE LEVEL DEEPER than ``dict.update``.

    THE PER-HASH SLOT IS SHARED, AND THAT IS WHY THIS IS NOT A PLAIN UPDATE
    -----------------------------------------------------------------------
    Two independent producers write into ``record[content_hash]``:

    * the LLM judge, whose verdict is the flat payload the frontend requires —
      ``score``, ``rating``, ``explanation``, ``issues``, ``duration_ms``,
      ``error`` (``frontend/src/types/verification.ts``); and
    * the graph reviewer, whose payload is ``{VERDICT_KEY: {...}}``
      (``build_verification_record`` in ``src/domain/finding.py``).

    The read path assigns the WHOLE per-hash dict to ``slide["verification"]``,
    so both producers' keys have to survive in it.  A hash-level
    ``merged.update(incoming)`` replaced the whole slot, so a review write
    deleted the judge's ``rating`` and a judge write deleted ``tellr_review``
    (and every finding with it) — silently, and in whichever order the two
    arrived.  Merging the slot's keys instead makes the slot genuinely shared:
    each producer overwrites only what it actually emits.

    The nesting under VERDICT_KEY is deliberately NOT flattened: it is what keeps
    ``is_placeholder_record`` — which scans each verdict value for ``error is
    True`` — from reading a review as a placeholder.

    Within one hash the incoming keys win, which preserves the old
    last-writer-wins semantics per key (same HTML → same judge result).  A
    non-dict on either side is not merged, it is replaced, so a corrupt slot
    cannot make this raise.

    Returns a new dict; neither argument is mutated.
    """
    merged: Dict[str, Any] = dict(base or {})
    for content_hash, verdict in (incoming or {}).items():
        current = merged.get(content_hash)
        if isinstance(current, dict) and isinstance(verdict, dict):
            slot = dict(current)
            slot.update(verdict)
            merged[content_hash] = slot
        else:
            merged[content_hash] = verdict
    return merged


def _merge_verification_record(
    base_raw: Optional[str],
    incoming: Optional[Dict[str, Any]],
) -> Optional[str]:
    """Merge ``incoming`` ``{content_hash: verdict}`` entries into ``base_raw``.

    MERGE, never assign — this is load-bearing and unchanged from Task 7's
    semantics.  Entries at other content-hash keys survive, so editing a slide
    (new hash) and reverting it (old hash) still finds the original verdict; and
    two concurrent verification writes for the same slide cannot lose each
    other's work beyond a single key of a single hash's verdict.

    The merge runs one level deeper than the content hash — see
    :func:`_merge_verdict_slots` — because the per-hash slot is SHARED between
    the LLM judge's flat payload and the graph reviewer's ``VERDICT_KEY`` entry.

    ``base_raw`` is the record ATTRIBUTED TO THIS SLIDE by
    ``_attribute_slide_records`` — not simply whatever happened to be sitting on
    this position's row.  That distinction is the whole of the F2 fix; see that
    function's docstring.

    Returns:
        JSON string, or None when the result is empty (column stays NULL rather
        than holding ``"{}"``).
    """
    merged = _merge_verdict_slots(_parse_record(base_raw), incoming)
    return json.dumps(merged) if merged else None


class SlideAttribution(NamedTuple):
    """The per-slide state that FOLLOWED a slide to its new position.

    Both fields are raw column values (JSON strings or None), not parsed objects:
    they are carried from an old row to ``_upsert_slide_row`` untouched, and
    re-encoding them would be a chance to change them.

    Two fields, not one, because both answer the same question — "which slide does
    this belong to?" — and the answer must be the same for both.  When only the
    verification record was mapped, a shift moved the verdict and left the spec
    fragment behind on the position, where it then described a different slide.
    """

    verification_record: Optional[str]
    deck_spec_slide: Optional[str]


#: What a position with no attributable predecessor gets: nothing, in both fields.
#: Used as the ``.get`` default so a caller cannot accidentally read a missing
#: attribution as "leave whatever is there alone".
NO_ATTRIBUTION = SlideAttribution(verification_record=None, deck_spec_slide=None)


def _attribution_from(row: SessionSlide) -> SlideAttribution:
    """Everything that belongs to the SLIDE this row currently holds.

    One function, called by all three attribution passes, so a field can never be
    carried by one pass and dropped by another.
    """
    return SlideAttribution(
        verification_record=row.verification_record,
        deck_spec_slide=row.deck_spec_slide,
    )


def _attribute_slide_records(
    old_rows: List[SessionSlide],
    new_slides: List[Dict[str, Any]],
) -> Dict[int, SlideAttribution]:
    """Decide which existing row's per-slide state belongs to each NEW position.

    THE VERDICT-VS-POSITION PROBLEM (F2), AND HOW THIS RESOLVES IT
    --------------------------------------------------------------
    Two requirements pull in opposite directions:

    1. **Hash-keyed history must be preserved** (spec §5.2.4 / PRD §12.1): a
       verdict survives regeneration because entries are keyed by content hash,
       so editing a slide and reverting it finds the original verdict again.
       That argues for never dropping entries.

    2. **A reorder must not mis-attribute** (F2): if the previous occupant's
       record simply stays on the position's row, slide A's verdict ends up on
       slide B's row.  ``get_slide_deck`` resolves via
       ``.get(compute_slide_hash(row.html))``, so A's verdict reads back as None
       (user-visibly LOST) while B's row silently carries a stranded entry.

    They are reconciled by observing that **a verification record belongs to a
    SLIDE, not to a position.**  So instead of pruning entries (which would
    destroy the revert history) or leaving them put (which mis-attributes), this
    function re-attaches each whole record to the slide it belongs to, wherever
    that slide has moved to.  The record then travels intact, history and all.

    ``deck_spec_slide`` IS THE SAME PROBLEM AND TRAVELS THE SAME WAY
    ----------------------------------------------------------------
    A per-slide spec fragment is no more a property of a position than a verdict
    is, so it is attributed by the same three passes and returned in the same
    :class:`SlideAttribution` — one decision per slide, never two that can
    disagree.  Before this it was not mapped at all: a shift moved the verdict and
    left the fragment on the position, describing whichever slide had arrived
    there.  That was live behaviour, not a latent risk — ``graph/nodes.py``
    writes the column on every reviewed slide, so every graph-built deck carried
    fragments that any reorder, duplicate or insert mis-attributed.

    Note this only works because ``_upsert_slide_row`` writes the attributed
    fragment even when it is None on its full-identity path: "no fragment
    followed this slide" has to CLEAR the displaced occupant's fragment, not be
    read as "leave it alone".

    Attribution runs in three passes, most reliable evidence first.  Each old row
    can be claimed at most once, and a later pass may only claim a row no earlier
    pass took:

      1. **By ``slide_id``** — durable per-slide identity.  Survives content
         edits, so an edited slide keeps its own revert history.
      2. **By content hash** — for slides with no usable ``slide_id`` (legacy
         decks store ``slide_id: null`` widely).  Identical content is the same
         slide; this alone makes reorder correct for id-less decks.
      3. **By position** — last resort, and ONLY onto an old row that neither
         earlier pass claimed.  That "unclaimed" guard is precisely what stops
         the F1/F2 mis-attribution: on a reorder, old position 0's row has
         already been claimed by whichever new position now holds its slide, so
         pass 3 cannot hand it to the newcomer.  On a plain in-place edit
         nothing else claims it, so the slide keeps its history.

    Returns:
        ``{new_position: SlideAttribution}``.  Positions absent from the mapping
        have no attributable predecessor at all; read them through
        ``.get(position, NO_ATTRIBUTION)`` so the absence stays explicit.
    """
    from src.utils.slide_hash import compute_slide_hash

    claimed: set[int] = set()  # indices into old_rows
    result: Dict[int, SlideAttribution] = {}

    old_by_slide_id: Dict[str, List[int]] = {}
    old_by_hash: Dict[str, List[int]] = {}
    for idx, row in enumerate(old_rows):
        if row.slide_id:
            old_by_slide_id.setdefault(row.slide_id, []).append(idx)
        old_by_hash.setdefault(compute_slide_hash(row.html or ""), []).append(idx)

    old_by_position = {row.position: idx for idx, row in enumerate(old_rows)}

    new_hashes = [compute_slide_hash(s.get("html") or "") for s in new_slides]

    # Pass 1: durable slide_id. Ambiguous ids (the same slide_id on more than one
    # old row — possible via duplicate-slide flows) are skipped, not guessed.
    for position, slide in enumerate(new_slides):
        slide_id = slide.get("slide_id")
        if not slide_id:
            continue
        candidates = old_by_slide_id.get(slide_id) or []
        if len(candidates) == 1 and candidates[0] not in claimed:
            claimed.add(candidates[0])
            result[position] = _attribution_from(old_rows[candidates[0]])

    # Pass 2: identical content.
    for position, slide_hash in enumerate(new_hashes):
        if position in result:
            continue
        for idx in old_by_hash.get(slide_hash) or []:
            if idx not in claimed:
                claimed.add(idx)
                result[position] = _attribution_from(old_rows[idx])
                break

    # Pass 3: same position, but only if unclaimed (the in-place-edit case).
    for position in range(len(new_slides)):
        if position in result:
            continue
        idx = old_by_position.get(position)
        if idx is not None and idx not in claimed:
            claimed.add(idx)
            result[position] = _attribution_from(old_rows[idx])

    return result


def _upsert_slide_row(
    db: Session,
    owner_id: int,
    position: int,
    slide_dict: Dict[str, Any],
    *,
    now_dt: Optional[datetime],
    author_fallback: Optional[str] = None,
    verification: Optional[Dict[str, Any]] = None,
    base_record: Optional[str] = None,
    base_spec: Optional[str] = None,
    deck_spec_slide: Optional[Dict[str, Any]] = None,
    partial: bool = False,
    insert_only: bool = False,
) -> SessionSlide:
    """Insert or update THE session_slides row for ``(owner_id, position)``.

    This is the single writer of a session_slides row.  On UPDATE it rewrites the
    FULL identity field set — ``slide_id``, ``created_by``, ``created_at``
    included — so the row always describes the slide currently at *position*.

    Args:
        db: live SQLAlchemy session (caller owns the transaction).
        owner_id: ``deck_owner.id`` — the Integer FK to ``user_sessions.id``,
            never the string business key.
        position: 0-based slide position.
        slide_dict: the slide's fields (``html``, ``slide_id``, ``scripts``,
            ``created_by``, ``created_at``, ``modified_by``, ``modified_at``,
            ``speaker_notes``, ``speaker_notes_source``, ``talk_track``,
            ``talk_track_source``).  INSERT and the full-identity UPDATE write
            each text ``or None`` and keep its source only when it is non-empty.
        now_dt: naive-UTC timestamp to use when the slide carries none.  Pass None
            to leave the timestamp NULL instead — the backfill does this, because
            fabricating "now" for a historical slide would misreport when it was
            authored.
        author_fallback: used for ``created_by``/``modified_by`` when the slide
            dict omits them.  DELIBERATE DIVERGENCE, do not "harmonise": a live
            write (save_slide_deck) knows who is writing and passes
            ``modified_by`` here, while the backfill has no writer identity and
            passes None so the columns stay NULL.
        verification: ``{content_hash: verdict}`` entries to merge in (e.g. from a
            save point's verification_map).
        base_record: the verification_record JSON this slide is entitled to,
            as decided by ``_attribute_slide_records`` — the record that FOLLOWED
            THE SLIDE here, which is not necessarily the one already sitting on
            this position's row.  Callers that mutate deck order MUST pass this;
            omitting it means "this slide brings no prior record".
        base_spec: the ``deck_spec_slide`` JSON this slide is entitled to, from the
            same attribution decision as ``base_record`` — a RAW column string,
            not a parsed fragment.  On the full-identity path it is written even
            when None, because "no fragment followed this slide" must CLEAR the
            fragment the position's previous occupant left behind; a caller that
            mutates deck order and omits it silently keeps the stale one.
            ``deck_spec_slide`` wins over it when both are supplied.
        deck_spec_slide: parsed spec fragment to store, or None.
        partial: PARTIAL-UPDATE MODE, used only by ``SlideWriter.write_slide``.
            When True:
              * ``verification=None`` means "leave the record unchanged";
              * ``base_record`` is ignored (the row's own record is the base);
              * ``deck_spec_slide=None`` means "leave unchanged";
              * absent ``slide_id``/``created_by``/``modified_by`` keys leave the
                existing values intact instead of clearing them;
              * an absent/None ``speaker_notes`` leaves the notes unchanged, ``""``
                clears them, and a non-user write never replaces notes whose
                ``speaker_notes_source`` is ``"user"``; ``talk_track`` follows the
                same rules on its own (user-wins is per field).
            PR3 relies on these semantics (a reviewer rewrites HTML without
            touching the verdict; the foreman attaches a spec fragment without
            disturbing verification).
        insert_only: the caller has already established that no row exists at
            ``(owner_id, position)``, so skip the existence SELECT and INSERT.
            Used by the row-per-slide backfill, which knows it from its own
            guard; that SELECT was a round trip per slide on ~57k slides at
            startup.  If the claim is wrong the composite primary key rejects
            the INSERT at flush — a loud IntegrityError, never a silent overwrite.

    Returns:
        The inserted or updated SessionSlide row.
    """
    html = slide_dict.get("html") or ""
    scripts = slide_dict.get("scripts") or ""

    created_at = _to_naive_utc(slide_dict.get("created_at")) or now_dt
    modified_at = _to_naive_utc(slide_dict.get("modified_at")) or now_dt

    created_by = slide_dict.get("created_by") or author_fallback
    modified_by = slide_dict.get("modified_by") or author_fallback
    slide_id = slide_dict.get("slide_id")
    notes = slide_dict.get("speaker_notes")
    source = slide_dict.get("speaker_notes_source")
    talk = slide_dict.get("talk_track")
    talk_source = slide_dict.get("talk_track_source")

    spec_json = json.dumps(deck_spec_slide) if deck_spec_slide is not None else None

    existing = None if insert_only else (
        db.query(SessionSlide)
        .filter(
            and_(
                SessionSlide.session_id == owner_id,
                SessionSlide.position == position,
            )
        )
        .one_or_none()
    )

    if existing is not None:
        existing.html = html
        existing.scripts = scripts
        existing.modified_at = modified_at

        if partial:
            # SlideWriter semantics: only overwrite what the caller supplied.
            if slide_id is not None:
                existing.slide_id = slide_id
            if created_by:
                existing.created_by = created_by
            if modified_by:
                existing.modified_by = modified_by
            if verification is not None:
                existing.verification_record = _merge_verification_record(
                    existing.verification_record, verification
                )
            if spec_json is not None:
                existing.deck_spec_slide = spec_json
            for field in ("speaker_notes", "talk_track"):
                text_value = slide_dict.get(field)
                src = slide_dict.get(f"{field}_source")
                if text_value is not None and not (
                    getattr(existing, f"{field}_source") == "user" and src != "user"
                ):
                    setattr(existing, field, text_value or None)
                    setattr(
                        existing,
                        f"{field}_source",
                        (src or "model") if text_value else None,
                    )
        else:
            # Full-identity rewrite: the row describes the slide now at this
            # position, so identity AND the verification record move with the
            # slide (F1/F2) rather than staying behind with the position.
            existing.slide_id = slide_id
            existing.created_by = created_by
            existing.created_at = created_at
            existing.modified_by = modified_by
            existing.verification_record = _merge_verification_record(
                base_record, verification
            )
            # UNCONDITIONAL, unlike the partial branch above: this row now
            # describes a different slide, so an attributed None means "this slide
            # brought no fragment" and MUST clear the previous occupant's.
            # Treating None as "leave unchanged" here is precisely how a shift
            # stranded a fragment on the slide that replaced its owner.
            existing.deck_spec_slide = spec_json if spec_json is not None else base_spec
            existing.speaker_notes = notes or None
            existing.speaker_notes_source = source if notes else None
            existing.talk_track = talk or None
            existing.talk_track_source = talk_source if talk else None
        return existing

    # INSERT.  id is a fresh uuid4, NOT slide_id: `id` is String(64) UNIQUE
    # globally, and two sessions' decks can legitimately carry the same slide_id
    # (duplicate-slide and restore flows), which would abort the write.
    row = SessionSlide(
        session_id=owner_id,
        position=position,
        id=str(uuid.uuid4()),
        html=html,
        slide_id=slide_id,
        scripts=scripts,
        speaker_notes=notes or None,
        speaker_notes_source=source if notes else None,
        talk_track=talk or None,
        talk_track_source=talk_source if talk else None,
        created_by=created_by,
        created_at=created_at,
        modified_by=modified_by,
        modified_at=modified_at,
        verification_record=_merge_verification_record(base_record, verification),
        deck_spec_slide=spec_json if spec_json is not None else base_spec,
    )
    db.add(row)
    return row


def _prune_slide_rows_beyond(db: Session, owner_id: int, slide_count: int) -> int:
    """Delete orphan session_slides rows at ``position >= slide_count``.

    THE single orphan-prune strategy.  Before this there were three (bulk
    ``delete(synchronize_session=False)`` in the dual-write and backfill,
    per-row ``db.delete()`` in restore, none at all in SlideWriter) — F12.

    Per-row ``db.delete()`` is used deliberately: existing unit-test mocks in
    ``tests/unit/test_save_points.py`` count ``query.delete()`` invocations via
    ``side_effect``, and restore_version's newer-version / newer-message deletes
    consume that sequence.  A bulk delete here would steal one of those values.
    Row counts per deck are small (tens), so the cost is immaterial.

    Must run in the SAME transaction as the writes: a shorter deck otherwise
    leaves phantom rows that the read path serves as extra slides, and PR3's
    releasable_positions predicate waits forever on positions no builder fills.

    Returns:
        Number of rows deleted.
    """
    orphans = (
        db.query(SessionSlide)
        .filter(
            and_(
                SessionSlide.session_id == owner_id,
                SessionSlide.position >= slide_count,
            )
        )
        .all()
    )
    for orphan in orphans:
        db.delete(orphan)
    return len(orphans)


def _rewrite_slide_rows(
    db: Session,
    owner_id: int,
    slides: List[Dict[str, Any]],
    *,
    now_dt: Optional[datetime],
    author_fallback: Optional[str],
    attribution: Optional[Dict[int, SlideAttribution]] = None,
    incoming: Optional[Dict[int, Dict[str, Any]]] = None,
) -> None:
    """THE per-slide rewrite of a whole deck: one copy, so its callers cannot diverge.

    ``save_slide_deck``, ``restore_version`` and :func:`_lay_out_slide_rows` all
    rewrite every row of a deck through here.  ``_lay_out_slide_rows`` is the
    exact-map shift behind ``SlideWriter.apply_slide_layout`` (and so its
    ``insert_pending_slides`` special case) and, through :func:`_splice_slide_rows`,
    the manual ``SessionManager.insert_slide``.  Hand-copied versions of this
    block once drifted apart, and a reorder then attached slide identity and
    verdicts to the wrong slide.

    Steps, in this order:

    1. **Attribution, before any write.**  Unless the caller passes the exact
       ``attribution`` map, the current rows are read and attributed to the new
       positions by ``_attribute_slide_records`` (slide_id, then content hash, then
       unclaimed position).  It must run before the first upsert, because the
       upsert rewrites those ORM rows in place.  A caller that already knows which
       old row moves where (the graph's shift) passes the map and skips the
       heuristic, which could only be wrong there.
    2. **``_upsert_slide_row`` on the full-identity path for every position**, with
       the attributed record and spec fragment as its base, and ``incoming[position]``
       (``{content_hash: verdict}``) merged in.
    3. **``_prune_slide_rows_beyond``** the new slide count.

    Args:
        db: live SQLAlchemy session.  The caller owns the transaction; nothing
            here commits or relies on an implicit flush.
        owner_id: ``deck_owner.id``.
        slides: the deck's slide dicts in position order.
        now_dt: timestamp for a slide that carries none, or None to leave it NULL.
        author_fallback: author for a slide that names none, or None to leave it
            NULL.  See ``_upsert_slide_row`` for why callers differ.
        attribution: ``{new_position: SlideAttribution}``, or None to compute it.
            A position absent from the map brings no prior record or fragment.
        incoming: ``{position: {content_hash: verdict}}`` to merge per position.
    """
    if attribution is None:
        old_rows = (
            db.query(SessionSlide)
            .filter(SessionSlide.session_id == owner_id)
            .order_by(SessionSlide.position)
            .all()
        )
        attribution = _attribute_slide_records(old_rows, slides)
    incoming = incoming or {}

    for position, slide_dict in enumerate(slides):
        attributed = attribution.get(position, NO_ATTRIBUTION)
        _upsert_slide_row(
            db,
            owner_id,
            position,
            slide_dict,
            now_dt=now_dt,
            author_fallback=author_fallback,
            verification=incoming.get(position),
            base_record=attributed.verification_record,
            # Both halves of the attribution, or the spec fragment stays on the
            # position while the verdict moves.
            base_spec=attributed.deck_spec_slide,
        )

    _prune_slide_rows_beyond(db, owner_id, len(slides))


#: How long a turn's processing lock (``UserSession.is_processing``) counts as
#: live.  ``acquire_session_lock``'s default and the manual insert's busy check
#: (``SessionManager.insert_slide``) both read it, so the two cannot drift.  Module
#: level, above ``SessionManager``: a default value is evaluated at ``def`` time.
SESSION_LOCK_TIMEOUT_SECONDS = 300


class SlideRowsChangedError(RuntimeError):
    """The committed rows are not the rows the caller planned against."""


class DeckBusyError(RuntimeError):
    """A turn holds another session of this deck, so its rows must not shift now.

    Raised by :meth:`SessionManager.insert_slide` when the deck owner's session,
    or any contributor session of the deck other than the requester, holds a
    live processing lock (younger than :data:`SESSION_LOCK_TIMEOUT_SECONDS`).
    """


def _snapshot_row(row: SessionSlide) -> Dict[str, Any]:
    """The slide a row holds, as the plain dict ``_upsert_slide_row`` writes back.

    Raw column values (never display names or re-parsed timestamps), so a slide
    moved to another position is rewritten with exactly what it had.  The
    verification record and spec fragment travel separately, as its
    ``SlideAttribution``.
    """
    return {
        "html": row.html,
        "scripts": row.scripts,
        "speaker_notes": row.speaker_notes,
        "speaker_notes_source": row.speaker_notes_source,
        "talk_track": row.talk_track,
        "talk_track_source": row.talk_track_source,
        "slide_id": row.slide_id,
        "created_by": row.created_by,
        "created_at": row.created_at,
        "modified_by": row.modified_by,
        "modified_at": row.modified_at,
    }


def _splice_slide_rows(
    db: Session,
    owner_id: int,
    old_rows: List[SessionSlide],
    new_slides: Mapping[int, Tuple[Dict[str, Any], Dict[str, Any]]],
) -> None:
    """Splice new slides in among a deck's rows, in order: the in-order wrapper.

    The manual ``SessionManager.insert_slide``'s shift.  It only builds the
    in-order layout and hands it to :func:`_lay_out_slide_rows`, THE shift
    primitive, which the graph's ``SlideWriter.apply_slide_layout`` (and so its
    ``insert_pending_slides`` special case) calls directly — so there is one
    shift primitive and one row writer.

    1. ``len(old_rows) + len(new_slides)`` positions are laid out: position ``i``
       holds ``new_slides[i]``'s slide when ``i`` is a key, otherwise the next old
       row in order.
    2. :func:`_lay_out_slide_rows` snapshots and attributes every old row BEFORE
       any write and rewrites every position with that exact map, never the
       attribution heuristic, and with ``now_dt=None`` / ``author_fallback=None``,
       so a moved row with a NULL author or timestamp stays NULL and no moved row
       gets a fresh ``modified_at``.

    Args:
        db: live SQLAlchemy session; the caller owns the transaction.
        owner_id: ``deck_owner.id``.
        old_rows: the deck's current rows, in position order.
        new_slides: ``{new_index: (slide_dict, incoming_record)}``.  The slide dict
            carries its own ``slide_id``, authorship and timestamps; the record is
            ``{content_hash: verdict}`` merged onto the new row (``{}`` for none).

    Raises:
        ValueError: a new index is outside ``range(len(old_rows) + len(new_slides))``.
            Raised before anything is written.
    """
    new_count = len(old_rows) + len(new_slides)
    outside = sorted(index for index in new_slides if not 0 <= index < new_count)
    if outside:
        raise ValueError(
            f"new slide indices {outside} are outside the shifted deck's "
            f"{new_count} positions"
        )

    layout = []
    old_index = 0
    for new_index in range(new_count):
        if new_index in new_slides:
            layout.append(None)
        else:
            layout.append(old_index)
            old_index += 1
    _lay_out_slide_rows(db, owner_id, old_rows, layout, new_slides)


def _lay_out_slide_rows(
    db: Session,
    owner_id: int,
    old_rows: List[SessionSlide],
    layout: Sequence[Optional[int]],
    new_slides: Mapping[int, Tuple[Dict[str, Any], Dict[str, Any]]],
) -> None:
    """THE shift primitive: lay a deck's rows out in any order, with the EXACT map.

    ``layout[i]`` is the INDEX into ``old_rows`` (position order) whose row lands
    at new index ``i``, or ``None`` for a new slide, whose
    ``(slide_dict, incoming_record)`` is ``new_slides[i]``.  An old index may
    appear at most once; one that is absent is deleted (pruned, with its record
    and spec fragment).  Every exact-map writer goes through here:
    ``SlideWriter.apply_slide_layout`` (the graph's operations layout, and its
    ``insert_pending_slides`` special case) directly, and the manual
    ``SessionManager.insert_slide`` through :func:`_splice_slide_rows`, the
    in-order wrapper.

    1. Every old row is snapshotted (:func:`_snapshot_row`) and attributed
       (:func:`_attribution_from`) BEFORE any write: ``_upsert_slide_row``
       rewrites those ORM rows in place.
    2. Every position is rewritten through ``_rewrite_slide_rows`` with that exact
       map, never the attribution heuristic, and with ``now_dt=None`` /
       ``author_fallback=None``, so a moved row with a NULL author or timestamp
       stays NULL and no moved row gets a fresh ``modified_at``.
    3. Rows beyond ``len(layout)`` are pruned (inside ``_rewrite_slide_rows``).

    Raises:
        ValueError: the layout is malformed (an old index repeated or outside
            ``range(len(old_rows))``, or ``new_slides`` keys that are not exactly
            the ``None`` indices).  Raised before anything is written.
    """
    layout = list(layout)
    old_count = len(old_rows)
    kept = [index for index in layout if index is not None]
    bad = sorted({index for index in kept if not 0 <= index < old_count})
    if bad:
        raise ValueError(f"layout names old rows {bad} outside range({old_count})")
    if len(set(kept)) != len(kept):
        raise ValueError(f"layout names an old row more than once: {layout}")
    new_positions = {i for i, index in enumerate(layout) if index is None}
    if set(new_slides) != new_positions:
        raise ValueError(
            f"new_slides keys {sorted(new_slides)} are not the layout's new "
            f"positions {sorted(new_positions)}"
        )

    # 1. Snapshots and attributions from the ORM rows BEFORE any write.
    snapshots = [_snapshot_row(row) for row in old_rows]
    attributions = [_attribution_from(row) for row in old_rows]

    slides: List[Dict[str, Any]] = []
    attribution: Dict[int, SlideAttribution] = {}
    incoming: Dict[int, Dict[str, Any]] = {}
    for new_index, old_index in enumerate(layout):
        if old_index is None:
            slide_dict, record = new_slides[new_index]
            slides.append(slide_dict)
            incoming[new_index] = record
        else:
            slides.append(snapshots[old_index])
            attribution[new_index] = attributions[old_index]

    # 2-3. THE whole-deck rewrite, with the exact map, then the prune.
    _rewrite_slide_rows(
        db,
        owner_id,
        slides,
        now_dt=None,
        author_fallback=None,
        attribution=attribution,
        incoming=incoming,
    )


def earliest_user_message(db: Session, session_pk: int) -> Optional[SessionMessage]:
    """The session's earliest ``role='user'`` row.

    THE one copy of this rule (#317).  Earliest means ``created_at``, then
    ``id``.  ``role`` only, never ``message_type``: the live paths write
    different types for one user turn (``user_input`` on SSE, ``user_query`` on
    the async route and MCP, ``chat`` on the tour), and the row a clear or a
    message delete keeps is re-typed ``engine_mode_marker`` but is still this
    row.

    Callers: ``ChatService.clear_context`` and ``ChatService.delete_message``
    (the row they keep).  The engine is no longer read off this row; it is the
    deck's ``deck_mode`` column.

    ``session_pk`` is ``UserSession.id`` (the integer key), not the string id.
    """
    return (
        db.query(SessionMessage)
        .filter(
            SessionMessage.session_id == session_pk,
            SessionMessage.role == "user",
        )
        .order_by(SessionMessage.created_at.asc(), SessionMessage.id.asc())
        .first()
    )


class SessionNotFoundError(Exception):
    """Raised when a session is not found."""

    pass


class DeckModeLockedError(Exception):
    """A message asked for a Deck Mode other than the one its deck is locked to.

    Raised by ``SessionManager.add_user_message`` before anything is written, so
    the message is not saved.  ``deck_mode`` is the STORED mode (the deck owner's
    column), which the route reports back to the caller.
    """

    def __init__(self, deck_mode: str):
        self.deck_mode = deck_mode
        super().__init__(f"This deck's Deck Mode is locked to {deck_mode!r}")


class GenerationRefusedError(Exception):
    """An Agent deck's Enter was refused before its snapshot was taken.

    Raised by ``SessionManager.begin_generation`` before anything is written.
    ``reason`` is :attr:`RESTORE_PENDING` (a failed restore is pending on the
    deck) or :attr:`ARC_REVIEW_IN_FLIGHT` (the arc-review sweeper holds a live
    claim on it), which the route maps to its 409 copy; or
    :attr:`GENERATION_IN_FLIGHT` (another request's generation is live on the
    deck), which it answers 423 "Session is locked by" ``holder``.
    """

    RESTORE_PENDING = "restore_pending"
    ARC_REVIEW_IN_FLIGHT = "arc_review_in_flight"
    GENERATION_IN_FLIGHT = "generation_in_flight"

    def __init__(self, reason: str, *, holder: Optional[str] = None):
        self.reason = reason
        #: GENERATION_IN_FLIGHT only: the live generation's sender (``created_by``).
        self.holder = holder
        super().__init__(f"Generation refused: {reason}")


class MessageNotFoundError(Exception):
    """A message id is not a deletable message of the session.

    One error for every case (absent, another session's, not a user message,
    the hidden engine-mode marker), so the route's 404 is no oracle for ids in
    other sessions.
    """


class SessionAccessDeniedError(Exception):
    """Raised when the current user lacks permission on a session."""

    def __init__(
        self,
        message: str = "You don't have permission to access this session",
    ):
        self.message = message
        super().__init__(message)


class VersionConflictError(Exception):
    """Raised when a write is rejected due to stale deck version."""

    def __init__(self, current_version: int, expected_version: int):
        self.current_version = current_version
        self.expected_version = expected_version
        super().__init__(
            f"Version conflict: expected {expected_version}, current is {current_version}"
        )


def _restore_response_deck(deck_dict: Dict[str, Any], session_id: str) -> Dict[str, Any]:
    """The restored deck as the client receives it: a copy rendered as ``get_version``
    renders a preview of the same save point.

    Page tokens, then ``{{image:ID}}``, then ``{{ds-asset:ID}}`` scoped to the
    session's active design system.  The client renders this response directly,
    with no refetch, so a handle left here would show as a broken image.  The
    slides are copied first, so the stored rows and the snapshot keep their tokens
    and handles.

    Called AFTER the restore's transaction has committed, in a session of its own:
    the reads here (the session's design system, the asset bytes) must not share
    the restore's write transaction.  A failed read must not undo a restore that
    has been written either: the response then carries the page numbers alone, and
    the handles resolve on the next read.
    """
    from src.api.services.chat_service import resolve_active_design_system_id
    from src.utils.ds_asset_utils import substitute_deck_dict_ds_assets
    from src.utils.handle_memory import strip_deck_handle_memory
    from src.utils.image_utils import substitute_deck_dict_images
    from src.utils.slide_number_tokens import substitute_deck_slide_numbers

    def _copy() -> Dict[str, Any]:
        out = dict(deck_dict)
        if isinstance(out.get("slides"), list):
            out["slides"] = [dict(s) if isinstance(s, dict) else s for s in out["slides"]]
        # The handles a slide's saves dropped are the server's alone (handle_memory).
        return strip_deck_handle_memory(substitute_deck_slide_numbers(out))

    out = _copy()
    try:
        design_system_id = resolve_active_design_system_id(session_id)
        with get_db_session() as db:
            substitute_deck_dict_images(out, db)
            substitute_deck_dict_ds_assets(out, db, design_system_id=design_system_id)
    except Exception:
        logger.warning(
            "Could not resolve images for the restore response", exc_info=True
        )
        return _copy()
    return out


def resolve_streamed_ds_assets(session_id: Optional[str], htmls: Sequence[str]) -> List[str]:
    """``{{ds-asset:ID}}`` handles in slides shipped mid-build, resolved as REST reads resolve them.

    For ``slide_ready`` (the foreman's release) and ``/chat/poll``.  The caller has
    already rendered the page tokens: page tokens first, then assets, the REST
    readers' order.  Assets are scoped to the session's active design system
    (``resolve_active_design_system_id``), so a foreign or unknown handle stays in
    place and no design system means nothing resolves.  Every slide of the batch is
    served by ONE asset read.  The output is base64 ``data:`` URIs, so a streamed
    slide grows by its assets' bytes exactly as a REST read of it does.

    HTML with no handle (an old deck, a deck with no design system) comes back
    unchanged and costs no read at all.  It never raises: on any failure the slides
    ship with their handles and the COMPLETE refetch resolves them, as before,
    because streaming is a side channel.  Nothing is kept between calls, so every
    worker resolves from the database alike.
    """
    htmls = list(htmls)
    if not any(html and "{{ds-asset:" in html for html in htmls):
        return htmls
    try:
        from src.api.services.chat_service import resolve_active_design_system_id
        from src.utils.ds_asset_utils import substitute_ds_assets_in_many

        design_system_id = resolve_active_design_system_id(session_id)
        with get_db_session() as db:
            return substitute_ds_assets_in_many(
                htmls, db, design_system_id=design_system_id
            )
    except Exception:
        logger.warning("Could not resolve brand assets for streamed slides", exc_info=True)
        return htmls


class SessionManager:
    """Manager for database-backed session operations.

    Provides CRUD operations for sessions with support for:
    - Multi-user session isolation
    - Session expiration and cleanup
    - Slide deck persistence
    - Message history storage
    """

    def __init__(self, session_ttl_hours: int = 24):
        """Initialize session manager.

        Args:
            session_ttl_hours: Hours after which inactive sessions expire
        """
        self.session_ttl_hours = session_ttl_hours

    def create_session(
        self,
        user_id: Optional[str] = None,
        title: Optional[str] = None,
        session_id: Optional[str] = None,
        created_by: Optional[str] = None,
        agent_config: Optional[Dict[str, Any]] = None,
        graph_capable: bool = False,
        deck_mode: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create a new session.

        Args:
            user_id: Legacy user identifier (kept for backward compat)
            title: Optional session title
            session_id: Optional session ID (if not provided, one is generated)
            created_by: Username of the authenticated user creating the session
            agent_config: Optional agent configuration JSON (tools, style, prompts).
                Normalized through the shared persistence serializer before storage
                (see below), so a caller cannot persist a config that carries BOTH
                style authorities.
            graph_capable: Whether this explicit root pins the active graph release.
            deck_mode: Stored Deck Mode (``"agent"``, ``"legacy"`` or None = not
                chosen).  Pin rule: ``"legacy"`` is never pinned whatever
                ``graph_capable`` says, ``"agent"`` is always pinned, None
                follows ``graph_capable``.  Ignored for an existing row.

        Returns:
            Dictionary with session info including session_id

        Raises:
            ValueError: If ``deck_mode`` is neither None nor in ``DECK_MODES``.
        """
        if deck_mode is not None and deck_mode not in DECK_MODES:
            raise ValueError(f"Unknown deck_mode: {deck_mode!r}")
        # This method takes a RAW DICT and used to assign it straight to the ORM row,
        # which made it a live bypass of style-source exclusivity: a caller passing
        # both slide_style_id and design_system_id had both stored, and generation
        # then silently applied design-system precedence — a row disagreeing with
        # the deck it produced. Normalizing here (rather than at each of this
        # method's several callers) keeps the single-chokepoint shape.
        agent_config = normalize_agent_config_dict(agent_config)
        if session_id is None:
            session_id = secrets.token_urlsafe(32)

        with get_db_session() as db:
            # Idempotent: return existing session if ID already taken
            existing = (
                db.query(UserSession)
                .filter(UserSession.session_id == session_id)
                .first()
            )
            if existing:
                graph_version = get_conversation_graph_version(db, existing)
                return {
                    "session_id": existing.session_id,
                    "user_id": existing.user_id,
                    "created_by": existing.created_by,
                    "title": existing.title,
                    "created_at": existing.created_at.isoformat(),
                    "deck_mode": existing.deck_mode,
                    "graph_version": graph_version.graph_version,
                    "active_graph_version": graph_version.active_graph_version,
                    "is_older_than_active": graph_version.is_older_than_active,
                }

            if deck_mode == DECK_MODE_LEGACY:
                pin_graph = False
            elif deck_mode == DECK_MODE_AGENT:
                pin_graph = True
            else:
                pin_graph = graph_capable
            graph_release_id = None
            if pin_graph:
                graph_release_id = lock_active_graph_release(db).release_id

            session = UserSession(
                session_id=session_id,
                user_id=user_id,
                created_by=created_by,
                title=title or f"Session {datetime.utcnow().strftime('%Y-%m-%d %H:%M')}",
                agent_config=agent_config,
                graph_release_id=graph_release_id,
                deck_mode=deck_mode,
            )
            db.add(session)
            db.flush()

            logger.info(
                "Created new session",
                extra={
                    "session_id": session_id,
                    "created_by": created_by,
                },
            )

            graph_version = get_conversation_graph_version(db, session)
            return {
                "session_id": session_id,
                "user_id": user_id,
                "created_by": created_by,
                "title": session.title,
                "created_at": session.created_at.isoformat(),
                "deck_mode": session.deck_mode,
                "graph_version": graph_version.graph_version,
                "active_graph_version": graph_version.active_graph_version,
                "is_older_than_active": graph_version.is_older_than_active,
            }

    def get_session(self, session_id: str) -> Dict[str, Any]:
        """Get session by ID.

        Args:
            session_id: Session identifier

        Returns:
            Session information dictionary

        Raises:
            SessionNotFoundError: If session doesn't exist
        """
        with get_db_session() as db:
            session = self._get_session_or_raise(db, session_id)

            # Resolve parent session and shared slide deck for contributor sessions
            parent_session_id_str = None
            deck_owner = session
            if session.parent_session_id:
                parent = db.query(UserSession).filter(
                    UserSession.id == session.parent_session_id
                ).first()
                parent_session_id_str = parent.session_id if parent else None
                if parent:
                    deck_owner = parent

            message_count = (
                db.query(func.count(SessionMessage.id))
                .filter(SessionMessage.session_id == session.id)
                .scalar()
                or 0
            )
            graph_version = get_conversation_graph_version(db, session)

            return {
                "id": session.id,
                "session_id": session.session_id,
                "user_id": session.user_id,
                "created_by": session.created_by,
                "title": session.title,
                "created_at": session.created_at.isoformat(),
                "last_activity": session.last_activity.isoformat(),
                "genie_conversation_id": session.genie_conversation_id,
                "experiment_id": session.experiment_id,
                "experiment_url": self._build_experiment_url(session.experiment_id),
                "agent_config": session.agent_config,
                "message_count": message_count,
                "has_slide_deck": deck_owner.slide_deck is not None,
                "google_slides_url": deck_owner.google_slides_url,
                "google_slides_presentation_id": deck_owner.google_slides_presentation_id,
                "is_contributor_session": session.is_contributor_session,
                "parent_session_id": parent_session_id_str,
                "parent_session_internal_id": session.parent_session_id,
                "global_permission": deck_owner.global_permission,
                "deck_mode": deck_owner.deck_mode,
                "graph_version": graph_version.graph_version,
                "active_graph_version": graph_version.active_graph_version,
                "is_older_than_active": graph_version.is_older_than_active,
            }

    def get_or_create_contributor_session(
        self,
        parent_session_id: str,
        created_by: str,
    ) -> Dict[str, Any]:
        """Get or create a contributor session for a user on a shared presentation.

        Contributor sessions share the parent's slide deck but have their own
        private chat history. Idempotent: returns existing session if one exists.

        Args:
            parent_session_id: The owner's session_id (string)
            created_by: Username of the contributor

        Returns:
            Contributor session info dictionary

        Raises:
            SessionNotFoundError: If parent session doesn't exist
        """
        with get_db_session() as db:
            parent = self._get_session_or_raise(db, parent_session_id)

            # Don't allow contributor sessions on other contributor sessions
            if parent.is_contributor_session:
                raise ValueError("Cannot create contributor session on another contributor session")

            # Check for existing contributor session
            existing = (
                db.query(UserSession)
                .filter(
                    UserSession.parent_session_id == parent.id,
                    UserSession.created_by == created_by,
                )
                .first()
            )
            if existing:
                return {
                    "session_id": existing.session_id,
                    "created_by": existing.created_by,
                    "title": parent.title,
                    "parent_session_id": parent.session_id,
                    "is_contributor_session": True,
                    "created_at": existing.created_at.isoformat(),
                }

            # A legacy deck never uses a Graph Release, so its new contributor is
            # unpinned (spec §5.5).  An unlocked deck may still lock agent, so its
            # contributor is pinned as today; a later legacy lock clears that pin.
            #
            # Re-read deck_mode under a row lock (FOR SHARE) so this creation and
            # a concurrent Deck Mode lock (add_user_message's UPDATE of this row)
            # serialise in either order: if the lock committed first we read
            # 'legacy' and stay unpinned; if we lock first, the lock's pin clear
            # waits for our commit and then sees (and clears) this contributor.
            # Without it, a legacy lock committing between the plain read above
            # and our insert leaves a pinned contributor on a legacy deck.  Taken
            # BEFORE the release lock, so the lock order is parent -> release, as
            # on the agent-lock path.  (SQLite renders no FOR SHARE.)
            db.refresh(parent, attribute_names=["deck_mode"], with_for_update={"read": True})
            graph_release_id = None
            if parent.deck_mode != DECK_MODE_LEGACY:
                graph_release_id = lock_active_graph_release(db).release_id
            contributor = UserSession(
                session_id=secrets.token_urlsafe(32),
                created_by=created_by,
                title=parent.title,
                parent_session_id=parent.id,
                graph_release_id=graph_release_id,
            )
            db.add(contributor)
            db.flush()

            logger.info(
                "Created contributor session",
                extra={
                    "contributor_session_id": contributor.session_id,
                    "parent_session_id": parent_session_id,
                    "created_by": created_by,
                },
            )

            return {
                "session_id": contributor.session_id,
                "created_by": created_by,
                "title": parent.title,
                "parent_session_id": parent.session_id,
                "is_contributor_session": True,
                "created_at": contributor.created_at.isoformat(),
            }

    def _get_deck_owner_session(self, db: Session, session: UserSession) -> UserSession:
        """Resolve the session that owns the slide deck.

        For root sessions, returns the session itself.
        For contributor sessions, follows parent_session_id to the owner.

        Args:
            db: Database session
            session: The session to resolve

        Returns:
            The root session that owns the slide deck
        """
        if not session.is_contributor_session:
            return session
        parent = db.query(UserSession).filter(
            UserSession.id == session.parent_session_id
        ).first()
        if not parent:
            raise SessionNotFoundError(
                f"Parent session not found for contributor session {session.session_id}"
            )
        return parent

    def _require_deck_permission(
        self,
        db: Session,
        session: UserSession,
        min_permission: PermissionLevel,
    ) -> PermissionLevel:
        """Require the current user has deck permission on a loaded session row."""
        from src.core.permission_context import get_permission_context
        from src.services.permission_service import PERMISSION_PRIORITY, get_permission_service

        perm_ctx = get_permission_context()
        perm_service = get_permission_service()
        perm = perm_service.get_deck_permission(
            db,
            session.id,
            user_id=perm_ctx.user_id if perm_ctx else None,
            user_name=perm_ctx.user_name if perm_ctx else None,
            group_ids=perm_ctx.group_ids if perm_ctx else None,
        )
        if perm is None:
            raise SessionAccessDeniedError()
        if PERMISSION_PRIORITY[perm] < PERMISSION_PRIORITY[min_permission]:
            raise SessionAccessDeniedError(
                f"This action requires {min_permission.value} permission"
            )
        return perm

    def list_sessions(
        self,
        created_by: Optional[str] = None,
        user_id: Optional[str] = None,
        limit: int = 50,
        deck_only: bool = False,
    ) -> List[Dict[str, Any]]:
        """List sessions, optionally filtered by creator.

        Args:
            created_by: Filter sessions to those created by this username
            user_id: Legacy user filter (kept for backward compat)
            limit: Maximum number of sessions to return
            deck_only: When True, return only root sessions that have a slide deck

        Returns:
            List of session info dictionaries
        """
        with get_db_session() as db:
            message_count_subq = (
                db.query(
                    SessionMessage.session_id.label("session_id"),
                    func.count(SessionMessage.id).label("message_count"),
                )
                .group_by(SessionMessage.session_id)
                .subquery()
            )

            if deck_only:
                query = db.query(UserSession).filter(
                    UserSession.slide_deck.has(),
                    UserSession.parent_session_id.is_(None),  # Exclude contributor sessions
                )
            else:
                # Include sessions with a slide deck (e.g. duplicated decks) even when
                # they have no chat messages yet; also include chat-only sessions.
                query = db.query(UserSession).filter(
                    or_(
                        UserSession.messages.any(),
                        UserSession.slide_deck.has(),
                    ),
                    UserSession.parent_session_id.is_(None),  # Exclude contributor sessions
                )

            if created_by:
                query = query.filter(UserSession.created_by == created_by)
            elif user_id:
                query = query.filter(UserSession.user_id == user_id)

            sessions = (
                query.outerjoin(
                    message_count_subq,
                    UserSession.id == message_count_subq.c.session_id,
                )
                .with_entities(
                    UserSession,
                    func.coalesce(message_count_subq.c.message_count, 0).label(
                        "message_count"
                    ),
                )
                .options(joinedload(UserSession.slide_deck))
                .order_by(UserSession.last_activity.desc())
                .limit(limit)
                .all()
            )
            graph_versions = get_conversation_graph_versions(
                db, [session for session, _message_count in sessions]
            )

            return [
                {
                    "session_id": s.session_id,
                    "user_id": s.user_id,
                    "created_by": s.created_by,
                    "title": s.title,
                    "created_at": s.created_at.isoformat(),
                    "last_activity": s.last_activity.isoformat(),
                    "message_count": int(message_count),
                    "has_slide_deck": s.slide_deck is not None,
                    "slide_count": s.slide_deck.slide_count if s.slide_deck is not None else 0,
                    "global_permission": s.global_permission,
                    "graph_version": graph_versions[s.id].graph_version,
                    "active_graph_version": graph_versions[s.id].active_graph_version,
                    "is_older_than_active": graph_versions[s.id].is_older_than_active,
                }
                for s, message_count in sessions
            ]

    def list_user_sessions(
        self,
        created_by: str,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """List sessions belonging to a specific user.

        Convenience wrapper around ``list_sessions`` that enforces a mandatory
        ``created_by`` filter.

        Args:
            created_by: Username whose sessions to return (required)
            limit: Maximum number of sessions to return

        Returns:
            List of session info dictionaries
        """
        return self.list_sessions(created_by=created_by, limit=limit)

    def delete_session(self, session_id: str) -> bool:
        """Delete a session and all associated data.

        Args:
            session_id: Session to delete

        Returns:
            True if session was deleted

        Raises:
            SessionNotFoundError: If session doesn't exist
        """
        with get_db_session() as db:
            session = self._get_session_or_raise(db, session_id)
            db.delete(session)

            logger.info("Deleted session", extra={"session_id": session_id})
            return True

    def rename_session(
        self,
        session_id: str,
        title: str,
        *,
        request_id: Optional[str] = None,
        allow_completed: bool = False,
    ) -> Dict[str, Any]:
        """Rename a session (delegates to update_session)."""
        return self.update_session(
            session_id,
            title=title,
            request_id=request_id,
            allow_completed=allow_completed,
        )

    def update_session(
        self,
        session_id: str,
        title: Optional[str] = None,
        slide_count: Optional[int] = None,
        *,
        request_id: Optional[str] = None,
        allow_completed: bool = False,
    ) -> Dict[str, Any]:
        """Update session metadata (title and/or deck slide count).

        Persists title and slide_count so list_sessions shows correct name and count.

        Args:
            session_id: Session to update
            title: New session title (optional)
            slide_count: New slide count for the session's deck (optional).
                Only applied if the session has a slide_deck.
            request_id: The turn this write belongs to, for a caller outside the
                turn's context (the graph turn's title thread).  The write is
                refused (``TurnFencedError``) once that turn is no longer live.
            allow_completed: Also admit a ``completed`` turn: the title thread
                is joined only briefly, so its title can arrive after the turn
                finished and must still land.

        Returns:
            Updated session info

        Raises:
            SessionNotFoundError: If session doesn't exist
            TurnFencedError: If the turn this write belongs to was stopped
        """
        with get_db_session() as db:
            fence_turn_write(db, request_id, allow_completed=allow_completed)
            session = self._get_session_or_raise(db, session_id)
            if title is not None:
                session.title = title
                if session.slide_deck is not None:
                    session.slide_deck.title = title
            if slide_count is not None and session.slide_deck is not None:
                session.slide_deck.slide_count = slide_count
            session.last_activity = datetime.utcnow()

            logger.info(
                "Updated session",
                extra={"session_id": session_id, "title": title, "slide_count": slide_count},
            )

            return {
                "session_id": session.session_id,
                "title": session.title,
                "updated_at": session.last_activity.isoformat(),
            }

    def duplicate_session(
        self,
        source_session_id: str,
        created_by: str,
        title: Optional[str] = None,
        version_number: Optional[int] = None,
        *,
        min_permission: Optional[PermissionLevel] = None,
    ) -> Dict[str, Any]:
        """Duplicate a slide deck into a new root session owned by ``created_by``.

        Copies the slide deck snapshot from the source (resolving contributor
        sessions to the parent deck owner). When ``version_number`` is set,
        copies that save point instead of the live deck. Chat history, save
        points, sharing grants, and session-specific IDs are not copied.

        Args:
            source_session_id: Session to duplicate (root or contributor)
            created_by: Username of the user creating the copy
            title: Optional title (default: ``Copy of {source title}``)
            version_number: Optional save point to copy instead of live deck
            min_permission: When set, enforce deck permission before copying

        Returns:
            New session info including ``source_session_id``

        Raises:
            SessionNotFoundError: If source session does not exist
            SessionAccessDeniedError: If ``min_permission`` is not satisfied
            ValueError: If source has no slide deck or version not found
        """
        with get_db_session() as db:
            source = self._get_session_or_raise(db, source_session_id)
            if min_permission is not None:
                self._require_deck_permission(db, source, min_permission)
            deck_owner = self._get_deck_owner_session(db, source)

            if deck_owner.slide_deck is None:
                raise ValueError("Source session has no slide deck to duplicate")

            # Fails closed: an unreadable kind raises HtmlitKindUnavailableError.
            source_kind = htmlit_deck.session_kind(source_session_id, db=db)
            htmlit_story = None

            if version_number is not None:
                version = (
                    db.query(SlideDeckVersion)
                    .filter(
                        SlideDeckVersion.session_id == deck_owner.id,
                        SlideDeckVersion.version_number == version_number,
                    )
                    .first()
                )
                if not version:
                    raise ValueError(f"Version {version_number} not found")

                deck_dict = json.loads(version.deck_json) if version.deck_json else {}
                html_content, scripts_content, slide_count = _deck_content_fields_from_dict(
                    deck_dict
                )
                deck_json = version.deck_json
                verification_map = version.verification_map_json
                deck_spec_json = version.deck_spec_json
                if source_kind == "htmlit":
                    htmlit_story = deck_dict.get(htmlit_deck.STORY_KEY)
            else:
                source_deck = deck_owner.slide_deck
                html_content = source_deck.html_content
                scripts_content = source_deck.scripts_content
                slide_count = source_deck.slide_count
                deck_json = source_deck.deck_json
                verification_map = source_deck.verification_map
                deck_spec_json = source_deck.deck_spec_json
                if source_kind == "htmlit":
                    live = (
                        db.query(HtmlitDeck)
                        .filter(HtmlitDeck.session_id == deck_owner.id)
                        .first()
                    )
                    if live is not None:
                        htmlit_story = json.loads(live.story_json)

            if htmlit_story is not None:
                slide_count = htmlit_deck.topic_count(htmlit_story)
                # The copy's story lives in htmlit_decks; its deck row carries no
                # story-bearing blob (see restore_version).
                deck_json = None

            base_title = deck_owner.title or "Untitled"
            if title and title.strip():
                new_title = _truncate_session_title(title.strip())
            else:
                new_title = _default_duplicate_title(base_title)

            # The duplicate keeps its SOURCE deck's engine: it copies the
            # owner's deck_mode (NULL stays NULL, i.e. unlocked).  Every mode
            # but legacy is graph-capable, so it owns a fresh immutable pin
            # selected under the active-row lock; the source's older pin is
            # never copied or rewritten.  A legacy duplicate stays unpinned.
            graph_release_id = None
            if deck_owner.deck_mode != DECK_MODE_LEGACY:
                graph_release_id = lock_active_graph_release(db).release_id

            new_session = UserSession(
                session_id=secrets.token_urlsafe(32),
                created_by=created_by,
                title=new_title,
                agent_config=sanitize_agent_config_for_persist(deck_owner.agent_config),
                global_permission=None,
                parent_session_id=None,
                genie_conversation_id=None,
                experiment_id=None,
                google_slides_presentation_id=None,
                google_slides_url=None,
                graph_release_id=graph_release_id,
                deck_mode=deck_owner.deck_mode,
            )
            db.add(new_session)
            db.flush()

            # deck_spec_json is copied directly from the source (version snapshot on the
            # version branch, live deck spec on the else branch), so it is already correct
            # for the HTML it carries.  This route is deliberately absent from ws4d's
            # mark_dirty trigger list: a duplicate never starts with a stale spec.
            new_deck = SessionSlideDeck(
                session_id=new_session.id,
                title=new_title,
                html_content=html_content,
                scripts_content=scripts_content,
                slide_count=slide_count,
                deck_json=deck_json,
                verification_map=verification_map,
                version=1,
                modified_by=created_by,
                locked_by=None,
                locked_at=None,
                deck_spec_json=deck_spec_json,
            )
            db.add(new_deck)
            db.flush()

            if htmlit_story is not None:
                now_dt = datetime.utcnow()
                db.add(
                    HtmlitDeck(
                        session_id=new_session.id,
                        story_json=json.dumps(htmlit_story),
                        version=1,
                        created_at=now_dt,
                        updated_at=now_dt,
                    )
                )
                db.flush()

            logger.info(
                "Duplicated session",
                extra={
                    "source_session_id": deck_owner.session_id,
                    "new_session_id": new_session.session_id,
                    "created_by": created_by,
                    "slide_count": slide_count,
                    "source_version_number": version_number,
                    "deck_mode": deck_owner.deck_mode,
                },
            )

            result = {
                "session_id": new_session.session_id,
                "title": new_title,
                "created_by": created_by,
                "created_at": new_session.created_at.isoformat(),
                "slide_count": slide_count,
                "source_session_id": deck_owner.session_id,
            }
            if version_number is not None:
                result["source_version_number"] = version_number
            return result

    def update_last_activity(self, session_id: str) -> None:
        """Update session's last activity timestamp.

        Args:
            session_id: Session to update
        """
        with get_db_session() as db:
            session = self._get_session_or_raise(db, session_id)
            session.last_activity = datetime.utcnow()

    def set_genie_conversation_id(
        self,
        session_id: str,
        conversation_id: Optional[str],
    ) -> None:
        """Set or clear the Genie conversation ID for a session.

        Args:
            session_id: Session to update
            conversation_id: Genie conversation ID (or None to clear)
        """
        with get_db_session() as db:
            session = self._get_session_or_raise(db, session_id)
            session.genie_conversation_id = conversation_id

            logger.info(
                "Updated Genie conversation ID",
                extra={"session_id": session_id, "conversation_id": conversation_id},
            )

    def set_genie_one_conversation_id(self, session_id: str, conversation_id: str) -> None:
        """Store *conversation_id* on this row's ``genie_one`` agent-config entry.

        Per user per deck: *session_id* is the ACTOR's row (a contributor's own
        row, never the deck owner's), and only its ``genie_one`` entry changes.
        A targeted read-modify-write in one transaction, the row locked, so a
        config saved between the turn's read and this write is not lost.  The
        config is re-serialized through ``AgentConfig``, as every agent-config
        write path does.  A row with no ``genie_one`` entry (the user removed it
        mid-turn) is left alone.

        Fenced (``TurnFencedError``) when called from a stopped turn; the claim
        comes before the row lock, the lock order every turn writer keeps.
        """
        with get_db_session() as db:
            fence_turn_write(db)
            session = (
                db.query(UserSession)
                .filter(UserSession.session_id == session_id)
                .with_for_update()
                .first()
            )
            if session is None:
                raise SessionNotFoundError(f"Session not found: {session_id}")
            config = resolve_agent_config(session.agent_config)
            entry = next((t for t in config.tools if isinstance(t, GenieOneTool)), None)
            if entry is None:
                logger.info(
                    "No Genie One entry to store a conversation ID on",
                    extra={"session_id": session_id},
                )
                return
            if entry.conversation_id == conversation_id:
                return
            entry.conversation_id = conversation_id
            session.agent_config = config.model_dump()

            logger.info(
                "Updated Genie One conversation ID",
                extra={"session_id": session_id, "conversation_id": conversation_id},
            )

    def set_genie_agent_conversation_id(
        self, session_id: str, space_id: str, conversation_id: str
    ) -> None:
        """Store *conversation_id* on this row's ``genie`` entry for *space_id*.

        :meth:`set_genie_one_conversation_id`'s twin, for a Genie Agent (a curated
        Genie space).  Per user per deck: *session_id* is the ACTOR's row, and only
        the ``genie`` entry whose ``space_id`` matches changes.  A targeted
        read-modify-write in one transaction, the row locked, so a config saved
        between the turn's read and this write is not lost; the config is
        re-serialized through ``AgentConfig``.  A row without that space's entry
        (the user removed it mid-turn) is left alone.

        Fenced (``TurnFencedError``) when called from a stopped turn; the claim
        comes before the row lock, the lock order every turn writer keeps.
        """
        with get_db_session() as db:
            fence_turn_write(db)
            session = (
                db.query(UserSession)
                .filter(UserSession.session_id == session_id)
                .with_for_update()
                .first()
            )
            if session is None:
                raise SessionNotFoundError(f"Session not found: {session_id}")
            config = resolve_agent_config(session.agent_config)
            entry = next(
                (
                    t
                    for t in config.tools
                    if isinstance(t, GenieTool) and t.space_id == space_id
                ),
                None,
            )
            if entry is None:
                logger.info(
                    "No Genie Agent entry to store a conversation ID on",
                    extra={"session_id": session_id, "space_id": space_id},
                )
                return
            if entry.conversation_id == conversation_id:
                return
            entry.conversation_id = conversation_id
            session.agent_config = config.model_dump()

            logger.info(
                "Updated Genie Agent conversation ID",
                extra={
                    "session_id": session_id,
                    "space_id": space_id,
                    "conversation_id": conversation_id,
                },
            )

    def set_google_slides_info(
        self,
        session_id: str,
        presentation_id: str,
        presentation_url: str,
    ) -> None:
        """Store Google Slides presentation info on the deck owner session.

        For contributor sessions the info is written to the parent so
        re-exports by any contributor overwrite the same presentation.
        """
        with get_db_session() as db:
            session = self._get_session_or_raise(db, session_id)
            deck_owner = self._get_deck_owner_session(db, session)
            deck_owner.google_slides_presentation_id = presentation_id
            deck_owner.google_slides_url = presentation_url

            logger.info(
                "Stored Google Slides info on deck owner session",
                extra={
                    "session_id": session_id,
                    "deck_owner_session_id": deck_owner.session_id,
                    "presentation_id": presentation_id,
                },
            )

    def get_google_slides_info(self, session_id: str) -> Optional[Dict[str, str]]:
        """Get the stored Google Slides presentation info.

        For contributor sessions reads from the deck owner.

        Returns:
            Dict with ``presentation_id`` and ``presentation_url``, or None.
        """
        with get_db_session() as db:
            session = self._get_session_or_raise(db, session_id)
            deck_owner = self._get_deck_owner_session(db, session)
            if deck_owner.google_slides_presentation_id:
                return {
                    "presentation_id": deck_owner.google_slides_presentation_id,
                    "presentation_url": deck_owner.google_slides_url,
                }
            return None

    def set_experiment_id(self, session_id: str, experiment_id: str) -> None:
        """Set the MLflow experiment ID for a session.

        Used to track per-session MLflow experiments for tracing.

        Args:
            session_id: Session to update
            experiment_id: MLflow experiment ID
        """
        with get_db_session() as db:
            session = self._get_session_or_raise(db, session_id)
            session.experiment_id = experiment_id

            logger.info(
                "Set session experiment_id",
                extra={"session_id": session_id, "experiment_id": experiment_id},
            )

    def get_experiment_id(self, session_id: str) -> Optional[str]:
        """Get the MLflow experiment ID for a session.

        Args:
            session_id: Session to get experiment for

        Returns:
            Experiment ID or None if not set
        """
        with get_db_session() as db:
            session = self._get_session_or_raise(db, session_id)
            return session.experiment_id

    @staticmethod
    def _build_experiment_url(experiment_id: Optional[str]) -> Optional[str]:
        """Build the full MLflow experiment URL from an experiment ID."""
        if not experiment_id:
            return None
        host = os.getenv("DATABRICKS_HOST", "").rstrip("/")
        if not host:
            return None
        if not host.startswith("http"):
            host = f"https://{host}"
        return f"{host}/ml/experiments/{experiment_id}"

    # Message operations
    def add_message(
        self,
        session_id: str,
        role: str,
        content: str,
        message_type: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        request_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Add a message to a session.

        Args:
            session_id: Session to add message to
            role: Message role ('user', 'assistant', 'system')
            content: Message content
            message_type: Optional message type classification
            metadata: Optional additional metadata
            request_id: Optional chat request ID for async polling

        Returns:
            Message info dictionary

        Raises:
            TurnFencedError: If called from a graph turn that was stopped.  The
                fence keys on the turn's ContextVar ONLY, never on *request_id*:
                the monolith passes *request_id* too and never binds the
                ContextVar, and its writes behave as they always have.
        """
        with get_db_session() as db:
            fence_turn_write(db)
            session = self._get_session_or_raise(db, session_id)
            message = self._insert_user_message(
                db,
                session,
                role=role,
                content=content,
                message_type=message_type,
                metadata=metadata,
                request_id=request_id,
            )

            return {
                "id": message.id,
                "role": message.role,
                "content": message.content,
                "created_at": message.created_at.isoformat(),
            }

    def add_user_message(
        self,
        session_id: str,
        content: str,
        *,
        message_type: str,
        request_id: Optional[str] = None,
        requested_deck_mode: Optional[str] = None,
        metadata: Optional[dict] = None,
    ) -> Dict[str, Any]:
        """Save a user message, locking the deck's Deck Mode if it is still unlocked.

        One ``get_db_session`` block, so the lock, the pin change and the message
        insert commit together or not at all (spec §5.2):

        - **Unlocked deck** (owner ``deck_mode IS NULL``): a conditional
          ``UPDATE … WHERE deck_mode IS NULL`` on the OWNER row writes
          *requested_deck_mode*, or ``"agent"`` when none is sent.  Winning it
          also changes the deck's pins (§5.5): ``legacy`` clears the owner's and
          every contributor's pin; ``agent`` pins an unpinned owner to the
          locked active Graph Release and never moves an existing pin.  Losing
          it (another first message locked the deck in between) re-reads the
          stored mode and continues as on a locked deck.
        - **Locked deck:** the same mode, or none, saves the message; a
          different mode raises ``DeckModeLockedError`` and saves nothing.  Pins
          are never touched outside the locking transaction.

        Args:
            session_id: The caller's session (owner or contributor).
            content: Message content.
            message_type: Message type classification.
            request_id: Optional chat request ID for async polling.
            requested_deck_mode: ``"agent"``, ``"legacy"`` or None (no choice sent).
            metadata: Optional JSON-native metadata stored on the row (the chat
                chip's ``{"pointed": ...}``).

        Returns:
            ``add_message``'s keys plus ``deck_mode`` (the deck's mode after the
            call) and ``locked_now`` (True only when this call set the lock).

        Raises:
            ValueError: If *requested_deck_mode* is neither None nor in ``DECK_MODES``.
            SessionNotFoundError: If the session (or a contributor's owner) is missing.
            DeckModeLockedError: If the deck is locked to a different mode.
            ActiveGraphReleaseUnavailableError: If an agent lock must pin the owner
                and there is no active Graph Release.
        """
        # Before any write: there is no DB CHECK, so a stray value would be stored
        # forever (and resolve as the graph).
        if requested_deck_mode is not None and requested_deck_mode not in DECK_MODES:
            raise ValueError(f"Unknown deck_mode: {requested_deck_mode!r}")

        with get_db_session() as db:
            session = self._get_session_or_raise(db, session_id)
            owner = self._get_deck_owner_session(db, session)

            locked_now = False
            deck_mode = owner.deck_mode
            if deck_mode is None:
                chosen = requested_deck_mode or DECK_MODE_AGENT
                won = (
                    db.execute(
                        update(UserSession)
                        .where(
                            UserSession.id == owner.id,
                            UserSession.deck_mode.is_(None),
                        )
                        .values(deck_mode=chosen)
                    ).rowcount
                    == 1
                )
                if won:
                    locked_now = True
                    deck_mode = chosen
                    if chosen == DECK_MODE_LEGACY:
                        db.execute(
                            update(UserSession)
                            .where(
                                or_(
                                    UserSession.id == owner.id,
                                    UserSession.parent_session_id == owner.id,
                                )
                            )
                            .values(graph_release_id=None)
                        )
                        # A Legacy deck never keeps the html-it row: strip the
                        # owner's config and, for a contributor, its own.
                        from src.services import htmlit_deck

                        owner.agent_config = htmlit_deck.strip_for_legacy(
                            owner.agent_config, DECK_MODE_LEGACY, db
                        )
                        if session is not owner:
                            session.agent_config = htmlit_deck.strip_for_legacy(
                                session.agent_config, DECK_MODE_LEGACY, db
                            )
                    elif owner.graph_release_id is None:
                        owner.graph_release_id = lock_active_graph_release(db).release_id
                        db.flush()
                else:
                    # Another first message locked the deck between our read and
                    # the UPDATE.  Re-read the column: the ORM update's 'evaluate'
                    # synchronisation has written OUR ``chosen`` into the identity
                    # map even though no row matched, so the attribute is wrong.
                    db.refresh(owner, attribute_names=["deck_mode"])
                    deck_mode = owner.deck_mode

            if requested_deck_mode is not None and requested_deck_mode != deck_mode:
                raise DeckModeLockedError(deck_mode)

            # On THIS db, never via ``add_message`` (its own transaction would
            # split the lock from the insert).
            message = self._insert_user_message(
                db,
                session,
                role="user",
                content=content,
                message_type=message_type,
                metadata=metadata,
                request_id=request_id,
            )

            return {
                "id": message.id,
                "role": message.role,
                "content": message.content,
                "created_at": message.created_at.isoformat(),
                "deck_mode": deck_mode,
                "locked_now": locked_now,
            }

    def _insert_user_message(
        self,
        db: Session,
        session: UserSession,
        *,
        role: str,
        content: str,
        message_type: Optional[str],
        metadata: Optional[Dict[str, Any]],
        request_id: Optional[str],
    ) -> SessionMessage:
        """Insert one message on *session* in the CALLER's transaction.

        Flushes explicitly (the app's session factory has autoflush off), so the
        returned row carries its ``id`` and ``created_at``, and bumps the session's
        ``last_activity``.  Never commits: the caller's ``get_db_session`` does.
        """
        message = SessionMessage(
            session_id=session.id,
            role=role,
            content=content,
            message_type=message_type,
            metadata_json=json.dumps(metadata) if metadata else None,
            request_id=request_id,
        )
        db.add(message)
        db.flush()

        # Update session activity
        session.last_activity = datetime.utcnow()

        return message

    def get_messages(
        self,
        session_id: str,
        limit: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Get messages for a session.

        Args:
            session_id: Session to get messages for
            limit: Optional limit on messages returned

        Returns:
            List of message dictionaries
        """
        with get_db_session() as db:
            session = self._get_session_or_raise(db, session_id)

            # The row a clear keeps (engine-mode marker) is not part of the
            # conversation; drop it BEFORE ``limit`` so it never uses a slot.
            messages = [
                m for m in session.messages if is_transcript_message(m.message_type)
            ]
            if limit:
                messages = messages[-limit:]

            return [
                {
                    "id": m.id,
                    "role": m.role,
                    "content": m.content,
                    "message_type": m.message_type,
                    "created_at": m.created_at.isoformat(),
                    "metadata": json.loads(m.metadata_json) if m.metadata_json else None,
                }
                for m in messages
            ]

    # Slide deck operations
    def save_slide_deck(
        self,
        session_id: str,
        title: Optional[str],
        html_content: str,
        scripts_content: Optional[str] = None,
        slide_count: int = 0,
        deck_dict: Optional[Dict[str, Any]] = None,
        modified_by: Optional[str] = None,
        expected_version: Optional[int] = None,
        mutation: Optional[DeckMutationContext] = None,
    ) -> Dict[str, Any]:
        """Save or update slide deck for a session.

        For contributor sessions, writes to the parent's slide deck.

        When *modified_by* is provided, any slide in *deck_dict* that is
        missing ``created_by`` will be stamped with creation metadata
        automatically.

        Args:
            session_id: Session to save deck for
            title: Deck title
            html_content: Full HTML content (knitted)
            scripts_content: JavaScript content
            slide_count: Number of slides
            deck_dict: Full SlideDeck structure for restoration
            modified_by: Username to stamp on slides missing authorship
            expected_version: If provided, reject write when the current
                DB version doesn't match (optimistic locking). Raises
                ``VersionConflictError`` on mismatch.

        Returns:
            Slide deck info dictionary

        Raises:
            VersionConflictError: If expected_version doesn't match current version
        """
        # Auto-stamp creation metadata on slides that have none yet
        if deck_dict and modified_by:
            now = datetime.utcnow().isoformat() + "Z"
            for slide in deck_dict.get("slides", []):
                if not slide.get("created_by"):
                    slide["created_by"] = modified_by
                    slide["created_at"] = now
                    slide["modified_by"] = modified_by
                    slide["modified_at"] = now

        with get_db_session() as db:
            session = self._get_session_or_raise(db, session_id)
            deck_owner = self._get_deck_owner_session(db, session)

            # Serialize deck structure to JSON
            deck_json = json.dumps(deck_dict) if deck_dict else None

            if deck_owner.slide_deck:
                # Update existing
                deck = deck_owner.slide_deck

                # Optimistic locking: reject stale writes
                if expected_version is not None and deck.version != expected_version:
                    raise VersionConflictError(
                        current_version=deck.version,
                        expected_version=expected_version,
                    )

                deck.title = title
                deck.html_content = html_content
                deck.scripts_content = scripts_content
                deck.slide_count = slide_count
                deck.deck_json = deck_json
                deck.version += 1
                if modified_by:
                    deck.modified_by = modified_by
            else:
                # Create new
                deck = SessionSlideDeck(
                    session_id=deck_owner.id,
                    title=title,
                    html_content=html_content,
                    scripts_content=scripts_content,
                    slide_count=slide_count,
                    deck_json=deck_json,
                    version=1,
                )
                db.add(deck)
                db.flush()

                # Record deck-created usage event (non-blocking)
                try:
                    from src.api.services.usage_events import record_deck_created
                    from src.core.user_context import get_current_user as _get_user

                    record_deck_created(
                        modified_by or _get_user(), deck_owner.id
                    )
                except Exception:
                    logger.debug("Failed to record deck_created event", exc_info=True)

            # ------------------------------------------------------------------
            # Dual-write: session_slides rows + deck-level presentation columns
            #
            # Runs in the SAME transaction as the deck_json write above so both
            # representations stay consistent.  Task 5 reads from session_slides
            # when any rows exist; Task 3 backfill uses identical field mapping.
            # ------------------------------------------------------------------
            if deck_dict:
                slides = deck_dict.get("slides") or []
                now_dt = datetime.utcnow()

                # 1. Deck-level presentation columns (css, external_scripts_json,
                #    head_meta_json).  The Task 5 read path reconstructs the deck
                #    dict from columns, not from deck_json, so these MUST stay in
                #    sync.  Missing css/external_scripts costs every export its
                #    stylesheet and the Chart.js CDN; missing head_meta reverts a
                #    custom viewport to SlideDeck.knit()'s hardcoded default (F5).
                deck.css = deck_dict.get("css") or ""
                deck.external_scripts_json = json.dumps(
                    deck_dict.get("external_scripts") or []
                )
                deck.head_meta_json = json.dumps(deck_dict.get("head_meta") or {})

                # 2. Per-slide rewrite through THE whole-deck writer: attribution
                #    first (a reorder/insert/delete moves slides between positions
                #    and each record must follow its slide, F1/F2), then every
                #    position upserted, then orphan rows pruned.
                _rewrite_slide_rows(
                    db,
                    deck_owner.id,
                    slides,
                    now_dt=now_dt,
                    # Deliberate divergence from backfill_session_slides.py: the
                    # backfill leaves created_by=None when absent (it has no writer
                    # identity); a live save always knows who is writing.  Do NOT
                    # "harmonise" these to None.
                    author_fallback=modified_by,
                )

            # Update activity on both the requesting session and the deck owner
            session.last_activity = datetime.utcnow()
            if session.id != deck_owner.id:
                deck_owner.last_activity = datetime.utcnow()

            db.flush()
            generic_actor = MutationActor(
                session.session_id, session.graph_release_id
            )
            contexts = [mutation] if mutation is not None else []
            if mutation is None or not mutation.suppress_nested_events:
                contexts.append(
                    DeckMutationContext(
                        actor=generic_actor,
                        operation="save_deck",
                        object_type="deck",
                    )
                )
            if deck_dict and (mutation is None or not mutation.suppress_nested_events):
                contexts.append(
                    DeckMutationContext(
                        actor=generic_actor,
                        operation="save_deck_slides",
                        object_type="deck",
                    )
                )
            for context in contexts:
                record_shared_deck_mutation(
                    db,
                    requesting_session=session,
                    deck_owner=deck_owner,
                    deck=deck,
                    actor=context.actor,
                    operation=context.operation,
                    object_type=context.object_type,
                    object_id=context.object_id,
                )

            logger.info(
                "Saved slide deck",
                extra={
                    "session_id": session_id,
                    "deck_owner_session_id": deck_owner.session_id,
                    "slide_count": slide_count,
                    "version": deck.version,
                },
            )

            return {
                "session_id": session_id,
                "title": deck.title,
                "slide_count": deck.slide_count,
                "updated_at": deck.updated_at.isoformat(),
                "version": deck.version,
            }

    def insert_slide(
        self,
        session_id: str,
        position: int,
        *,
        slide: Dict[str, Any],
        expected_rows: Sequence[Tuple[Optional[str], str]],
        deck_dict: Dict[str, Any],
        title: Optional[str],
        html_content: str,
        scripts_content: Optional[str],
        mutation: DeckMutationContext,
        expected_version: Optional[int] = None,
        inserted_by: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Insert one slide (the viewer's manual insert) in ONE transaction.

        The manual insert shifts every later slide by one, so it moves rows with
        the EXACT old-row map (:func:`_splice_slide_rows`, the in-order wrapper of
        :func:`_lay_out_slide_rows`, the shift primitive the graph's
        ``SlideWriter.apply_slide_layout`` also uses), never ``save_slide_deck``'s
        attribution heuristic.  Rows, spec, deck columns and evidence are written
        in one ``get_db_session()``, in this order:

        1. The session and the deck OWNER are resolved, and a live arc-review
           claim on the owner's deck refuses (``_refuse_during_an_arc_review``,
           which reads the deck row ``FOR UPDATE``).
        2. A live turn on any OTHER session of the deck (the owner's, or any
           contributor's) refuses: ``is_processing`` with a
           ``processing_started_at`` younger than
           :data:`SESSION_LOCK_TIMEOUT_SECONDS`, in naive UTC.  The requester's own
           lock (the route's) does not count.
        3. The request is validated: the deck exists, *expected_version* is
           current, *position* is not negative and *mutation* is an
           ``insert_slide``/``deck`` context.
        4. The rows are re-read in position order and ``[(slide_id,
           content_hash)]`` must equal *expected_rows*.  A deck with NO rows (a
           legacy ``deck_json`` deck the startup backfill has not reached, or a
           duplicate: ``duplicate_session`` copies ``deck_json`` and no rows) is
           first materialised exactly as that backfill does it (raw emails, NULL
           timestamps kept, verdicts migrated from ``verification_map``,
           css/external_scripts/head_meta lifted into their columns) and
           re-read; there only the content hashes, in order, must equal
           *expected_rows*' (the rows were made from this blob just now, and a
           blob slide with no ``slide_id`` key is minted ``slide_{i}`` by
           ``SlideDeck.from_dict`` but written NULL by the backfill).  The slide
           lands at ``min(position, len(rows))`` and is spliced in.
        5. ``deck_spec_json`` gains a blank entry at the landed index
           (``spec_json_with_blank_entry``); a legacy or unreadable spec is left
           alone.
        6. ``title``, ``html_content``, ``scripts_content``, ``slide_count``,
           ``deck_json``, one ``version`` bump, ``modified_by`` (the slide's
           ``created_by``, when it has one) and ``last_activity`` are written.  On
           the rows path css, external_scripts and head_meta are NOT touched.
        7. Evidence: one ``slide_inserted`` usage event when *inserted_by* is
           given, and exactly one ``insert_slide``/``deck`` mutation event.

        Nothing is written on any raise: every refusal, and every failure of the
        evidence write, rolls the whole transaction back, the materialisation
        included.

        Args:
            session_id: the requesting session (a contributor writes the owner's deck).
            position: the requested index; past the end appends.
            slide: the new slide as a dict (``html``, ``slide_id``, ``scripts``,
                ``created_by``/``created_at``, ``modified_by``/``modified_at``).
            expected_rows: ``[(slide_id, content_hash)]`` of the deck the caller
                planned against, in position order.
            deck_dict: the whole deck after the insert, written to ``deck_json``.
            title: the deck title after the insert.
            html_content: the knitted deck after the insert.
            scripts_content: the deck's scripts after the insert.
            mutation: provenance; ``insert_slide`` on object type ``deck``, its
                ``object_id`` the new slide's id.
            expected_version: when given, the deck's version must still be this.
            inserted_by: the editor, for the usage event; None writes none.

        Returns:
            ``{"session_id", "version", "position", "slide_id", "slide_count"}``,
            where ``position`` is the index the slide landed at.

        Raises:
            SessionNotFoundError: *session_id* does not match any session.
            ArcReviewInFlightError: the deck's arc review holds a live claim.
            DeckBusyError: a turn holds another session of this deck.
            ValueError: no deck, a negative position or a wrong mutation context,
                or the evidence write refuses the actor.
            VersionConflictError: *expected_version* is stale.
            SlideRowsChangedError: the committed rows are not *expected_rows*.
        """
        # Lazy: chat_service imports this module.
        from src.api.services.chat_service import _refuse_during_an_arc_review
        from src.domain.deck_spec_slides import spec_json_with_blank_entry
        from src.utils.slide_hash import compute_slide_hash

        expected = [(slide_id, content_hash) for slide_id, content_hash in expected_rows]

        with get_db_session() as db:
            # 1. Session, deck owner, and the arc review's claim on the OWNER's deck.
            session = self._get_session_or_raise(db, session_id)
            deck_owner = self._get_deck_owner_session(db, session)
            _refuse_during_an_arc_review(db, deck_owner)

            # 2. A turn on any other session of this deck.  No FOR UPDATE on the
            #    session rows: the deck row is already locked above, and other
            #    writers flush user_sessions before the deck row, so locking them
            #    here would invert the lock order.
            cutoff = datetime.utcnow() - timedelta(seconds=SESSION_LOCK_TIMEOUT_SECONDS)
            busy = (
                db.query(UserSession.session_id)
                .filter(
                    or_(
                        UserSession.id == deck_owner.id,
                        UserSession.parent_session_id == deck_owner.id,
                    ),
                    UserSession.id != session.id,
                    UserSession.is_processing.is_(True),
                    UserSession.processing_started_at > cutoff,
                )
                .first()
            )
            if busy is not None:
                raise DeckBusyError(
                    f"session {busy.session_id} of this deck is running a turn"
                )

            # 3. Validate.
            deck = deck_owner.slide_deck
            if deck is None:
                raise ValueError("No slide deck available")
            if expected_version is not None and deck.version != expected_version:
                raise VersionConflictError(
                    current_version=deck.version,
                    expected_version=expected_version,
                )
            if position < 0:
                raise ValueError(f"position must be non-negative: {position}")
            if mutation.operation != "insert_slide" or mutation.object_type != "deck":
                raise ValueError(
                    "insert_slide records an insert_slide/deck mutation, not "
                    f"{mutation.operation}/{mutation.object_type}"
                )

            # 4. The rows the caller planned against, or nothing is written.
            rows = self._slide_rows_in_position_order(db, deck_owner.id)
            # (slide_id, hash) pairs on the rows path, bare hashes on the row-less one.
            committed: List[Any]
            planned: List[Any]
            if rows:
                committed = [(row.slide_id, compute_slide_hash(row.html or "")) for row in rows]
                planned = expected
            else:
                # A row-less deck: a legacy deck the startup backfill has not
                # reached, or a duplicate (duplicate_session copies deck_json and
                # no rows).  Materialise its rows the way that backfill does, in
                # THIS transaction (the non-committing core, so a refusal below
                # rolls it back too).
                from src.core.backfill_session_slides_startup import (
                    _backfill_deck,
                    _empty_result,
                )

                _backfill_deck(
                    db,
                    deck,
                    _empty_result(deck_owner.id),
                    dry_run=False,
                    existing_positions=set(),
                )
                # autoflush is off: without this the re-read sees no rows.
                db.flush()
                rows = self._slide_rows_in_position_order(db, deck_owner.id)
                # Content hashes, in order, only.  These rows were made from this
                # very blob just now, so order and hash are exact; the ids are not:
                # a blob slide with no slide_id key is minted slide_{i} by
                # SlideDeck.from_dict (the cache the caller planned on) while the
                # backfill writes NULL.
                committed = [compute_slide_hash(row.html or "") for row in rows]
                planned = [content_hash for _, content_hash in expected]
            if committed != planned:
                raise SlideRowsChangedError(
                    f"the committed rows of session {session_id} are not the rows "
                    f"the insert planned against ({len(committed)} committed, "
                    f"{len(expected)} expected)"
                )
            landed = min(position, len(rows))
            _splice_slide_rows(db, deck_owner.id, rows, {landed: (slide, {})})

            # 5. The spec, in the same transaction as the rows.
            spec_json = spec_json_with_blank_entry(deck.deck_spec_json, landed)
            if spec_json is not None:
                deck.deck_spec_json = spec_json

            # 6. Deck columns.  css, external_scripts and head_meta are left alone.
            now = datetime.utcnow()
            deck.title = title
            deck.html_content = html_content
            deck.scripts_content = scripts_content
            deck.slide_count = len(rows) + 1
            deck.deck_json = json.dumps(deck_dict)
            deck.version = (deck.version or 0) + 1
            if slide.get("created_by"):
                deck.modified_by = slide["created_by"]
            session.last_activity = now
            if session.id != deck_owner.id:
                deck_owner.last_activity = now

            # 7. Evidence; a refusal here rolls the whole insert back.
            if inserted_by:
                from src.database.models.usage_event import (
                    EVENT_SLIDE_INSERTED,
                    UsageEvent,
                )

                db.add(
                    UsageEvent(
                        username=inserted_by,
                        event_type=EVENT_SLIDE_INSERTED,
                        session_id=session.id,
                    )
                )
            db.flush()
            record_shared_deck_mutation(
                db,
                requesting_session=session,
                deck_owner=deck_owner,
                deck=deck,
                actor=mutation.actor,
                operation="insert_slide",
                object_type="deck",
                object_id=mutation.object_id,
            )

            logger.info(
                "Inserted slide",
                extra={
                    "session_id": session_id,
                    "deck_owner_session_id": deck_owner.session_id,
                    "position": landed,
                    "version": deck.version,
                },
            )

            return {
                "session_id": session_id,
                "version": deck.version,
                "position": landed,
                "slide_id": slide.get("slide_id"),
                "slide_count": deck.slide_count,
            }

    @staticmethod
    def _slide_rows_in_position_order(db: Session, owner_id: int) -> List[SessionSlide]:
        """The deck owner's ``session_slides`` rows, in position order."""
        return (
            db.query(SessionSlide)
            .filter(SessionSlide.session_id == owner_id)
            .order_by(SessionSlide.position)
            .all()
        )

    def get_slide_deck_version(self, session_id: str) -> Optional[int]:
        """Return only the deck's current version number.

        Selects a single column — no deck_json parse, verification merge, or
        display-name resolution — so it is cheap enough to run on every
        deck-cache hit (multi-worker cache validation) and before LLM calls
        (optimistic locking).

        Args:
            session_id: Session to check (contributor sessions resolve to the
                owner's deck)

        Returns:
            Current version number, or None if the session/deck doesn't exist
        """
        with get_db_session() as db:
            try:
                session = self._get_session_or_raise(db, session_id)
            except SessionNotFoundError:
                return None
            deck_owner = self._get_deck_owner_session(db, session)
            return (
                db.query(SessionSlideDeck.version)
                .filter(SessionSlideDeck.session_id == deck_owner.id)
                .scalar()
            )

    def slide_deck_exists(self, session_id: str) -> bool:
        """Whether the session's deck row (the owner's, for a contributor) exists.

        ``False`` is a confirmed answer: the session, or its deck row, is not in
        the database (a first-generation rollback deletes the row).  A database
        error propagates, so a caller can tell "no row" from "could not read".
        """
        with get_db_session() as db:
            session = (
                db.query(UserSession)
                .filter(UserSession.session_id == session_id)
                .first()
            )
            if session is None:
                return False
            deck_owner = self._get_deck_owner_session(db, session)
            return (
                db.query(SessionSlideDeck.id)
                .filter(SessionSlideDeck.session_id == deck_owner.id)
                .first()
                is not None
            )

    def get_slide_deck(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Get slide deck for a session with verification merged by content hash.

        Read path (dual-read period):
          1. If session_slides rows exist for the deck owner, reconstruct the
             deck dict from those rows + deck-level columns. This is the
             authoritative path once the dual-write has populated the rows.
          2. Otherwise fall back to the legacy deck_json blob. This covers
             sessions written before the dual-write landed and any edge cases
             where the dual-write was skipped (e.g. deck_dict=None saves).

        For contributor sessions, follows parent_session_id to read the
        shared slide deck from the owner's session.

        All THREE dict-returning paths — row-read, deck_json blob, and the legacy
        row-less fallback — emit ``deck_spec`` and ``findings`` unconditionally.
        Omitting either on one path would make the shape of the dict depend on
        which path a given deck happens to take, and a consumer would see
        ``undefined`` for a deck it can read perfectly well.

        Args:
            session_id: Session to get deck for

        Returns:
            Full SlideDeck dictionary (with slides array and verification) or
            None.  ``deck_spec`` is the parsed deck_spec_json (``None`` when
            absent or unparseable) and ``findings`` is one flat deck-level list of
            SlideFinding-shaped dicts (``[]`` when there are none).
        """
        from src.utils.slide_hash import compute_slide_hash

        with get_db_session() as db:
            session = self._get_session_or_raise(db, session_id)
            deck_owner = self._get_deck_owner_session(db, session)

            if not deck_owner.slide_deck:
                return None

            deck = deck_owner.slide_deck

            # ------------------------------------------------------------------
            # NEW: Try to read from session_slides rows first.
            # Any rows at all means the dual-write has run; use rows as truth.
            # ------------------------------------------------------------------
            slides_from_rows = (
                db.query(SessionSlide)
                .filter(SessionSlide.session_id == deck_owner.id)
                .order_by(SessionSlide.position)
                .all()
            )

            if slides_from_rows:
                slides_list = []
                # (record, content_hash) per slide, feeding the deck-level
                # `findings` key below.  Collected here because this is the only
                # place both halves are in hand.
                row_finding_pairs: List[Tuple[Any, str]] = []
                row_finding_indices: List[int] = []
                for list_index, slide_row in enumerate(slides_from_rows):
                    content_hash = compute_slide_hash(slide_row.html or "")
                    slide_dict: Dict[str, Any] = {
                        # `index` is part of SlideDeck.to_dict()'s per-slide shape
                        # and the frontend Slide type declares it non-optional.
                        # Derived from list order, not from row.position, so it is
                        # always a dense 0..n-1 sequence (F5 key audit).
                        "index": list_index,
                        "html": slide_row.html or "",
                        "slide_id": slide_row.slide_id,
                        "scripts": slide_row.scripts or "",
                        "speaker_notes": slide_row.speaker_notes or "",
                        "speaker_notes_source": (
                            slide_row.speaker_notes_source
                            if slide_row.speaker_notes
                            and slide_row.speaker_notes_source in ("model", "user")
                            else None
                        ),
                        "talk_track": slide_row.talk_track or "",
                        "talk_track_source": (
                            slide_row.talk_track_source
                            if slide_row.talk_track
                            and slide_row.talk_track_source in ("model", "user")
                            else None
                        ),
                        "created_by": slide_row.created_by,
                        "created_at": (
                            slide_row.created_at.isoformat() + "Z"
                            if slide_row.created_at
                            else None
                        ),
                        "modified_by": slide_row.modified_by,
                        "modified_at": (
                            slide_row.modified_at.isoformat() + "Z"
                            if slide_row.modified_at
                            else None
                        ),
                        "content_hash": content_hash,
                        "verification": None,
                    }

                    # Per-slide verification: keyed by content_hash inside the
                    # row's JSON blob. verification_record is Task 7's domain;
                    # we read it read-only here.
                    if slide_row.verification_record:
                        try:
                            verification_data = json.loads(slide_row.verification_record)
                            slide_dict["verification"] = verification_data.get(content_hash)
                        except json.JSONDecodeError:
                            pass  # leave verification=None

                    # `verification` above stays canonical and per-slide; this is
                    # a second, additive projection of the same blob into the
                    # SlideFinding shape the drawer consumes.  _parse_record
                    # never raises, so a corrupt record yields no findings.
                    row_finding_pairs.append(
                        (_parse_record(slide_row.verification_record), content_hash)
                    )
                    row_finding_indices.append(list_index)

                    slides_list.append(slide_dict)

                deck_dict: Dict[str, Any] = {
                    "title": deck.title,
                    "slide_count": len(slides_list),
                    "css": deck.css or "",
                    "external_scripts": json.loads(deck.external_scripts_json or "[]"),
                    # F5: head_meta is a real deck field (charset/viewport and any
                    # other named metas). Dropping it reverted custom viewports to
                    # SlideDeck.knit()'s hardcoded default and deleted other metas,
                    # permanently, because chat_service round-trips this dict back
                    # into deck_json.
                    "head_meta": _read_head_meta(deck),
                    "scripts": deck.scripts_content or "",
                    "slides": slides_list,
                    "created_by": deck_owner.created_by,
                    "created_at": (
                        deck.created_at.isoformat() + "Z"
                        if deck.created_at
                        else None
                    ),
                    "modified_by": deck.modified_by or deck_owner.created_by,
                    "modified_at": (
                        deck.updated_at.isoformat() + "Z"
                        if deck.updated_at
                        else None
                    ),
                    "version": deck.version,
                    # B3.2: both keys are emitted on EVERY dict-returning path of
                    # this method, unconditionally, so no consumer ever sees
                    # `undefined` — a specless deck reports None, a findingless
                    # deck reports [].
                    "deck_spec": _read_deck_spec(deck),
                    # Row path: each finding is shown on the row it was read
                    # from, so it follows its slide through a shift (#314, D7).
                    "findings": _deck_findings(
                        row_finding_pairs,
                        slide_indices=row_finding_indices,
                    ),
                }
                if deck.html_content:
                    deck_dict["html_content"] = deck.html_content

                self._resolve_deck_display_names(deck_dict)
                return deck_dict

            # ------------------------------------------------------------------
            # LEGACY: No rows yet — fall back to deck_json blob path.
            # Behaviour unchanged from pre-Task-5 code.
            # ------------------------------------------------------------------

            # Load verification map (separate from deck_json)
            verification_map = {}
            if deck.verification_map:
                try:
                    verification_map = json.loads(deck.verification_map)
                except json.JSONDecodeError:
                    logger.warning(f"Invalid verification_map JSON for session {session_id}")

            # Return full deck structure if available
            if deck.deck_json:
                deck_dict = json.loads(deck.deck_json)
                # Ensure it has required fields
                deck_dict.setdefault("title", deck.title)
                deck_dict.setdefault("slide_count", deck.slide_count)
                # F5 key parity: both read paths must emit the same key set, or the
                # path a deck happens to take changes its shape.  head_meta is part
                # of SlideDeck.to_dict()'s contract, so guarantee it here too for
                # blobs written before it was persisted.
                deck_dict.setdefault("head_meta", _read_head_meta(deck))
                # Include html_content for raw HTML debug view
                if deck.html_content:
                    deck_dict["html_content"] = deck.html_content

                # Backfill missing per-slide authorship from the deck owner
                fallback_user = deck_owner.created_by
                needs_persist = False
                created_at_fallback = deck.created_at.isoformat() + "Z" if deck.created_at else None

                # (record, content_hash) per slide for the deck-level `findings`
                # key.  There are no slide rows on this path, so the record IS the
                # deck-wide verification_map — itself a {content_hash: verdict}
                # dict, exactly the shape findings_from_record expects.
                blob_finding_pairs: List[Tuple[Any, str]] = []

                # Merge verification and backfill metadata
                for slide_index, slide in enumerate(deck_dict.get("slides", [])):
                    # F5 key parity: `index` is part of the per-slide contract.
                    slide.setdefault("index", slide_index)
                    # F5 key parity: both read paths emit speaker_notes, always a string
                    slide["speaker_notes"] = slide.get("speaker_notes") or ""
                    slide["speaker_notes_source"] = (
                        slide.get("speaker_notes_source")
                        if slide["speaker_notes"]
                        and slide.get("speaker_notes_source") in ("model", "user")
                        else None
                    )
                    slide["talk_track"] = slide.get("talk_track") or ""
                    slide["talk_track_source"] = (
                        slide.get("talk_track_source")
                        if slide["talk_track"]
                        and slide.get("talk_track_source") in ("model", "user")
                        else None
                    )
                    if slide.get("html"):
                        content_hash = compute_slide_hash(slide["html"])
                        slide["verification"] = verification_map.get(content_hash)
                        slide["content_hash"] = content_hash
                        blob_finding_pairs.append((verification_map, content_hash))

                    if not slide.get("created_by") and fallback_user:
                        slide["created_by"] = fallback_user
                        slide["created_at"] = slide.get("created_at") or created_at_fallback
                        slide["modified_by"] = slide.get("modified_by") or fallback_user
                        slide["modified_at"] = slide.get("modified_at") or created_at_fallback
                        needs_persist = True

                # Persist backfilled metadata so this is a one-time migration
                if needs_persist:
                    try:
                        deck.deck_json = json.dumps(deck_dict)
                    except Exception:
                        pass

                # Deck-level authorship metadata
                deck_dict["created_by"] = deck_owner.created_by
                deck_dict["created_at"] = deck.created_at.isoformat() + "Z" if deck.created_at else None
                deck_dict["modified_by"] = deck.modified_by or deck_owner.created_by
                deck_dict["modified_at"] = deck.updated_at.isoformat() + "Z" if deck.updated_at else None
                deck_dict["version"] = deck.version

                # B3.2 key parity, the same requirement the head_meta setdefault
                # above serves — but by ASSIGNMENT, not setdefault.  head_meta
                # genuinely lives inside the blob, so a blob copy is authoritative
                # for it.  These two do not: deck_spec's authority is the
                # deck_spec_json column and findings' is the verification records.
                # A setdefault would let a stale copy inside deck_json win — and a
                # stale copy is reachable, because the needs_persist branch a few
                # lines up re-dumps this very dict back into deck.deck_json.  These
                # assignments run AFTER that write so the derived keys are never
                # persisted into the blob in the first place.
                deck_dict["deck_spec"] = _read_deck_spec(deck)
                deck_dict["findings"] = _deck_findings(blob_finding_pairs)

                self._resolve_deck_display_names(deck_dict)
                return deck_dict

            # Legacy: return basic info without slides array
            result = {
                "title": deck.title,
                "html_content": deck.html_content,
                "scripts_content": deck.scripts_content,
                "slide_count": deck.slide_count,
                "created_by": deck_owner.created_by,
                "created_at": deck.created_at.isoformat() + "Z" if deck.created_at else None,
                "modified_by": deck.modified_by or deck_owner.created_by,
                "modified_at": deck.updated_at.isoformat() + "Z" if deck.updated_at else None,
                "version": deck.version,
                # B3.2: the third dict-returning path, and the one the parity
                # comment above does NOT already cover.  It is reachable on a live
                # session — the pre-fan-out deck write creates a deck row with no
                # deck_json and no slide rows, so the first read after the
                # architecture turn lands here and the spec view would render null.
                #
                # There is no `slides` array here to key a per-position index
                # against, which is the concrete reason `findings` is a flat
                # deck-level list: every content hash in the verification_map is
                # consulted, and each finding carries its own slideIndex.
                "deck_spec": _read_deck_spec(deck),
                "findings": _deck_findings(
                    [(verification_map, content_hash) for content_hash in verification_map]
                ),
            }
            self._resolve_deck_display_names(result)
            return result

    @staticmethod
    def _resolve_deck_display_names(deck_dict: Dict[str, Any]) -> None:
        """Replace email addresses in created_by/modified_by with SCIM display names."""
        from src.services.identity_provider import resolve_display_names

        emails: set[str] = set()
        for key in ("created_by", "modified_by"):
            if deck_dict.get(key):
                emails.add(deck_dict[key])
        for slide in deck_dict.get("slides", []):
            for key in ("created_by", "modified_by"):
                if slide.get(key):
                    emails.add(slide[key])

        if not emails:
            return

        name_map = resolve_display_names(list(emails))
        for key in ("created_by", "modified_by"):
            if deck_dict.get(key) and deck_dict[key] in name_map:
                deck_dict[key] = name_map[deck_dict[key]]
        for slide in deck_dict.get("slides", []):
            for key in ("created_by", "modified_by"):
                if slide.get(key) and slide[key] in name_map:
                    slide[key] = name_map[slide[key]]

    def write_slide_verification(
        self,
        session_id: str,
        position: int,
        verification_record: Dict[str, Any],
    ) -> None:
        """Write (merge) a verification record into the session_slides row at *position*.

        The *verification_record* argument MUST be shaped ``{content_hash: verdict}``
        — the same shape that ``get_slide_deck``'s row branch reads back:
        ``json.loads(row.verification_record).get(content_hash)``.

        Merge semantics (not assign): existing entries at other content-hash keys
        survive.  This is load-bearing: if the slide HTML is edited (new hash) and
        then reverted (old hash), the verdict for the original hash is still present
        in the row, so the reverted slide's verification is not lost.

        A whole-field assignment would also create a lost-update race when two
        verification writes arrive concurrently for the same slide (e.g. the user
        clicks Verify while an auto-verify is running).  The merge limits the damage
        to a single KEY of a single hash's verdict — the per-hash slot is merged too
        (``_merge_verdict_slots``), because it is shared between the LLM judge's flat
        payload and the graph reviewer's ``tellr_review`` entry.  The last writer for
        a given key wins, which is acceptable because the two producers write
        disjoint keys, and a repeat from the same producer is identical anyway
        (same HTML → same judge result).

        The target row follows the content verified (#314, D8): *position* is only
        a hint, read before the judge ran.  If a shift has since moved the slide,
        the verdict lands on the unique row whose HTML hashes to the record's key.

        Args:
            session_id: Session to save verification for
            position: 0-based slide position (index) the verdict was read at
            verification_record: Dict shaped ``{content_hash: verdict}``
        """
        with get_db_session() as db:
            session = self._get_session_or_raise(db, session_id)
            deck_owner = self._get_deck_owner_session(db, session)

            if not deck_owner.slide_deck:
                logger.warning(
                    "write_slide_verification: no slide deck for session %s", session_id
                )
                return

            # C2 fix: detect legacy/pre-backfill sessions (deck exists but no rows).
            # The read path falls back to the blob for row-less sessions; the write
            # path must mirror that so verdicts are not silently discarded.
            any_row_exists = (
                db.query(SessionSlide.position)
                .filter(SessionSlide.session_id == deck_owner.id)
                .first()
            ) is not None

            if not any_row_exists:
                # Legacy fallback: write to the blob (SessionSlideDeck.verification_map)
                # so get_verification_map's legacy branch can read it back.
                deck = deck_owner.slide_deck
                blob: Dict[str, Any] = {}
                if deck.verification_map:
                    try:
                        blob = json.loads(deck.verification_map)
                    except json.JSONDecodeError:
                        pass
                # Per-hash slot merge, not dict.update: the slot is shared with
                # the other producer's payload (_merge_verdict_slots).
                blob = _merge_verdict_slots(blob, verification_record)
                deck.verification_map = json.dumps(blob)
                logger.info(
                    "write_slide_verification: legacy session — wrote to blob",
                    extra={"session_id": session_id, "position": position},
                )
                return

            row = (
                db.query(SessionSlide)
                .filter(
                    and_(
                        SessionSlide.session_id == deck_owner.id,
                        SessionSlide.position == position,
                    )
                )
                .one_or_none()
            )

            # D8 (#314): a verdict follows the content it verified.  *position*
            # was read before the judge ran, and a shift (an agent insert, a UI
            # reorder) may have landed since.  The record's single key IS the
            # content hash the verdict is about, so: the row at *position* if its
            # HTML hashes to that key; else the one other row whose HTML does;
            # else *position*, as before.  A record with != 1 key has no single
            # subject to follow, and two rows sharing the hash have no unique one.
            if len(verification_record) == 1:
                from src.utils.slide_hash import compute_slide_hash

                subject_hash = next(iter(verification_record))
                if row is None or compute_slide_hash(row.html or "") != subject_hash:
                    matching = [
                        candidate
                        for candidate in db.query(SessionSlide)
                        .filter(SessionSlide.session_id == deck_owner.id)
                        .order_by(SessionSlide.position)
                        .all()
                        if compute_slide_hash(candidate.html or "") == subject_hash
                    ]
                    if len(matching) == 1:
                        logger.info(
                            "write_slide_verification: verification followed its "
                            "slide (position %d -> %d) for session %s",
                            position,
                            matching[0].position,
                            session_id,
                        )
                        row = matching[0]

            if row is None:
                # Deck has rows but not at this position — genuine caller error.
                logger.warning(
                    "write_slide_verification: no row at position %d for session %s "
                    "(deck has %d rows; position out of range)",
                    position,
                    session_id,
                    db.query(SessionSlide)
                    .filter(SessionSlide.session_id == deck_owner.id)
                    .count(),
                )
                return

            # Merge: load existing JSON blob, update with new entries, write back.
            existing: Dict[str, Any] = {}
            if row.verification_record:
                try:
                    existing = json.loads(row.verification_record)
                except json.JSONDecodeError:
                    logger.warning(
                        "write_slide_verification: invalid JSON in row, starting fresh"
                    )

            # Per-hash slot merge, not dict.update: a review write must not
            # delete the judge's rating, nor a judge write the reviewer's
            # findings (_merge_verdict_slots).
            existing = _merge_verdict_slots(existing, verification_record)
            row.verification_record = json.dumps(existing)

            content_hash = next(iter(verification_record), None)
            verdict = verification_record.get(content_hash, {}) if content_hash else {}
            logger.info(
                "Wrote slide verification (merged)",
                extra={
                    "session_id": session_id,
                    "position": position,
                    "content_hash": content_hash,
                    "score": verdict.get("score") if isinstance(verdict, dict) else None,
                },
            )

    def slides_since_cursor(
        self, session_id: str, cursor: int = 0
    ) -> List[Dict[str, Any]]:
        """Committed slides the reorder buffer has released at or above *cursor*.

        **The reorder buffer is a query, not a data structure** (spec §6.2):
        position *n* is released once every position below *n* is committed.  The
        truth is the ``session_slides`` rows, so this is inherently multi-worker
        safe — an in-process buffer would be invisible to the worker serving the
        next poll, and ``poll_chat`` may well be served by a different uvicorn
        worker from the one running the graph.

        **The prefix scan always starts at position 0, never at ``cursor``**, and
        that is the whole correctness argument.  Filtering to ``position >=
        cursor`` first and *then* scanning would make the first surviving row look
        like the start of the deck: with rows at 0, 1 and 3 and a cursor of 3,
        position 3 would be released while position 2 is still missing — a slide
        arriving out of order, which is exactly what this query exists to prevent.
        So the contiguous committed prefix is computed over every row, and
        ``cursor`` only decides how much of that prefix the caller has already
        seen.

        A **placeholder releases like any other position**: ``commit_placeholder``
        writes a real ``session_slides`` row, so it is committed here by exactly
        the same test as a real slide (the row's existence) with no special case.

        This re-implements the prefix rule that ``foreman_service``'s
        ``releasable_positions`` applies to GRAPH STATE; it does not and cannot
        call it.  ``releasable_positions(state)`` reads ``landed_positions`` /
        ``placeheld_positions`` off a turn's state, and the polling path has no
        graph state at all.  ``test_slide_release.py::TestTheTwoPrefixRulesAgree``
        drives the same position set through both and compares.

        **They agree over a turn's covered positions, and deliberately differ on
        an EDIT turn** — the scope, stated here because "the two must agree" read
        as unqualified and the guard did not establish it.  ``releasable_positions``
        is turn-scoped: an edit turn's coverage is ``target_positions``, so it
        releases only ``[5, 6]`` while this query releases 0..9 on a deck whose ten
        rows exist.  That is this query's whole purpose — a poll knows nothing
        about which turn built which row, and a client that reconnects must be able
        to fetch everything committed.  The relationship the two hold, pinned by
        that suite, is that THIS release narrowed to a turn's covered positions is
        the state-derived one.  Do not "fix" either side into the other.

        Cursor semantics: ``cursor`` is the lowest position the caller has **not**
        yet been sent, so ``0`` (the default) means "send me everything released".
        A negative cursor is treated as ``0``.  Positions are 0-based, so a caller
        that mirrors ``after_message_id``'s exclusive-after convention and passes
        the last position it received would lose position 0 — hence the inclusive
        reading, which is correct for both ``0`` and ``-1`` as an initial value.

        Args:
            session_id: Session (a contributor session resolves to the deck owner).
            cursor: Lowest position not yet delivered to this caller.

        Returns:
            Ascending list of ``{"position", "html", "scripts", "agent"}`` dicts —
            JSON-native scalars only, so the same value serialises onto a
            ``poll_chat`` response and a ``StreamEvent``.

        Raises:
            SessionNotFoundError: if session_id does not match any session.
        """
        floor = max(0, int(cursor))
        with get_db_session() as db:
            session = self._get_session_or_raise(db, session_id)
            deck_owner = self._get_deck_owner_session(db, session)

            # PHASE 1 — positions only.  The contiguity scan must start at
            # position 0 to find a gap, but it does not need a single byte of
            # payload to do it: this is an int column covered by
            # ``ix_session_slides_session_position``.  Selecting whole rows here
            # (the first form of this method) pulled every slide's HTML on every
            # poll and then discarded the sub-cursor ones in Python — a whole deck
            # over the wire every three seconds, on an app already timing out
            # under load.  A SQL ``position >= cursor`` filter would be WRONG, not
            # merely different: the lowest surviving row would read as the start of
            # the deck and release over a gap.
            positions = [
                position
                for (position,) in db.query(SessionSlide.position)
                .filter(SessionSlide.session_id == deck_owner.id)
                .order_by(SessionSlide.position)
                .all()
            ]

            window: List[int] = []
            expected = 0
            for position in positions:
                if position != expected:
                    break  # gap: nothing past this point is releasable
                expected += 1
                if position < floor:
                    continue  # already delivered to this caller
                window.append(position)

            if not window:
                return []

            # PHASE 2 — payloads for the released window ONLY.  A client re-polling
            # a finished 31-slide deck now costs 31 integers and no payload at all.
            rows = {
                row.position: row
                for row in db.query(SessionSlide)
                .filter(
                    SessionSlide.session_id == deck_owner.id,
                    SessionSlide.position.in_(window),
                )
                .all()
            }

            released: List[Dict[str, Any]] = []
            for position in window:
                row = rows.get(position)
                if row is None:
                    # Phase 1 saw it and phase 2 did not.  STOP rather than skip:
                    # returning the next position would deliver it out of order,
                    # which is the one thing this query exists to prevent.
                    break
                released.append(
                    {
                        "position": row.position,
                        "html": row.html or "",
                        "scripts": row.scripts or "",
                        "agent": row.modified_by or row.created_by,
                    }
                )
            return released

    #: How far before the client's mark a revision is still returned.  The mark
    #: is taken before this poll's reads, but a row stamped just before the mark
    #: may commit just after it; returning a revision twice is harmless (the
    #: client replaces a slide by position), missing one is not.
    REVISION_OVERLAP_S = 2.0

    def slide_revisions_since(
        self, session_id: str, cursor: int, since: Optional[float]
    ) -> List[Dict[str, Any]]:
        """Already-delivered slides whose row was rewritten after *since*.

        The reorder buffer (:meth:`slides_since_cursor`) releases each position
        ONCE.  Since a slide's builder draft is committed before its review
        (``slide_pipeline_node``), the row a client received may later be
        replaced by its reviewed or fixed version within the same turn; this is
        how a polling client learns of that.

        Only positions BELOW *cursor* are considered — anything at or above it
        is still the reorder buffer's to release, with its latest content.
        *since* is the ``revision_mark`` the previous poll returned (epoch
        seconds, naive UTC like ``modified_at``); ``None`` means the client has
        no mark yet, so it has received nothing that could have been revised.

        Args:
            session_id: Session (a contributor session resolves to the deck owner).
            cursor: Lowest position not yet delivered to this caller.
            since: The previous poll's ``revision_mark``, or ``None``.

        Returns:
            Ascending list shaped exactly like :meth:`slides_since_cursor`'s.

        Raises:
            SessionNotFoundError: if session_id does not match any session.
        """
        ceiling = max(0, int(cursor))
        if since is None or ceiling == 0:
            return []
        threshold = datetime.utcfromtimestamp(float(since) - self.REVISION_OVERLAP_S)
        with get_db_session() as db:
            session = self._get_session_or_raise(db, session_id)
            deck_owner = self._get_deck_owner_session(db, session)
            rows = (
                db.query(SessionSlide)
                .filter(
                    SessionSlide.session_id == deck_owner.id,
                    SessionSlide.position < ceiling,
                    SessionSlide.modified_at > threshold,
                )
                .order_by(SessionSlide.position)
                .all()
            )
            return [
                {
                    "position": row.position,
                    "html": row.html or "",
                    "scripts": row.scripts or "",
                    "agent": row.modified_by or row.created_by,
                }
                for row in rows
            ]

    def get_verification_map(self, session_id: str) -> Dict[str, Any]:
        """Aggregate the verification map from per-row session_slides records.

        Preferred path (dual-read): if any ``session_slides`` rows exist for
        the deck owner, walk them in position order, parse each row's
        ``verification_record`` (shaped ``{content_hash: verdict}``), and merge
        all entries into one flat ``{content_hash: verdict}`` dict.  A single
        row may carry multiple hashes (edit → new hash, revert → old hash both
        survive in the same row), so all keys are merged, not just the
        current-hash entry.

        Legacy fallback: if no rows exist yet (pre-backfill sessions), fall back
        to reading ``SessionSlideDeck.verification_map`` exactly as before.
        This mirrors Task 5's get_slide_deck behaviour (prefers rows, falls back
        to blob) so that mixed-state deployments keep working.

        Callers: ``chat_service.py:2150`` (feeds create_version) and
        ``slides.py:639`` (feeds update_version_verification).  Both expect the
        flat ``{content_hash: verdict}`` shape, which this returns.

        Args:
            session_id: Session to get verification map for

        Returns:
            Dictionary mapping content hashes to verification results
        """
        with get_db_session() as db:
            session = self._get_session_or_raise(db, session_id)
            deck_owner = self._get_deck_owner_session(db, session)

            if not deck_owner.slide_deck:
                return {}

            # Preferred: aggregate from per-row records.
            slides_rows = (
                db.query(SessionSlide)
                .filter(SessionSlide.session_id == deck_owner.id)
                .order_by(SessionSlide.position)
                .all()
            )

            if slides_rows:
                merged: Dict[str, Any] = {}
                for row in slides_rows:
                    if row.verification_record:
                        try:
                            row_data = json.loads(row.verification_record)
                            if isinstance(row_data, dict):
                                merged.update(row_data)
                        except json.JSONDecodeError:
                            logger.warning(
                                "get_verification_map: invalid JSON in row at position %d",
                                row.position,
                            )
                return merged

            # Legacy fallback: no rows yet, read the blob.
            if not deck_owner.slide_deck.verification_map:
                return {}
            try:
                return json.loads(deck_owner.slide_deck.verification_map)
            except json.JSONDecodeError:
                logger.warning(f"Invalid verification_map JSON for session {session_id}")
                return {}

    # Version/Save Point operations
    VERSION_LIMIT = 40  # Maximum save points per session

    def create_version(
        self,
        session_id: str,
        description: str,
        deck_dict: Dict[str, Any],
        verification_map: Optional[Dict[str, Any]] = None,
        chat_history: Optional[List[Dict[str, Any]]] = None,
        *,
        request_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create a new save point (version) for the slide deck.

        If version limit is exceeded, the oldest version is deleted.
        Version numbers are never reused - they continue incrementing.

        Args:
            session_id: Session to create version for
            description: Auto-generated description of the change
            deck_dict: Complete deck snapshot
            verification_map: Verification results at time of snapshot
            chat_history: Chat messages up to this point (auto-captured if not provided)
            request_id: The turn this save point belongs to, for a caller outside
                the turn's context (the graph turn's end-of-turn save point).

        Returns:
            Version info dictionary

        Raises:
            TurnFencedError: If the turn this save point belongs to was stopped
        """
        # An html-it save point carries its story in deck_dict; count its topics.
        story = deck_dict.get(htmlit_deck.STORY_KEY)
        if story is not None:
            deck_dict = {**deck_dict, "slide_count": htmlit_deck.topic_count(story)}

        with get_db_session() as db:
            fence_turn_write(db, request_id)
            session = self._get_session_or_raise(db, session_id)
            deck_owner = self._get_deck_owner_session(db, session)

            # Get the next version number
            max_version = (
                db.query(SlideDeckVersion.version_number)
                .filter(SlideDeckVersion.session_id == deck_owner.id)
                .order_by(SlideDeckVersion.version_number.desc())
                .first()
            )
            next_version = (max_version[0] + 1) if max_version else 1

            # Check version limit and delete oldest if needed
            version_count = (
                db.query(SlideDeckVersion)
                .filter(SlideDeckVersion.session_id == deck_owner.id)
                .count()
            )
            if version_count >= self.VERSION_LIMIT:
                # Delete the oldest version
                oldest = (
                    db.query(SlideDeckVersion)
                    .filter(SlideDeckVersion.session_id == deck_owner.id)
                    .order_by(SlideDeckVersion.version_number.asc())
                    .first()
                )
                if oldest:
                    db.delete(oldest)
                    logger.info(
                        "Deleted oldest version due to limit",
                        extra={
                            "session_id": session_id,
                            "deleted_version": oldest.version_number,
                        },
                    )

            # Capture chat history from the requesting session (private to them)
            if chat_history is None:
                chat_history = [
                    {
                        "id": m.id,
                        "role": m.role,
                        "content": m.content,
                        "message_type": m.message_type,
                        "created_at": m.created_at.isoformat(),
                    }
                    for m in session.messages
                    if is_transcript_message(m.message_type)
                ]

            # Create new version on the deck owner's session.
            # deck_spec_json is snapshotted so that restore_version can copy it
            # back (C9): a restored deck must be paired with the spec that
            # described it, or PR3's §4.4 trigger would "correct" the slides to
            # match a stale spec, silently undoing the restore.
            deck_spec_json_snapshot = (
                deck_owner.slide_deck.deck_spec_json
                if deck_owner.slide_deck
                else None
            )
            version = SlideDeckVersion(
                session_id=deck_owner.id,
                version_number=next_version,
                description=description,
                deck_json=json.dumps(deck_dict),
                verification_map_json=json.dumps(verification_map) if verification_map else None,
                chat_history_json=json.dumps(chat_history) if chat_history else None,
                deck_spec_json=deck_spec_json_snapshot,
            )
            db.add(version)
            db.flush()

            logger.info(
                "Created save point",
                extra={
                    "session_id": session_id,
                    "version_number": next_version,
                    "description": description,
                    "message_count": len(chat_history) if chat_history else 0,
                },
            )

            return {
                "version_number": version.version_number,
                "description": version.description,
                "created_at": version.created_at.isoformat(),
                "slide_count": deck_dict.get("slide_count", len(deck_dict.get("slides", []))),
                "message_count": len(chat_history) if chat_history else 0,
            }

    def update_latest_version(
        self,
        session_id: str,
        deck_dict: Dict[str, Any],
        verification_map: Optional[Dict[str, Any]] = None,
    ) -> Optional[int]:
        """Overwrite the deck and verification map of the session's latest save point in place.

        Resolves the deck owner as ``create_version`` does, so a contributor's hand
        save folds into the owner's save point. Only ``deck_json`` and
        ``verification_map_json`` change; description, created_at, chat history and
        the spec snapshot stay as they were.

        Returns:
            The version_number written, or None when the session has no versions.
        """
        with get_db_session() as db:
            session = self._get_session_or_raise(db, session_id)
            deck_owner = self._get_deck_owner_session(db, session)

            version = (
                db.query(SlideDeckVersion)
                .filter(SlideDeckVersion.session_id == deck_owner.id)
                .order_by(SlideDeckVersion.version_number.desc())
                .first()
            )
            if not version:
                return None

            version.deck_json = json.dumps(deck_dict)
            version.verification_map_json = (
                json.dumps(verification_map) if verification_map else None
            )
            db.flush()

            logger.info(
                "Updated latest save point in place",
                extra={
                    "session_id": session_id,
                    "version_number": version.version_number,
                },
            )
            return version.version_number

    def update_version_verification(
        self,
        session_id: str,
        version_number: int,
        verification_map: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Update the verification_map on an existing save point.

        Called after auto-verification completes to backfill results onto
        a save point that was created before verification ran.

        Args:
            session_id: Session that owns the version
            version_number: Version to update
            verification_map: New verification results to store

        Returns:
            Updated version info

        Raises:
            SessionNotFoundError: If session doesn't exist
            ValueError: If version not found
        """
        with get_db_session() as db:
            session = self._get_session_or_raise(db, session_id)
            deck_owner = self._get_deck_owner_session(db, session)

            version = (
                db.query(SlideDeckVersion)
                .filter(
                    SlideDeckVersion.session_id == deck_owner.id,
                    SlideDeckVersion.version_number == version_number,
                )
                .first()
            )

            if not version:
                raise ValueError(f"Version {version_number} not found")

            version.verification_map_json = json.dumps(verification_map)
            db.flush()

            logger.info(
                "Updated verification on save point",
                extra={
                    "session_id": session_id,
                    "version_number": version_number,
                    "verification_entries": len(verification_map),
                },
            )

            return {
                "version_number": version.version_number,
                "description": version.description,
                "verification_entries": len(verification_map),
            }

    def list_versions(self, session_id: str) -> List[Dict[str, Any]]:
        """List all save points for a session's slide deck.

        For contributor sessions, returns the parent's versions.

        Args:
            session_id: Session to list versions for

        Returns:
            List of version info dictionaries (newest first)
        """
        with get_db_session() as db:
            session = self._get_session_or_raise(db, session_id)
            deck_owner = self._get_deck_owner_session(db, session)

            versions = (
                db.query(SlideDeckVersion)
                .filter(SlideDeckVersion.session_id == deck_owner.id)
                .order_by(SlideDeckVersion.version_number.desc())
                .all()
            )

            result = []
            for v in versions:
                deck_dict = json.loads(v.deck_json) if v.deck_json else {}
                result.append({
                    "version_number": v.version_number,
                    "description": v.description,
                    "created_at": v.created_at.isoformat(),
                    "slide_count": deck_dict.get("slide_count", len(deck_dict.get("slides", []))),
                })

            return result

    def get_version(self, session_id: str, version_number: int) -> Optional[Dict[str, Any]]:
        """Get a specific version for preview.

        For contributor sessions, reads from the parent's versions.

        Args:
            session_id: Session to get version from
            version_number: Version number to retrieve

        Returns:
            Version data including full deck snapshot, or None if not found
        """
        with get_db_session() as db:
            session = self._get_session_or_raise(db, session_id)
            deck_owner = self._get_deck_owner_session(db, session)

            version = (
                db.query(SlideDeckVersion)
                .filter(
                    SlideDeckVersion.session_id == deck_owner.id,
                    SlideDeckVersion.version_number == version_number,
                )
                .first()
            )

            if not version:
                return None

            deck_dict = json.loads(version.deck_json) if version.deck_json else {}
            verification_map = (
                json.loads(version.verification_map_json)
                if version.verification_map_json
                else {}
            )

            # Merge verification into slides by content hash
            from src.utils.slide_hash import compute_slide_hash

            for slide in deck_dict.get("slides", []):
                if slide.get("html"):
                    content_hash = compute_slide_hash(slide["html"])
                    slide["verification"] = verification_map.get(content_hash)
                    slide["content_hash"] = content_hash

            # Substitute {{image:ID}} + {{ds-asset:ID}} placeholders with base64 for
            # client. ds-asset resolution is scoped to the session's active design
            # system so a foreign handle cannot leak another system's bytes.
            from src.api.services.chat_service import resolve_active_design_system_id
            from src.utils.ds_asset_utils import substitute_deck_dict_ds_assets
            from src.utils.handle_memory import strip_deck_handle_memory
            from src.utils.image_utils import substitute_deck_dict_images

            from src.utils.slide_number_tokens import substitute_deck_slide_numbers

            substitute_deck_slide_numbers(deck_dict)
            # The handles a slide's saves dropped are the server's alone (handle_memory).
            strip_deck_handle_memory(deck_dict)
            ds_id = resolve_active_design_system_id(session_id)
            substitute_deck_dict_images(deck_dict, db)
            substitute_deck_dict_ds_assets(deck_dict, db, design_system_id=ds_id)

            # Parse chat history for preview
            chat_history = (
                json.loads(version.chat_history_json)
                if version.chat_history_json
                else []
            )

            return {
                "version_number": version.version_number,
                "description": version.description,
                "created_at": version.created_at.isoformat(),
                "deck": deck_dict,
                "verification_map": verification_map,
                "chat_history": chat_history,
            }

    def restore_version(self, session_id: str, version_number: int) -> Dict[str, Any]:
        """Restore deck to a specific version and delete all newer versions.

        For contributor sessions, operates on the parent's versions and deck.

        Args:
            session_id: Session to restore
            version_number: Version to restore to

        Returns:
            Restored deck dictionary

        Raises:
            ValueError: If version not found
        """
        self.require_editing_lock(session_id)

        with get_db_session() as db:
            session = self._get_session_or_raise(db, session_id)
            deck_owner = self._get_deck_owner_session(db, session)

            # Get the version to restore
            version = (
                db.query(SlideDeckVersion)
                .filter(
                    SlideDeckVersion.session_id == deck_owner.id,
                    SlideDeckVersion.version_number == version_number,
                )
                .first()
            )

            if not version:
                raise ValueError(f"Version {version_number} not found")

            # Delete all versions newer than the restored one
            deleted_count = (
                db.query(SlideDeckVersion)
                .filter(
                    SlideDeckVersion.session_id == deck_owner.id,
                    SlideDeckVersion.version_number > version_number,
                )
                .delete()
            )

            # Parse the deck data
            deck_dict = json.loads(version.deck_json) if version.deck_json else {}
            verification_map = (
                json.loads(version.verification_map_json)
                if version.verification_map_json
                else {}
            )
            chat_history = (
                json.loads(version.chat_history_json)
                if version.chat_history_json
                else []
            )

            # Merge verification into slides by content hash
            from src.utils.slide_hash import compute_slide_hash

            for slide in deck_dict.get("slides", []):
                if slide.get("html"):
                    content_hash = compute_slide_hash(slide["html"])
                    slide["verification"] = verification_map.get(content_hash)
                    slide["content_hash"] = content_hash

            # Delete messages created after this save point
            deleted_messages = 0
            if version.created_at:
                deleted_messages = (
                    db.query(SessionMessage)
                    .filter(
                        SessionMessage.session_id == session.id,
                        SessionMessage.created_at > version.created_at,
                    )
                    .delete()
                )

            # Update the current slide deck in database (use deck_owner for
            # contributor sessions whose own slide_deck is None).
            #
            # C7: re-materialise session_slides rows from the restored deck.
            # Task 5's read path prefers rows whenever ANY exist, so writing
            # only deck_json (the old behaviour) leaves the read path serving
            # stale rows — the user clicks Restore and the deck does not change.
            #
            # C9: copy deck_spec_json back so the restored deck is paired with
            # the spec that described it.  Without this, PR3's §4.4 trigger
            # would "correct" the slides to match a stale spec, undoing the
            # restore silently.
            if deck_owner.slide_deck:
                deck = deck_owner.slide_deck

                # --- deck-level columns ---
                # An html-it deck row never carries the story-bearing blob: its
                # story lives in htmlit_decks, and save_story updates only the
                # title and slide_count columns, so a blob here would go stale
                # and the slides read (which prefers it) would serve it.
                if htmlit_deck.STORY_KEY in deck_dict:
                    deck.deck_json = None
                else:
                    deck.deck_json = version.deck_json
                deck.verification_map = version.verification_map_json
                deck.title = deck_dict.get("title")
                deck.slide_count = deck_dict.get(
                    "slide_count", len(deck_dict.get("slides", []))
                )
                deck.updated_at = datetime.utcnow()
                deck.version = (getattr(deck, "version", None) or 0) + 1

                # An html-it save point also puts its story back (a no-op
                # when the save point carries none).
                htmlit_deck.restore_from_save_point(db, deck_owner.id, deck_dict)

                # C9 — spec copy-back.
                # Use getattr for compatibility with mock objects in existing tests
                # that predate the deck_spec_json column addition (Task 1).
                deck.deck_spec_json = getattr(version, "deck_spec_json", None)

                # C7 / I1 — deck-level presentation columns.
                # These power the row-read path's export chain; restoring deck_json
                # alone leaves the row path serving the post-edit stylesheet,
                # external scripts list, and chart bootstrap JS.
                deck.css = deck_dict.get("css") or ""
                deck.external_scripts_json = json.dumps(
                    deck_dict.get("external_scripts") or []
                )
                deck.scripts_content = deck_dict.get("scripts") or ""
                # F5 — head_meta is deck-level presentation state like css; the
                # save point carries it inside deck_json, so lift it back out.
                deck.head_meta_json = json.dumps(deck_dict.get("head_meta") or {})

                # C7 — per-slide row re-materialisation via the shared row writer,
                # so restore and the dual-write cannot diverge again.
                restored_slides = deck_dict.get("slides") or []
                now_dt = datetime.utcnow()

                # C1: MERGE the save point's verdict for each slide's hash into
                # whatever record followed the slide to its position.  When the
                # save-point map has no entry (the normal ordering — the user
                # verifies AFTER creating the save point) nothing is written over
                # the attributed record, so post-save-point verdicts survive.
                restored_incoming: Dict[int, Dict[str, Any]] = {}
                for position, slide_dict in enumerate(restored_slides):
                    slide_hash = compute_slide_hash(slide_dict.get("html") or "")
                    restored_verdict = verification_map.get(slide_hash)
                    if restored_verdict is not None:
                        restored_incoming[position] = {slide_hash: restored_verdict}

                # Attribution FIRST (F1/F2) inside the shared writer: a restore can
                # reorder slides relative to the current rows, so each slide's
                # existing verification record must follow it rather than stay on
                # its old position.  Phantom rows beyond the restored slide count
                # are pruned there too.
                _rewrite_slide_rows(
                    db,
                    deck_owner.id,
                    restored_slides,
                    now_dt=now_dt,
                    # No author_fallback: a restore replays stored authorship and
                    # has no "current writer" to attribute slides to.
                    author_fallback=None,
                    incoming=restored_incoming,
                )

                db.flush()
                restore_mutation = DeckMutationContext(
                    actor=MutationActor(session.session_id, session.graph_release_id),
                    operation="restore_version",
                    object_type="deck",
                )
                record_shared_deck_mutation(
                    db,
                    requesting_session=session,
                    deck_owner=deck_owner,
                    deck=deck,
                    actor=restore_mutation.actor,
                    operation=restore_mutation.operation,
                    object_type=restore_mutation.object_type,
                    object_id=restore_mutation.object_id,
                )

            logger.info(
                "Restored to save point",
                extra={
                    "session_id": session_id,
                    "version_number": version_number,
                    "deleted_newer_versions": deleted_count,
                    "deleted_messages": deleted_messages,
                },
            )

            _restore_result = {
                "version_number": version_number,
                "description": version.description,
                # Rendered once the restore has committed (below).
                "deck": deck_dict,
                "verification_map": verification_map,
                "chat_history": chat_history,
                "deleted_versions": deleted_count,
                "deleted_messages": deleted_messages,
            }

        # The client's copy, read in its own session after the commit: the rows and
        # the snapshot keep their tokens and handles.
        _restore_result["deck"] = _restore_response_deck(deck_dict, session_id)

        # D6a: discard the pending spec-review marker unconditionally, AFTER the
        # restore has committed.  The deck those pending edits described no longer
        # exists; the restored version carries its own authoritative deck_spec_json
        # snapshot.  discard_marker swallows exceptions so a marker-discard failure
        # cannot undo the restore's successful response.
        from src.services.spec_sync import discard_marker  # local: avoids circular import
        discard_marker(session_id)

        return _restore_result

    def get_current_version_number(self, session_id: str) -> Optional[int]:
        """Get the current (latest) version number for a session's slide deck.

        For contributor sessions, returns the parent's latest version.

        Args:
            session_id: Session to check

        Returns:
            Latest version number or None if no versions exist
        """
        with get_db_session() as db:
            session = self._get_session_or_raise(db, session_id)
            deck_owner = self._get_deck_owner_session(db, session)

            max_version = (
                db.query(SlideDeckVersion.version_number)
                .filter(SlideDeckVersion.session_id == deck_owner.id)
                .order_by(SlideDeckVersion.version_number.desc())
                .first()
            )

            return max_version[0] if max_version else None

    # ------------------------------------------------------------------
    # Session editing lock — first user to open a shared session gets
    # exclusive editing rights. Others see a "locked by X" banner.
    # The lock auto-expires if the holder stops sending heartbeats.
    # ------------------------------------------------------------------
    EDITING_LOCK_TIMEOUT_SECONDS = 45  # safety net for browser crashes when heartbeat stops

    def _live_generation_holder(
        self,
        db: Session,
        deck_owner: UserSession,
        *,
        live_only: bool = False,
        other_than: Optional[str] = None,
    ) -> Optional[str]:
        """Who a live Agent generation holds *deck_owner*'s deck for, or ``None``.

        The newest ``GenerationSnapshot`` on the deck whose request is live
        (``pending``/``running``) or, unless *live_only*, whose own state is
        ``restore_failed`` (a failed restore keeps the deck locked to its sender);
        a snapshot of the request *other_than* does not count.  Returns the actor
        session's ``created_by``: the string ``get_current_user()`` returns and
        ``locked_by`` stores.  A monolith turn writes no snapshot, so it holds
        nothing.
        """
        base, where = generation_hold_clause(deck_owner.id, live_only=live_only)
        if other_than is not None:
            where = (*where, GenerationSnapshot.request_id != other_than)
        row = db.execute(
            base.add_columns(UserSession.created_by)
            .join(UserSession, UserSession.id == GenerationSnapshot.actor_session_pk)
            .where(*where)
            .order_by(GenerationSnapshot.id.desc())
            .limit(1)
        ).first()
        return row[1] if row else None

    def live_generation_holder(
        self, session_id: str, *, live_only: bool = False
    ) -> Optional[str]:
        """Who holds *session_id*'s deck through a live generation, or ``None``.

        Opens its own short transaction (the caller's connection stays untouched);
        a missing session holds nothing.  See :meth:`_live_generation_holder`.
        """
        with get_db_session() as db:
            session = (
                db.query(UserSession).filter(UserSession.session_id == session_id).first()
            )
            if session is None:
                return None
            owner = self._get_deck_owner_session(db, session)
            return self._live_generation_holder(db, owner, live_only=live_only)

    def require_editing_lock(self, session_id: str) -> None:
        """Raise PermissionError if another user holds an active editing lock.

        Call this before any slide mutation (create, edit, delete, reorder,
        restore) to enforce exclusive editing.
        """
        from src.core.user_context import get_current_user

        with get_db_session() as db:
            session = self._get_session_or_raise(db, session_id)
            deck_owner = self._get_deck_owner_session(db, session)
            if not deck_owner.slide_deck:
                return
            deck = deck_owner.slide_deck
            current_user = get_current_user()
            holder = self._live_generation_holder(db, deck_owner)
            if holder and holder != current_user:
                from src.services.identity_provider import resolve_display_name
                raise PermissionError(f"Session is locked by {resolve_display_name(holder)}")
            if deck.locked_by and deck.locked_by != current_user and deck.locked_at:
                age = (datetime.utcnow() - deck.locked_at).total_seconds()
                if age < self.EDITING_LOCK_TIMEOUT_SECONDS:
                    from src.services.identity_provider import resolve_display_name
                    raise PermissionError(
                        f"Session is locked by {resolve_display_name(deck.locked_by)}"
                    )

    def acquire_editing_lock(self, session_id: str, user: str) -> dict:
        """Try to acquire the editing lock before a mutation.

        Returns a dict with {"acquired": bool, "locked_by": str|None}.
        If another user holds a non-expired lock, acquisition fails.
        If the same user re-acquires, the lock is refreshed.
        """
        with get_db_session() as db:
            session = self._get_session_or_raise(db, session_id)
            deck_owner = self._get_deck_owner_session(db, session)

            if not deck_owner.slide_deck:
                return {"acquired": True, "locked_by": None}

            deck = deck_owner.slide_deck
            now = datetime.utcnow()

            holder = self._live_generation_holder(db, deck_owner)
            if holder and holder != user:
                from src.services.identity_provider import resolve_display_name
                return {"acquired": False, "locked_by": resolve_display_name(holder)}

            if deck.locked_by and deck.locked_by != user:
                if deck.locked_at:
                    age = (now - deck.locked_at).total_seconds()
                    if age < self.EDITING_LOCK_TIMEOUT_SECONDS:
                        from src.services.identity_provider import resolve_display_name
                        return {"acquired": False, "locked_by": resolve_display_name(deck.locked_by)}
                # Stale lock — take it over

            deck.locked_by = user
            deck.locked_at = now
            logger.info("Editing lock acquired", extra={"session_id": session_id, "user": user})
            from src.services.identity_provider import resolve_display_name
            return {"acquired": True, "locked_by": resolve_display_name(user)}

    def release_editing_lock(self, session_id: str, user: str) -> None:
        """Release the editing lock (called on session close / navigation away)."""
        with get_db_session() as db:
            session = (
                db.query(UserSession)
                .filter(UserSession.session_id == session_id)
                .first()
            )
            if not session:
                return

            deck_owner = self._get_deck_owner_session(db, session)
            if not deck_owner.slide_deck:
                return

            deck = deck_owner.slide_deck
            if deck.locked_by == user or deck.locked_by is None:
                deck.locked_by = None
                deck.locked_at = None
                logger.info("Editing lock released", extra={"session_id": session_id, "user": user})

    def heartbeat_editing_lock(self, session_id: str, user: str) -> bool:
        """Renew the lock timestamp. Returns False if user no longer holds the lock."""
        with get_db_session() as db:
            session = (
                db.query(UserSession)
                .filter(UserSession.session_id == session_id)
                .first()
            )
            if not session:
                return False

            deck_owner = self._get_deck_owner_session(db, session)
            if not deck_owner.slide_deck:
                return False

            deck = deck_owner.slide_deck
            if deck.locked_by != user:
                return False

            deck.locked_at = datetime.utcnow()
            return True

    def get_editing_lock_status(self, session_id: str) -> dict:
        """Check who holds the editing lock.

        Returns {"locked": bool, "locked_by": str|None, "locked_by_email": str|None}.
        """
        with get_db_session() as db:
            session = (
                db.query(UserSession)
                .filter(UserSession.session_id == session_id)
                .first()
            )
            if not session:
                return {"locked": False, "locked_by": None, "locked_by_email": None}

            deck_owner = self._get_deck_owner_session(db, session)
            if not deck_owner.slide_deck:
                return {"locked": False, "locked_by": None, "locked_by_email": None}

            deck = deck_owner.slide_deck
            holder = self._live_generation_holder(db, deck_owner)
            if holder:
                from src.services.identity_provider import resolve_display_name
                return {
                    "locked": True,
                    "locked_by": resolve_display_name(holder),
                    "locked_by_email": holder,
                }
            if not deck.locked_by:
                return {"locked": False, "locked_by": None, "locked_by_email": None}

            if deck.locked_at:
                age = (datetime.utcnow() - deck.locked_at).total_seconds()
                if age >= self.EDITING_LOCK_TIMEOUT_SECONDS:
                    deck.locked_by = None
                    deck.locked_at = None
                    return {"locked": False, "locked_by": None, "locked_by_email": None}

            from src.services.identity_provider import resolve_display_name
            return {
                "locked": True,
                "locked_by": resolve_display_name(deck.locked_by),
                "locked_by_email": deck.locked_by,
            }

    # Session locking for concurrent request handling
    def acquire_session_lock(
        self, session_id: str, timeout_seconds: int = SESSION_LOCK_TIMEOUT_SECONDS
    ) -> bool:
        """Try to acquire processing lock for a session.

        Uses database-level locking to work across multiple uvicorn workers.

        Args:
            session_id: Session to lock
            timeout_seconds: Max time a lock can be held before considered stale

        Returns:
            True if lock acquired (or session doesn't exist yet), False if session is already locked
        """
        with get_db_session() as db:
            try:
                session = (
                    db.query(UserSession)
                    .filter(UserSession.session_id == session_id)
                    .with_for_update(nowait=False)
                    .first()
                )
            except Exception:
                session = (
                    db.query(UserSession)
                    .filter(UserSession.session_id == session_id)
                    .first()
                )

            if not session:
                logger.info(
                    "Session not found for locking, allowing auto-creation",
                    extra={"session_id": session_id},
                )
                return True

            if session.is_processing:
                if session.processing_started_at:
                    age = (datetime.utcnow() - session.processing_started_at).total_seconds()
                    if age < timeout_seconds:
                        return False
                # Stale lock - proceed to acquire

            session.is_processing = True
            session.processing_started_at = datetime.utcnow()
            session.processing_request_id = None

            logger.info(
                "Acquired session lock",
                extra={"session_id": session_id},
            )
            return True

    def refresh_session_lock(self, session_id: str, request_id: Optional[str] = None) -> bool:
        """Keep a held processing lock live: set ``processing_started_at`` to now.

        A lock goes stale after ``SESSION_LOCK_TIMEOUT_SECONDS``, but a graph turn may
        run far longer and a queued turn waits before it starts.  The chat job queue
        calls this for every turn its process holds
        (``job_queue.refresh_job_session_locks_once``), so a lock outlives the timeout
        only while its turn is running and not yet timed out, or queued for less than
        its hard timeout.  Only a lock still held (``is_processing``) is refreshed; a
        released lock is never revived.  With ``request_id``, only while that request
        owns the lock (``processing_request_id``); without it, as before.

        Returns:
            True if a held lock was refreshed.
        """
        conditions = [
            UserSession.session_id == session_id,
            UserSession.is_processing.is_(True),
        ]
        if request_id is not None:
            conditions.append(UserSession.processing_request_id == request_id)
        with get_db_session() as db:
            updated = (
                db.query(UserSession)
                .filter(*conditions)
                .update(
                    {UserSession.processing_started_at: datetime.utcnow()},
                    synchronize_session=False,
                )
            )
            return bool(updated)

    def bind_session_lock(self, session_id: str, request_id: str) -> None:
        """Record which request owns the held lock (only where ``is_processing``)."""
        with get_db_session() as db:
            db.execute(
                update(UserSession)
                .where(
                    UserSession.session_id == session_id,
                    UserSession.is_processing.is_(True),
                )
                .values(processing_request_id=request_id)
                .execution_options(synchronize_session=False)
            )

    def release_session_lock(
        self, session_id: str, request_id: Optional[str] = None
    ) -> bool:
        """Release processing lock for a session.

        With ``request_id`` the release is one conditional UPDATE and happens only
        while that request still owns the lock; without it, as before.

        Returns:
            True if a lock was released.
        """
        with get_db_session() as db:
            conditions = [
                UserSession.session_id == session_id,
                UserSession.is_processing.is_(True),
            ]
            if request_id is not None:
                conditions.append(UserSession.processing_request_id == request_id)
            result = db.execute(
                update(UserSession)
                .where(*conditions)
                .values(
                    is_processing=False,
                    processing_started_at=None,
                    processing_request_id=None,
                )
                .execution_options(synchronize_session=False)
            )
            released = result.rowcount == 1

        if released:
            logger.info(
                "Released session lock",
                extra={"session_id": session_id},
            )
        return released

    # Chat request operations (for polling-based streaming)
    def create_chat_request(
        self,
        session_id: str,
        created_by: Optional[str] = None,
    ) -> str:
        """Create a new chat request, return request_id.

        Requires the route or service boundary to have created the session.

        Args:
            session_id: Session to create request for
            created_by: Username of the authenticated user

        Returns:
            Generated request_id
        """
        request_id = secrets.token_urlsafe(24)

        with get_db_session() as db:
            session = self._get_session_or_raise(db, session_id)

            chat_request = ChatRequest(
                request_id=request_id,
                session_id=session.id,
                status="pending",
            )
            db.add(chat_request)
            db.flush()

            logger.info(
                "Created chat request",
                extra={"request_id": request_id, "session_id": session_id},
            )

            return request_id

    # The all-or-nothing lifecycle of an Agent deck's async turn.  generation_rollback
    # imports this module at its top, so it is imported lazily here (no cycle).

    def get_deck_mode(self, session_id: str) -> Optional[str]:
        """The stored Deck Mode of *session_id*'s deck (NULL = not chosen yet). Read-only.

        Read off the deck OWNER's row, through the same owner hop
        ``chat_service.resolve_engine_mode`` takes: a contributor inherits it.

        Raises:
            SessionNotFoundError: the session (or its deck owner) is missing.
        """
        with get_db_session() as db:
            session = self._get_session_or_raise(db, session_id)
            return self._get_deck_owner_session(db, session).deck_mode

    def begin_generation(self, session_id: str, request_id: str) -> None:
        """Enter on an Agent deck: refuse, or take the turn's generation snapshot.

        One transaction, whose first lock is the deck owner's
        ``session_slide_decks`` row (``FOR UPDATE``; a no-op on SQLite), as
        ``_refuse_during_an_arc_review`` takes it.  That lock is what serialises
        Enter against the arc-review sweeper's claim and against another Enter on
        the deck.  A deck with no row yet (a first generation) locks the owner's
        ``user_sessions`` row instead: there is nothing else to queue on.  Then:

        - another request's live generation on the deck refuses
          (``GenerationRefusedError.GENERATION_IN_FLIGHT``, naming its sender):
          the route's holder checks ran before this lock, so two Enters in that
          window (the owner's and a contributor's, each in their own session)
          both passed them.  Only one generation per deck;
        - a failed restore pending on the deck refuses
          (``GenerationRefusedError.RESTORE_PENDING``): a snapshot now would
          capture the deck the failed restore left;
        - an arc review holding a live claim on it refuses
          (``GenerationRefusedError.ARC_REVIEW_IN_FLIGHT``): its graph turn takes
          no session lock;
        - otherwise the snapshot is taken in this transaction, before the user
          message (which locks the deck mode on a first message).

        Raises:
            GenerationRefusedError: refused; nothing was written.
            SessionNotFoundError: the session (or its deck owner) is missing.
        """
        from src.services.generation_rollback import (
            has_pending_restore,
            take_generation_snapshot,
        )
        from src.services.spec_sync import review_in_flight

        with get_db_session() as db:
            session = self._get_session_or_raise(db, session_id)
            owner = self._get_deck_owner_session(db, session)
            deck = (
                db.query(SessionSlideDeck)
                .filter(SessionSlideDeck.session_id == owner.id)
                .with_for_update()
                .first()
            )
            if deck is None:
                # Nothing to lock but the owner's row.  Only when there is no deck
                # row: the turn writers take user_sessions BEFORE the deck row, so
                # holding the deck row while waiting for this one could deadlock.
                (
                    db.query(UserSession.id)
                    .filter(UserSession.id == owner.id)
                    .with_for_update()
                    .first()
                )
            # A fresh statement after the lock: it sees an Enter that committed
            # its snapshot while this one queued.
            holder = self._live_generation_holder(
                db, owner, live_only=True, other_than=request_id
            )
            if holder is not None:
                raise GenerationRefusedError(
                    GenerationRefusedError.GENERATION_IN_FLIGHT, holder=holder
                )
            if has_pending_restore(session_id):
                raise GenerationRefusedError(GenerationRefusedError.RESTORE_PENDING)
            if deck is not None and review_in_flight(deck, datetime.utcnow()):
                raise GenerationRefusedError(GenerationRefusedError.ARC_REVIEW_IN_FLIGHT)
            take_generation_snapshot(db, request_id=request_id, session_id=session_id)

    def discard_generation_snapshot(self, request_id: str) -> None:
        """Delete *request_id*'s generation snapshot without restoring anything.

        For an Enter whose turn will not run on the graph after all, or whose
        user message was refused: the snapshot no longer describes this turn's
        starting point, so restoring it could undo someone else's change.
        """
        from src.services.generation_rollback import discard_generation_snapshot

        with get_db_session() as db:
            discard_generation_snapshot(db, request_id)

    def abandon_chat_request(self, request_id: str, error: str) -> bool:
        """End a live request before it ran: delete its messages, mark it ``error``.

        One transaction, the fence claim first.  For a turn that must not run
        and has no snapshot to restore (the async route's engine race).  The
        session lock is the caller's to release.

        Returns:
            False (and nothing written) when the request is no longer live.
        """
        with get_db_session() as db:
            if not claim_turn_row(db, request_id):
                db.rollback()
                return False
            db.execute(
                delete(SessionMessage)
                .where(SessionMessage.request_id == request_id)
                .execution_options(synchronize_session=False)
            )
            db.execute(
                update(ChatRequest)
                .where(ChatRequest.request_id == request_id)
                .values(status="error", error_message=error, completed_at=datetime.utcnow())
                .execution_options(synchronize_session=False)
            )
            return True

    def start_chat_request(self, request_id: str) -> bool:
        """Move a queued request ``pending`` -> ``running``, in its own transaction.

        Returns:
            False when the request is no longer ``pending`` (it was stopped
            while it was queued): the job must not run it.
        """
        with get_db_session() as db:
            return _start_chat_request(db, request_id)

    def update_chat_request_status(
        self,
        request_id: str,
        status: str,
        error: Optional[str] = None,
    ) -> None:
        """Update request status (pending/running/completed/error).

        Moving to ``running`` stamps ``started_at`` when it is still NULL; no
        other status sets it.

        Args:
            request_id: Request ID to update
            status: New status
            error: Optional error message
        """
        with get_db_session() as db:
            chat_request = (
                db.query(ChatRequest)
                .filter(ChatRequest.request_id == request_id)
                .first()
            )

            if not chat_request:
                logger.warning(f"ChatRequest not found: {request_id}")
                return

            chat_request.status = status
            if status == "running" and chat_request.started_at is None:
                chat_request.started_at = datetime.utcnow()
            if error:
                chat_request.error_message = error
            if status in ("completed", "error"):
                chat_request.completed_at = datetime.utcnow()

    def set_chat_request_fault_kind(self, request_id: str, kind: str) -> None:
        """Record which model fault ended a failed Agent turn.

        Conditional on ``status = 'error'``: a stopped or cancelled row is never
        written, and an unknown id writes nothing and raises nothing.
        """
        with get_db_session() as db:
            db.execute(
                text(
                    "UPDATE chat_requests SET model_fault_kind = :kind "
                    "WHERE request_id = :rid AND status = 'error'"
                ),
                {"kind": kind, "rid": request_id},
            )

    def set_chat_request_result(
        self, request_id: str, result: Optional[dict]
    ) -> None:
        """Store final result (slides, raw_html, etc).

        Args:
            request_id: Request ID to update
            result: Result dictionary to store as JSON
        """
        with get_db_session() as db:
            chat_request = (
                db.query(ChatRequest)
                .filter(ChatRequest.request_id == request_id)
                .first()
            )

            if not chat_request:
                return

            chat_request.result_json = json.dumps(result) if result else None

    def complete_chat_request(self, request_id: str, result: Optional[dict]) -> bool:
        """Complete a graph turn: store *result*, mark it ``completed``, drop its snapshot.

        One transaction, the fence claim first, so a stop either lands before it
        (and this writes nothing) or after it (and finds the request finished).
        The snapshot may be ``active`` or ``sealed``.

        Returns:
            False (and nothing written) when the request is no longer live.
        """
        from src.services.generation_rollback import discard_generation_snapshot

        with get_db_session() as db:
            if not claim_turn_row(db, request_id):
                db.rollback()
                return False
            db.execute(
                update(ChatRequest)
                .where(ChatRequest.request_id == request_id)
                .values(
                    result_json=json.dumps(result) if result else None,
                    status="completed",
                    completed_at=datetime.utcnow(),
                )
                .execution_options(synchronize_session=False)
            )
            discard_generation_snapshot(db, request_id)
            return True

    def fail_chat_request(self, request_id: str, error: Optional[str]) -> bool:
        """:meth:`update_chat_request_status` to ``error``, only while the request is live.

        One transaction, the fence claim first, so a stop (``cancelled``) or a
        rollback is never overwritten by ``error``.

        Returns:
            False (and nothing written) when the request is no longer live.
        """
        values: Dict[str, Any] = {"status": "error", "completed_at": datetime.utcnow()}
        if error:
            values["error_message"] = error
        with get_db_session() as db:
            if not claim_turn_row(db, request_id):
                db.rollback()
                return False
            db.execute(
                update(ChatRequest)
                .where(ChatRequest.request_id == request_id)
                .values(**values)
                .execution_options(synchronize_session=False)
            )
            return True

    def record_chat_request_progress(
        self, request_id: str, seq: int, progress: Dict[str, Any]
    ) -> bool:
        """Store *progress* as this request's stage summary iff *seq* is newer.

        The predicate is the whole concurrency story: several slide pipelines report
        from several threads and their commits land in any order, so an older
        snapshot must be a no-op rather than a regression.  On PostgreSQL a
        concurrent UPDATE of the same row waits for the first commit and then
        re-evaluates this WHERE against the new row (READ COMMITTED), so two
        writers cannot both win.  Core ``update`` on ``__table__``, as
        ``spec_sync``'s claim does (``src/services/spec_sync.py:475-487``).

        On PostgreSQL the wait for the row lock is bounded by ``SET LOCAL
        lock_timeout``: ``get_db_session`` runs one transaction per ``with`` block,
        so the setting covers exactly the UPDATE below.  A timeout raises
        ``sqlalchemy.exc.OperationalError``; the only production caller
        (``progress._persist``) logs it and the next report carries a newer snapshot.

        Returns True when this snapshot was stored, False when a newer (or equal)
        one already was, the request does not exist, or the turn is no longer
        live (``pending``/``running``): a stopped turn's row keeps the stage it
        had when it stopped.
        """
        table = ChatRequest.__table__
        statement = (
            update(table)
            .where(table.c.request_id == request_id)
            .where(table.c.status.in_(LIVE_STATUSES))
            .where(or_(table.c.progress_seq.is_(None), table.c.progress_seq < seq))
            .values(progress_json=json.dumps(progress), progress_seq=seq)
        )
        with get_db_session() as db:
            if db.get_bind().dialect.name == "postgresql":
                db.execute(text(f"SET LOCAL lock_timeout = '{_PROGRESS_LOCK_TIMEOUT}'"))
            return db.execute(statement).rowcount == 1

    def get_chat_request(self, request_id: str) -> Optional[Dict[str, Any]]:
        """Get request status and result.

        Args:
            request_id: Request ID to look up

        Returns:
            Request info dictionary or None if not found
        """
        with get_db_session() as db:
            chat_request = (
                db.query(ChatRequest)
                .filter(ChatRequest.request_id == request_id)
                .first()
            )

            if not chat_request:
                return None

            return {
                "request_id": chat_request.request_id,
                "session_id": chat_request.session_id,
                "status": chat_request.status,
                "error_message": chat_request.error_message,
                "created_at": chat_request.created_at.isoformat(),
                "completed_at": (
                    chat_request.completed_at.isoformat()
                    if chat_request.completed_at
                    else None
                ),
                "result": (
                    json.loads(chat_request.result_json)
                    if chat_request.result_json
                    else None
                ),
                "turn_progress": (
                    json.loads(chat_request.progress_json)
                    if chat_request.progress_json
                    else None
                ),
                # How a stopped or failed Agent-deck turn ended: "rolled_back",
                # "kept_foreign_change", "restore_failed", or None.
                "rollback_outcome": chat_request.rollback_outcome,
            }

    def get_session_id_for_request(self, request_id: str) -> Optional[str]:
        """Get the session_id (string) for a chat request.

        Args:
            request_id: Request ID to look up

        Returns:
            Session ID string or None if not found
        """
        with get_db_session() as db:
            chat_request = (
                db.query(ChatRequest)
                .filter(ChatRequest.request_id == request_id)
                .first()
            )

            if not chat_request:
                return None

            # Get the UserSession to get the string session_id
            session = (
                db.query(UserSession)
                .filter(UserSession.id == chat_request.session_id)
                .first()
            )

            return session.session_id if session else None

    def get_messages_for_request(
        self,
        request_id: str,
        after_id: int = 0,
    ) -> List[Dict[str, Any]]:
        """Get messages with request_id, optionally after a given message ID.

        Args:
            request_id: Request ID to filter by
            after_id: Return messages with ID greater than this

        Returns:
            List of message dictionaries
        """
        with get_db_session() as db:
            query = db.query(SessionMessage).filter(
                SessionMessage.request_id == request_id
            )

            if after_id > 0:
                query = query.filter(SessionMessage.id > after_id)

            messages = query.order_by(SessionMessage.created_at).all()

            return [
                {
                    "id": m.id,
                    "role": m.role,
                    "content": m.content,
                    "message_type": m.message_type,
                    "created_at": m.created_at.isoformat(),
                    "metadata": (
                        json.loads(m.metadata_json) if m.metadata_json else None
                    ),
                }
                for m in messages
            ]

    def msg_to_stream_event(self, msg: dict) -> dict:
        """Convert database message to StreamEvent-like dict for polling response.

        Args:
            msg: Message dictionary from get_messages_for_request

        Returns:
            StreamEvent-compatible dictionary
        """
        event_type = "assistant"  # default

        if msg["message_type"] == "tool_call":
            event_type = "tool_call"
        elif msg["message_type"] == "tool_result":
            event_type = "tool_result"
        elif msg["role"] == "user":
            event_type = "assistant"  # User messages use assistant type for display

        metadata = msg.get("metadata") or {}
        details = metadata.get("details")
        sign_in_url = metadata.get("sign_in_url")
        # Only a failure notice's technical detail (#321) and a Gateway sign-in
        # notice's own link — never the row's whole metadata, which for a tool row
        # carries its input. None on every other row, including every row persisted
        # before notices had details.
        forwarded: Dict[str, Any] = {}
        if isinstance(details, dict) and details:
            forwarded["details"] = details
        if isinstance(sign_in_url, str) and sign_in_url:
            forwarded["sign_in_url"] = sign_in_url
        generated_images = sanitize_generated_images(metadata.get("generated_images"))
        if generated_images:
            forwarded["generated_images"] = generated_images

        return {
            "type": event_type,
            "content": msg["content"],
            "tool_name": metadata.get("tool_name"),
            "tool_input": metadata.get("tool_input"),
            "tool_output": msg["content"] if event_type == "tool_result" else None,
            "message_id": msg["id"],
            # Which agent spoke (the data analyst's report is drawn as its own card).
            "agent": metadata.get("agent"),
            "metadata": forwarded or None,
        }

    def cleanup_stale_requests(self, max_age_hours: int = 24) -> int:
        """Clean up old/stuck chat requests.

        Args:
            max_age_hours: Delete requests older than this

        Returns:
            Number of requests deleted
        """
        cutoff = datetime.utcnow() - timedelta(hours=max_age_hours)

        with get_db_session() as db:
            stale = (
                db.query(ChatRequest).filter(ChatRequest.created_at < cutoff).all()
            )

            count = len(stale)
            for req in stale:
                db.delete(req)

            if count > 0:
                logger.info(
                    "Cleaned up stale chat requests",
                    extra={"count": count},
                )

            return count

    # Cleanup operations
    def _delete_expired_session(self, session_id: int) -> bool:
        """Delete one expiry candidate in its own committed transaction."""
        with get_db_session() as db:
            result = db.execute(
                delete(UserSession).where(UserSession.id == session_id)
            )
            deleted = result.rowcount == 1
        return deleted

    def cleanup_expired_sessions(self) -> int:
        """Delete sessions that have exceeded TTL.

        WARNING: user_sessions is the app's durable usage history. This
        method is intentionally NOT scheduled anywhere — it is only
        reachable via the manual POST /api/sessions/cleanup endpoint.
        Do not wire it to a scheduler; doing so would destroy the
        history that the /admin usage dashboard's pre-event-log
        aggregations rely on.

        Returns:
            Number of sessions deleted
        """
        cutoff = datetime.utcnow() - timedelta(hours=self.session_ttl_hours)

        with get_db_session() as db:
            expired_session_ids = [
                session_id
                for (session_id,) in db.query(UserSession.id)
                .filter(UserSession.last_activity < cutoff)
                .order_by(UserSession.id)
                .all()
            ]

        count = 0
        for session_id in expired_session_ids:
            try:
                deleted = self._delete_expired_session(session_id)
            except SQLAlchemyError as exc:
                logger.error(
                    "Failed to delete expired session",
                    extra={
                        "session_id": session_id,
                        "exception_class": type(exc).__name__,
                    },
                )
                continue
            if deleted:
                count += 1

        if count > 0:
            logger.info(
                "Cleaned up expired sessions",
                extra={"count": count, "cutoff": cutoff.isoformat()},
            )

        return count

    def deck_mutation_context(
        self,
        session_id: str,
        *,
        operation: MutationOperation,
        object_type: MutationObjectType,
        object_id: Optional[str] = None,
    ) -> DeckMutationContext:
        """Snapshot an immutable session pin for a forthcoming deck write."""
        with get_db_session() as db:
            session = self._get_session_or_raise(db, session_id)
            return DeckMutationContext(
                actor=MutationActor(session.session_id, session.graph_release_id),
                operation=operation,
                object_type=object_type,
                object_id=object_id,
                suppress_nested_events=True,
            )


    def _get_session_or_raise(self, db: Session, session_id: str) -> UserSession:
        """Get session by ID or raise error.

        Args:
            db: Database session
            session_id: Session identifier

        Returns:
            UserSession instance

        Raises:
            SessionNotFoundError: If session doesn't exist
        """
        session = (
            db.query(UserSession)
            .filter(UserSession.session_id == session_id)
            .first()
        )

        if not session:
            raise SessionNotFoundError(f"Session not found: {session_id}")

        return session


# Global session manager instance
_session_manager: Optional[SessionManager] = None


def get_session_manager() -> SessionManager:
    """Get the global SessionManager instance.

    Returns:
        SessionManager singleton instance
    """
    global _session_manager

    if _session_manager is None:
        _session_manager = SessionManager()

    return _session_manager
