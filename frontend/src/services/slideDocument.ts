// frontend/src/services/slideDocument.ts
// AISEC-248 PR1: single source of truth for slide iframe documents.
// Injects a Content-Security-Policy <meta> so LLM-generated slide JS cannot
// exfiltrate data (connect-src 'none' blocks fetch/XHR/WebSocket/beacon;
// img-src data: blocks image beacons; scripts only from the Chart.js / Tailwind
// CDNs; form-action 'none' blocks form-POST exfil — form-action does NOT fall
// back to default-src, so it must be set explicitly; base-uri 'none' stops a
// rewritten <base> from re-pointing relative URLs).
//
// Google Fonts (fonts.googleapis.com stylesheet + fonts.gstatic.com font files)
// are allowed: decks routinely use them (e.g. Inter), and a render-blocking
// <link rel="stylesheet"> that CSP blocks leaves the slide blank until a reflow
// (the "black screen until you toggle fullscreen" bug). They are static,
// well-known hosts and are not an exfiltration channel (connect-src stays 'none').
import type { SlideDeck } from '../types/slide';
import { EDIT_ID_ATTR, EDIT_KIND_ATTR, STYLE_MARKER_ATTR } from './inlineEdit';
import { LAYOUT_BRIDGE_CHUNK } from './layoutBridge';
import { POINTED_ON_ATTR, POINT_ID_ATTR } from './pointing';

export const SLIDE_CSP =
  "default-src 'none'; " +
  "script-src 'unsafe-inline' https://cdn.jsdelivr.net https://cdn.tailwindcss.com; " +
  "style-src 'unsafe-inline' https://fonts.googleapis.com; " +
  "img-src data:; " +
  "font-src data: https://cdn.jsdelivr.net https://fonts.gstatic.com; " +
  "connect-src 'none'; " +
  "form-action 'none'; " +
  "base-uri 'none';";

const CSP_META = `<meta http-equiv="Content-Security-Policy" content="${SLIDE_CSP}">`;

// Forwards keyboard events out of a sandboxed (no allow-same-origin) iframe so
// the parent can drive slide navigation. Trusted: authored here, not by the LLM.
export const KEY_BRIDGE_SCRIPT = `
<script>
  document.addEventListener('keydown', function (e) {
    parent.postMessage({
      type: 'tellr:slide-key',
      key: e.key, code: e.code, shiftKey: e.shiftKey,
      ctrlKey: e.ctrlKey, metaKey: e.metaKey, altKey: e.altKey
    }, '*');
  }, true);
</script>`;

/**
 * The in-place text-editing bridge (editable stage only). Trusted: authored here, not by the
 * LLM. It runs inside the sandboxed slide frame, on a slide annotated by
 * annotateEditableUnits, and talks to the stage only through the `tellr:edit-*` messages of
 * editBridgeProtocol.ts.
 *
 * Session: at most one unit is open (contenteditable) at a time; `session` holds it with the
 * innerHTML it had when editing began. The input listeners sit on `document` in the capture
 * phase:
 *   - mousedown in a unit other than the open one closes the open one (commit) and opens it;
 *     the browser's own handling then puts the caret at the click point. A mousedown outside
 *     every unit closes the open unit and is default-prevented. One mousedown from box A into
 *     box B therefore posts commit A, end A, start B, in that order.
 *   - While a unit is open, keys edit it and nothing is forwarded: Escape reverts, Tab commits,
 *     Enter is a line break except in a list, Mod+B/I/U run the bridge's own format command.
 *     With no unit open, every keydown and wheel is forwarded (nav keys default-prevented).
 *   - focusout of the open unit (focus moving to the parent page, or anywhere else) commits.
 * exit() clears the session before it touches the DOM, so the blur and focusout it causes, or
 * a later one, find no session: each session posts at most one commit or cancel and one end.
 * A `tellr:edit-format` message is obeyed only from window.parent and only while a unit is
 * open. Clicks on links are always cancelled, so a slide link never navigates the frame.
 *
 * Text colour and size (`tellr:edit-style`, also parent-only and open-unit-only) are DOM work,
 * not execCommand: each selected run of text (text nodes split at the selection's ends) gets the
 * property. Only "editor spans" are ever changed: spans the editor made, which carry its marker
 * attribute (STYLE_MARKER_ATTR) beside a style of editor properties. A deck span never carries
 * the marker, so it is never changed, even one whose only attribute is a style. A run whose
 * nearest editor span holds exactly that run (with only plain marks between) gets the property
 * set on that span (a re-colour replaces, never nests); any other run is wrapped in a new editor
 * span, inside whatever the deck wrote, so a class or deck style keeps every other declaration
 * and the new value wins. A null value removes the property from editor spans around the
 * selected runs only, splitting a span that reaches beyond them (an icon beside the words stays).
 * The whitespace between bullets is never wrapped. Styling the deck wrote is never touched.
 *
 * Undo: the bridge keeps its own history of the unit's innerHTML (a step per format or style
 * command, per paste, and per burst of typing) and answers Mod+Z / Mod+Shift+Z / Ctrl+Y and the
 * browser's historyUndo / historyRedo itself. The browser's own stack does not know about the
 * DOM work above, and replaying it over that work corrupts the text.
 *
 * The hold (`tellr:edit-hold` / `-resume` / `-exit`): a colour or size menu with a text field
 * takes focus from the frame. While held, focusout does not close the unit; the selection is
 * remembered (and kept up to date while the frame has focus), and the bridge answers
 * `tellr:edit-held` with the hold's seq. A style command works on the remembered selection
 * without taking focus, so the field the user is typing in keeps it; a format command (execCommand
 * needs focus) restores it first. Escape in the frame while held posts `tellr:edit-dismiss` (the
 * parent closes its menu) instead of reverting the unit. resume ends the hold and gives the unit
 * focus and its selection back; exit ends the hold and closes the unit with a commit.
 *
 * Pointing (Ask Tellr, on a slide pointing.ts's annotatePointables also annotated): every
 * mousedown first posts `tellr:edit-point` with the nearest pointable (POINT_ID_ATTR, or null for
 * the slide background), its box and whether Cmd/Ctrl is held, before anything above. A Cmd/Ctrl
 * mousedown (additive) then closes the open unit (commit), is default-prevented and opens none;
 * any other mousedown goes on as described above. `tellr:edit-pointed` (parent-only, with or
 * without an open unit) sets POINTED_ON_ATTR, the pointed outline, on exactly the listed ids.
 * That attribute is live DOM only: the open unit's original HTML, its commit and the "did it
 * change" check all leave it out, and it is put back after a revert, undo or redo restores the
 * unit's HTML. A bullet that Enter or Add bullet makes copies its source's POINT_ID_ATTR; after
 * any input in the open unit, every element whose id an earlier element already carries loses
 * that id and its outline, so no two elements share one (it then points at its list).
 *
 * Layout mode (movable boxes, LAYOUT_BRIDGE_CHUNK from layoutBridge.ts, spliced into this IIFE):
 * off until `tellr:edit-layout {enabled: true}` from window.parent, and while off nothing above
 * changes. While on, the mousedown and keydown listeners hand over to it: a press outside the
 * open unit posts edit-point (Shift is additive too), commits the open unit and is
 * default-prevented; a drag of 4 screen px moves the pressed element (or the pointed set)
 * through its inline translate and posts `tellr:edit-layout-change`, a drag on the background
 * posts `tellr:edit-marquee`, and a release without movement on text opens that unit. With one
 * element pointed and no unit open, eight handles on its outline resize it
 * (`tellr:edit-layout-change {kind: 'resize'}`) without moving anything else, unless the last
 * `tellr:edit-pointed` carried `handles: false` (then none show). Moves and resizes
 * snap to the slide and the other elements, with pink guides, unless Alt is held. Inside the open
 * unit a press is the browser's own; a grab band around it moves it. With no unit open, Delete,
 * Backspace and Mod+D are also default-prevented. `tellr:edit-measure`, `-apply` and `-open` are
 * obeyed with or without an open unit. start, exit and `tellr:edit-pointed` keep the grab band and
 * the handles in step.
 */
