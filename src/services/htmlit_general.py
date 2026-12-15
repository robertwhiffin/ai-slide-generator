"""General html-it story: slide kinds, a validator and a writer prompt.

This is the neutral, non-Databricks path. It holds no product names, verticals
or layers. The preset writer prompt in ``htmlit_deck`` is not touched.
"""
import copy
import json
from typing import List, Optional

MAX_TOPICS = 40

# kind id -> required fields (besides "kind").
KINDS = {
    "title": ("title",),
    "section": ("title",),
    "points": ("title", "points"),
    "compare": ("title", "left", "right"),
    "figures": ("title", "figures"),
    "close": ("title", "points"),
    "end": (),
}

NEUTRAL_TITLE = {"title": "Your title here", "subtitle": "A short line about this deck"}
NEUTRAL_END = {"title": "Thank you", "subtitle": "Questions and next steps"}

GENERAL_RULES = """\
You write ONE story file as JSON for a presenter. A separate builder turns it
into the deck. You write only the story: never HTML, never styles.

Write one topic per slide you need. Choose the number of topics that fits the content.
Each topic is one slide kind: title, section, points, compare, figures, close or end.
- title: "title", "subtitle".
- section: "title".
- points: "title", "points" (a list of short strings).
- compare: "title", "left" and "right", each with "label" and "points".
- figures: "title", "figures" (a list of {"label", "value"}).
- close: "title", "points".
- end: no fields beyond "kind".
Return {"topics": [...]}, at most 40 topics, each with a "kind".
Use only names and figures from the REQUEST and DATA. Never invent one.
Short plain sentences, no dashes, no hype words. Never name a person's pay.

Return ONLY the JSON object. No prose, no code fences.
"""


PART_MAX_CONTENT = 13
CONTENT_KINDS = ("points", "compare", "figures", "close")
_WARN_FROM = 10  # a deck of this many topics (up to its end topic) or fewer gets no structure advice

NO_RUNBOOK_PAGE = (
    '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>No talk track page</title>'
    "<style>body{font-family:system-ui,sans-serif;max-width:36rem;margin:15vh auto;padding:0 1.5rem;"
    "color:#1B3139;background:#F9F7F4}</style></head><body><p>"
    "This deck has no talk track page. Its script is in the presenter view and the speaker notes."
    "</p></body></html>"
)


def _str(max_len=None, min_len=None) -> dict:
    s = {"type": "string"}
    if max_len is not None:
        s["maxLength"] = max_len
    if min_len is not None:
        s["minLength"] = min_len
    return s


def _kind_rule(kind, required, **properties) -> dict:
    then = {"required": list(required)}
    if properties:
        then["properties"] = properties
    return {"if": {"properties": {"kind": {"const": kind}}, "required": ["kind"]}, "then": then}


def _list(item, lo, hi) -> dict:
    return {"type": "array", "minItems": lo, "maxItems": hi, "items": item}


def _side() -> dict:
    return {"type": "object", "required": ["label", "points"], "properties": {
        "label": _str(40, 1), "title": _str(60), "detail": _str(400),
        "points": _list(_str(90, 1), 1, 4)}}


_POINT_ITEM = {"oneOf": [_str(120, 1), {
    "type": "object", "required": ["text"], "properties": {
        "text": _str(120, 1), "sub": _str(60), "goto": _str(), "detail": _str(400)}}]}

_FIGURE = {"type": "object", "required": ["label", "value"], "properties": {
    "label": _str(40, 1), "value": _str(16, 1), "note": _str(60), "detail": _str(400)}}

_LINK = {"type": "object", "required": ["label", "url"], "properties": {"label": _str(60, 1), "url": _str(None, 1)}}

_OBJECT = {"type": "object"}

