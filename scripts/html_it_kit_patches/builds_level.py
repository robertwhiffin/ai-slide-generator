"""Tellr's local patch to the vendored html-it 0.5.3 deck builder: builds Medium, On and Off, set in the story.

Why: html-it's builder gives builds to seven of a POV deck's nine topics, and the story has no field that says which
topics should build. A reviewer's rule ("do fewer of them and only where super impactful") needs one: the story's
``deck.builds`` is ``{"level": "medium" | "on" | "off", "topics": [<topic id>, ...]}``.

This patch adds, after html-it's ``build``, a module-level ``builds_choice(value, ids, built)`` (the one set of code
rules: drop an unknown, never-build or no-build id, keep the first two, fall back to ``big-picture`` and ``story``),
and wraps ``build``. html-it's own deck is the On deck. The wrapper then:

* **On:** returns it with ``data-builds-level="on"`` on ``<body>``.
* **Off:** lands every topic whole: its ``data-b`` attributes go, and its ``data-settled-say`` becomes its
  ``data-whole-say`` when it has one. Nothing else changes, so every child-index path id stays put.
* **Medium (the default):** lands every topic not in ``topics`` whole, and merges each listed topic with more than two
  builds into exactly two (the split is the first ``outcome`` step's build for ``big-picture``, ``story`` and
  ``live-demo``, else build 2; the first said step of each merged build carries the folded steps' ``data-say``,
  ``data-caption`` and ``data-cue``, joined by a space).

The general deck's rules live here too: ``GENERAL_BUILDS_NEVER_KINDS``, ``general_builds_choice(value, ids, built,
kinds, *, diagrams)`` and ``general_levels(story, on, diagrams)``. At Medium every topic that passes the diagram test
(``topic_kinds.py``'s ``general_diagram_ids``) and has builds keeps every build, with no topic cap and no step merge;
every other topic shows whole, and ``deck.builds.topics`` no longer chooses. The preset rules above are unchanged.

Delete this patch, and its call in scripts/sync_html_it_kit.sh, once a synced html-it release carries ``deck.builds``
itself (want N52 in html-it).

Usage: python3 -I builds_level.py <kit dir>   (idempotent; exits 1 when html-it's passage changed)
"""
import pathlib
import re
import sys

TARGET = "build_demo_deck.py"
MARKER = "# tellr:builds_level"

_ANCHOR = "    return head + topics + tail\n\n\n"
_NEXT = "def main():\n"
OLD = _ANCHOR + _NEXT

