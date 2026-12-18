"""The story writer: writes or revises the story for a build or edit turn on an html-it deck.

``architect_router`` sends a build or edit on an html-it deck here instead of to
the foreman, and the node's one static edge goes to ``END``. It never writes a
``session_slides`` row, never renames the session, and never makes a save point.

* **A pasted story** (the message itself is a story, for example one Solution
  Builder wrote) is checked and saved as is, except that its products' docs
  links are set by name (:func:`htmlit_deck.with_product_docs`, keeping the
  paste's own links on names Tellr does not list). It is never sent to the
  model, so a pasted story that fails its checks fails the turn at once.
* **A written or revised story** comes from one code-owned model call
  (``AgentRuntime.run_code_owned_prompt``, the builder role's endpoint and limits
  on the session's pin), with a prompt made from :func:`story_payload`. A new deck
  on every install, and a revise of a stored general deck, use
  :func:`htmlit_general.build_general_prompt`; a revise of a stored preset story
  uses :func:`htmlit_deck.build_prompt`. Every general answer is normalized with
  :func:`htmlit_general.normalize_general` before its checks and the save. An
  answer that is not one JSON story object, or a story with any check problem (gaps and stray
  whole-slide keys included), or a story that built but has writer-fixable
  findings (html-it's hard prose-lint results and its story warnings,
  :func:`htmlit_deck.warnings`), gets ONE retry, with the same prompt and the
  problems fed back. A general deck's structure advice (:func:`htmlit_deck.advice`)
  is listed in the reply, never retried or fed back. On the general route a malformed first answer
  (a dict that is not general, with check errors) is re-checked as general, so its retry carries the general
  errors. Every general-route retry that is not a general story fails the turn with :data:`NOT_GENERAL`, except
  a retry after a preset-shaped first answer that built (M4's allowance). A general answer with a stray ``story`` key
  fails its check with :data:`STRAY_STORY_KEY`, so it is retried as a first answer and fails the turn as a retry; it
  is never saved with the key. A clean story makes one
  call. Soft lint results are never fed back or shown. Each answer first takes the stored
  story's ``deck.docs_cloud`` when it names none, then goes through
  :func:`htmlit_deck.with_product_docs`, so every listed product links to its
  own docs page whatever the model wrote, and only a link the person put on an
  unlisted name survives. Every story is checked with ``links=True``.
* **A person's own edits** (``deck.lines`` and the other ``htmlit_deck.PERSON_EDIT_KEYS``) are put back over the
  final story with :func:`htmlit_deck.keep_person_edits`: the model never replaces, adds or drops one, and a pasted
  story keeps its own lines under the stored ones.
* **The select beats chat**: when a person's Builds select (``deck.builds_level``) differs from a level the turn asked
  for in ``deck.builds.level``, the reply ends with :data:`BUILDS_SELECT_LINE`.
* **After the retry** whole-slide gaps do not block the save: the reply lists
  them, and then the product names with no docs page in Tellr's list
  (:data:`DOCS_GAPS_LEAD`). Findings left after the retry, and the findings of a
  paste (which is never retried), are listed under :data:`WARNINGS_LEAD` in plain
  words (:func:`htmlit_deck.plain_warnings`) and never fail the turn. Schema, URL, docs-link or build errors raise
  ``HtmlitStoryNotBuiltError``, and ``chat_service`` fails the turn with
  html-it's message.
* **A revise reply says what changed**: the deck built from the stored story
  and the deck built from the saved one are compared topic by topic, with no
  model call (:func:`change_lines`).

Progress: ``WRITING_STORY`` when the node starts (the model call, the checks and
the retry all run inside it), ``BUILDING_DECK`` once the final story has passed
its checks, for the save.
"""

from __future__ import annotations

import copy
import functools
import json
import logging
import re
import time
from typing import Any, Dict, Optional

from src.api.schemas.streaming import StreamEventType
from src.services import htmlit_deck, htmlit_general, htmlit_quality
from src.services.graph import nodes
from src.services.graph.nodes import _assembly_context
from src.services.graph.progress import TurnPhase, report_phase
from src.services.graph.state import scoped, scoped_vals

logger = logging.getLogger(__name__)

