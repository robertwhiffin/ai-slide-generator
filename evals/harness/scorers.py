"""Deterministic scorers for the eval harness."""
from __future__ import annotations

import json
import re
from collections.abc import Mapping
from html.parser import HTMLParser
from typing import NamedTuple

import tinycss2
from bs4 import Comment, NavigableString, Tag
from pydantic import ValidationError

from evals.harness.render import RenderMeasures
from src.core import database  # noqa: F401 - break import cycle before src.* imports
from src.domain.deck_spec import DeckSpec, SlideSpec
from src.domain.deck_style import (
    DECK_STYLE_MAX_CHARS,
    DECK_STYLE_MAX_COMPONENTS,
    css_class_names,
    html_class_names,
    sanitise_deck_style,
)
from src.domain.finding import CRITERIA
from src.domain.skill_io import ArchitectOutput
from src.domain.slide_alignment import AlignmentRefused, align_slides
from src.domain.slide_operations import (
    OperationProblems,
    OperationsResult,
    apply_operations,
    compose_edit_spec,
)
from src.domain.hand_edits import HAND_EDIT_PREFIX, hand_edit_signature, is_hand_edit_message
from src.domain.stage_pointers import (
    POINTED_ATTR,
    element_at_path,
    parse_slide_body,
    strip_pointer_marks,
)
from src.utils.ds_asset_utils import DS_ASSET_PLACEHOLDER_PATTERN
from src.utils.image_refs import reconcile_model_strings, refs_in

#: Longest error detail quoted in a contract-fail rationale; longer is cut + marked.
CONTRACT_DETAIL_MAX_CHARS = 2000

#: The deck-level spec fields production re-reviews every slide on (#314, D10).
#: Mirrors ``src.services.graph.nodes._DECK_LEVEL_FIELDS``; a unit test pins the two equal.
#: The design-contract ids are a separate check (``_insert_score``), not part of this tuple.
DECK_LEVEL_FIELDS = ("audience", "purpose", "argument", "call_to_action", "narrative_arc")
_RE_REVIEW = "changed (production re-reviews every slide)"


def contract_score(
    structured: dict | None,
    *,
    status: str | None = None,
    error_detail: str | None = None,
) -> tuple[bool, str]:
    """Pass iff structured is not None (runtime already validated schema).

    A fail rationale names why the run produced no output: the runtime's
    ``status`` as `` (status=<status>)`` and its ``error_detail`` as
    ``: <detail>`` (cut to CONTRACT_DETAIL_MAX_CHARS plus a marker), each only
    when given and non-empty.  The pass rationale ignores both.
    """
    if structured is not None:
        return True, "Contract passed: structured output is present"
    rationale = "Contract failed: structured output is None"
    if status:
        rationale += f" (status={status})"
    if error_detail:
        if len(error_detail) > CONTRACT_DETAIL_MAX_CHARS:
            error_detail = error_detail[:CONTRACT_DETAIL_MAX_CHARS] + " ... [truncated]"
        rationale += f": {error_detail}"
    return False, rationale


def _first_error(e: ValidationError) -> str:
    first = e.errors()[0]
    where = ".".join(str(part) for part in first["loc"]) or "<root>"
    return f"{e.error_count()} validation error(s), first at {where}: {first['msg']}"


def _validate_deck(value) -> tuple[DeckSpec | None, str]:
    """Validate ``value`` as a ``DeckSpec``; the reason is empty on success."""
    try:
        return DeckSpec.model_validate(value), ""
    except ValidationError as e:
        return None, _first_error(e)


# --------------------------------------------------------------------------- operations edits

class _Composed(NamedTuple):
    """An operations edit as production reads it: the answer, the deck it edits, the result."""

    out: ArchitectOutput
    prior: DeckSpec
    result: OperationsResult
    spec: DeckSpec


def _operations_given(structured) -> bool:
    """Production's routing rule (``architect_node``): an ``edit`` carrying ``operations`` or
    ``deck_changes`` (either one not None) takes the operations path, whatever else it carries."""
    return (
        isinstance(structured, dict)
        and structured.get("intent") == "edit"
        and (structured.get("operations") is not None
             or structured.get("deck_changes") is not None)
    )


def _refusal(problems: OperationProblems) -> str:
    codes = ", ".join(p.code for p in problems.problems)
    details = "; ".join(p.detail for p in problems.problems)
    return f"production would refuse ({codes}): {details}"


def _compose(structured: dict, current_deck_spec) -> _Composed | str:
    """Compose an operations edit over the current deck exactly as production does.

    ``apply_operations`` over the persisted slides (``operations=None`` is the empty list, the
    identity), then ``compose_edit_spec`` with the ``deck_changes``. A ``str`` says why it does not
    compose: an invalid answer or deck, or the problems production would refuse it with.
    """
    try:
        out = ArchitectOutput.model_validate(structured)
    except ValidationError as e:
        return f"the answer is not a valid ArchitectOutput ({_first_error(e)})"
    prior, why = _validate_deck(current_deck_spec)
    if prior is None:
        return f"current_deck_spec is not a valid DeckSpec ({why})"
    result = apply_operations(prior.slides, out.operations or [])
    if isinstance(result, OperationProblems):
        return _refusal(result)
    spec = compose_edit_spec(prior, result, out.deck_changes)
    if isinstance(spec, OperationProblems):
        return _refusal(spec)
    return _Composed(out, prior, result, spec)


def compose_operations_answer(output: dict, current_deck_spec: dict | None) -> dict:
    """An architect answer as the judge sees it: an operations edit in its composed form (C2).

    An ``edit`` carrying ``operations``/``deck_changes`` gets ``deck_spec``, the JSON dump of the
    spec production composes over ``current_deck_spec``, and ``target_positions``, the slides
    production builds (``rebuild``); every other key is kept. So an operations answer and a
    deck_spec answer (every existing reference and calibration) read alike to the judge.

    Any other answer comes back unchanged, and so does one production would refuse or that has
    no deck to compose against: failing it is the deterministic scorer's job. ``output`` is never
    mutated. Both judge paths (the ``judge`` scorer and ``calibrate``) reach this through
    ``judge.judge_payload``, for the candidate and for the reference.
    """
    if not _operations_given(output):
        return output
    composed = _compose(output, current_deck_spec)
    if isinstance(composed, str):
        return output
    return {
        **output,
        "deck_spec": composed.spec.model_dump(mode="json"),
        "target_positions": list(composed.result.rebuild),
    }


def _reference_deck(reference: dict | None, current_deck_spec) -> tuple[DeckSpec | None, str]:
    """The deck the case's reference answer leaves: its ``deck_spec``, or, for a reference given
    as operations, the spec they compose to. The reason is empty on success."""
    if _operations_given(reference):
        composed = _compose(reference, current_deck_spec)
        if isinstance(composed, str):
            return None, composed
        return composed.spec, ""
    return _validate_deck((reference or {}).get("deck_spec"))


