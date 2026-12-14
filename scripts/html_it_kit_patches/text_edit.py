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

Text inside a link or a button (Task 16e) is typed like any slide text: with Edit on a click only types or selects, so
the words of a path row's button or a docs link are leaves like the rest. Typing changes only the words, never a
button's ``data-goto`` or any attribute or child element of it, and with Edit off a click still jumps or follows the
link. A typed space inside a button never presses it (its keyup default is prevented while typing), and a second click
inside a link being typed in moves the caret and never follows it.

Runs (Task 16e). In an element that has element children, each run of words beside them is its own typeable unit: a run
is a maximal sequence of consecutive text nodes (an element or a comment ends it) whose collapsed text is not empty. Its
id is ``<element id>~<k>`` (``k`` the 0-based index among that element's runs, at most 999), taken once at boot with the
element ids. A run has no element of its own, so it takes no ``data-tellr-text`` mark: hovering its words shows the
dashed outline on a fixed ``div`` on ``<body>`` (the slide's DOM never changes), and a plain click on its words types it.
While typing the run's parent is the editable element and its element children are made non-editable for the while (an
attribute taken off again, so no wrapper joins the slide); input that would reach past the run is stopped. A commit puts
back one text node holding the raw run's leading whitespace, the text, then its trailing whitespace, and an unchanged
commit, Escape or an undo puts back the exact nodes. The siblings (the icon beside a checklist row's words, a heading's
styled run) are never touched. A commit posts
the same ``htmlit:text-edit`` as a leaf, under the run's id, and is stored, put back and undone like any typed text.
A page event ``tellr:text-at`` ``{target, x, y, hit}`` lets box_layout.py ask whether a press is on a run's words.

A link's address (Task 16e). The pointed link is the built ``<a href>`` (it has a boot id, is not inside an added element
nor deleted) whose words a person last plain-clicked with Edit on; any later press that does not land on it, Edit off,
builds on and a topic change clear it. Each change of it posts ``{type:'htmlit:link', version:1, href}`` (``href`` its
current ``href`` attribute, ``null`` when cleared). The host's ``{cmd:'link', href}`` sets the pointed link's address
(``""`` puts back html-it's own): only an ``https:`` or ``http:`` address with a host, or a ``mailto:`` address, with no
whitespace or control character and at most 2000 characters is taken (``javascript:``, ``data:`` and every other scheme
are refused), the link keeps or gets ``target="_blank"`` and ``rel="noopener"``, and one ``htmlit:text-edit`` is posted
under ``<link id>@href`` (``old`` html-it's own address, ``before`` the address before, ``text`` the new one, ``""`` for
html-it's own); an unchanged address posts nothing. The address is stored and put back like typed text, shown at boot
(only where the element is still an ``<a>`` whose own ``href`` equals ``old``), and undone and redone by 16d's text steps
(a step whose id ends ``@href`` sets the attribute, never the words). A button's ``data-goto`` never changes.

Never typed in: anything inside the notes, an svg, the toolbar, rail, dots, hint, caption bar, or the detail and edit
panels; a page number (html-it rewrites it); deleted elements.

Security, as host_nav.py's: a command is heard only from window.parent, only from the deck's own web origin, only as
html-it's own {type:'htmlit:host-cmd'}, only when it is state, edit, text-edit, text or link, and only with the typed fields it
names (value a boolean; id and text strings; href a string). The deck posts only to window.parent, to its own web origin, only after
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
    var NOT_TEXT = '.notes, svg, .toolbar, .rail, .dots, .hint, .captionbar, .detail-panel, .edit-panel';
    var idOf = new Map(), byId = new Map(), own = new Map(), ownRaw = new Map(), topics = new Set();
    // Task 16e: every built element's id (a leaf's is its typed id), a link's own address, and each run's own words.
    var elId = new Map(), elById = new Map(), ownHref = new Map(), runOwn = new Map(), runById = new Map();
    var ADDRESS_MAX = 2000;
    // A person's added elements (box_layout.py): id -> its entry, and, while Edit is on, each typeable element -> {id, rel}.
    var addedMap = {}, addedRef = new Map(), beganEntry = null;
    function plainObj(v){ return !!v && typeof v === 'object' && !Array.isArray(v); }
    function collapse(s){ return String(s).replace(/\s+/g, ' ').trim(); }
    function leaf(el){ return el.children.length === 0; }
    // An element's runs: each maximal sequence of consecutive text nodes (an element or a comment ends it) whose collapsed
    // text is not empty, in order. The k-th is typed under <element id>~<k>.
    function rawOf(nodes){ return nodes.map(function(n){ return n.data; }).join(''); }
    function runsOf(el){
      var out = [], cur = null;
      for(var n = el.firstChild; n; n = n.nextSibling){
        if(n.nodeType === 3){ if(!cur){ cur = []; out.push(cur); } cur.push(n); }
        else cur = null;
      }
      return out.filter(function(r){ return collapse(rawOf(r)) !== ''; }).slice(0, 1000);
    }
    // A run's words put in place: the raw run's leading and trailing whitespace stay, and the run is one text node.
    function setRun(el, k, text, raw){
      var r = runsOf(el)[k];
      if(!r) return false;
      var was = rawOf(r), lead = /^\s*/.exec(was)[0], trail = /\s*$/.exec(was)[0];
      r[0].data = raw !== undefined ? raw : lead + text + trail;
      r.slice(1).forEach(function(n){ n.parentNode.removeChild(n); });
      return true;
    }
    function take(node, topic, path){
      for(var i = 0; i < node.children.length; i++){
        var el = node.children[i], p = path === '' ? String(i) : path + '.' + i, id = topic + '/' + p;
        if(!TEXT_ID.test(id)) continue;   // too deep or too wide: no id here, nor below
        if(el.hasAttribute('data-tellr-added')) continue;   // an added element (box_layout.py) has no built id; its typeable parts get a dynamic mark in mark()
        elId.set(el, id); elById.set(id, el);
        if(el.localName === 'a' && el.hasAttribute('href')) ownHref.set(id, el.getAttribute('href'));
        if(leaf(el)){ idOf.set(el, id); byId.set(id, el); own.set(id, collapse(el.textContent)); ownRaw.set(id, el.textContent); }
        else {
          runsOf(el).forEach(function(r, k){
            var rid = id + '~' + k, raw = rawOf(r);
            runOwn.set(rid, {own:collapse(raw), raw:raw}); runById.set(rid, {el:el, k:k});
          });
          take(el, topic, p);
        }
      }
    }
    // A link address a person may set: https: or http: with a host, or mailto:, no whitespace or control character
    // (the server's _ADDRESS, htmlit_deck.py).
    function addressOk(h){
      return typeof h === 'string' && h.length > 0 && h.length <= ADDRESS_MAX && !/[\s\u0000-\u001f\u007f-\u009f\u2028\u2029]/.test(h)
        && (/^https?:\/\/[^\s\/?#]+/.test(h) || /^mailto:\S+/.test(h));
    }
    function putHref(el, h){
      el.setAttribute('href', h); el.setAttribute('target', '_blank'); el.setAttribute('rel', 'noopener');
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
        if(/@href$/.test(id)){
          // an address: only on an <a> whose own href equals old, and only one the deck itself would take
          var a = elById.get(id.slice(0, -5));
          if(a && a.localName === 'a' && a.getAttribute('href') === v.old && addressOk(v.text)) putHref(a, v.text);
        } else if(/~\d{1,3}$/.test(id)){
          var run = runById.get(id);
          if(run && runsOf(run.el).length > run.k && collapse(rawOf(runsOf(run.el)[run.k])) === v.old) setRun(run.el, run.k, collapse(v.text));
        } else if(el && leaf(el) && collapse(el.textContent) === v.old) el.textContent = v.text;
      });
    })();

    var framed = window.parent !== window && !root.classList.contains('embed');
    if(!framed || !/^https?:$/.test(location.protocol)) return;
    var asked = false, on = false, marked = [], typing = null, began = '', beganRaw = '', swallow = false;
    // Task 16e: the run being typed (its wrapper is `typing`), the pointed link, and the hover outline of a run's words.
    var runTyping = null, pointed = null, lastLink = null, pointedTopic = -1, runHover = null;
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
    // A run under the pointer: its parent is the target, and the point lies in a client rect of the run's text.
    function baseOk(el){
      return !el.closest(NOT_TEXT) && !el.matches('.pnum') && !el.closest('[data-tellr-deleted], [data-tellr-added]');
    }
    function nodesHit(nodes, x, y){
      return nodes.some(function(n){
        var r = document.createRange(), list;
        r.selectNodeContents(n);
        list = r.getClientRects();
        for(var i = 0; i < list.length; i++){
          if(x >= list[i].left && x <= list[i].right && y >= list[i].top && y <= list[i].bottom) return true;
        }
        return false;
      });
    }
    function runAt(t, x, y){
      if(!on || !t || t.nodeType !== 1 || leaf(t) || !elId.has(t) || !baseOk(t)) return null;
      var rs = runsOf(t), id = elId.get(t);
      for(var k = 0; k < rs.length; k++){
        if(nodesHit(rs[k], x, y)) return {el:t, k:k, id:id + '~' + k, nodes:rs[k]};
      }
      return null;
    }
    // What a press or click on `t` types: a marked leaf, else a run's words.
    function textTarget(t, x, y){
      if(!on || !t || !t.closest) return null;
      var el = t.closest('[data-tellr-text]');
      if(el) return {leaf:el};
      var run = runAt(t, x, y);
      return run ? {run:run} : null;
    }
    // box_layout.py (a separate patch, so a page event) asks whether a press is on a run's words.
    document.addEventListener('tellr:text-at', function(ev){
      var d = ev.detail;
      if(d && !typing) d.hit = !!runAt(d.target, d.x, d.y);
    });
    function hideRunHover(){ if(runHover){ runHover.remove(); runHover = null; } }
    function showRunHover(run, given, solid){
      var rect = given || null;
      if(!given) run.nodes.forEach(function(n){
        var r = document.createRange(), list;
        r.selectNodeContents(n);
        list = r.getClientRects();
        for(var i = 0; i < list.length; i++){
          var q = list[i];
          rect = rect ? {left:Math.min(rect.left, q.left), top:Math.min(rect.top, q.top), right:Math.max(rect.right, q.right),
                         bottom:Math.max(rect.bottom, q.bottom)} : {left:q.left, top:q.top, right:q.right, bottom:q.bottom};
        }
      });
      if(!rect){ hideRunHover(); return; }
      if(!runHover){
        // On <body>, never in the slide: hovering changes no node of the slide.
        runHover = document.createElement('div');
        runHover.className = 'tellr-run-hover';
        runHover.setAttribute('aria-hidden', 'true');
        runHover.style.cssText = 'position:fixed; z-index:2147482996; pointer-events:none; box-sizing:border-box;'
          + ' outline:2px dashed var(--accent, #FF3621); outline-offset:3px';
        document.body.appendChild(runHover);
      }
      runHover.style.outlineStyle = solid ? 'solid' : 'dashed';
      runHover.style.left = rect.left + 'px'; runHover.style.top = rect.top + 'px';
      runHover.style.width = (rect.right - rect.left) + 'px'; runHover.style.height = (rect.bottom - rect.top) + 'px';
    }
    window.addEventListener('mousemove', function(ev){
      if(typing) return;
      if(!on || ev.buttons){ hideRunHover(); return; }
      var t = ev.target, run = t && t.nodeType === 1 && !t.closest('[data-tellr-text]') ? runAt(t, ev.clientX, ev.clientY) : null;
      if(run) showRunHover(run); else hideRunHover();
    }, true);
    window.addEventListener('mouseout', function(ev){ if(!ev.relatedTarget) hideRunHover(); }, true);
    // The pointed link (Task 16e): the built <a href> whose words a person last plain-clicked.
    function postLink(){
      var href = pointed ? pointed.el.getAttribute('href') : null;
      if(href === lastLink) return;
      lastLink = href;
      post({type:'htmlit:link', version:1, href:href});
    }
    function setPointed(el){
      var a = el && el.closest ? el.closest('a[href]') : null;
      if(a && !(elId.has(a) && ownHref.has(elId.get(a)) && !a.closest('[data-tellr-deleted], [data-tellr-added]'))) a = null;
      pointed = a ? {el:a, id:elId.get(a)} : null;
      pointedTopic = state.topic;
      postLink();
    }
    function clearPointed(){ if(pointed){ pointed = null; postLink(); } }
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
      hideRunHover();
      typing = el; beganRaw = el.textContent; began = collapse(beganRaw);
      var ref = addedRef.get(el);
      beganEntry = ref && addedMap[ref.id] ? JSON.parse(JSON.stringify(addedMap[ref.id])) : null;
      el.setAttribute('contenteditable', 'plaintext-only');
      try{ el.focus({preventScroll:true}); }catch(e){ el.focus(); }
      caretAt(el, x, y);
      setPointed(ref ? null : el);
      post({type:'htmlit:typing', version:1, on:true});
    }
    // A run is typed in place (Task 16e): its parent is the editable element and its element children are made non-editable
    // for the while (an attribute taken off again), so no wrapper joins the slide and nothing beside the words moves. The
    // run is the nodes between the two anchors (the node before it and the node after it); an input that would reach past
    // them is stopped (beforeinput), so a Backspace at its edge never deletes the icon beside it.
    function runSpan(u){
      var kids = u.el.childNodes, p = u.prev ? Array.prototype.indexOf.call(kids, u.prev) : -1,
          q = u.next ? Array.prototype.indexOf.call(kids, u.next) : kids.length;
      return {p:p, q:q, nodes:Array.prototype.slice.call(kids, p + 1, q)};
    }
    function runBox(u){
      var rect = null;
      runSpan(u).nodes.forEach(function(n){
        if(n.nodeType !== 3) return;
        var r = document.createRange(), list;
        r.selectNodeContents(n);
        list = r.getClientRects();
        for(var i = 0; i < list.length; i++){
          var q = list[i];
          rect = rect ? {left:Math.min(rect.left, q.left), top:Math.min(rect.top, q.top), right:Math.max(rect.right, q.right),
                         bottom:Math.max(rect.bottom, q.bottom)} : {left:q.left, top:q.top, right:q.right, bottom:q.bottom};
        }
      });
      return rect;
    }
    // box_layout.py (a separate patch) rings the box of a run's words, not its whole parent, with its grab band.
    document.addEventListener('tellr:typing-box', function(ev){
      var d = ev.detail;
      if(d && runTyping && d.el === typing) d.rect = runBox(runTyping);
    });
    function beginRun(run, x, y){
      hideRunHover();
      var el = run.el, raw = rawOf(run.nodes), last = run.nodes[run.nodes.length - 1];
      runTyping = {id:run.id, el:el, raw:raw, prev:run.nodes[0].previousSibling, next:last.nextSibling,
                   saved:run.nodes.map(function(n){ return n.cloneNode(false); }), kids:[]};
      Array.prototype.forEach.call(el.children, function(c){
        if(!c.hasAttribute('contenteditable')){ c.setAttribute('contenteditable', 'false'); runTyping.kids.push(c); }
      });
      typing = el; beganRaw = raw; began = collapse(raw); beganEntry = null;
      el.setAttribute('contenteditable', 'plaintext-only');
      try{ el.focus({preventScroll:true}); }catch(e){ el.focus(); }
      caretAt(el, x, y);
      setPointed(el);
      post({type:'htmlit:typing', version:1, on:true});
      runOutline();
    }
    // The open run's words are outlined (solid) on a fixed div on <body>, following them while typing.
    function runOutline(){
      if(!runTyping){ hideRunHover(); return; }
      var rect = runBox(runTyping);
      if(rect) showRunHover({nodes:[]}, rect, true); else hideRunHover();
      requestAnimationFrame(function(){ if(runTyping) runOutline(); });
    }
    // The run's own nodes go back (the exact originals, or one text node with the new words) and the attributes come off.
    function endRun(u, words){
      var span = runSpan(u), at = u.el, ref = u.next;
      span.nodes.forEach(function(n){ at.removeChild(n); });
      var nodes;
      if(words === null) nodes = u.saved;
      else {
        var lead = /^\s*/.exec(u.raw)[0], trail = /\s*$/.exec(u.raw)[0];
        nodes = [document.createTextNode(words === '' ? runOwn.get(u.id).raw : lead + words + trail)];
      }
      nodes.forEach(function(n){ at.insertBefore(n, ref); });
      u.kids.forEach(function(c){ c.removeAttribute('contenteditable'); });
      at.removeAttribute('contenteditable');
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
      if(runTyping){
        var u = runTyping, n = collapse(runSpan(u).nodes.map(function(x){ return x.nodeType === 3 ? x.data : ''; }).join('')).slice(0, TEXT_MAX), edit = null;
        runTyping = null;
        if(n === began) endRun(u, null);
        else {
          endRun(u, n);
          edit = {type:'htmlit:text-edit', version:1, id:u.id, old:runOwn.get(u.id).own, before:began, text:n};
        }
        hideRunHover();
        finish(el, edit);
        if(edit) try{ document.dispatchEvent(new CustomEvent('tellr:text-step', {detail:{id:edit.id, old:edit.old, before:edit.before, text:edit.text}})); }catch(x){}
        return;
      }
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
      if(runTyping){
        var u = runTyping;
        runTyping = null;
        endRun(u, null);
        hideRunHover();
        finish(el, null);
        return;
      }
      el.textContent = beganRaw;
      finish(el, null);
    }
    function setOn(value){
      if(value){
        if(!asked || !buildsOff()) return;   // typing changes the whole slide, so it waits for builds off
        on = true; addLook(); root.classList.add('tellr-text-on'); document.body.classList.toggle('tellr-edit-on', root.classList.contains('tellr-text-on') || root.classList.contains('tellr-layout-on')); mark();
      } else {
        commit();
        clearPointed(); hideRunHover();
        on = false; root.classList.remove('tellr-text-on'); document.body.classList.toggle('tellr-edit-on', root.classList.contains('tellr-text-on') || root.classList.contains('tellr-layout-on')); unmark();
      }
    }
    function setText(id, text){
      try{ document.dispatchEvent(new CustomEvent('tellr:text-putback', {detail:{id:id}})); }catch(x){}
      var u = unitOf(id);
      if(u) u.put(text);
    }
    // One typed thing by its id: a leaf's words, a run's words, or a link's address. get() is what it shows now (a leaf's
    // and a run's words collapsed, an address as it is); put(v) shows v, or html-it's own for ''. Null for anything else.
    function unitOf(id){
      if(typeof id !== 'string') return null;
      if(/@href$/.test(id)){
        var a = elById.get(id.slice(0, -5)), base = id.slice(0, -5);
        if(!a || a.localName !== 'a' || !ownHref.has(base)) return null;
        return {get:function(){ return a.getAttribute('href'); },
                put:function(v){ var h = v === '' ? ownHref.get(base) : v; if(v === '' || addressOk(v)) putHref(a, h); }};
      }
      if(/~\d{1,3}$/.test(id)){
        var run = runById.get(id);
        if(!run || typing === run.el) return null;   // not while its own parent is being typed in
        return {get:function(){ var r = runsOf(run.el)[run.k]; return r ? collapse(rawOf(r)) : null; },
                put:function(v){ if(v === '') setRun(run.el, run.k, '', runOwn.get(id).raw); else setRun(run.el, run.k, collapse(v)); }};
      }
      var el = byId.get(id);
      if(!el || !leaf(el)) return null;
      return {get:function(){ return collapse(el.textContent); }, put:function(v){ el.textContent = v === '' ? ownRaw.get(id) : v; }};
    }
    // The host's {cmd:'link', href}: the pointed link's address, posted as one htmlit:text-edit under <link id>@href.
    function setLink(href){
      if(!on || !pointed || typeof href !== 'string' || href.length > ADDRESS_MAX) return;
      if(href !== '' && !addressOk(href)) return;
      if(typing) commit();
      var a = pointed.el, base = pointed.id, own = ownHref.get(base), before = a.getAttribute('href');
      var next = href === '' ? own : href;
      if(next === before) return;
      putHref(a, next);
      var text = next === own ? '' : next;
      post({type:'htmlit:text-edit', version:1, id:base + '@href', old:own, before:before, text:text});
      try{ document.dispatchEvent(new CustomEvent('tellr:text-step', {detail:{id:base + '@href', old:own, before:before, text:text}})); }catch(x){}
      postLink();
    }
    // box_layout.py's undo or redo of a text commit (its step, the page event tellr:text-undo): applied only to the text
    // the step left, then posted here, the block that posts text edits. An undo shows the step's before and posts it
    // ('' when that is html-it's own text); a redo shows the step's text again and posts the original message.
    document.addEventListener('tellr:text-undo', function(ev){
      var d = ev.detail, u = d ? unitOf(d.id) : null;
      if(!u || typeof d.old !== 'string' || typeof d.before !== 'string' || typeof d.text !== 'string') return;
      var shown = d.redo ? (d.before) : (d.text === '' ? d.old : d.text);
      if(typing || u.get() !== shown) return;
      var now = d.redo ? (d.text === '' ? '' : d.text) : (d.before === d.old ? '' : d.before);
      u.put(now);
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
      else if(d.cmd === 'link' && typeof d.href === 'string') setLink(d.href);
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
      if(pointed && state.topic !== pointedTopic) clearPointed();
      if(!typing) hideRunHover();
      mark();
    });
    // A press away from the element being typed in saves it; its click is swallowed unless it starts typing elsewhere.
    window.addEventListener('mousedown', function(ev){
      swallow = false;
      if(!ev.isTrusted) return;
      var t = ev.target;
      // a press that does not land on the pointed link clears it
      if(pointed && !(t && pointed.el.contains(t))) clearPointed();
      if(!typing) return;
      if(t && typing.contains(t) && !(runTyping && t !== typing)) return;   // the caret moves
      commit();
      swallow = !textTarget(t, ev.clientX, ev.clientY);
    }, true);
    window.addEventListener('click', function(ev){
      if(!ev.isTrusted) return;
      var t = ev.target;
      if(swallow){
        swallow = false;
        if(ev.detail > 0){ ev.stopImmediatePropagation(); ev.preventDefault(); return; }
      }
      if(typing){
        // the caret moves; the deck never sees it, and a link being typed in is never followed
        if(t && typing.contains(t) && !(runTyping && t !== typing)){ ev.stopPropagation(); ev.preventDefault(); return; }
        commit();
        if(!textTarget(t, ev.clientX, ev.clientY)){ ev.stopImmediatePropagation(); ev.preventDefault(); return; }
      }
      var hit = textTarget(t, ev.clientX, ev.clientY);
      if(!hit) return;
      ev.stopImmediatePropagation(); ev.preventDefault();
      if(hit.run) beginRun(hit.run, ev.clientX, ev.clientY); else begin(hit.leaf, ev.clientX, ev.clientY);
    }, true);
    // While typing, every key reaches only the element: Enter saves, Escape puts the text back.
    ['keydown', 'keypress', 'keyup'].forEach(function(kind){
      window.addEventListener(kind, function(ev){
        if(!typing) return;
        ev.stopImmediatePropagation();
        // a typed space inside a button must not press it (Chrome activates a button on the space's keyup)
        if(kind === 'keyup' && ev.key === ' ') ev.preventDefault();
        if(kind !== 'keydown' || ev.isComposing) return;
        if(ev.key === 'Enter'){ ev.preventDefault(); commit(); }
        else if(ev.key === 'Escape'){ ev.preventDefault(); revert(); }
      }, true);
    });
    // An input that would reach past the run being typed in (into the icon beside it) is stopped. Chrome gives no target
    // ranges for a plaintext-only host, so the selection decides: it must lie in the run, and a delete at the run's edge
    // that would take the element beside it is refused.
    // A selection boundary inside the run being typed in: between its two anchors, in the run's own text nodes.
    function inRun(u, node, off){
      var kids = u.el.childNodes, p = u.prev ? Array.prototype.indexOf.call(kids, u.prev) : -1,
          q = u.next ? Array.prototype.indexOf.call(kids, u.next) : kids.length, i;
      if(!node) return false;
      if(node === u.el) return off > p && off <= q;
      i = Array.prototype.indexOf.call(kids, node);
      return node.nodeType === 3 && node.parentNode === u.el && i > p && i < q;
    }
    window.addEventListener('beforeinput', function(ev){
      if(!runTyping || ev.target !== typing) return;
      if(ev.inputType === 'historyUndo' || ev.inputType === 'historyRedo') return;
      var u = runTyping, kids = u.el.childNodes, p = u.prev ? Array.prototype.indexOf.call(kids, u.prev) : -1,
          q = u.next ? Array.prototype.indexOf.call(kids, u.next) : kids.length;
      var ranges = ev.getTargetRanges ? ev.getTargetRanges() : [], sel = window.getSelection();
      function idx(n){ return Array.prototype.indexOf.call(kids, n); }
      function ok(node, off){ return inRun(u, node, off); }
      function atStart(node, off){ return node === u.el ? off <= p + 1 : (node.nodeType === 3 && idx(node) === p + 1 && off === 0); }
      function atEnd(node, off){ return node === u.el ? off >= q : (node.nodeType === 3 && idx(node) === q - 1 && off === node.data.length); }
      var bad = false;
      if(ranges.length) bad = !ranges.every(function(r){ return ok(r.startContainer, r.startOffset) && ok(r.endContainer, r.endOffset); });
      else if(!sel || !sel.rangeCount || !sel.anchorNode || !sel.focusNode) bad = true;
      else {
        bad = !(ok(sel.anchorNode, sel.anchorOffset) && ok(sel.focusNode, sel.focusOffset));
        if(!bad && sel.isCollapsed && /^delete/.test(ev.inputType)){
          if(/Backward$/.test(ev.inputType) && atStart(sel.anchorNode, sel.anchorOffset)) bad = true;
          if(/Forward$/.test(ev.inputType) && atEnd(sel.anchorNode, sel.anchorOffset)) bad = true;
        }
      }
      if(bad) ev.preventDefault();
    }, true);
    window.addEventListener('paste', function(ev){
      if(!typing || !typing.contains(ev.target)) return;
      ev.preventDefault();
      var text = ev.clipboardData ? ev.clipboardData.getData('text/plain') : '';
      if(!text) return;
      if(runTyping){
        // A run's paste is put in by hand: execCommand fires no beforeinput, so it would pass the guard above and could
        // replace the element beside the run. A selection that reaches past the run is refused.
        var u = runTyping, sel = window.getSelection();
        if(!sel || !sel.rangeCount || !inRun(u, sel.anchorNode, sel.anchorOffset) || !inRun(u, sel.focusNode, sel.focusOffset)) return;
        var r = sel.getRangeAt(0), t = document.createTextNode(text);
        r.deleteContents(); r.insertNode(t); r.setStartAfter(t); r.collapse(true);
        sel.removeAllRanges(); sel.addRange(r);
        return;
      }
      document.execCommand('insertText', false, text);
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
