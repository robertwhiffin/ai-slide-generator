"""Tellr's local patch to the vendored html-it 0.5.3 deck: the deck's own Present button asks the host to open the
presenter.

Why: in Tellr the deck runs in a sandboxed frame. When someone clicks the deck's own Present, html-it opens the
presenter from inside the frame, so the presenter's opener is the frame, not Tellr's tab, and its "deck: linked" pill
cannot bring Tellr back. Tellr's own Present opens the presenter from Tellr's window instead. After this patch, once
the host has asked for the deck's state (its handshake, {type:'htmlit:host-cmd', cmd:'state'}), a real click on the
deck's Present posts {type:'htmlit:present', version:1} to the parent and opens nothing itself. The host then runs its
own Present, so both Present buttons give the presenter the same opener. A browser lets the host open the pop-up
because a click in a frame also counts as a click for the pages that frame it.

A click from script (event.isTrusted false), such as the host's own {cmd:'present'}, still opens the presenter from
the deck as before, so the two can never loop. A deck no host has asked, or a deck in its own tab, is unchanged. The
message goes only to the deck's parent on the deck's own web origin, like html-it's state report.

Ported from another host app's present_via_host.py (2026-12-03), which keyed on that host's edit handshake; here the key is 0.5.3's
own host handshake. Delete this patch, and its call in scripts/sync_html_it_kit.sh, once a synced html-it release
carries it (html-it next-release tally item 52, which overlaps item 32).

Usage: python3 -I present_via_host.py <kit dir>   (idempotent; exits 1 when html-it's passage changed)
"""
import pathlib
import sys

TARGET = "examples/demo-package/DEMO_DECK.html"
MARKER = "/* tellr:present_via_host */"

OLD = """    var watch = new MutationObserver(tellHost);
"""
NEW = """    """ + MARKER + """
    // Once the host has asked, a real click on the deck's own Present asks the host to open the presenter,
    // so the presenter's opener is the host's window. Capture on window runs before the button's listener.
    window.addEventListener('click', function(ev){
      var b = ev.target && ev.target.closest && ev.target.closest('#btnPresent');
      if(!b || !asked || !ev.isTrusted) return;
      ev.stopImmediatePropagation(); ev.preventDefault();
      try{ window.parent.postMessage({type:'htmlit:present', version:1}, HOST_TARGET); }catch(e){}
    }, true);
""" + OLD


def patch(root: pathlib.Path) -> list[tuple[str, str]]:
    path = pathlib.Path(root) / TARGET
    text = path.read_text(encoding="utf-8")
    if NEW in text:
        return [(str(path), "already")]
    if MARKER in text or text.count(OLD) != 1 or "var HOST_TARGET = location.origin, asked = false;" not in text:
        raise ValueError(f"present_via_host: {path}: html-it's host block changed, so this patch no longer matches "
                         "it. If the synced release lets the host open the presenter for the deck's own Present, "
                         "delete this patch; if not, update present_via_host.py.")
    path.write_text(text.replace(OLD, NEW), encoding="utf-8")
    return [(str(path), "patched")]


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    try:
        results = patch(pathlib.Path(sys.argv[1]))
    except (ValueError, OSError) as e:
        print(f"present_via_host: {e}", file=sys.stderr)
        sys.exit(1)
    n = sum(r == "patched" for _, r in results)
    print(f"present_via_host: {n} patched, {len(results) - n} already patched")