def _deck_style_keeps_problem(
    out: ArchitectOutput, keeps: list[str], design_system_active: bool | None
) -> str:
    """Why a restyle answer does not keep ``keeps`` (``expect.deck_style_keeps``); empty if it does.

    Production restyles a deck only through ``deck_changes.deck_style``, and cleans it with
    ``sanitise_deck_style`` under the design-system flag before anything reads it. A style the
    sanitiser drops whole refuses the edit, and a class the cleaned CSS no longer defines (one
    defined only inside an ``@media`` block, say) is stripped from every kept slide that uses it.
    So the classes are read from the SANITISED CSS (Ruling R27), never the answer's raw text.

    The restyle is then held to a build's hygiene (Ruling R28): the sanitiser must return it
    unchanged, as ``_deck_style_score`` requires (a ``:root`` palette under a design system is
    dropped, which leaves its ``var()`` references undefined), and with a design system active its
    CSS holds no hex colour literal (``_hex_colour_problem``).
    """
    changes = out.deck_changes
    style = changes.deck_style if changes is not None else None
    if style is None:
        return (
            "deck_changes.deck_style is missing; this restyle is expected to change the deck "
            f"style and keep {', '.join(keeps)}")
    cleaned, notes = sanitise_deck_style(style, design_system_active=bool(design_system_active))
    if cleaned is None:
        return (
            f"the sanitiser drops deck_changes.deck_style whole ({'; '.join(notes)}), so "
            f"production refuses the edit and the deck loses {', '.join(keeps)}")
    missing = [name for name in keeps if name not in css_class_names(cleaned.css)]
    if missing:
        return (
            f"deck_changes.deck_style, once sanitised, does not define {', '.join(missing)}; "
            "every kept slide that uses it would lose its style")
    changed = _sanitiser_change(style, cleaned, notes)
    if changed:
        return f"deck_changes.deck_style: the sanitiser would change it ({changed})"
    if design_system_active:
        hexes = _hex_colour_problem(style.css)
        if hexes:
            return f"deck_changes.deck_style: {hexes}"
    return ""


def _operations_score(
    output: dict,
    expect: dict,
    current: dict | None,
    reference: dict | None,
    *,
    design_system_active: bool | None = None,
) -> tuple[bool, str]:
    """Score an architect edit given as operations with production's own semantics (spec §9).

    Production composes ``operations``/``deck_changes`` over the persisted deck
    (``apply_operations`` + ``compose_edit_spec``), builds exactly the ``rebuild`` set, and ignores
    the model's ``target_positions`` and any ``deck_spec`` on this path; so that is what is
    checked. The row passes only when:

    * the intent is ``edit``;
    * production composes the answer: no operations problem, and a valid composed spec;
    * ``rebuild`` equals ``expect.positions``;
    * the new slides (the ``None`` entries of ``layout``) are ``expect.inserted`` (default none);
    * ``layout`` equals ``expect.layout`` when the case gives one (persisted positions, ``None``
      for a new slide: what tells a delete or a move apart);
    * the instructed updates (``OperationsResult.edits``) are ``expect.instructed`` when the case
      gives one (edited-deck indices; C23);
    * every slide not rebuilt equals, field for field, the current deck's slide at the persisted
      position its row comes from;
    * ``DECK_LEVEL_FIELDS`` and the design contract equal the reference's, composed when the
      reference is itself given as operations;
    * when the case gives ``expect.deck_style_keeps`` (a restyle), ``_deck_style_keeps_problem``
      finds nothing: ``deck_changes.deck_style`` is present and still defines every listed class
      once sanitised under ``design_system_active`` (the case's), as production cleans it; the
      sanitiser returns it unchanged; and under a design system it holds no hex colour literal.
    """
    intent = output.get("intent") if isinstance(output, dict) else None
    if intent != "edit" or expect.get("intent") != "edit":
        return False, (
            f"Operations: intent {intent!r}, expected {expect.get('intent')!r}; only an edit "
            "is composed")
    missing = [
        name for name, value in (("reference", reference), ("current_deck_spec", current))
        if value is None
    ]
    if missing:
        return False, f"Operations: cannot score without {' and '.join(missing)}"

    composed = _compose(output, current)
    if isinstance(composed, str):
        return False, f"Operations: {composed}"
    ref_deck, why = _reference_deck(reference, current)
    if ref_deck is None:
        return False, f"Operations: the reference has no valid deck_spec ({why})"
    out, prior, result, spec = composed

    got_rebuild = list(result.rebuild)
    want_rebuild = sorted(expect.get("positions", []))
    if got_rebuild != want_rebuild:
        return False, f"Operations: production rebuilds {got_rebuild} != positions {want_rebuild}"
    got_layout = list(result.layout)
    got_inserted = [index for index, persisted in enumerate(got_layout) if persisted is None]
    want_inserted = sorted(expect.get("inserted", []))
    if got_inserted != want_inserted:
        return False, f"Operations: inserted {got_inserted} != {want_inserted}"
    if "layout" in expect and got_layout != list(expect["layout"]):
        return False, f"Operations: layout {got_layout} != {list(expect['layout'])}"
    if "instructed" in expect:
        # Production's own edits (Task 1): the updates whose non-blank instruction the builder
        # gets, as edited-deck indices. A replace's instruction is ignored, so it never counts.
        got_instructed = sorted(index for index, _ in result.edits)
        want_instructed = sorted(expect["instructed"])
        if got_instructed != want_instructed:
            return False, (
                f"Operations: production's instructed updates {got_instructed} != instructed "
                f"{want_instructed}")

    # A slide production does not rebuild keeps its row and its spec entry, so its composed spec
    # must be the current deck's, read from the deck itself rather than from the composition.
    current_by_position = {slide.position: slide for slide in prior.slides}
    rebuilt = set(got_rebuild)
    for index, (slide, persisted) in enumerate(zip(spec.slides, got_layout)):
        if index in rebuilt:
            continue
        before = current_by_position.get(persisted)
        if before is None:
            return False, (
                f"Operations: untouched slide {index} comes from position {persisted!r}, "
                "which the current deck does not have")
        changed = [
            name for name in SlideSpec.model_fields
            if name != "position" and getattr(slide, name) != getattr(before, name)
        ]
        if changed:
            return False, (
                f"Operations: untouched slide {index} (current position {persisted}) changed "
                f"{', '.join(changed)}")

    for field in DECK_LEVEL_FIELDS:
        if getattr(spec, field) != getattr(ref_deck, field):
            return False, (
                f"Operations: deck-level field {field} differs from the reference's "
                "(a change re-reviews every slide)")
    if spec.design_contract != ref_deck.design_contract:
        return False, (
            "Operations: deck-level field design_contract differs from the reference's "
            "(a change rebuilds every slide)")

    keeps = expect.get("deck_style_keeps")
    if keeps is not None:
        problem = _deck_style_keeps_problem(out, list(keeps), design_system_active)
        if problem:
            return False, f"Operations: {problem}"

    rationale = (
        f"Architect intent and operations match (rebuild {got_rebuild}, inserted {got_inserted}, "
        f"layout {got_layout})")
    if keeps is not None:
        rationale += f"; deck_changes.deck_style keeps {', '.join(keeps)}"
    targets = sorted(set(out.target_positions))
    if targets and targets != got_rebuild:
        rationale += (
            f"; model target_positions {targets} differ from {got_rebuild} "
            "(production ignores them on the operations path)")
    return True, rationale


# --------------------------------------------------------------------------- describe-only

#: The intents whose ``deck_spec`` a describe-only turn persists (``architect_node``): both reach
#: ``_description_keeps_what_it_cannot_see`` and the same deck-level write, and ``architect_router``
#: ends both turns before the foreman, so neither builds a slide.
REDESCRIPTION_INTENTS = ("edit", "build")