_BLOCK = MARKER + '''
# Tellr's local patch (scripts/html_it_kit_patches/builds_level.py): builds Medium, On and Off, by the story's
# deck.builds = {"level": "medium" | "on" | "off", "topics": [...]}. html-it's own deck is the On deck.
BUILDS_LEVELS = ("medium", "on", "off")
BUILDS_NEVER = ("title", "intro", "phases", "close", "end")
BUILDS_FALLBACK = ("big-picture", "story")
BUILDS_MAX_TOPICS = 2
BUILDS_MAX_STEPS = 2
BUILDS_TURN_TOPICS = ("big-picture", "story", "live-demo")


def builds_choice(value, ids, built):
    """(level, topics, notes) for a story's deck.builds *value*, the deck's topic *ids* and the set *built* of ids
    that have builds in the On deck. Never raises. Notes (Medium only): ("level",), ("unknown", entry),
    ("never", id), ("no-builds", id), ("cap", kept, count), ("fallback", topics)."""
    good = isinstance(value, dict) and isinstance(value.get("level"), str) and value["level"] in BUILDS_LEVELS
    level = value["level"] if good else "medium"
    notes = []
    if value is not None and not good:
        notes.append(("level",))
    listed = value.get("topics") if isinstance(value, dict) else None
    listed = listed if isinstance(listed, list) else []
    valid = []
    for entry in listed:
        if not isinstance(entry, str) or entry not in ids:
            notes.append(("unknown", entry))
        elif entry in BUILDS_NEVER:
            notes.append(("never", entry))
        elif entry not in built:
            notes.append(("no-builds", entry))
        elif entry not in valid:
            valid.append(entry)
    topics = valid[:BUILDS_MAX_TOPICS]
    if len(valid) > BUILDS_MAX_TOPICS:
        notes.append(("cap", list(topics), len(valid)))
    if not topics:
        topics = [t for t in BUILDS_FALLBACK if t in built]
        if listed:
            notes.append(("fallback", list(topics)))
    return level, topics, (notes if level == "medium" else [])


# A general deck's Medium (decision 10): every topic that passes the diagram test and has builds in the On deck builds
# with every declared step; no topic cap and no step merge. Title, section, end and map topics never build.
GENERAL_BUILDS_NEVER_KINDS = ("title", "section", "end", "map")


def general_builds_choice(value, ids, built, kinds, *, diagrams):
    """builds_choice for a general deck: (level, topics, notes) for deck.builds *value*, the deck's topic *ids*, the
    set *built* of ids with builds in the On deck, *kinds* ({id: kind}) and the *diagrams* ids (the topics that pass
    the diagram test). Never raises. topics is every id in *ids* order that is in *diagrams* and *built* and is not a
    GENERAL_BUILDS_NEVER_KINDS kind, with no cap; deck.builds.topics never chooses. Notes (Medium only): ("level",)
    and ("unknown", entry) for an entry that is not a topic id."""
    good = isinstance(value, dict) and isinstance(value.get("level"), str) and value["level"] in BUILDS_LEVELS
    level = value["level"] if good else "medium"
    notes = []
    if value is not None and not good:
        notes.append(("level",))
    kinds = kinds if isinstance(kinds, dict) else {}
    diagrams = set(diagrams or ())
    listed = value.get("topics") if isinstance(value, dict) else None
    listed = listed if isinstance(listed, list) else []
    for entry in listed:
        if not isinstance(entry, str) or entry not in ids:
            notes.append(("unknown", entry))
    topics = [t for t in dict.fromkeys(ids)
              if t in diagrams and t in built and kinds.get(t) not in GENERAL_BUILDS_NEVER_KINDS]
    return level, topics, (notes if level == "medium" else [])


_BUILDS_SECTION = re.compile(r"<section\\b([^>]*)>(.*?)</section>", re.S)
_BUILDS_STEP_TAG = re.compile(r"<[a-zA-Z][^>]*>")
_BUILDS_B = re.compile(r'\\sdata-b="(\\d+)"')
_BUILDS_SAID = ("data-say", "data-caption", "data-cue")


def _builds_attr(tag, name):
    m = re.search(r'\\s' + re.escape(name) + r'="([^"]*)"', tag)
    return m.group(1) if m else None


def _builds_set(tag, name, value):
    return re.sub(r'(\\s' + re.escape(name) + r'=)"[^"]*"', lambda m: m.group(1) + '"' + value + '"', tag, count=1)


def _builds_drop(tag, name):
    return re.sub(r'\\s' + re.escape(name) + r'="[^"]*"', "", tag, count=1)


def _builds_whole(section):
    """The section with every data-b removed and its settled script set to its whole-slide script, when it has one."""
    opening = section[:section.index(">") + 1]
    whole = _builds_attr(opening, "data-whole-say")
    if whole is not None and _builds_attr(opening, "data-settled-say") is not None:
        section = _builds_set(opening, "data-settled-say", whole) + section[len(opening):]
    return _BUILDS_B.sub("", section)


def _builds_merged(sid, section):
    """The section with its builds merged to exactly two, when it has more than BUILDS_MAX_STEPS."""
    tags = [(m, _BUILDS_B.search(m.group(0))) for m in _BUILDS_STEP_TAG.finditer(section)]
    tags = [(m, int(b.group(1))) for m, b in tags if b]
    count = max((b for _, b in tags), default=-1) + 1
    if count <= BUILDS_MAX_STEPS:
        return section
    split = count - 1
    if sid not in BUILDS_TURN_TOPICS:
        split = 1
    else:
        for m, b in tags:
            if "outcome" in (_builds_attr(m.group(0), "class") or "").split():
                if 1 <= b <= count - 1:
                    split = b
                break
    new_b = [0 if b < split else 1 for _, b in tags]
    out, last = [], 0
    for i, (m, b) in enumerate(tags):
        tag = _builds_set(m.group(0), "data-b", str(new_b[i]))
        group = [j for j in range(len(tags)) if new_b[j] == new_b[i]]
        if len({tags[j][1] for j in group}) > 1:
            ordered = sorted(group, key=lambda j: (tags[j][1], j))
            for name in _BUILDS_SAID:
                carriers = [j for j in group if _builds_attr(tags[j][0].group(0), name) is not None]
                if i in carriers:
                    if i == carriers[0]:
                        values = dict.fromkeys(_builds_attr(tags[j][0].group(0), name) for j in ordered
                                               if _builds_attr(tags[j][0].group(0), name) is not None)
                        tag = _builds_set(tag, name, " ".join(values))
                    else:
                        tag = _builds_drop(tag, name)
        out.append(section[last:m.start()] + tag)
        last = m.end()
    return "".join(out) + section[last:]


_html_it_build = build


def build(story, notes_name):
    on = _html_it_build(story, notes_name)
    sections = []
    for m in _BUILDS_SECTION.finditer(on):
        sid = re.search(r'\\sdata-slide-id="([^"]*)"', m.group(1))
        if sid:
            sections.append((m, sid.group(1)))
    ids = [sid for _, sid in sections]
    built = {sid for m, sid in sections if _BUILDS_B.search(m.group(2))}
    value = (story.get("deck") or {}).get("builds") if isinstance(story.get("deck"), dict) else None
    level, topics, _ = builds_choice(value, ids, built)
    out, last = [], 0
    for m, sid in sections:
        if sid in built and level != "on":
            section = m.group(0)
            new = _builds_merged(sid, section) if level == "medium" and sid in topics else _builds_whole(section)
            out.append(on[last:m.start()] + new)
            last = m.end()
    on = "".join(out) + on[last:]
    at = on.index("<body") + len("<body")
    return on[:at] + ' data-builds-level="' + level + '"' + on[at:]


def general_levels(story, on, diagrams):
    """A general story's On deck *on* at its deck.builds level, with general_builds_choice over the *diagrams* ids and
    the kinds of the general patch's general_kinds_and_agenda (called by name at run time). At Medium a chosen topic
    keeps every build; every other built topic is whole (_builds_whole). Then <body> names the level."""
    sections = []
    for m in _BUILDS_SECTION.finditer(on):
        sid = re.search(r'\\sdata-slide-id="([^"]*)"', m.group(1))
        if sid:
            sections.append((m, sid.group(1)))
    ids = [sid for _, sid in sections]
    built = {sid for m, sid in sections if _BUILDS_B.search(m.group(2))}
    kinds, _ = general_kinds_and_agenda(on)
    value = (story.get("deck") or {}).get("builds") if isinstance(story.get("deck"), dict) else None
    level, topics, _ = general_builds_choice(value, ids, built, kinds, diagrams=diagrams)
    out, last = [], 0
    for m, sid in sections:
        if sid in built and level != "on" and not (level == "medium" and sid in topics):
            out.append(on[last:m.start()] + _builds_whole(m.group(0)))
            last = m.end()
    on = "".join(out) + on[last:]
    at = on.index("<body") + len("<body")
    return on[:at] + ' data-builds-level="' + level + '"' + on[at:]


'''
NEW = _ANCHOR + _BLOCK + _NEXT


def patch(root: pathlib.Path) -> list[tuple[str, str]]:
    path = pathlib.Path(root) / TARGET
    text = path.read_text(encoding="utf-8")
    if NEW in text:
        return [(str(path), "already")]
    if MARKER not in text and (re.search(r"^def builds_choice\b", text, re.M) or "data-builds-level" in text):
        raise ValueError(f"builds_level: {path}: html-it's builder already has its own builds_choice or "
                         "data-builds-level, so html-it now sets the builds level itself. Delete this patch and "
                         "its entry in scripts/sync_html_it_kit.sh.")
    if MARKER in text or text.count(OLD) != 1:
        raise ValueError(f"builds_level: {path}: the end of html-it's build() changed, so this patch no longer "
                         "matches it. If the synced release sets the builds level itself, delete this patch; "
                         "if not, update builds_level.py.")
    path.write_text(text.replace(OLD, NEW), encoding="utf-8")
    return [(str(path), "patched")]


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    try:
        results = patch(pathlib.Path(sys.argv[1]))
    except (ValueError, OSError) as e:
        print(f"builds_level: {e}", file=sys.stderr)
        sys.exit(1)
    n = sum(r == "patched" for _, r in results)
    print(f"builds_level: {n} patched, {len(results) - n} already patched")
