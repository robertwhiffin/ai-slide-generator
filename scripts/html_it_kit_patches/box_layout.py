"""Tellr's local patch to the vendored html-it 0.5.3 deck: a person's hand layout, shown at boot and made by hand, at
the level of Tellr's own slides (#406): select anything, multi-select, move, resize, nudge and snap.

Why: an editor moves a row inside a card, lines two cards up, or makes a box taller by hand, the way Tellr's own slides
take a hand layout, with no model call. Tellr stores each element's layout in the story's ``deck.layout`` and writes it
into the built deck as the ``tellr-layout`` JSON block (src/services/htmlit_deck.py). This patch adds one
self-contained block before html-it's ``window.HTMLIT_DECK=`` line, in the engine's scope, so it runs before
text_edit.py's block and the first render():

- Ids. Task 8's format: ``<topic id>/<path>``, the topic id the section's ``data-slide-id`` (the first section wins on a
  repeat), the path the 0-based index of each element among its parent's element children, from the section's child
  down, joined by ``.``. Every element gets one, taken once, at boot, on the sections as built, and reused, so a node
  added later shifts no id. An id of another shape than Tellr's ``_TEXT_ID`` has none.
- Selectable (#406's ``pointing.ts`` rule, Task 16a): an element with an id, inside a section and not the section
  itself, not inside the notes or the deck's controls and panels (``.notes``, ``.toolbar``, ``.rail``, ``.dots``,
  ``.hint``, ``.captionbar``, ``.detail-panel``, ``.edit-panel``), whose tag is not one of #406's inline tags (``INLINE``
  in inlineEdit.ts: a, span, strong and the like) nor script, style, template, noscript or br, and with no ``<svg>``
  ancestor (the ``<svg>`` itself is selectable). Buttons are selectable. The element's look plays no part, so a row
  inside a card with no fill or border of its own is selectable, and boot apply decides the same way in every context.
- Values. ``translate`` is ``"<x>px <y>px"``, ``width`` and ``height`` ``"<n>px"``: whole canvas px, canonical, the
  translate within +-1360 by +-765, a width of 8 to 1360 and a height of 8 to 765 (the server's rules).
- Boot apply, in every context (Tellr's frame, the deck on its own, an ``?embed=1`` preview, the presenter's previews, a
  topic preview, the single file on ``file://``, the export's capture): each stored entry whose element is still
  selectable gets its valid properties with ``style.setProperty``; anything else is skipped, so a turn that reshaped the
  topic never moves another element.
- A size on a flex item: html-it's cards grow with their row (``flex:1 1 0``), so while the size on the parent's main
  axis is set the patch also sets ``flex: none`` (derived, never stored or posted) and removes it when that size goes.

Framed in Tellr, the host's ``{cmd:'edit', value:true|false}`` (the Edit button's one switch, which text_edit.py hears
too) or its own ``{cmd:'layout-edit', value:true|false}`` turns layout editing on or off. Off is the state at boot and
after every reload: with it off the patch acts on no click, key or wheel. Turning it on or off also keeps ``<body>``'s
``tellr-edit-on`` class true while this patch or text_edit.py is on, which edit_state.py reports to the host (refused
while builds are on; builds turning on turns it off). With it on (#406's ``layoutBridge.ts`` rules):

- Every selectable of the topic on screen carries ``data-tellr-box`` (it can be grabbed, with a move cursor); only the
  innermost one under the pointer shows a dashed hover outline. Selected elements carry ``data-tellr-selected`` and a
  solid outline (outlines, never box edges, so nothing moves).
- A plain click selects the innermost selectable under it, alone. On slide text (``[data-tellr-text]``) the click still
  types (text_edit.py) and the selection is left unarmed; anywhere else it is armed, and the click never reaches
  html-it. Cmd, Ctrl or Shift and a click toggle an element in or out of the selection, type nothing, never move and arm
  it. Inside the text being typed a press is the browser's (Shift extends the text selection); Cmd or Ctrl there saves
  the typing first, then toggles. With Edit on, a Ctrl-held context menu is suppressed.
- A press with no selectable under it (the slide's own area, the space around the canvas) that moves past 4 screen px
  draws a marquee; its release selects (with a modifier: adds) the outermost selectables wholly inside it. A plain click
  there clears the selection and still reaches html-it.
- The selection holds at most 20 elements. A click or a marquee that would make it larger leaves it as it was and posts
  ``{type:'htmlit:select-limit', version:1}``.
- A drag past 4 screen px on a selected element (or inside one) moves the whole selection together; on another element
  it moves that element alone. Each moved element gets its own ``translate`` (the pointer's offset over the element's
  own screen px per canvas px), the moving elements' union clamped inside the 1360x765 canvas (``.deck``; the deck's
  ``--fit`` is only a fallback scale). Of two selected elements, one inside the other, only the outer one moves.
- A single armed selection shows #406's eight resize handles (``div.tellr-layout-handle[data-handle]``, nw n ne e se s
  sw w) on ``<body>``, outside every section. The dragged edge or corner follows the pointer and the opposite edge stays
  where it was on screen, which takes a ``translate`` too. A corner keeps the proportions of an img, svg or canvas.
  Never below 24 by 16 canvas px (or the size at the press), never past the canvas.
- With an armed selection and no typing, the arrow keys move it 1 canvas px (10 with Shift) and never page; a burst is
  one post 600 ms after the last key, posted at once by a new press, Escape or editing turning off. With nothing
  selected, or an unarmed selection, the arrows page as before.
- A move or a resize snaps within 6 canvas px to the canvas's edges and centre and to the edges and centres of the
  topic's other selectables (never its own ancestors or descendants), with a 1 screen px pink (#ec4899)
  ``div.tellr-layout-guide`` on ``<body>``; Alt turns snapping off. Nudges and marquees never snap.
- Escape during a move, resize or marquee puts everything back as at the press; with a selection it clears it.
  Edit off, builds on and a topic change clear the selection, the handles and the guides.
- A gesture that changed one element posts ``{type:'htmlit:layout-edit', version:1, id, before, styles}`` (each
  ``null`` when it holds none of the three); one that changed 2 to 20 posts ``{type:'htmlit:layout-edits', version:1,
  items:[{id, before, styles}, ...]}``. A gesture that changed nothing posts nothing. ``{cmd:'layout', id, styles}`` sets
  one element's layout in place (``null`` clears it).

Security, as host_nav.py's: a command is heard only from window.parent, only from the deck's own web origin, only as
html-it's own host command type, only when it is state, edit, layout-edit or layout, and only with the typed fields it
names (value a boolean; id a string, only looked up; styles null or a plain object, of which only the three properties
with valid values are ever set). The deck posts only to window.parent, to its own web origin, only after the host's
state ask, only when framed on http(s), and never from a ?embed=1 preview. Nothing is ever added inside a section.

Delete this patch, and its call in scripts/sync_html_it_kit.sh, once a synced html-it release lays out its own slides by
hand.

Usage: python3 -I box_layout.py <kit dir>   (idempotent; exits 1 when html-it's passage changed)
"""
import pathlib
import sys

