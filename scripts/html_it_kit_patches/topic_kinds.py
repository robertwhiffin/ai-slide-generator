"""Tellr's local patch to the vendored html-it deck builder: a general story builds one topic per entry, by its kind.

Why: html-it's ``build_demo_deck.py`` builds the fixed ten-topic demo or POV deck (the preset) and needs a vertical,
products, an audience and the positioning pack. Tellr also builds a general deck: ``{"mode": "general", "title",
"topics": [...], "deck": {...}}``, any number of topics, each one slide kind (``title``, ``section``, ``points``,
``compare``, ``figures``, ``close``, ``end``), with neutral copy and no Databricks content.

This patch appends one block before the file's ``if __name__ == "__main__":`` lines. The block defines
``is_general(story)``, ``PRESET_IDS``, ``general_topic_ids(topics)`` (a topic keeps its own valid, unique, non-preset
id, else it gets ``<kind>-<n>``), ``GENERAL_GLOSSARY`` (html-it's ``GLOSSARY`` without its Databricks and health
entries), ``GENERAL_LOGO_SLOT`` (the empty span Tellr's look swaps for its logo), ``GENERAL_CSS`` (one
``<style id="htmlit-general">`` block, every colour from the kit's own variables), ``general_headline(topic)`` and
``class GeneralDeck`` (one method per kind). It then rebinds ``build``: every preset story goes to the earlier
``build`` unchanged (``_preset_build``), so every preset deck stays byte for byte the same; a general story is built
by ``_general_build``, which runs the same passes html-it's ``build`` runs (``clean_story``, the tab title, the notes
asides, acronyms, the spoken lines, the whole-slide scripts and the rail) through their module names at call time.

This task renders ``title``, ``section`` and ``end``; a content kind raises ``ValueError`` naming it until its
renderer lands. html-it's command line (``main()``) still calls ``story_warnings``, which reads preset fields, so it
builds preset stories only; Tellr never calls ``main()``.

Delete this patch, and its entry in scripts/sync_html_it_kit.sh, once a synced html-it release builds a general story
itself.

Usage: python3 -I topic_kinds.py <kit dir>   (idempotent; exits 1 when html-it's passage changed)
"""
import pathlib
import re
import sys

TARGET = "build_demo_deck.py"
MARKER = "# tellr:topic_kinds"

OLD = '\n\nif __name__ == "__main__":\n    main()\n'

