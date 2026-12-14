"""Tellr's local patch to the vendored html-it 0.5.3 deck: the host page's bar can run the deck's toolbar.

Why: html-it's own toolbar (Theme, Notes, Edit, Present, Fit, Print, Builds) fades out 4 s after the deck loads and
comes back only on hover, so people miss it. Tellr's deck header now carries the same buttons. html-it 0.5.3's host
API already reports the toolbar's state ({type:'htmlit:host-state'}) and runs {cmd:'builds', value:true|false}, but
nothing else. This patch adds the rest: theme, notes, present, fit, and the Print menu's two items, pdf and slides
(the .pptx). Each command presses the deck's own button, so html-it's own code does the work and the state report
follows as it already does. A command {cmd:'toolbar', value:false} hides the deck's own toolbar, so a page whose bar
runs these commands shows one bar, not two. Ported from Enrich's and Solution Builder's host_toolbar.py (Enrich
3ba7bc9), cut down to what 0.5.3 lacks: Builds off, the state report and the presenter link are upstream in 0.5.3.

A person's own Read aloud lines and notes (Morgan, 2026-12-07): Tellr saves each in the story at deck.lines, keyed
<slide id>/<n> (the data-say of build n, 0-based as html-it's sayFor counts), <slide id>/settled (data-settled-say),
<slide id>/whole (data-whole-say, read with Builds off) or <slide id>/notes (the paragraphs of aside.notes), and writes
the map into the built deck as <script type="application/json" id="tellr-lines">. The deck sets each line when it
starts, as plain text (setAttribute, and textContent for notes paragraphs; never markup), and an empty line puts back
html-it's own text. The presenter payload also names the line Read aloud shows (sayId) and the notes' id and plain
text (notesId, notesText), for presenter_line_edit.py. {cmd:'line', id, text} sets one line in place, so an open
presenter shows it at once, and htmlit:host-where tells the host which line is on screen and carries ``cue``, html-it's
own "Do" line for it (``cueFor``: the build's ``data-cue``, or the topic's ``data-settled-cue`` when settled; ``''`` when
none), which Tellr's Notes drawer shows read-only (Task 16e). The lines run in this host
block, so they apply to a deck framed by a page (Tellr's frame), not to the presenter's embedded previews, which show
no script.

Security, kept from html-it's host block: a command is heard only from window.parent, only from the deck's own web
origin (as 0.5.3 already requires for builds), only when it is one of the known names, and nothing in the message but
the name is read, except builds' true or false and a line's id and plain text. Edit is not among them: Tellr handles no htmlit:edit-request yet, so the host cannot press it.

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
      else if(d.cmd === 'line' && ev.origin === location.origin && typeof d.id === 'string' && typeof d.text === 'string') hostLine(d.id, d.text);
      else if(ev.origin === location.origin && typeof d.cmd === 'string' && Object.prototype.hasOwnProperty.call(HOST_PRESS, d.cmd)) hostPress(d.cmd);
      if(d.cmd === 'state') tellWhere();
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
    // The host's line editor: {cmd:'line', id, text} sets one Read aloud line or a topic's notes in
    // place, so an open presenter shows it at once. htmlit:host-where tells the host which line is on screen, after
    // the host has asked, on each move, to this deck's own origin.
    function hostLine(id, text){ if(applyLine(id, text)){ postToPresenter(); tellWhere(); } }
    function tellWhere(){
      if(!asked || exporting) return;
      var i = state.topic, b = state.builds[i], sl = slides[i], aside = sl.querySelector('.notes');
      try{ window.parent.postMessage({type:'htmlit:host-where', version:1, slideId:sl.dataset.slideId,
        title:sl.getAttribute('aria-label') || sl.dataset.slideId, build:b > maxBuild[i] ? 'settled' : b,
        sayId:sayIdFor(i, b), say:sayFor(i, b), notesId:sl.dataset.slideId + '/notes',
        notes:aside ? notesText(aside) : '', cue:cueFor(i, b)}, HOST_TARGET); }catch(e){}
    }
    document.addEventListener('htmlit:statechange', tellWhere);
    // A person's own Read aloud lines and notes, saved by Tellr in the story's deck.lines. Ids are
    // <slide id>/<build>, /settled, /whole or /notes. Every line is plain text; an empty one puts back html-it's own.
    var LINE_ID = /^([A-Za-z0-9][A-Za-z0-9_-]{0,79})\\/(\\d{1,3}|settled|whole|notes)$/, LINE_MAX = 20000, lineDefaults = {};
    function lineTarget(id){
      var m = typeof id === 'string' ? LINE_ID.exec(id) : null;
      if(!m) return null;
      var index = -1;
      for(var i = 0; i < slides.length; i++){ if(slides[i].dataset.slideId === m[1]){ index = i; break; } }
      if(index < 0) return null;
      var sl = slides[index], part = m[2];
      if(part === 'notes'){ var aside = sl.querySelector('.notes'); return aside ? {notes:true, el:aside} : null; }
      if(part === 'settled') return {el:sl, name:'data-settled-say'};
      if(part === 'whole') return {el:sl, name:'data-whole-say'};
      var b = Number(part);
      if(b > maxBuild[index]) return null;
      var step = sl.querySelector('.step[data-b="'+b+'"][data-say]') || sl.querySelector('.step[data-b="'+b+'"]');
      return step ? {el:step, name:'data-say'} : null;
    }
    function notesText(aside){
      return Array.prototype.map.call(aside.querySelectorAll('p'), function(p){ return p.textContent.trim(); })
        .filter(Boolean).join('\\n\\n');
    }
    function applyLine(id, text){
      var t = lineTarget(id);
      if(!t || typeof text !== 'string' || text.length > LINE_MAX) return false;
      if(!Object.prototype.hasOwnProperty.call(lineDefaults, id)) lineDefaults[id] = t.notes ? t.el.innerHTML : t.el.getAttribute(t.name);
      var own = !text.trim();
      if(t.notes){
        if(own){ t.el.innerHTML = lineDefaults[id]; return true; }   // html-it's own built notes, as served
        Array.prototype.forEach.call(t.el.querySelectorAll('p'), function(p){ p.parentNode.removeChild(p); });
        text.split(/\\n\\s*\\n/).forEach(function(part){
          part = part.trim();
          if(!part) return;
          var p = document.createElement('p'); p.textContent = part; t.el.appendChild(p);
        });
        return true;
      }
      if(own){ if(lineDefaults[id] === null) t.el.removeAttribute(t.name); else t.el.setAttribute(t.name, lineDefaults[id]); }
      else t.el.setAttribute(t.name, text);
      return true;
    }
    function sayIdFor(index, build){
      var sid = slides[index].dataset.slideId;
      if(build > maxBuild[index]) return sid + (BUILDS_OFF ? '/whole' : '/settled');
      return sid + '/' + build;
    }
    (function(){
      var el = document.getElementById('tellr-lines'), lines = null;
      try{ lines = el ? JSON.parse(el.textContent) : null; }catch(e){ lines = null; }
      if(!lines || typeof lines !== 'object' || Array.isArray(lines)) return;
      Object.keys(lines).forEach(function(id){ applyLine(id, lines[id]); });
    })();
    var htmlitPresenterPayload = presenterPayload;
    presenterPayload = function(){
      var p = htmlitPresenterPayload(), sl = activeSlide(), aside = sl.querySelector('.notes');
      p.sayId = sayIdFor(state.topic, state.builds[state.topic]);
      p.notesId = sl.dataset.slideId + '/notes';
      p.notesText = aside ? notesText(aside) : '';
      return p;
    };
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
