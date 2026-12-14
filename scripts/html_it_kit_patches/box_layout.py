"""Tellr's local patch to the vendored html-it 0.5.3 deck: a person's hand layout, shown at boot and made by hand, at
the level of Tellr's own slides (#406): select anything, multi-select, move, resize, nudge and snap (Task 16a), and the
selection bar's fill, border, bring to front, send to back, duplicate and delete (Task 16b), and the Add text box and
Add box buttons with typing inside every added element (Task 16c).

Why: an editor moves a row inside a card, lines two cards up, recolours a box, copies or deletes one by hand, the way
Tellr's own slides take a hand layout, with no model call. Tellr stores each element's layout in the story's
``deck.layout``, a person's copies, text boxes and boxes in ``deck.added`` and deleted elements in ``deck.deleted``, and writes them into the
built deck as the ``tellr-layout``, ``tellr-added`` and ``tellr-deleted`` JSON blocks (src/services/htmlit_deck.py). This
patch adds one self-contained block before html-it's ``window.HTMLIT_DECK=`` line, in the engine's scope, so it runs
before text_edit.py's block and the first render():

- Ids. Task 8's format: ``<topic id>/<path>``, the topic id the section's ``data-slide-id`` (the first section wins on a
  repeat), the path the 0-based index of each element among its parent's element children, from the section's child
  down, joined by ``.``. Every element gets one, taken once, at boot, on the sections as built, before any copy exists,
  and reused, so a node added later shifts no id. An id of another shape than Tellr's ``_TEXT_ID`` has none. A copy's
  root is ``<topic id>/h<n>`` (1 to 999) and carries ``data-tellr-added="<id>"``; nothing inside a copy has an id, here
  or in text_edit.py, so nothing inside a copy is selected or typed in.
- Selectable (#406's ``pointing.ts`` rule, Task 16a): an element with an id, inside a section and not the section
  itself, not inside the notes or the deck's controls and panels (``.notes``, ``.toolbar``, ``.rail``, ``.dots``,
  ``.hint``, ``.captionbar``, ``.detail-panel``, ``.edit-panel``), whose tag is not one of #406's inline tags (``INLINE``
  in inlineEdit.ts: a, span, strong and the like) nor script, style, template, noscript or br, and with no ``<svg>``
  ancestor (the ``<svg>`` itself is selectable). Buttons are selectable. A copy's root is selectable by its copy id. A
  deleted element and everything inside it is not (no mark, no hover, no click, no marquee, no snap). The element's
  look plays no part, so a row inside a card with no fill or border of its own is selectable, and boot apply decides
  the same way in every context.
- Added elements (Task 16c). ``deck.added`` holds three kinds: a copy (above), a text box ``{kind:'text', text}`` and a
  box ``{kind:'box', text}`` (``text`` one collapsed line of at most 2000 characters, empty allowed). Each is a ``<div>``
  that is the last child of its topic's section, with ``data-tellr-added="<topic id>/h<n>"`` (``n`` 1 to 999, one
  numbering per topic for all three kinds), its text set as plain text, and its place, size and look in
  ``deck.layout[<id>]``. The look comes from the deck's own css at boot, never stored: a box takes the class ``icard``
  (html-it's plain card) when a ``<style>`` names it, else #406's ``deckLook`` card class, else none (then Add stores a
  white fill and a 1 px line in the deck's colours, #e5e7eb when none is light); a text box takes #406's body or text
  class, else none. Both get the derived ``box-sizing: border-box; margin: 0px``. Boot builds them in stored order with
  copies, in step (a). A text box or box root is selectable by its id like a copy, and is a snap target.
- Values, the server's canonical ones (``htmlit_deck.canonical_layout_value``), for ``PROPS``: ``translate``
  ``"<x>px <y>px"``, ``width`` and ``height`` ``"<n>px"`` (whole canvas px, the translate within +-1360 by +-765, a width
  of 8 to 1360 and a height of 8 to 765); ``background-color`` and ``border-color`` ``transparent`` or a lower-case
  ``#rrggbb`` / ``#rrggbbaa``; ``border-width`` 0 to 20 px; ``border-style`` ``solid`` or ``none``; ``position``
  ``relative`` or ``absolute``; ``left`` and ``top`` whole px within +-1360; ``z-index`` an integer within +-1000. Each
  is set with ``style.setProperty``; a property a person clears shows the element's own inline value again.
- Boot apply, in every context (Tellr's frame, the deck on its own, an ``?embed=1`` preview, the presenter's previews, a
  topic preview, the single file on ``file://``, the export's capture), in order: (a) each ``tellr-added`` copy whose
  source (``of``) is still selectable and still has the stored tag: a deep clone of the source as built, with every
  ``id``, ``contenteditable`` and ``data-tellr-*`` attribute removed, its stored ``texts`` set as plain text and each
  stored ``hidden`` path (what was deleted in the source when it was copied) marked deleted as in (b), appended as
  the last child of the source's parent, with the derived ``box-sizing: border-box`` and ``margin: 0px`` (#406's fixed
  declarations, never stored or posted); (b) each ``tellr-deleted`` element still selectable with the stored tag gets
  ``data-tellr-deleted`` and ``aria-hidden="true"``, and it and everything inside it render nothing (``visibility:
  hidden !important``) while keeping its footprint, so its neighbours never move; (c) each ``tellr-layout`` entry on a
  path id or a copy id whose element is still selectable gets its valid properties. Anything else is skipped, so a turn
  that reshaped the topic never moves or hides another element.
- Derived, never stored or posted: a size on a flex item also sets ``flex: none`` (html-it's cards grow with their row),
  and a section holding an element with a negative hand ``z-index``, and that element's parent, get ``isolation:
  isolate`` (removed once no longer needed), so a sent-back element goes behind its overlapping siblings but never
  behind its own container's background or the slide's.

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
- The grab band (Task 16e, #406 §6.3 and ``layoutBridge.ts`` ``BAND_PX`` = 6): while an element is being typed in (and Edit
  is on), four fixed strips on ``<body>``, outside every section, ring the outside of its border box (for a run of words
  beside an element, the box of its words), 6 screen px wide. A press on one commits the typing first (the typed commit's
  own post comes first), then a drag past 4 screen px moves the innermost selectable that holds that element, posted
  as one ``htmlit:layout-edit``, and a click without movement selects it armed (so its handles show). A press inside the
  element being typed in is still the browser's. Closed, a typeable element moves from its words or its padding like any
  other selectable. The band is never in an export, ``?embed=1``, ``file://`` or with Edit off. A run's words count as
  text for the click rule below (text_edit.py answers the page event ``tellr:text-at``).
- A drag past 4 screen px on a selected element (or inside one) moves the whole selection together; on another element
  it moves that element alone. Each moved element gets its own ``translate`` (the pointer's offset over the element's
  own screen px per canvas px), the moving elements' union clamped inside the 1360x765 canvas (``.deck``; the deck's
  ``--fit`` is only a fallback scale). Of two selected elements, one inside the other, only the outer one moves.
- A single armed selection shows #406's eight resize handles (``div.tellr-layout-handle[data-handle]``, nw n ne e se s
  sw w) on ``<body>``, outside every section. The dragged edge or corner follows the pointer and the opposite edge stays
  where it was on screen, which takes a ``translate`` too. A corner keeps the proportions of an img, svg or canvas.
  Never below 24 by 16 canvas px (or the size at the press), never past the canvas.
- With an armed selection and no typing, the arrow keys move it 1 canvas px (10 with Shift) and never page; a burst is
  one post 600 ms after the last key, posted at once by a new press, Escape, a bar action or editing turning off. With
  nothing selected, or an unarmed selection, the arrows page as before.
- A move or a resize snaps within 6 canvas px to the canvas's edges and centre and to the edges and centres of the
  topic's other selectables (never its own ancestors or descendants), with a 1 screen px pink (#ec4899)
  ``div.tellr-layout-guide`` on ``<body>``; Alt turns snapping off. Nudges and marquees never snap.
- Escape during a move, resize or marquee puts everything back as at the press; with a selection it clears it.
  Edit off, builds on and a topic change clear the selection, the handles and the guides.
- The selection bar (Tellr's frame) sends ``{cmd:'hand', op, value?}``; it acts only with Edit on, builds off, no
  typing and something selected. ``fill`` (value a canonical hex or ``transparent``) writes ``background-color`` on
  every selected element. ``border`` (a canonical hex or ``none``) writes ``border-color``, plus ``border-width: 1px``
  and ``border-style: solid`` on an element that shows no top line, and ``none`` writes ``border-style: none``.
  ``front`` and ``back`` give every selected element one ``z-index`` above (at least 1) or below (at most -1) every hand
  z-index on the topic, and ``position: relative`` to a static one. ``duplicate`` (also Cmd or Ctrl+D on an armed
  selection) copies each outermost selected element (a text box or box copies as the same kind with the same text), refused when one is or holds a ``<canvas>`` (an svg chart
  copies): the copy keeps the source's deleted parts hidden (its entry's ``hidden`` paths, outermost only, which give
  no ``texts``), even once the source shows them again; it is absolutely placed 16 canvas px right of and below its
  source at its rendered size, measured
  after it is in, with the source's own hand fill, line and z-index, pushes nothing aside, and becomes the selection,
  armed. ``delete`` (also Delete or Backspace on an armed selection) deletes each outermost selected element, as boot
  apply's (b), or removes a copy; the selection clears. The keys are stopped before html-it's own handlers.
- Add. ``{cmd:'hand', op:'add-text'|'add-box'}`` (Edit on, builds off, no typing, with or without a selection) appends
  one new element: a text box (400 x 64 canvas px, the text ``Text``) or a box (320 x 200, empty), absolutely placed at
  ``Math.round((W - w) / 2)`` and ``Math.round((H - h) / 2)`` with W x H the section's own layout size, pushing nothing
  aside, and selects it, armed. It never types. It posts one ``htmlit:hand-edit`` with its layout entry and its added
  entry (``before`` null). A topic with all 999 ids used ignores it.
- Typing inside added elements is text_edit.py's (its docstring): the commit reaches this block as the page event
  ``tellr:added-typed``, which keeps the entry in step and posts one ``htmlit:hand-edit`` (``added`` before and entry).
  This block tells text_edit.py of every added entry's change with the page event ``tellr:added-entry``.
- Posts. A gesture that changed one element posts ``{type:'htmlit:layout-edit', version:1, id, before, styles}`` (each
  ``null`` when it holds no property); one that changed 2 to 20 posts ``{type:'htmlit:layout-edits', version:1,
  items:[{id, before, styles}, ...]}``: a move, a resize, a nudge burst, a fill, a border, front or back. A gesture that
  changed nothing posts nothing. A duplicate or a delete posts one ``{type:'htmlit:hand-edit', version:1, layout:[{id,
  before, styles}], added:[{id, before, entry}], deleted:[{id, before, entry}]}``. ``{type:'htmlit:selection',
  version:1, count, fill, border, canDuplicate, swatches}`` follows the selection for the bar: the hand fill and border
  colour every selected element shares (else null), whether it can be duplicated, and the deck's colours by #406's
  ``deckSwatches`` rule (the deck's own style text and the topic on screen, at most 10, black and white last).
- Undo and redo (Task 16d, #406's ``handCommand``). With Edit on, builds off, no typing and no live drag or resize, Cmd
  or Ctrl+Z undoes, Cmd or Ctrl+Shift+Z and Ctrl+Y redo (Alt held, or Cmd+Y, is neither). The key is the deck's even with
  nothing to undo: it is stopped before html-it's own handler and prevented. Edit off, or while typing (the browser's own
  undo of the text), it is left alone. One undo stack and one redo stack per topic (the topic on screen), in this
  document only, so a reload starts empty. A step is one posted ``htmlit:layout-edit``, ``htmlit:layout-edits`` or
  ``htmlit:hand-edit``, or a built-text ``htmlit:text-edit`` (text_edit.py raises ``tellr:text-step``); a new step clears
  the topic's redo. An undo first posts a pending nudge, checks that every item still shows the step's after (a redo, its
  before; else the topic's history is cleared and nothing happens), applies the step backwards the way the matching
  put-back does, and posts the step's own type with each before and after swapped; a redo re-posts the step as first
  posted. Built text is applied and posted by text_edit.py (``tellr:text-undo``). The selection keeps its elements still
  on the topic. Any ``layout``, ``added``, ``deleted`` (or ``text``) put-back from the host clears that topic's history.
- Put-backs. ``{cmd:'layout', id, styles}`` sets one element's layout in place (``null`` clears it), ``{cmd:'added', id,
  entry}`` one copy (``null`` removes it; an element already on the slide keeps its stored layout) and ``{cmd:'deleted', id, entry}`` one delete (``null`` shows the element
  again); none of them posts an edit.

Security, as host_nav.py's: a command is heard only from window.parent, only from the deck's own web origin, only as
html-it's own host command type, only when it is state, edit, layout-edit, layout, hand, added or deleted, and only with
the typed fields it names (value a boolean, or the op's colour; id a string, only looked up; styles and entry null or a
plain object, of which only valid values are ever used). The deck posts only to window.parent, to its own web origin,
only after the host's state ask, only when framed on http(s), and never from a ?embed=1 preview. Nothing but a person's
copies is added inside a section: each copy is content, the last child of its source's parent; the handles, guides and
marquee live on ``<body>``.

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
  // A person's hand layout (Tellr's tellr-layout, tellr-added and tellr-deleted blocks), applied at boot in every
  // context, and, framed in Tellr, made by hand at #406's level: select anything, multi-select, move, resize, nudge,
  // snap, fill, line, front and back, duplicate and delete. Ids are <topic id>/<child-index path>, taken here once, on
  // the sections as built, before the first render(); a copy is <topic id>/h<n>. Heard and posted as host_nav.py's
  // commands are: window.parent only, this deck's origin only, and only after the host's state ask. Nothing but a
  // person's copies is ever added inside a section, each the last child of its source's parent.
  (function(){
    var root = document.documentElement;
    var BOX_ID = /^([A-Za-z0-9][A-Za-z0-9_-]{0,79})\/(\d{1,3}(?:\.\d{1,3}){0,15})$/;
    var ADDED_ID = /^([A-Za-z0-9][A-Za-z0-9_-]{0,79})\/h([1-9][0-9]{0,2})$/;
    var REL_PATH = /^\d{1,3}(?:\.\d{1,3}){0,15}$/, TAG_NAME = /^[a-z][a-z0-9-]{0,31}$/;
    var TRANSLATE = /^(0|-?[1-9][0-9]{0,3})px (0|-?[1-9][0-9]{0,3})px$/, SIZE = /^([1-9][0-9]{0,3})px$/;
    var WHOLE_PX = /^(0|-?[1-9][0-9]{0,3})px$/, WHOLE = /^(0|-?[1-9][0-9]{0,3})$/, HEX = /^#[0-9a-f]{6}([0-9a-f]{2})?$/;
    // The stored and posted properties, in the server's order (htmlit_deck.LAYOUT_PROPERTIES). flex and isolation are
    // derived here and never stored or posted.
    var PROPS = ['translate', 'width', 'height', 'background-color', 'border-color', 'border-width', 'border-style', 'position', 'left', 'top', 'z-index'];
    var CANVAS_W = 1360, CANVAS_H = 765, Z_LIMIT = 1000, LINE_MAX_PX = 20;
    // #406's INLINE set (inlineEdit.ts) and the tags its pointing.ts never points at: never selected.
    var NOT_TAGS = ('a abbr b bdi bdo br cite code data del dfn em font i ins kbd label mark q s samp small span'
      + ' strong sub sup time u var wbr script style template noscript').split(' ');
    var NOT_IN = '.notes, .toolbar, .rail, .dots, .hint, .captionbar, .detail-panel, .edit-panel';
    var MAX_SELECTED = 20, NUDGE_IDLE_MS = 600, SNAP = 6, MIN_W = 24, MIN_H = 16, DRAG_PX = 4;
    // #406's layoutBridge.ts BAND_PX: the grab band that rings the outside of an open (being typed in) element, in screen px.
    var BAND_PX = 6;
    // #406's duplicate offset (canvas px) and a copy's text snapshot limits (the server's TEXT_MAX and its 200 texts).
    var COPY_OFFSET = 16, TEXT_MAX = 2000, TEXTS_MAX = 200, COPY_MAX = 999;
    // #406's new-element sizes (canvas px), its placeholder text, its fallback line, and its deckLook class rules (Task 16c).
    var NEW_TEXT_SIZE = {w:400, h:64}, NEW_BOX_SIZE = {w:320, h:200}, FALLBACK_LINE = '#e5e7eb';
    var CARD_CLASS = /^(?:[a-z0-9]+-)?card$/, TEXT_CLASS = /^(?:[a-z0-9]+-)?(?:body|text)$/;
    var HANDLES = ['nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w'];
    var CURSORS = {nw:'nwse-resize', se:'nwse-resize', ne:'nesw-resize', sw:'nesw-resize', n:'ns-resize', s:'ns-resize',
                   e:'ew-resize', w:'ew-resize'};
    var ARROWS = {'ArrowLeft':[-1, 0], 'ArrowRight':[1, 0], 'ArrowUp':[0, -1], 'ArrowDown':[0, 1]};
    var idOf = new Map(), byId = new Map(), topics = new Set(), secOf = new Map(), current = new Map(), flexed = new Set();
    var natives = new Map(), isolated = new Map(), hiddenBefore = new Map();
    // Copies: id -> root, root -> id, id -> its stored entry.
    var copyEl = new Map(), copyIdOf = new Map(), copyEntry = new Map();
    // The deck's own style text as built, before any patch adds its look: the swatches' css.
    var deckCss = Array.prototype.map.call(document.querySelectorAll('style'), function(st){ return st.textContent; }).join('\n');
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
      topics.add(topic); secOf.set(topic, sec);
      take(sec, topic, '');
    });
    function plain(v){ return !!v && typeof v === 'object' && !Array.isArray(v); }
    function hid(el){ return copyIdOf.get(el) || idOf.get(el); }
    function topicOf(el){ var id = hid(el); return id ? id.split('/')[0] : null; }
    // #406's rule: anything with an id that is not inline, not in the deck's controls or notes, not inside an svg; a
    // copy's root by its copy id (nothing inside a copy has an id). Deleted or not: what boot apply and put-backs use.
    function eligible(el){
      if(!el || el.nodeType !== 1) return false;
      if(copyIdOf.has(el)) return el.isConnected && !!el.parentElement && !!el.parentElement.closest('section.slide');
      if(!idOf.has(el)) return false;
      if(NOT_TAGS.indexOf(el.localName) >= 0 || el.closest(NOT_IN)) return false;
      return !(el.parentElement && el.parentElement.closest('svg'));
    }
    // What a person can point at: eligible, and not deleted nor inside a deleted element.
    function selectable(el){ return eligible(el) && !el.closest('[data-tellr-deleted]'); }
    function hexOk(v){ var m = HEX.exec(v); return !!m && m[1] !== 'ff'; }   // canonical lower-case hex, opaque as 6
    // The server's canonical values only (htmlit_deck.canonical_layout_value(p, v) == v).
    function valid(prop, v){
      if(PROPS.indexOf(prop) < 0 || typeof v !== 'string') return false;
      if(prop === 'translate'){
        var t = TRANSLATE.exec(v);
        return !!t && Math.abs(Number(t[1])) <= CANVAS_W && Math.abs(Number(t[2])) <= CANVAS_H;
      }
      if(prop === 'width' || prop === 'height'){
        var m = SIZE.exec(v);
        return !!m && Number(m[1]) >= 8 && Number(m[1]) <= (prop === 'width' ? CANVAS_W : CANVAS_H);
      }
      if(prop === 'background-color' || prop === 'border-color') return v === 'transparent' || hexOk(v);
      if(prop === 'border-style') return v === 'solid' || v === 'none';
      if(prop === 'position') return v === 'relative' || v === 'absolute';
      if(prop === 'z-index') return WHOLE.test(v) && Math.abs(Number(v)) <= Z_LIMIT;
      var px = WHOLE_PX.exec(v);
      if(!px) return false;
      var n = Number(px[1]);
      return prop === 'border-width' ? n >= 0 && n <= LINE_MAX_PX : Math.abs(n) <= CANVAS_W;
    }
    // The properties with valid values, or null when none.
    function clean(styles){
      var out = {}, any = false;
      if(plain(styles)){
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
    function putInline(el, p, saved){
      if(saved[0] === '') el.style.removeProperty(p); else el.style.setProperty(p, saved[0], saved[1]);
    }
    // An element's own inline values of the stored properties, as built, kept the first time a hand value is written,
    // so a property the person clears shows the deck's own again.
    function nativeOf(el){
      var n = natives.get(el);
      if(!n){
        n = {};
        PROPS.forEach(function(p){ n[p] = [el.style.getPropertyValue(p), el.style.getPropertyPriority(p)]; });
        natives.set(el, n);
      }
      return n;
    }
    function live(el, s){
      var n = nativeOf(el);
      PROPS.forEach(function(q){ if(s && s[q]) el.style.setProperty(q, s[q]); else putInline(el, q, n[q]); });
      fitFlex(el);
    }
    // An element with a negative hand z-index isolates its section and its own parent (derived, never stored or
    // posted, removed once no longer needed): it goes behind its overlapping siblings, never behind its own
    // container's background or the slide's.
    function fitIsolation(){
      var need = new Set();
      current.forEach(function(s, el){
        if(!s['z-index'] || Number(s['z-index']) >= 0 || !el.isConnected) return;
        var sec = el.closest('section.slide');
        if(sec) need.add(sec);
        if(el.parentElement) need.add(el.parentElement);
      });
      isolated.forEach(function(saved, el){
        if(need.has(el)) return;
        putInline(el, 'isolation', saved);
        isolated.delete(el);
      });
      need.forEach(function(el){
        if(isolated.has(el)) return;
        isolated.set(el, [el.style.getPropertyValue('isolation'), el.style.getPropertyPriority('isolation')]);
        el.style.setProperty('isolation', 'isolate');
      });
    }
    function apply(el, styles){
      var s = clean(styles);
      live(el, s);
      if(s) current.set(el, s); else current.delete(el);
      fitIsolation();
    }
    // A deleted element renders nothing and keeps its footprint (#406's spacer, which the exports honour).
    var gone = null;
    function addGone(){
      if(gone) return;
      gone = document.createElement('style');
      gone.textContent = '[data-tellr-deleted], [data-tellr-deleted] *{visibility:hidden !important}';
      document.head.appendChild(gone);
    }
    function setDeleted(el, value){
      if(value === el.hasAttribute('data-tellr-deleted')) return;
      if(value){
        hiddenBefore.set(el, el.getAttribute('aria-hidden'));
        addGone();
        el.setAttribute('data-tellr-deleted', '');
        el.setAttribute('aria-hidden', 'true');
      } else {
        var was = hiddenBefore.get(el);
        hiddenBefore.delete(el);
        el.removeAttribute('data-tellr-deleted');
        if(was === null || was === undefined) el.removeAttribute('aria-hidden'); else el.setAttribute('aria-hidden', was);
      }
    }
    function collapse(v){ return String(v).replace(/\s+/g, ' ').trim(); }
    function textOk(v){ return typeof v === 'string' && collapse(v) !== '' && v.length <= TEXT_MAX && !/[\u0000-\u001f\u007f-\u009f\u2028\u2029]/.test(v); }
    // A copy entry as the server stores it: {kind:'copy', of, tag, texts, hidden}, of a path id on the copy's own topic,
    // hidden the unique paths inside the copy (never its root) of what was deleted in the source when it was copied.
    function copyOk(id, e){
      var m = typeof id === 'string' ? ADDED_ID.exec(id) : null;
      if(!m || !plain(e) || Object.keys(e).sort().join(' ') !== 'hidden kind of tag texts' || e.kind !== 'copy') return false;
      var of = typeof e.of === 'string' ? BOX_ID.exec(e.of) : null;
      if(!of || of[1] !== m[1] || typeof e.tag !== 'string' || !TAG_NAME.test(e.tag) || !plain(e.texts)) return false;
      var keys = Object.keys(e.texts), hid = e.hidden;
      if(!Array.isArray(hid) || hid.length > TEXTS_MAX || new Set(hid).size !== hid.length) return false;
      if(!hid.every(function(k){ return typeof k === 'string' && REL_PATH.test(k); })) return false;
      return keys.length <= TEXTS_MAX && keys.every(function(k){ return (k === '' || REL_PATH.test(k)) && textOk(e.texts[k]); });
    }
    // A text box or a box entry (Task 16c): exactly {kind:'text'|'box', text}, text one collapsed line that may be empty.
    function lineOk(v){ return typeof v === 'string' && v.length <= TEXT_MAX && collapse(v) === v && !/[\u0000-\u001f\u007f-\u009f\u2028\u2029]/.test(v); }
    function boxEntryOk(id, e){
      return typeof id === 'string' && ADDED_ID.test(id) && plain(e) && Object.keys(e).sort().join(' ') === 'kind text'
        && (e.kind === 'text' || e.kind === 'box') && lineOk(e.text);
    }
    function addedOk(id, e){ return copyOk(id, e) || boxEntryOk(id, e); }
    // The deck's own look for a new element, from its own css (#406's deckLook): html-it's plain card class icard when the
    // css names it, else the first card class, else none; a text box takes the first body or text class, else none.
    function deckClasses(){
      var text = deckCss.replace(/\/\*[\s\S]*?\*\//g, '').replace(/@[^;{}]*;/g, ''), out = [], start = 0;
      for(var i = 0; i < text.length; i++){
        var ch = text.charAt(i);
        if(ch === '{'){
          var re = /\.(-?[_a-zA-Z][_a-zA-Z0-9-]*)/g, m, prelude = text.slice(start, i);
          while((m = re.exec(prelude))) out.push(m[1]);
          start = i + 1;
        } else if(ch === '}' || ch === ';') start = i + 1;
      }
      return out;
    }
    function lookClass(kind){
      var classes = deckClasses();
      if(kind === 'box' && classes.indexOf('icard') >= 0) return 'icard';
      var re = kind === 'box' ? CARD_CLASS : TEXT_CLASS, found = classes.filter(function(c){ return re.test(c); })[0];
      return found || null;
    }
    function lineage(el){ return [el].concat(Array.prototype.slice.call(el.querySelectorAll('*'))); }
    // A deep clone of an element as it is now, with every id, contenteditable and data-tellr-* attribute removed and
    // the hand values and deletes this patch wrote put back to the element's own.
    // The clone's elements whose source was deleted at the moment of the clone (a copy keeps them hidden).
    var cloneGone = new WeakMap();
    function cleanClone(src){
      var c = src.cloneNode(true), from = lineage(src), to = lineage(c), inner = [], gone = [];
      from.forEach(function(s, i){
        var e = to[i];
        if(!e) return;
        if(natives.has(s)){ var n = natives.get(s); PROPS.forEach(function(p){ putInline(e, p, n[p]); }); }
        if(flexed.has(s)) e.style.removeProperty('flex');
        if(isolated.has(s)) putInline(e, 'isolation', isolated.get(s));
        if(hiddenBefore.has(s)){
          var was = hiddenBefore.get(s);
          if(was === null) e.removeAttribute('aria-hidden'); else e.setAttribute('aria-hidden', was);
          if(s !== src) gone.push(e);
        }
        e.removeAttribute('id');
        e.removeAttribute('contenteditable');
        Array.prototype.slice.call(e.attributes).forEach(function(at){ if(at.name.indexOf('data-tellr-') === 0) e.removeAttribute(at.name); });
        if(s !== src && copyIdOf.has(s)) inner.push(e);   // a copy never holds another copy: the element as built
      });
      inner.forEach(function(e){ e.remove(); });
      cloneGone.set(c, gone.filter(function(e){ return c.contains(e); }));
      return c;
    }
    function pathIn(rootEl, el){
      var steps = [];
      for(var e = el; e && e !== rootEl; e = e.parentElement) steps.unshift(Array.prototype.indexOf.call(e.parentElement.children, e));
      return steps.join('.');
    }
    // Rule 3's hidden: the outermost deleted elements of the clone, by their paths inside it, in document order.
    function hiddenOf(c){
      var gone = cloneGone.get(c) || [];
      return gone.filter(function(e){ return !gone.some(function(o){ return o !== e && o.contains(e); }); })
        .map(function(e){ return pathIn(c, e); }).filter(function(k){ return REL_PATH.test(k); }).slice(0, TEXTS_MAX);
    }
    function atPath(rootEl, path){
      var el = rootEl;
      if(path === '') return el;
      var steps = path.split('.');
      for(var i = 0; i < steps.length && el; i++) el = el.children[Number(steps[i])] || null;
      return el;
    }
    // Rule 3's texts: each element of the copy with no element children, not inside an svg, with text, by its path.
    function textsOf(c){
      var out = {}, n = 0, gone = cloneGone.get(c) || [];
      (function walk(e, path){
        if(n >= TEXTS_MAX || (e !== c && e.parentElement && e.parentElement.closest('svg'))) return;
        if(gone.indexOf(e) >= 0) return;   // a hidden part holds no text
        if(path !== '' && !REL_PATH.test(path)) return;
        if(e.children.length === 0){
          var t = collapse(e.textContent).slice(0, TEXT_MAX);
          if(textOk(t)){ out[path] = t; n++; }
          return;
        }
        for(var i = 0; i < e.children.length; i++) walk(e.children[i], path === '' ? String(i) : path + '.' + i);
      })(c, '');
      return out;
    }
    // A copy root goes in as the last child of its source's parent, so no built element's id moves.
    function insertCopy(id, entry, c, parent){
      dropCopy(id);
      c.setAttribute('data-tellr-added', id);
      c.style.setProperty('box-sizing', 'border-box');   // #406's fixed declarations on a copy, never stored or posted
      c.style.setProperty('margin', '0px');
      if(entry.kind === 'copy'){
        Object.keys(entry.texts).forEach(function(k){
          var at = atPath(c, k);
          if(at && at.children.length === 0) at.textContent = entry.texts[k];
        });
        // What was deleted in the source when it was copied stays hidden in the copy, whatever the source does later.
        entry.hidden.forEach(function(k){
          var at = atPath(c, k);
          if(at && at !== c) setDeleted(at, true);
        });
      } else c.textContent = entry.text;   // a text box or box: plain text, never html
      parent.appendChild(c);
      copyEl.set(id, c); copyIdOf.set(c, id); copyEntry.set(id, JSON.parse(JSON.stringify(entry)));
      announce(id);
      return c;
    }
    function dropCopy(id){
      var c = copyEl.get(id);
      if(!c) return;
      copyEl.delete(id); copyIdOf.delete(c); copyEntry.delete(id);
      current.delete(c); flexed.delete(c); natives.delete(c);
      hiddenBefore.forEach(function(was, el){ if(c.contains(el)) hiddenBefore.delete(el); });
      c.remove();
      fitIsolation();
      announce(id);
    }
    // text_edit.py's block (a separate patch) hears an added element's entry change here, in the page, never from outside.
    function announce(id){
      try{
        document.dispatchEvent(new CustomEvent('tellr:added-entry', {detail:{id:id,
          entry:copyEntry.has(id) ? JSON.parse(JSON.stringify(copyEntry.get(id))) : null}}));
      }catch(e){}
    }
    // A stored copy: a clone of its source (eligible, with the stored tag), else nothing.
    function buildCopy(id, entry){
      if(!addedOk(id, entry)) return null;
      if(entry.kind !== 'copy'){
        var sec = secOf.get(id.split('/')[0]);
        if(!sec) return null;
        var box = document.createElement('div'), cls = lookClass(entry.kind);
        if(cls) box.className = cls;
        return insertCopy(id, entry, box, sec);
      }
      var src = byId.get(entry.of);
      if(!eligible(src) || src.localName !== entry.tag || !src.parentElement) return null;
      return insertCopy(id, entry, cleanClone(src), src.parentElement);
    }
    function readBlock(name){
      var block = document.getElementById(name), found = null;
      try{ found = block ? JSON.parse(block.textContent) : null; }catch(e){ found = null; }
      return plain(found) ? found : null;
    }
    // Boot apply, in order: copies, then deletes, then layout (over path ids and copy ids). What does not apply (an
    // element no longer eligible, another tag, a bad value) is skipped.
    (function(){
      var added = readBlock('tellr-added'), deleted = readBlock('tellr-deleted'), found = readBlock('tellr-layout');
      if(added) Object.keys(added).forEach(function(id){ buildCopy(id, added[id]); });
      if(deleted) Object.keys(deleted).forEach(function(id){
        var v = deleted[id], el = byId.get(id);
        if(!plain(v) || Object.keys(v).join(' ') !== 'tag' || !eligible(el) || el.localName !== v.tag) return;
        setDeleted(el, true);
      });
      if(found) Object.keys(found).forEach(function(id){
        var v = found[id], el = byId.get(id) || copyEl.get(id);
        if(!plain(v) || !clean(v) || !eligible(el)) return;
        apply(el, v);
      });
    })();

    var framed = window.parent !== window && !root.classList.contains('embed');
    if(!framed || !/^https?:$/.test(location.protocol)) return;
    var asked = false, on = false, marked = [], sel = [], armed = false, shownTopic = -1;
    var handles = [], guides = [], raf = 0, press = null, swallow = false, hover = null, look = null, nudge = null;
    var lastSelection = '';
    function buildsOff(){ return document.body.classList.contains('builds-off'); }
    // The undo and redo history (Task 16d): per topic, in this document only. One step per hand-edit message posted for a
    // person's gesture (an undo's or redo's own post, and a put-back, push none).
    var history = new Map(), replaying = false;
    var STEP_TYPES = ['htmlit:layout-edit', 'htmlit:layout-edits', 'htmlit:hand-edit'];
    function post(m){
      if(!asked) return;
      try{ window.parent.postMessage(m, location.origin); }catch(e){}
      if(!replaying && STEP_TYPES.indexOf(m.type) >= 0) record(m);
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
      return {el:el, id:hid(el), before:stylesOf(el), inline:inlineOf(el), flexed:flexed.has(el), tx:t[0], ty:t[1],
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
      postSelection();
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
        if(!found){ found = {el:el, id:hid(el), before:stylesOf(el)}; nudge.items.push(found); }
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
    // The selection bar (#406's SelectionBar), heard as {cmd:'hand', op, value?}: fill, border, front, back, duplicate and
    // delete, each one gesture. Fill, border, front and back change every selected element and post as a move does;
    // duplicate and delete act on the outermost selected elements and post one htmlit:hand-edit.
    var COLOUR_LITERAL = /(?<!&)#[0-9a-f]{3,8}\b|rgba?\([^)]*\)/gi;
    var NUM = '(\\d{1,3}(?:\\.\\d+)?)', ALPHA_NUM = '(\\d*\\.?\\d+%?)';
    var RGB_COMMA = new RegExp('^rgba?\\(\\s*' + NUM + '\\s*,\\s*' + NUM + '\\s*,\\s*' + NUM + '\\s*(?:,\\s*' + ALPHA_NUM + '\\s*)?\\)$', 'i');
    var RGB_SPACE = new RegExp('^rgba?\\(\\s*' + NUM + '\\s+' + NUM + '\\s+' + NUM + '\\s*(?:\\/\\s*' + ALPHA_NUM + '\\s*)?\\)$', 'i');
    function channelOf(v){ var n = Number(v); return isFinite(n) && n >= 0 && n <= 255 ? Math.round(n) : null; }
    function alphaOf(v){
      if(v === undefined) return 1;
      var pct = v.slice(-1) === '%', n = Number(pct ? v.slice(0, -1) : v);
      if(!isFinite(n)) return null;
      var a = pct ? n / 100 : n;
      return a >= 0 && a <= 1 ? a : null;
    }
    // textStyle.ts parseColor and toHex: a literal hex, rgb() or rgba() colour, as lower-case hex.
    function parseColour(v){
      v = v.trim();
      var hex = /^#([0-9a-f]{3}|[0-9a-f]{4}|[0-9a-f]{6}|[0-9a-f]{8})$/i.exec(v);
      if(hex){
        var h = hex[1].toLowerCase();
        if(h.length <= 4) h = h.split('').map(function(c){ return c + c; }).join('');
        var at = function(i){ return parseInt(h.slice(i, i + 2), 16); };
        return {r:at(0), g:at(2), b:at(4), a:h.length === 8 ? at(6) / 255 : 1};
      }
      var m = RGB_COMMA.exec(v) || RGB_SPACE.exec(v);
      if(!m) return null;
      var r = channelOf(m[1]), g = channelOf(m[2]), b = channelOf(m[3]), a = alphaOf(m[4]);
      return r === null || g === null || b === null || a === null ? null : {r:r, g:g, b:b, a:a};
    }
    function hex2(n){ return Math.round(n).toString(16).padStart(2, '0'); }
    function hexOf(c){ var a = Math.round(c.a * 255); return '#' + hex2(c.r) + hex2(c.g) + hex2(c.b) + (a < 255 ? hex2(a) : ''); }
    // textStyle.ts deckSwatches: the colours the deck's css and the topic on screen use, most used first, black and
    // white last, at most 10.
    function swatches(){
      var counts = new Map(), sec = activeSection(), max = 10;
      ((deckCss + '\n' + (sec ? sec.outerHTML : '')).match(COLOUR_LITERAL) || []).forEach(function(l){
        var c = parseColour(l);
        if(!c || c.a === 0) return;
        var h = hexOf(c);
        counts.set(h, (counts.get(h) || 0) + 1);
      });
      var ranked = Array.from(counts.entries()).sort(function(x, y){ return y[1] - x[1]; }).map(function(e){ return e[0]; });
      var basics = ['#000000', '#ffffff'].filter(function(h){ return ranked.slice(0, max).indexOf(h) < 0; });
      return ranked.filter(function(h){ return basics.indexOf(h) < 0; }).slice(0, max - basics.length).concat(basics);
    }
    function holdsCanvas(el){ return el.localName === 'canvas' || !!el.querySelector('canvas'); }
    // The hand value every element of the list carries, else null.
    function shared(list, p){
      var v = null;
      for(var i = 0; i < list.length; i++){
        var s = current.get(list[i]), x = s && s[p] ? s[p] : null;
        if(!x || (v !== null && x !== v)) return null;
        v = x;
      }
      return v;
    }
    // What the bar shows: posted whenever the selection, its elements' hand fill or border, or editing changes.
    function postSelection(){
      if(!asked) return;
      var list = on ? sel.filter(function(el){ return el.isConnected; }) : [];
      var m = {type:'htmlit:selection', version:1, count:list.length, fill:shared(list, 'background-color'),
               'border':shared(list, 'border-color'), canDuplicate:!list.some(holdsCanvas),
               swatches:list.length ? swatches() : []};
      var key = JSON.stringify(m);
      if(key === lastSelection) return;
      lastSelection = key;
      post(m);
    }
    function restyle(list, change){
      var items = [];
      list.forEach(function(el){
        var before = stylesOf(el);
        apply(el, change(el, copyOf(before) || {}));
        var after = stylesOf(el);
        if(norm(after) !== norm(before)) items.push({id:hid(el), before:before, styles:after});
      });
      place();
      postItems(items);
      postSelection();
    }
    // A visible top line, by the computed style (a line of none, hidden or 0 width shows nothing).
    function showsLine(el){
      var cs = getComputedStyle(el), st = cs.getPropertyValue('border-top-style');
      return st !== 'none' && st !== 'hidden' && parseFloat(cs.getPropertyValue('border-top-width')) > 0;
    }
    // #406's stackingStyles: one z-index above (front) or below (back) every hand z-index on the topic, at least 1 or at
    // most -1, the same for every target; a static target also gets position: relative.
    function stack(list, to){
      var topic = topicOf(list[0]), top = 0, bottom = 0;
      current.forEach(function(s, el){
        if(!s['z-index'] || !el.isConnected || topicOf(el) !== topic) return;
        top = Math.max(top, Number(s['z-index'])); bottom = Math.min(bottom, Number(s['z-index']));
      });
      var z = String(Math.min(Z_LIMIT, Math.max(-Z_LIMIT, to === 'front' ? top + 1 : bottom - 1)));
      var statics = list.map(function(el){ return getComputedStyle(el).position === 'static'; });
      restyle(list, function(el, s){
        s['z-index'] = z;
        if(statics[list.indexOf(el)]) s.position = 'relative';
        return s;
      });
    }
    function nextCopyId(topic){
      for(var n = 1; n <= COPY_MAX; n++){ var id = topic + '/h' + n; if(!copyEl.has(id)) return id; }
      return null;
    }
    // Duplicate (#406's duplicateElements): a copy of each target, absolutely placed so it shows 16 canvas px right of
    // and below the target at its rendered size (measured after it is in, so a transformed ancestor never misplaces it),
    // with the target's own hand fill, line and z-index. Copies push nothing aside; the selection becomes the copies.
    function duplicate(list){
      var targets = outermost(list);
      if(!targets.length || targets.some(holdsCanvas)) return;
      var made = [], layoutItems = [], addedItems = [];
      targets.forEach(function(t){
        var topic = topicOf(t), id = topic ? nextCopyId(topic) : null, parent = t.parentElement;
        var from = copyIdOf.has(t) ? copyEntry.get(copyIdOf.get(t)) : null;
        var of = from ? from.of : idOf.get(t);
        if(!id || !parent || !(of || (from && from.kind !== 'copy'))) return;
        var c = cleanClone(t), entry = from && from.kind !== 'copy' ? {kind:from.kind, text:from.text}
          : {kind:'copy', of:of, tag:t.localName, texts:textsOf(c), hidden:hiddenOf(c)};
        var k = kOf(t), r = t.getBoundingClientRect(), own = current.get(t) || {};
        insertCopy(id, entry, c, parent);
        var s = {position:'absolute', left:'0px', top:'0px', width:clamp(Math.round(r.width / k), 8, CANVAS_W) + 'px',
                 height:clamp(Math.round(r.height / k), 8, CANVAS_H) + 'px'};
        ['background-color', 'border-color', 'border-width', 'border-style', 'z-index'].forEach(function(p){ if(own[p]) s[p] = own[p]; });
        apply(c, s);
        var kc = kOf(c), at = c.getBoundingClientRect();
        s.left = whole(Math.round((r.left + COPY_OFFSET * k - at.left) / kc), CANVAS_W) + 'px';
        s.top = whole(Math.round((r.top + COPY_OFFSET * k - at.top) / kc), CANVAS_W) + 'px';
        apply(c, s);
        made.push(c);
        addedItems.push({id:id, before:null, entry:copyOf(entry)});
        layoutItems.push({id:id, before:null, styles:stylesOf(c)});
      });
      if(!made.length) return;
      mark();
      setSelection(made, true);
      post({type:'htmlit:hand-edit', version:1, layout:layoutItems, added:addedItems, deleted:[]});
    }
    // Delete (#406's deleteElements): a built element is hidden in place and keeps its footprint; a copy goes.
    function erase(list){
      var layoutItems = [], addedItems = [], deletedItems = [];
      outermost(list).forEach(function(t){
        var cid = copyIdOf.get(t);
        if(cid){
          var before = stylesOf(t);
          if(before) layoutItems.push({id:cid, before:before, styles:null});
          addedItems.push({id:cid, before:copyOf(copyEntry.get(cid)), entry:null});
          dropCopy(cid);
        } else {
          setDeleted(t, true);
          deletedItems.push({id:idOf.get(t), before:null, entry:{tag:t.localName}});
        }
      });
      if(!layoutItems.length && !addedItems.length && !deletedItems.length) return;
      setHover(null);
      setSelection([], false);
      mark();
      place();
      post({type:'htmlit:hand-edit', version:1, layout:layoutItems, added:addedItems, deleted:deletedItems});
    }
    // Add text box and Add box (Task 16c): one new element, the last child of the topic on screen, centred, selected and
    // armed, never typing. One htmlit:hand-edit holds its layout entry and its added entry.
    function lineColour(sec){
      var found = swatches().filter(function(h){ var c = parseColour(h), l = c ? luminance(c) : 0; return l > 0.8 && l < 1; })[0];
      return found || FALLBACK_LINE;
    }
    function luminance(c){
      function lin(v){ var x = v / 255; return x <= 0.03928 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4); }
      return 0.2126 * lin(c.r) + 0.7152 * lin(c.g) + 0.0722 * lin(c.b);
    }
    function addElement(kind){
      if(!on || !buildsOff() || typingEl()) return;
      if(press && !press.done){
        if(press.drag) return;
        press.done = true; press.cancelled = true;
      }
      var sec = activeSection(), topic = sec ? sec.dataset.slideId : null;
      if(!sec || !topic || secOf.get(topic) !== sec) return;
      var id = nextCopyId(topic);
      if(!id) return;
      flushNudge();
      var size = kind === 'text' ? NEW_TEXT_SIZE : NEW_BOX_SIZE, cls = lookClass(kind);
      var entry = {kind:kind, text:kind === 'text' ? 'Text' : ''};
      var s = {position:'absolute', left:whole(Math.round((sec.offsetWidth - size.w) / 2), CANVAS_W) + 'px',
               top:whole(Math.round((sec.offsetHeight - size.h) / 2), CANVAS_W) + 'px', width:size.w + 'px', height:size.h + 'px'};
      if(kind === 'box' && !cls){
        s['background-color'] = '#ffffff'; s['border-color'] = lineColour(sec); s['border-width'] = '1px'; s['border-style'] = 'solid';
      }
      var c = document.createElement('div');
      if(cls) c.className = cls;
      insertCopy(id, entry, c, sec);
      apply(c, s);
      mark();
      setSelection([c], true);
      post({type:'htmlit:hand-edit', version:1, layout:[{id:id, before:null, styles:stylesOf(c)}],
            added:[{id:id, before:null, entry:copyOf(entry)}], deleted:[]});
    }
    function hand(op, value){
      if(op === 'add-text' || op === 'add-box'){ addElement(op === 'add-text' ? 'text' : 'box'); return; }
      if(!on || !buildsOff() || typingEl() || !sel.length) return;
      if(press && !press.done){
        if(press.drag) return;
        press.done = true; press.cancelled = true;
      }
      var list = sel.filter(function(el){ return el.isConnected && selectable(el); });
      if(!list.length) return;
      var colour = typeof value === 'string' && hexOk(value);
      if(op === 'fill'){
        if(!(colour || value === 'transparent')) return;
        flushNudge();
        restyle(list, function(el, s){ s['background-color'] = value; return s; });
      } else if(op === 'border'){
        if(!(colour || value === 'none')) return;
        flushNudge();
        var lined = list.map(showsLine);
        restyle(list, function(el, s){
          if(value === 'none'){ s['border-style'] = 'none'; return s; }
          s['border-color'] = value;
          if(!lined[list.indexOf(el)]){ s['border-width'] = '1px'; s['border-style'] = 'solid'; }
          return s;
        });
      } else if(op === 'front' || op === 'back'){ flushNudge(); stack(list, op); }
      else if(op === 'duplicate'){ flushNudge(); duplicate(list); }
      else if(op === 'delete'){ flushNudge(); erase(list); }
    }
    // The grab band (Task 16e, #406 §6.3): while an element is open for typing, four fixed strips on <body> ring the outside
    // of its border box (for a run, the box of its words), BAND_PX wide. A press on one commits the typing, then a drag moves
    // the innermost selectable holding the element, and a click selects it armed. Never inside a section.
    var band = [], bandOpen = null, bandRaf = 0;
    function hideBand(){
      band.forEach(function(b){ b.remove(); });
      band = []; bandOpen = null;
      if(bandRaf){ cancelAnimationFrame(bandRaf); bandRaf = 0; }
    }
    function placeBand(){
      bandRaf = 0;
      var el = on ? typingEl() : null;
      if(!el || !el.isConnected){ hideBand(); return; }
      if(!band.length){
        for(var i = 0; i < 4; i++){
          var b = document.createElement('div');
          b.className = 'tellr-grab-band';
          b.setAttribute('aria-hidden', 'true');
          b.style.cssText = 'position:fixed; z-index:2147482997; cursor:move; background:transparent; box-sizing:border-box';
          document.body.appendChild(b);
          band.push(b);
        }
      }
      bandOpen = el;
      // a run being typed in has no element of its own: its words' box (text_edit.py's page event), else the element's
      var ask = {el:el, rect:null}, r = null;
      try{ document.dispatchEvent(new CustomEvent('tellr:typing-box', {detail:ask})); }catch(e){}
      r = ask.rect ? {left:ask.rect.left, top:ask.rect.top, right:ask.rect.right, bottom:ask.rect.bottom,
                      width:ask.rect.right - ask.rect.left, height:ask.rect.bottom - ask.rect.top} : el.getBoundingClientRect();
      var w = r.width + 2 * BAND_PX;
      var boxes = [[r.left - BAND_PX, r.top - BAND_PX, w, BAND_PX], [r.left - BAND_PX, r.bottom, w, BAND_PX],
                   [r.left - BAND_PX, r.top, BAND_PX, r.height], [r.right, r.top, BAND_PX, r.height]];
      band.forEach(function(b, i){
        b.style.left = boxes[i][0] + 'px'; b.style.top = boxes[i][1] + 'px';
        b.style.width = boxes[i][2] + 'px'; b.style.height = boxes[i][3] + 'px';
      });
      bandRaf = requestAnimationFrame(placeBand);
    }
    window.addEventListener('focusin', function(){ if(on && typingEl() && !bandRaf) placeBand(); }, true);
    window.addEventListener('focusout', function(ev){ if(bandOpen && ev.target === bandOpen) hideBand(); }, true);
    function setOn(value){
      if(value){
        if(!asked || !buildsOff()) return;   // a hand layout is for the whole slide, so it waits for builds off
        on = true; shownTopic = state.topic; addLook(); root.classList.add('tellr-layout-on'); document.body.classList.toggle('tellr-edit-on', root.classList.contains('tellr-text-on') || root.classList.contains('tellr-layout-on')); mark();
      } else {
        cancel(); flushNudge(); setSelection([], false); hideGuides(); setHover(null); hideBand();
        on = false; root.classList.remove('tellr-layout-on'); document.body.classList.toggle('tellr-edit-on', root.classList.contains('tellr-text-on') || root.classList.contains('tellr-layout-on')); unmark();
      }
    }
    function pressHolds(el){
      return !!press && !press.done && ((press.items || []).some(function(it){ return it.el === el || el.contains(it.el); })
                                        || (!!press.item && (press.item.el === el || el.contains(press.item.el))));
    }
    function setLayout(id, styles){
      var el = byId.get(id) || copyEl.get(id);
      if(!eligible(el)) return;
      if(pressHolds(el)) cancel();
      apply(el, styles);
      place();
      postSelection();
    }
    // The frame's put-backs of a refused Duplicate or Delete: one copy, or one delete, set in place. They post no edit.
    function setAdded(id, entry){
      if(typeof id !== 'string' || !ADDED_ID.test(id)) return;
      var old = copyEl.get(id), keep = old ? stylesOf(old) : null, at = old ? sel.indexOf(old) : -1;
      if(old && pressHolds(old)) cancel();
      if(entry === null) dropCopy(id);
      else {
        // An element already on the slide keeps its place and look: its stored layout stays applied to the new one.
        var made = buildCopy(id, entry);
        if(!made) return;
        if(keep) apply(made, keep);
        if(at >= 0){ var next = sel.slice(); next[at] = made; setSelection(next, armed); }
      }
      afterPutBack();
    }
    function setGone(id, entry){
      var el = byId.get(id);
      if(!eligible(el) || (entry !== null && entry.tag !== el.localName)) return;
      if(pressHolds(el)) cancel();
      setDeleted(el, entry !== null);
      afterPutBack();
    }
    function afterPutBack(){
      var kept = sel.filter(function(el){ return el.isConnected && selectable(el); });
      if(kept.length !== sel.length) setSelection(kept, armed);
      if(on) mark();
      place();
      postSelection();
    }

    // Undo and redo (Task 16d, #406's handCommand and stepHistory): one undo and one redo stack per topic. A step is the
    // message the deck posted for the gesture; an undo applies it backwards and posts the same type with every before and
    // after swapped, a redo applies it forwards and posts it again as first posted. Built text's steps are text_edit.py's:
    // it raises tellr:text-step on a commit, and applies and posts an undo or redo when this block raises tellr:text-undo.
    function topicOfId(id){ var m = typeof id === 'string' ? /^([^/]+)\//.exec(id) : null; return m ? m[1] : null; }
    function stacks(topic){
      var h = history.get(topic);
      if(!h){ h = {u:[], r:[]}; history.set(topic, h); }
      return h;
    }
    function itemsOf(m){
      if(m.type === 'htmlit:layout-edit') return {layout:[{id:m.id, before:m.before, styles:m.styles}], added:[], deleted:[]};
      if(m.type === 'htmlit:layout-edits') return {layout:m.items, added:[], deleted:[]};
      return {layout:m.layout, added:m.added, deleted:m.deleted};
    }
    function record(m){
      var it = itemsOf(m), first = it.layout.concat(it.added, it.deleted)[0];
      var topic = first ? topicOfId(first.id) : null;
      if(!topic) return;
      var h = stacks(topic);
      h.u.push({msg:JSON.parse(JSON.stringify(m))});
      h.r = [];
    }
    // A text_edit.py commit on built text.
    document.addEventListener('tellr:text-step', function(ev){
      var d = ev.detail, topic = d ? topicOfId(d.id) : null;
      if(!asked || !topic || typeof d.old !== 'string' || typeof d.before !== 'string' || typeof d.text !== 'string') return;
      var h = stacks(topic);
      h.u.push({text:{id:d.id, old:d.old, before:d.before, text:d.text}});
      h.r = [];
    });
    // A put-back the host sent: the topic's history goes (the save it undoes was refused).
    function forget(id){ var t = topicOfId(id); if(t) history.delete(t); }
    document.addEventListener('tellr:text-putback', function(ev){ if(ev.detail) forget(ev.detail.id); });
    function sameJson(a, b){
      function canon(v){
        if(Array.isArray(v)) return v.map(canon);
        if(!v || typeof v !== 'object') return v;
        var o = {};
        Object.keys(v).sort().forEach(function(k){ o[k] = canon(v[k]); });
        return o;
      }
      return JSON.stringify(canon(a === undefined ? null : a)) === JSON.stringify(canon(b === undefined ? null : b));
    }
    // #406's C22: a step applies only to the state it left (its after for an undo, its before for a redo).
    function stepShows(m, redo){
      var it = itemsOf(m);
      return it.layout.every(function(x){
        var el = byId.get(x.id) || copyEl.get(x.id), want = redo ? x.before : x.styles;
        return el ? norm(stylesOf(el)) === norm(want) : norm(want) === norm(null);
      }) && it.added.every(function(x){
        return sameJson(copyEntry.get(x.id) || null, redo ? x.before : x.entry);
      }) && it.deleted.every(function(x){
        var el = byId.get(x.id);
        return !!(el && el.hasAttribute('data-tellr-deleted')) === ((redo ? x.before : x.entry) !== null);
      });
    }
    function applyStep(m, redo){
      var it = itemsOf(m);
      it.added.forEach(function(x){ setAdded(x.id, redo ? x.entry : x.before); });
      it.deleted.forEach(function(x){ setGone(x.id, redo ? x.entry : x.before); });
      it.layout.forEach(function(x){ setLayout(x.id, redo ? x.styles : x.before); });
      afterPutBack();
    }
    // Rule 7: the same type, each item's before and after swapped, in the step's item order.
    function swapped(m){
      function sw(x, key){ var o = {id:x.id, before:x[key]}; o[key] = x.before; return o; }
      if(m.type === 'htmlit:layout-edit') return {type:m.type, version:1, id:m.id, before:m.styles, styles:m.before};
      if(m.type === 'htmlit:layout-edits') return {type:m.type, version:1, items:m.items.map(function(x){ return sw(x, 'styles'); })};
      return {type:m.type, version:1, layout:m.layout.map(function(x){ return sw(x, 'styles'); }),
              added:m.added.map(function(x){ return sw(x, 'entry'); }), deleted:m.deleted.map(function(x){ return sw(x, 'entry'); })};
    }
    function undoRedo(redo){
      flushNudge();
      var sec = activeSection(), topic = sec ? sec.dataset.slideId : null;
      if(!topic || !history.has(topic)) return;
      var h = history.get(topic), from = redo ? h.r : h.u, to = redo ? h.u : h.r, step = from[from.length - 1];
      if(!step) return;
      if(step.text){
        var d = {id:step.text.id, old:step.text.old, before:step.text.before, text:step.text.text, redo:redo, ok:false};
        try{ document.dispatchEvent(new CustomEvent('tellr:text-undo', {detail:d})); }catch(e){}
        if(!d.ok){ history.delete(topic); return; }
      } else {
        if(!stepShows(step.msg, redo)){ history.delete(topic); return; }
        applyStep(step.msg, redo);
        replaying = true;
        try{ post(redo ? JSON.parse(JSON.stringify(step.msg)) : swapped(step.msg)); } finally { replaying = false; }
      }
      from.pop(); to.push(step);
    }
    // #406's handCommand: Cmd or Ctrl and not Alt; z undoes, Shift+z redoes, Ctrl+y redoes.
    function undoKey(ev){
      if(ev.altKey || !(ev.metaKey || ev.ctrlKey) || typeof ev.key !== 'string') return null;
      var k = ev.key.toLowerCase();
      if(k === 'z') return ev.shiftKey ? 'redo' : 'undo';
      if(k === 'y' && ev.ctrlKey) return 'redo';
      return null;
    }
    // text_edit.py's typed commit inside an added element (a separate patch, so a page event): this block keeps its entry
    // in step and posts the one htmlit:hand-edit; text_edit.py posts no text edit for an added element.
    document.addEventListener('tellr:added-typed', function(ev){
      var d = ev.detail;
      if(!d || typeof d.id !== 'string' || !copyEl.has(d.id) || !addedOk(d.id, d.entry) || !(d.before === null || addedOk(d.id, d.before))) return;
      copyEntry.set(d.id, copyOf(d.entry));
      post({type:'htmlit:hand-edit', version:1, layout:[], added:[{id:d.id, before:copyOf(d.before), entry:copyOf(d.entry)}], deleted:[]});
    });
    window.addEventListener('message', function(ev){
      if(ev.source !== window.parent || ev.origin !== location.origin) return;
      var d = ev.data;
      if(!d || typeof d !== 'object' || d.type !== 'htmlit:host-cmd') return;
      if(d.cmd === 'state') asked = true;
      else if(d.cmd === 'layout-edit' && typeof d.value === 'boolean') setOn(d.value);
      else if(d.cmd === 'edit' && typeof d.value === 'boolean') setOn(d.value);
      else if(d.cmd === 'layout' && typeof d.id === 'string'
              && (d.styles === null || (typeof d.styles === 'object' && !Array.isArray(d.styles)))){ forget(d.id); setLayout(d.id, d.styles); }
      else if(d.cmd === 'hand' && 'string' === typeof d.op) hand(d.op, d.value);
      else if(d.cmd === 'added' && typeof d.id === 'string' && (d.entry === null || plain(d.entry))){ forget(d.id); setAdded(d.id, d.entry); }
      else if(d.cmd === 'deleted' && typeof d.id === 'string' && (d.entry === null || (plain(d.entry) && typeof d.entry.tag === 'string'))){ forget(d.id); setGone(d.id, d.entry); }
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
    // A run of words beside an element is text too (text_edit.py's runs, Task 16e): a page event asks it.
    function runHit(t, ev){
      var d = {target:t, x:ev.clientX, y:ev.clientY, hit:false};
      try{ document.dispatchEvent(new CustomEvent('tellr:text-at', {detail:d})); }catch(e){}
      return d.hit === true;
    }
    // A press waits to become a drag; what it does is decided on its release (#406's layoutPress and release).
    window.addEventListener('mousedown', function(ev){
      swallow = false;
      if(press){ cancel(); press = null; }   // a release the deck never saw (outside its frame): that gesture goes back
      if(!on || !ev.isTrusted || ev.button !== 0) return;
      flushNudge();
      var t = ev.target, typing = typingEl(), mods = ev.metaKey || ev.ctrlKey || ev.shiftKey;
      var base = {x:ev.clientX, y:ev.clientY, mods:mods, drag:false, moved:false, done:false};
      if(t && t.classList && t.classList.contains('tellr-grab-band')){
        // The grab band of an open element: the typing is saved first, then the press is a press on the element that holds it.
        var open = typing || bandOpen, holder = open ? innermost(open) : null;
        if(typing) typing.blur();
        hideBand();
        if(holder) press = Object.assign(base, {kind:'select', el:holder, onText:false});
        return;
      }
      if(typing && t && typing.contains(t)){
        if(!(ev.metaKey || ev.ctrlKey)) return;   // the caret, a word drag, or Shift's text extend: the browser's
        typing.blur();   // Cmd or Ctrl: the typing is saved first (text_edit.py commits on focusout), then it toggles
      }
      var target = handleTarget();
      if(target && t && handles.indexOf(t) >= 0){
        press = Object.assign(base, {kind:'resize', handle:t.getAttribute('data-handle'), el:target});
        return;
      }
      var el = innermost(t);
      if(el) press = Object.assign(base, {kind:'select', el:el, onText:!mods && (!!(t.closest && t.closest('[data-tellr-text]')) || runHit(t, ev))});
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
      // Undo and redo are the deck's even with nothing to undo (#406's handKey), never while typing or in a live drag.
      var uk = undoKey(ev);
      if(uk){
        if(typingEl() || document.querySelector('[contenteditable]') || (press && press.drag && !press.done)) return;
        if(press && !press.done){ press.done = true; press.cancelled = true; }
        ev.stopImmediatePropagation(); ev.preventDefault();
        undoRedo(uk === 'redo');
        return;
      }
      // Delete, Backspace and Cmd or Ctrl+D act on an armed selection only, never while typing (#406's handKey).
      var erase = ev.key === 'Delete' || ev.key === 'Backspace';
      var twin = !ev.altKey && (ev.metaKey || ev.ctrlKey) && (ev.key === 'd' || ev.key === 'D');
      if(erase || twin){
        if(!armed || !sel.length || typingEl() || (press && press.drag && !press.done)) return;
        ev.stopImmediatePropagation(); ev.preventDefault();
        hand(erase ? 'delete' : 'duplicate');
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
