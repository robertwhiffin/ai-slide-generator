"""Tellr's local patch to the vendored html-it 0.5.3 presenter: "deck: linked" takes you back to Tellr, on the deck
being presented.

Why: clicking the presenter's "deck: linked" pill showed "Back to the deck" and did nothing. For a deck framed in a
host page (the presenter's address has ?deck=htmlit-deck), 0.5.3 skips its named-window raise,
window.open('', 'htmlit-deck-<token>'), and calls only host.focus(), which Chrome ignores from a pop-up. After this
patch, for a framed deck the presenter first posts {type:'htmlit:host-back', version:1} to its opener (the host page),
so the host can show the presented deck again if its tab now shows something else, and then runs the same named-window
raise as a deck in its own tab. Tellr names its window htmlit-deck-<token> right before it opens the presenter, so
the raise finds Tellr's tab and brings it forward without reloading it. The message carries nothing but its type; the
host checks it comes from the presenter window it opened. A window the raise opened by mistake is closed only when it
is a blank one this window can read, and never when it is the host page.

0.5.3 already carries the rest of the upstream presenter_link.py (the ?deck= frame lookup, BACK_NAME, and ?home=, a page
on the presenter's own web origin to open when the deck's window is gone), so only the raise is ported.

Delete this patch, and its call in scripts/sync_html_it_kit.sh, once a synced html-it release carries it (html-it
next-release tally item 52).

Usage: python3 -I presenter_link.py <kit dir>   (idempotent; exits 1 when html-it's passage changed)
"""
import pathlib
import sys

TARGET = "template-present-notes.html"
MARKER = "/* tellr:presenter_link */"

OLD = """    if(opener && !opener.closed){
      e.preventDefault();
      if(opener === host){   // the deck's own window; a framed deck is raised through its host page below
        try{
          var back = window.open('', BACK_NAME);
          if(back && back !== opener){ var blank = false; try{ blank = back.location.href === 'about:blank'; }catch(x){} if(blank) back.close(); }
        }catch(err){}
      }
      try{ host.focus(); }catch(err){}
      return;
    }
"""
NEW = """    if(opener && !opener.closed){
      e.preventDefault();
      """ + MARKER + """
      // A framed deck (?deck=) is raised through its host page: tell the host first, so it can show the presented deck
      // again, then open '' in the window the host named htmlit-deck-<token>.
      if(DECK_FRAME && host && !host.closed){ try{ host.postMessage({type:'htmlit:host-back', version:1}, TARGET); }catch(err){} }
      if(opener === host || DECK_FRAME){   // the deck's own window, or the host page that frames it
        try{
          var back = window.open('', BACK_NAME);
          if(back && back !== opener && back !== host){ var blank = false; try{ blank = back.location.href === 'about:blank'; }catch(x){} if(blank) back.close(); }
        }catch(err){}
      }
      try{ host.focus(); }catch(err){}
      return;
    }
"""


def patch(root: pathlib.Path) -> list[tuple[str, str]]:
    path = pathlib.Path(root) / TARGET
    text = path.read_text(encoding="utf-8")
    if NEW in text:
        return [(str(path), "already")]
    if MARKER in text or text.count(OLD) != 1 or "var BACK_NAME = 'htmlit-deck-' + LINK_TOKEN;" not in text:
        raise ValueError(f"presenter_link: {path}: html-it's link pill passage changed, so this patch no longer "
                         "matches it. If the synced release raises a framed deck's host page, delete this patch; if "
                         "not, update presenter_link.py.")
    path.write_text(text.replace(OLD, NEW), encoding="utf-8")
    return [(str(path), "patched")]


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    try:
        results = patch(pathlib.Path(sys.argv[1]))
    except (ValueError, OSError) as e:
        print(f"presenter_link: {e}", file=sys.stderr)
        sys.exit(1)
    n = sum(r == "patched" for _, r in results)
    print(f"presenter_link: {n} patched, {len(results) - n} already patched")