export const EDIT_BRIDGE_SCRIPT = `
<script id="tellr-edit-bridge">
(function () {
  'use strict';
  var ID_ATTR = '${EDIT_ID_ATTR}';
  var KIND_ATTR = '${EDIT_KIND_ATTR}';
  var UNIT = '[' + ID_ATTR + ']';
  var NAV_KEYS = ['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'PageUp', 'PageDown', 'Home', 'End'];
  var FORMAT_COMMANDS = ['bold', 'italic', 'underline', 'addBullet'];
  var STYLE_PROPERTIES = ['color', 'font-size'];
  var MAX_STYLE_VALUE = 64;
  var MAX_HISTORY = 100;
  var TYPING_BURST_MS = 1000;
  // What an editor span's style may hold: the editor's own properties (and the longhands the
  // browser expands text-decoration into), the same set the sanitiser keeps.
  var EDITOR_PROPERTIES = [
    'color', 'font-size', 'font-weight', 'font-style', 'text-decoration', 'text-decoration-line',
    'text-decoration-style', 'text-decoration-color', 'text-decoration-thickness'
  ];
  var MARKER = '${STYLE_MARKER_ATTR}';
  var POINT_ATTR = '${POINT_ID_ATTR}';
  var POINTED_ON = '${POINTED_ON_ATTR}';
  var POINTABLE = '[' + POINT_ATTR + ']';
  var PLAIN_MARKS = ['b', 'strong', 'i', 'em', 'u'];
  var SHORTCUTS = { b: 'bold', i: 'italic', u: 'underline' };

  // The open unit while one is being edited, else null:
  //   { el, id, kind, original, held, saved, past, future, lastStep, lastAt }
  var session = null;

  // The point ids of the last tellr:edit-pointed obeyed: the elements that carry POINTED_ON.
  var pointed = [];

  function post(msg) {
    window.parent.postMessage(msg, '*');
  }

  // Sets POINTED_ON on exactly the pointed elements and removes it from every other.
  function applyPointed() {
    var els = document.querySelectorAll(POINTABLE + ', [' + POINTED_ON + ']');
    for (var i = 0; i < els.length; i++) {
      if (pointed.indexOf(els[i].getAttribute(POINT_ATTR)) === -1) els[i].removeAttribute(POINTED_ON);
      else if (els[i].getAttribute(POINTED_ON) !== '') els[i].setAttribute(POINTED_ON, '');
    }
  }

  // Enter and Add bullet copy the source bullet's attributes onto the new one, its point id and
  // outline included, and an id two elements share would point at the wrong one. Every element
  // whose id an earlier element in document order already carries loses both, so the new bullet
  // points at its nearest pointable ancestor. Annotations only: nothing a commit saves changes.
  function dropCopiedPoints() {
    var els = document.querySelectorAll(POINTABLE);
    var seen = Object.create(null);
    for (var i = 0; i < els.length; i++) {
      var id = els[i].getAttribute(POINT_ATTR);
      if (seen[id]) {
        els[i].removeAttribute(POINT_ATTR);
        els[i].removeAttribute(POINTED_ON);
      } else {
        seen[id] = true;
      }
    }
  }

  // The unit's innerHTML without POINTED_ON, which is never committed.
  function cleanHtml(el) {
    if (!el.querySelector('[' + POINTED_ON + ']')) return el.innerHTML;
    var copy = el.cloneNode(true);
    var marked = copy.querySelectorAll('[' + POINTED_ON + ']');
    for (var i = 0; i < marked.length; i++) marked[i].removeAttribute(POINTED_ON);
    return copy.innerHTML;
  }

  function unitOf(node) {
    var el = node && node.nodeType === 3 ? node.parentNode : node;
    return el && el.closest ? el.closest(UNIT) : null;
  }

  function selectionStartsIn(el) {
    var sel = getSelection();
    return sel.rangeCount > 0 && el.contains(sel.getRangeAt(0).startContainer);
  }

  function start(unit, x, y) {
    var s = {
      el: unit,
      id: unit.getAttribute(ID_ATTR),
      kind: unit.getAttribute(KIND_ATTR) === 'list' ? 'list' : 'text',
      original: cleanHtml(unit),
      held: false,
      saved: null,
      past: [],
      future: [],
      lastStep: null,
      lastAt: 0
    };
    session = s;
    unit.setAttribute('contenteditable', 'true');
    post({ type: 'tellr:edit-start', id: s.id, kind: s.kind });
    placeParts(); // layout mode's grab band around the open unit, in place of handles (layoutBridge.ts)
    // The browser's mousedown handling runs after this listener and places the caret at the
    // click point. If it did not land in the unit, put it there.
    setTimeout(function () {
      if (session !== s) return;
      if (selectionStartsIn(unit)) {
        if (document.activeElement !== unit) unit.focus({ preventScroll: true });
        return;
      }
      var range = document.caretRangeFromPoint ? document.caretRangeFromPoint(x, y) : null;
      unit.focus({ preventScroll: true });
      if (range && unit.contains(range.startContainer)) {
        var sel = getSelection();
        sel.removeAllRanges();
        sel.addRange(range);
      }
    }, 0);
  }

  // Closes the open unit. 'commit' posts its HTML if it changed; 'cancel' puts back the HTML
  // it had when editing began. The session is cleared first, so this is idempotent.
  function exit(how) {
    var s = session;
    if (!s) return;
    session = null;
    if (how === 'cancel') {
      s.el.innerHTML = s.original;
      applyPointed();
      post({ type: 'tellr:edit-cancel', id: s.id });
    } else {
      var html = cleanHtml(s.el);
      if (html !== s.original) post({ type: 'tellr:edit-commit', id: s.id, html: html });
    }
    s.el.removeAttribute('contenteditable');
    if (selectionStartsIn(s.el)) getSelection().removeAllRanges();
    if (document.activeElement === s.el) s.el.blur();
    post({ type: 'tellr:edit-end', id: s.id });
    placeParts(); // removes the grab band, and puts back the resize handles
  }

  // The open unit's selection, remembered while held so a command can restore it.
  function saveRange() {
    var s = session;
    var sel = getSelection();
    if (s && sel.rangeCount > 0 && s.el.contains(sel.getRangeAt(0).commonAncestorContainer)) {
      s.saved = sel.getRangeAt(0).cloneRange();
    }
  }

  function restoreRange() {
    var s = session;
    if (!s) return;
    if (document.activeElement !== s.el) s.el.focus({ preventScroll: true });
    if (s.saved) {
      var sel = getSelection();
      sel.removeAllRanges();
      sel.addRange(s.saved);
    }
  }

  // ── history ──

  function remember(before, step) {
    var s = session;
    s.past.push(before);
    if (s.past.length > MAX_HISTORY) s.past.shift();
    s.future = [];
    s.lastStep = step;
    s.lastAt = Date.now();
  }

  // Records the unit's HTML before a change. Typing within a burst is one step.
  function record(step) {
    var s = session;
    if (step === 'typing' && s.lastStep === 'typing' && Date.now() - s.lastAt < TYPING_BURST_MS) {
      s.lastAt = Date.now();
      return;
    }
    remember(s.el.innerHTML, step);
  }

  function caretToEnd(el) {
    var range = document.createRange();
    range.selectNodeContents(el);
    range.collapse(false);
    var sel = getSelection();
    sel.removeAllRanges();
    sel.addRange(range);
  }

  // Moves one step back (undo) or forward (redo) through the unit's history.
  function travel(from, to) {
    var s = session;
    if (from.length === 0) return;
    to.push(s.el.innerHTML);
    s.el.innerHTML = from.pop();
    applyPointed();
    s.saved = null;
    s.lastStep = null;
    caretToEnd(s.el);
    postSelection();
  }
  function undo() { travel(session.past, session.future); }
  function redo() { travel(session.future, session.past); }

  // ── text style ──

  // The computed colour and size where the range starts.
  function textStyleAt(s, range) {
    var el = s.el;
    if (range) {
      var node = range.startContainer;
      if (node.nodeType === 1 && node.childNodes[range.startOffset]) node = node.childNodes[range.startOffset];
      var at = node.nodeType === 3 ? node.parentNode : node;
      if (at && at.nodeType === 1 && s.el.contains(at)) el = at;
    }
    var cs = getComputedStyle(el);
    return { color: cs.color, fontSize: parseFloat(cs.fontSize) || 0 };
  }

  function postSelection() {
    var s = session;
    if (!s) return;
    var sel = getSelection();
    if (s.held && document.hasFocus()) saveRange();
    var range = sel.rangeCount > 0 ? sel.getRangeAt(0) : null;
    var rect = null;
    if (range && !sel.isCollapsed && s.el.contains(range.commonAncestorContainer)) {
      var r = range.getBoundingClientRect();
      rect = { x: r.x, y: r.y, width: r.width, height: r.height };
    }
    post({
      type: 'tellr:edit-selection',
      id: s.id,
      rect: rect,
      marks: {
        bold: document.queryCommandState('bold'),
        italic: document.queryCommandState('italic'),
        underline: document.queryCommandState('underline')
      },
      style: textStyleAt(s, range)
    });
  }

  // A span the editor made (it carries the marker), with a style of editor properties only. A
  // span the deck wrote never carries the marker, so it is never changed, whatever its style.
  function isEditorSpan(el) {
    if (!el || el.nodeType !== 1 || el.localName !== 'span' || !el.hasAttribute(MARKER)) return false;
    if (el.attributes.length !== (el.hasAttribute('style') ? 2 : 1)) return false;
    for (var i = 0; i < el.style.length; i++) {
      if (EDITOR_PROPERTIES.indexOf(el.style[i]) === -1) return false;
    }
    return true;
  }

  // Removes one property from an editor span; a span left with no style is unwrapped.
  function dropFromEditorSpan(span, property) {
    span.style.removeProperty(property);
    if (span.style.length > 0) return;
    var parent = span.parentNode;
    while (span.firstChild) parent.insertBefore(span.firstChild, span);
    parent.removeChild(span);
  }

  // The text nodes the range covers, split so each lies wholly inside it.
  function selectedRuns(unit, range) {
    var cuts = [];
    var walker = document.createTreeWalker(unit, NodeFilter.SHOW_TEXT);
    for (var n = walker.nextNode(); n; n = walker.nextNode()) {
      if (!n.nodeValue || !range.intersectsNode(n)) continue;
      // The whitespace between bullets is not text the user sees; a span there is not a bullet.
      if (!/\\S/.test(n.nodeValue) && /^(ul|ol)$/.test(n.parentNode.localName)) continue;
      var from = n === range.startContainer ? range.startOffset : 0;
      var to = n === range.endContainer ? range.endOffset : n.nodeValue.length;
      if (from < to) cuts.push([n, from, to]);
    }
    var out = [];
    for (var i = 0; i < cuts.length; i++) {
      var t = cuts[i][0];
      if (cuts[i][2] < t.nodeValue.length) t.splitText(cuts[i][2]);
      if (cuts[i][1] > 0) t = t.splitText(cuts[i][1]);
      out.push(t);
    }
    return out;
  }

  // The outermost editor span holding exactly this run (and nothing else), or null. The search
  // stops at anything the deck wrote other than a plain mark: setting the value above a class
  // span (say) would leave the class's own colour winning.
  function wrapperOf(run, unit) {
    var found = null;
    for (var a = run.parentNode; a && a !== unit && a.textContent === run.nodeValue; a = a.parentNode) {
      if (isEditorSpan(a)) found = a;
      else if (PLAIN_MARKS.indexOf(a.localName) === -1 || a.attributes.length > 0) break;
    }
    return found;
  }

  function setOnRun(run, unit, property, value) {
    var wrapper = wrapperOf(run, unit);
    if (wrapper) {
      wrapper.style.setProperty(property, value);
      // An editor span inside it would override the new value.
      var inner = wrapper.querySelectorAll('span');
      for (var i = inner.length - 1; i >= 0; i--) {
        if (isEditorSpan(inner[i]) && inner[i].style.getPropertyValue(property)) {
          dropFromEditorSpan(inner[i], property);
        }
      }
      return;
    }
    var span = document.createElement('span');
    span.setAttribute(MARKER, '');
    span.style.setProperty(property, value);
    run.parentNode.insertBefore(span, run);
    span.appendChild(run);
  }

  // Whether a piece split off by isolate holds anything worth keeping: text, or an element with
  // its own look (an icon, an image, a break). An empty copy of a mark around nothing does not.
  function worthKeeping(fragment) {
    return fragment.textContent !== '' || fragment.querySelector('[class], [style], [id], img, svg, br, canvas') !== null;
  }

  // Splits el so it holds only run: what came before and after it go to copies of el.
  function isolate(el, run) {
    var before = document.createRange();
    before.setStart(el, 0);
    before.setEndBefore(run);
    var head = before.extractContents();
    var after = document.createRange();
    after.setStartAfter(run);
    after.setEnd(el, el.childNodes.length);
    var tail = after.extractContents();
    if (worthKeeping(head)) {
      var a = el.cloneNode(false);
      a.appendChild(head);
      el.parentNode.insertBefore(a, el);
    }
    if (worthKeeping(tail)) {
      var b = el.cloneNode(false);
      b.appendChild(tail);
      el.parentNode.insertBefore(b, el.nextSibling);
    }
  }

  function clearOnRun(run, unit, property) {
    var a = run.parentNode;
    while (a && a !== unit) {
      var up = a.parentNode;
      if (isEditorSpan(a) && a.style.getPropertyValue(property)) {
        if (a.textContent !== run.nodeValue) isolate(a, run);
        dropFromEditorSpan(a, property);
      }
      a = up;
    }
  }

  // Sets (value) or clears (null) one text style on the open unit's selection. While held it
  // works on the remembered selection and leaves focus where it is (the menu's field).
  function applyStyle(property, value) {
    var s = session;
    var sel = getSelection();
    var range = s.held && s.saved ? s.saved : sel.rangeCount > 0 ? sel.getRangeAt(0) : null;
    if (!range || range.collapsed || !s.el.contains(range.commonAncestorContainer)) return;
    var before = s.el.innerHTML;
    var runs = selectedRuns(s.el, range);
    if (runs.length === 0) return;
    for (var i = 0; i < runs.length; i++) {
      if (value === null) clearOnRun(runs[i], s.el, property);
      else setOnRun(runs[i], s.el, property, value);
    }
    if (s.el.innerHTML !== before) remember(before, 'style');
    var last = runs[runs.length - 1];
    var r = document.createRange();
    r.setStart(runs[0], 0);
    r.setEnd(last, last.nodeValue.length);
    sel.removeAllRanges();
    sel.addRange(r);
    if (s.held) s.saved = r.cloneRange();
    postSelection();
  }

  // A new empty bullet after the one holding the caret (list units only).
  function addBullet(list) {
    var sel = getSelection();
    if (sel.rangeCount === 0) return;
    var node = sel.getRangeAt(0).startContainer;
    var el = node.nodeType === 3 ? node.parentNode : node;
    var li = el && el.closest ? el.closest('li') : null;
    if (!li || !list.contains(li)) return;
    var range = document.createRange();
    range.selectNodeContents(li);
    range.collapse(false);
    sel.removeAllRanges();
    sel.addRange(range);
    document.execCommand('insertParagraph');
    dropCopiedPoints();
  }

  // Runs a format command on the open unit's selection, then reports the new marks (with a
  // bare caret, bold changes only the typing style and no selectionchange fires).
  function format(command) {
    var s = session;
    if (s.held) restoreRange();
    var before = s.el.innerHTML;
    if (command === 'addBullet') {
      if (s.kind === 'list') addBullet(s.el);
    } else {
      document.execCommand(command);
    }
    if (s.el.innerHTML !== before) remember(before, 'format');
    postSelection();
  }

  // The nearest pointable at the mousedown and its box, posted before anything else it causes.
  function postPoint(e, additive) {
    var t = e.target;
    var el = t && t.closest ? t.closest(POINTABLE) : null;
    var r = el ? el.getBoundingClientRect() : null;
    post({
      type: 'tellr:edit-point',
      pointId: el ? el.getAttribute(POINT_ATTR) : null,
      rect: r ? { x: r.x, y: r.y, width: r.width, height: r.height } : null,
      additive: additive
    });
  }

${LAYOUT_BRIDGE_CHUNK}
  document.addEventListener('mousedown', function (e) {
    if (layout.enabled) {
      layoutPress(e);
      return;
    }
    var additive = !!(e.metaKey || e.ctrlKey);
    postPoint(e, additive);
    if (additive) {
      // Adds to what is pointed at: closes the open unit (even on its own text) and opens none.
      exit('commit');
      e.preventDefault();
      return;
    }
    var unit = unitOf(e.target);
    if (session && session.el === unit) return; // the caret moves within the open unit
    exit('commit');
    if (unit) start(unit, e.clientX, e.clientY);
    else e.preventDefault();
  }, true);

  document.addEventListener('focusout', function (e) {
    if (!session || e.target !== session.el || session.held) return;
    if (e.relatedTarget && session.el.contains(e.relatedTarget)) return;
    exit('commit');
  }, true);

  document.addEventListener('keydown', function (e) {
    if (!session) {
      post({
        type: 'tellr:edit-key',
        key: e.key,
        shiftKey: e.shiftKey,
        ctrlKey: e.ctrlKey,
        metaKey: e.metaKey,
        altKey: e.altKey
      });
      if (NAV_KEYS.indexOf(e.key) !== -1) e.preventDefault();
      if (layout.enabled) layoutKey(e);
      return;
    }
    if (e.isComposing) return; // an input method owns Enter and Escape while it composes
    var mod = (e.metaKey || e.ctrlKey) && !e.altKey;
    var lower = e.key.toLowerCase();
    if (e.key === 'Escape') {
      e.preventDefault();
      // While a menu holds the box, Escape closes the menu, not the box.
      if (session.held) post({ type: 'tellr:edit-dismiss', id: session.id });
      else exit('cancel');
    } else if (mod && lower === 'z') {
      e.preventDefault();
      if (e.shiftKey) redo();
      else undo();
    } else if (mod && lower === 'y' && !e.shiftKey) {
      e.preventDefault();
      redo();
    } else if (e.key === 'Tab') {
      e.preventDefault();
      exit('commit');
    } else if (e.key === 'Enter') {
      // Enter in a list is left to the browser: it adds an li.
      if (session.kind === 'text' || e.shiftKey) {
        e.preventDefault();
        record('typing');
        document.execCommand('insertLineBreak');
      }
    } else if (mod && e.key.length === 1) {
      var command = SHORTCUTS[e.key.toLowerCase()];
      if (command) {
        e.preventDefault(); // or the browser toggles the mark a second time
        format(command);
      }
    }
  }, true);

  // Typing, deleting and the browser's own undo (Edit menu), inside the open unit.
  document.addEventListener('beforeinput', function (e) {
    var s = session;
    if (!s || !s.el.contains(e.target)) return;
    if (e.inputType === 'historyUndo' || e.inputType === 'historyRedo') {
      e.preventDefault();
      if (e.inputType === 'historyUndo') undo();
      else redo();
      return;
    }
    if (e.inputType.indexOf('insert') === 0 || e.inputType.indexOf('delete') === 0) record('typing');
  }, true);

  // After any change in the open unit (Enter in a list, a paste's new bullets, execCommand's
  // insertParagraph): no copied point id survives it.
  document.addEventListener('input', function (e) {
    var s = session;
    if (s && s.el.contains(e.target)) dropCopiedPoints();
  }, true);

  document.addEventListener('wheel', function (e) {
    if (!session) post({ type: 'tellr:edit-wheel', deltaY: e.deltaY });
  }, { capture: true, passive: true });

  // Paste is plain text only: each line break becomes a line break, or a new bullet in a list.
  document.addEventListener('paste', function (e) {
    var s = session;
    if (!s) return;
    e.preventDefault();
    record('paste');
    var text = e.clipboardData ? e.clipboardData.getData('text/plain') : '';
    var lines = text.split(/\\r\\n?|\\n/);
    for (var i = 0; i < lines.length; i++) {
      if (i > 0) document.execCommand(s.kind === 'list' ? 'insertParagraph' : 'insertLineBreak');
      if (lines[i]) document.execCommand('insertText', false, lines[i]);
    }
  }, true);

  function refuseDrop(e) {
    if (unitOf(e.target)) e.preventDefault();
  }
  document.addEventListener('dragover', refuseDrop, true);
  document.addEventListener('drop', refuseDrop, true);

  function refuseNavigation(e) {
    var t = e.target;
    if (t && t.closest && t.closest('a, area')) e.preventDefault();
  }
  document.addEventListener('click', refuseNavigation, true);
  document.addEventListener('auxclick', refuseNavigation, true);

  document.addEventListener('selectionchange', postSelection);

  function isStringArray(v) {
    if (!Array.isArray(v)) return false;
    for (var i = 0; i < v.length; i++) {
      if (typeof v[i] !== 'string') return false;
    }
    return true;
  }

  window.addEventListener('message', function (e) {
    if (e.source !== window.parent) return;
    var data = e.data;
    if (!data) return;
    // Obeyed with or without an open unit; the rest steer the open unit.
    if (data.type === 'tellr:edit-pointed') {
      if (!isStringArray(data.ids)) return;
      pointed = data.ids.slice();
      // Layout mode: handles: false (an unarmed set) keeps the resize handles off until the next.
      pointedHandles = data.handles !== false;
      applyPointed();
      placeParts(); // layout mode's resize handles follow the pointed set (layoutBridge.ts)
      return;
    }
    if (layoutMessage(data)) return; // layout mode's messages, with or without an open unit
    if (!session) return;
    if (data.type === 'tellr:edit-format') {
      if (FORMAT_COMMANDS.indexOf(data.command) !== -1) format(data.command);
    } else if (data.type === 'tellr:edit-style') {
      var v = data.value;
      if (STYLE_PROPERTIES.indexOf(data.property) === -1) return;
      if (v !== null && (typeof v !== 'string' || v.length > MAX_STYLE_VALUE)) return;
      applyStyle(data.property, v);
    } else if (data.type === 'tellr:edit-hold') {
      if (typeof data.seq !== 'number') return;
      session.held = true;
      saveRange();
      post({ type: 'tellr:edit-held', id: session.id, seq: data.seq });
    } else if (data.type === 'tellr:edit-resume') {
      if (!session.held) return;
      session.held = false;
      restoreRange();
      postSelection();
    } else if (data.type === 'tellr:edit-exit') {
      session.held = false;
      exit('commit');
    }
  });

  document.execCommand('styleWithCSS', false, false);
  post({ type: 'tellr:edit-ready', unitCount: document.querySelectorAll(UNIT).length });
})();
</script>`;

