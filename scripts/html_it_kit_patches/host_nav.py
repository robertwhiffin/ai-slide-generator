"""Tellr's local patch to the vendored html-it 0.5.3 deck: the host page can page and jump the deck, and hears the wheel.

Why: Tellr shows the deck in a sandboxed frame, so a mouse wheel over the deck never reaches Tellr, and Tellr's own
controls (the wheel pages one topic, later a topic ribbon) cannot move the deck. This patch adds a self-contained
block before html-it's goBuild, in the engine's scope, so it can call html-it's own moveTopic and goTopic:

- {cmd:'page', value:1|-1} moves one topic (moveTopic) and {cmd:'goto', id} shows the topic whose data-slide-id is
  id (goTopic). An id that names no topic changes nothing. The id is only compared, never put into a selector.
- A wheel over the deck is reported to the host as {type:'htmlit:wheel', version:1, deltaY}. The deck pages nothing
  itself, and does no throttling: Tellr decides (one topic per gesture). A wheel over the notes, the detail or edit
  panels, a text box, a select, or editable text, or while editable text has focus, is not reported, so scrolling or
  typing there never pages the deck.

Security, as host_toolbar.py's: a command is heard only from window.parent, only from the deck's own web origin, only
as html-it's own {type:'htmlit:host-cmd'}, only when it is state, page or goto, and only with the typed field it names
(value exactly 1 or -1; id a string). The deck posts only to window.parent, to its own web origin, only after the
host's {cmd:'state'}, only when framed on http(s), and never from a ?embed=1 preview.

Delete this patch, and its call in scripts/sync_html_it_kit.sh, once a synced html-it release carries these commands.

Usage: python3 -I host_nav.py <kit dir>   (idempotent; exits 1 when html-it's passage changed)
"""
import pathlib
import sys

TARGET = "examples/demo-package/DEMO_DECK.html"
MARKER = "/* tellr:host_nav */"

OLD = """  function goBuild(index){
"""
NEW = "  " + MARKER + """
  // The host page (Tellr) can page and jump the deck, and hears the wheel. Heard and posted as host_toolbar.py's
  // commands are: window.parent only, this deck's origin only, and only after the host's {cmd:'state'}.
  (function(){
    var root = document.documentElement, framed = window.parent !== window && !root.classList.contains('embed');
    if(!framed || !/^https?:$/.test(location.protocol)) return;
    var asked = false;
    window.addEventListener('message', function(ev){
      if(ev.source !== window.parent || ev.origin !== location.origin) return;
      var d = ev.data;
      if(!d || typeof d !== 'object' || d.type !== 'htmlit:host-cmd') return;
      if(d.cmd === 'state') asked = true;
      else if(d.cmd === 'page' && (d.value === 1 || d.value === -1)) moveTopic(d.value);
      else if(d.cmd === 'goto' && typeof d.id === 'string'){
        for(var i = 0; i < slides.length; i++){ if(slides[i].dataset.slideId === d.id){ goTopic(i); break; } }
      }
    });
    var NO_WHEEL = '.notes, .detail-panel, .edit-panel, textarea, input, select, [contenteditable]';
    window.addEventListener('wheel', function(ev){
      if(!asked || !ev.isTrusted || typeof ev.deltaY !== 'number' || !isFinite(ev.deltaY)) return;
      var t = ev.target, f = document.activeElement;
      if(t && t.closest && t.closest(NO_WHEEL)) return;
      if(f && f.isContentEditable) return;
      try{ window.parent.postMessage({type:'htmlit:wheel', version:1, deltaY:ev.deltaY}, location.origin); }catch(e){}
    }, {capture:true, passive:true});
  })();
""" + OLD


def patch(root: pathlib.Path) -> list[tuple[str, str]]:
    path = pathlib.Path(root) / TARGET
    text = path.read_text(encoding="utf-8")
    if NEW in text:
        return [(str(path), "already")]
    if MARKER in text or text.count(OLD) != 1:
        raise ValueError(f"host_nav: {path}: html-it's goBuild passage changed, so this patch no longer matches it. "
                         "If the synced release lets its host page the deck and report the wheel, delete this "
                         "patch; if not, update host_nav.py.")
    path.write_text(text.replace(OLD, NEW), encoding="utf-8")
    return [(str(path), "patched")]


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    try:
        results = patch(pathlib.Path(sys.argv[1]))
    except (ValueError, OSError) as e:
        print(f"host_nav: {e}", file=sys.stderr)
        sys.exit(1)
    n = sum(r == "patched" for _, r in results)
    print(f"host_nav: {n} patched, {len(results) - n} already patched")
