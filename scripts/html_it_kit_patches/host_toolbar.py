"""Tellr's local patch to the vendored html-it 0.5.3 deck: the host page's bar can run the deck's toolbar.

Why: html-it's own toolbar (Theme, Notes, Edit, Present, Fit, Print, Builds) fades out 4 s after the deck loads and
comes back only on hover, so people miss it. Tellr's deck header now carries the same buttons. html-it 0.5.3's host
API already reports the toolbar's state ({type:'htmlit:host-state'}) and runs {cmd:'builds', value:true|false}, but
nothing else. This patch adds the rest: theme, notes, present, fit, and the Print menu's two items, pdf and slides
(the .pptx). Each command presses the deck's own button, so html-it's own code does the work and the state report
follows as it already does. A last command, {cmd:'toolbar', value:false}, hides the deck's own toolbar, so a page
whose bar runs these commands shows one bar, not two. Ported from Enrich's and Solution Builder's host_toolbar.py (Enrich 3ba7bc9), cut down to
what 0.5.3 lacks: Builds off, the state report and the presenter link are upstream in 0.5.3.

Security, kept from html-it's host block: a command is heard only from window.parent, only from the deck's own web
origin (as 0.5.3 already requires for builds), only when it is one of the known names, and nothing in the message but
the name is read. Edit is not among them: Tellr handles no htmlit:edit-request yet, so the host cannot press it.

Delete this patch, and its call in scripts/sync_html_it_kit.sh, once a synced html-it release carries the commands
(html-it next-release tally item 53).

Usage: python3 -I host_toolbar.py <kit dir>   (idempotent; exits 1 when html-it's passage changed)
"""
import pathlib
import sys

TARGET = "examples/demo-package/DEMO_DECK.html"
MARKER = "/* tellr:host_toolbar */"

OLD = """      if(d.cmd === 'state'){ asked = true; tellHost(); }
      else if(d.cmd === 'builds' && ev.origin === location.origin && typeof d.value === 'boolean' && btnBuilds) setBuilds(d.value);
    });
"""
NEW = """      if(d.cmd === 'state'){ asked = true; tellHost(); }
      else if(d.cmd === 'builds' && ev.origin === location.origin && typeof d.value === 'boolean' && btnBuilds) setBuilds(d.value);
      else if(d.cmd === 'toolbar' && ev.origin === location.origin && d.value === false) hideToolbar();
      else if(ev.origin === location.origin && typeof d.cmd === 'string' && Object.prototype.hasOwnProperty.call(HOST_PRESS, d.cmd)) hostPress(d.cmd);
    });
    """ + MARKER + """
    // The host's bar runs the rest of the toolbar: each command presses the deck's own button or Print menu item,
    // so html-it's code does the work and the state report above follows. Edit is not a host command.
    var HOST_PRESS = {theme:'#btnTheme', notes:'#btnNotes', present:'#btnPresent', fit:'#btnFull',
      pdf:'#printMenu [data-export="pdf"]', slides:'#printMenu [data-export="slides"]'};
    function hostPress(cmd){ var b = document.querySelector(HOST_PRESS[cmd]); if(b) b.click(); }
    // A host whose own bar runs the toolbar sends {cmd:'toolbar', value:false}, so the page shows one bar. Only the bar
    // hides: the host still presses its buttons, and the deck's keys still work.
    function hideToolbar(){ var t = document.querySelector('.toolbar'); if(t) t.style.setProperty('display', 'none', 'important'); }
"""


def patch(root: pathlib.Path) -> list[tuple[str, str]]:
    path = pathlib.Path(root) / TARGET
    text = path.read_text(encoding="utf-8")
    if NEW in text:
        return [(str(path), "already")]
    if MARKER in text or text.count(OLD) != 1:
        raise ValueError(f"host_toolbar: {path}: html-it's host command passage changed, so this patch no longer "
                         "matches it. If the synced release runs theme, notes, present, fit and print from its host, "
                         "delete this patch; if not, update host_toolbar.py.")
    path.write_text(text.replace(OLD, NEW), encoding="utf-8")
    return [(str(path), "patched")]


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    try:
        results = patch(pathlib.Path(sys.argv[1]))
    except (ValueError, OSError) as e:
        print(f"host_toolbar: {e}", file=sys.stderr)
        sys.exit(1)
    n = sum(r == "patched" for _, r in results)
    print(f"host_toolbar: {n} patched, {len(results) - n} already patched")