GENERAL_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "required": ["topics"],
    "properties": {
        "mode": {"const": "general"},
        "title": _str(90),
        "topics": _list({
            "type": "object",
            "required": ["kind"],
            "properties": {
                "kind": {"enum": list(KINDS)},
                "id": _str(),
                "eyebrow": _str(40),
                "title": _str(90),
                "accent": _str(60),
                "subtitle": _str(140),
                "say": _str(),
                "cue": _str(),
                "notes": _str(),
                "change": _str(60),
                "links": _list(_LINK, 0, 3),
            },
            "allOf": [
                _kind_rule("title", ["title"]),
                _kind_rule("section", ["title"]),
                _kind_rule("points", ["title", "points"], points=_list(_POINT_ITEM, 1, 6)),
                _kind_rule("compare", ["title", "left", "right"], left=_side(), right=_side()),
                _kind_rule("figures", ["title", "figures"], figures=_list(_FIGURE, 1, 4)),
                _kind_rule("close", ["title", "points"], points=_list(_str(60, 1), 1, 3)),
            ],
        }, 1, MAX_TOPICS),
        "deck": {
            "type": "object",
            "properties": {
                "builds": {"type": "object", "properties": {
                    "level": {"type": "string"}, "topics": {"type": "array", "items": {"type": "string"}}}},
                "whole_say": {"type": "object", "additionalProperties": {"type": "string"}},
                "lines": _OBJECT, "text": _OBJECT, "layout": _OBJECT, "look": _OBJECT,
                "added": _OBJECT, "deleted": _OBJECT,
                "builds_level": {"type": "string"},
            },
        },
    },
}


def is_general(story) -> bool:
    """True for a general story: "mode" is "general", or "topics" is a list and there is no preset "story" object.
    Agrees with the kit's ``is_general`` (ruling 9)."""
    if not isinstance(story, dict):
        return False
    return story.get("mode") == "general" or (isinstance(story.get("topics"), list) and "story" not in story)


def _is_strings(v) -> bool:
    return isinstance(v, list) and bool(v) and all(isinstance(s, str) for s in v)


def _is_point_item(p) -> bool:
    return isinstance(p, str) or (isinstance(p, dict) and isinstance(p.get("text"), str) and bool(p["text"]))


def _check_topic(i: int, topic) -> List[str]:
    where = f"topics[{i}]"
    if not isinstance(topic, dict):
        return [f"{where} must be an object"]
    kind = topic.get("kind")
    if kind not in KINDS:
        return [f"{where} has unknown kind {kind!r}; use one of {', '.join(KINDS)}"]
    errors = []
    for field in KINDS[kind]:
        if field not in topic or topic[field] in (None, "", [], {}):
            errors.append(f"{where} ({kind}) is missing required field {field!r}")
    if errors:
        return errors
    if kind == "points" and not (isinstance(topic["points"], list) and topic["points"]
                                 and all(_is_point_item(p) for p in topic["points"])):
        errors.append(f"{where} (points) field 'points' must be a non-empty list of strings or items with a 'text'")
    if kind == "close" and not _is_strings(topic["points"]):
        errors.append(f"{where} (close) field 'points' must be a non-empty list of strings")
    if kind == "compare":
        for side in ("left", "right"):
            s = topic[side]
            if not isinstance(s, dict) or not s.get("label") or not _is_strings(s.get("points")):
                errors.append(f"{where} (compare) {side!r} needs a 'label' and a non-empty list of string 'points'")
    if kind == "figures":
        figs = topic["figures"]
        if not isinstance(figs, list) or not all(
                isinstance(f, dict) and f.get("label") and f.get("value") not in (None, "") for f in figs):
            errors.append(f"{where} (figures) every figure needs a 'label' and a 'value'")
    return errors


def _is_appendix_divider(t) -> bool:
    eyebrow = t.get("eyebrow")
    return t.get("kind") == "section" and isinstance(eyebrow, str) and eyebrow.strip().casefold() == "appendix"


def _kit_ids(topics):
    from src.services import htmlit_deck
    return htmlit_deck.kit()["deck"].general_topic_ids(topics)


def _structure_errors(topics) -> List[str]:
    """Title first, one end, the appendix part, unique ids (ruling 5, ruling 1). Reads only well-formed topics."""
    errors: List[str] = []
    ok = [(i, t) for i, t in enumerate(topics) if isinstance(t, dict) and t.get("kind") in KINDS]
    for i, t in ok:
        if t["kind"] == "title" and i > 0:
            errors.append(f"topics[{i}] (title) must be the first topic; a deck has one title slide, at the start")
    ends = [i for i, t in ok if t["kind"] == "end"]
    for i in ends[1:]:
        errors.append(f"topics[{i}] (end) is a second end slide; a deck has one, after the last part")
    if ends:
        first_end = ends[0]
        after = [(i, t) for i, t in ok if i > first_end]
        if first_end + 1 < len(topics):
            nxt = topics[first_end + 1]
            if not (isinstance(nxt, dict) and _is_appendix_divider(nxt)):
                errors.append(f"topics[{first_end + 1}] comes after the end slide, so it must open an appendix: "
                              "a section slide with the eyebrow 'Appendix'")
            else:
                for i, t in after:
                    if i > first_end + 1 and t["kind"] in ("title", "section"):
                        errors.append(f"topics[{i}] ({t['kind']}) is inside the appendix; "
                                      "after its divider the appendix holds only content slides")
    seen = {}
    for i, t in ok:
        tid = t.get("id")
        if isinstance(tid, str) and tid:
            if tid in seen:
                errors.append(f"topics[{i}] ({t['kind']}) repeats the id {tid!r} used by topics[{seen[tid]}]; "
                              "give each topic its own id")
            else:
                seen[tid] = i
    return errors


