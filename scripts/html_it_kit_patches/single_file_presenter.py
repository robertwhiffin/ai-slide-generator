"""Tellr's local patch to the vendored html-it 0.5.3 deck: a saved deck is one file with its presenter inside.

Why: Save as HTML used to download deck.html alone. Its Present button opened the sibling deck_presenter.html, which
is not beside a downloaded file, so the presenter window failed with ERR_FILE_NOT_FOUND (Morgan, 2026-12-09). The
fix ships one file. This patch is the head half: it adds a variable that holds the presenter page as base64, and a
swap that runs before the deck boots. When the file is opened at ``#presenter&htmlit=<token>`` (and not as an
``?embed=1`` preview), the swap replaces this document with the presenter page, so the presenter view runs from the
same file. The previews inside the presenter frame this same file:// URL with ``?embed=1`` and no hash, which Chrome
lets them load, so they never swap. The ported idea is an upstream deck's single-file presenter.

The variable holds a placeholder in the deck Tellr serves. Tellr's own deck never swaps, because the placeholder has
underscores and fails the base64 check. ``htmlit_deck.single_file_html`` fills it with the real presenter, for the
downloaded file only. ``single_file_present_open.py`` makes Present open this file.

Delete this patch, and its call in scripts/sync_html_it_kit.sh, once a synced html-it release can save a deck as one
file with its presenter.

Usage: python3 -I single_file_presenter.py <kit dir>   (idempotent; exits 1 when html-it's passage changed)
"""
import pathlib
import sys

TARGET = "examples/demo-package/DEMO_DECK.html"
MARKER = "/* tellr:single_file_presenter */"

OLD = """document.documentElement.classList.add('js');
"""
NEW = MARKER + """
// The presenter view can ship inside this file, base64 encoded. Present then opens this same file with
// #presenter&htmlit=<token>, and this script swaps the presenter page in for this document before the deck boots.
// Preview frames carry ?embed=1 and no hash, so they never swap. A blob: presenter has an opaque origin and cannot
// frame a file:// deck, so its previews painted blank; the same file avoids that.
// document.open() does not work here: Chrome appends to the parsing document, so the deck markup showed through.
// Instead the presenter's markup replaces the root, and its inline scripts are re-created so they run. The deck markup
// that follows parses into the detached old root, and its scripts do not run. window.stop() froze the popup, so it
// is not used.
var TELLR_PRESENTER_B64 = '__TELLR_PRESENTER_B64__';
(function(){
  if(/^#presenter&htmlit=/.test(location.hash) && new URLSearchParams(location.search).get('embed')!=='1' && /^[A-Za-z0-9+\\/=]+$/.test(TELLR_PRESENTER_B64)){
    var bytes = Uint8Array.from(atob(TELLR_PRESENTER_B64), function(c){ return c.charCodeAt(0); });
    var parsed = new DOMParser().parseFromString(new TextDecoder('utf-8').decode(bytes), 'text/html');
    document.replaceChild(document.importNode(parsed.documentElement, true), document.documentElement);
    document.querySelectorAll('script').forEach(function(old){ var s = document.createElement('script'); s.textContent = old.textContent; old.parentNode.replaceChild(s, old); });
  }
})();
""" + OLD


def patch(root: pathlib.Path) -> list[tuple[str, str]]:
    path = pathlib.Path(root) / TARGET
    text = path.read_text(encoding="utf-8")
    if NEW in text:
        return [(str(path), "already")]
    if MARKER in text or text.count(OLD) != 1:
        raise ValueError(f"single_file_presenter: {path}: html-it's head script changed, so this patch no longer "
                         "matches it. If the synced release saves a deck with its presenter, delete this patch; if "
                         "not, update single_file_presenter.py.")
    path.write_text(text.replace(OLD, NEW), encoding="utf-8")
    return [(str(path), "patched")]


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    try:
        results = patch(pathlib.Path(sys.argv[1]))
    except (ValueError, OSError) as e:
        print(f"single_file_presenter: {e}", file=sys.stderr)
        sys.exit(1)
    n = sum(r == "patched" for _, r in results)
    print(f"single_file_presenter: {n} patched, {len(results) - n} already patched")