#: The check problem an answer that is not one story object counts as.
NOT_A_STORY = "the answer was not one JSON story object"

#: The check problem a general-route retry that is not a general story counts as.
NOT_GENERAL = "the answer was not a general story with a topics list"

#: The check problem of an answer with a topics list beside a stray "story" key: a general answer (``mode`` set) with
#: one, or a first answer whose topics passed the general re-check beside one.
STRAY_STORY_KEY = 'the answer had a stray "story" key beside its topics list. A general story has no "story" key'

WROTE = "Wrote the story and built"
REVISED = "Revised the story and rebuilt"
GAPS_LEAD = (
    "These topics read their build lines with Builds off, because they have no "
    "whole-slide script yet:"
)
DOCS_GAPS_LEAD = (
    "These names on the platform slide have no docs page in Tellr's list, so they "
    "show without a link:"
)
ADVICE_LEAD = "A few ways to make the slides clearer:"
WARNINGS_LEAD = "html-it's writing check still flags these on the slides or the talk track:"
NOTHING_CHANGED = "Nothing on the slides changed."


def _story_positions(changes: Any, current: Optional[dict]) -> Any:
    """*changes* with ``target_positions`` in story order. The architect counts deck topics, and a deck with an opening
    map has one the story does not. A copy is mapped: the state's own object stays in deck order, because
    ``change_lines`` reads it (R-positions). A first build, a preset story or a deck that cannot be built maps
    nothing."""
    if (not isinstance(changes, dict) or not changes.get("target_positions") or not isinstance(current, dict)
            or not htmlit_general.is_general(current)):
        return changes
    try:
        deck = htmlit_deck.render(current, "deck.html")
        owned = htmlit_deck.renderer_owned_ids(deck)
        deck_ids = list(htmlit_deck.topic_sections(deck))
    except Exception:  # a deck that does not build leaves the positions as they are
        return changes
    out = copy.deepcopy(changes)
    mapped = []
    for pos in out["target_positions"]:
        if not isinstance(pos, int) or not 0 <= pos < len(deck_ids):
            mapped.append(pos)
        elif deck_ids[pos] in owned:
            continue
        else:
            mapped.append(pos - sum(1 for i in owned if deck_ids.index(i) < pos))
    out["target_positions"] = mapped
    return out


def story_payload(state: dict, current: Optional[dict]) -> Dict[str, Any]:
    """What the story writer's prompt is built from, read from the turn's state.

    ``outline`` is the architect's ``deck_spec`` (a ``DeckSpec``; a dict only in
    an old checkpoint). ``changes`` is the edit's ``htmlit_changes``, or None.
    ``data`` is this turn's analyst figures and synthesis, plus the outline's
    ``resolved_data``. ``current_story`` is the stored story, or None on a first
    build."""
    spec = state.get("deck_spec")
    if hasattr(spec, "model_dump"):
        outline = spec.model_dump(mode="json")
    else:
        outline = spec if isinstance(spec, dict) else None
    figures = [
        f.model_dump(mode="json") if hasattr(f, "model_dump") else f
        for f in nodes._turn_analyst_figures(state)
    ]
    return {
        "request": scoped_vals(state, "user_request"),
        "outline": outline,
        "changes": _story_positions(scoped_vals(state, "htmlit_changes"), current),
        "data": {
            "figures": figures,
            "synthesis": "\n\n".join(scoped_vals(state, "analyst_synthesis")),
            "resolved_data": (outline or {}).get("resolved_data"),
        },
        "architect_message": state.get("architect_message") or "",
        "current_story": current,
    }


def _with_docs(story: Any, current: Optional[dict]) -> Any:
    """A model answer with its docs links set by name. An answer that names no ``deck.docs_cloud`` keeps the stored
    story's, so an Azure deck stays Azure across turns; one that names a value keeps its own."""
    stored = (current.get("deck") or {}) if isinstance(current, dict) else {}
    if (isinstance(story, dict) and isinstance(stored, dict) and "docs_cloud" in stored
            and isinstance(story.get("deck", {}), dict) and "docs_cloud" not in story.get("deck", {})):
        story = dict(story, deck=dict(story.get("deck") or {}, docs_cloud=stored["docs_cloud"]))
    # A revise that drops deck.builds keeps the stored one; one that writes it keeps its own (Task 17a).
    if (isinstance(story, dict) and isinstance(stored, dict) and "builds" in stored
            and isinstance(story.get("deck", {}), dict) and "builds" not in story.get("deck", {})):
        story = dict(story, deck=dict(story.get("deck") or {}, builds=stored["builds"]))
    return htmlit_deck.with_product_docs(
        story, keep_from=current,
        databricks=htmlit_general.is_general(story) and htmlit_deck.databricks_install())