/**
 * Unit outlines for the editable stage: a text cursor, a light outline on hover and the
 * editing outline on the open unit. Outlines only, so nothing moves (spec section 7).
 *
 * Ask Tellr adds two:
 *   - A pointable that is not a unit gets the same light outline on hover, but only the
 *     innermost hovered one (`:hover` matches every ancestor), so the outline shows what a click
 *     there would point at.
 *   - A pointed element (POINTED_ON_ATTR) gets the editing outline, over any hover outline.
 */
export const EDIT_BRIDGE_STYLE = `
  [${EDIT_ID_ATTR}] { cursor: text; }
  [${EDIT_ID_ATTR}]:hover { outline: 1.5px solid rgba(59, 130, 246, 0.55); outline-offset: 2px; }
  [${POINT_ID_ATTR}]:not([${EDIT_ID_ATTR}]):hover:not(:has([${POINT_ID_ATTR}]:hover)) { outline: 1.5px solid rgba(59, 130, 246, 0.55); outline-offset: 2px; }
  [${EDIT_ID_ATTR}][contenteditable="true"] { outline: 2px solid #2563eb; outline-offset: 2px; }
  [${POINTED_ON_ATTR}] { outline: 2px solid #2563eb !important; outline-offset: 2px !important; }
`;

// Uniform root-slide reset shared by EVERY render/export surface (the slide
// stage and slide-style previews, filmstrip, presentation, screenshot capture, PDF,
// PPTX chart capture, records-walker composite, standalone HTML export; the
// Python huashu / Google-Slides builder carries a byte-identical mirror,
// parity-pinned by tests/unit/test_export_csp.py). The slide ROOT — the
// direct child of <body> or of a surface's .slide-container wrapper — is
// pinned to the frame origin and flattened: a PPTX canvas cannot render root
// rounding or shadows, so preview/export parity is only achievable by
// stripping them on every surface. Inner elements keep their radius/shadow.
// The :not(#…) clause never matches (no such id is ever minted); it lifts
// each arm to id-level specificity so the reset outguns deck-authored
// !important card styling (".slide { margin: 40px auto !important }" and
// friends) no matter where a surface injects it relative to deck CSS.
export const SLIDE_ROOT_RESET_STYLE = `
  body > :not(#tellr-root-reset-boost),
  .slide-container > :not(#tellr-root-reset-boost) {
    margin: 0 !important;
    border-radius: 0 !important;
    box-shadow: none !important;
  }
`;