def _goto_targets(topics) -> set:
    """Every id a ``goto`` may name: the ids of the normalized story (R-agenda), including a title or end topic the
    normalizer adds, and a replaced own id that appeared once (the normalizer rewrites that ``goto``)."""
    normalized = normalize_general({"topics": topics})["topics"]
    ids = {t["id"] for t in normalized if isinstance(t, dict)}
    own = [t.get("id") for t in topics if isinstance(t, dict) and isinstance(t.get("id"), str)]
    ids |= {o for o in own if own.count(o) == 1}
    return ids


def _reference_errors(topics) -> List[str]:
    errors: List[str] = []
    targets = None
    for i, t in enumerate(topics):
        if not isinstance(t, dict) or t.get("kind") not in KINDS:
            continue
        kind = t["kind"]
        where = f"topics[{i}] ({kind})"
        if "accent" in t:
            accent, title = t["accent"], t.get("title")
            if kind not in ("title",) + CONTENT_KINDS:
                errors.append(f"{where} cannot have an 'accent'; only the title slide and content slides take one")
            elif not (isinstance(accent, str) and isinstance(title, str) and accent.strip()
                      and title.strip().endswith(accent.strip())):
                errors.append(f"{where} 'accent' must be the last words of its 'title', written the same way")
        if kind == "points" and isinstance(t.get("points"), list):
            for j, p in enumerate(t["points"]):
                if not isinstance(p, dict):
                    continue
                if "goto" in p and "detail" in p:
                    errors.append(f"{where} item {j + 1} has both 'goto' and 'detail'; an item does one or the other")
                if "goto" in p:
                    if targets is None:
                        targets = _goto_targets(topics)
                    if not (isinstance(p["goto"], str) and p["goto"] in targets):
                        errors.append(f"{where} item {j + 1} has a 'goto' that names no topic id: {p['goto']!r}")
    return errors


def check_general_story(story) -> List[str]:
    """Plain error strings; empty when the story is valid."""
    topics = story.get("topics") if isinstance(story, dict) else None
    if not isinstance(topics, list):
        return ["story needs a 'topics' list"]
    if not topics:
        return ["'topics' must not be empty"]
    first = topics[0]
    total = (len(topics) + (0 if isinstance(first, dict) and first.get("kind") == "title" else 1)
             + (0 if any(isinstance(t, dict) and t.get("kind") == "end" for t in topics) else 1))
    if total > MAX_TOPICS:
        return [f"'topics' has {len(topics)} entries, {total} once the title and end slides are added; "
                f"the most allowed is {MAX_TOPICS}"]
    errors: List[str] = []
    for i, topic in enumerate(topics):
        errors += _check_topic(i, topic)
    return errors + _structure_errors(topics) + _reference_errors(topics)


def _end_position(topics) -> int:
    """Index to insert a missing ``end`` topic: right before a trailing appendix, else the end of the list."""
    for i in range(len(topics) - 1, -1, -1):
        t = topics[i]
        if isinstance(t, dict) and _is_appendix_divider(t):
            if not any(isinstance(u, dict) and u.get("kind") == "section" for u in topics[i + 1:]):
                return i
            break
    return len(topics)


