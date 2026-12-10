"""Tellr's local patch to the vendored html-it 0.5.3 deck: the presenter can turn Builds on and off, and the host page learns whether the deck has builds.

Why: Morgan wants a Builds on/off toggle in Tellr's editor bar and in Present (2026-12-10). The editor's toggle uses
html-it's own host command, {cmd:'builds', value} (host_toolbar.py's block). Present has no such control, so this patch
adds the deck's half of one, in the engine's scope, before html-it's followPresenter:

- The linked presenter can send html-it's own {type:'htmlit:cmd', cmd:'builds', value:true|false, token}. The deck calls
  html-it's setBuilds(value), only for a deck that has builds. It is heard under html-it's own rules for presenter
  commands: originOk(ev), the presenter's link token, and never in a ?embed=1 preview. It works on file:// too, so the
  presenter of a single file gets the toggle.
- Every presenter sync also carries builds (true when builds are on) and hasBuilds (the deck has builds).
- On the host's {cmd:'state'} the deck reports {type:'htmlit:host-builds', version:1, has} once per ask, so the host
  page can hide its Builds button on a deck with no builds, as html-it hides its own.

Security, as host_toolbar.py's: the state ask is heard only from window.parent, only from the deck's own web origin.
The one message posted goes to window.parent, to its own web origin, only after the host's ask, only when framed on
http(s), and never from a ?embed=1 preview. The presenter command needs the presenter's link token.

Delete this patch, and its call in scripts/sync_html_it_kit.sh, once a synced html-it release carries these.

Usage: python3 -I builds_toggle.py <kit dir>   (idempotent; exits 1 when html-it's passage changed)
"""
import pathlib
import sys

TARGET = "examples/demo-package/DEMO_DECK.html"
MARKER = "/* tellr:builds_toggle */"

OLD = """  function followPresenter(){
"""
NEW = "  " + MARKER + """
  // Builds from the presenter, and whether the deck has them. Heard and posted as host_toolbar.py's commands are.
  function deckHasBuilds(){ return !!btnBuilds && maxBuild.some(function(m){ return m >= 0; }); }
  window.addEventListener('message', function(ev){
    var d = ev.data;
    if(!originOk(ev) || document.documentElement.classList.contains('embed') || !ev.source) return;
    if(!d || typeof d !== 'object' || d.type !== 'htmlit:cmd' || d.cmd !== 'builds') return;
    if(d.token !== LINK_TOKEN || typeof d.value !== 'boolean' || !deckHasBuilds()) return;
    setBuilds(d.value);
  });
  var htmlitBuildsPayload = presenterPayload;
  presenterPayload = function(){
    var p = htmlitBuildsPayload();
    var extra = {builds:!BUILDS_OFF, hasBuilds:deckHasBuilds()};
    Object.keys(extra).forEach(function(k){ p[k] = extra[k]; });
    return p;
  };
  window.addEventListener('message', function(ev){
    var d = ev.data;
    if(ev.source !== window.parent || ev.origin !== location.origin) return;
    if(!d || typeof d !== 'object' || d.type !== 'htmlit:host-cmd' || d.cmd !== 'state') return;
    if(window.parent === window || document.documentElement.classList.contains('embed') || !/^https?:$/.test(location.protocol)) return;
    try{ window.parent.postMessage({type:'htmlit:host-builds', version:1, has:deckHasBuilds()}, location.origin); }catch(e){}
  });
""" + OLD


def patch(root: pathlib.Path) -> list[tuple[str, str]]:
    path = pathlib.Path(root) / TARGET
    text = path.read_text(encoding="utf-8")
    if NEW in text:
        return [(str(path), "already")]
    if MARKER in text or text.count(OLD) != 1:
        raise ValueError(f"builds_toggle: {path}: html-it's followPresenter passage changed, so this patch no longer "
                         "matches it. If the synced release lets the presenter set Builds and tells its host whether "
                         "the deck has builds, delete this patch; if not, update builds_toggle.py.")
    path.write_text(text.replace(OLD, NEW), encoding="utf-8")
    return [(str(path), "patched")]


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    try:
        results = patch(pathlib.Path(sys.argv[1]))
    except (ValueError, OSError) as e:
        print(f"builds_toggle: {e}", file=sys.stderr)
        sys.exit(1)
    n = sum(r == "patched" for _, r in results)
    print(f"builds_toggle: {n} patched, {len(results) - n} already patched")
