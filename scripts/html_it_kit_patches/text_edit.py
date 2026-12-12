"""Tellr's local patch to the vendored html-it 0.5.3 deck: a person's typed slide text, shown at boot and typed in place.

Why: an editor fixes a word on a slide by typing on it, the way Tellr's own slides take typing, with no model call.
Tellr stores each typed text in the story's ``deck.text`` and writes it into the built deck as the ``tellr-text`` JSON
block (src/services/htmlit_deck.py). This patch adds one self-contained block before html-it's boot lines
(``fitScale(); readHash(); render();``), in the engine's scope, so it runs before the first render():

- Ids. An element's id is ``<topic id>/<path>``: the topic id is its section's ``data-slide-id``, and the path is the
  0-based index of each element among its parent's element children, from the section's child down to the element,
  joined by ``.``. The block takes every path once, at boot, on the sections as built, and reuses it, so a node html-it
  or another patch adds later shifts no id. An id of another shape than Tellr's ``_TEXT_ID`` (depth above 16, an index
  above 999) has none, so that element is never typed in. A person's added element (box_layout.py's
  ``data-tellr-added``: a copy, a text box or a box, put in before this block takes its paths) and everything inside it
  has none, so no built element's id moves; a deleted element (``data-tellr-deleted``) is never typed in.
- Typing inside added elements (Task 16c). A text box or box root (even when empty) and a copy's part at a relative path
  that is a key of the copy's ``texts`` and has no element children are typed in like any slide text. Their marks
  (``data-tellr-text``) are dynamic, because added elements come and go after the boot map: the value is the added id,
  or ``<added id>#<path>`` for a copy's part, never a built path id. The text lives in the element's ``deck.added``
  entry (``text``, or ``texts[<path>]``), never in ``deck.text``. A commit that changes it posts no
  ``htmlit:text-edit``: it raises the page event ``tellr:added-typed`` ``{id, before, entry}``, which box_layout.py
  turns into one ``htmlit:hand-edit``. The committed text is always one valid line: a pasted control character is
  removed, and the 2000 cut is collapsed again so it never ends on a space. A text box or box committed empty stores
  ``""``; a copy part committed empty puts back its text and saves nothing. box_layout.py tells this block of each entry's change by the page event
  ``tellr:added-entry`` ``{id, entry}``.
- Boot apply, in every context (Tellr's frame, the deck on its own, an ``?embed=1`` preview, a topic preview, the
  single file on ``file://``, the export's capture). Each stored entry shows its text only where the element still
  has no element children and still holds, once collapsed, the text it was typed over (``old``). Otherwise html-it's
  own text stays, so a turn that rewrote the topic never puts the text on another element. Collapsed means
  ``s.replace(/\\s+/g, ' ').trim()``, the one whitespace rule on both sides.
- Framed in Tellr, the host's ``{cmd:'edit', value:true|false}`` (the Edit button's one switch, which box_layout.py
  hears too) or its own ``{cmd:'text-edit', value:true|false}`` turns typing on or off (refused while builds are
  on; builds turning on turns it off). Off is the state at boot and after every reload: with it off the patch acts on
  no click, key or wheel. Turning it on or off also keeps ``<body>``'s ``tellr-edit-on`` class true while this patch
  or box_layout.py is on, which edit_state.py reports to the host. With it on, each text element of the topic on screen gets an outline on hover.
  A click types in it in place (the click never reaches the deck), Enter or a click away saves, and Escape puts the
  text back. A save posts ``{type:'htmlit:text-edit', version:1, id, old, before, text}`` (``old`` is html-it's own
  text, ``before`` the text when typing began, ``text`` the new text cut at 2000, all collapsed; an empty ``text`` puts
  back html-it's own). ``{type:'htmlit:typing', version:1, on}`` brackets each typing session. ``{cmd:'text', id,
  text}`` sets one element in place (``''`` puts back html-it's own text).

Undo and redo (Task 16d): box_layout.py keeps the per-topic history (Cmd or Ctrl+Z undo, Cmd or Ctrl+Shift+Z or Ctrl+Y redo).
A commit here raises the page event ``tellr:text-step`` ``{id, old, before, text}`` for it, and a ``{cmd:'text'}``
put-back raises ``tellr:text-putback`` ``{id}`` (the topic's history goes). To undo or redo a commit box_layout.py raises
``tellr:text-undo``; this block applies it only to the text the step left, then posts the one ``htmlit:text-edit``
(an undo posts ``text`` ``''`` when it puts back html-it's own text, a redo the original message).

Never typed in: anything inside the notes, an svg, a link, a button, the toolbar, rail, dots, hint, caption bar, or
the detail and edit panels; a page number (html-it rewrites it); an element with element children (in 0.5.3 a heading
that mixes plain text and a styled run is typed in its styled run only).

Security, as host_nav.py's: a command is heard only from window.parent, only from the deck's own web origin, only as
html-it's own {type:'htmlit:host-cmd'}, only when it is state, edit, text-edit or text, and only with the typed fields it
names (value a boolean; id and text strings). The deck posts only to window.parent, to its own web origin, only after
the host's {cmd:'state'}, only when framed on http(s), and never from a ?embed=1 preview. Every text is set as plain
text (textContent), never as HTML.

Delete this patch, and its call in scripts/sync_html_it_kit.sh, once a synced html-it release types on its own slides.

Usage: python3 -I text_edit.py <kit dir>   (idempotent; exits 1 when html-it's passage changed)
"""
import pathlib
import sys