/** The fixed 16:9 frame every preview surface renders a single slide into. */
export const SLIDE_FRAME_W = 1280;
export const SLIDE_FRAME_H = 720;

/**
 * The slide-host frame contract: give `hostSelector` the fixed frame and STRETCH
 * ITS CHILD to fill it.
 *
 * Why the child, and not just the host. Design-system templates nest the slide
 * two levels deep — a wrapper element (`<section>`) carries the deck background
 * via a bare TYPE selector, and inside it `.slide` is `position: absolute;
 * inset: 0`. Because the slide is out of flow, the wrapper has no in-flow
 * content and collapses to `height: 0`. The collapsed element is the one
 * carrying the background, so the deck background never paints and whatever is
 * behind it (typically the deck's own dark `html,body` background) shows
 * through. `color` and `font-family` still apply — they inherit — which is why
 * the result is READABLE DARK-ON-DARK rather than an obviously blank slide.
 * The absolute slide also escapes its static wrapper and resolves against the
 * viewport, so the same surfaces lay content out against the wrong height.
 *
 * Sizing the ROOT does not fix this: the wrapper stays a static-flow child and
 * still collapses. Only stretching the host's CHILD gives the
 * background-carrying element area. Presentation mode was the one surface that
 * already declared such a rule, which is the only reason it escaped the defect;
 * this is that rule, promoted so every surface shares one mechanism.
 *
 * Every declaration is load-bearing (each was measured by removing it):
 *  - host `position: relative` — else the absolute slide escapes to the viewport
 *  - host width/height — else the frame collapses and nothing has area
 *  - child `height: 100%` — the actual fix; a sized, positioned host is not enough
 *  - child `box-sizing: border-box` — slide roots are content-box with a safe-area
 *    padding, so a bare `width/height: 100%` overshoots the frame
 *  - `overflow: hidden` — else a preview grows where an export clips
 *
 * WHAT THE `!important`s AND THE ID BOOST ACTUALLY BEAT — measured per
 * declaration, because the honest answer is narrower than it looks.
 *
 * Against the real uploaded bundle they are INERT. Its CSS declares no position
 * and no size on the wrapper (`section{background;color;overflow:hidden}`), so
 * the nine affected archetypes still measure 1280x720 with every `!important`
 * AND the `:not(#…)` clause removed. An authored `position: static` on the
 * wrapper is beaten by SPECIFICITY alone — child (0,1,1) vs (0,0,1) — so it
 * needs no importance either.
 *
 * Exactly ONE declaration class defeats the frame without them: an author
 * `!important` SIZE on the host's direct child. With the contract's importance
 * removed, `.slide.compact{width:640px!important;height:360px!important}`
 * measures 640x360 and the page background paints around it — the very defect
 * this contract exists to fix. The `:not(#tellr-host-frame-boost)` clause (which
 * never matches; no such id is ever minted) lifts the arm to id-level so an
 * id-scoped author rule — `#deck.slide{…!important}`, (1,1,0) — cannot outrank it
 * either. That is the whole job of the importance and the boost.
 *
 * Model-authored `!important` on a slide root is a REAL input class, not a
 * hypothetical: `src/utils/html_safety.py` records `.slide{margin:40px auto
 * !important}` from real generator output, which is why the sibling root reset
 * carries the same boost for the same reason.
 *
 * The set cannot be trimmed piecemeal. Keeping importance on `height` alone
 * measures 640x720 — right height, wrong width — so these declarations hold the
 * frame as a SET, or the authored size wins outright.
 *
 * NO SIZE OPT-OUT, DELIBERATELY. The canvas is a fixed 1280x720 16:9 frame
 * product-wide, and the generator is instructed "Fixed slide size: 1280x720px
 * per slide" (src/core/defaults.py), so a root smaller than the frame is not a
 * supported configuration — it reopens the page-background-shows-through defect
 * rather than expressing a layout. The platform agrees: every shipped
 * `deck-stage.js` applies a byte-identical
 * `position/inset/width/height/box-sizing` `!important` block to `::slotted(*)`
 * from inside its shadow root, where inner-tree important declarations beat
 * outer-tree important ones at ANY specificity — so a bundle cannot opt out of
 * the stretch in a real deck-stage either. Honouring an opt-out here would make
 * the preview disagree with the renderer these templates were authored against.
 *
 * `.slide-wrapper` is excluded deliberately: that is the per-slide block of the
 * standalone MULTI-slide HTML export, where every block is meant to stay in flow
 * and scroll. Stretching those to one frame would stack the whole deck into a
 * single pile, so the contract is written to be incapable of it wherever it is
 * injected.
 */