def normalize_general(story) -> dict:
    """A copy of *story* with ``mode``, a title, a first title topic, one end topic and an id on every topic
    (rulings 4 and 5). Never changes its argument; a second call changes nothing."""
    out = copy.deepcopy(story)
    out["mode"] = "general"
    topics = out.get("topics")
    if not isinstance(topics, list):
        return out
    story_title = out.get("title")
    if not (isinstance(story_title, str) and story_title.strip()):
        story_title = next((t["title"] for t in topics if isinstance(t, dict) and t.get("kind") == "title"
                            and isinstance(t.get("title"), str) and t["title"].strip()), NEUTRAL_TITLE["title"])
    out["title"] = story_title
    if not (topics and isinstance(topics[0], dict) and topics[0].get("kind") == "title"):
        topics.insert(0, {"kind": "title", "title": story_title})
    if not any(isinstance(t, dict) and t.get("kind") == "end" for t in topics):
        topics.insert(_end_position(topics), {"kind": "end"})
    old_own = [t.get("id") for t in topics if isinstance(t, dict) and isinstance(t.get("id"), str)]
    dicts = [t for t in topics if isinstance(t, dict)]
    renamed = {}
    for t, new in zip(dicts, _kit_ids(dicts)):
        old = t.get("id")
        if isinstance(old, str) and old != new and old_own.count(old) == 1:
            renamed[old] = new
        t["id"] = new
    if renamed:
        for t in dicts:
            if t.get("kind") == "points" and isinstance(t.get("points"), list):
                for p in t["points"]:
                    if isinstance(p, dict) and isinstance(p.get("goto"), str) and p["goto"] in renamed:
                        p["goto"] = renamed[p["goto"]]
        deck = out.get("deck")
        if isinstance(deck, dict):
            builds = deck.get("builds")
            if isinstance(builds, dict) and isinstance(builds.get("topics"), list):
                builds["topics"] = [renamed.get(x, x) if isinstance(x, str) else x for x in builds["topics"]]
            if isinstance(deck.get("whole_say"), dict):
                deck["whole_say"] = {renamed.get(k, k): v for k, v in deck["whole_say"].items()}
    return out


def general_warnings(story) -> List[str]:
    """Advice on a long deck's parts, as plain sentences. Never errors. Counts the topics up to and including the
    first end topic (the appendix part is left out) and says nothing for a deck of 10 or fewer."""
    topics = story.get("topics") if isinstance(story, dict) else None
    if not isinstance(topics, list):
        return []
    kinds = [t.get("kind") if isinstance(t, dict) else None for t in topics]
    if "end" in kinds:
        kinds = kinds[:kinds.index("end") + 1]
    if len(kinds) <= _WARN_FROM:
        return []
    out: List[str] = []
    sections = kinds.count("section")
    if sections < 2:
        have = "no section divider" if sections == 0 else "only one section divider"
        out.append(f"This deck has {len(kinds)} slides and {have}. "
                   "Group the slides into at least two parts, each opened by a section slide.")
    longest = run = 0
    for k in kinds:
        run = run + 1 if k in CONTENT_KINDS else 0
        longest = max(longest, run)
    if longest > PART_MAX_CONTENT:
        out.append(f"This deck has {longest} content slides in a row with no section slide between them. "
                   f"Split them with a section slide so no part runs past {PART_MAX_CONTENT} slides.")
    content = [k for k in kinds if k in CONTENT_KINDS]
    if content and content[-1] != "close":
        out.append("The last content slide before the end slide is not a close slide. "
                   "Finish with a close slide that states the conclusion or the next step.")
    return out


def build_general_prompt(payload: dict, errors: Optional[List[str]] = None) -> str:
    """Writer prompt for a general deck, from the payload ``story_writer.story_payload`` builds."""
    parts = [GENERAL_RULES]
    current = payload.get("current_story")
    if current is not None:
        parts += ["Revise the story below to do what the REQUEST asks. Keep everything the request does not touch"
                  " exactly as it is. Return ONLY the full revised JSON object.",
                  "CURRENT STORY:\n" + json.dumps(current, indent=1)]
        if payload.get("changes"):
            parts.append("CHANGES:\n" + json.dumps(payload["changes"], indent=1))
    elif payload.get("outline"):
        parts.append("OUTLINE (the architect's plan; follow its order and points):\n"
                     + json.dumps(payload["outline"], indent=1))
    parts += [
        "REQUEST:\n" + (payload.get("request") or ""),
        "WHAT THE ARCHITECT TOLD THE USER:\n" + (payload.get("architect_message") or ""),
        "DATA:\n" + json.dumps(payload.get("data") or {}, indent=1),
    ]
    if errors:
        parts.append("Your last answer did not build. Fix every one of these and return the whole story again:\n"
                     + "\n".join(f"- {e}" for e in errors))
    return "\n\n".join(parts)