def _redescription_score(output: dict, expect: dict, current: dict | None) -> tuple[bool, str]:
    """Score the arc-review sweeper's re-description (a case whose ``expect`` has
    ``full_deck_spec``) with production's describe-only semantics.

    ``spec_sync.run_arc_review`` runs the turn with ``describe_only=True``. On it ``architect_node``
    applies no operations: it ignores ``operations`` and ``deck_changes``, persists the answer's
    ``deck_spec``, keeps the persisted spec whole instead when the answer's slide positions differ
    from it, and refuses an answer with no ``deck_spec`` without a retry. Any of those leaves the
    spec stale while the sweeper clears its marker. The row passes only when:

    * the intent is one of ``REDESCRIPTION_INTENTS``;
    * ``deck_spec`` is a valid DeckSpec whose slide positions equal the current deck's exactly;
    * ``operations`` and ``deck_changes`` are both None: a re-description is the full deck_spec
      alone (production would ignore the extra form here, but the answer mixes two edit forms).

    The model's own ``target_positions`` are noted, not failed: the turn builds nothing.
    """
    intent = output.get("intent") if isinstance(output, dict) else None
    if intent not in REDESCRIPTION_INTENTS:
        return False, (
            f"Re-description: intent {intent!r}, expected {expect.get('intent')!r} (an edit or a "
            "build); only those persist a deck_spec on a describe-only turn")
    if current is None:
        return False, "Re-description: cannot score without current_deck_spec"
    prior, why = _validate_deck(current)
    if prior is None:
        return False, f"Re-description: current_deck_spec is not a valid DeckSpec ({why})"

    given = [name for name in ("operations", "deck_changes") if output.get(name) is not None]
    if output.get("deck_spec") is None:
        instead = f", only {' and '.join(given)}" if given else ""
        return False, (
            f"Re-description: no deck_spec{instead}; a describe-only turn applies no operations or "
            "deck_changes, so production persists nothing and the sweeper clears its marker with "
            "the spec still stale")
    deck, why = _validate_deck(output["deck_spec"])
    if deck is None:
        return False, f"Re-description: deck_spec is not a valid DeckSpec ({why})"

    got = sorted(slide.position for slide in deck.slides)
    want = sorted(slide.position for slide in prior.slides)
    if got != want:
        diff = [
            f"{label} {sorted(positions)}"
            for label, positions in (("missing", set(want) - set(got)),
                                     ("added", set(got) - set(want)))
            if positions
        ]
        return False, (
            f"Re-description: deck_spec positions {got} != the current deck's {want} "
            f"({', '.join(diff)}); production keeps the persisted spec and drops the "
            "re-description")
    if given:
        return False, (
            f"Re-description: the deck_spec comes with {' and '.join(given)}; a re-description is "
            "the full deck_spec alone, with no operations or deck_changes")

    rationale = (
        f"Re-description: {intent} with the full deck_spec over positions {want}, no operations "
        "or deck_changes")
    targets = output.get("target_positions")
    if intent == "edit" and isinstance(targets, list):
        try:
            got_targets = sorted(set(targets))
        except TypeError:
            got_targets = targets
        if got_targets != want:
            rationale += (
                f"; model target_positions {got_targets} differ from {want} "
                "(a describe-only turn builds nothing)")
    return True, rationale


def _insert_score(
    structured: dict, expect: dict, reference: dict | None, current_deck_spec: dict | None
) -> tuple[bool, str]:
    """Score an architect insert turn with production's own semantics (#314, D10).

    Production ignores the model's ``target_positions`` on an insert and derives
    the turn from ``align_slides(current, output)``, so that is what is checked.
    """
    missing = [
        name for name, value in (("reference", reference), ("current_deck_spec", current_deck_spec))
        if value is None
    ]
    if missing:
        return False, f"Insert: cannot score without {' and '.join(missing)}"

    output, why = _validate_deck(structured.get("deck_spec"))
    if output is None:
        return False, f"Insert: no valid deck_spec in the output ({why})"
    current, why = _validate_deck(current_deck_spec)
    if current is None:
        return False, f"Insert: current_deck_spec is not a valid DeckSpec ({why})"
    # A reference given as operations (the edit-operations cases) is read in its composed form,
    # so a deck_spec answer to such a case still fails for production's own reason.
    ref_deck, why = _reference_deck(reference, current_deck_spec)
    if ref_deck is None:
        return False, f"Insert: the reference has no valid deck_spec ({why})"

    try:
        alignment = align_slides(current.slides, output.slides)
    except AlignmentRefused as e:
        return False, f"Insert: production would refuse ({e.code}): {e.detail}"

    want_inserted = list(expect["inserted"])
    got_inserted = list(alignment.inserted_indices)
    if got_inserted != want_inserted:
        return False, f"Insert: inserted {got_inserted} != {want_inserted}"
    want_revised = sorted(set(expect.get("positions", [])) - set(want_inserted))
    got_revised = sorted(alignment.revised_indices)
    if got_revised != want_revised:
        return False, f"Insert: revised {got_revised} != {want_revised}"
    # Production builds inserted | revised (D3); a case whose positions omit an
    # inserted slide would otherwise pass while production builds more than it names.
    built = sorted(set(got_inserted) | set(got_revised))
    want_built = sorted(set(expect.get("positions", [])))
    if built != want_built:
        return False, f"Insert: production builds {built} != positions {want_built}"

    for field in DECK_LEVEL_FIELDS:
        if getattr(output, field) != getattr(ref_deck, field):
            return False, f"Insert: deck-level field {field} {_RE_REVIEW}"
    if output.design_contract != ref_deck.design_contract:
        return False, f"Insert: deck-level field design_contract {_RE_REVIEW}"

    rationale = (
        f"Architect intent and insert alignment match "
        f"(inserted {got_inserted}, revised {got_revised})")
    targets = structured.get("target_positions")
    if isinstance(targets, list):
        want_targets = sorted(set(expect.get("positions", [])))
        try:
            got_targets = sorted(set(targets))
        except TypeError:
            got_targets = targets
        if got_targets != want_targets:
            rationale += (
                f"; model target_positions {got_targets} differ from {want_targets} "
                "(production ignores them on an insert)")
    return True, rationale


# --------------------------------------------------------------------------- deck style

#: A hex colour literal, as the value of a CSS ``hash`` token (no leading ``#``).
_HEX_COLOUR = re.compile(r"[0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8}")

#: The inline declarations a slide built on a deck style must not carry: the deck style and the
#: design system provide the paint, so inline styles are for layout only.
DECK_STYLE_PAINT_PROPERTIES = (
    "color", "background", "background-color", "font-size", "font-family", "border-color",
)


def _hex_literals(css: str) -> list[str]:
    """The hex colour literals in ``css``'s declaration values, in source order, each once.

    Comments, strings and selectors (``#id``) never count; a ``url(data:...)`` is one token, so
    an SVG's ``%23fff`` does not either.
    """
    found: list[str] = []

    def walk(tokens) -> None:
        for tok in tokens:
            if tok.type == "hash" and _HEX_COLOUR.fullmatch(tok.value):
                literal = f"#{tok.value}"
                if literal not in found:
                    found.append(literal)
            elif tok.type == "function":
                walk(tok.arguments)
            elif tok.type in ("() block", "[] block", "{} block"):
                walk(tok.content)

    for rule in tinycss2.parse_stylesheet(css, skip_comments=True, skip_whitespace=True):
        if rule.type != "qualified-rule":
            continue
        items = tinycss2.parse_blocks_contents(
            rule.content, skip_comments=True, skip_whitespace=True)
        for item in items:
            if item.type == "declaration":
                walk(item.value)
    return found


def _hex_colour_problem(css: str) -> str:
    """Why ``css`` breaks the design-system colour rule (its hex literals named); empty if not.

    Used under an active design system, which supplies the colours as tokens, by both the build's
    ``_deck_style_score`` and the restyle's ``_deck_style_keeps_problem``.
    """
    hexes = _hex_literals(css)
    if not hexes:
        return ""
    return (
        f"hex colour literal(s) {', '.join(hexes)} under an active design system; its colours "
        "must be the design system's tokens")


