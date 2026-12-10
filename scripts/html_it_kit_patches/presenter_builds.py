"""Tellr's local patch to the vendored html-it 0.5.3 presenter: a Builds on/off button next to Topic notes.

Why: Morgan wants Builds on and off in Present (2026-12-10). The presenter window has Back, Next, Topic up and down, and
Topic notes only. This patch adds a Builds button right after Topic notes. It is hidden until a sync from the deck says
the deck has builds (hasBuilds === true, sent by builds_toggle.py), and it reads Builds on or Builds off from that
sync's builds field. It wraps html-it's render, so it follows only a sync html-it already accepted (its source and link
token are checked there). A click posts html-it's own {type:'htmlit:cmd', cmd:'builds', value, token} to the deck, in
html-it's own way (the opener, the TARGET, the same guard as its cmd()). The button changes only when the deck's next
sync arrives. With builds off, the script row, the build pill and the next preview follow from html-it's own code.
There is no new key binding.

Delete this patch, and its call in scripts/sync_html_it_kit.sh, once a synced html-it presenter has this button.

Usage: python3 -I presenter_builds.py <kit dir>   (idempotent; exits 1 when html-it's passage changed)
"""
import pathlib
import sys

TARGET = "template-present-notes.html"
MARKER = "/* tellr:presenter_builds */"

OLD = """  document.getElementById('notesBtn').addEventListener('click', toggleNotes);
"""
NEW = OLD + "  " + MARKER + """
  // Builds on/off. Hidden until a sync says the deck has builds; follows only syncs html-it's render accepted.
  var buildsOn = false;
  var buildsBtn = document.createElement('button');
  buildsBtn.type = 'button'; buildsBtn.id = 'buildsBtn'; buildsBtn.hidden = true;
  buildsBtn.setAttribute('aria-pressed', 'false'); buildsBtn.textContent = 'Builds off';
  document.getElementById('notesBtn').insertAdjacentElement('afterend', buildsBtn);
  var htmlitRender = render;
  render = function(d){
    htmlitRender(d);
    buildsOn = d.builds === true;
    buildsBtn.hidden = !(d.hasBuilds === true);
    buildsBtn.textContent = buildsOn ? 'Builds on' : 'Builds off';
    buildsBtn.setAttribute('aria-pressed', buildsOn ? 'true' : 'false');
  };
  buildsBtn.addEventListener('click', function(){
    if(opener && !opener.closed){ try{ opener.postMessage({type:'htmlit:cmd', cmd:'builds', value:!buildsOn, token:LINK_TOKEN}, TARGET); }catch(e){} }
  });
"""


def patch(root: pathlib.Path) -> list[tuple[str, str]]:
    path = pathlib.Path(root) / TARGET
    text = path.read_text(encoding="utf-8")
    if NEW in text:
        return [(str(path), "already")]
    if MARKER in text or text.count(OLD) != 1:
        raise ValueError(f"presenter_builds: {path}: html-it's Topic notes passage changed, so this patch no longer "
                         "matches it. If the synced presenter has a Builds button, delete this patch; if not, "
                         "update presenter_builds.py.")
    path.write_text(text.replace(OLD, NEW), encoding="utf-8")
    return [(str(path), "patched")]


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    try:
        results = patch(pathlib.Path(sys.argv[1]))
    except (ValueError, OSError) as e:
        print(f"presenter_builds: {e}", file=sys.stderr)
        sys.exit(1)
    n = sum(r == "patched" for _, r in results)
    print(f"presenter_builds: {n} patched, {len(results) - n} already patched")
