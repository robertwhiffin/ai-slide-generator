"""The deck quality check: deterministic, no model call.

Two lists come out of a general story (decision 13, spec section 3):

* :func:`findings` are writer-fixable sentences. The story writer adds them to ``check.warnings`` so they spend the
  one retry. They never fail a turn and never block a save.
* :func:`advice` lines are listed in their own reply block. They never spend the retry, and they are never part of
  ``htmlit_deck.advice``, ``warnings`` or ``plain_warnings``.

The diagram test is the vendored kit's own (``general_is_diagram``), read through ``htmlit_deck.kit()``. The
sentences are fixed in :data:`FINDING_TEMPLATES`; nothing else writes a finding sentence.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, Iterator, List, Optional

from src.services import htmlit_deck, htmlit_general

logger = logging.getLogger(__name__)

FINDING_TEMPLATES: Dict[str, str] = {
    "no-diagram": "No slide shows how its ideas relate. Show the relation itself on at least one content topic.",
    "sequence-as-points": "Topic {id} lists steps in order as separate points. Show the order itself.",
    "unsourced-figure": (
        "Topic {id} gives the number {value}, which is not in the REQUEST or DATA. "
        "Use only stated numbers, or say it without a number."
    ),
}

# Decks of at least this many content topics are checked for a diagram and for the diagram share.
DECK_MIN_CONTENT = 5
DIAGRAM_SHARE_MIN = 0.6
NODE_VALUE_MAX = 20
NODE_SUB_MAX = 30
ROW_NODES_MAX = 5
STRING_MAX = 120

_SEQUENCE_ITEM = re.compile(
    r"^(?:\d{1,2}[.)]\s|step\s+\d+\b|first\b|second\b|then\b|next\b|finally\b|lastly\b|after that\b)", re.I)
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_COMMA_IN_NUMBER = re.compile(r"(?<=\d),(?=\d)")
# Keys whose strings are not on the slide as words. "say" (the read-aloud line) and "cue" (the presenter's action)
# show only in the presenter view.
_NOT_ON_SCREEN = frozenset({"id", "kind", "part", "key", "default", "accent", "goto", "url", "href", "link",
                            "links", "docs", "notes", "note", "emphasis", "step", "say", "cue"})


def _kit() -> Any:
    return htmlit_deck.kit()["deck"]


def _topics(story: Any) -> List[dict]:
    topics = story.get("topics") if isinstance(story, dict) else None
    return [t for t in topics if isinstance(t, dict)] if isinstance(topics, list) else []


def _ids(story: Any) -> List[str]:
    raw = story.get("topics") if isinstance(story, dict) else None
    raw = raw if isinstance(raw, list) else []
    return list(_kit().general_topic_ids(raw))


def _topic_pairs(story: Any) -> List[tuple]:
    """``(topic, id)`` for each dict topic, in order."""
    raw = story.get("topics") if isinstance(story, dict) else None
    raw = raw if isinstance(raw, list) else []
    return [(t, tid) for t, tid in zip(raw, _ids(story)) if isinstance(t, dict)]


def _content(story: Any) -> List[tuple]:
    kinds = _kit().GENERAL_CONTENT_KINDS
    return [(t, tid) for t, tid in _topic_pairs(story) if t.get("kind") in kinds]


def _hero(topic: dict) -> Optional[dict]:
    visual = topic.get("visual")
    return visual["hero"] if _kit().general_visual_ok(visual) else None


def _walk(part: dict) -> Iterator[dict]:
    """*part* and its descendants in preorder."""
    yield part
    for child in _kit()._general_children(part):
        yield from _walk(child)


def _parts(topic: dict) -> List[dict]:
    hero = _hero(topic)
    return list(_walk(hero)) if hero is not None else []


def stats(story: Any) -> Dict[str, Any]:
    """``content`` topics, ``diagrams`` among them, ``diagram_share``, and ``parts`` as ``{part: count}``."""
    content = _content(story)
    diagrams = sum(1 for t, _ in content if _kit().general_is_diagram(t))
    counts: Dict[str, int] = {}
    for t, _ in _topic_pairs(story):
        for p in _parts(t):
            counts[p.get("part")] = counts.get(p.get("part"), 0) + 1
    return {"content": len(content), "diagrams": diagrams,
            "diagram_share": (diagrams / len(content)) if content else 0.0, "parts": counts}


def codes(lines: List[str]) -> List[str]:
    """The finding codes the lines in *lines* are filled sentences of, in order. Any other line is skipped."""
    out = []
    for line in lines:
        for code, template in FINDING_TEMPLATES.items():
            pattern = "^" + re.escape(template).replace(re.escape("{id}"), ".+").replace(
                re.escape("{value}"), r".+?") + "$"
            if re.match(pattern, line, re.S):
                out.append(code)
                break
    return out


def _is_sequence(topic: dict) -> bool:
    if topic.get("kind") != "points" or topic.get("visual"):
        return False
    items = [p for p in topic.get("points") or [] if isinstance(p, str)]
    return sum(1 for p in items if _SEQUENCE_ITEM.match(p.strip())) >= 2


def _numbers(text: str) -> List[str]:
    return _NUMBER.findall(_COMMA_IN_NUMBER.sub("", text))


def _figure_values(topic: dict) -> List[str]:
    values = []
    if topic.get("kind") == "figures":
        values += [f.get("value") for f in topic.get("figures") or [] if isinstance(f, dict)]
    for p in _parts(topic):
        if p.get("part") == "node":
            values.append(p.get("value"))
        elif p.get("part") == "states":
            values += [o.get("value") for o in p.get("options") or [] if isinstance(o, dict)]
    return [v for v in values if isinstance(v, str)]


def _unsourced(story: Any, sources: str) -> List[str]:
    stated = set(_numbers(sources))
    out = []
    for topic, tid in _topic_pairs(story):
        missing = [n for v in _figure_values(topic) for n in _numbers(v) if n not in stated]
        if missing:
            out.append(FINDING_TEMPLATES["unsourced-figure"].format(id=tid, value=missing[0]))
    return out


def findings(story: Any, *, sources: Optional[str], visuals: bool = False) -> List[str]:
    """The writer-fixable quality sentences for a general *story*, in the wording of :data:`FINDING_TEMPLATES`.
    The unsourced-figure sentence is a finding only with *visuals* on and *sources* given. Never raises."""
    if not htmlit_general.is_general(story):
        return []
    try:
        out = []
        content = _content(story)
        if len(content) >= DECK_MIN_CONTENT and stats(story)["diagrams"] == 0:
            out.append(FINDING_TEMPLATES["no-diagram"])
        out += [FINDING_TEMPLATES["sequence-as-points"].format(id=tid)
                for t, tid in _topic_pairs(story) if _is_sequence(t)]
        if visuals and sources is not None:
            out += _unsourced(story, sources)
        return out
    except Exception:
        logger.warning("html-it quality findings failed; treating them as none", exc_info=True)
        return []


def _strings(value: Any, key: str = "") -> Iterator[str]:
    if key in _NOT_ON_SCREEN:
        return
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from _strings(v, k)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v, key)


def advice(story: Any, *, sources: Optional[str] = None, visuals: bool = False) -> List[str]:
    """The reply's own advice lines, one per rule. Never spends the retry. With *visuals* off and *sources* given, an
    unsourced figure is advice too. Never raises."""
    if not htmlit_general.is_general(story):
        return []
    try:
        out: List[str] = []
        pairs = _topic_pairs(story)
        info = stats(story)
        if info["content"] >= DECK_MIN_CONTENT and info["diagram_share"] < DIAGRAM_SHARE_MIN:
            out.append(f"Only {info['diagrams']} of {info['content']} content slides show how ideas relate. "
                       "Try showing the relation on more of them.")
        wide = [tid for t, tid in pairs if any(
            p.get("part") == "node" and len(p.get("value") or "") > NODE_VALUE_MAX for p in _parts(t))]
        if wide:
            out.append(f"Topic {wide[0]} has a box with more than {NODE_VALUE_MAX} characters. Shorten it.")
        wordy = [tid for t, tid in pairs if any(
            p.get("part") == "node" and len(p.get("sub") or "") > NODE_SUB_MAX for p in _parts(t))]
        if wordy:
            out.append(f"Topic {wordy[0]} has a box caption with more than {NODE_SUB_MAX} characters. Shorten it.")
        crowded = [tid for t, tid in pairs if any(
            p.get("part") == "row" and len(_kit()._general_children(p)) > ROW_NODES_MAX for p in _parts(t))]
        if crowded:
            out.append(f"Topic {crowded[0]} puts more than {ROW_NODES_MAX} items side by side. Use fewer.")
        unfocused = [tid for t, tid in pairs if _hero(t) is not None
                     and sum(1 for p in _parts(t) if p.get("emphasis") is True) != 1]
        if unfocused:
            out.append(f"Topic {unfocused[0]} should draw the eye to one part. Emphasise exactly one.")
        long_text = [tid for t, tid in pairs if any(len(s) > STRING_MAX for s in _strings(t))]
        if long_text:
            out.append(f"Topic {long_text[0]} has text over {STRING_MAX} characters on the slide. Shorten it.")
        runs = [b for (a, _), (b, _) in zip(pairs, pairs[1:])
                if a.get("kind") == "points" and not a.get("visual")
                and b.get("kind") == "points" and not b.get("visual")]
        if runs:
            out.append("Two lists of points sit one after the other. Show one of them as a picture.")
        if not visuals and sources is not None:
            out += _unsourced(story, sources)
        return out
    except Exception:
        logger.warning("html-it quality advice failed; treating it as none", exc_info=True)
        return []