def _call(state: dict, prompt: str, current: Optional[dict], calls: Optional[list] = None) -> Optional[dict]:
    """One model call; the story, or None when the answer is not one story object. A general answer is normalized
    (:func:`htmlit_general.normalize_general`) before its docs links are set.

    An answer the runtime cannot parse or validate into ``StoryAnswer`` is a
    failed check, not a crash: it gets the retry. Every other error (an
    unavailable model is ``PinnedInvocationEndpointError``) reaches the turn as
    it does from every node.

    When *calls* is a list, this call appends one record to it, whatever the outcome: ``out_tokens`` (the provider's
    reported output tokens, or None), ``out_chars`` (the characters of the validated answer's story as JSON, or None
    when there is none) and ``latency_ms`` (the model call's own duration, else this call's). Numbers only, for the
    turn's log line."""
    from src.services import agent_runtime
    from src.services.agent_schema_registry import AgentOutputValidationError

    observation = agent_runtime.RunObservation()
    record: Dict[str, Optional[int]] = {"out_tokens": None, "out_chars": None, "latency_ms": None}
    started = time.perf_counter()
    try:
        try:
            result = agent_runtime.get_agent_runtime().run_code_owned_prompt(
                "builder",
                state["graph_release_id"],
                prompt,
                htmlit_deck.StoryAnswer,
                _assembly_context(False, state.get("root_session_id"), state.get("actor_session_id")),
                observation=observation,
            )
        except AgentOutputValidationError:
            logger.info("The story writer's answer was not one story object: a failed check")
            return None
        except Exception as exc:
            if agent_runtime.is_provider_parse_error(exc):
                logger.info("The story writer's answer did not parse; it counts as a failed check")
                return None
            raise
        story = result.output.story
        try:
            record["out_chars"] = len(json.dumps(story, ensure_ascii=False, default=str))
        except Exception:  # a count for the log only
            record["out_chars"] = None
        if htmlit_general.is_general(story):
            # save_story does not normalize, so a written general story gets its mode, title, end topic and ids here.
            story = htmlit_general.normalize_general(story)
        # Every product's docs link is set from its name in code, before the checks,
        # so the links never depend on the model.
        return _with_docs(story, current)
    finally:
        record["out_tokens"] = observation.output_tokens
        latency = observation.model_latency_ms
        if latency is None:
            latency = (time.perf_counter() - started) * 1000
        record["latency_ms"] = int(round(latency))
        if calls is not None:
            calls.append(record)


def visuals_on() -> bool:
    """Whether the workspace's html-it visuals toggle is on. Opens its own session and reads the stored toggle. Any
    error reads as off and logs a warning, so a failed read never fails the turn."""
    from src.core.database import get_db_session
    from src.services.workspace_settings import htmlit_visuals_enabled

    try:
        with get_db_session() as db:
            return htmlit_visuals_enabled(db)
    except Exception:
        logger.warning("html-it visuals toggle read failed; reading it as off", exc_info=True)
        return False


def _answer_check(story: Optional[dict], *, sources: Optional[str], visuals: bool = False) -> htmlit_deck.StoryCheck:
    """:func:`_check` on a model answer as it came. A general answer with a stray ``story`` key also fails with
    :data:`STRAY_STORY_KEY`: the kit builds it as general, but the stray preset content would be stored and read back
    into the next revise's prompt."""
    check = _check(story, sources=sources, visuals=visuals)
    if htmlit_general.is_general(story) and "story" in story:
        return htmlit_deck.StoryCheck([STRAY_STORY_KEY] + check.errors, [])
    return check


