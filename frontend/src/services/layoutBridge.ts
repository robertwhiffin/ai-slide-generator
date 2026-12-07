/**
 * The edit bridge's layout mode (movable boxes): select, move, marquee, measure and apply.
 *
 * LAYOUT_BRIDGE_CHUNK is plain browser JS, spliced inside EDIT_BRIDGE_SCRIPT's IIFE
 * (slideDocument.ts), so it shares the bridge's `session`, `pointed`, `start`, `exit`, `post`,
 * `unitOf`, `postPoint`, `isStringArray` and constants. It is written like the bridge (`var`,
 * `function`, no arrow functions), with no backtick, no `${` but the interpolation of HAND_ATTR,
 * no backslash and no closing script tag, because it is a template literal inside a <script>.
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
 *     caret at the press.
 *   - A press on the background that moves draws a selection rectangle; the release posts
 *     `tellr:edit-marquee` with the outermost pointables wholly inside it.
 *   - Inside the open box a press is the browser's own (caret, drag-select, Shift-extend). The
 *     open box has a grab band along its outline that moves it, committing it first.
 *   - `tellr:edit-measure` is answered with `tellr:edit-measured`; `tellr:edit-apply` sets style
 *     attributes and hand markers exactly as the stored slide holds them; `tellr:edit-open` opens a
 *     unit with its whole text selected.
 *   - Switching it off mid-gesture drops the gesture: each moved element's style attribute goes
 *     back to its text from before the gesture, and nothing is posted (spec section 6.1).
 * Everything the mode draws lives in one div[data-tellr-overlay], the last child of <body>, styled
 * inline (EDIT_BRIDGE_STYLE only styles units and pointables): it is never a unit, a pointable or
 * the slide root, so no commit or measurement ever sees it.
 */
import { HAND_ATTR } from './handLayout';