export function slideHostFrameStyle(hostSelector: string): string {
  return `
  ${hostSelector} {
    position: relative !important;
    width: ${SLIDE_FRAME_W}px !important;
    height: ${SLIDE_FRAME_H}px !important;
    overflow: hidden;
  }
  ${hostSelector} > :not(#tellr-host-frame-boost):not(.slide-wrapper) {
    position: absolute !important;
    inset: 0 !important;
    width: 100% !important;
    height: 100% !important;
    box-sizing: border-box !important;
    overflow: hidden;
  }
`;
}

/**
 * The READ-SIDE counterpart of {@link slideHostFrameStyle}: the slide ROOT of a
 * built single-slide document — the direct child of <body> that IS, or CONTAINS,
 * the slide.
 *
 * Every html2canvas capture surface needs this, and none of them had it. They
 * reached for `querySelector('.slide')`, which is NOT the slide root: on a
 * design-system-pinned deck the root is a <section> wrapper and `.slide` is its
 * absolutely positioned child, so `.slide` is the one element of the pair that is
 * TRANSPARENT — the ground lives on the wrapper. Captured with
 * `backgroundColor: null` that transparency survives into the artifact, where
 * JPEG (no alpha channel) flattens it to BLACK and PNG keeps it transparent.
 *
 * The frame contract does NOT fix this on its own, measured on both surfaces:
 * giving the wrapper area does not change WHICH element is captured, so the
 * delivered PDF stayed rgb(0,0,0) at contrast 1.5450 and the screenshot PNG
 * stayed rgba(0,0,0,0). The contract and this locator are independent.
 *
 * Walks UP from the slide rather than matching `body > :has(.slide)`, so no
 * capture path depends on `:has()` support — `querySelector` THROWS on a selector
 * the browser cannot parse, which would take a whole export down instead of
 * degrading it.
 *
 * Falls back to <body>, as every previous locator did: a deck with no `.slide` has
 * no wrapper to find, and <body> is itself the fixed frame with its child
 * stretched to fill it.
 */