def _with_findings(check: htmlit_deck.StoryCheck, story: dict, *, sources: Optional[str] = None,
                   visuals: bool = False) -> htmlit_deck.StoryCheck:
    """*check* with html-it's findings on the story attached, only when the story built. A general story also gets
    the quality findings, which are writer-fixable warnings, never errors."""
    if check.errors:
        return check
    warnings = htmlit_deck.warnings(story)
    if htmlit_general.is_general(story):
        warnings = warnings + htmlit_quality.findings(
            htmlit_general.normalize_general(story), sources=sources, visuals=visuals)
    return htmlit_deck.StoryCheck(check.errors, check.gaps, warnings)


def _check(story: Optional[dict], *, sources: Optional[str] = None, visuals: bool = False) -> htmlit_deck.StoryCheck:
    if story is None:
        return htmlit_deck.StoryCheck([NOT_A_STORY], [])
    return _with_findings(htmlit_deck.check_story(story, links=True), story, sources=sources, visuals=visuals)


_GATE_URL = ("links are allowed", "a link must be an absolute https: or http: URL")
_LINT_LINE = re.compile(r'^(?:deck|runbook): ([a-z-]+) "')
_SCHEMA_LINE = re.compile(r"^(\(top level\)|[A-Za-z0-9_]+(/[A-Za-z0-9_]+)*): ")


def problem_code(line: str, *, where: str) -> str:
    """A short code for one check line, for the turn's log line. *where* is ``"error"``, ``"gap"`` or ``"warning"``
    (the ``StoryCheck`` list the line came from). First match wins; the only text copied out of a line is the
    ``lint:<rule>`` rule name."""
    if where == "gap":
        return "gap"
    for constant, code in ((NOT_A_STORY, "not-a-story"), (NOT_GENERAL, "not-general"),
                           (STRAY_STORY_KEY, "stray-story-key")):
        if line == constant:
            return code
    if any(marker in line for marker in _GATE_URL):
        return "url"
    if line.startswith("build: "):
        return "build"
    found = htmlit_quality.codes([line])
    if found:
        return found[0]
    lint = _LINT_LINE.match(line)
    if lint:
        return f"lint:{lint.group(1)}"
    if where == "warning":
        return "advice"
    if _SCHEMA_LINE.match(line):
        return "schema"
    return "structure"


def _joined(values: list) -> str:
    return ",".join("na" if v is None else str(v) for v in values) if values else "none"


def turn_log_line(*, route: str, visuals: bool, retried: bool, codes: list, stats: dict, calls: list) -> str:
    """The one log line of a story-writer turn: fixed field names, codes, counts and numbers, and no story text."""
    parts = stats.get("parts") or {}
    return (
        f"html-it turn: route={route} visuals={'on' if visuals else 'off'} retry={'yes' if retried else 'no'} "
        f"codes={','.join(codes) if codes else 'none'} content={stats.get('content', 0)} "
        f"diagrams={stats.get('diagrams', 0)} share={float(stats.get('diagram_share') or 0.0):.2f} "
        f"parts={','.join(f'{k}:{parts[k]}' for k in sorted(parts, key=str)) if parts else 'none'} "
        f"calls={len(calls)} out_tokens={_joined([c.get('out_tokens') for c in calls])} "
        f"out_chars={_joined([c.get('out_chars') for c in calls])} "
        f"latency_ms={_joined([c.get('latency_ms') for c in calls])}"
    )


def _log_turn(turn: dict, visuals: bool) -> None:
    """Log the turn's one line. Never raises."""
    try:
        codes: list = []
        for check in turn["checks"]:
            for lines, where in ((check.errors, "error"), (check.gaps, "gap"), (check.warnings, "warning")):
                for line in lines:
                    code = problem_code(line, where=where)
                    if code not in codes:
                        codes.append(code)
        story = turn["story"]
        stats = htmlit_quality.stats(story) if isinstance(story, dict) else {}
        logger.info("%s", turn_log_line(route=turn["route"], visuals=visuals, retried=turn["retried"], codes=codes,
                                        stats=stats, calls=turn["calls"]))
    except Exception:
        logger.warning("html-it turn log failed", exc_info=True)


