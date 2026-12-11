"""Tellr's local patch to the vendored html-it 0.5.3 deck: a person's moved and resized boxes, shown at boot and moved
by hand.

Why: an editor nudges a card or makes it taller by dragging it, the way Tellr's own slides take a hand layout, with no
model call. Tellr stores each box's layout in the story's ``deck.layout`` and writes it into the built deck as the
``tellr-layout`` JSON block (src/services/htmlit_deck.py). This patch adds one self-contained block before html-it's
``window.HTMLIT_DECK=`` line, in the engine's scope, so it runs before text_edit.py's block and the first render():

- Ids. Task 8's format: ``<topic id>/<path>``, the topic id the section's ``data-slide-id`` (the first section wins on a
  repeat), the path the 0-based index of each element among its parent's element children, from the section's child
  down, joined by ``.``. Every element gets one (a box has element children), taken once, at boot, on the sections as
  built, and reused, so a node added later shifts no id. An id of another shape than Tellr's ``_TEXT_ID`` has none.
- A box is an element with an id, not inside an svg, the notes or the deck's controls and panels, not a link or a
  button, with a visible background (a colour with alpha above 0, or an image) or a visible border.
- Values. ``translate`` is ``"<x>px <y>px"``, ``width`` and ``height`` ``"<n>px"``: whole canvas px, canonical, the
  translate within +-1360 by +-765, a width of 8 to 1360 and a height of 8 to 765 (the server's rules).
- Boot apply, in every context (Tellr's frame, the deck on its own, an ``?embed=1`` preview, a topic preview, the
  single file on ``file://``, the export's capture): each stored entry whose element is still a box gets its valid
  properties with ``style.setProperty``; anything else is skipped, so a turn that reshaped the topic never moves
  another element.
- A size on a flex item: html-it's cards grow with their row (``flex:1 1 0``), so while the size on the parent's main
  axis is set the patch also sets ``flex: none`` (derived, never stored or posted) and removes it when that size goes.
- Framed in Tellr, the host's ``{cmd:'edit', value:true|false}`` (the Edit button's one switch, which text_edit.py
  hears too) or its own ``{cmd:'layout-edit', value:true|false}`` turns layout editing on or off. Off is the state at
  boot and after every reload: with it off the patch acts on no click, key or wheel. Turning it on or off also keeps
  ``<body>``'s ``tellr-edit-on`` class true while this patch or text_edit.py is on, which edit_state.py reports to the
  host. (Refused while
  builds are on; builds turning on turns it off). With it on, a box under the pointer shows a move cursor and an
  outline. A press selects the box and shows a handle at its bottom-right (outside every section). A drag past 4
  screen px moves the box by the pointer's offset over the deck's ``--fit``, clamped inside the 1360x765 canvas; a drag
  on the handle sets its width and height. Escape during a drag puts the box back. A release posts
  ``{type:'htmlit:layout-edit', version:1, id, before, styles}`` (each ``null`` when it holds none of the three); a
  drag back to the start posts nothing. A plain click in a box only selects it, except on typed text (Task 8), which
  still starts typing. ``{cmd:'layout', id, styles}`` sets a box's layout in place (``null`` clears it).

Security, as host_nav.py's: a command is heard only from window.parent, only from the deck's own web origin, only as
html-it's own host command type, only when it is state, edit, layout-edit or layout, and only with the typed fields it names
(value a boolean; id a string, only looked up; styles null or a plain object, of which only the three properties with
valid values are ever set). The deck posts only to window.parent, to its own web origin, only after the host's
state ask, only when framed on http(s), and never from a ?embed=1 preview.

Delete this patch, and its call in scripts/sync_html_it_kit.sh, once a synced html-it release lays out its own boxes by
hand.

Usage: python3 -I box_layout.py <kit dir>   (idempotent; exits 1 when html-it's passage changed)
"""
import pathlib
import sys

TARGET = "examples/demo-package/DEMO_DECK.html"
MARKER = "/* tellr:box_layout */"