export function findSlideRoot(doc: Document): HTMLElement {
  const slide = doc.querySelector('.slide');
  if (!slide) return doc.body;
  let el: Element = slide;
  while (el.parentElement && el.parentElement !== doc.body) {
    el = el.parentElement;
  }
  return (el.parentElement === doc.body ? el : doc.body) as HTMLElement;
}

// Layout reset for fixed-frame preview surfaces (the viewer's slide stage, the
// slide-style preview frame).
// The UA's default 8px body margin alone pushes 1280x720 content past the
// frame and draws scrollbars inside the preview; these surfaces clip instead
// (the filmstrip and presentation mode carry their own frame sizing). The
// shared root reset pins the slide root to the frame origin instead of
// truncating its bottom edge, and the frame contract gives a
// background-carrying slide wrapper the area it needs to paint at all.
//
// NO UNIVERSAL `* { box-sizing: border-box }`, DELIBERATELY — and this is the
// canonical statement of it for all four preview surfaces: this reset (the
// slide stage), the template pop-out's PREVIEW_RESET_STYLE, PresentationMode
// and the ThumbnailRibbon filmstrip, whose resets point here.
//
// Slide content is CONTENT-box in Claude Design. The templates' own index.html
// declares no `box-sizing` whatsoever, and their deck-stage.js (73,974 B,
// byte-identical across all four families) declares it only SCOPED — on
// `::slotted(*)`, from inside its shadow root, plus its own `.rail` chrome. So
// the box model a template was authored against is the UA default, narrowed by
// that one scoped rule, which `slideHostFrameStyle` below mirrors exactly.
//
// A universal reset was added here once, to make the four preview surfaces
// agree with each other. It did that, and it cost ground-truth fidelity: the
// pop-out measured against the template rendered by its own authentic
// deck-stage.js went from 0 to 283,317 / 29,491,200 differing pixels on 7
// slides, and GT-faithful surfaces went 3/5 -> 0/5. Removing it from all four —
// including the two that had carried it all along, which were themselves
// ~91,034 px from ground truth — returns every surface to 0 px vs GT AND keeps
// them agreeing with each other. Cross-surface agreement is not the reference;
// ground truth is. Pinned by tests/unit/test_preview_box_model_parity.py.
export const SLIDE_PREVIEW_RESET_STYLE = `
  html, body { margin: 0; padding: 0; overflow: hidden; }
  ${SLIDE_ROOT_RESET_STYLE}
  ${slideHostFrameStyle('body')}
`;