def _sanitiser_change(style, cleaned, notes: tuple[str, ...]) -> str:
    """What ``sanitise_deck_style`` changed in ``style`` (its notes); empty when it returned the
    very same object with ``()`` notes (C24)."""
    if not notes and cleaned is style:
        return ""
    return "; ".join(notes) or "it returned a different style"


def _deck_style_score(
    structured: dict, expect: dict, design_system_active: bool | None
) -> tuple[bool, str]:
    """Score the deck style an architect build answer authors (a case whose ``expect`` has
    ``deck_style: true``). It reads the answer's ``deck_spec``. The row passes only when:

    * ``deck_spec.deck_style`` is present;
    * it has 1 to ``DECK_STYLE_MAX_COMPONENTS`` components;
    * its CSS is at most ``DECK_STYLE_MAX_CHARS`` characters;
    * ``sanitise_deck_style`` returns it unchanged: the very same object, with ``()`` notes (C24);
    * every slide has a non-blank ``look``;
    * with a design system active, its CSS holds no hex colour literal (the design system supplies
      the colours as tokens). A ``:root`` rule needs no exemption here: under a design system the
      sanitiser drops it, which already fails the row;
    * when ``expect`` has ``logo_handles`` (Addendum A: the handles of the payload's
      ``deck_style_context.logos``, written by the generator, since this scorer cannot see the
      payload), the style has a footer piece (``_footer_problem``) holding both page tokens and,
      when the list is not empty, one of those logos. Without the key no footer is required.

    A failure's rationale names its cause; a sanitiser failure quotes the notes.
    """
    deck, why = _validate_deck((structured or {}).get("deck_spec"))
    if deck is None:
        return False, f"Deck style: no valid deck_spec to read deck_style from ({why})"
    style = deck.deck_style
    if style is None:
        return False, (
            "Deck style: deck_spec.deck_style is missing; this build is expected to author one")
    count = len(style.components)
    if not 1 <= count <= DECK_STYLE_MAX_COMPONENTS:
        return False, (
            f"Deck style: {count} components, expected 1 to {DECK_STYLE_MAX_COMPONENTS}")
    if len(style.css) > DECK_STYLE_MAX_CHARS:
        return False, (
            f"Deck style: its CSS is {len(style.css)} characters, over the "
            f"{DECK_STYLE_MAX_CHARS} limit")
    cleaned, notes = sanitise_deck_style(style, design_system_active=bool(design_system_active))
    changed = _sanitiser_change(style, cleaned, notes)
    if changed:
        return False, f"Deck style: the sanitiser would change it ({changed})"
    lookless = [slide.position for slide in deck.slides if slide.look is None]
    if lookless:
        return False, f"Deck style: slides {lookless} have no look (blank or missing)"
    if design_system_active:
        hexes = _hex_colour_problem(style.css)
        if hexes:
            return False, f"Deck style: {hexes}"
    footer = ""
    if "logo_handles" in (expect or {}):
        problem = _footer_problem(style.components, list(expect["logo_handles"] or []))
        if problem:
            return False, f"Deck style: {problem}"
        footer = ", a footer piece with the page tokens"
        if expect["logo_handles"]:
            footer += " and a logo"
    return True, (
        f"Deck style: clean ({count} components, {len(style.css)} characters, every slide has a "
        f"look{footer})")


#: The page tokens a deck style's footer piece carries (production swaps them for the slide's
#: number and the deck's count on every read).
PAGE_TOKENS = ("{{slide:number}}", "{{slide:count}}")


def _is_footer_piece(component) -> bool:
    """A footer piece: a component whose name or one of whose class names contains "footer" (any
    case). Deterministic, so the architect prompt can name the same rule."""
    return "footer" in component.name.lower() or any(
        "footer" in name.lower() for name in component.class_names)


def _footer_problem(components, logo_handles: list[str]) -> str:
    """Why no footer piece of ``components`` qualifies; empty when one does.

    A footer piece qualifies when its ``example_html`` holds both ``PAGE_TOKENS`` and, when
    ``logo_handles`` is not empty, one of them. Tokens or a logo elsewhere in the style do not
    count. The rationale names each footer piece's missing items.
    """
    footers = [comp for comp in components if _is_footer_piece(comp)]
    if not footers:
        return (
            'no footer piece (a component whose name or class names contain "footer") to carry '
            "the page number and count")
    problems = []
    for comp in footers:
        example = comp.example_html or ""
        missing = [f"the page token {token}" for token in PAGE_TOKENS if token not in example]
        if logo_handles and not any(handle in example for handle in logo_handles):
            missing.append(
                "a logo from deck_style_context.logos (" + ", ".join(logo_handles) + ")")
        if not missing:
            return ""
        problems.append(f"the footer piece {comp.name!r} lacks {' and '.join(missing)}")
    return "; ".join(problems)


class _InlineStyles(HTMLParser):
    """Every ``style`` attribute value in an HTML fragment, decoded, in document order."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.values: list[str] = []

    def handle_starttag(self, tag, attrs) -> None:
        self.values.extend(value for name, value in attrs if name == "style" and value)


def _inline_paint(html: str) -> list[str]:
    """``name: value`` of every inline declaration of a ``DECK_STYLE_PAINT_PROPERTIES`` property,
    in document order, each once."""
    parser = _InlineStyles()
    parser.feed(html)
    parser.close()
    found: list[str] = []
    for text in parser.values:
        for item in tinycss2.parse_blocks_contents(text, skip_comments=True, skip_whitespace=True):
            if item.type == "declaration" and item.lower_name in DECK_STYLE_PAINT_PROPERTIES:
                decl = f"{item.lower_name}: {tinycss2.serialize(item.value).strip()}"
                if decl not in found:
                    found.append(decl)
    return found


def deck_style_use_score(html: str, payload: dict, expect: dict) -> tuple[bool, str]:
    """Score how a builder slide uses the deck style it was given (a case whose ``expect`` has
    ``deck_style_classes``). The row passes only when:

    * every class in ``expect.deck_style_classes`` is used in ``html``;
    * no inline ``style`` declares one of ``DECK_STYLE_PAINT_PROPERTIES`` (inline styles are
      layout only: the paint comes from the design system and the deck style);
    * every class ``html`` uses is defined by ``payload["section_css"]`` or by
      ``payload["deck_style"]["css"]``.

    Every failing condition is named in the rationale.
    """
    wanted = list(expect.get("deck_style_classes") or [])
    style = (payload or {}).get("deck_style") or {}
    used = html_class_names(html or "")
    defined = (css_class_names((payload or {}).get("section_css") or "")
               | css_class_names(style.get("css") or ""))

    reasons = []
    unused = [name for name in wanted if name not in used]
    if unused:
        reasons.append(f"deck-style class(es) not used: {', '.join(unused)}")
    painted = _inline_paint(html or "")
    if painted:
        reasons.append(
            f"inline paint, which the design system and deck style provide: {'; '.join(painted)}")
    undefined = sorted(used - defined)
    if undefined:
        reasons.append(
            "class(es) defined by neither the template CSS nor the deck style: "
            f"{', '.join(undefined)}")
    if reasons:
        return False, "Deck style use: " + "; ".join(reasons)
    return True, (
        f"Deck style use: uses {', '.join(wanted) or 'no listed class'}; no inline paint; every "
        "class is defined")


# --------------------------------------------------------------------------- brand assets

#: The production brand-asset search's tool name (``build_ds_asset_tool``), as a run records it.
BRAND_SEARCH_TOOL = "search_brand_assets"


def _asset_handles(text: str) -> list[str]:
    """The ``{{ds-asset:N}}`` handles in ``text``, in order, each once."""
    found: list[str] = []
    for match in DS_ASSET_PLACEHOLDER_PATTERN.finditer(text or ""):
        if match.group(0) not in found:
            found.append(match.group(0))
    return found


def _payload_handles(payload: dict) -> set[str]:
    """The handles the role was given: the template section's (``section_html``) and those in the
    deck style's component examples."""
    payload = payload or {}
    given = set(_asset_handles(payload.get("section_html") or ""))
    for component in ((payload.get("deck_style") or {}).get("components") or []):
        given.update(_asset_handles((component or {}).get("example_html") or ""))
    return given


