"""Tellr's local patch to the vendored html-it 0.5.3 reading doc: the talk track prints on the light theme.

Why: with Theme on dark, the talk track (runbook.html, built on html-it's reading doc) printed a white page with
dark-theme ink: the title and headings white on white, the sub line and ledes pale grey. html-it's reader print rule
whitens ``body`` but leaves the dark theme's colours in force, and ``html`` keeps the dark background. The deck already
prints on the light theme, so only the talk track was unreadable.

This patch adds two things inside html-it's reader module, so ``upgrade_reading_doc.py`` would carry them too:
``html, body { background: #fff !important; }`` in the reader's print rule, and a ``beforeprint`` listener that puts the
light theme on while printing, with an ``afterprint`` listener that puts the reader's own theme back. It sits before
``if (!secs.length) return;``, so a doc with no sections or no Theme button gets it too.

Delete this patch, and its call in scripts/sync_html_it_kit.sh, once a synced html-it release prints the reading doc
on the light theme itself. The patch refuses (exit 1, no change) when the reader module already has a ``beforeprint``
listener that sets ``data-theme``, so an upstream fix in other words never gets a second listener.

Usage: python3 -I reading_doc_print.py <kit dir>   (idempotent; exits 1 when html-it's passage changed)
"""
import pathlib
import re
import sys

TARGET = "template-reading-doc.html"
MARKER = "/* tellr:reading_doc_print */"

READER_START = "<!-- html-it reader: start"
READER_END = "<!-- html-it reader: end -->"
_SETS_THEME = re.compile(r"dataset\.theme\s*=(?!=)|setAttribute\(\s*['\"]data-theme['\"]|delete\s+[\w.]*dataset\.theme")

_PRINT_RULE = ("  @media print { .keyhint, .rail, .toolbar { display: none !important; } "
               ".page { zoom: 1 !important; } .intro, .sec { min-height: 0 !important; } }\n")
_REST = """</style>
<script id="htmlit-reader-js">
(function () {
  var page = document.querySelector(".page");
  // Theme: the toolbar's Theme button flips the theme, and it is pressed while the doc is dark, however it got there.
  // A doc whose own theme button still runs its own onclick keeps that code.
  var root = document.documentElement, btnTheme = document.getElementById("btnTheme");
  if (btnTheme) {
    if (!btnTheme.hasAttribute("onclick")) btnTheme.addEventListener("click", function () { root.dataset.theme = root.dataset.theme === "dark" ? "warm" : "dark"; });
    var syncTheme = function () { btnTheme.setAttribute("aria-pressed", root.dataset.theme === "dark" ? "true" : "false"); };
    new MutationObserver(syncTheme).observe(root, { attributes: true, attributeFilter: ["data-theme"] });
    syncTheme();
  }
"""
_TAIL = "  if (!secs.length) return;\n"
_SECS = '  var secs = page ? [].slice.call(page.querySelectorAll(".sec")) : [];\n'

OLD = _PRINT_RULE + _REST + _SECS + _TAIL
NEW = (_PRINT_RULE.replace("{ display: none !important; } .page", "{ display: none !important; } html, body { background: #fff !important; } .page")
       + _REST
       + "  " + MARKER + "\n"
       + "  // Print is always on the light theme, whatever is on screen; afterprint puts the reader's theme back.\n"
       + "  var printTheme = null;\n"
       + '  window.addEventListener("beforeprint", function () { if (printTheme === null) { printTheme = root.dataset.theme; root.dataset.theme = "warm"; } });\n'
       + '  window.addEventListener("afterprint", function () { if (printTheme === null) return; if (printTheme === undefined) delete root.dataset.theme; else root.dataset.theme = printTheme; printTheme = null; });\n'
       + _SECS + _TAIL)


def _reader_flips_theme_on_print(text: str) -> bool:
    start, end = text.find(READER_START), text.find(READER_END)
    if start < 0 or end < start:
        return False
    module = text[start:end]
    for m in re.finditer(r"addEventListener\(\s*(['\"])beforeprint\1", module):
        depth, i = 0, m.start() + len("addEventListener")
        while i < len(module):
            depth += {"(": 1, ")": -1}.get(module[i], 0)
            if depth == 0:
                break
            i += 1
        if _SETS_THEME.search(module[m.start():i + 1]):
            return True
    return False


def patch(root: pathlib.Path) -> list[tuple[str, str]]:
    path = pathlib.Path(root) / TARGET
    text = path.read_text(encoding="utf-8")
    if NEW in text:
        return [(str(path), "already")]
    if MARKER not in text and _reader_flips_theme_on_print(text):
        raise ValueError(f"reading_doc_print: {path}: html-it's reader module already flips the theme on beforeprint, "
                         "so html-it now prints the reading doc on the light theme itself. Delete this patch and its "
                         "entry in scripts/sync_html_it_kit.sh.")
    if MARKER in text or text.count(OLD) != 1:
        raise ValueError(f"reading_doc_print: {path}: html-it's reader print rule and theme block changed, so this "
                         "patch no longer matches them. If the synced release prints the reading doc on the light "
                         "theme itself, delete this patch; if not, update reading_doc_print.py.")
    path.write_text(text.replace(OLD, NEW), encoding="utf-8")
    return [(str(path), "patched")]


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    try:
        results = patch(pathlib.Path(sys.argv[1]))
    except (ValueError, OSError) as e:
        print(f"reading_doc_print: {e}", file=sys.stderr)
        sys.exit(1)
    n = sum(r == "patched" for _, r in results)
    print(f"reading_doc_print: {n} patched, {len(results) - n} already patched")