export interface SlideDocumentOptions {
  css?: string;
  externalScripts?: string[];
  /** Inline chart-init JS (already validated server-side). */
  scripts?: string;
  /** Extra CSS appended after deck CSS (layout resets etc.). */
  extraHeadStyle?: string;
  /** Include the keyboard bridge (presentation mode only). */
  includeKeyBridge?: boolean;
  /**
   * Include the in-place text-editing bridge and its outlines (the editable stage only).
   * The slide HTML must already carry annotateEditableUnits' unit attributes.
   */
  includeEditBridge?: boolean;
}

/** Build a complete, CSP-protected HTML document for a single slide. */
export function buildSlideDocument(
  slideHtml: string,
  opts: SlideDocumentOptions = {}
): string {
  const externalScriptsHtml = (opts.externalScripts ?? [])
    .map((src) => `<script src="${src}"></script>`)
    .join('\n');
  const css = opts.css ?? '';
  const extra = opts.extraHeadStyle ?? '';
  const scripts = opts.scripts ?? '';
  const bridge = opts.includeKeyBridge ? KEY_BRIDGE_SCRIPT : '';
  // Empty without the option, so every other document stays byte-identical.
  const editStyle = opts.includeEditBridge ? EDIT_BRIDGE_STYLE : '';
  const editBridge = opts.includeEditBridge ? EDIT_BRIDGE_SCRIPT : '';

  return `<!DOCTYPE html>
<html lang="en">
<head>
  ${CSP_META}
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  ${externalScriptsHtml}
  <style>${css}\n${extra}${editStyle}</style>
</head>
<body>
  ${slideHtml}
  ${scripts ? `<script>${scripts}</script>` : ''}
  ${bridge}${editBridge}
</body>
</html>`;
}