def brand_asset_use_score(
    html: str, payload: dict, expect: dict, *, tool_calls
) -> tuple[bool, str]:
    """Score the brand assets a builder slide places (a case whose ``expect`` has
    ``brand_assets``: the handles of the asset index the run's search answers from). It is pure:
    the index is ``expect["brand_assets"]``. The row passes only when:

    * ``html`` places at least one ``{{ds-asset:N}}`` from the index (a handle the payload itself
      carries does not count: re-using the template's sample image is not a searched asset);
    * every other handle in ``html`` is in the index or one the payload carries
      (``section_html``, a deck-style component's ``example_html``): an invented one fails;
    * ``tool_calls`` (the run's record; ``()``, ``None`` or MLflow's list) holds a
      ``search_brand_assets`` call. Another tool's call does not count;
    * when ``expect`` lists ``brand_icons`` (the index's icon-kind handles, Ruling RA10), ``html``
      places at least one of them: a logo beside hand-drawn glyphs does not answer a look that
      asks for icons.

    Every failing condition is named in the rationale.
    """
    index = list((expect or {}).get("brand_assets") or [])
    icons = list((expect or {}).get("brand_icons") or [])
    used = _asset_handles(html or "")
    given = _payload_handles(payload)
    placed = [h for h in used if h in index]
    placed_icons = [h for h in placed if h in icons]
    outside = [h for h in used if h not in index and h not in given]
    searched = any(
        isinstance(call, Mapping) and call.get("name") == BRAND_SEARCH_TOOL
        for call in (tool_calls or ())
    )

    reasons = []
    if not placed:
        reasons.append("places no brand-asset handle from the asset index")
    if icons and not placed_icons:
        reasons.append(
            f"places no brand icon from the asset index ({', '.join(icons)}); a logo alone does "
            "not answer a look that asks for icons")
    if outside:
        reasons.append(
            f"places asset(s) neither in the index nor given in the payload: {', '.join(outside)}")
    if not searched:
        reasons.append(f"the run made no {BRAND_SEARCH_TOOL} call")
    if reasons:
        return False, "Brand assets: " + "; ".join(reasons)
    icon_note = f" (icons: {', '.join(placed_icons)})" if icons else ""
    return True, (
        f"Brand assets: places {', '.join(placed)} from the asset index{icon_note}, after a "
        f"{BRAND_SEARCH_TOOL} call")


# --------------------------------------------------------------------------- the image tool

#: The architect's image tool (``image_generation_tool.IMAGE_TOOL_NAME``), as a run records it.
IMAGE_TOOL = "generate_image"


def image_tool_calls(tool_calls) -> list[Mapping]:
    """The run's ``generate_image`` calls, in call order; another tool's calls are ignored.

    ``tool_calls`` is the run's record (``RunResult.tool_calls``: ``()``, ``None`` or the list
    MLflow stores), one entry per call the tool started.
    """
    return [
        call for call in (tool_calls or ())
        if isinstance(call, Mapping) and call.get("name") == IMAGE_TOOL
    ]


def image_tool_tokens(tool_calls) -> list[str]:
    """Every token the run's image calls saved, in order, each once."""
    tokens: list[str] = []
    for call in image_tool_calls(tool_calls):
        for saved in call.get("saved") or ():
            token = saved.get("token") if isinstance(saved, Mapping) else None
            if isinstance(token, str) and token not in tokens:
                tokens.append(token)
    return tokens


# --------------------------------------------------------------------------- the data tools

#: A question that is SQL, not a natural-language ask. DOTALL: SQL split across lines counts.
_SQL_QUESTION_RE = re.compile(r"\bselect\b.+\bfrom\b", re.IGNORECASE | re.DOTALL)


def data_tool_score(outputs, expectations, trace_or_record=None) -> tuple[bool, str] | None:
    """Score which data tool an analyst run asked first (a case whose ``expect`` has
    ``first_tool``); ``None`` (not scored) for any other case.

    Called as an MLflow scorer is: ``outputs`` is the row's predict output (it carries
    ``tool_calls``), ``expectations`` the row's expectations (the case's ``expect`` under
    ``"expect"``), and ``trace_or_record`` the run's record (``RunResult.tool_calls``, a tuple, or
    the list MLflow stores); without a record, ``outputs["tool_calls"]`` is used. Passes when:

    * the first recorded call's name is ``expect["first_tool"]``;
    * with ``expect["no_sql"]``, no recorded ``question`` argument is SQL.
    """
    expect = (expectations or {}).get("expect") or {}
    want = expect.get("first_tool")
    if not want:
        return None
    record = trace_or_record if isinstance(trace_or_record, (list, tuple)) else None
    if record is None:
        record = (outputs or {}).get("tool_calls")
    calls = [c for c in (record or ()) if isinstance(c, Mapping)]
    reasons: list[str] = []
    if not calls:
        reasons.append(f"no data tool was called, expected {want!r} first")
    elif calls[0].get("name") != want:
        reasons.append(f"first call was {calls[0].get('name')!r}, expected {want!r}")
    if expect.get("no_sql"):
        for call in calls:
            question = (call.get("args") or {}).get("question")
            if isinstance(question, str) and _SQL_QUESTION_RE.search(question):
                reasons.append(f"{call.get('name')!r} was asked SQL, not a business question")
                break
    if reasons:
        return False, "Data tool: " + "; ".join(reasons)
    return True, f"Data tool: first call was {want!r}" + (
        ", and no question was SQL" if expect.get("no_sql") else "")


def _committed_slides(answer: dict, current_deck_spec) -> tuple[list[SlideSpec] | None, str]:
    """The slides an edit leaves, in deck order (index ``n - 1`` is slide ``n``), as production
    commits them: an operations edit composed over the current deck, else the answer's
    ``deck_spec``. The reason is empty on success."""
    if _operations_given(answer):
        composed = _compose(answer, current_deck_spec)
        if isinstance(composed, str):
            return None, composed
        return list(composed.spec.slides), ""
    if answer.get("deck_spec") is None:
        return None, "the answer carries no deck_spec or operations to place the image with"
    spec, why = _validate_deck(answer["deck_spec"])
    if spec is None:
        return None, f"deck_spec is not a valid DeckSpec ({why})"
    return sorted(spec.slides, key=lambda slide: slide.position), ""