def sources_text(payload: Any) -> str:
    """What a figure may be taken from: the request, the data, and the current story's own strings."""
    payload = payload if isinstance(payload, dict) else {}
    parts = [str(payload.get("request") or ""), json.dumps(payload.get("data"), default=str)]
    parts.append(json.dumps(payload.get("current_story"), default=str) if payload.get("current_story") else "")
    return "\n".join(parts)


def _better(first: htmlit_deck.StoryCheck, first_story: Any, retry: htmlit_deck.StoryCheck, retry_story: Any) -> bool:
    """True when the retry is kept: fewer gaps plus findings wins, a tie keeps the retry. Advice never counts."""
    def cost(check, story):
        advice = set(htmlit_deck.advice(story)) if isinstance(story, dict) else set()
        return len(check.gaps) + len([w for w in check.warnings if w not in advice])
    return cost(retry, retry_story) <= cost(first, first_story)


def _deck_or_empty(story: Optional[dict]) -> str:
    """The built deck, or ``""`` when there is no story or the kit rejects it (an empty old deck)."""
    if not isinstance(story, dict):
        return ""
    try:
        return htmlit_deck.render(story, "deck.html")
    except ValueError:
        return ""


def change_lines(current: Optional[dict], saved: dict, target_positions: Any) -> list:
    """What a revise changed on the slides, one line per topic, by comparing the two built decks (contract C7).

    A topic whose section differs, or whose id is new, is ``Changed: slide <N>, <headline>.``; on the platform topic
    it also names the links added and changed. A targeted topic (positions in the stored deck's order) that did not
    change is ``Slide <N>, <headline>, did not change.`` With neither, the line is :data:`NOTHING_CHANGED`. Slide
    numbers and headlines are the saved deck's. A topic only in the old deck is not listed."""
    old_html, new_html = _deck_or_empty(current), htmlit_deck.render(saved, "deck.html")
    old, new = htmlit_deck.topic_sections(old_html), htmlit_deck.topic_sections(new_html)
    old_ids = list(old)
    targets = target_positions if isinstance(target_positions, list) else []
    targeted = {old_ids[p] for p in targets
                if isinstance(p, int) and not isinstance(p, bool) and 0 <= p < len(old_ids)}
    labels = {t.id: t.label for t in htmlit_deck.topics_from_deck(new_html)}
    lines = []
    for n, (tid, section) in enumerate(new.items(), 1):
        label = labels.get(tid, tid)
        if old.get(tid) != section:
            line = f"Changed: slide {n}, {label}."
            if tid == "platform":
                before, after = htmlit_deck.platform_links(old_html), htmlit_deck.platform_links(new_html)
                added = [k for k in after if k not in before]
                changed = [k for k in after if k in before and before[k] != after[k]]
                if added:
                    line += f" Links added: {', '.join(added)}."
                if changed:
                    line += f" Links changed: {', '.join(changed)}."
            lines.append(line)
        elif tid in targeted:
            lines.append(f"Slide {n}, {label}, did not change.")
    return lines or [NOTHING_CHANGED]


def _persist_reply(state: dict, reply: str) -> None:
    """Say the reply on both surfaces, as ``_say_architect_message`` does."""
    nodes._emit(
        StreamEventType.ASSISTANT,
        content=reply,
        metadata={"node": "story_writer", "intent": state.get("architect_intent")},
    )
    nodes._say(state, reply)


#: Said when the Builds select in the deck bar overrides a level this turn asked for in chat.
BUILDS_SELECT_LINE = (
    "Builds: the Builds select in the deck bar is set to {label}, so the deck still {does}. "
    "To change it, pick another level in that select."
)
_BUILDS_LABELS = {"medium": "Medium", "on": "On", "off": "Off"}
#: What each level does on a preset (pasted demo or POV) deck.
_BUILDS_DOES_PRESET = {
    "medium": "builds the one or two slides that matter",
    "on": "builds every slide",
    "off": "shows every slide whole",
}
#: What each level does on a general deck: Medium builds every diagram slide piece by piece (decision 10).
_BUILDS_DOES_GENERAL = {
    "medium": "builds each diagram slide piece by piece",
    "on": "builds every slide",
    "off": "shows every slide whole",
}