TARGET = "examples/demo-package/DEMO_DECK.html"
MARKER = "/* tellr:text_edit */"

OLD = """  fitScale();
  readHash();
  render();
"""
NEW = "  " + MARKER + r"""
  // A person's typed slide text (Tellr's tellr-text block), applied at boot in every context, and, framed in Tellr,
  // typed in place. Ids are <topic id>/<child-index path>, taken here once, on the sections as built, before the first
  // render(). Heard and posted as host_nav.py's commands are: window.parent only, this deck's origin only, and only
  // after the host's {cmd:'state'}.
  (function(){
    var root = document.documentElement;
    var TEXT_ID = /^([A-Za-z0-9][A-Za-z0-9_-]{0,79})\/(\d{1,3}(?:\.\d{1,3}){0,15})$/, TEXT_MAX = 2000;
    var NOT_TEXT = '.notes, svg, a, button, .toolbar, .rail, .dots, .hint, .captionbar, .detail-panel, .edit-panel';
    var idOf = new Map(), byId = new Map(), own = new Map(), ownRaw = new Map(), topics = new Set();
    // A person's added elements (box_layout.py): id -> its entry, and, while Edit is on, each typeable element -> {id, rel}.
    var addedMap = {}, addedRef = new Map(), beganEntry = null;
    function plainObj(v){ return !!v && typeof v === 'object' && !Array.isArray(v); }
    function collapse(s){ return String(s).replace(/\s+/g, ' ').trim(); }
    function leaf(el){ return el.children.length === 0; }
    function take(node, topic, path){
      for(var i = 0; i < node.children.length; i++){
        var el = node.children[i], p = path === '' ? String(i) : path + '.' + i, id = topic + '/' + p;
        if(!TEXT_ID.test(id)) continue;   // too deep or too wide: no id here, nor below
        if(el.hasAttribute('data-tellr-added')) continue;   // an added element (box_layout.py) has no built id; its typeable parts get a dynamic mark in mark()
        if(leaf(el)){ idOf.set(el, id); byId.set(id, el); own.set(id, collapse(el.textContent)); ownRaw.set(id, el.textContent); }
        else take(el, topic, p);
      }
    }
    Array.prototype.forEach.call(document.querySelectorAll('section.slide[data-slide-id]'), function(sec){
      var topic = sec.dataset.slideId;
      if(topics.has(topic)) return;   // a repeated topic id: the first section keeps it
      topics.add(topic);
      take(sec, topic, '');
    });
    (function(){
      var block = document.getElementById('tellr-added'), found = null;
      try{ found = block ? JSON.parse(block.textContent) : null; }catch(e){ found = null; }
      if(!plainObj(found)) return;
      Object.keys(found).forEach(function(id){
        var e = found[id];
        if(plainObj(e) && (e.kind === 'copy' || e.kind === 'text' || e.kind === 'box')) addedMap[id] = e;
      });
    })();
    // Boot apply: a stored text shows only where its element still holds the text it was typed over.
    (function(){
      var block = document.getElementById('tellr-text'), found = null;
      try{ found = block ? JSON.parse(block.textContent) : null; }catch(e){ found = null; }
      if(!found || typeof found !== 'object' || Array.isArray(found)) return;
      Object.keys(found).forEach(function(id){
        var v = found[id], el = byId.get(id);
        if(!v || typeof v !== 'object' || typeof v.old !== 'string' || typeof v.text !== 'string' || !collapse(v.text)) return;
        if(el && leaf(el) && collapse(el.textContent) === v.old) el.textContent = v.text;
      });
    })();

    var framed = window.parent !== window && !root.classList.contains('embed');
    if(!framed || !/^https?:$/.test(location.protocol)) return;
    var asked = false, on = false, marked = [], typing = null, began = '', beganRaw = '', swallow = false;
    function buildsOff(){ return document.body.classList.contains('builds-off'); }
    function post(m){
      if(!asked) return;
      try{ window.parent.postMessage(m, location.origin); }catch(e){}
    }
    function eligible(el){
      return leaf(el) && collapse(el.textContent) !== '' && !el.closest(NOT_TEXT) && !el.matches('.pnum')
        && !el.closest('[data-tellr-deleted], [data-tellr-added]');
    }
    function unmark(){ marked.forEach(function(el){ el.removeAttribute('data-tellr-text'); }); marked = []; addedRef.clear(); }
    function atPath(rootEl, path){
      var el = rootEl, steps = path === '' ? [] : path.split('.');
      for(var i = 0; i < steps.length && el; i++) el = el.children[Number(steps[i])] || null;
      return el;
    }
    // Added elements: a text box or box root, and a copy's parts named by its texts, each with a mark that is never a
    // built path id (the added id, or <added id>#<path>).
    function markAdded(sec){
      Array.prototype.forEach.call(sec.querySelectorAll('[data-tellr-added]'), function(root){
        var id = root.getAttribute('data-tellr-added'), e = addedMap[id];
        if(!e || (root.closest('[data-tellr-deleted]') && root !== typing)) return;
        function put(el, rel){
          if(el !== typing && el.closest('[data-tellr-deleted]')) return;
          el.setAttribute('data-tellr-text', rel === '' ? id : id + '#' + rel);
          addedRef.set(el, {id:id, rel:rel}); marked.push(el);
        }
        if(e.kind === 'text' || e.kind === 'box') put(root, '');
        else if(e.kind === 'copy' && plainObj(e.texts)) Object.keys(e.texts).forEach(function(k){
          var el = /^(?:|\d{1,3}(?:\.\d{1,3}){0,15})$/.test(k) ? atPath(root, k) : null;
          if(el && el.children.length === 0) put(el, k);
        });
      });
    }
    function mark(){
      unmark();
      var sec = on ? slides[state.topic] : null;
      if(!sec) return;
      Array.prototype.forEach.call(sec.querySelectorAll('*'), function(el){
        var id = idOf.get(el);
        if(id && (el === typing || eligible(el))){ el.setAttribute('data-tellr-text', id); marked.push(el); }
      });
      markAdded(sec);
    }
    var look = null;
    function addLook(){
      if(look) return;
      // An outline, never a box edge, so the layout never moves.
      look = document.createElement('style');
      look.textContent = 'html.tellr-text-on [data-tellr-text]{cursor:text}' +
        'html.tellr-text-on [data-tellr-text]:hover,html.tellr-text-on [data-tellr-text][contenteditable]' +
        '{outline:2px dashed var(--accent, #FF3621); outline-offset:3px}' +
        'html.tellr-text-on [data-tellr-text][contenteditable]{outline-style:solid; -webkit-user-select:text; user-select:text}';
      document.head.appendChild(look);
    }
    function caretAt(el, x, y){
      var r = null;
      try{
        if(document.caretPositionFromPoint){
          var at = document.caretPositionFromPoint(x, y);
          if(at && el.contains(at.offsetNode)){ r = document.createRange(); r.setStart(at.offsetNode, at.offset); r.collapse(true); }
        } else if(document.caretRangeFromPoint){
          r = document.caretRangeFromPoint(x, y);
          if(r && !el.contains(r.startContainer)) r = null;
        }
      }catch(e){ r = null; }
      if(!r){ r = document.createRange(); r.selectNodeContents(el); r.collapse(false); }
      var s = window.getSelection ? window.getSelection() : null;
      if(s){ s.removeAllRanges(); s.addRange(r); }
    }
    function begin(el, x, y){
      typing = el; beganRaw = el.textContent; began = collapse(beganRaw);
      var ref = addedRef.get(el);
      beganEntry = ref && addedMap[ref.id] ? JSON.parse(JSON.stringify(addedMap[ref.id])) : null;
      el.setAttribute('contenteditable', 'plaintext-only');
      try{ el.focus({preventScroll:true}); }catch(e){ el.focus(); }
      caretAt(el, x, y);
      post({type:'htmlit:typing', version:1, on:true});
    }
    function finish(el, edit){
      el.removeAttribute('contenteditable');
      if(document.activeElement === el) el.blur();
      if(edit) post(edit);
      post({type:'htmlit:typing', version:1, on:false});
    }
    // An added element's commit: the text goes into its entry, never into deck.text, and box_layout.py posts it. The
    // text is one valid line, or box_layout.py would drop the commit while the deck shows it: a pasted control
    // character is removed, and the 2000 cut is collapsed again, so it never ends on a space.
    function commitAdded(el, ref){
      var raw = collapse(el.textContent).replace(/[\u0000-\u001f\u007f-\u009f]/g, '');
      var n = collapse(collapse(raw).slice(0, TEXT_MAX)), e = beganEntry, copy = !!e && e.kind === 'copy', detail = null;
      if(!e || n === began || (copy && n === '')) el.textContent = beganRaw;
      else {
        var entry = JSON.parse(JSON.stringify(e));
        if(copy) entry.texts[ref.rel] = n; else entry.text = n;
        el.textContent = n;
        addedMap[ref.id] = entry;
        detail = {id:ref.id, before:e, entry:entry};
      }
      beganEntry = null;
      if(detail){
        try{ document.dispatchEvent(new CustomEvent('tellr:added-typed', {detail:detail})); }catch(x){}
      }
      finish(el, null);
    }
    // One commit per typing session: typing is cleared first, so the blur that follows commits nothing.
    function commit(){
      var el = typing;
      if(!el) return;
      typing = null;
      if(addedRef.has(el)){ commitAdded(el, addedRef.get(el)); return; }
      var id = idOf.get(el), n = collapse(el.textContent).slice(0, TEXT_MAX), edit = null;
      if(n === began) el.textContent = beganRaw;
      else {
        el.textContent = n === '' ? ownRaw.get(id) : n;
        edit = {type:'htmlit:text-edit', version:1, id:id, old:own.get(id), before:began, text:n};
      }
      finish(el, edit);
      // box_layout.py keeps the undo history (a separate patch, so a page event).
      if(edit) try{ document.dispatchEvent(new CustomEvent('tellr:text-step', {detail:{id:edit.id, old:edit.old, before:edit.before, text:edit.text}})); }catch(x){}
    }
    function revert(){
      var el = typing;
      if(!el) return;
      typing = null;
      beganEntry = null;
      el.textContent = beganRaw;
      finish(el, null);
    }
    function setOn(value){
      if(value){
        if(!asked || !buildsOff()) return;   // typing changes the whole slide, so it waits for builds off
        on = true; addLook(); root.classList.add('tellr-text-on'); document.body.classList.toggle('tellr-edit-on', root.classList.contains('tellr-text-on') || root.classList.contains('tellr-layout-on')); mark();
      } else {
        commit();
        on = false; root.classList.remove('tellr-text-on'); document.body.classList.toggle('tellr-edit-on', root.classList.contains('tellr-text-on') || root.classList.contains('tellr-layout-on')); unmark();
      }
    }
    function setText(id, text){
      try{ document.dispatchEvent(new CustomEvent('tellr:text-putback', {detail:{id:id}})); }catch(x){}
      var el = byId.get(id);
      if(!el || !leaf(el)) return;
      el.textContent = text === '' ? ownRaw.get(id) : text;
    }
    // box_layout.py's undo or redo of a text commit (its step, the page event tellr:text-undo): applied only to the text
    // the step left, then posted here, the block that posts text edits. An undo shows the step's before and posts it
    // ('' when that is html-it's own text); a redo shows the step's text again and posts the original message.
    document.addEventListener('tellr:text-undo', function(ev){
      var d = ev.detail, el = d && typeof d.id === 'string' ? byId.get(d.id) : null;
      if(!el || !leaf(el) || typeof d.old !== 'string' || typeof d.before !== 'string' || typeof d.text !== 'string') return;
      var shown = d.redo ? (d.before) : (d.text === '' ? d.old : d.text);
      if(typing || collapse(el.textContent) !== shown) return;
      var now = d.redo ? (d.text === '' ? '' : d.text) : (d.before === d.old ? '' : d.before);
      el.textContent = now === '' ? ownRaw.get(d.id) : now;
      d.ok = true;
      post(d.redo ? {type:'htmlit:text-edit', version:1, id:d.id, old:d.old, before:d.before, text:d.text}
                  : {type:'htmlit:text-edit', version:1, id:d.id, old:d.old, before:shown, text:now});
    });
    window.addEventListener('message', function(ev){
      if(ev.source !== window.parent || ev.origin !== location.origin) return;
      var d = ev.data;
      if(!d || typeof d !== 'object' || d.type !== 'htmlit:host-cmd') return;
      if(d.cmd === 'state') asked = true;
      else if(d.cmd === 'text-edit' && typeof d.value === 'boolean') setOn(d.value);
      else if(d.cmd === 'edit' && typeof d.value === 'boolean') setOn(d.value);
      else if(d.cmd === 'text' && typeof d.id === 'string' && typeof d.text === 'string' && d.text.length <= TEXT_MAX) setText(d.id, d.text);
    });
    // box_layout.py's added entries, as they change (an Add, a duplicate, a delete, a put-back).
    document.addEventListener('tellr:added-entry', function(ev){
      var d = ev.detail;
      if(!d || typeof d.id !== 'string') return;
      if(d.entry === null) delete addedMap[d.id];
      else if(plainObj(d.entry) && (d.entry.kind === 'copy' || d.entry.kind === 'text' || d.entry.kind === 'box')) addedMap[d.id] = d.entry;
      if(on && !typing) mark();
    });
    // Every render: builds turning on ends typing; a new topic commits what was typed and moves the marks.
    document.addEventListener('htmlit:statechange', function(){
      if(!on) return;
      if(!buildsOff()){ setOn(false); return; }
      if(typing && !slides[state.topic].contains(typing)) commit();
      mark();
    });
    // A press away from the element being typed in saves it; its click is swallowed unless it starts typing elsewhere.
    window.addEventListener('mousedown', function(ev){
      swallow = false;
      if(!typing || !ev.isTrusted) return;
      var t = ev.target;
      if(t && typing.contains(t)) return;   // the caret moves
      swallow = !(on && t && t.closest && t.closest('[data-tellr-text]'));
      commit();
    }, true);
    window.addEventListener('click', function(ev){
      if(!ev.isTrusted) return;
      var t = ev.target;
      if(swallow){
        swallow = false;
        if(ev.detail > 0){ ev.stopImmediatePropagation(); ev.preventDefault(); return; }
      }
      if(typing){
        if(t && typing.contains(t)){ ev.stopPropagation(); return; }   // the caret moves; the deck never sees it
        commit();
        if(!(t && t.closest && t.closest('[data-tellr-text]'))){ ev.stopImmediatePropagation(); ev.preventDefault(); return; }
      }
      var el = on && t && t.closest ? t.closest('[data-tellr-text]') : null;
      if(!el) return;
      ev.stopImmediatePropagation(); ev.preventDefault();
      begin(el, ev.clientX, ev.clientY);
    }, true);
    // While typing, every key reaches only the element: Enter saves, Escape puts the text back.
    ['keydown', 'keypress', 'keyup'].forEach(function(kind){
      window.addEventListener(kind, function(ev){
        if(!typing) return;
        ev.stopImmediatePropagation();
        if(kind !== 'keydown' || ev.isComposing) return;
        if(ev.key === 'Enter'){ ev.preventDefault(); commit(); }
        else if(ev.key === 'Escape'){ ev.preventDefault(); revert(); }
      }, true);
    });
    window.addEventListener('paste', function(ev){
      if(!typing || !typing.contains(ev.target)) return;
      ev.preventDefault();
      var text = ev.clipboardData ? ev.clipboardData.getData('text/plain') : '';
      if(text) document.execCommand('insertText', false, text);
    }, true);
    window.addEventListener('focusout', function(ev){ if(typing && ev.target === typing) commit(); }, true);
  })();
""" + OLD


def patch(root: pathlib.Path) -> list[tuple[str, str]]:
    path = pathlib.Path(root) / TARGET
    text = path.read_text(encoding="utf-8")
    if NEW in text:
        return [(str(path), "already")]
    if MARKER in text or text.count(OLD) != 1:
        raise ValueError(f"text_edit: {path}: html-it's boot passage changed, so this patch no longer matches it. "
                         "If the synced release types on its own slides, delete this patch; if not, update "
                         "text_edit.py.")
    path.write_text(text.replace(OLD, NEW), encoding="utf-8")
    return [(str(path), "patched")]


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    try:
        results = patch(pathlib.Path(sys.argv[1]))
    except (ValueError, OSError) as e:
        print(f"text_edit: {e}", file=sys.stderr)
        sys.exit(1)
    n = sum(r == "patched" for _, r in results)
    print(f"text_edit: {n} patched, {len(results) - n} already patched")