def image_tool_score(
    structured: dict | None, expect: dict, *, tool_calls, current_deck_spec: dict | None = None
) -> tuple[bool, str]:
    """Score how an architect answer uses the ``generate_image`` tool (a case whose ``expect``
    has ``image_tool``: ``called``, then ``count``, ``kinds`` and, for an exact ask, the 1-based
    ``slide`` the image goes on). ``tool_calls`` is the run's record. The row passes only when:

    * the intent is ``expect["intent"]``, when the case gives one;
    * with ``called``: the run made exactly one image call, of ``count`` images and of a kind in
      ``kinds``. Without it: the run made no image call;
    * no image reference in the answer is invented. As production does on a turn whose tool
      made images, the answer's references are first reconciled against the returned tokens and
      the references the current deck carries (``reconcile_model_strings``): a mistyped tail is
      corrected, anything else is removed, and a removed one fails the row;
    * ``message`` carries no ``{{image:...}}`` reference and no returned token;
    * with ``slide`` (an exact ask): a returned token's reference is in that slide's
      ``content_brief`` in the deck the edit leaves (an operations edit composed over the current
      deck, as production composes it), and on no other slide. Without it (options, or no image
      ask): nothing outside ``message`` references a returned token either.

    Whether the reply asks the user to pick an option is the judge's to read, not this scorer's.
    Every failing condition is named in the rationale.
    """
    want = dict((expect or {}).get("image_tool") or {})
    if not isinstance(structured, dict):
        return False, "Image tool: no architect output to score"
    calls = image_tool_calls(tool_calls)
    tokens = image_tool_tokens(tool_calls)
    reasons: list[str] = []
    notes: list[str] = []

    want_intent = (expect or {}).get("intent")
    if want_intent is not None and structured.get("intent") != want_intent:
        reasons.append(f"intent {structured.get('intent')!r}, expected {want_intent!r}")

    if want.get("called"):
        if len(calls) != 1:
            reasons.append(f"called {IMAGE_TOOL} {len(calls)} time(s), expected exactly once")
        if calls:
            args = calls[0].get("args") or {}
            if args.get("count") != want.get("count"):
                reasons.append(f"count {args.get('count')!r}, expected {want.get('count')!r}")
            kinds = list(want.get("kinds") or [])
            if kinds and args.get("kind") not in kinds:
                reasons.append(f"kind {args.get('kind')!r}, expected one of {', '.join(kinds)}")
    elif calls:
        reasons.append(
            f"called {IMAGE_TOOL} {len(calls)} time(s) on a turn that asks for no image")

    known = set(tokens) | refs_in(current_deck_spec)
    if tokens:
        answer, removed = reconcile_model_strings(structured, known)
        invented = sorted({ref for _, ref in removed})
        corrected = sorted(refs_in(structured) - known - set(invented))
        if corrected:
            notes.append(
                "a mistyped reference was corrected, as production does: " + ", ".join(corrected))
    else:
        answer = structured
        invented = sorted(refs_in(structured) - known)
    if invented:
        reasons.append(
            "invented image reference(s), which production removes: " + ", ".join(invented))

    message = structured.get("message") or ""
    if refs_in(message) or any(token in message for token in tokens):
        reasons.append(
            "message carries an image reference or a generated token; a reference belongs only "
            "in a slide's content_brief")

    slide = want.get("slide")
    if slide is not None:
        slides, why = _committed_slides(answer, current_deck_spec)
        if slides is None:
            reasons.append(f"cannot place the image: {why}")
        elif not 1 <= slide <= len(slides):
            reasons.append(f"the edited deck has no slide {slide}")
        else:
            if not set(tokens) & refs_in(slides[slide - 1].content_brief):
                reasons.append(f"no generated image reference in slide {slide}'s content_brief")
            elsewhere = [
                number for number, other in enumerate(slides, start=1)
                if number != slide and set(tokens) & refs_in(other.model_dump())
            ]
            if elsewhere:
                reasons.append(
                    "a generated image is also on "
                    + ", ".join(f"slide {number}" for number in elsewhere))
    else:
        rest = json.dumps({key: value for key, value in answer.items() if key != "message"})
        leaked = [token for token in tokens if token in rest]
        if leaked:
            reasons.append(
                "the answer references generated image(s) on a turn that places nothing: "
                + ", ".join(leaked))

    if reasons:
        return False, "Image tool: " + "; ".join(reasons)
    if want.get("called"):
        args = calls[0].get("args") or {}
        parts = [f"one {IMAGE_TOOL} call (count {args.get('count')}, kind {args.get('kind')})"]
    else:
        parts = [f"no {IMAGE_TOOL} call"]
    if want_intent is not None:
        parts.append(f"intent {want_intent}")
    if slide is not None:
        parts.append(f"a generated image is in slide {slide}'s content_brief and in no message")
    elif tokens:
        parts.append(f"nothing references the {len(tokens)} generated image(s)")
    return True, "Image tool: " + "; ".join(parts + notes)


def expected_category_score(
    agent_key: str,
    structured: dict,
    expect: dict,
    *,
    reference: dict | None = None,
    current_deck_spec: dict | None = None,
    design_system_active: bool | None = None,
) -> tuple[bool, str]:
    """Role-dispatched expected category scorer.

    - architect: checks intent match, and for edit mode, target_positions match positions (as sets).
      A case whose ``expect`` has ``full_deck_spec`` (the arc-review sweeper's describe-only turn)
      is scored by ``_redescription_score`` alone, ahead of every other check, since production
      applies no operations on that turn and persists a build's deck_spec as it does an edit's.
      A case whose ``expect`` has ``deck_style: true`` also needs ``_deck_style_score`` to pass,
      checked right after the intent (``design_system_active`` is the case's).
      An edit answer carrying ``operations`` or ``deck_changes`` is scored by ``_operations_score``
      on every other edit case, as production's operations path takes it whatever else it carries;
      on a case whose ``expect`` has ``deck_style_keeps`` (a restyle) it also checks the sanitised
      ``deck_changes.deck_style``, and holds it to a build's sanitiser and colour rules
      (``design_system_active`` is the case's).
      Otherwise an edit case whose ``expect`` has ``"inserted"`` is scored by ``_insert_score``.
      Both need the case's ``reference`` output and the payload's ``current_deck_spec``.
    - data_analyst: checks outcome match
    - build_reviewer/fix_reviewer/deck_reviewer: checks findings against expected
      criteria/positions,
      guards unknown criteria, and optionally checks verdict for fix_reviewer
    """
    if not isinstance(structured, dict):
        return False, f"Structured output is not a dict: {type(structured).__name__}"

    if agent_key == "architect":
        # The sweeper's describe-only re-description: no operations path, a build counts as an edit
        if expect.get("full_deck_spec"):
            return _redescription_score(structured, expect, current_deck_spec)

        # Check intent match
        if structured.get("intent") != expect.get("intent"):
            return False, (
                f"Intent mismatch: got {structured.get('intent')!r}, "
                f"expected {expect.get('intent')!r}")

        # A build case that expects a deck style: ANDed after the intent check
        if expect.get("deck_style"):
            ok, why = _deck_style_score(structured, expect, design_system_active)
            if not ok:
                return False, why

        # An edit given as operations is scored as production composes it (spec §9)
        if _operations_given(structured):
            return _operations_score(
                structured, expect, current_deck_spec, reference,
                design_system_active=design_system_active)

        # An insert is scored with production's own alignment, not the model's targets
        if structured.get("intent") == "edit" and "inserted" in expect:
            return _insert_score(structured, expect, reference, current_deck_spec)

        # For edit, also check target_positions match positions (as sets)
        if structured.get("intent") == "edit":
            got_positions = set(structured.get("target_positions", []))
            expect_positions = set(expect.get("positions", []))
            if got_positions != expect_positions:
                return False, (
                    f"Target positions mismatch: got {got_positions}, "
                    f"expected {expect_positions}")

        return True, "Architect intent and positions match"

    elif agent_key == "data_analyst":
        # Check outcome match
        if structured.get("outcome") != expect.get("outcome"):
            return False, (
                f"Outcome mismatch: got {structured.get('outcome')!r}, "
                f"expected {expect.get('outcome')!r}")
        return True, "Data analyst outcome matches"

    elif agent_key in ["build_reviewer", "fix_reviewer", "deck_reviewer"]:
        # Check findings
        findings = structured.get("findings") or []

        # First, check for unknown criteria
        for f in findings:
            criterion = f.get("criterion")
            if criterion not in CRITERIA:
                return False, f"Unknown criterion: {criterion!r}"

        # Build set of (criterion, position) tuples from findings
        got = set()
        for f in findings:
            criterion = f.get("criterion")
            position = f.get("slide_index")
            got.add((criterion, position))

        # Build objective_got: set of objective criteria
        objective_got = {c for (c, _) in got if CRITERIA[c].objective}

        # Get expected criteria and positions
        expect_criteria = set(expect.get("criteria", []))
        expect_positions = set(expect.get("positions", []))

        # Build expected set: all combinations of (criterion, position)
        expected = {(c, p) for c in expect_criteria for p in expect_positions}

        # A planted criterion with no positions must still appear somewhere
        if expect_criteria and not expect_positions:
            absent = expect_criteria - {c for (c, _) in got}
            if absent:
                return False, f"Missing expected criteria: {absent}"

        # Check 1: every expected (criterion, position) must be present
        if not expected.issubset(got):
            missing = expected - got
            return False, f"Missing expected findings: {missing}"

        # Check 2: no objective criterion outside expect_criteria should appear
        unplanted_objectives = objective_got - expect_criteria
        if unplanted_objectives:
            return False, f"Unplanted objective criteria found: {unplanted_objectives}"

        # Check 3 (fix_reviewer): verdict check if present in expect
        if agent_key == "fix_reviewer" and "verdict" in expect:
            got_verdict = structured.get("verdict")
            expect_verdict = expect.get("verdict")
            if got_verdict != expect_verdict:
                return False, f"Verdict mismatch: got {got_verdict!r}, expected {expect_verdict!r}"

        return True, "All expected findings match and no unplanted objective criteria"

    else:
        return False, f"Unknown agent: {agent_key!r}"