def _story_builds_level(story: Any) -> Optional[str]:
    deck = story.get("deck") if isinstance(story, dict) else None
    builds = deck.get("builds") if isinstance(deck, dict) else None
    level = builds.get("level") if isinstance(builds, dict) else None
    if isinstance(level, str) and level in htmlit_deck.BUILDS_SELECT_LEVELS:
        return level
    return None


def _builds_select_line(session_id: str, asked: Optional[str], current: Optional[dict]) -> Optional[str]:
    """The reply line when the select beats a level this turn asked for, else None. Never raises."""
    try:
        if asked is None:
            return None
        before = _story_builds_level(current) or "medium"
        if asked == before:
            return None
        saved = htmlit_deck.load(session_id)
        person = htmlit_deck.person_builds_level(saved["story"]) if saved else None
        if person is None or asked == person:
            return None
        does = _BUILDS_DOES_GENERAL if htmlit_general.is_general(saved["story"]) else _BUILDS_DOES_PRESET
        return BUILDS_SELECT_LINE.format(label=_BUILDS_LABELS[person], does=does[person])
    except Exception:
        logger.warning("builds select line failed", exc_info=True)
        return None


def story_writer_node(state: dict) -> Dict[str, Any]:
    """Write or revise the story for the turn, and log the turn's one line (:func:`turn_log_line`) whether it saves
    or raises."""
    turn: Dict[str, Any] = {"route": None, "retried": False, "checks": [], "story": None, "calls": []}
    visuals = visuals_on()
    try:
        return _write_story(state, turn, visuals)
    finally:
        if turn["route"] is not None:
            _log_turn(turn, visuals)


