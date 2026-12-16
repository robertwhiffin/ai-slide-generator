"""Tellr's local patch to the vendored html-it deck builder: its docstring says which stories build ten topics.

Why: html-it's ``build_demo_deck.py`` opens by saying "The ten topics are generated from the story". That holds for
a demo or POV story (the preset), and Tellr also builds a general story with one topic per entry (the ``topic_kinds``
patch, ``"mode": "general"``). This patch rewrites that one sentence so the docstring is true of both. It changes no
code, so every preset deck stays byte for byte the same.

Delete this patch, and its entry in scripts/sync_html_it_kit.sh, once html-it ships a docstring that covers a
general story.

Usage: python3 -I general_docstring.py <kit dir>   (idempotent; exits 1 when html-it's passage changed)
"""
import pathlib
import sys

TARGET = "build_demo_deck.py"
MARKER = "tellr:general_docstring"

OLD = """The deck's shell (styles, toolbar, engine, presenter wiring, export block) is the worked example
examples/demo-package/DEMO_DECK.html, copied byte for byte. The ten topics are generated from the story: the"""

NEW = """The deck's shell (styles, toolbar, engine, presenter wiring, export block) is the worked example
examples/demo-package/DEMO_DECK.html, copied byte for byte. A demo or POV story (the preset) builds ten topics from
the story, and a general story (Tellr's patch, "mode": "general") builds one topic per entry. [tellr:general_docstring]
For a demo or POV story, the"""


def patch(root: pathlib.Path) -> list[tuple[str, str]]:
    path = pathlib.Path(root) / TARGET
    text = path.read_text(encoding="utf-8")
    if NEW in text:
        return [(str(path), "already")]
    if MARKER in text or text.count(OLD) != 1:
        raise ValueError(f"general_docstring: {path}: html-it's docstring changed, so this patch no longer matches "
                         "it. If the synced release already says what a general story builds, delete this patch "
                         "and its entry in scripts/sync_html_it_kit.sh; if not, update general_docstring.py.")
    path.write_text(text.replace(OLD, NEW), encoding="utf-8")
    return [(str(path), "patched")]


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    try:
        results = patch(pathlib.Path(sys.argv[1]))
    except (ValueError, OSError) as e:
        print(f"general_docstring: {e}", file=sys.stderr)
        sys.exit(1)
    n = sum(r == "patched" for _, r in results)
    print(f"general_docstring: {n} patched, {len(results) - n} already patched")
