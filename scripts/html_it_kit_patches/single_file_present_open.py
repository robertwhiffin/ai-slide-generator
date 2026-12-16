"""Tellr's local patch to the vendored html-it 0.5.3 deck: Present opens this same file when it holds its presenter.

Why: see single_file_presenter.py. That patch puts the presenter inside the file; this one makes the deck's Present
button open it. When the deck has no ``data-notes-url`` (the single file drops it) and TELLR_PRESENTER_B64 holds a
base64 presenter, Present opens ``<this file>#presenter&htmlit=<token>``. Otherwise Present opens the same address as
before, so Tellr's own deck, and its Present through the host page, are unchanged.

Delete this patch, and its call in scripts/sync_html_it_kit.sh, once a synced html-it release can save a deck as one
file with its presenter.

Usage: python3 -I single_file_present_open.py <kit dir>   (idempotent; exits 1 when html-it's passage changed)
"""
import pathlib
import sys

TARGET = "examples/demo-package/DEMO_DECK.html"
MARKER = "/* tellr:single_file_present_open */"

OLD = """      presenterWin = window.open(linkUrl,'htmlit-presenter','width='+pw+',height='+ph);
"""
NEW = """      """ + MARKER + """
      if(!deck.getAttribute('data-notes-url') && /^[A-Za-z0-9+\\/=]+$/.test(TELLR_PRESENTER_B64)) linkUrl = location.href.split('#')[0] + '#presenter&htmlit=' + encodeURIComponent(LINK_TOKEN);
""" + OLD


def patch(root: pathlib.Path) -> list[tuple[str, str]]:
    path = pathlib.Path(root) / TARGET
    text = path.read_text(encoding="utf-8")
    if NEW in text:
        return [(str(path), "already")]
    if MARKER in text or text.count(OLD) != 1:
        raise ValueError(f"single_file_present_open: {path}: html-it's Present handler changed, so this patch no "
                         "longer matches it. If the synced release saves a deck with its presenter, delete this "
                         "patch; if not, update single_file_present_open.py.")
    path.write_text(text.replace(OLD, NEW), encoding="utf-8")
    return [(str(path), "patched")]


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    try:
        results = patch(pathlib.Path(sys.argv[1]))
    except (ValueError, OSError) as e:
        print(f"single_file_present_open: {e}", file=sys.stderr)
        sys.exit(1)
    n = sum(r == "patched" for _, r in results)
    print(f"single_file_present_open: {n} patched, {len(results) - n} already patched")