export const LAYOUT_BRIDGE_CHUNK = `
  // ── layout mode (movable boxes): spliced from layoutBridge.ts ──

  var HAND_ATTR = '${HAND_ATTR}';
  var SLIDE_W = 1280;
  var SLIDE_H = 720;
  var DRAG_PX = 4; // screen px from the press before it is a drag
  var BAND_PX = 6; // screen px: the open box's grab band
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

  var layout = { enabled: false, scale: 1 };
  var overlay = null; // div[data-tellr-overlay] while layout mode is on
  var band = null; // the grab band's four strips while a box is open in layout mode
  // The press being followed until its release:
  //   { kind: 'move' | 'marquee', x0, y0, target, additive, opens, targets, live, moved, rect, box }
  var gesture = null;
  var swallowClick = false; // the click that ends a move or a marquee is not the slide's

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
  }

  function removeOverlay() {
    if (overlay && overlay.parentNode) overlay.parentNode.removeChild(overlay);
    overlay = null;
    band = null;
  }

  function overlayPart(attr, style) {
    var el = document.createElement('div');
    el.setAttribute(attr, '');
    el.setAttribute('style', style);
    overlay.appendChild(el);
    return el;
  }

  function placePart(el, left, top, width, height) {
    el.style.setProperty('left', left + 'px', 'important');
    el.style.setProperty('top', top + 'px', 'important');
    el.style.setProperty('width', Math.max(0, width) + 'px', 'important');
    el.style.setProperty('height', Math.max(0, height) + 'px', 'important');
  }

  // Puts the grab band around the open box: four strips covering the ring between its border box
  // and that box grown by BAND_PX screen px. Removes it when no box is open in layout mode. Called
  // by start and exit, after input or a selection change in the open box, and on resize.
  function placeBand() {
    if (!layout.enabled || !session || !overlay) {
      if (band) {
        for (var i = 0; i < band.length; i++) band[i].remove();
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

  // Starts following a press. opens: a release without movement opens the unit pressed on.
  function follow(e, kind, p, additive, opens) {
    gesture = {
      kind: kind,
      x0: e.clientX,
      y0: e.clientY,
      target: e.target,
      additive: additive,
      opens: opens,
      targets: kind === 'move' ? targetsFor(p) : null,
      live: false,
      moved: null,
      rect: null,
      box: null
    };
  }

  // The press passed the threshold: snapshot each target's style attribute and translate, and fix
  // the clamp from their union (an element already outside may move back in, never further out).
  function begin(g) {
    g.live = true;
    if (g.kind === 'marquee') {
      ensureOverlay();
      g.rect = overlayPart(MARQUEE_ATTR, MARQUEE_STYLE);
      return;
    }
    g.moved = [];
    var u = null;
    for (var i = 0; i < g.targets.length; i++) {
      var el = g.targets[i];
      var r = el.getBoundingClientRect();
      var t0 = translateOf(el);
      var from = [whole(t0[0]), whole(t0[1])];
      u = u
        ? { left: Math.min(u.left, r.left), top: Math.min(u.top, r.top), right: Math.max(u.right, r.right), bottom: Math.max(u.bottom, r.bottom) }
        : { left: r.left, top: r.top, right: r.right, bottom: r.bottom };
      g.moved.push({ el: el, id: el.getAttribute(POINT_ATTR), style: el.getAttribute('style'), t0: t0, from: from, to: from });
    }
    g.dx = [Math.min(0, -u.left), Math.max(0, SLIDE_W - u.right)];
    g.dy = [Math.min(0, -u.top), Math.max(0, SLIDE_H - u.bottom)];
  }

  function drawMarquee(g, x, y) {
    g.box = {
      left: clamp(Math.min(g.x0, x), 0, SLIDE_W),
      top: clamp(Math.min(g.y0, y), 0, SLIDE_H),
      right: clamp(Math.max(g.x0, x), 0, SLIDE_W),
      bottom: clamp(Math.max(g.y0, y), 0, SLIDE_H)
    };
    placePart(g.rect, g.box.left, g.box.top, g.box.right - g.box.left, g.box.bottom - g.box.top);
  }

  function dragTo(g, x, y) {
    var dx = x - g.x0;
    var dy = y - g.y0;
    if (!g.live) {
      if (Math.sqrt(dx * dx + dy * dy) < DRAG_PX / layout.scale) return;
      begin(g);
    }
    if (g.kind === 'marquee') {
      drawMarquee(g, x, y);
      return;
    }
    dx = clamp(dx, g.dx[0], g.dx[1]);
    dy = clamp(dy, g.dy[0], g.dy[1]);
    for (var i = 0; i < g.moved.length; i++) {
      var m = g.moved[i];
      m.to = [clamp(whole(m.t0[0] + dx), -SLIDE_W, SLIDE_W), clamp(whole(m.t0[1] + dy), -SLIDE_H, SLIDE_H)];
      // The CSSOM, for the live gesture only: what is posted is the string computed here (C5).
      m.el.style.setProperty('translate', m.to[0] + 'px ' + m.to[1] + 'px');
    }
  }

  // Each moved element's style attribute exactly as it was before the gesture.
  function restore(g) {
    for (var i = 0; i < g.moved.length; i++) {
      var m = g.moved[i];
      if (m.style === null) m.el.removeAttribute('style');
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

  // byMouseup: the browser's click follows this release (a release outside the frame has none).
  function release(byMouseup) {
    var g = gesture;
    gesture = null;
    if (!g.live) {
      // A click: on text, the box opens now, with the caret at the press.
      var unit = g.opens ? unitOf(g.target) : null;
      if (unit) start(unit, g.x0, g.y0);
      return;
    }
    swallowClick = byMouseup;
    if (g.kind === 'marquee') {
      g.rect.remove();
      post({ type: 'tellr:edit-marquee', ids: marqueeIds(g.box), additive: g.additive });
      return;
    }
    var changed = false;
    for (var i = 0; i < g.moved.length; i++) {
      if (g.moved[i].to[0] !== g.moved[i].from[0] || g.moved[i].to[1] !== g.moved[i].from[1]) changed = true;
    }
    if (!changed) {
      restore(g); // dragged and brought back
      return;
    }
    var items = [];
    for (var j = 0; j < g.moved.length; j++) {
      var m = g.moved[j];
      items.push({ pointId: m.id, rect: boxOf(m.el), styles: { translate: m.to[0] + 'px ' + m.to[1] + 'px' } });
    }
    post({ type: 'tellr:edit-layout-change', kind: 'move', items: items });
  }

  // Layout mode switched off mid-gesture: nothing is posted and every element is as it was.
  function cancelGesture() {
    var g = gesture;
    gesture = null;
    if (!g) return;
    if (g.moved) restore(g);
    if (g.rect) g.rect.remove();
  }

  // ── input (the bridge's mousedown and keydown call these while layout mode is on) ──

  function layoutPress(e) {
    swallowClick = false;
    if (gesture) {
      e.preventDefault(); // another button during a gesture
      return;
    }
    var t = e.target;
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
    else dragTo(g, e.clientX, e.clientY);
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
  window.addEventListener('resize', placeBand);

  // ── messages from the stage (the bridge's handler has checked the source is window.parent) ──

  function setLayout(data) {
    if (typeof data.enabled !== 'boolean') return;
    if (data.enabled) {
      if (!finiteNumber(data.scale) || data.scale <= 0) return;
      layout.enabled = true;
      layout.scale = data.scale;
      ensureOverlay();
      placeBand();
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

  function setStyleText(el, v) {
    if (v.style === '') el.removeAttribute('style');
    else el.setAttribute('style', v.style);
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
    placeBand();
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