OLD = "  window.HTMLIT_DECK={getState:function(){return clone(publicState());},"
NEW = "  " + MARKER + r"""
  // A person's moved and resized boxes (Tellr's tellr-layout block), applied at boot in every context, and, framed in
  // Tellr, moved and resized by hand. Ids are <topic id>/<child-index path>, taken here once, on the sections as built,
  // before the first render(). Heard and posted as host_nav.py's commands are: window.parent only, this deck's origin
  // only, and only after the host's state ask. Nothing is ever added inside a section.
  (function(){
    var root = document.documentElement;
    var BOX_ID = /^([A-Za-z0-9][A-Za-z0-9_-]{0,79})\/(\d{1,3}(?:\.\d{1,3}){0,15})$/;
    var TRANSLATE = /^(0|-?[1-9][0-9]{0,3})px (0|-?[1-9][0-9]{0,3})px$/, SIZE = /^([1-9][0-9]{0,3})px$/;
    var PROPS = ['translate', 'width', 'height'], CANVAS_W = 1360, CANVAS_H = 765;
    var NOT_BOX = 'svg, .notes, .toolbar, .rail, .dots, .hint, .captionbar, .detail-panel, .edit-panel';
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
    // A colour's alpha: 0 for transparent, the fourth comma part or the part after '/', else 1.
    function alpha(c){
      c = String(c || '').trim();
      if(c === '' || c === 'transparent') return 0;
      var m = /\(([^()]*)\)\s*$/.exec(c), a = 1;
      if(m){
        var parts = m[1].split(',');
        if(m[1].indexOf('/') >= 0) a = parseFloat(m[1].split('/').pop());
        else if(parts.length === 4) a = parseFloat(parts[3]);
      }
      return isNaN(a) ? 1 : a;
    }
    function visible(cs){
      if(alpha(cs.backgroundColor) > 0 || (cs.backgroundImage && cs.backgroundImage !== 'none')) return true;
      return ['Top', 'Right', 'Bottom', 'Left'].some(function(side){
        var style = cs['border' + side + 'Style'];
        return parseFloat(cs['border' + side + 'Width']) > 0 && style !== 'none' && style !== 'hidden'
          && alpha(cs['border' + side + 'Color']) > 0;
      });
    }
    function isBox(el){
      return !!el && idOf.has(el) && !el.closest(NOT_BOX) && !el.matches('a, button') && visible(getComputedStyle(el));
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
    // Boot apply: a stored layout shows only where its element is still a box.
    (function(){
      var block = document.getElementById('tellr-layout'), found = null;
      try{ found = block ? JSON.parse(block.textContent) : null; }catch(e){ found = null; }
      if(!found || typeof found !== 'object' || Array.isArray(found)) return;
      Object.keys(found).forEach(function(id){
        var v = found[id], el = byId.get(id);
        if(!v || typeof v !== 'object' || Array.isArray(v) || !clean(v) || !isBox(el)) return;
        apply(el, v);
      });
    })();

    var framed = window.parent !== window && !root.classList.contains('embed');
    if(!framed || !/^https?:$/.test(location.protocol)) return;
    var asked = false, on = false, marked = [], sel = null, handle = null, raf = 0, press = null, swallow = false;
    var look = null;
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
    function fit(){
      var d = deckEl(), f = d ? parseFloat(getComputedStyle(d).getPropertyValue('--fit')) : NaN;
      return f > 0 ? f : 1;
    }
    function activeSection(){ return slides[state.topic] || null; }
    // The innermost box of the topic on screen that holds the press target (the target itself included).
    function boxAt(t){
      var sec = activeSection();
      if(!sec || !t || t.nodeType !== 1 || !sec.contains(t)) return null;
      for(var e = t; e && e !== sec; e = e.parentElement) if(isBox(e)) return e;
      return null;
    }
    function addLook(){
      if(look) return;
      // An outline, never a box edge, so the layout never moves while a box is shown as movable.
      look = document.createElement('style');
      look.textContent = 'html.tellr-layout-on [data-tellr-box]{cursor:move}' +
        'html.tellr-layout-on [data-tellr-box]:hover{outline:2px dashed var(--accent, #FF3621); outline-offset:2px}' +
        'html.tellr-layout-drag, html.tellr-layout-drag *{-webkit-user-select:none; user-select:none}' +
        '.tellr-layout-handle{position:fixed; z-index:2147483000; width:14px; height:14px; margin:-7px 0 0 -7px;' +
        ' background:var(--accent, #FF3621); box-shadow:0 0 0 2px #fff, 0 1px 4px rgba(0,0,0,.35); cursor:nwse-resize}';
      document.head.appendChild(look);
    }
    function unmark(){ marked.forEach(function(el){ el.removeAttribute('data-tellr-box'); }); marked = []; }
    function mark(){
      unmark();
      var sec = on ? activeSection() : null;
      if(!sec) return;
      Array.prototype.forEach.call(sec.querySelectorAll('*'), function(el){
        if(isBox(el)){ el.setAttribute('data-tellr-box', ''); marked.push(el); }
      });
    }
    // The selected box and its resize handle, which lives on <body>, outside every section, over the box's corner.
    function place(){
      if(!sel || !handle) return;
      var r = sel.el.getBoundingClientRect();
      handle.style.left = r.right + 'px';
      handle.style.top = r.bottom + 'px';
    }
    function track(){
      raf = 0;
      if(!sel) return;
      place();
      raf = requestAnimationFrame(track);
    }
    function deselect(){
      sel = null;
      if(handle){ handle.remove(); handle = null; }
      if(raf){ cancelAnimationFrame(raf); raf = 0; }
    }
    function select(el){
      if(sel && sel.el === el){ place(); return; }
      deselect();
      sel = {el: el, topic: state.topic};
      handle = document.createElement('div');
      handle.className = 'tellr-layout-handle';
      handle.setAttribute('aria-hidden', 'true');
      document.body.appendChild(handle);
      place();
      raf = requestAnimationFrame(track);
    }
    function inlineOf(el){
      var o = {};
      PROPS.concat(['flex']).forEach(function(p){ o[p] = [el.style.getPropertyValue(p), el.style.getPropertyPriority(p)]; });
      return o;
    }
    function putInline(el, p, saved){
      if(saved[0] === '') el.style.removeProperty(p); else el.style.setProperty(p, saved[0], saved[1]);
    }
    // Back exactly as at the press.
    function restore(p){
      Object.keys(p.inline).forEach(function(k){ putInline(p.el, k, p.inline[k]); });
      if(p.flexed) flexed.add(p.el); else flexed.delete(p.el);
      place();
    }
    function cancel(){
      var p = press;
      if(!p || p.done) return;
      p.done = true;
      if(p.drag) restore(p);
      root.classList.remove('tellr-layout-drag');
    }
    // Screen px per canvas px of the box's own translate (the deck's --fit, the settled stage's scale, a topic's zoom).
    function scaleOf(p){
      var el = p.el, r0 = el.getBoundingClientRect();
      el.style.setProperty('translate', (p.tx + 100) + 'px ' + p.ty + 'px');
      var r1 = el.getBoundingClientRect();
      putInline(el, 'translate', p.inline.translate);
      var k = (r1.left - r0.left) / 100;
      return k > 0.01 ? k : p.fit;
    }
    function clamp(v, lo, hi){ return lo > hi ? v : Math.min(Math.max(v, lo), hi); }
    // The box's styles for a pointer offset of (dx, dy) screen px from the press.
    function next(p, dx, dy){
      var s = copyOf(p.before) || {}, c = p.canvas, r = p.rect, k = p.k;
      if(p.mode === 'move'){
        var x = Math.round(p.tx + dx / p.fit), y = Math.round(p.ty + dy / p.fit);
        if(c){
          x = clamp(x, Math.ceil(p.tx + (c.left - r.left) / k), Math.floor(p.tx + (c.right - r.right) / k));
          y = clamp(y, Math.ceil(p.ty + (c.top - r.top) / k), Math.floor(p.ty + (c.bottom - r.bottom) / k));
        }
        x = Math.min(Math.max(x, -CANVAS_W), CANVAS_W) || 0;   // || 0: never -0
        y = Math.min(Math.max(y, -CANVAS_H), CANVAS_H) || 0;
        if(x === 0 && y === 0) delete s.translate; else s.translate = x + 'px ' + y + 'px';
      } else {
        var w = Math.round(p.w + dx / p.fit), h = Math.round(p.h + dy / p.fit);
        if(c){
          w = Math.min(w, Math.floor(p.w + (c.right - r.right) / k));
          h = Math.min(h, Math.floor(p.h + (c.bottom - r.bottom) / k));
        }
        s.width = Math.min(Math.max(w, 8), CANVAS_W) + 'px';
        s.height = Math.min(Math.max(h, 8), CANVAS_H) + 'px';
      }
      return s;
    }
    function live(p, s){
      PROPS.forEach(function(q){ if(s[q]) p.el.style.setProperty(q, s[q]); else p.el.style.removeProperty(q); });
      fitFlex(p.el);
      place();
    }
    function setOn(value){
      if(value){
        if(!asked || !buildsOff()) return;   // a hand layout is for the whole slide, so it waits for builds off
        on = true; addLook(); root.classList.add('tellr-layout-on'); document.body.classList.toggle('tellr-edit-on', root.classList.contains('tellr-text-on') || root.classList.contains('tellr-layout-on')); mark();
      } else {
        cancel(); deselect();
        on = false; root.classList.remove('tellr-layout-on'); document.body.classList.toggle('tellr-edit-on', root.classList.contains('tellr-text-on') || root.classList.contains('tellr-layout-on')); unmark();
      }
    }
    function setLayout(id, styles){
      var el = byId.get(id);
      if(!isBox(el)) return;
      if(press && press.el === el) cancel();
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
      if(sel && sel.topic !== state.topic){ cancel(); deselect(); }
      mark();
    });
    // A press in a box selects it; a press on the handle resizes the selected box. The press waits to become a drag.
    window.addEventListener('mousedown', function(ev){
      swallow = false;
      if(press){ cancel(); press = null; }   // a release the deck never saw (outside its frame): that drag goes back
      if(!on || !ev.isTrusted || ev.button !== 0) return;
      var t = ev.target, at = document.activeElement, mode = 'move', el = null;
      if(at && at.isContentEditable && t && at.contains(t)) return;   // in the text being typed in, the caret moves
      if(handle && t === handle && sel){ mode = 'resize'; el = sel.el; }
      else {
        el = boxAt(t);
        if(!el){ deselect(); return; }
        select(el);
      }
      var cs = getComputedStyle(el), before = stylesOf(el);
      var m = before && before.translate ? TRANSLATE.exec(before.translate) : null;
      press = {el: el, id: idOf.get(el), mode: mode, x: ev.clientX, y: ev.clientY, before: before, inline: inlineOf(el),
               flexed: flexed.has(el), tx: m ? Number(m[1]) : 0, ty: m ? Number(m[2]) : 0,
               w: parseFloat(cs.width) || 0, h: parseFloat(cs.height) || 0, fit: fit(), rect: el.getBoundingClientRect(),
               canvas: deckEl() ? deckEl().getBoundingClientRect() : null, k: 1, drag: false, done: false};
    }, true);
    // No text is selected, and nothing is dragged out, while a box is pressed (the press itself keeps its default, so
    // the deck's frame still takes the keyboard focus, and Escape).
    ['selectstart', 'dragstart'].forEach(function(kind){
      window.addEventListener(kind, function(ev){ if(press && !press.done) ev.preventDefault(); }, true);
    });
    window.addEventListener('mousemove', function(ev){
      var p = press;
      if(!p || p.done || !ev.isTrusted) return;
      var dx = ev.clientX - p.x, dy = ev.clientY - p.y;
      if(!p.drag){
        if(Math.hypot(dx, dy) <= 4) return;
        p.drag = true;
        p.k = scaleOf(p);
        root.classList.add('tellr-layout-drag');
        var s = window.getSelection ? window.getSelection() : null;
        if(s) s.removeAllRanges();
      }
      ev.preventDefault();
      live(p, next(p, dx, dy));
    }, true);
    window.addEventListener('mouseup', function(ev){
      var p = press;
      if(!p || !ev.isTrusted || ev.button !== 0) return;
      press = null;
      root.classList.remove('tellr-layout-drag');
      if(!p.drag) return;
      swallow = true;   // the click this release makes never reaches the deck or the typing
      if(p.done) return;
      var s = next(p, ev.clientX - p.x, ev.clientY - p.y);
      if(norm(s) === norm(p.before)){ restore(p); return; }   // back where it started: nothing to save
      apply(p.el, s);
      place();
      post({type:'htmlit:layout-edit', version:1, id:p.id, before:p.before, styles:stylesOf(p.el)});
    }, true);
    // After a drag the click is swallowed. A plain click in a box only selects it, unless it is on typed text.
    window.addEventListener('click', function(ev){
      if(!ev.isTrusted) return;
      if(swallow){ swallow = false; ev.stopImmediatePropagation(); ev.preventDefault(); return; }
      if(!on) return;
      var t = ev.target;
      if(t && t.closest && t.closest('[data-tellr-text]')) return;   // typing takes it (text_edit.py)
      if((handle && t === handle) || boxAt(t)){ ev.stopImmediatePropagation(); ev.preventDefault(); }
    }, true);
    // Escape during a drag puts the box back as it was at the press; with no drag it clears the selection.
    window.addEventListener('keydown', function(ev){
      if(ev.key !== 'Escape' || !on) return;
      if(press && press.drag && !press.done){
        cancel();
        ev.stopImmediatePropagation(); ev.preventDefault();
        return;
      }
      if(press) press.done = true;
      deselect();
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
                         "matches it. If the synced release lays out its own boxes by hand, delete this patch; if not, "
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
