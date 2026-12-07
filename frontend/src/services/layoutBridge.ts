/**
 * The edit bridge's layout mode (movable boxes): select, move, resize, snap, marquee, measure and
 * apply.
 *
 * LAYOUT_BRIDGE_CHUNK is plain browser JS, spliced inside EDIT_BRIDGE_SCRIPT's IIFE
 * (slideDocument.ts), so it shares the bridge's `session`, `pointed`, `start`, `exit`, `post`,
 * `unitOf`, `postPoint`, `isStringArray` and constants; the bridge's edit-pointed handler sets this
 * chunk's `pointedHandles`. It is written like the bridge (`var`, `function`, no arrow functions),
 * with no backtick, no `${` but the interpolation of HAND_ATTR, no backslash and no closing script
 * tag, because it is a template literal inside a <script>.
 * It imports nothing from slideDocument.ts (PLAN-CORRECTIONS C6).
 *
 * The stage switches it on with `tellr:edit-layout {enabled: true, scale}` (window.parent only).
 * While it is off, every listener here does nothing and the bridge is exactly as before. While it
 * is on:
 *   - Every press posts `tellr:edit-point` first (Shift is additive too, C16). A plain press
 *     outside the open box commits it, is default-prevented and opens nothing yet. Once the pointer
 *     has moved 4 screen px it is a move of the pressed pointable (or of the pointed set, when that
 *     element is in it), written live through each element's inline `translate`, so the deck's own
 *     `transform` stays, and clamped so the union stays inside 1280x720. The release posts one
 *     `tellr:edit-layout-change`. A release without movement on text opens its box, with the
 *     caret at the press, focused during that mouseup, so the next key is the box's.
 *   - With exactly one element pointed (the last `tellr:edit-pointed`) and no box open, eight
 *     handles sit on its outline, unless it takes no width or height (a table part, display
 *     contents, a non-replaced inline box) or that edit-pointed carried `handles: false` (the
 *     stage's set is not armed: a click that opened text). A press on one points at the element
 *     (never additively), and a drag resizes it: the dragged edge follows the pointer and the
 *     other size is pinned, both through the element's own width and height; margin-right /
 *     margin-bottom, `flex: none` and `max-width: none` keep its footprint, so nothing else moves;
 *     and a translate holds the opposite edge still (also under a deck transform that depends on
 *     the size). A corner keeps the proportions of an img, an svg, a canvas or a box holding only
 *     a canvas. It is clamped to 24x16 (never below its start), to the slide and to its own px min
 *     and max sizes. The release posts `tellr:edit-layout-change {kind: 'resize'}` with every
 *     property set.
 *   - A move or a resize snaps, within 6 slide px, to the slide's edges and centre lines, the slide
 *     root's content box, and the edges and centres of the other pointables (not the moving
 *     elements, their ancestors or their descendants): a move snaps its union's edges and centres,
 *     a resize only its moving edges. A pink guide marks each target a write lines up with. Alt
 *     turns snapping and the guides off.
 *   - A press on the background that moves draws a selection rectangle; the release posts
 *     `tellr:edit-marquee` with the outermost pointables wholly inside it. It never snaps.
 *   - Inside the open box a press is the browser's own (caret, drag-select, Shift-extend). The
 *     open box has a grab band along its outline that moves it, committing it first.
 *   - `tellr:edit-measure` is answered with `tellr:edit-measured`; `tellr:edit-apply` sets style
 *     attributes and hand markers exactly as the stored slide holds them; `tellr:edit-open` opens a
 *     unit with its whole text selected.
 *   - Switching it off mid-gesture drops the gesture: each moved or resized element's style
 *     attribute goes back to its text from before the gesture (or none, when it had none), and
 *     nothing is posted (spec section 6.1). So does a move or a resize brought back to its start.
 * Everything the mode draws (the band, the handles, the guides and the rectangle) lives in one
 * div[data-tellr-overlay], the last child of <body>, styled inline (EDIT_BRIDGE_STYLE only styles
 * units and pointables): it is never a unit, a pointable or the slide root, so no commit or
 * measurement ever sees it.
 *
 * Known limits of the resize's footprint: in block flow, shrinking a height whose margin-bottom
 * collapses with a following positive margin-top moves the content below by up to that margin; a
 * deck `!important` width or height, or a deck `scale` transform on the element, defeats it; and
 * Chart.js rewrites a chart canvas's own inline size, so resizing the canvas itself (not its
 * wrapper) may not stick.
 */
import { HAND_ATTR } from './handLayout';

