"""General html-it story: slide kinds, a validator and a writer prompt.

This is the neutral, non-Databricks path. It holds no product names, verticals
or layers. The preset writer prompt in ``htmlit_deck`` is not touched.
"""
import json
from typing import List, Optional

MAX_TOPICS = 40

# kind id -> required fields (besides "kind").
KINDS = {
    "title": ("title", "subtitle"),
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


def _is_strings(v) -> bool:
    return isinstance(v, list) and bool(v) and all(isinstance(s, str) for s in v)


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
    if "points" in KINDS[kind] and not _is_strings(topic["points"]):
        errors.append(f"{where} ({kind}) field 'points' must be a non-empty list of strings")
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


def check_general_story(story) -> List[str]:
    """Plain error strings; empty when the story is valid."""
    topics = story.get("topics") if isinstance(story, dict) else None
    if not isinstance(topics, list):
        return ["story needs a 'topics' list"]
    if not topics:
        return ["'topics' must not be empty"]
    if len(topics) > MAX_TOPICS:
        return [f"'topics' has {len(topics)} entries; the most allowed is {MAX_TOPICS}"]
    errors: List[str] = []
    for i, topic in enumerate(topics):
        errors += _check_topic(i, topic)
    return errors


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