def render_measures_score(measures: RenderMeasures, html: str) -> tuple[bool, str]:
    """Pass iff all render measures are clean.

    Requires:
    - measures.rendered is True
    - overflow_px == 0
    - min_contrast >= 4.5
    - off_palette == ()
    - console_errors == ()
    - safe_area_px == 0 (no text/media past Tellr's 88px-side / 56px-vertical safe area)
    - no "<style" tag in HTML (case-insensitive)
    """
    reasons = []

    if not measures.rendered:
        reasons.append("Rendering failed")

    if measures.overflow_px != 0:
        reasons.append(f"Overflow: {measures.overflow_px}px")

    if measures.min_contrast < 4.5:
        reasons.append(f"Contrast too low: {measures.min_contrast}")

    if measures.off_palette:
        reasons.append(f"Off-palette colors: {measures.off_palette}")

    if measures.console_errors:
        reasons.append(f"Console errors: {measures.console_errors}")

    if measures.safe_area_px > 0:
        reasons.append(
            f"Safe area intrusion: {measures.safe_area_px}px past the 88px/56px safe area")

    if "<style" in html.lower():
        reasons.append("Inline style tag found in HTML")

    if reasons:
        return False, "; ".join(reasons)

    return True, "All render measures passed"


# --------------------------------------------------------------------------- edit_scope

def _path_key(path: str) -> tuple[int, ...]:
    return tuple(int(step) for step in path.split("."))


def _child_path(parent: str, index: int) -> str:
    return f"{parent}.{index}" if parent else str(index)


def _marked_paths(body: Tag) -> list[str]:
    """The path of every element of ``body`` carrying ``POINTED_ATTR``, in document order."""
    found: list[str] = []

    def walk(element: Tag, path: str) -> None:
        for index, child in enumerate(c for c in element.children if isinstance(c, Tag)):
            child_path = _child_path(path, index)
            if POINTED_ATTR in child.attrs:
                found.append(child_path)
            walk(child, child_path)

    walk(body, "")
    return found


def _compared_children(element: Tag, path: str) -> list[tuple]:
    """``element``'s children as ``edit_scope`` compares them, in document order.

    Each element child is ``("element", path, tag)``. The text between two element children is
    one ``("text", text)``, its whitespace collapsed; a run that is only whitespace counts as
    nothing. Comments are dropped, so the text either side of one joins up.
    """
    items: list[tuple] = []
    run: list[str] = []

    def flush() -> None:
        text = " ".join("".join(run).split())
        if text:
            items.append(("text", text))
        run.clear()

    index = 0
    for child in element.children:
        if isinstance(child, Comment):
            continue
        if isinstance(child, Tag):
            flush()
            items.append(("element", _child_path(path, index), child))
            index += 1
        elif isinstance(child, NavigableString):
            run.append(str(child))
    flush()
    return items


def _first_difference(
    before: Tag, after: Tag, path: str, scope: frozenset[str]
) -> tuple[str, str] | None:
    """The first element, in document order, whose tag, attributes or own text differ between
    ``before`` and ``after``, as ``(path, what differs)``; ``None`` when the trees are equal.

    An element at a path in ``scope``, on either side, is a placeholder: equal to any other
    element at that path, whatever it holds.
    """
    if path in scope:
        return None
    if before.name != after.name:
        return path, f"<{before.name}> became <{after.name}>"
    if dict(before.attrs) != dict(after.attrs):
        changed = sorted(
            name for name in set(before.attrs) | set(after.attrs)
            if before.attrs.get(name) != after.attrs.get(name))
        return path, f"<{before.name}> attribute {', '.join(changed)} changed"
    kids_before = _compared_children(before, path)
    kids_after = _compared_children(after, path)
    for index in range(max(len(kids_before), len(kids_after))):
        a = kids_before[index] if index < len(kids_before) else None
        b = kids_after[index] if index < len(kids_after) else None
        if a is None or b is None:
            # Something on one side only: an element is named by its own path.
            extra = a if b is None else b
            if extra[0] == "element":
                where = extra[1]
                if where in scope:
                    return where, "the element in scope there is missing from one side"
                return where, (f"<{extra[2].name}> is missing from the output" if b is None
                               else f"<{extra[2].name}> was added")
            return path, f"<{before.name}> text differs"
        if a[0] != b[0]:
            return path, f"<{before.name}> text differs"
        if a[0] == "text":
            if a[1] != b[1]:
                return path, f"<{before.name}> text differs"
            continue
        found = _first_difference(a[2], b[2], a[1], scope)
        if found is not None:
            return found
    return None


def edit_scope_score(payload: dict, output: dict, *, scope_paths=()) -> tuple[bool, str]:
    """Pass iff the builder's edit kept everything outside the elements the user pointed at.

    ``payload["current_html"]`` (the stored slide, its pointed elements marked
    ``data-tellr-pointed``) and ``output["html"]``, as the model returned it, are parsed alike
    (``parse_slide_body``). Every marked input element, and every path in ``scope_paths`` (a
    case whose instruction names the pointed text's box, W5), is in scope: it and the element at
    the same path in the output stand in as one placeholder. Everything else must be equal: the
    same tags, the same attributes (in any order), the same text with whitespace collapsed (a
    whitespace-only run counts as nothing), with comments dropped. So a mark left on a pointed
    element is fine, and a mark anywhere else is a changed attribute (W6). A pointed path the
    output no longer has fails, naming the path. ``current_scripts`` is not compared. The fail
    rationale names the first differing path (Task 4's notation); a widened scope is named in
    both rationales.
    """
    before = parse_slide_body((payload or {}).get("current_html") or "")
    after = parse_slide_body((output or {}).get("html") or "")
    pointed = _marked_paths(before)
    widened = sorted({str(p) for p in scope_paths} - set(pointed), key=_path_key)
    scope = frozenset(pointed) | frozenset(widened)
    where = f"the pointed elements ({', '.join(pointed) or 'none'})"
    if widened:
        where += f" and the case's widened scope ({', '.join(widened)})"
    for path in sorted(scope, key=_path_key):
        if element_at_path(before, path) is not None and element_at_path(after, path) is None:
            return False, (
                f"edit_scope: the element in scope at {path} is missing from the output "
                f"(scope: {where})")
    found = _first_difference(before, after, "", scope)
    if found is not None:
        path, what = found
        return False, f"edit_scope: the slide changed outside {where} at {path}: {what}"
    return True, f"edit_scope: nothing changed outside {where}"