def _write_story(state: dict, turn: dict, visuals: bool) -> Dict[str, Any]:
    turn_id = state["turn_id"]
    session_id = state.get("actor_session_id") or state["session_id"]
    report_phase(TurnPhase.WRITING_STORY)
    loaded = htmlit_deck.load(session_id)
    current = loaded["story"] if loaded else None

    sources: Optional[str] = None  # a paste has no request to check figures against
    pasted = htmlit_deck.story_in_message(scoped_vals(state, "user_request"))
    if pasted is not None:
        # The paste's own links on names Tellr does not list are kept; every listed name gets its own page.
        story = htmlit_deck.with_product_docs(
            pasted, keep_from=pasted,
            databricks=htmlit_general.is_general(pasted) and htmlit_deck.databricks_install())
        check = _with_findings(htmlit_deck.check_story(story, links=True), story, sources=None, visuals=visuals)
        turn.update(route="paste", story=story)
        turn["checks"].append(check)
        verb = WROTE
    else:
        payload = story_payload(state, current)
        # A new deck on every install, and a revise of a general deck, are general; a stored preset story stays preset.
        general = current is None or htmlit_general.is_general(current)
        # Module attributes at call time, never `from` imports, so a recorder on either builder sees the call.
        # A general deck gets the visuals keyword only when the toggle is on; with it off the call is today's exactly.
        if not general:
            build = htmlit_deck.build_prompt
        elif visuals:
            build = functools.partial(htmlit_general.build_general_prompt, visuals=True)
        else:
            build = htmlit_general.build_general_prompt
        sources = sources_text(payload)
        turn["route"] = "general" if general else "preset"
        story = _call(state, build(payload), current, turn["calls"])
        if isinstance(story, dict):
            turn["story"] = story
        check = _answer_check(story, sources=sources, visuals=visuals)
        # General route, malformed first answer: check it as general so the retry carries the general errors, and
        # require the retry to be general too (a preset-shaped retry is never saved as a new deck).
        must_be_general = (general and isinstance(story, dict) and not htmlit_general.is_general(story)
                           and bool(check.errors))
        if must_be_general:
            check = _check(dict(story, mode="general"), sources=sources, visuals=visuals)
            if check.ok:
                # Topics beside a stray "story" key pass the general re-check but are still not general: never saved
                # as is (the kit would build them as preset), so the answer gets the general retry. Its feedback
                # names the stray key when there is one, since the answer did have a topics list (M-e).
                check = htmlit_deck.StoryCheck([STRAY_STORY_KEY if "story" in story else NOT_GENERAL], [])
        # Every general-route retry must be general (M4), but for M4's allowance: a preset-shaped first answer that
        # built may be retried for its gaps or findings and saved as preset.
        preset_ok_first = isinstance(story, dict) and not htmlit_general.is_general(story) and not check.errors
        require_general = general and not preset_ok_first
        # A general deck's structure advice is listed in the reply, never retried or fed back (C-main-1).
        advice = set(htmlit_deck.advice(story)) if isinstance(story, dict) else set()
        findings = [w for w in check.warnings if w not in advice]
        turn["checks"].append(check)
        if check.errors or check.gaps or findings:
            feedback = check.errors + check.gaps + findings
            turn["retried"] = True
            retry = _call(state, build(payload, feedback), current, turn["calls"])
            if isinstance(retry, dict):
                turn["story"] = retry
            retry_check = _answer_check(retry, sources=sources, visuals=visuals)
            # A retry that is not one story object already fails with NOT_A_STORY.
            if require_general and isinstance(retry, dict) and not htmlit_general.is_general(retry):
                own = _check(dict(retry, mode="general"), sources=sources, visuals=visuals).errors
                retry_check = htmlit_deck.StoryCheck([NOT_GENERAL] + own, [])
            turn["checks"].append(retry_check)
            # Keep the first story when it built (gaps or findings only) and the retry broke it. When both built,
            # the answer with fewer gaps plus findings is kept, and a tie keeps the retry.
            if retry_check.ok or not check.ok:
                if not (check.ok and retry_check.ok and not _better(check, story, retry_check, retry)):
                    story, check = retry, retry_check
        verb = REVISED if current is not None else WROTE
        if isinstance(story, dict):
            turn["story"] = story  # the saved answer, not just the last one

    if check.errors:
        raise htmlit_deck.HtmlitStoryNotBuiltError(check.errors)
    # The effective deck.builds is stored (Task 17a). A correction becomes a reply line, never a retry or a failure.
    asked_level = _story_builds_level(story)  # before with_builds normalises it: only a level the turn named counts
    story, builds_lines = htmlit_deck.with_builds(story)
    report_phase(TurnPhase.BUILDING_DECK)
    # A person's own edits (deck.lines and the other PERSON_EDIT_KEYS) survive every turn, in code. save_story reads
    # them when it writes, not from `current`, so an edit saved while the model was thinking is kept.
    htmlit_deck.save_story(
        session_id, story, graph_release_id=state["graph_release_id"], pasted=pasted is not None
    )
    reply = f"{verb} the html-it deck: {htmlit_deck.topic_count(story)} topics."
    if verb == REVISED:
        # The outcome, not the plan: the stored and the saved story (read back, so person edits are in both), built.
        saved = htmlit_deck.load(session_id)
        changes = scoped_vals(state, "htmlit_changes")
        targets = changes.get("target_positions") if isinstance(changes, dict) else None
        reply += "\n" + "\n".join(change_lines(current, saved["story"] if saved else story, targets))
    if check.gaps:
        reply += "\n\n" + GAPS_LEAD + "\n" + "\n".join(f"- {g}" for g in check.gaps)
    docs_gaps = htmlit_deck.docs_gaps(story)
    if docs_gaps:
        reply += "\n\n" + DOCS_GAPS_LEAD + "\n" + "\n".join(f"- {g}" for g in docs_gaps)
    if check.warnings:
        plain = htmlit_deck.plain_warnings(story)
        listed = plain + [w for w in check.warnings if htmlit_quality.codes([w]) and w not in plain]
        reply += "\n\n" + WARNINGS_LEAD + "\n" + "\n".join(f"- {w}" for w in listed)
    quality_advice = htmlit_quality.advice(
        htmlit_general.normalize_general(story) if htmlit_general.is_general(story) else story,
        sources=sources, visuals=visuals)
    if quality_advice:
        reply += "\n\n" + ADVICE_LEAD + "\n" + "\n".join(f"- {a}" for a in quality_advice)
    if builds_lines:
        reply += "\n\n" + "\n".join(builds_lines)
    line = _builds_select_line(session_id, asked_level, current)
    if line:
        reply += "\n\n" + line
    _persist_reply(state, reply)
    return {"htmlit_saved": scoped(turn_id, True)}