TARGET = "examples/demo-package/DEMO_DECK.html"
MARKER = "/* tellr:box_layout */"

OLD = "  window.HTMLIT_DECK={getState:function(){return clone(publicState());},"
NEW = "  " + MARKER + r"""
  // A person's hand layout (Tellr's tellr-layout block), applied at boot in every context, and, framed in Tellr, made by
  // hand at #406's level: select anything, multi-select, move, resize, nudge and snap. Ids are <topic id>/<child-index
  // path>, taken here once, on the sections as built, before the first render(). Heard and posted as host_nav.py's
  // commands are: window.parent only, this deck's origin only, and only after the host's state ask. Nothing is ever
  // added inside a section.
  (function(){
    var root = document.documentElement;
    var BOX_ID = /^([A-Za-z0-9][A-Za-z0-9_-]{0,79})\/(\d{1,3}(?:\.\d{1,3}){0,15})$/;
    var TRANSLATE = /^(0|-?[1-9][0-9]{0,3})px (0|-?[1-9][0-9]{0,3})px$/, SIZE = /^([1-9][0-9]{0,3})px$/;
    var PROPS = ['translate', 'width', 'height'], CANVAS_W = 1360, CANVAS_H = 765;
    // #406's INLINE set (inlineEdit.ts) and the tags its pointing.ts never points at: never selected.
    var NOT_TAGS = ('a abbr b bdi bdo br cite code data del dfn em font i ins kbd label mark q s samp small span'
      + ' strong sub sup time u var wbr script style template noscript').split(' ');
    var NOT_IN = '.notes, .toolbar, .rail, .dots, .hint, .captionbar, .detail-panel, .edit-panel';
    var MAX_SELECTED = 20, NUDGE_IDLE_MS = 600, SNAP = 6, MIN_W = 24, MIN_H = 16, DRAG_PX = 4;
    var HANDLES = ['nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w'];
    var CURSORS = {nw:'nwse-resize', se:'nwse-resize', ne:'nesw-resize', sw:'nesw-resize', n:'ns-resize', s:'ns-resize',
                   e:'ew-resize', w:'ew-resize'};
    var ARROWS = {'ArrowLeft':[-1, 0], 'ArrowRight':[1, 0], 'ArrowUp':[0, -1], 'ArrowDown':[0, 1]};
    var idOf = new Map(), byId = new Map(), topics = new Set(), current = new Map(), flexed = new Set();
    function take(node, topic, path){
      for(var i = 0; i < node.children.length; i++){
        var el = node.children[i], p = path === '' ? String(i) : path + '.' + i, id = topic + '/' + p;
        if(!BOX_ID.test(id)) continue;   // too deep or too wide: no id here, nor below
        idOf.set(el, id); byId.set(id, el);
        take(el, topic, p);
      }
    }
    Array.prototype.forEach.call(document.querySelectorAll('section.slide[data-slide-id]'), function(sec){
      var topic = sec.dataset.slideId;
      if(topics.has(topic)) return;   // a repeated topic id: the first section keeps it
      topics.add(topic);
      take(sec, topic, '');
    });
    // #406's rule: anything with an id that is not inline, not in the deck's controls or notes, not inside an svg.
    function selectable(el){
      if(!el || el.nodeType !== 1 || !idOf.has(el)) return false;
      if(NOT_TAGS.indexOf(el.localName) >= 0 || el.closest(NOT_IN)) return false;
      return !(el.parentElement && el.parentElement.closest('svg'));
    }
    function valid(prop, v){
      if(PROPS.indexOf(prop) < 0 || typeof v !== 'string') return false;
      var m = (prop === 'translate' ? TRANSLATE : SIZE).exec(v);
      if(!m) return false;
      if(prop === 'translate') return Math.abs(Number(m[1])) <= CANVAS_W && Math.abs(Number(m[2])) <= CANVAS_H;
      return Number(m[1]) >= 8 && Number(m[1]) <= (prop === 'width' ? CANVAS_W : CANVAS_H);
    }
    // The three properties with valid values, or null when none.
    function clean(styles){
      var out = {}, any = false;
      if(styles && typeof styles === 'object' && !Array.isArray(styles)){
        PROPS.forEach(function(p){
          if(Object.prototype.hasOwnProperty.call(styles, p) && valid(p, styles[p])){ out[p] = styles[p]; any = true; }
        });
      }
      return any ? out : null;
    }
    // A card that grows with its flex row shows a hand size on the row's main axis only with flex: none.
    function mainAxis(el){
      var parent = el.parentElement, cs = parent ? getComputedStyle(parent) : null;
      if(!cs || !/^(inline-)?flex$/.test(cs.display)) return null;
      return /^column/.test(cs.flexDirection) ? 'height' : 'width';
    }
    function fitFlex(el){
      var main = mainAxis(el);
      if(main && el.style.getPropertyValue(main) !== ''){ el.style.setProperty('flex', 'none'); flexed.add(el); }
      else if(flexed.has(el)){ el.style.removeProperty('flex'); flexed.delete(el); }
    }
    function apply(el, styles){
      var s = clean(styles);
      PROPS.forEach(function(p){ el.style.removeProperty(p); });
      if(s){ PROPS.forEach(function(p){ if(s[p]) el.style.setProperty(p, s[p]); }); current.set(el, s); }
      else current.delete(el);
      fitFlex(el);
    }
    // Boot apply: a stored layout shows only where its element is still selectable.
    (function(){
      var block = document.getElementById('tellr-layout'), found = null;
      try{ found = block ? JSON.parse(block.textContent) : null; }catch(e){ found = null; }
      if(!found || typeof found !== 'object' || Array.isArray(found)) return;
      Object.keys(found).forEach(function(id){
        var v = found[id], el = byId.get(id);
        if(!v || typeof v !== 'object' || Array.isArray(v) || !clean(v) || !selectable(el)) return;
        apply(el, v);
      });
    })();

    var framed = window.parent !== window && !root.classList.contains('embed');
    if(!framed || !/^https?:$/.test(location.protocol)) return;
    var asked = false, on = false, marked = [], sel = [], armed = false, shownTopic = -1;
    var handles = [], guides = [], raf = 0, press = null, swallow = false, hover = null, look = null, nudge = null;
    function buildsOff(){ return document.body.classList.contains('builds-off'); }
    function post(m){
      if(!asked) return;
      try{ window.parent.postMessage(m, location.origin); }catch(e){}
    }
    function copyOf(s){ return s ? JSON.parse(JSON.stringify(s)) : null; }
    function stylesOf(el){ return copyOf(current.get(el)); }
    function norm(s){
      var o = {};
      PROPS.forEach(function(p){ if(s && s[p] && !(p === 'translate' && s[p] === '0px 0px')) o[p] = s[p]; });
      return JSON.stringify(o);
    }
    function deckEl(){ return document.querySelector('.deck'); }
    function canvasRect(){ var d = deckEl(); return d ? d.getBoundingClientRect() : null; }
    function fit(){
      var d = deckEl(), f = d ? parseFloat(getComputedStyle(d).getPropertyValue('--fit')) : NaN;
      return f > 0 ? f : 1;
    }
    function activeSection(){ return slides[state.topic] || null; }
    function typingEl(){ var at = document.activeElement; return at && at.isContentEditable ? at : null; }
    // The innermost selectable of the topic on screen that holds the press target (the target itself included).
    function innermost(t){
      var sec = activeSection();
      if(!sec || !t || t.nodeType !== 1 || !sec.contains(t)) return null;
      for(var e = t; e && e !== sec; e = e.parentElement) if(selectable(e)) return e;
      return null;
    }
    // No selectable under the press: the topic's own area, or the space around the canvas (never a control or panel).
    function background(t){
      if(!t || t.nodeType !== 1) return false;
      if(t === activeSection()) return true;
      if(t.closest('section.slide')) return false;
      return !t.closest(NOT_IN + ', .tellr-layout-handle, .export-status, .print-wrap, button, a, input, select, textarea');
    }
    function outermost(list){
      return list.filter(function(el){ return !list.some(function(o){ return o !== el && o.contains(el); }); });
    }
    function rectOf(el){ var r = el.getBoundingClientRect(); return {left:r.left, top:r.top, right:r.right, bottom:r.bottom}; }
    function union(list){
      var u = null;
      list.forEach(function(el){
        var r = rectOf(el);
        u = u ? {left:Math.min(u.left, r.left), top:Math.min(u.top, r.top), right:Math.max(u.right, r.right),
                 bottom:Math.max(u.bottom, r.bottom)} : r;
      });
      return u;
    }
    function translateOf(el){
      var s = current.get(el), m = s && s.translate ? TRANSLATE.exec(s.translate) : null;
      return m ? [Number(m[1]), Number(m[2])] : [0, 0];
    }
    function inlineOf(el){
      var o = {};
      PROPS.concat(['flex']).forEach(function(p){ o[p] = [el.style.getPropertyValue(p), el.style.getPropertyPriority(p)]; });
      return o;
    }
    function putInline(el, p, saved){
      if(saved[0] === '') el.style.removeProperty(p); else el.style.setProperty(p, saved[0], saved[1]);
    }
    // Screen px per canvas px of the element's own translate (the deck's --fit, the settled stage's scale, a topic's
    // zoom): one write and one read, put back at once.
    function kOf(el){
      var t = translateOf(el), saved = [el.style.getPropertyValue('translate'), el.style.getPropertyPriority('translate')];
      var r0 = el.getBoundingClientRect();
      el.style.setProperty('translate', (t[0] + 100) + 'px ' + t[1] + 'px');
      var r1 = el.getBoundingClientRect();
      putInline(el, 'translate', saved);
      var k = (r1.left - r0.left) / 100;
      return k > 0.01 ? k : fit();
    }
    function snapshot(el){
      var t = translateOf(el), cs = getComputedStyle(el);
      return {el:el, id:idOf.get(el), before:stylesOf(el), inline:inlineOf(el), flexed:flexed.has(el), tx:t[0], ty:t[1],
              w:parseFloat(cs.width) || 0, h:parseFloat(cs.height) || 0, rect:rectOf(el), k:kOf(el)};
    }
    // Back exactly as at the press.
    function restore(it){
      Object.keys(it.inline).forEach(function(k){ putInline(it.el, k, it.inline[k]); });
      if(it.flexed) flexed.add(it.el); else flexed.delete(it.el);
    }
    function clamp(v, lo, hi){ return Math.min(Math.max(v, lo), hi); }
    function whole(v, limit){ return clamp(v, -limit, limit) || 0; }   // || 0: never -0
    function withTranslate(s, x, y){
      if(x === 0 && y === 0) delete s.translate; else s.translate = x + 'px ' + y + 'px';
      return s;
    }
    function live(el, s){
      PROPS.forEach(function(q){ if(s[q]) el.style.setProperty(q, s[q]); else el.style.removeProperty(q); });
      fitFlex(el);
    }
    // One post per gesture: Task 9's single edit for one element, one batch for 2 to 20.
    function postItems(items){
      if(items.length === 1){
        var it = items[0];
        post({type:'htmlit:layout-edit', version:1, id:it.id, before:it.before, styles:it.styles});
      } else if(items.length > 1) post({type:'htmlit:layout-edits', version:1, items:items});
    }
    function addLook(){
      if(look) return;
      // Outlines, never box edges, so the layout never moves while an element is shown as movable or selected.
      look = document.createElement('style');
      look.textContent = 'html.tellr-layout-on [data-tellr-box]{cursor:move}' +
        'html.tellr-layout-on [data-tellr-hover]{outline:2px dashed var(--accent, #FF3621); outline-offset:2px}' +
        'html.tellr-layout-on [data-tellr-selected]{outline:2px solid var(--accent, #FF3621); outline-offset:2px}' +
        'html.tellr-layout-drag, html.tellr-layout-drag *{-webkit-user-select:none; user-select:none}' +
        '.tellr-layout-handle{position:fixed; z-index:2147483000; width:10px; height:10px; margin:-5px 0 0 -5px;' +
        ' box-sizing:border-box; background:#fff; box-shadow:0 0 0 2px var(--accent, #FF3621), 0 1px 4px rgba(0,0,0,.35)}' +
        '.tellr-layout-guide{position:fixed; z-index:2147482999; pointer-events:none; background:#ec4899}' +
        '.tellr-layout-marquee{position:fixed; z-index:2147482998; pointer-events:none;' +
        ' background:rgba(236,72,153,.08); outline:1px solid #ec4899}';
      document.head.appendChild(look);
    }
    function unmark(){ marked.forEach(function(el){ el.removeAttribute('data-tellr-box'); }); marked = []; }
    function mark(){
      unmark();
      var sec = on ? activeSection() : null;
      if(!sec) return;
      Array.prototype.forEach.call(sec.querySelectorAll('*'), function(el){
        if(selectable(el)){ el.setAttribute('data-tellr-box', ''); marked.push(el); }
      });
    }
    function setHover(el){
      if(hover === el) return;
      if(hover) hover.removeAttribute('data-tellr-hover');
      hover = el || null;
      if(hover) hover.setAttribute('data-tellr-hover', '');
    }
    // The selection, and the eight handles of a single armed one (on <body>, outside every section, following it).
    function handleTarget(){
      if(sel.length !== 1 || !armed) return null;
      var r = sel[0].getBoundingClientRect();
      return r.width > 0 && r.height > 0 ? sel[0] : null;
    }
    function hideHandles(){
      handles.forEach(function(h){ h.remove(); });
      handles = [];
      if(raf){ cancelAnimationFrame(raf); raf = 0; }
    }
    function place(){
      var el = handleTarget();
      if(!el){ hideHandles(); return; }
      var r = el.getBoundingClientRect();
      handles.forEach(function(h){
        var n = h.getAttribute('data-handle');
        h.style.left = (n.indexOf('w') >= 0 ? r.left : n.indexOf('e') >= 0 ? r.right : (r.left + r.right) / 2) + 'px';
        h.style.top = (n.indexOf('n') >= 0 ? r.top : n.indexOf('s') >= 0 ? r.bottom : (r.top + r.bottom) / 2) + 'px';
      });
    }
    function track(){
      raf = 0;
      if(!handles.length) return;
      place();
      if(handles.length) raf = requestAnimationFrame(track);
    }
    function showHandles(){
      if(!handleTarget()){ hideHandles(); return; }
      if(!handles.length){
        HANDLES.forEach(function(name){
          var h = document.createElement('div');
          h.className = 'tellr-layout-handle';
          h.setAttribute('data-handle', name);
          h.setAttribute('aria-hidden', 'true');
          h.style.cursor = CURSORS[name];
          document.body.appendChild(h);
          handles.push(h);
        });
      }
      place();
      if(!raf) raf = requestAnimationFrame(track);
    }
    function setSelection(list, arm){
      Array.prototype.forEach.call(document.querySelectorAll('[data-tellr-selected]'), function(el){
        if(list.indexOf(el) < 0) el.removeAttribute('data-tellr-selected');
      });
      sel = list.slice();
      armed = !!arm && sel.length > 0;
      sel.forEach(function(el){ el.setAttribute('data-tellr-selected', ''); });
      showHandles();
    }
    function clearSelection(){ flushNudge(); setSelection([], false); }
    // Cmd, Ctrl or Shift and a click: in or out, never past the cap.
    function toggle(el){
      var at = sel.indexOf(el);
      if(at >= 0){ setSelection(sel.slice(0, at).concat(sel.slice(at + 1)), true); return; }
      if(sel.length >= MAX_SELECTED){ post({type:'htmlit:select-limit', version:1}); return; }
      setSelection(sel.concat([el]), true);
    }
    // Snapping: the canvas's edges and centre, and the edges and centres of the topic's other selectables that have a
    // box, never a moving element, its ancestors or its descendants.
    function snapTargets(moving){
      var c = canvasRect(), xs = [], ys = [], sec = activeSection();
      if(c){ xs.push(c.left, (c.left + c.right) / 2, c.right); ys.push(c.top, (c.top + c.bottom) / 2, c.bottom); }
      if(sec) Array.prototype.forEach.call(sec.querySelectorAll('*'), function(el){
        if(!selectable(el) || !el.getClientRects().length) return;
        if(moving.some(function(m){ return m.contains(el) || el.contains(m); })) return;
        var r = el.getBoundingClientRect();
        xs.push(r.left, (r.left + r.right) / 2, r.right);
        ys.push(r.top, (r.top + r.bottom) / 2, r.bottom);
      });
      return {x:xs, y:ys};
    }
    function snapAxis(cands, targets, within){
      var best = null;
      cands.forEach(function(c){
        targets.forEach(function(t){
          var d = t - c;
          if(Math.abs(d) <= within && (!best || Math.abs(d) < Math.abs(best.d))) best = {d:d, t:t};
        });
      });
      return best;
    }
    function hideGuides(){ guides.forEach(function(g){ g.remove(); }); guides = []; }
    function showGuides(gx, gy){
      hideGuides();
      var c = canvasRect();
      if(!c) return;
      [[gx, true], [gy, false]].forEach(function(g){
        if(g[0] === null) return;
        var d = document.createElement('div');
        d.className = 'tellr-layout-guide';
        d.setAttribute('aria-hidden', 'true');
        if(g[1]){ d.style.left = (g[0] - 0.5) + 'px'; d.style.top = c.top + 'px'; d.style.width = '1px'; d.style.height = (c.bottom - c.top) + 'px'; }
        else { d.style.left = c.left + 'px'; d.style.top = (g[0] - 0.5) + 'px'; d.style.width = (c.right - c.left) + 'px'; d.style.height = '1px'; }
        document.body.appendChild(d);
        guides.push(d);
      });
    }
    // A box already outside the canvas is never pushed further out, nor pulled in by a move that does not ask.
    function room(lo, hi){ return [Math.min(lo, 0), Math.max(hi, 0)]; }
    // A move: one screen offset for the whole union (snapped, then clamped), each element's own whole canvas px.
    function moveStep(p, dx, dy, free){
      var u = p.union, c = p.canvas, k = p.k, gx = null, gy = null;
      if(!free){
        var sx = snapAxis([u.left + dx, (u.left + u.right) / 2 + dx, u.right + dx], p.targets.x, SNAP * k);
        var sy = snapAxis([u.top + dy, (u.top + u.bottom) / 2 + dy, u.bottom + dy], p.targets.y, SNAP * k);
        if(sx){ dx += sx.d; gx = sx.t; }
        if(sy){ dy += sy.d; gy = sy.t; }
      }
      var rx = c ? room(c.left - u.left, c.right - u.right) : null, ry = c ? room(c.top - u.top, c.bottom - u.bottom) : null;
      if(c){
        var cx = clamp(dx, rx[0], rx[1]), cy = clamp(dy, ry[0], ry[1]);
        if(cx !== dx) gx = null;
        if(cy !== dy) gy = null;
        dx = cx; dy = cy;
      }
      p.last = p.items.map(function(it){
        var x = Math.round(it.tx + dx / it.k), y = Math.round(it.ty + dy / it.k);
        if(c){
          x = clamp(x, it.tx + Math.ceil(rx[0] / it.k), it.tx + Math.floor(rx[1] / it.k));
          y = clamp(y, it.ty + Math.ceil(ry[0] / it.k), it.ty + Math.floor(ry[1] / it.k));
        }
        return withTranslate(copyOf(it.before) || {}, whole(x, CANVAS_W), whole(y, CANVAS_H));
      });
      p.items.forEach(function(it, i){ live(it.el, p.last[i]); });
      showGuides(gx, gy);
    }
    function keepsRatio(el){
      if(/^(img|svg|canvas)$/.test(el.localName)) return true;
      return el.children.length === 1 && el.children[0].localName === 'canvas';
    }
    // A resize: the dragged edges follow the pointer (snapped, then kept inside the canvas), and the opposite edges stay
    // where they were on screen, by a translate read back once after the size is written.
    function resizeStep(p, dx, dy, free){
      var it = p.item, n = p.handle, r = it.rect, c = p.canvas, k = it.k, gx = null, gy = null;
      var east = n.indexOf('e') >= 0, west = n.indexOf('w') >= 0, south = n.indexOf('s') >= 0, north = n.indexOf('n') >= 0;
      var w = it.w, h = it.h, maxW = CANVAS_W, maxH = CANVAS_H;
      if(east || west){
        var ex = (east ? r.right : r.left) + dx;
        if(!free){ var sx = snapAxis([ex], p.targets.x, SNAP * k); if(sx){ ex += sx.d; gx = sx.t; } }
        if(c){
          var lim = east ? Math.max(c.right, r.right) : Math.min(c.left, r.left);
          if(east ? ex > lim : ex < lim){ ex = lim; gx = null; }
          maxW = Math.min(maxW, Math.floor(it.w + (east ? lim - r.right : r.left - lim) / k + 1e-6));
        }
        w = it.w + (east ? ex - r.right : r.left - ex) / k;
      }
      if(south || north){
        var ey = (south ? r.bottom : r.top) + dy;
        if(!free){ var sy = snapAxis([ey], p.targets.y, SNAP * k); if(sy){ ey += sy.d; gy = sy.t; } }
        if(c){
          var limy = south ? Math.max(c.bottom, r.bottom) : Math.min(c.top, r.top);
          if(south ? ey > limy : ey < limy){ ey = limy; gy = null; }
          maxH = Math.min(maxH, Math.floor(it.h + (south ? limy - r.bottom : r.top - limy) / k + 1e-6));
        }
        h = it.h + (south ? ey - r.bottom : r.top - ey) / k;
      }
      var minW = Math.max(8, Math.min(MIN_W, Math.round(it.w))), minH = Math.max(8, Math.min(MIN_H, Math.round(it.h)));
      if((east || west) && (south || north) && keepsRatio(it.el) && it.w > 0 && it.h > 0){
        var rw = w / it.w, rh = h / it.h, q = Math.abs(rw - 1) >= Math.abs(rh - 1) ? rw : rh;
        q = Math.min(q, maxW / it.w, maxH / it.h);
        q = Math.max(q, minW / it.w, minH / it.h);
        w = it.w * q; h = it.h * q;
        gx = gy = null;
      }
      var s = copyOf(it.before) || {};
      if(east || west) s.width = clamp(Math.min(Math.round(w), maxW), minW, CANVAS_W) + 'px';
      if(south || north) s.height = clamp(Math.min(Math.round(h), maxH), minH, CANVAS_H) + 'px';
      withTranslate(s, it.tx, it.ty);
      live(it.el, s);
      var now = it.el.getBoundingClientRect();
      var x = it.tx + Math.round((west ? r.right - now.right : r.left - now.left) / k);
      var y = it.ty + Math.round((north ? r.bottom - now.bottom : r.top - now.top) / k);
      withTranslate(s, whole(x, CANVAS_W), whole(y, CANVAS_H));
      live(it.el, s);
      p.last = s;
      showGuides(gx, gy);
      place();
    }
    function removeMarquee(p){ if(p && p.box){ p.box.remove(); p.box = null; } }
    function marqueeRect(p, x, y){
      return {left:Math.min(p.x, x), top:Math.min(p.y, y), right:Math.max(p.x, x), bottom:Math.max(p.y, y)};
    }
    function marqueeStep(p, x, y){
      var b = marqueeRect(p, x, y);
      p.box.style.left = b.left + 'px'; p.box.style.top = b.top + 'px';
      p.box.style.width = (b.right - b.left) + 'px'; p.box.style.height = (b.bottom - b.top) + 'px';
    }
    // The outermost selectables of the topic on screen whose boxes lie wholly inside, in document order.
    function inside(b){
      var sec = activeSection(), kept = [];
      if(sec) Array.prototype.forEach.call(sec.querySelectorAll('*'), function(el){
        if(!selectable(el) || !el.getClientRects().length) return;
        var r = el.getBoundingClientRect();
        if(r.left < b.left || r.top < b.top || r.right > b.right || r.bottom > b.bottom) return;
        if(kept.some(function(o){ return o.contains(el); })) return;
        kept.push(el);
      });
      return kept;
    }
    // A press past 4 screen px: a move of the selection (or of the pressed element alone), a resize, or a marquee. A
    // modifier press on an element never moves.
    function begin(p){
      p.canvas = canvasRect();
      p.selBefore = sel.slice(); p.armedBefore = armed;
      if(p.kind === 'select'){
        if(p.mods) return false;
        var held = sel.some(function(s){ return s === p.el || s.contains(p.el); });
        if(!held) setSelection([p.el], true);
        else { armed = true; showHandles(); }
        var moving = held ? outermost(sel) : [p.el];
        p.kind = 'move';
        p.items = moving.map(snapshot);
        p.union = union(moving);
        var mine = p.items.filter(function(it){ return it.el === p.el || it.el.contains(p.el); })[0] || p.items[0];
        p.k = mine.k;
        p.targets = snapTargets(moving);
      } else if(p.kind === 'resize'){
        p.item = snapshot(p.el);
        p.targets = snapTargets([p.el]);
      } else {
        p.kind = 'marquee';
        p.box = document.createElement('div');
        p.box.className = 'tellr-layout-marquee';
        p.box.setAttribute('aria-hidden', 'true');
        document.body.appendChild(p.box);
      }
      return true;
    }
    function step(p, x, y, free){
      if(p.kind === 'move') moveStep(p, x - p.x, y - p.y, free);
      else if(p.kind === 'resize') resizeStep(p, x - p.x, y - p.y, free);
      else marqueeStep(p, x, y);
    }
    function cancel(){
      var p = press;
      if(!p || p.done) return;
      p.done = true; p.cancelled = true;
      if(p.drag){
        if(p.kind === 'move'){ p.items.forEach(restore); setSelection(p.selBefore, p.armedBefore); }
        else if(p.kind === 'resize') restore(p.item);
      }
      removeMarquee(p); hideGuides();
      root.classList.remove('tellr-layout-drag');
      place();
    }
    // A burst of arrow keys is one post, 600 ms after the last.
    function flushNudge(){
      var n = nudge;
      if(!n) return;
      nudge = null;
      clearTimeout(n.timer);
      var items = [];
      n.items.forEach(function(it){
        var s = stylesOf(it.el);
        if(norm(s) !== norm(it.before)) items.push({id:it.id, before:it.before, styles:s});
      });
      postItems(items);
    }
    function nudgeBy(dx, dy){
      var moving = outermost(sel).filter(function(el){ return el.isConnected; });
      if(!moving.length) return;
      if(!nudge) nudge = {items:[], timer:0};
      var c = canvasRect(), u = union(moving);
      var list = moving.map(function(el){
        var found = nudge.items.filter(function(it){ return it.el === el; })[0];
        if(!found){ found = {el:el, id:idOf.get(el), before:stylesOf(el)}; nudge.items.push(found); }
        return {el:el, k:kOf(el)};
      });
      if(c && u){
        var rx = room(c.left - u.left, c.right - u.right), ry = room(c.top - u.top, c.bottom - u.bottom);
        list.forEach(function(e){
          dx = clamp(dx, Math.ceil(rx[0] / e.k), Math.floor(rx[1] / e.k));
          dy = clamp(dy, Math.ceil(ry[0] / e.k), Math.floor(ry[1] / e.k));
        });
      }
      list.forEach(function(e){
        var t = translateOf(e.el);
        apply(e.el, withTranslate(stylesOf(e.el) || {}, whole(t[0] + dx, CANVAS_W), whole(t[1] + dy, CANVAS_H)));
      });
      clearTimeout(nudge.timer);
      nudge.timer = setTimeout(flushNudge, NUDGE_IDLE_MS);
      place();
    }
    function setOn(value){
      if(value){
        if(!asked || !buildsOff()) return;   // a hand layout is for the whole slide, so it waits for builds off
        on = true; shownTopic = state.topic; addLook(); root.classList.add('tellr-layout-on'); document.body.classList.toggle('tellr-edit-on', root.classList.contains('tellr-text-on') || root.classList.contains('tellr-layout-on')); mark();
      } else {
        cancel(); flushNudge(); setSelection([], false); hideGuides(); setHover(null);
        on = false; root.classList.remove('tellr-layout-on'); document.body.classList.toggle('tellr-edit-on', root.classList.contains('tellr-text-on') || root.classList.contains('tellr-layout-on')); unmark();
      }
    }
    function setLayout(id, styles){
      var el = byId.get(id);
      if(!selectable(el)) return;
      if(press && !press.done && ((press.items || []).some(function(it){ return it.el === el; })
                                 || (press.item && press.item.el === el))) cancel();
      apply(el, styles);
      place();
    }
    window.addEventListener('message', function(ev){
      if(ev.source !== window.parent || ev.origin !== location.origin) return;
      var d = ev.data;
      if(!d || typeof d !== 'object' || d.type !== 'htmlit:host-cmd') return;
      if(d.cmd === 'state') asked = true;
      else if(d.cmd === 'layout-edit' && typeof d.value === 'boolean') setOn(d.value);
      else if(d.cmd === 'edit' && typeof d.value === 'boolean') setOn(d.value);
      else if(d.cmd === 'layout' && typeof d.id === 'string'
              && (d.styles === null || (typeof d.styles === 'object' && !Array.isArray(d.styles)))) setLayout(d.id, d.styles);
    });
    // Every render: builds turning on ends layout editing; a new topic clears the selection and moves the marks.
    document.addEventListener('htmlit:statechange', function(){
      if(!on) return;
      if(!buildsOff()){ setOn(false); return; }
      if(state.topic !== shownTopic){
        shownTopic = state.topic;
        cancel(); clearSelection(); hideGuides(); setHover(null);
      }
      mark();
    });
    // Only the innermost selectable under the pointer shows the hover outline.
    window.addEventListener('mouseover', function(ev){
      if(!on || (press && press.drag && !press.done)) return;
      setHover(innermost(ev.target));
    }, true);
    window.addEventListener('mouseout', function(ev){ if(on && !ev.relatedTarget) setHover(null); }, true);
    // A press waits to become a drag; what it does is decided on its release (#406's layoutPress and release).
    window.addEventListener('mousedown', function(ev){
      swallow = false;
      if(press){ cancel(); press = null; }   // a release the deck never saw (outside its frame): that gesture goes back
      if(!on || !ev.isTrusted || ev.button !== 0) return;
      flushNudge();
      var t = ev.target, typing = typingEl(), mods = ev.metaKey || ev.ctrlKey || ev.shiftKey;
      if(typing && t && typing.contains(t)){
        if(!(ev.metaKey || ev.ctrlKey)) return;   // the caret, a word drag, or Shift's text extend: the browser's
        typing.blur();   // Cmd or Ctrl: the typing is saved first (text_edit.py commits on focusout), then it toggles
      }
      var base = {x:ev.clientX, y:ev.clientY, mods:mods, drag:false, moved:false, done:false};
      var target = handleTarget();
      if(target && t && handles.indexOf(t) >= 0){
        press = Object.assign(base, {kind:'resize', handle:t.getAttribute('data-handle'), el:target});
        return;
      }
      var el = innermost(t);
      if(el) press = Object.assign(base, {kind:'select', el:el, onText:!mods && !!(t.closest && t.closest('[data-tellr-text]'))});
      else if(background(t)) press = Object.assign(base, {kind:'background'});
    }, true);
    // No text is selected, and nothing is dragged out, while a press is live (the press itself keeps its default, so
    // the deck's frame still takes the keyboard focus, and Escape).
    ['selectstart', 'dragstart'].forEach(function(kind){
      window.addEventListener(kind, function(ev){ if(press && !press.done) ev.preventDefault(); }, true);
    });
    window.addEventListener('mousemove', function(ev){
      var p = press;
      if(!p || p.done || !ev.isTrusted) return;
      var dx = ev.clientX - p.x, dy = ev.clientY - p.y;
      if(!p.drag){
        if(Math.hypot(dx, dy) <= DRAG_PX) return;
        p.moved = true;
        if(!begin(p)){ p.done = true; return; }
        p.drag = true;
        setHover(null);
        root.classList.add('tellr-layout-drag');
        var s = window.getSelection ? window.getSelection() : null;
        if(s) s.removeAllRanges();
      }
      ev.preventDefault();
      step(p, ev.clientX, ev.clientY, ev.altKey);
    }, true);
    window.addEventListener('mouseup', function(ev){
      var p = press;
      if(!p || !ev.isTrusted || ev.button !== 0) return;
      press = null;
      root.classList.remove('tellr-layout-drag');
      if(p.moved || p.drag || p.cancelled) swallow = true;   // the click this release makes never reaches the deck
      if(p.done) return;
      if(!p.drag){
        // A click: on text it types (unarmed), with a modifier it toggles, on the slide's own area it clears.
        if(p.kind === 'resize') swallow = true;
        else if(p.kind === 'select'){
          if(p.mods){ toggle(p.el); swallow = true; }
          else if(p.onText) setSelection([p.el], false);
          else { setSelection([p.el], true); swallow = true; }
        } else if(!p.mods) clearSelection();
        return;
      }
      step(p, ev.clientX, ev.clientY, ev.altKey);
      hideGuides();
      if(p.kind === 'marquee'){
        var found = inside(marqueeRect(p, ev.clientX, ev.clientY));
        removeMarquee(p);
        var next = p.mods ? sel.concat(found.filter(function(el){ return sel.indexOf(el) < 0; })) : found;
        if(next.length > MAX_SELECTED) post({type:'htmlit:select-limit', version:1});
        else setSelection(next, next.length > 0);
        return;
      }
      var items = [];
      (p.kind === 'move' ? p.items : [p.item]).forEach(function(it, i){
        var s = p.kind === 'move' ? p.last[i] : p.last;
        if(norm(s) === norm(it.before)){ restore(it); return; }   // back where it started: nothing to save
        apply(it.el, s);
        items.push({id:it.id, before:it.before, styles:stylesOf(it.el)});
      });
      place();
      postItems(items);
    }, true);
    // A click the gesture took (a drag's release, a selection, a toggle) never reaches the deck or the typing.
    window.addEventListener('click', function(ev){
      if(!ev.isTrusted) return;
      if(swallow){ swallow = false; ev.stopImmediatePropagation(); ev.preventDefault(); }
    }, true);
    // With Edit on, Ctrl and a press is a toggle, never the browser's menu (a plain right-click keeps it).
    window.addEventListener('contextmenu', function(ev){ if(on && ev.ctrlKey) ev.preventDefault(); }, true);
    // Escape puts a live gesture back, or clears the selection; arrows nudge an armed selection instead of paging.
    window.addEventListener('keydown', function(ev){
      if(!on) return;
      if(ev.key === 'Escape'){
        if(press && press.drag && !press.done){
          cancel();
          ev.stopImmediatePropagation(); ev.preventDefault();
          return;
        }
        if(typingEl()) return;   // text_edit.py puts the text back; the selection stays
        if(press && !press.done){ press.done = true; press.cancelled = true; }
        if(!sel.length) return;   // nothing selected: html-it's own Escape
        clearSelection();
        ev.stopImmediatePropagation(); ev.preventDefault();
        return;
      }
      var arrow = ARROWS[ev.key];
      if(!arrow || !armed || !sel.length || typingEl() || (press && press.drag && !press.done)) return;
      if(ev.metaKey || ev.ctrlKey || ev.altKey) return;
      ev.stopImmediatePropagation(); ev.preventDefault();
      var by = ev.shiftKey ? 10 : 1;
      nudgeBy(arrow[0] * by, arrow[1] * by);
    }, true);
  })();
""" + OLD


def patch(root: pathlib.Path) -> list[tuple[str, str]]:
    path = pathlib.Path(root) / TARGET
    text = path.read_text(encoding="utf-8")
    if NEW in text:
        return [(str(path), "already")]
    if MARKER in text or text.count(OLD) != 1:
        raise ValueError(f"box_layout: {path}: html-it's window.HTMLIT_DECK line changed, so this patch no longer "
                         "matches it. If the synced release lays out its own slides by hand, delete this patch; if not, "
                         "update box_layout.py.")
    path.write_text(text.replace(OLD, NEW), encoding="utf-8")
    return [(str(path), "patched")]


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    try:
        results = patch(pathlib.Path(sys.argv[1]))
    except (ValueError, OSError) as e:
        print(f"box_layout: {e}", file=sys.stderr)
        sys.exit(1)
    n = sum(r == "patched" for _, r in results)
    print(f"box_layout: {n} patched, {len(results) - n} already patched")