# --------------------------------------------------------------------------- hand edits

def hand_edits_input(payload) -> str:
    """The slide a builder or fixer case hands its role, as ``hand_edits_kept`` reads it.

    ``current_html`` when the payload has that key (a builder edit), else ``html`` (a fixer
    case), with every pointer mark stripped (``strip_pointer_marks``): the mark is the pointer,
    not part of the user's element. Anything that is not a string reads as ``""``.
    """
    p = payload if isinstance(payload, Mapping) else {}
    html = p["current_html"] if "current_html" in p else p.get("html")
    return strip_pointer_marks(html) if isinstance(html, str) else ""


def _excluded(before: Tag, after: Tag, paths) -> list[str]:
    """Empty, in place, the element at each of ``paths`` (read on ``before``) in both trees.

    A path that names no element of ``before`` excludes nothing; one ``after`` lacks is simply
    absent there. Each excluded element keeps only its own tag, so it gives no hand edit of its
    own, holds none, and the tree re-parses as it was. Returns the paths excluded, in order.
    """
    excluded, targets = [], []
    for path in paths:
        element = element_at_path(before, path)
        if element is None or path in excluded:
            continue
        excluded.append(path)
        targets.append(element)
        other = element_at_path(after, path)
        if other is not None:
            targets.append(other)
    for element in targets:
        element.clear()
        element.attrs = {}
    return excluded


def _first_differing(a: tuple, b: tuple) -> int:
    """The 1-based index of the first entry where ``a`` and ``b`` differ (``a != b``)."""
    for index, (x, y) in enumerate(zip(a, b), start=1):
        if x != y:
            return index
    return min(len(a), len(b)) + 1


def hand_edits_kept_score(payload, output, *, hand_change=()) -> tuple[bool, str]:
    """Pass iff the builder's or the fixer's output keeps every hand edit of its input.

    The input is ``hand_edits_input(payload)``; the output is ``output["html"]`` as returned (a
    missing or non-string html counts as ``""``). Both are reduced to their hand edits with
    ``hand_edit_signature`` (``src/domain/hand_edits.py``), which must be equal. Each path of
    ``hand_change`` (Task 4's notation, read on the input) names a hand edit the case's
    instruction may change: the element there and its whole subtree are left out of both
    sides. The pass rationale names how many hand edits were kept, and the excluded paths; the
    fail rationale names an index or the counts, never the slide's content. Never raises.
    """
    try:
        before_html = hand_edits_input(payload)
        out = output if isinstance(output, Mapping) else {}
        after_html = out.get("html") if isinstance(out.get("html"), str) else ""
        paths = [hand_change] if isinstance(hand_change, str) else list(hand_change or ())
        excluded: list[str] = []
        if paths:
            before, after = parse_slide_body(before_html), parse_slide_body(after_html)
            excluded = _excluded(before, after, paths)
            if excluded:
                before_html, after_html = before.decode_contents(), after.decode_contents()
        kept, got = hand_edit_signature(before_html), hand_edit_signature(after_html)
    except Exception as e:  # noqa: BLE001 - a scorer never raises; it fails the row
        return False, f"hand_edits_kept: the slides could not be compared ({type(e).__name__})"
    outside = f" outside hand_change ({', '.join(excluded)})" if excluded else ""
    if kept == got:
        if not kept:
            return True, f"hand_edits_kept: the input has no hand edit{outside}, nor the output"
        return True, f"hand_edits_kept: all {len(kept)} hand edits{outside} are kept"
    first = _first_differing(kept, got)
    if len(kept) != len(got):
        return False, (
            f"hand_edits_kept: the input has {len(kept)} hand edits{outside} and the output "
            f"{len(got)}; the first difference is at hand edit {first}")
    return False, (
        f"hand_edits_kept: hand edit {first} of {len(kept)}{outside} (in document order) "
        "changed")


def hand_edit_attribution_score(payload, output, *, expect) -> tuple[bool, str]:
    """Pass iff the build reviewer starts exactly its hand-edit findings with the prefix.

    ``output`` is the reviewer's ``SlideReviewOutput`` dict. ``hand`` is
    ``expect["hand_edit_criteria"]``, ``plain`` is ``expect["plain_criteria"]`` (missing: none),
    and a finding is prefixed when its message starts with ``HAND_EDIT_PREFIX`` exactly. Pass
    iff (1) every ``hand`` criterion has a prefixed finding, (2) every ``plain`` criterion an
    unprefixed one, (3) no prefixed finding has a criterion outside ``hand``, and (4) no
    unprefixed finding has a criterion in ``hand`` and not in ``plain``. A finding of any other
    criterion, unprefixed, is ``expected_category``'s business. The fail rationale names the
    first rule broken and its criterion. ``payload`` is not read (the scorers share one call
    shape). Never raises.
    """
    if not isinstance(output, Mapping):
        return False, f"hand_edit_attribution: the output is not a review ({type(output).__name__})"
    findings = output.get("findings")
    if not isinstance(findings, list):
        return False, (
            f"hand_edit_attribution: the review's findings are not a list "
            f"({type(findings).__name__})")
    want = expect if isinstance(expect, Mapping) else {}
    hand = list(want.get("hand_edit_criteria") or ())
    plain = list(want.get("plain_criteria") or ())
    prefixed: list[str] = []
    unprefixed: list[str] = []
    for index, finding in enumerate(findings, start=1):
        if not isinstance(finding, Mapping):
            return False, f"hand_edit_attribution: finding {index} is not a finding"
        bucket = prefixed if is_hand_edit_message(finding.get("message")) else unprefixed
        bucket.append(finding.get("criterion"))
    prefix = repr(HAND_EDIT_PREFIX)
    for criterion in hand:
        if criterion not in prefixed:
            return False, (
                f"hand_edit_attribution: rule 1: no {criterion} finding starts with {prefix}, "
                f"though a hand edit causes {criterion} here")
    for criterion in plain:
        if criterion not in unprefixed:
            return False, (
                f"hand_edit_attribution: rule 2: no {criterion} finding goes without the prefix "
                f"{prefix}, though the AI's own HTML causes {criterion} here")
    for criterion in prefixed:
        if criterion not in hand:
            return False, (
                f"hand_edit_attribution: rule 3: a {criterion} finding starts with {prefix}, "
                f"but no hand edit causes {criterion} here")
    for criterion in unprefixed:
        if criterion in hand and criterion not in plain:
            return False, (
                f"hand_edit_attribution: rule 4: a {criterion} finding lacks the prefix "
                f"{prefix}, but only a hand edit causes {criterion} here")
    return True, (
        f"hand_edit_attribution: every finding is attributed as expected (hand edit: "
        f"{', '.join(hand) or 'none'}; the AI's: {', '.join(plain) or 'none'})")