_BLOCK = MARKER + r'''
# Tellr's local patch (scripts/html_it_kit_patches/topic_kinds.py): a general story ("mode": "general", or a topics
# list and no preset story) builds one topic per entry, by its kind. Every preset story goes to the build above.
PRESET_IDS = ("title", "big-picture", "intro", "story", "live-demo", "one-decision", "platform", "phases", "close",
              "end")
GENERAL_KINDS = ("title", "section", "points", "compare", "figures", "close", "end")
GENERAL_GLOSSARY = {a: v for a, v in GLOSSARY.items() if a not in ("UC", "AI/BI", "SA", "POV", "RN")}
GENERAL_LOGO_SLOT = '<span class="tellr-logo-slot" hidden></span>'
# The neutral end copy (Tellr's htmlit_general.NEUTRAL_END, restated: the kit never imports Tellr).
GENERAL_END = {"title": "Thank you", "subtitle": "Questions and next steps"}
GENERAL_TITLE_SAY = "Welcome, everyone. Thank you for the time today."
GENERAL_END_SAY = "Thank you, everyone."
GENERAL_END_CAPTION = "Thank you."
GENERAL_BRAND_SHAPES = ('      <div class="brand-shapes" aria-hidden="true"><i class="tri"></i><i class="cir"></i>'
                        '<i class="sq"></i></div>')
_GENERAL_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
_GENERAL_KIND_ID = re.compile(r"[a-z][a-z0-9-]{0,29}")

# The general kinds' styles. Every colour is a kit variable, a color-mix() of them, transparent or currentColor, so a
# look's colours reach the brand topics too. The shell's brand-topic rules hard-code their colours; each is restated
# here for general sections, more specific and later. --on-ground is the light text on the Navy ground in both themes.
GENERAL_CSS = """
html:not([data-theme="dark"]) section[data-topic-kind]{--on-ground:var(--paper)}
html[data-theme="dark"] section[data-topic-kind]{--on-ground:var(--ink)}
section[data-topic-kind].slide.title-topic,section[data-topic-kind].slide.section-topic,section[data-topic-kind].slide.end-topic{color:var(--on-ground); --logo-mark:var(--accent); --logo-word:var(--on-ground)}
section[data-topic-kind].title-topic h1,section[data-topic-kind].section-topic h1{color:var(--on-ground)}
section[data-topic-kind].title-topic .eyebrow,section[data-topic-kind].section-topic .eyebrow{color:color-mix(in oklab, var(--accent) 45%, var(--on-ground))}
section[data-topic-kind].title-topic .byline{color:color-mix(in oklab, var(--on-ground) 78%, var(--navy))}
section[data-topic-kind].title-topic .byline b{color:var(--on-ground)}
section[data-topic-kind].title-topic .brand-shapes i{background:var(--accent)}
section[data-topic-kind].section-topic .brand-shapes i{background:color-mix(in oklab, var(--on-ground) 8%, transparent)}
section[data-topic-kind].title-topic .pnum,section[data-topic-kind].section-topic .pnum{color:color-mix(in oklab, var(--on-ground) 60%, var(--navy))}
section[data-topic-kind].end-topic .hd{margin:auto; padding-right:0; text-align:center}
section[data-topic-kind].end-topic h1{font-size:72px}
section[data-topic-kind].end-topic .sub{margin:16px 0 0; font-size:24px; line-height:1.4; color:color-mix(in oklab, var(--on-ground) 78%, var(--navy))}
section[data-topic-kind] .eyebrow:empty,section[data-topic-kind] .byline:has(> b:empty),section[data-topic-kind].end-topic .sub:empty{display:none}
"""


def is_general(story):
    """True for a general story: "mode" is "general", or "topics" is a list and there is no preset "story" object."""
    if not isinstance(story, dict):
        return False
    return story.get("mode") == "general" or (isinstance(story.get("topics"), list) and "story" not in story)


def general_topic_ids(topics):
    """Each topic's id, in order. A topic keeps its own id when it is a string of the general form, not a preset id
    and not kept by an earlier topic; any other topic gets <kind>-<n>, the smallest n >= 1 that no topic keeps and no
    earlier topic got. Deterministic; never changes *topics*."""
    own = []
    kept = set()
    for t in topics:
        tid = t.get("id") if isinstance(t, dict) else None
        if isinstance(tid, str) and _GENERAL_ID.fullmatch(tid) and tid not in PRESET_IDS and tid not in kept:
            kept.add(tid)
            own.append(tid)
        else:
            own.append(None)
    used = set(kept)
    out = []
    for t, tid in zip(topics, own):
        if tid is None:
            kind = t.get("kind") if isinstance(t, dict) else None
            kind = kind if isinstance(kind, str) and _GENERAL_KIND_ID.fullmatch(kind) else "topic"
            n = 1
            while f"{kind}-{n}" in used:
                n += 1
            tid = f"{kind}-{n}"
            used.add(tid)
        out.append(tid)
    return out


def _general_text(t, key):
    v = t.get(key) if isinstance(t, dict) else None
    return v.strip() if isinstance(v, str) else ""


def general_headline(t):
    """A topic's h1 markup: its accent (a suffix of its title) in span.g, else split_title's last words."""
    title = _general_text(t, "title")
    accent = _general_text(t, "accent")
    if accent and title.endswith(accent):
        return headline(title[:-len(accent)].strip(), accent)
    return headline(*split_title(title))


def _general_hd(eyebrow, h1):
    return (f'      <header class="hd">\n        <div class="eyebrow">{e(eyebrow)}</div>\n'
            f'        <h1>{h1}</h1>\n      </header>')


class GeneralDeck:
    """The sections of a general story, one per topic, by kind (one method per kind)."""

    def __init__(self, story):
        self.s = story
        self.d = story.get("deck") if isinstance(story.get("deck"), dict) else {}
        topics = story.get("topics")
        self.items = topics if isinstance(topics, list) else []
        self.ids = general_topic_ids(self.items)
        # A section's eyebrow: its own, else "Part N", N counted over the sections before the end topic.
        self.eyebrows = {}
        n, seen_end = 0, False
        for i, t in enumerate(self.items):
            kind = t.get("kind") if isinstance(t, dict) else None
            if kind == "end":
                seen_end = True
            if kind != "section":
                continue
            if not seen_end:
                n += 1
            self.eyebrows[i] = _general_text(t, "eyebrow") or f"Part {n}"

    def topics(self):
        out = []
        for i, t in enumerate(self.items):
            kind = t.get("kind") if isinstance(t, dict) else None
            if kind not in GENERAL_KINDS:
                raise ValueError(f"topic {i + 1}: {kind!r} is not a general topic kind")
            render = getattr(self, kind, None)
            if render is None:
                raise ValueError(f"topic {i + 1}: the general topic kind {kind!r} has no renderer yet")
            out.append(render(t, self.ids[i], i))
        return out

    def _topic(self, t, tid, i, kind, label, caption, say, inner, cls):
        """topic() for a general section: its own say and cue win, the first section is the active one, and the
        opening tag names the kind right after its id."""
        first = i == 0
        section = topic(tid, label, caption, _general_text(t, "say") or say, inner,
                        cls=cls + (" active" if first else ""), settled_cue=_general_text(t, "cue") or None,
                        active=first)
        mark = f'data-slide-id="{tid}"'
        return section.replace(mark, mark + f' data-topic-kind="{kind}"', 1)

    def title(self, t, tid, i):
        text = _general_text(t, "title")
        subtitle = _general_text(t, "subtitle")
        inner = (_general_hd(_general_text(t, "eyebrow"), general_headline(t)) + "\n"
                 + f'      <div class="byline"><b>{e(subtitle)}</b></div>\n'
                 + f"      {GENERAL_LOGO_SLOT}\n{GENERAL_BRAND_SHAPES}\n{CAPTIONBAR}\n      "
                 + notes(tid, "Open the session", _general_text(t, "notes")))
        return self._topic(t, tid, i, "title", "Title", text, GENERAL_TITLE_SAY, inner, "slide title-topic")

    def section(self, t, tid, i):
        text = _general_text(t, "title")
        inner = (f'      <header class="hd">\n        <div class="eyebrow">{e(self.eyebrows.get(i, ""))}</div>\n'
                 f"        <h1>{e(text)}</h1>\n      </header>\n"
                 + f"{GENERAL_BRAND_SHAPES}\n{CAPTIONBAR}\n      "
                 + notes(tid, "Mark the turn", _general_text(t, "notes")))
        return self._topic(t, tid, i, "section", text, text, text, inner, "slide section-topic")

    def end(self, t, tid, i):
        text = _general_text(t, "title") or GENERAL_END["title"]
        subtitle = _general_text(t, "subtitle") or GENERAL_END["subtitle"]
        inner = (f'      <header class="hd">\n        <h1>{e(text)}</h1>\n'
                 f'        <p class="sub">{e(subtitle)}</p>\n      </header>\n'
                 + f"      {GENERAL_LOGO_SLOT}\n{CAPTIONBAR}\n      "
                 + notes(tid, "Thank the room", _general_text(t, "notes")))
        return self._topic(t, tid, i, "end", "End", GENERAL_END_CAPTION, GENERAL_END_SAY, inner, "slide end-topic")


def _general_build(story, notes_name):
    """A general story's deck: the passes of html-it's build, over GeneralDeck's sections, with GENERAL_GLOSSARY."""
    story = clean_story(story)
    deck = story.get("deck") if isinstance(story.get("deck"), dict) else {}
    head, tail = shell()
    own = deck.get("glossary")
    glossary = {**GENERAL_GLOSSARY, **(own if isinstance(own, dict) else {})}
    # The tab title is the story title alone, with its own first use; the shell's own text counts as earlier use.
    name = story.get("title") if isinstance(story.get("title"), str) else ""
    title, _ = expand_acronyms(f"<title>{e(name.strip())}</title>", glossary)
    a, z = head.index("<title>"), head.index("</title>") + len("</title>")
    _, seen = expand_acronyms(head[z:], {})
    head = head[:a] + title + head[z:]
    head = head.replace('data-notes-url="DEMO_DECK_presenter.html"', f'data-notes-url="{e(notes_name)}"', 1)
    style = deck.get("style") if isinstance(deck.get("style"), dict) else {}
    if style.get("shimmer") is False:
        head = head.replace('<html lang="en" data-theme="warm">', '<html lang="en" data-theme="warm" class="no-shimmer">', 1)
    topics = "\n\n    ".join(GeneralDeck(story).topics())
    whole = deck.get("whole_say")
    topics = add_whole_say(topics, whole if isinstance(whole, dict) else None)
    asides = NOTES_ASIDE.findall(topics)
    topics = NOTES_ASIDE.sub("\x00NOTES\x00", topics)
    topics, _ = expand_acronyms(topics, glossary, seen)
    notes_seen = set()
    for aside in asides:
        topics = topics.replace("\x00NOTES\x00", expand_acronyms(aside, glossary, notes_seen)[0], 1)
    topics = expand_spoken(topics, glossary)
    whole_seen = set()
    topics = WHOLE.sub(lambda m: m.group(1) + expand_acronyms(m.group(2), glossary, whole_seen)[0] + m.group(3), topics)
    rail_pattern = r'  <nav class="rail"[^>]*id="rail"[^>]*aria-label="[^"]*">.*?</nav>'
    generated_rail = generate_rail(topics)
    head = re.sub(rail_pattern, lambda m: generated_rail, head, count=1, flags=re.DOTALL)
    tail = re.sub(rail_pattern, lambda m: generated_rail, tail, count=1, flags=re.DOTALL)
    at = head.index("</head>")
    head = head[:at] + f'<style id="htmlit-general">{GENERAL_CSS}</style>\n' + head[at:]
    return head + topics + tail


_preset_build = build


def build(story, notes_name):
    if not is_general(story):
        return _preset_build(story, notes_name)
    return _general_build(story, notes_name)
'''
NEW = "\n\n" + _BLOCK + OLD