/**
 * Standalone multi-slide HTML document for the "Save as HTML" export. Pure on
 * the deck so the slide-surface-fidelity spec can pin its layout guarantees
 * the same way it pins the pdf/pptx/screenshot documents.
 */
export function buildStandaloneDeckDocument(deck: SlideDeck): string {
  const slidesHtml = deck.slides
    .map((slide, index) => {
      const slideScripts = slide.scripts || '';
      return `
    <div class="slide-wrapper" data-slide-index="${index}">
      <div class="slide-container">
        ${slide.html}
      </div>
      ${slideScripts ? `<script>
        (function() {
          ${slideScripts}
        })();
      </script>` : ''}
    </div>`;
    })
    .join('\n');

  // Multi-slide wrapper/reset layout for the standalone export document.
  //
  // SCOPED to the document shell, never universal — same shape as the preview
  // resets (`html, body { margin: 0; … }`), for the same reason. A universal
  // `* { margin: 0; padding: 0; box-sizing: border-box }` used to sit here, and
  // it made SLIDE DESCENDANTS border-box in the export while the previews render
  // them content-box, which is the box model Claude Design ground truth uses
  // (see SLIDE_PREVIEW_RESET_STYLE). Measured on `.step-card`: UI content-box
  // w=256 vs export border-box w=220 at identical padding — up to 72 px of
  // component drift across 6 live slides. Zeroing margin/padding universally
  // cost a further flat 15 px, because the previews leave UA element margins
  // alone. Scoping both to `html, body` returns all 6 to 0.00 px.
  //
  // `box-sizing` is KEPT on the shell and only there: this document sizes the
  // shell with `html, body { width: 100% }` and then pads `body`, which is
  // 1600px wide under border-box and 1640 under content-box. Dropping it
  // outright overflowed the page horizontally and shifted the slide card 20 px
  // (measured: scrollWidth 1640 vs clientWidth 1600). box-sizing does not
  // inherit, so pinning the shell leaves slide content on the UA default.
  // Pinned by tests/unit/test_preview_box_model_parity.py and
  // frontend/tests/e2e/slide-surface-fidelity.spec.ts.
  const wrapperStyle = `
    html, body {
      margin: 0;
      padding: 0;
      box-sizing: border-box;
      width: 100%;
      height: 100%;
      overflow: auto;
      background: #f9fafb;
    }
    body {
      padding: 40px 20px;
      display: flex;
      flex-direction: column;
      align-items: center;
      gap: 40px;
    }
    .slide-wrapper {
      width: 100%;
      max-width: 1280px;
      margin: 0 auto;
      display: flex;
      justify-content: center;
      align-items: flex-start;
      page-break-after: always;
    }
    .slide-container {
      width: 1280px;
      height: 720px;
      max-width: 100%;
      max-height: calc(100vh - 80px);
      position: relative;
      background: #ffffff;
      overflow: auto;
      box-shadow: 0 4px 6px rgba(0, 0, 0, 0.1);
      border-radius: 8px;
    }
    .slide-container > * {
      width: 100%;
      min-height: 100%;
    }
    canvas {
      max-width: 100%;
      height: auto;
    }
    ${SLIDE_ROOT_RESET_STYLE}`;

  const bootstrapScripts = `
    function waitForChartJs(callback, maxAttempts = 50) {
      let attempts = 0;
      const check = () => {
        attempts++;
        if (typeof Chart !== 'undefined') {
          callback();
        } else if (attempts < maxAttempts) {
          setTimeout(check, 100);
        } else {
          console.error('Chart.js failed to load');
        }
      };
      check();
    }

    function initializeCharts() {
      try {
        ${deck.scripts || ''}
      } catch (err) {
        console.error('Chart initialization error:', err);
      }
    }

    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', () => {
        waitForChartJs(initializeCharts);
      });
    } else {
      waitForChartJs(initializeCharts);
    }`;

  return buildSlideDocument(
    `<title>${deck.title || 'Presentation'}</title>\n${slidesHtml}`,
    {
      css: deck.css,
      externalScripts: deck.external_scripts,
      extraHeadStyle: wrapperStyle,
      scripts: bootstrapScripts,
    }
  );
}