export const LAYOUT_BRIDGE_CHUNK = `
  // ── layout mode (movable boxes): spliced from layoutBridge.ts ──

  var HAND_ATTR = '${HAND_ATTR}';
  var SLIDE_W = 1280;
  var SLIDE_H = 720;
  var DRAG_PX = 4; // screen px from the press before it is a drag
  var BAND_PX = 6; // screen px: the open box's grab band
  var HANDLE_PX = 10; // screen px: a resize handle's side
  var GUIDE_PX = 1; // screen px: a guide's thickness
  var SNAP_PX = 6; // slide px: how near an edge or centre snaps (spec section 6.5)
  var ALIGNED_PX = 0.5; // slide px: how near a candidate is to a target to show its guide
  var MIN_W = 24; // slide px: the smallest border box a resize makes
  var MIN_H = 16;
  var MARGIN_LIMIT = 1280; // margin-right and margin-bottom are in [-1280, 1280] (validateHandStyles)
  var MAX_TARGETS = 20;
  var MAX_MARQUEE_IDS = 200;
  var MAX_MEASURED = 20;
  var MAX_APPLY = 200;
  var POSITIONS = ['static', 'relative', 'absolute', 'fixed', 'sticky'];
  var IN_FLOW = ['static', 'relative', 'sticky'];
  var LAYOUT_MESSAGES = ['tellr:edit-layout', 'tellr:edit-measure', 'tellr:edit-apply', 'tellr:edit-open'];
  var OVERLAY_ATTR = 'data-tellr-overlay';
  var BAND_ATTR = 'data-tellr-band';
  var MARQUEE_ATTR = 'data-tellr-marquee';
  var HANDLE_ATTR = 'data-tellr-handle';
  var GUIDE_ATTR = 'data-tellr-guide';
  // The resize handles, in the order they are made (a later one lies over an earlier one).
  var HANDLES = ['nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w'];
  var HANDLE_CURSORS = {
    nw: 'nwse-resize', se: 'nwse-resize', ne: 'nesw-resize', sw: 'nesw-resize',
    n: 'ns-resize', s: 'ns-resize', e: 'ew-resize', w: 'ew-resize'
  };
  // A replaced inline element takes a width and a height; any other inline one does not.
  var REPLACED = ['img', 'svg', 'canvas', 'video', 'iframe', 'object', 'embed'];
  // A corner keeps the proportions of these (and of an element whose only element child is a canvas).
  var KEEPS_RATIO = ['img', 'svg', 'canvas'];
  // Inline and !important: the frame contract gives every child of <body> position:absolute
  // !important, and the deck's CSS may style any div.
  var OVERLAY_STYLE =
    'position:fixed!important;inset:0!important;width:100%!important;height:100%!important;' +
    'margin:0!important;padding:0!important;border:0!important;background:none!important;' +
    'pointer-events:none!important;z-index:2147483647!important;transform:none!important;translate:none!important';
  var PART_STYLE =
    'position:absolute!important;margin:0!important;padding:0!important;box-sizing:border-box!important;' +
    'transform:none!important;translate:none!important;';
  var BAND_STYLE = PART_STYLE +
    'border:0!important;background:transparent!important;pointer-events:auto!important;cursor:move!important';
  var MARQUEE_STYLE = PART_STYLE +
    'border:1px solid #2563eb!important;background:rgba(37, 99, 235, 0.08)!important;pointer-events:none!important';
  var HANDLE_STYLE = PART_STYLE +
    'border:1px solid #2563eb!important;background:#ffffff!important;pointer-events:auto!important;cursor:';
  var GUIDE_STYLE = PART_STYLE + 'border:0!important;background:#ec4899!important;pointer-events:none!important';

  var layout = { enabled: false, scale: 1 };
  var overlay = null; // div[data-tellr-overlay] while layout mode is on
  var band = null; // the grab band's four strips while a box is open in layout mode
  var handles = null; // the eight resize handles, in HANDLES order, while they show
  var handled = null; // the element the handles are on
  // False while the last tellr:edit-pointed carried handles: false (the stage's set is not armed),
  // set by the bridge's edit-pointed handler: then no handles show, whatever is pointed.
  var pointedHandles = true;
  var guides = []; // the guides of the last live write of a move or a resize
  // The press being followed until its release:
  //   { kind: 'move' | 'resize' | 'marquee', x0, y0, target, additive, opens, targets, handle, live,
  //     moved, snap, rect, box }, and while live: a move's u0, dx, dy; a resize's ax, ay, ratio,
  //     translate, styles, changed, valid
  var gesture = null;
  var swallowClick = false; // the click that ends a move, a resize or a marquee is not the slide's

  function finiteNumber(v) {
    return typeof v === 'number' && isFinite(v);
  }

  function clamp(n, lo, hi) {
    return n < lo ? lo : n > hi ? hi : n;
  }

  // A whole px, never -0.
  function whole(n) {
    return Math.round(n) + 0;
  }

  function pointableOf(node) {
    return node && node.closest ? node.closest(POINTABLE) : null;
  }

  // The first element carrying each point id, found by attribute (never a selector built from an id).
  function pointablesById() {
    var map = Object.create(null);
    var els = document.querySelectorAll(POINTABLE);
    for (var i = 0; i < els.length; i++) {
      var id = els[i].getAttribute(POINT_ATTR);
      if (!(id in map)) map[id] = els[i];
    }
    return map;
  }

  function boxOf(el) {
    var r = el.getBoundingClientRect();
    return { x: r.x, y: r.y, width: r.width, height: r.height };
  }

  function containedByAny(list, el) {
    for (var i = 0; i < list.length; i++) {
      if (list[i].contains(el)) return true;
    }
    return false;
  }

  // Whether el is one of the elements in list, around one or inside one.
  function relatedToAny(list, el) {
    for (var i = 0; i < list.length; i++) {
      if (list[i].contains(el) || el.contains(list[i])) return true;
    }
    return false;
  }

  // The union of box u (null for none yet) and box r, as { left, top, right, bottom }.
  function grow(u, r) {
    if (!u) return { left: r.left, top: r.top, right: r.right, bottom: r.bottom };
    return {
      left: Math.min(u.left, r.left),
      top: Math.min(u.top, r.top),
      right: Math.max(u.right, r.right),
      bottom: Math.max(u.bottom, r.bottom)
    };
  }

  // The slide root, by findSlideRoot's rule: the first .slide, walked up to the child of <body>.
  function slideRoot() {
    var el = document.querySelector('.slide');
    if (!el) return document.body;
    while (el.parentElement && el.parentElement !== document.body) el = el.parentElement;
    return el.parentElement === document.body ? el : document.body;
  }

  // ── the overlay ──

  function ensureOverlay() {
    if (overlay && overlay.parentNode) return;
    overlay = document.createElement('div');
    overlay.setAttribute(OVERLAY_ATTR, '');
    overlay.setAttribute('style', OVERLAY_STYLE);
    document.body.appendChild(overlay);
    band = null;
    handles = null;
    guides = [];
  }

  function removeOverlay() {
    if (overlay && overlay.parentNode) overlay.parentNode.removeChild(overlay);
    overlay = null;
    band = null;
    handles = null;
    guides = [];
  }

  // value: the attribute's value ('' when not given).
  function overlayPart(attr, style, value) {
    var el = document.createElement('div');
    el.setAttribute(attr, value || '');
    el.setAttribute('style', style);
    overlay.appendChild(el);
    return el;
  }

  function removeParts(parts) {
    for (var i = 0; i < parts.length; i++) parts[i].remove();
  }

  function placePart(el, left, top, width, height) {
    el.style.setProperty('left', left + 'px', 'important');
    el.style.setProperty('top', top + 'px', 'important');
    el.style.setProperty('width', Math.max(0, width) + 'px', 'important');
    el.style.setProperty('height', Math.max(0, height) + 'px', 'important');
  }

  // Puts the overlay's parts where the slide now is: the grab band around the open box, or the
  // resize handles on the one pointed element when no box is open (never both). Called by start
  // and exit, on tellr:edit-pointed, edit-apply and layout mode on, on window resize, after each
  // live write of a move or a resize, and when a gesture ends.
  function placeParts() {
    placeBand();
    placeHandles();
  }

  // The grab band: four strips covering the ring between the open box's border box and that box
  // grown by BAND_PX screen px. Removed when no box is open in layout mode. Also placed after input
  // or a selection change in the open box.
  function placeBand() {
    if (!layout.enabled || !session || !overlay) {
      if (band) {
        removeParts(band);
        band = null;
      }
      return;
    }
    if (!band) {
      band = [];
      for (var k = 0; k < 4; k++) band.push(overlayPart(BAND_ATTR, BAND_STYLE));
    }
    var r = session.el.getBoundingClientRect();
    var w = BAND_PX / layout.scale;
    placePart(band[0], r.left - w, r.top - w, r.width + 2 * w, w);
    placePart(band[1], r.left - w, r.bottom, r.width + 2 * w, w);
    placePart(band[2], r.left - w, r.top, w, r.height);
    placePart(band[3], r.right, r.top, w, r.height);
  }

  // ── resize handles ──

  // Whether the element takes a width and a height: not display none or contents, no table part
  // (a table itself does), and not inline unless it is a replaced element.
  function resizable(el) {
    var display = getComputedStyle(el).display;
    if (display === 'none' || display === 'contents' || display.indexOf('table-') === 0) return false;
    return display !== 'inline' || REPLACED.indexOf(el.localName) !== -1;
  }

  // The element the handles go on: the one pointed element while no box is open, when it has a
  // box and takes a size and the last edit-pointed did not say handles: false; else null.
  function handleTarget() {
    if (!layout.enabled || !overlay || session || pointed.length !== 1 || !pointedHandles) return null;
    var el = pointablesById()[pointed[0]];
    return el && el.getClientRects().length > 0 && resizable(el) ? el : null;
  }

  // The point of box r a handle is centred on: its corner, or the middle of its edge.
  function handlePoint(r, name) {
    return {
      x: name.indexOf('w') !== -1 ? r.left : name.indexOf('e') !== -1 ? r.right : (r.left + r.right) / 2,
      y: name.indexOf('n') !== -1 ? r.top : name.indexOf('s') !== -1 ? r.bottom : (r.top + r.bottom) / 2
    };
  }

  // Eight squares of HANDLE_PX screen px on the handled element's outline, or none (placeParts).
  function placeHandles() {
    var el = handleTarget();
    if (!el) {
      if (handles) removeParts(handles);
      handles = null;
      handled = null;
      return;
    }
    if (!handles) {
      handles = [];
      for (var i = 0; i < HANDLES.length; i++) {
        handles.push(overlayPart(HANDLE_ATTR, HANDLE_STYLE + HANDLE_CURSORS[HANDLES[i]] + '!important', HANDLES[i]));
      }
    }
    handled = el;
    var r = el.getBoundingClientRect();
    var size = HANDLE_PX / layout.scale;
    for (var k = 0; k < handles.length; k++) {
      var c = handlePoint(r, HANDLES[k]);
      placePart(handles[k], c.x - size / 2, c.y - size / 2, size, size);
    }
  }

  // ── guides ──

  function removeGuides() {
    removeParts(guides);
    guides = [];
  }

  // The distinct targets that some candidate lies within ALIGNED_PX of.
  function alignedTargets(candidates, targets) {
    var out = [];
    for (var i = 0; i < targets.length; i++) {
      if (out.indexOf(targets[i]) !== -1) continue;
      for (var j = 0; j < candidates.length; j++) {
        if (Math.abs(targets[i] - candidates[j]) <= ALIGNED_PX) {
          out.push(targets[i]);
          break;
        }
      }
    }
    return out;
  }

  // A pink line GUIDE_PX screen px thick across the whole slide, centred on coordinate c of axis
  // ('x': a vertical line, 'y': a horizontal one) and kept inside the slide.
  function addGuide(axis, c) {
    var t = GUIDE_PX / layout.scale;
    var part = overlayPart(GUIDE_ATTR, GUIDE_STYLE, axis);
    if (axis === 'x') placePart(part, clamp(c - t / 2, 0, SLIDE_W - t), 0, t, SLIDE_H);
    else placePart(part, 0, clamp(c - t / 2, 0, SLIDE_H - t), SLIDE_W, t);
    guides.push(part);
  }

  // After a live write: a guide for each target a candidate x (xs) or y (ys) of the write lies on,
  // so the chosen snap shows and so does any other alignment it made. None while Alt is held.
  function showGuides(alt, xs, ys, snap) {
    removeGuides();
    if (alt) return;
    var gx = alignedTargets(xs, snap.x);
    var gy = alignedTargets(ys, snap.y);
    for (var i = 0; i < gx.length; i++) addGuide('x', gx[i]);
    for (var j = 0; j < gy.length; j++) addGuide('y', gy[j]);
  }

  // ── measuring ──

  // offsetWidth / offsetHeight; an SVG element has neither, so its box's size (C12).
  function sizeOf(el, rect) {
    if (typeof el.offsetWidth === 'number') return { width: el.offsetWidth, height: el.offsetHeight };
    var r = rect || el.getBoundingClientRect();
    return { width: r.width, height: r.height };
  }

  // One computed translate component in px: Npx, or N% of basis; null for any other form.
  function lengthPx(text, basis) {
    var unit = text.slice(-2) === 'px' ? 'px' : text.slice(-1) === '%' ? '%' : '';
    var digits = unit ? text.slice(0, -unit.length) : '';
    var n = digits === '' ? NaN : Number(digits);
    if (!isFinite(n)) return null;
    return unit === 'px' ? n : (n * basis) / 100;
  }

  // The element's computed translate in px: none is [0, 0], a missing y is 0, a % is of the
  // layout box, and any other form (calc) is [0, 0].
  function translateOf(el) {
    var value = getComputedStyle(el).getPropertyValue('translate').trim();
    if (!value || value === 'none') return [0, 0];
    var parts = value.split(' ');
    var size = sizeOf(el, null);
    var x = lengthPx(parts[0], size.width);
    var y = parts.length > 1 ? lengthPx(parts[1], size.height) : 0;
    return x === null || y === null ? [0, 0] : [x, y];
  }

  function listHas(text, separator, names) {
    var items = (text || '').split(separator);
    for (var i = 0; i < items.length; i++) {
      if (names.indexOf(items[i].trim()) !== -1) return true;
    }
    return false;
  }

  // Whether el is the containing block of its absolutely positioned descendants. The individual
  // translate, rotate and scale properties count as transform does: a hand move sets translate.
  function isContainingBlock(el) {
    var cs = getComputedStyle(el);
    if (cs.position !== 'static') return true;
    if (cs.transform !== 'none' || cs.perspective !== 'none' || cs.filter !== 'none') return true;
    if (cs.translate !== 'none' || cs.rotate !== 'none' || cs.scale !== 'none') return true;
    if (listHas(cs.contain, ' ', ['layout', 'paint', 'strict', 'content'])) return true;
    return listHas(cs.willChange, ',', ['transform', 'perspective', 'filter']);
  }

  // The containing block an absolutely positioned child of el's parent would get, up to and
  // including <body>; null for the initial containing block.
  function containingBlockOf(el) {
    for (var a = el.parentElement; a; a = a.parentElement) {
      if (isContainingBlock(a)) return a;
      if (a === document.body) break;
    }
    return null;
  }

  // The element's layout position (its own translate left out) from the padding edge of that
  // containing block. offsetLeft/Top only when offsetParent is that block: a static td or table is
  // an offsetParent that contains no absolute copy, and an SVG element has no offsetParent at all.
  function offsetOf(el, rect, t) {
    var cb = containingBlockOf(el);
    if (!cb) return { left: rect.left - t[0] + window.scrollX, top: rect.top - t[1] + window.scrollY };
    if (el instanceof HTMLElement && el.offsetParent === cb) return { left: el.offsetLeft, top: el.offsetTop };
    var c = cb.getBoundingClientRect();
    return {
      left: rect.left - t[0] - (c.left + cb.clientLeft) + cb.scrollLeft,
      top: rect.top - t[1] - (c.top + cb.clientTop) + cb.scrollTop
    };
  }

  function computedPx(value) {
    var n = parseFloat(value);
    return isFinite(n) ? n : 0;
  }

  // handLayout.ts's Measured.
  function measured(el) {
    var cs = getComputedStyle(el);
    var r = el.getBoundingClientRect();
    var t = translateOf(el);
    var position = POSITIONS.indexOf(cs.position) !== -1 ? cs.position : 'static';
    return {
      pointId: el.getAttribute(POINT_ATTR),
      rect: { x: r.x, y: r.y, width: r.width, height: r.height },
      offset: offsetOf(el, r, t),
      size: sizeOf(el, r),
      margin: {
        top: computedPx(cs.marginTop),
        right: computedPx(cs.marginRight),
        bottom: computedPx(cs.marginBottom),
        left: computedPx(cs.marginLeft)
      },
      border: { width: computedPx(cs.borderTopWidth), style: cs.borderTopStyle },
      position: position,
      inFlow: cs.display !== 'none' && IN_FLOW.indexOf(position) !== -1,
      translate: t
    };
  }

  // handLayout.ts's RootMeasured: the slide root's padding box (C13), or the initial containing
  // block's on a slide with no .slide.
  function rootMeasured() {
    var root = slideRoot();
    if (root === document.body) {
      var d = document.documentElement;
      return { rect: { x: 0, y: 0, width: d.clientWidth, height: d.clientHeight }, positioned: false };
    }
    var r = root.getBoundingClientRect();
    return {
      rect: { x: r.left + root.clientLeft, y: r.top + root.clientTop, width: root.clientWidth, height: root.clientHeight },
      positioned: getComputedStyle(root).position !== 'static'
    };
  }

  // ── the gesture ──

  // What a drag of p moves, fixed at the press: when p or an element around it is pointed, every
  // pointed element (outermost only, in document order), else p alone; p alone past MAX_TARGETS.
  function targetsFor(p) {
    var inSet = false;
    for (var a = p; a && a.nodeType === 1 && !inSet; a = a.parentElement) {
      inSet = a.hasAttribute(POINT_ATTR) && pointed.indexOf(a.getAttribute(POINT_ATTR)) !== -1;
    }
    if (!inSet) return [p];
    var els = document.querySelectorAll(POINTABLE);
    var out = [];
    for (var i = 0; i < els.length; i++) {
      if (pointed.indexOf(els[i].getAttribute(POINT_ATTR)) === -1) continue;
      if (!containedByAny(out, els[i])) out.push(els[i]);
    }
    return out.length > MAX_TARGETS ? [p] : out;
  }

  // Starts following a press. opens: a release without movement opens the unit pressed on. A
  // resize is pressed on its handle, so the press target names the handle.
  function follow(e, kind, p, additive, opens) {
    gesture = {
      kind: kind,
      x0: e.clientX,
      y0: e.clientY,
      target: e.target,
      additive: additive,
      opens: opens,
      targets: kind === 'move' ? targetsFor(p) : kind === 'resize' ? [p] : null,
      handle: kind === 'resize' ? e.target.getAttribute(HANDLE_ATTR) : null,
      live: false,
      moved: null,
      snap: null,
      rect: null,
      box: null
    };
  }

  // A target as the gesture goes live: its style attribute text (null for none) for restore, and
  // its translate in px, t0, with from (and to, until a write) its whole-px value.
  function snapshot(el) {
    var t0 = translateOf(el);
    var from = [whole(t0[0]), whole(t0[1])];
    return { el: el, id: el.getAttribute(POINT_ATTR), style: el.getAttribute('style'), t0: t0, from: from, to: from };
  }

  // The press passed the threshold: snapshot the targets and read the snap targets, which stay
  // fixed for the gesture.
  function begin(g) {
    g.live = true;
    if (g.kind === 'marquee') {
      ensureOverlay();
      g.rect = overlayPart(MARQUEE_ATTR, MARQUEE_STYLE);
      return;
    }
    if (g.kind === 'resize') beginResize(g);
    else beginMove(g);
    g.snap = snapTargets(g.targets);
  }

  // Fixes the move's clamp from the targets' union (an element already outside may move back in,
  // never further out).
  function beginMove(g) {
    g.moved = [];
    var u = null;
    for (var i = 0; i < g.targets.length; i++) {
      var m = snapshot(g.targets[i]);
      m.r0 = m.el.getBoundingClientRect();
      u = grow(u, m.r0);
      g.moved.push(m);
    }
    g.u0 = u;
    g.dx = [Math.min(0, -u.left), Math.max(0, SLIDE_W - u.right)];
    g.dy = [Math.min(0, -u.top), Math.max(0, SLIDE_H - u.bottom)];
  }

  // ── snapping ──

  // What a gesture moving these elements snaps to (spec section 6.5): the slide's edges and centre
  // lines, the slide root's content box (its padding box inset by its padding; none for a <body>
  // root), and the edges and centres of every pointable with a box that is not a moving element,
  // around one or inside one.
  function snapTargets(moving) {
    var xs = [0, SLIDE_W / 2, SLIDE_W];
    var ys = [0, SLIDE_H / 2, SLIDE_H];
    var root = slideRoot();
    if (root !== document.body) {
      var pad = rootMeasured().rect;
      var cs = getComputedStyle(root);
      xs.push(pad.x + computedPx(cs.paddingLeft), pad.x + pad.width - computedPx(cs.paddingRight));
      ys.push(pad.y + computedPx(cs.paddingTop), pad.y + pad.height - computedPx(cs.paddingBottom));
    }
    var els = document.querySelectorAll(POINTABLE);
    for (var i = 0; i < els.length; i++) {
      var el = els[i];
      if (el.getClientRects().length === 0 || relatedToAny(moving, el)) continue;
      var r = el.getBoundingClientRect();
      xs.push(r.left, (r.left + r.right) / 2, r.right);
      ys.push(r.top, (r.top + r.bottom) / 2, r.bottom);
    }
    return { x: xs, y: ys };
  }

  // The shift (target - candidate) of the nearest pair within SNAP_PX, or 0 when none is.
  function snapShift(candidates, targets) {
    var best = null;
    for (var i = 0; i < candidates.length; i++) {
      for (var j = 0; j < targets.length; j++) {
        var d = targets[j] - candidates[i];
        if (Math.abs(d) <= SNAP_PX && (best === null || Math.abs(d) < Math.abs(best))) best = d;
      }
    }
    return best === null ? 0 : best;
  }

  // ── the move ──

  // Writes each target's translate for the pointer's delta: snapped (unless Alt is held), then
  // clamped, in whole px.
  function moveTo(g, dx, dy, alt) {
    var u = g.u0;
    if (!alt) {
      dx += snapShift([u.left + dx, (u.left + u.right) / 2 + dx, u.right + dx], g.snap.x);
      dy += snapShift([u.top + dy, (u.top + u.bottom) / 2 + dy, u.bottom + dy], g.snap.y);
    }
    dx = clamp(dx, g.dx[0], g.dx[1]);
    dy = clamp(dy, g.dy[0], g.dy[1]);
    var now = null; // the targets' union after this write
    for (var i = 0; i < g.moved.length; i++) {
      var m = g.moved[i];
      m.to = [clamp(whole(m.t0[0] + dx), -SLIDE_W, SLIDE_W), clamp(whole(m.t0[1] + dy), -SLIDE_H, SLIDE_H)];
      // The CSSOM, for the live gesture only: what is posted is the string computed here (C5).
      m.el.style.setProperty('translate', m.to[0] + 'px ' + m.to[1] + 'px');
      var sx = m.to[0] - m.t0[0];
      var sy = m.to[1] - m.t0[1];
      now = grow(now, { left: m.r0.left + sx, top: m.r0.top + sy, right: m.r0.right + sx, bottom: m.r0.bottom + sy });
    }
    var xs = [now.left, (now.left + now.right) / 2, now.right];
    var ys = [now.top, (now.top + now.bottom) / 2, now.bottom];
    showGuides(alt, xs, ys, g.snap);
  }

  // The move's items, or null when no target's translate changed (dragged and brought back).
  function movedItems(g) {
    var changed = false;
    for (var i = 0; i < g.moved.length; i++) {
      if (g.moved[i].to[0] !== g.moved[i].from[0] || g.moved[i].to[1] !== g.moved[i].from[1]) changed = true;
    }
    if (!changed) return null;
    var items = [];
    for (var j = 0; j < g.moved.length; j++) {
      var m = g.moved[j];
      items.push({ pointId: m.id, rect: boxOf(m.el), styles: { translate: m.to[0] + 'px ' + m.to[1] + 'px' } });
    }
    return items;
  }

  // ── the resize ──

  // A computed length in px, or null when it is none, auto or a percentage.
  function pxOrNull(text) {
    return text.slice(-2) === 'px' ? parseFloat(text) : null;
  }

  // One axis of a resize, read as it goes live (x: width and margin-right; y: height and
  // margin-bottom), all in slide px:
  //   sign  +1 when the handle moves the right / bottom edge, -1 the left / top, 0 neither (pinned)
  //   S0    the CSS size, per the element's own box-sizing; E the padding and borders that a
  //         content-box size leaves out; B0 = S0 + E, the border box; M0 the margin
  //   a0 b0 the box's left / top and right / bottom edges
  //   set   whether the size is written and posted: always when dragged; when pinned, only if
  //         round(S0) is a valid size (a 0 px rule line's height is left alone)
  //   minB maxB  the dragged border box's clamps: the minimum size (never below B0), and the slide
  //         edge it moves toward (an edge already past it can only move back)
  //   lo hi the whole-px size's bounds: the valid range, the margin's valid range, and the
  //         element's own px min-width / min-height / max-height (max-width is lifted)
  function resizeAxis(cs, r, x, handle, content) {
    var a = x ? 'left' : 'top';
    var b = x ? 'right' : 'bottom';
    var limit = x ? SLIDE_W : SLIDE_H;
    var S0 = computedPx(cs.getPropertyValue(x ? 'width' : 'height'));
    var E = content
      ? computedPx(cs.getPropertyValue('padding-' + a)) + computedPx(cs.getPropertyValue('padding-' + b)) +
        computedPx(cs.getPropertyValue('border-' + a + '-width')) + computedPx(cs.getPropertyValue('border-' + b + '-width'))
      : 0;
    var M0 = computedPx(cs.getPropertyValue(x ? 'margin-right' : 'margin-bottom'));
    var sign = handle.indexOf(x ? 'e' : 's') !== -1 ? 1 : handle.indexOf(x ? 'w' : 'n') !== -1 ? -1 : 0;
    var B0 = S0 + E;
    var from = whole(S0);
    var base = whole(M0 + S0); // the margin for a whole-px size S is base - S
    var min = pxOrNull(cs.getPropertyValue(x ? 'min-width' : 'min-height'));
    var max = x ? null : pxOrNull(cs.getPropertyValue('max-height'));
    return {
      sign: sign,
      S0: S0,
      E: E,
      B0: B0,
      M0: M0,
      from: from,
      a0: r[a],
      b0: r[b],
      set: sign !== 0 || (from >= 1 && from <= limit),
      limit: limit,
      minB: Math.min(x ? MIN_W : MIN_H, B0),
      maxB: B0 + (sign > 0 ? Math.max(0, limit - r[b]) : Math.max(0, r[a])),
      lo: Math.max(1, min === null ? 1 : Math.ceil(min), base - MARGIN_LIMIT),
      hi: Math.min(limit, max === null ? limit : Math.floor(max), base + MARGIN_LIMIT)
    };
  }

  // Whether a corner keeps this element's proportions.
  function keepsRatio(el, handle) {
    if (handle.length !== 2) return false;
    if (KEEPS_RATIO.indexOf(el.localName) !== -1) return true;
    return el.children.length === 1 && el.children[0].localName === 'canvas';
  }

  // Snapshots the element and reads what the resize works from.
  function beginResize(g) {
    var el = g.targets[0];
    var cs = getComputedStyle(el);
    var r = el.getBoundingClientRect();
    var content = cs.boxSizing === 'content-box';
    g.moved = [snapshot(el)];
    g.ax = resizeAxis(cs, r, true, g.handle, content);
    g.ay = resizeAxis(cs, r, false, g.handle, content);
    g.ratio = keepsRatio(el, g.handle) && g.ax.B0 > 0 && g.ay.B0 > 0;
    // Its inline translate, put back whenever the resize leaves the translate as it was.
    g.translate = [el.style.getPropertyValue('translate'), el.style.getPropertyPriority('translate')];
  }

  // The border box B with the axis's moving edge snapped.
  function snapEdge(axis, B, targets) {
    var edge = axis.sign > 0 ? axis.a0 + B : axis.b0 - B;
    return B + axis.sign * snapShift([edge], targets);
  }

  // Where the axis's moving edge is for whole-px size S, its opposite edge held.
  function movingEdge(axis, S) {
    return axis.sign > 0 ? axis.a0 + S + axis.E : axis.b0 - (S + axis.E);
  }

  // The whole-px size to write for border box B: the pinned size on an axis the handle does not
  // move, else B clamped, less E, rounded and kept in bounds. null when the axis is not set.
  function sizeFor(axis, B) {
    if (!axis.set) return null;
    if (axis.sign === 0) return axis.from;
    return clamp(whole(clamp(B, axis.minB, axis.maxB) - axis.E), axis.lo, axis.hi);
  }

  // The range of a ratio resize's scale that keeps the axis within every clamp.
  function scaleRange(axis) {
    return [Math.max(axis.minB, axis.lo + axis.E) / axis.B0, Math.min(axis.maxB, axis.hi + axis.E) / axis.B0];
  }

  // How far the edge the resize holds still has drifted: the one opposite a moving edge, else the
  // left / top.
  function drift(axis, a, b) {
    return axis.sign < 0 ? b - axis.b0 : a - axis.a0;
  }

  function inRange(n, lo, hi) {
    return n >= lo && n <= hi;
  }

  // Writes the element's size for the pointer's delta: the dragged edge follows the pointer
  // (snapped unless Alt is held) and the undragged size is pinned; each set size's margin keeps the
  // element's footprint, so nothing else moves; and the translate holds the opposite edge still.
  function resizeTo(g, dx, dy, alt) {
    var ax = g.ax;
    var ay = g.ay;
    var bx = ax.B0 + ax.sign * dx;
    var by = ay.B0 + ay.sign * dy;
    var snapsX = ax.sign !== 0;
    var snapsY = ay.sign !== 0;
    if (g.ratio) {
      // The axis farther from its start drives the scale (x on a tie), and only its edge snaps.
      snapsX = Math.abs(bx / ax.B0 - 1) >= Math.abs(by / ay.B0 - 1);
      snapsY = !snapsX;
    }
    if (!alt && snapsX) bx = snapEdge(ax, bx, g.snap.x);
    if (!alt && snapsY) by = snapEdge(ay, by, g.snap.y);
    if (g.ratio) {
      var rx = scaleRange(ax);
      var ry = scaleRange(ay);
      var s = clamp(snapsX ? bx / ax.B0 : by / ay.B0, Math.max(rx[0], ry[0]), Math.min(rx[1], ry[1]));
      bx = ax.B0 * s;
      by = ay.B0 * s;
    }
    var sx = sizeFor(ax, bx);
    var sy = sizeFor(ay, by);
    var el = g.moved[0].el;
    var styles = {};
    var valid = true;
    if (sx !== null) {
      var mx = whole(ax.M0 + ax.S0 - sx);
      styles.width = sx + 'px';
      styles['margin-right'] = mx + 'px';
      styles.flex = 'none';
      styles['max-width'] = 'none';
      valid = valid && inRange(sx, 1, ax.limit) && inRange(mx, -MARGIN_LIMIT, MARGIN_LIMIT);
    }
    if (sy !== null) {
      var my = whole(ay.M0 + ay.S0 - sy);
      styles.height = sy + 'px';
      styles['margin-bottom'] = my + 'px';
      valid = valid && inRange(sy, 1, ay.limit) && inRange(my, -MARGIN_LIMIT, MARGIN_LIMIT);
    }
    // The CSSOM, for the live gesture only: what is posted is the strings computed here (C5).
    for (var name in styles) el.style.setProperty(name, styles[name]);
    // One read: the translate never changes layout, so shifting it by the held edge's drift puts
    // that edge back where it was (also when a deck transform depends on the size).
    var r = el.getBoundingClientRect();
    var t = translateOf(el);
    var m = g.moved[0];
    m.to = [whole(t[0] - drift(ax, r.left, r.right)), whole(t[1] - drift(ay, r.top, r.bottom))];
    var moved = m.to[0] !== m.from[0] || m.to[1] !== m.from[1];
    if (moved) {
      styles.translate = m.to[0] + 'px ' + m.to[1] + 'px';
      el.style.setProperty('translate', styles.translate);
      valid = valid && inRange(m.to[0], -SLIDE_W, SLIDE_W) && inRange(m.to[1], -SLIDE_H, SLIDE_H);
    } else if (g.translate[0]) {
      el.style.setProperty('translate', g.translate[0], g.translate[1]);
    } else {
      el.style.removeProperty('translate');
    }
    g.styles = styles;
    g.valid = valid;
    g.changed = moved || (sx !== null && sx !== ax.from) || (sy !== null && sy !== ay.from);
    showGuides(alt, snapsX ? [movingEdge(ax, sx)] : [], snapsY ? [movingEdge(ay, sy)] : [], g.snap);
  }

  // The resize's one item, or null when nothing changed (dragged back) or a value is out of range
  // (only from a start state already outside the ranges).
  function resizedItems(g) {
    if (!g.changed || !g.valid) return null;
    var m = g.moved[0];
    return [{ pointId: m.id, rect: boxOf(m.el), styles: g.styles }];
  }

  // ── following the pointer ──

  function drawMarquee(g, x, y) {
    g.box = {
      left: clamp(Math.min(g.x0, x), 0, SLIDE_W),
      top: clamp(Math.min(g.y0, y), 0, SLIDE_H),
      right: clamp(Math.max(g.x0, x), 0, SLIDE_W),
      bottom: clamp(Math.max(g.y0, y), 0, SLIDE_H)
    };
    placePart(g.rect, g.box.left, g.box.top, g.box.right - g.box.left, g.box.bottom - g.box.top);
  }

  // alt: whether Alt is held for this mousemove (snapping is off).
  function dragTo(g, x, y, alt) {
    var dx = x - g.x0;
    var dy = y - g.y0;
    if (!g.live) {
      if (Math.sqrt(dx * dx + dy * dy) < DRAG_PX / layout.scale) return;
      begin(g);
    }
    if (g.kind === 'marquee') {
      drawMarquee(g, x, y); // never snaps
      return;
    }
    if (g.kind === 'resize') resizeTo(g, dx, dy, alt);
    else moveTo(g, dx, dy, alt);
    placeParts(); // the handles follow the element
  }

  // Removes el's style attribute, leaving none. Reading it first makes the browser write any CSSOM
  // change into it; removed unread after a CSSOM write, Chrome can leave style="" behind.
  function removeStyle(el) {
    if (el.getAttribute('style') !== null) el.removeAttribute('style');
  }

  // Each moved element's style attribute exactly as it was before the gesture (none, when it had
  // none).
  function restore(g) {
    for (var i = 0; i < g.moved.length; i++) {
      var m = g.moved[i];
      if (m.style === null) removeStyle(m.el);
      else m.el.setAttribute('style', m.style);
    }
  }

  // The point ids of the outermost pointables wholly inside the box (edges included), skipping
  // elements with no boxes, in document order.
  function marqueeIds(box) {
    var els = document.querySelectorAll(POINTABLE);
    var kept = [];
    var ids = [];
    for (var i = 0; i < els.length && ids.length < MAX_MARQUEE_IDS; i++) {
      var el = els[i];
      if (el.getClientRects().length === 0) continue;
      var r = el.getBoundingClientRect();
      if (r.left < box.left || r.top < box.top || r.right > box.right || r.bottom > box.bottom) continue;
      if (containedByAny(kept, el)) continue;
      kept.push(el);
      ids.push(el.getAttribute(POINT_ATTR));
    }
    return ids;
  }

  // A click on text, as its box opens: the press was default-prevented, so nothing has focused the
  // frame or placed a caret. Both happen now, inside the release, so a key pressed right after the
  // click is the box's and never reaches the parent page. start's own timeout then finds the caret
  // in the unit and leaves it. Called after start, which has taken the handles off the slide.
  function focusAtPress(unit, x, y) {
    var range = document.caretRangeFromPoint ? document.caretRangeFromPoint(x, y) : null;
    unit.focus({ preventScroll: true });
    if (range && unit.contains(range.startContainer)) {
      var sel = getSelection();
      sel.removeAllRanges();
      sel.addRange(range);
    }
  }

  // byMouseup: the browser's click follows this release (a release outside the frame has none).
  function release(byMouseup) {
    var g = gesture;
    gesture = null;
    if (!g.live) {
      // A click: on text, the box opens now, focused, with the caret at the press.
      var unit = g.opens ? unitOf(g.target) : null;
      if (unit) {
        start(unit, g.x0, g.y0);
        focusAtPress(unit, g.x0, g.y0);
      }
      return;
    }
    swallowClick = byMouseup;
    if (g.kind === 'marquee') {
      g.rect.remove();
      post({ type: 'tellr:edit-marquee', ids: marqueeIds(g.box), additive: g.additive });
      return;
    }
    removeGuides();
    var items = g.kind === 'resize' ? resizedItems(g) : movedItems(g);
    if (items) post({ type: 'tellr:edit-layout-change', kind: g.kind, items: items });
    else restore(g); // dragged and brought back (or a resize out of range)
    placeParts();
  }

  // Layout mode switched off mid-gesture: nothing is posted and every element is as it was.
  function cancelGesture() {
    var g = gesture;
    gesture = null;
    if (!g) return;
    if (g.moved) restore(g);
    if (g.rect) g.rect.remove();
    removeGuides();
    placeParts();
  }

  // ── input (the bridge's mousedown and keydown call these while layout mode is on) ──

  function layoutPress(e) {
    swallowClick = false;
    if (gesture) {
      e.preventDefault(); // another button during a gesture
      return;
    }
    var t = e.target;
    if (handles && t && t.hasAttribute && t.hasAttribute(HANDLE_ATTR)) {
      // A resize handle: point at its element (never additively: modifiers change nothing) and
      // resize it. Released without moving, nothing more.
      postPoint({ target: handled }, false);
      e.preventDefault();
      if (e.button === 0) follow(e, 'resize', handled, false, false);
      return;
    }
    if (session && t && t.hasAttribute && t.hasAttribute(BAND_ATTR)) {
      // The open box's grab band: point at it, commit it, and move it.
      var openEl = session.el;
      postPoint({ target: openEl }, false);
      exit('commit');
      e.preventDefault();
      var grabbed = pointableOf(openEl);
      if (grabbed && e.button === 0) follow(e, 'move', grabbed, false, false);
      return;
    }
    var mod = e.metaKey || e.ctrlKey;
    if (session && session.el.contains(t)) {
      if (mod) {
        postPoint(e, true);
        exit('commit');
        e.preventDefault();
      } else {
        postPoint(e, false); // the caret, a drag-select and Shift-extend stay the browser's
      }
      return;
    }
    var additive = mod || e.shiftKey;
    postPoint(e, additive);
    exit('commit');
    e.preventDefault();
    if (e.button !== 0) return;
    var p = pointableOf(t);
    if (additive) {
      if (!p) follow(e, 'marquee', null, true, false); // never a move
      return;
    }
    follow(e, p ? 'move' : 'marquee', p, false, true);
  }

  // With no box open: keys the stage gives layout meanings (delete, duplicate) do nothing here.
  function layoutKey(e) {
    var mod = e.metaKey || e.ctrlKey;
    if (e.key === 'Delete' || e.key === 'Backspace' || (mod && (e.key === 'd' || e.key === 'D'))) e.preventDefault();
  }

  document.addEventListener('mousemove', function (e) {
    var g = gesture;
    if (!g) return;
    if ((e.buttons & 1) === 0) release(false); // released outside the frame
    else dragTo(g, e.clientX, e.clientY, e.altKey);
  }, true);

  document.addEventListener('mouseup', function (e) {
    if (gesture && e.button === 0) release(true);
  }, true);

  window.addEventListener('click', function (e) {
    if (!swallowClick) return;
    swallowClick = false;
    e.preventDefault();
    e.stopImmediatePropagation();
  }, true);

  // An image or a selection is never dragged natively outside the open box.
  document.addEventListener('dragstart', function (e) {
    if (layout.enabled && !(session && session.el.contains(e.target))) e.preventDefault();
  }, true);

  // Ctrl-click is additive, not the context menu (a Mac opens it on Ctrl-click).
  document.addEventListener('contextmenu', function (e) {
    if (layout.enabled && e.ctrlKey) e.preventDefault();
  }, true);

  document.addEventListener('input', function (e) {
    if (band && session && session.el.contains(e.target)) placeBand();
  }, true);
  document.addEventListener('selectionchange', function () {
    if (band) placeBand();
  });
  window.addEventListener('resize', placeParts);

  // ── messages from the stage (the bridge's handler has checked the source is window.parent) ──

  function setLayout(data) {
    if (typeof data.enabled !== 'boolean') return;
    if (data.enabled) {
      if (!finiteNumber(data.scale) || data.scale <= 0) return;
      layout.enabled = true;
      layout.scale = data.scale;
      ensureOverlay();
      placeParts();
      return;
    }
    // Off, whatever the scale: the safety path when editing is switched off.
    cancelGesture();
    layout.enabled = false;
    swallowClick = false;
    removeOverlay();
  }

  function answerMeasure(data) {
    var seq = data.seq;
    if (!finiteNumber(seq) || seq < 0 || Math.floor(seq) !== seq || !isStringArray(data.ids)) return;
    var byId = pointablesById();
    var items = [];
    for (var i = 0; i < data.ids.length && items.length < MAX_MEASURED; i++) {
      var el = byId[data.ids[i]];
      if (el) items.push(measured(el));
    }
    post({ type: 'tellr:edit-measured', seq: seq, items: items, root: rootMeasured() });
  }

  // { style: string, hand?: string }
  function isStyleText(v) {
    return !!v && typeof v === 'object' && typeof v.style === 'string' && (v.hand === undefined || typeof v.hand === 'string');
  }

  // A chart canvas outside every text unit keeps these from its live inline style through an
  // edit-apply: Chart.js writes the canvas's display size there at runtime, and the stored text
  // never has it, so the live chart would lose its size until the frame reloads.
  var CANVAS_RUNTIME = ['display', 'box-sizing', 'width', 'height'];

  // The CANVAS_RUNTIME declarations of el's live inline style, as declaration text with its
  // priority, by name; none unless el is a canvas outside every text unit.
  function runtimeSize(el) {
    var out = [];
    if (!(el instanceof HTMLCanvasElement) || el.closest(UNIT)) return out;
    for (var i = 0; i < CANVAS_RUNTIME.length; i++) {
      var name = CANVAS_RUNTIME[i];
      var value = el.style.getPropertyValue(name);
      if (value === '') continue;
      var important = el.style.getPropertyPriority(name) === 'important';
      out.push({ name: name, text: name + ': ' + value + (important ? ' !important' : '') });
    }
    return out;
  }

  // text, then the declarations in tail after it ('; ' between, no trailing ';' before them).
  function withTail(text, tail) {
    var t = text.trim();
    while (t.charAt(t.length - 1) === ';') t = t.slice(0, -1).trim();
    return t === '' ? tail : t + '; ' + tail;
  }

  // Sets el's style attribute to exactly v.style ('' removes it), and its hand marker when given.
  // A chart canvas also keeps each runtime size declaration the new text does not make (above).
  function setStyleText(el, v) {
    var carried = runtimeSize(el);
    if (v.style === '') removeStyle(el);
    else el.setAttribute('style', v.style);
    var tail = [];
    for (var i = 0; i < carried.length; i++) {
      if (el.style.getPropertyValue(carried[i].name) === '') tail.push(carried[i].text);
    }
    if (tail.length > 0) el.setAttribute('style', withTail(v.style, tail.join('; ')));
    if (v.hand === undefined) return;
    if (v.hand === '') el.removeAttribute(HAND_ATTR);
    else el.setAttribute(HAND_ATTR, v.hand);
  }

  // The stored style text and hand marker, so the frame's elements match the stored slide's.
  function applyStored(data) {
    var items = data.items;
    var root = data.root;
    if (!Array.isArray(items) || items.length > MAX_APPLY) return;
    for (var i = 0; i < items.length; i++) {
      if (!isStyleText(items[i]) || typeof items[i].pointId !== 'string') return;
    }
    if (root !== undefined && !isStyleText(root)) return;
    var byId = pointablesById();
    for (var j = 0; j < items.length; j++) {
      var el = byId[items[j].pointId];
      if (el) setStyleText(el, items[j]);
    }
    var slide = root !== undefined ? slideRoot() : null;
    if (slide && slide !== document.body) setStyleText(slide, root);
    placeParts();
  }

  // Opens (or keeps open) the unit holding the element with this point id, all its text selected.
  function openUnit(data) {
    if (typeof data.pointId !== 'string') return;
    var el = pointablesById()[data.pointId];
    var unit = el ? el.closest(UNIT) : null;
    if (!unit) return;
    if (!session || session.el !== unit) {
      exit('commit');
      start(unit, 0, 0);
    }
    unit.focus({ preventScroll: true });
    var range = document.createRange();
    range.selectNodeContents(unit);
    var sel = getSelection();
    sel.removeAllRanges();
    sel.addRange(range);
  }

  // Returns whether data is a layout message (obeyed or not). Only tellr:edit-layout is obeyed
  // while layout mode is off.
  function layoutMessage(data) {
    var type = data.type;
    if (LAYOUT_MESSAGES.indexOf(type) === -1) return false;
    if (type === 'tellr:edit-layout') setLayout(data);
    else if (!layout.enabled) return true;
    else if (type === 'tellr:edit-measure') answerMeasure(data);
    else if (type === 'tellr:edit-apply') applyStored(data);
    else openUnit(data);
    return true;
  }

  // ── end of layout mode ──
`;
