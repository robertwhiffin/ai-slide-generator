"""Tellr's local patch to the vendored html-it 0.5.3 deck: the deck reports whether a person's editing is on.

Why: Tellr's deck bar has an Edit button (Task 12b) that turns typing on slides (text_edit.py) and box moves
(box_layout.py) on and off. The button's pressed state follows the deck, so the deck must say whether either is on.
Each of those two patches keeps ``<body>``'s ``tellr-edit-on`` class true while it is on. This patch adds one field,
``tellrEdit`` (true when ``<body>`` has that class), to html-it's own ``htmlit:host-state`` report. html-it already
calls its report (tellHost) on every change to ``<body>``'s class, so each change of the edit state, and builds turning
on (which turns editing off), arrives in a report. The field is never named ``edit``: html-it's own report has an
``edit`` field for its own Edit button.

Security: the patch adds a field to a message html-it already posts, under html-it's own rules (to window.parent, to
its own web origin, only after the host's state ask, only when framed on http(s)). It adds no listener and no post.
A deck on its own, an ``?embed=1`` preview, the single file and the exports never carry the class.

Delete this patch, and its call in scripts/sync_html_it_kit.sh, once a synced html-it release reports editing itself.

Usage: python3 -I edit_state.py <kit dir>   (idempotent; exits 1 when html-it's passage changed)
"""
import pathlib
import sys

TARGET = "examples/demo-package/DEMO_DECK.html"
MARKER = "/* tellr:edit_state */"

OLD = """        builds:!BUILDS_OFF, frame:window.name, presenter:presenterLink()}, HOST_TARGET); }catch(e){}
"""
NEW = ("        builds:!BUILDS_OFF, frame:window.name, presenter:presenterLink(), " + MARKER + "\n"
       "        tellrEdit:document.body.classList.contains('tellr-edit-on')}, HOST_TARGET); }catch(e){}\n")


def patch(root: pathlib.Path) -> list[tuple[str, str]]:
    path = pathlib.Path(root) / TARGET
    text = path.read_text(encoding="utf-8")
    if NEW in text:
        return [(str(path), "already")]
    if MARKER in text or text.count(OLD) != 1:
        raise ValueError(f"edit_state: {path}: html-it's host-state line changed, so this patch no longer matches it. "
                         "If the synced release reports editing itself, delete this patch; if not, update "
                         "edit_state.py.")
    path.write_text(text.replace(OLD, NEW), encoding="utf-8")
    return [(str(path), "patched")]


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    try:
        results = patch(pathlib.Path(sys.argv[1]))
    except (ValueError, OSError) as e:
        print(f"edit_state: {e}", file=sys.stderr)
        sys.exit(1)
    n = sum(r == "patched" for _, r in results)
    print(f"edit_state: {n} patched, {len(results) - n} already patched")