def patch(root: pathlib.Path) -> list[tuple[str, str]]:
    path = pathlib.Path(root) / TARGET
    text = path.read_text(encoding="utf-8")
    if NEW in text:
        return [(str(path), "already")]
    if MARKER not in text and (re.search(r"^def is_general\b", text, re.M) or "data-topic-kind" in text):
        raise ValueError(f"topic_kinds: {path}: html-it's builder already has its own is_general or "
                         "data-topic-kind, so html-it now builds a general story itself. Delete this patch and its "
                         "entry in scripts/sync_html_it_kit.sh.")
    if MARKER in text or text.count(OLD) != 1:
        raise ValueError(f"topic_kinds: {path}: the end of html-it's builder changed, so this patch no longer "
                         "matches it. If the synced release builds a general story itself, delete this patch; "
                         "if not, update topic_kinds.py.")
    path.write_text(text.replace(OLD, NEW), encoding="utf-8")
    return [(str(path), "patched")]


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    try:
        results = patch(pathlib.Path(sys.argv[1]))
    except (ValueError, OSError) as e:
        print(f"topic_kinds: {e}", file=sys.stderr)
        sys.exit(1)
    n = sum(r == "patched" for _, r in results)
    print(f"topic_kinds: {n} patched, {len(results) - n} already patched")
