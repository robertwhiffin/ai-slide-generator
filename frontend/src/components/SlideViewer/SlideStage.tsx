import React, {
  forwardRef,
  useCallback,
  useEffect,
  useImperativeHandle,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { Button } from '@/ui/button';
import type { Slide } from '../../types/slide';
import { useViewer } from '../../contexts/ViewerContext';
import { buildSlideDocument, SLIDE_PREVIEW_RESET_STYLE } from '../../services/slideDocument';
import {
  annotateEditableUnits,
  EDIT_ID_ATTR,
  mergeUnitEdit,
  stripEditAnnotations,
  type UnitKind,
} from '../../services/inlineEdit';
import {
  parseBridgeMessage,
  type FormatCommand,
  type LayoutChangeItem,
  type ParentToBridge,
  type SelectionRect,
  type SelectionTextStyle,
  type TextStyleProperty,
} from '../../services/editBridgeProtocol';
import {
  addHandElement,
  deckLook,
  deleteElements,
  duplicateElements,
  handAttrOf,
  holdsChart,
  readHandStyles,
  setHandStyles,
  slideRootRef,
  stackingStyles,
  styleAttrOf,
  validateHandStyles,
  type ElementRef,
  type HandStyles,
  type Measured,
  type RootMeasured,
} from '../../services/handLayout';
import { deckSwatches, normaliseColor } from '../../services/textStyle';
import {
  annotatePointables,
  askPlaceholder,
  chipLabel,
  chipTooltip,
  describePoint,
  describeUniquePoint,
  pointIdAt,
  type PointedElement,
} from '../../services/pointing';
import { FormatBar } from './FormatBar';
import { SelectionBar } from './SelectionBar';
import { AskTellr } from './AskTellr';
import {
  addedRect,
  copyRect,
  handCommand,
  nudgeStep,
  outermost,
  parseTranslate,
  placeSelectionBar,
  sharedHandColor,
  unitPlace,
  type KeyPress,
  type UnitPlace,
} from './stageLayout';
import { isTypingTarget } from './typingTarget';
import { WHEEL_COOLDOWN_MS, WHEEL_THRESHOLD } from '../../services/wheelPaging';

/**
 * The viewer's answer to one text commit (`onCommitText`).
 *
 * `saved.html` is what the viewer reports (it passes back the html it was given). The stage never
 * keys on it: it keys its own-save check on the html it SENT. The server's stored form is
 * retokenised (page-number spans become `{{slide:number}}`), so it never equals the next deck's
 * `slide.html` (C3).
 */
export type TextCommitResult =
  | { status: 'saved'; html: string }
  | { status: 'rejected' } // 409/423/slide gone: the viewer already told the user and refreshed
  | { status: 'failed' }; // network/5xx: the stage offers Retry

interface SlideStageProps {
  slides: Slide[];
  css: string;
  externalScripts: string[];
  /** In-place text editing. It also needs `onCommitText`; without both the stage is read-only. */
  editable?: boolean;
  onCommitText?: (slideId: string, html: string) => Promise<TextCommitResult>;
  /** True when an accepted edit-start opens a box, false when that session closes (by any path). */
  onEditingChange?: (open: boolean) => void;
  /**
   * True while a format menu holds the open box (focus may be on the page, and the box ignores
   * the blur), false when the hold ends or the box closes. The viewer must not page meanwhile.
   */
  onHoldChange?: (held: boolean) => void;
  /**
   * Called for every message the stage accepts from its own frame (start, selection, key, wheel,
   * commit, cancel, end). Typing, keys and wheel inside the frame never reach the parent window,
   * so this is the only sign of the user's activity there (the idle-lock release reads it).
   */
  onActivity?: () => void;
  /**
   * Retry could not put a failed edit back, because the box it was typed in changed since (an AI
   * turn reworked the slide) or is gone. That edit is written nowhere; the viewer tells the user.
   */
  onRetryConflict?: (slideId: string) => void;
  /**
   * Ask Tellr: the user pointed at elements of the slide and sent a message about them. Without
   * it the stage points at nothing and behaves exactly as it did before pointing existed (Y1).
   */
  onAsk?: (message: string, elements: PointedElement[]) => void;
  /**
   * Hand layout (movable boxes): the frame moves and resizes what is pointed at, and arrow keys
   * nudge it. Layout mode needs an editable stage with `onAsk` too; without it the stage behaves
   * exactly as it did before hand layout existed (G1).
   */
  layoutTools?: boolean;
  /** A short message for the user from a hand-layout op the stage refused (U3: a chart's delete). */
  onNotice?: (message: string) => void;
}

/**
 * What the stage lets its parent do (U2). Each method is safe to call at any time and does nothing
 * unless layout mode is on and the live slide is pointing; the selection ops also need a non-empty
 * set and no box open on it (U8).
 */
export interface SlideStageHandle {
  /** Adds a text box or a box in the middle of the slide and selects it (spec §6.8). */
  add(kind: 'text' | 'box'): void;
  duplicateSelection(): void;
  deleteSelection(): void;
  stackSelection(to: 'front' | 'back'): void;
}

/** Slides author against a fixed 1280x720 canvas (the size ThumbnailRibbon and PresentationMode also assume). */
const SLIDE_WIDTH = 1280;
const SLIDE_HEIGHT = 720;
/** Never enlarge past 1:1 — upscaling a 720p slide just blurs it. */
const MAX_SCALE = 1;

/**
 * One discrete slide change per gesture (spec §4.1).
 *
 * The threshold exists to stop a single trackpad flick — which fires a burst of
 * events over ~100-300ms — from skipping several slides. It must NOT be used to
 * filter out small deltas: a mouse wheel reports deltaY of roughly 3-5 per notch,
 * so a threshold of 40 silently ignored every mouse user (measured: notches of
 * 3, 4, 5, 10 and 39 all did nothing). The cooldown is what enforces one slide
 * per gesture; the threshold only needs to reject sub-pixel noise.
 */

/** How long the "Saved" chip stays up. */
const SAVED_CHIP_MS = 1500;
/** C5: after editing is switched off mid-edit, how long to wait for the open box to end. */
const EDIT_GRACE_MS = 1000;
/** Gap between the format bar and the selection, in app px. */
const BAR_GAP = 8;
/** The server rejects more than 20 stage elements in one request (C34). */
const MAX_POINTED = 20;
/** A burst of nudges is one hand save, this long after the last (spec §6.6). */
const HAND_SAVE_IDLE_MS = 600;
/** The selection bar's root (SelectionBar.tsx). */
const SELECTION_BAR_SELECTOR = '[data-testid="selection-bar"]';
/** How long the selection rectangle's "too many" hint stays up. */
const HINT_MS = 3000;
/** Arrow key → nudge direction (spec §6.6): 1 slide px, or 10 with Shift. */
const NUDGES: Readonly<Record<string, readonly [number, number]>> = {
  ArrowLeft: [-1, 0],
  ArrowRight: [1, 0],
  ArrowUp: [0, -1],
  ArrowDown: [0, 1],
};
/** A selection-rectangle item's rect until the frame measures it (G10). */
const UNMEASURED: SelectionRect = { x: 0, y: 0, width: 0, height: 0 };

const FAILED: TextCommitResult = { status: 'failed' };
/** U10: the notice for a refused delete (Addendum (Task 4)). */
const CHART_DELETE_REFUSED = "This chart can't be deleted by hand. Ask Tellr to remove it.";

// ── documents ────────────────────────────────────────────────────────────────

/** What a stage document is built from. */
interface DocInputs {
  slideId: string;
  html: string;
  scripts: string;
  css: string;
  externalScripts: string[];
}

function stageDocument(
  html: string,
  inputs: Pick<DocInputs, 'css' | 'scripts' | 'externalScripts'>,
  includeEditBridge: boolean,
): string {
  return buildSlideDocument(html, {
    css: inputs.css,
    externalScripts: inputs.externalScripts,
    scripts: inputs.scripts,
    // The stage is the fixed 1280x720 clipping surface SlideTile used to be,
    // so it takes the same shared reset: no UA body margin, a slide root
    // pinned to the frame origin and flattened (dsv2 F3 / cross-review F2),
    // and the shared frame contract. Without it an authored
    // `.slide { margin: 32px auto }` silently truncated the slide's bottom.
    extraHeadStyle: SLIDE_PREVIEW_RESET_STYLE,
    // false adds nothing, so the read-only document stays byte-identical to the
    // pre-editing stage.
    includeEditBridge,
  });
}

/**
 * What the stage knows about one slide's editable document. The stage keeps one per slide for its
 * lifetime (S13), so paging away and back loses nothing. Commits and save results update it in
 * place, synchronously, so the next box's base already carries the last commit even while that
 * save is in flight (T3-A1).
 */
interface LiveRecord {
  slideId: string;
  /** The slide with unit annotations and every box committed on it, saved or not. */
  annotatedHtml: string;
  /** Built with point annotations (an `onAsk` stage). A record built the other way is stale (Y2). */
  pointed: boolean;
  /**
   * Y3: the stage's copy of what the frame on screen holds: the point-annotated HTML it was
   * mounted with, plus the raw html of each of its own commits. The frame is not reloaded after
   * a commit and its point ids never renumber, so this (not `annotatedHtml`) validates and
   * describes a point. Meaningless unless `pointed`.
   */
  frameHtml: string;
  /** Unit key (see `unitAt`) → that unit's latest commit on this record (S11, F6). */
  unitEdits: Map<string, UnitEdit>;
  /** What the stage believes the server holds: the build input, then the newest saved send. */
  storedHtml: string;
  storedSeq: number;
  /** Sent html still awaiting a result. A deck that carries one is the stage's own save (C3). */
  pendingKeys: string[];
  /** The slide.html this record was last shown for: a re-render of the same deck reuses it. */
  seenHtml: string;
  /** The document its frame was last mounted with. Rebuilt from annotatedHtml on each return. */
  srcDoc: string;
  css: string;
  scripts: string;
  externalScripts: string[];
}

/**
 * One box's edit on a record (S11), with what the box held before it (final review F6). A Retry
 * rebase writes `raw` only into a box that still holds one of `before`, or already holds the edit.
 */
interface UnitEdit {
  /** The raw innerHTML of the box's latest commit on this record. */
  raw: string;
  /**
   * The box's content (its innerHTML in the annotated slide) before each of its commits on this
   * record: first what the record was built with, then each earlier commit of the box. The server
   * holds one of them while this edit is unsaved.
   */
  before: readonly string[];
}

function buildRecord(inputs: DocInputs, pointed: boolean): LiveRecord {
  const annotatedHtml = annotateEditableUnits(inputs.html).html;
  // Y2: unit annotations first, then point annotations (annotatePointables clears stale marks).
  const frameHtml = pointed ? annotatePointables(annotatedHtml).html : annotatedHtml;
  return {
    slideId: inputs.slideId,
    annotatedHtml,
    pointed,
    frameHtml,
    unitEdits: new Map(),
    storedHtml: inputs.html,
    storedSeq: 0,
    pendingKeys: [],
    seenHtml: inputs.html,
    srcDoc: stageDocument(frameHtml, inputs, true),
    css: inputs.css,
    scripts: inputs.scripts,
    externalScripts: [...inputs.externalScripts],
  };
}

function sameStrings(a: readonly string[], b: readonly string[]): boolean {
  return a.length === b.length && a.every((v, i) => v === b[i]);
}

/**
 * Whether the deck now shown can keep the record's document, so the frame does not reload under
 * the user. The css, scripts and external scripts are compared by value: every refresh brings
 * new arrays. The html must be the one last shown, the one stored, or one the stage sent.
 */
function canReuse(record: LiveRecord, inputs: DocInputs, pointed: boolean): boolean {
  return (
    record.slideId === inputs.slideId &&
    record.pointed === pointed &&
    record.css === inputs.css &&
    record.scripts === inputs.scripts &&
    sameStrings(record.externalScripts, inputs.externalScripts) &&
    (inputs.html === record.seenHtml ||
      inputs.html === record.storedHtml ||
      record.pendingKeys.includes(inputs.html))
  );
}

/** One pointed element: its frame id and rect (slide px) from its edit-point, and its description. */
interface PointItem extends PointedElement {
  id: string;
  rect: SelectionRect;
}

/** The description a request carries: exactly these five keys (no frame id or rect). */
const described = ({ path, tag, label, text, name }: PointItem): PointedElement => ({
  path,
  tag,
  label,
  text,
  name,
});

/** The element a description names, as hand layout addresses it (handLayout.ts). */
const targetOf = ({ path, tag }: PointedElement): ElementRef => ({ path, tag });

/** One hand change (applyHand). */
interface HandChange {
  target: ElementRef;
  styles: HandStyles;
  /**
   * The element's point id in the frame on screen, when the frame must be told the stored style
   * and marker (edit-apply, G5). Omitted when the frame already shows the change it made.
   */
  pointId?: string;
  /** The target is the slide root (Send to back's isolation): it has no point id, so it goes as edit-apply's `root` (U12). */
  root?: boolean;
}

/** G6: one slide's coalesced hand save, waiting for HAND_SAVE_IDLE_MS of idle. */
interface PendingHandSave {
  record: LiveRecord;
  timer: ReturnType<typeof setTimeout>;
}

/** G12: the one outstanding tellr:edit-measure. */
interface MeasureRequest {
  seq: number;
  /** The frame window it was posted to: only its answer counts. */
  source: Window;
  onAnswer: (items: Measured[], root: RootMeasured) => void;
}

/** One undo step: the stored (stripped) slide html before and after it. */
interface HandHistoryEntry {
  before: string;
  after: string;
}

/**
 * U5: one slide's undo and redo stacks, and its base: the slide as the stage last built or sent
 * it, which the next step's `before` is.
 */
interface SlideHistory {
  undo: HandHistoryEntry[];
  redo: HandHistoryEntry[];
  base: string;
}

/** U6: a slide's history from a record built from the deck: nothing to undo, based on its html. */
function freshHistory(record: LiveRecord): SlideHistory {
  return { undo: [], redo: [], base: stripEditAnnotations(record.annotatedHtml) };
}

/** U9: an op that adds or removes elements, so the frame needs a new document. */
type StructuralOp = { kind: 'add'; what: 'text' | 'box' } | { kind: 'duplicate' | 'delete'; items: PointItem[] };

/** U11: the selection an op's result takes once its rebuilt frame says edit-ready. */
interface PendingResult {
  record: LiveRecord;
  /** The frame window the op replaced: an edit-ready from it is not the rebuilt frame's. */
  replaced: Window | null;
  items: Array<{ target: ElementRef; rect: SelectionRect }>;
  /** Add text box: the new element's box opens, its text selected. */
  open: boolean;
}

/**
 * U9, U10: what a structural op makes of the record's stored slide: the new slide (annotated, as
 * `annotatedHtml`) and the elements its result selects, with their rects (U11). Null when it does
 * nothing: a set item the frame did not measure, a target not found, or a chart duplicated (Task 9
 * disables that button). `'refused-chart-delete'` for a chart whose script is not guarded.
 */
function runStructuralOp(
  rec: LiveRecord,
  op: StructuralOp,
  measuredItems: Measured[],
  root: RootMeasured,
): { html: string; select: PendingResult['items'] } | 'refused-chart-delete' | null {
  if (op.kind === 'add') {
    const { html, added } = addHandElement(rec.annotatedHtml, op.what, deckLook(rec.css, rec.annotatedHtml), root);
    return { html, select: [{ target: added, rect: addedRect(op.what) }] };
  }
  const byId = new Map(measuredItems.map((m) => [m.pointId, m]));
  const targets = op.items.flatMap((item) => {
    const measured = byId.get(item.id);
    return measured ? [{ target: targetOf(item), measured }] : [];
  });
  if (targets.length < op.items.length) return null;
  if (op.kind === 'delete') {
    const deleted = deleteElements(rec.annotatedHtml, targets, rec.scripts);
    if (deleted !== null && 'refused' in deleted) return 'refused-chart-delete';
    return deleted === null ? null : { html: deleted.html, select: [] };
  }
  const duplicated = duplicateElements(rec.annotatedHtml, targets);
  if (duplicated === null || 'refused' in duplicated) return null;
  // One copy per outermost item, in set order (Addendum (Task 4)), each where its original was, 16 px on.
  const originals = outermost(op.items);
  return {
    html: duplicated.html,
    select: duplicated.copies.flatMap((target, k) => {
      const original = originals[k] === undefined ? undefined : byId.get(originals[k].id);
      return original ? [{ target, rect: copyRect(original.rect) }] : [];
    }),
  };
}

/** The stage's hand ops, as the latest render defines them (the handle and measure answers call these). */
interface HandOps extends SlideStageHandle {
  finishOp(rec: LiveRecord, op: StructuralOp, items: Measured[], root: RootMeasured): void;
  finishStack(rec: LiveRecord, moved: PointItem[], to: 'front' | 'back', items: Measured[]): void;
  finishBorder(rec: LiveRecord, hex: string, items: Measured[]): void;
}

function removeOne(list: string[], value: string): void {
  const i = list.indexOf(value);
  if (i >= 0) list.splice(i, 1);
}

// ── editing sessions and saves ───────────────────────────────────────────────

type Marks = { bold: boolean; italic: boolean; underline: boolean };

/** One box being edited. */
interface EditSession {
  /** The frame window the box lives in. Its commit and end count even after paging replaced it. */
  source: Window;
  slideId: string;
  unitId: string;
  kind: UnitKind;
  baseAnnotatedHtml: string;
  /** The record it was opened on (its slide's cached record when it opened). */
  record: LiveRecord;
  /** Saw edit-cancel (Escape). */
  cancelled: boolean;
  /**
   * Its document left the screen (paging, a rebuild, editing switched off). Its late commit and
   * end still count, but it never counts as an open box again, even when its record comes back
   * on screen in a new frame (S13).
   */
  detached: boolean;
}

/** A box is open when its session belongs to the document on screen. */
function isBoxOpen(session: EditSession | null, live: LiveRecord | null): session is EditSession {
  return session !== null && !session.detached && session.record === live;
}

interface SaveTicket {
  /** Send order. */
  seq: number;
  slideId: string;
  html: string;
  /** The live record it was sent from (its html is an own-save key there), else null. */
  record: LiveRecord | null;
  /**
   * The unit edits its html carries, by unit key. A save from a record carries that record's whole
   * map, since its base came from the record (S11).
   */
  unitEdits: ReadonlyMap<string, UnitEdit>;
  /**
   * U13: a hand save (applyHand, a structural op, undo, redo, or a Retry of one), the record's
   * whole slide. Failed, it is its slide's failure even with no unit edits, until Retry is sent or
   * a later save from the same record succeeds.
   */
  whole?: boolean;
}

/** Enough of a save to tell which units of which slide it wrote, from which record, and when it was sent. */
type SaveCover = Pick<SaveTicket, 'seq' | 'slideId' | 'record'> & { units: readonly string[]; whole: boolean };

function coverOf(save: SaveTicket): SaveCover {
  return {
    seq: save.seq,
    slideId: save.slideId,
    record: save.record,
    units: [...save.unitEdits.keys()],
    whole: save.whole === true,
  };
}

/**
 * U13: whether a save sent from the same record after the whole-record save `failure` is among
 * `saves`: it carried that record's whole slide, so the failed one's changes with it.
 */
function storedLater(failure: SaveTicket, saves: Iterable<SaveCover>): boolean {
  if (failure.record === null) return false;
  for (const save of saves) {
    if (save.slideId === failure.slideId && save.seq > failure.seq && save.record === failure.record) return true;
  }
  return false;
}

/**
 * Whether a whole-record save (a hand save, an undo or a redo) sent from the same record after the
 * text save `failure` is among `saves`. It carried that record's whole slide, every box committed on
 * it, so the failed text with it, or the slide an undo went back to: nothing of the failure is left
 * to retry, even when the record no longer lists the failed box among its unit edits.
 */
function wholeLater(failure: SaveTicket, saves: Iterable<SaveCover>): boolean {
  if (failure.record === null) return false;
  for (const save of saves) {
    if (save.whole && save.slideId === failure.slideId && save.seq > failure.seq && save.record === failure.record) {
      return true;
    }
  }
  return false;
}

/**
 * S11: the failed save's unit edits that no later save of the same slide among `saves` carries.
 * A later save that carries a unit holds either this edit (it came from the same record) or a
 * newer edit of that box, so the failed edit of that unit is not the one to restore.
 */
function uncovered(failure: SaveTicket, saves: Iterable<SaveCover>): Map<string, UnitEdit> {
  const left = new Map(failure.unitEdits);
  for (const save of saves) {
    if (save.slideId !== failure.slideId || save.seq <= failure.seq) continue;
    for (const key of save.units) left.delete(key);
  }
  return left;
}

function slideBody(html: string): HTMLElement {
  return new DOMParser().parseFromString('<!DOCTYPE html><body>' + html, 'text/html').body;
}

/** Y3: `html` with the unit `unitId`'s content replaced by the raw html of a commit. */
function withUnitContent(html: string, unitId: string, raw: string): string {
  const body = slideBody(html);
  const unit = Array.from(body.querySelectorAll(`[${EDIT_ID_ATTR}]`)).find(
    (el) => el.getAttribute(EDIT_ID_ATTR) === unitId,
  );
  if (!unit) return html;
  unit.innerHTML = raw;
  return body.innerHTML;
}

/**
 * Unit `id` of `annotatedHtml`: its key across records and its content (innerHTML), or null.
 *
 * The key is the child-index path from the body to its element, and its tag. Unit ids count only
 * the boxes that hold text, so a box emptied and saved shifts every later id once the slide is
 * annotated again; a path does not move, since an edit only replaces a unit's own children.
 * Covers and Retry rebases compare keys, never ids.
 */
function unitAt(annotatedHtml: string, id: string): { key: string; content: string } | null {
  const body = slideBody(annotatedHtml);
  const unit = Array.from(body.querySelectorAll(`[${EDIT_ID_ATTR}]`)).find(
    (el) => el.getAttribute(EDIT_ID_ATTR) === id,
  );
  if (!unit) return null;
  const path: number[] = [];
  for (let el: Element = unit; el !== body && el.parentElement; el = el.parentElement) {
    path.unshift(Array.prototype.indexOf.call(el.parentElement.children, el));
  }
  return { key: `${path.join('/')}:${unit.localName}`, content: unit.innerHTML };
}

/** The unit at `key` in `annotatedHtml` (its id and content), or null when it is no unit there. */
function unitAtKey(annotatedHtml: string, key: string): { id: string; content: string } | null {
  const [path, tagName] = key.split(':');
  let el: Element | undefined = slideBody(annotatedHtml);
  for (const i of path.split('/')) el = el?.children[Number(i)];
  const id = el && el.localName === tagName ? el.getAttribute(EDIT_ID_ATTR) : null;
  return el && id !== null ? { id, content: el.innerHTML } : null;
}

/**
 * Merges each unit edit into `base` (S11), but only into a box that still holds what it held
 * before the edit, or already holds the edit (final review F6). An edit whose box is gone, is no
 * unit any more, or holds something else (an AI turn reworked the slide) is written nowhere: its
 * key goes into `conflicts`.
 */
function applyUnitEdits(
  base: string,
  edits: ReadonlyMap<string, UnitEdit>,
): { html: string; changed: boolean; applied: Map<string, UnitEdit>; conflicts: string[] } {
  let html = base;
  let changed = false;
  const applied = new Map<string, UnitEdit>();
  const conflicts: string[] = [];
  for (const [key, edit] of edits) {
    const unit = unitAtKey(html, key);
    const merged = unit === null ? null : mergeUnitEdit(html, unit.id, edit.raw);
    if (!unit || !merged || (merged.changed && !edit.before.includes(unit.content))) {
      conflicts.push(key);
      continue;
    }
    applied.set(key, edit);
    html = merged.html;
    changed = changed || merged.changed;
  }
  return { html, changed, applied, conflicts };
}

type ChipStatus = 'saving' | 'saved' | 'failed';

/**
 * The status chip (spec §6.3.5, rulings S4, S11 and S13). It shows the newest save's state, except
 * that "Not saved" with Retry stays while any slide has a failure outstanding. A slide's failure
 * stays until Retry is sent or later successful saves of that slide cover every unit it edited.
 * Each slide holds one failure, its newest. "Saved" hides after SAVED_CHIP_MS; any new save
 * cancels that.
 */
function useSaveStatus() {
  const latestSeqRef = useRef(0);
  /** slide_id → that slide's outstanding failure. */
  const failuresRef = useRef(new Map<string, SaveTicket>());
  const hideTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  /** Saves not answered yet. */
  const inFlightRef = useRef(new Set<SaveTicket>());
  /** Saves that succeeded and could still cover a failure an older in-flight save reports. */
  const succeededRef = useRef<SaveCover[]>([]);
  const [latest, setLatest] = useState<'saving' | 'saved' | null>(null);
  const [failureCount, setFailureCount] = useState(0);

  useEffect(() => {
    const timer = hideTimerRef;
    return () => {
      if (timer.current) clearTimeout(timer.current);
    };
  }, []);

  const setFailure = (slideId: string, f: SaveTicket | null) => {
    if (f) failuresRef.current.set(slideId, f);
    else failuresRef.current.delete(slideId);
    setFailureCount(failuresRef.current.size);
  };

  const cancelHide = () => {
    if (hideTimerRef.current) clearTimeout(hideTimerRef.current);
    hideTimerRef.current = null;
  };

  const begin = (save: SaveTicket) => {
    cancelHide();
    inFlightRef.current.add(save);
    latestSeqRef.current = save.seq;
    setLatest('saving');
  };

  const settle = (save: SaveTicket, status: TextCommitResult['status']) => {
    const inFlight = inFlightRef.current;
    inFlight.delete(save);
    if (status === 'saved') succeededRef.current.push(coverOf(save));

    const current = failuresRef.current.get(save.slideId);
    if (status === 'failed') {
      if (!current || save.seq > current.seq) {
        // Answers can come back out of order: later saves that already succeeded may have
        // stored every unit this one edited, and then there is nothing to retry. U13: a
        // whole-record save is stored only by a later one from the same record.
        const left = uncovered(save, succeededRef.current);
        const outstanding = save.whole
          ? !storedLater(save, succeededRef.current)
          : left.size > 0 && !wholeLater(save, succeededRef.current);
        if (outstanding) setFailure(save.slideId, { ...save, unitEdits: left });
      }
    } else if (status === 'saved' && current?.whole) {
      // U13: only a later save from the same record carried the failed hand change.
      if (storedLater(current, [coverOf(save)])) setFailure(save.slideId, null);
    } else if (status === 'saved' && current) {
      // A partial cover drops those units from the failure; a full cover clears it, and so does a
      // later whole-record save from the same record.
      const left = uncovered(current, [coverOf(save)]);
      if (left.size === 0 || wholeLater(current, [coverOf(save)])) setFailure(save.slideId, null);
      else if (left.size < current.unitEdits.size) {
        setFailure(save.slideId, { ...current, unitEdits: left });
      }
    }

    // Only a save still in flight can fail later, and only a save sent after it can cover it.
    const oldest = Math.min(...Array.from(inFlight, (t) => t.seq));
    succeededRef.current = succeededRef.current.filter((c) => c.seq > oldest);

    // An older save settling never replaces the newer one's state.
    if (save.seq !== latestSeqRef.current) return;
    if (status === 'saved') {
      setLatest('saved');
      cancelHide();
      hideTimerRef.current = setTimeout(() => {
        hideTimerRef.current = null;
        setLatest(null);
      }, SAVED_CHIP_MS);
    } else {
      setLatest(null);
    }
  };

  /** Hands every outstanding failure to Retry, oldest first, and clears them. */
  const takeFailures = (): SaveTicket[] => {
    const all = Array.from(failuresRef.current.values()).sort((a, b) => a.seq - b.seq);
    failuresRef.current.clear();
    setFailureCount(0);
    return all;
  };

  /**
   * The failure's unit edits minus those a later save still in flight carries, counting only
   * saves sent from `base`: the rebase base then already holds that newer edit (S11, S13.6).
   */
  const notInFlightFrom = (f: SaveTicket, base: LiveRecord): Map<string, UnitEdit> =>
    uncovered(
      f,
      Array.from(inFlightRef.current)
        .filter((t) => t.record === base)
        .map(coverOf),
    );

  const status: ChipStatus | null = failureCount > 0 ? 'failed' : latest;
  return { status, begin, settle, takeFailures, notInFlightFrom };
}

/**
 * Where the format bar goes, in px relative to the stage root: above the selection, or below it
 * when above would leave the stage, and always inside the stage. The selection rect is in slide
 * px (the frame's own viewport), so it is scaled into app px first.
 */
function placeBar(
  rect: SelectionRect,
  scale: number,
  stage: DOMRect,
  frame: DOMRect,
  bar: DOMRect,
): { top: number; left: number } {
  const frameLeft = frame.left - stage.left;
  const frameTop = frame.top - stage.top;
  let top = frameTop + rect.y * scale - bar.height - BAR_GAP;
  if (top < 0) top = frameTop + (rect.y + rect.height) * scale + BAR_GAP;
  const within = (v: number, max: number) => Math.max(0, Math.min(v, max));
  return {
    top: within(top, stage.height - bar.height),
    left: within(frameLeft + rect.x * scale, stage.width - bar.width),
  };
}

/**
 * Where the Ask Tellr control goes, in px relative to the stage root: below the last pointed
 * element, or above it when below does not fit, and always inside the stage. Same scale math as
 * placeBar.
 */
function placeAsk(
  rect: SelectionRect,
  scale: number,
  stage: DOMRect,
  frame: DOMRect,
  control: DOMRect,
): { top: number; left: number } {
  const frameLeft = frame.left - stage.left;
  const frameTop = frame.top - stage.top;
  let top = frameTop + (rect.y + rect.height) * scale + BAR_GAP;
  if (top + control.height > stage.height) top = frameTop + rect.y * scale - control.height - BAR_GAP;
  const within = (v: number, max: number) => Math.max(0, Math.min(v, max));
  return {
    top: within(top, stage.height - control.height),
    left: within(frameLeft + rect.x * scale, stage.width - control.width),
  };
}

// ── the stage ────────────────────────────────────────────────────────────────

export const SlideStage = forwardRef<SlideStageHandle, SlideStageProps>(function SlideStage(
  {
    slides,
    css,
    externalScripts,
    editable = false,
    onCommitText,
    onEditingChange,
    onHoldChange,
    onActivity,
    onRetryConflict,
    onAsk,
    layoutTools,
    onNotice,
  },
  ref,
) {
  const { currentIndex, next, prev, first, last } = useViewer();
  const lastWheelRef = useRef(0);
  const fitRef = useRef<HTMLDivElement | null>(null);
  const stageRef = useRef<HTMLDivElement | null>(null);
  const frameRef = useRef<HTMLIFrameElement | null>(null);
  const [scale, setScale] = useState(1);

  const canEdit = editable && !!onCommitText;
  const pointing = !!onAsk;
  // G1: hand layout. Off, the stage posts no tellr:edit-layout and ignores every layout message.
  const layoutMode = canEdit && pointing && !!layoutTools;

  // Editing state. The refs are what message handlers read and write synchronously (several
  // bridge messages can arrive before React renders); the state mirrors drive the render.
  /** S13: one record per slide (slide_id → record), kept for the stage's lifetime. */
  const recordsRef = useRef(new Map<string, LiveRecord>());
  /** The record whose editable document is on screen (null while the read-only one is). */
  const recordRef = useRef<LiveRecord | null>(null);
  const sessionRef = useRef<EditSession | null>(null);
  // Latest callback, so handlers and timers see the current prop. Only ever called from handlers.
  const onEditingChangeRef = useRef(onEditingChange);
  onEditingChangeRef.current = onEditingChange;
  const onHoldChangeRef = useRef(onHoldChange);
  onHoldChangeRef.current = onHoldChange;
  const onActivityRef = useRef(onActivity);
  onActivityRef.current = onActivity;
  const onRetryConflictRef = useRef(onRetryConflict);
  onRetryConflictRef.current = onRetryConflict;
  const onAskRef = useRef(onAsk);
  onAskRef.current = onAsk;
  const onNoticeRef = useRef(onNotice);
  onNoticeRef.current = onNotice;
  // Y4: one ordered set of pointed elements per slide (slide_id → items), replaced, never mutated.
  const pointedRef = useRef(new Map<string, PointItem[]>());
  const [, bumpPointed] = useState(0);
  // The slide whose Ask Tellr input is open (null: the button, or nothing).
  const [askOpenFor, setAskOpenFor] = useState<string | null>(null);
  const [askPos, setAskPos] = useState<{ top: number; left: number } | null>(null);
  const [selectionBarPos, setSelectionBarPos] = useState<{ top: number; left: number } | null>(null);
  /** B13: the record an undo or redo rebuilt; its next edit-ready re-measures the set. */
  const remeasureRef = useRef<LiveRecord | null>(null);
  const seqRef = useRef(0);
  const [session, setSession] = useState<EditSession | null>(null);
  // The bridge has answered tellr:edit-hold for the open box: the menus' fields may take focus.
  const [holdReady, setHoldReady] = useState(false);
  // The seq of the hold in force; bumped when a hold starts or ends, so only its answer counts.
  const holdSeqRef = useRef(0);
  // Bumped to close the format bar's menus (Escape in the frame while one holds the box).
  const [dismissKey, setDismissKey] = useState(0);
  const [selection, setSelection] = useState<{
    rect: SelectionRect;
    marks: Marks;
    style?: SelectionTextStyle;
  } | null>(null);
  const [barPos, setBarPos] = useState<{ top: number; left: number } | null>(null);
  /** Bumped when a rejected save drops the record, so the frame reloads even on equal srcDoc (C6). */
  const [rebuilds, setRebuilds] = useState(0);
  const chip = useSaveStatus();

  // Hand layout state, read and written by handlers like the refs above.
  /** G8: slide_id → whether arrows nudge that slide's set. Only layout mode arms. */
  const armedRef = useRef(new Map<string, boolean>());
  /** G6: slide_id → its pending coalesced hand save (at most one per slide). */
  const handSavesRef = useRef(new Map<string, PendingHandSave>());
  const measureRef = useRef<MeasureRequest | null>(null);
  const measureSeqRef = useRef(0);
  /** G1: the frame window that last said edit-ready in layout mode; a scale change goes only to it. */
  const layoutReadyRef = useRef<Window | null>(null);
  // G10: the selection rectangle's "too many" hint.
  const [hintShown, setHintShown] = useState(false);
  const hintTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  /** The latest render's hand-save functions, for timers and effects (G6: never a stale closure). */
  const handRef = useRef<{ flush: () => Promise<void>; due: (slideId: string) => void }>({
    flush: () => Promise.resolve(),
    due: () => {},
  });
  /** U5: slide_id → its undo history, kept while the slide's record is (U6). */
  const handHistoryRef = useRef(new Map<string, SlideHistory>());
  /** U11: the selection a structural op's result takes on its rebuilt frame's first edit-ready. */
  const resultRef = useRef<PendingResult | null>(null);
  /**
   * U16: the frame window the latest rebuild replaced. Its new iframe goes on screen at the next
   * render, which a message event's rebuild leaves to a later task, so until then frameRef still
   * names the old frame. Nothing it posts counts: its point ids are not the rebuilt frame copy's.
   */
  const retiredFrameRef = useRef<Window | null>(null);
  /** The latest render's hand ops, for the handle and measure answers (U2: never a stale closure). */
  const handOpsRef = useRef<HandOps | null>(null);
  useImperativeHandle(
    ref,
    () => ({
      add: (kind) => handOpsRef.current?.add(kind),
      duplicateSelection: () => handOpsRef.current?.duplicateSelection(),
      deleteSelection: () => handOpsRef.current?.deleteSelection(),
      stackSelection: (to) => handOpsRef.current?.stackSelection(to),
    }),
    [],
  );

  // Fit the 1280x720 slide inside the stage, preserving aspect ratio. The iframe
  // must lay out at its intrinsic size and be transform-scaled (the approach
  // ThumbnailRibbon uses, as the removed SlideTile did): sizing the iframe element itself
  // does NOT scale its content, it just crops it — which is what shipped, and the
  // slide overflowed the viewport on both sides. Unlike the old SlideTile (width-only fit,
  // scrolls vertically) the stage is a fixed pane, so fit on BOTH axes.
  useEffect(() => {
    const el = fitRef.current;
    if (!el) return;
    const update = () => {
      const { width, height } = el.getBoundingClientRect();
      if (width === 0 || height === 0) return;
      setScale(Math.min(width / SLIDE_WIDTH, height / SLIDE_HEIGHT, MAX_SCALE));
    };
    update();
    // ResizeObserver, not window.resize: the stage also changes size when the
    // drawer is resized or either side panel collapses, with no window event.
    const ro = new ResizeObserver(update);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // The stage's own wheel and the bridge's forwarded wheel share one threshold and one cooldown:
  // a trackpad gesture that crosses the frame edge still moves one slide.
  const pageByWheel = useCallback(
    (deltaY: number) => {
      if (Math.abs(deltaY) < WHEEL_THRESHOLD) return;
      const now = Date.now();
      if (now - lastWheelRef.current < WHEEL_COOLDOWN_MS) return;
      lastWheelRef.current = now;
      if (deltaY > 0) next();
      else prev();
    },
    [next, prev],
  );

  const handleWheel = useCallback(
    (e: React.WheelEvent) => {
      // While a box is being edited the wheel never pages (spec §6.3.5).
      if (isBoxOpen(sessionRef.current, recordRef.current)) return;
      pageByWheel(e.deltaY);
    },
    [pageByWheel],
  );

  const slide = slides[currentIndex];
  const inputs: DocInputs | null = slide
    ? {
        slideId: slide.slide_id,
        html: slide.html,
        scripts: slide.scripts || '',
        css,
        externalScripts,
      }
    : null;

  // The live record: the shown slide's cached record when the deck still lets it be reused (S13).
  // Reuse keeps the frame (and the caret in the next box) through the stage's own saves, and keeps
  // every box typed on the slide across paging; anything else re-annotates and replaces it.
  let record: LiveRecord | null = null;
  const onScreen = recordRef.current;
  const cached = inputs ? (recordsRef.current.get(inputs.slideId) ?? null) : null;
  if (inputs) {
    if (canEdit) {
      const reusable = cached !== null && canReuse(cached, inputs, pointing);
      record = reusable ? cached : buildRecord(inputs, pointing);
    } else if (
      cached !== null &&
      cached === onScreen &&
      // The grace keeps the document on screen as it was built: SlideViewer drops onAsk together
      // with editability, so the record's own pointing setting is the one compared (Y2 rebuilds
      // only an editable stage's records).
      canReuse(cached, inputs, cached.pointed) &&
      isBoxOpen(session, cached)
    ) {
      // C5: editing was switched off with a box open. Keep its document until that box ends
      // (it saves first) or EDIT_GRACE_MS pass. No new box can open meanwhile (S2).
      record = cached;
    }
  }
  const inGrace = !canEdit && record !== null;

  // S13.2: a cached record coming back on screen mounts a new frame anyway, so rebuild its
  // document from every box committed on it, saved or not. While its frame stays mounted the
  // document never changes for the stage's own saves (C3).
  // Y2: that new frame needs every point id, which commits stripped from a committed box's
  // descendants (M6). It is also the new frame copy (Y3).
  const remounting = record !== null && record === cached && record !== onScreen;
  const remountHtml =
    remounting && record?.pointed ? annotatePointables(record.annotatedHtml).html : record?.annotatedHtml;
  const recordSrcDoc =
    record === null
      ? null
      : remounting
        ? stageDocument(remountHtml ?? record.annotatedHtml, record, true)
        : record.srcDoc;

  const readOnlyDoc = useMemo(() => {
    if (!slide) return '';
    return stageDocument(slide.html, { css, externalScripts, scripts: slide.scripts || '' }, false);
  }, [slide, css, externalScripts]);
  const srcDoc = recordSrcDoc ?? readOnlyDoc;

  // Commit the record this render shows. Handlers read it from the refs.
  useLayoutEffect(() => {
    const records = recordsRef.current;
    // G6: the record on screen is changing (paging by any path, a rebuild, editing switched off),
    // so a pending nudge goes now, while its record is still its slide's cached one.
    if (record !== recordRef.current) void handRef.current.flush();
    if (record && inputs && recordSrcDoc !== null) {
      // U6: a record built from the deck (the slide's first showing, an AI turn, pointing flipped)
      // starts the slide's undo history afresh; its cached record coming back keeps it.
      if (records.get(record.slideId) !== record) handHistoryRef.current.set(record.slideId, freshHistory(record));
      record.srcDoc = recordSrcDoc;
      if (remounting && record.pointed && remountHtml !== undefined) record.frameHtml = remountHtml;
      record.seenHtml = inputs.html;
      records.set(record.slideId, record);
    }
    // The document a session was opened in has left the screen: it is no open box any more.
    if (record !== recordRef.current && sessionRef.current) sessionRef.current.detached = true;
    // U11: another record on screen first drops an op's result selection.
    if (resultRef.current !== null && resultRef.current.record !== record) resultRef.current = null;
    // B13: likewise an undo's or redo's re-measure mark.
    if (remeasureRef.current !== null && remeasureRef.current !== record) remeasureRef.current = null;
    recordRef.current = record;
    // S13.1: forget slides that left the deck.
    const ids = new Set(slides.map((s) => s.slide_id));
    for (const id of Array.from(records.keys())) if (!ids.has(id)) records.delete(id);
    for (const id of Array.from(pointedRef.current.keys())) {
      if (!ids.has(id)) pointedRef.current.delete(id);
    }
    for (const id of Array.from(armedRef.current.keys())) {
      if (!ids.has(id)) armedRef.current.delete(id);
    }
    for (const id of Array.from(handHistoryRef.current.keys())) {
      if (!ids.has(id)) handHistoryRef.current.delete(id);
    }
  });

  // Y2: turning Ask Tellr on or off rebuilds every record (canReuse) and forgets every set.
  const prevPointingRef = useRef(pointing);
  useLayoutEffect(() => {
    if (prevPointingRef.current === pointing) return;
    prevPointingRef.current = pointing;
    pointedRef.current.clear();
    armedRef.current.clear();
    setAskOpenFor(null);
    bumpPointed((n) => n + 1);
  }, [pointing]);

  // G1, G6: layout mode turning off, for any reason, tells the frame on screen (the bridge drops a
  // running gesture, spec §6.1) and sends a pending nudge at once. A scale change while it stays on
  // gives a bridge that has said edit-ready the new scale; a frame still loading gets it with its
  // edit-ready, so nothing is posted at mount.
  const prevLayoutRef = useRef({ on: layoutMode, scale });
  useLayoutEffect(() => {
    const was = prevLayoutRef.current;
    prevLayoutRef.current = { on: layoutMode, scale };
    const win = frameRef.current?.contentWindow ?? null;
    if (was.on && !layoutMode) {
      win?.postMessage({ type: 'tellr:edit-layout', enabled: false, scale } satisfies ParentToBridge, '*');
      void handRef.current.flush();
      resultRef.current = null; // U11: an op's result selection is dropped too
      remeasureRef.current = null; // B13
    } else if (layoutMode && was.on && was.scale !== scale && win !== null && win === layoutReadyRef.current) {
      win.postMessage({ type: 'tellr:edit-layout', enabled: true, scale } satisfies ParentToBridge, '*');
    }
  }, [layoutMode, scale]);

  // G6: a pending nudge is saved on unmount too; the hint's timer does not outlive the stage.
  useEffect(() => {
    const hand = handRef;
    const hintTimer = hintTimerRef;
    return () => {
      if (hintTimer.current) clearTimeout(hintTimer.current);
      void hand.current.flush();
    };
  }, []);

  const closeSession = useCallback(() => {
    const wasOpen = sessionRef.current !== null;
    sessionRef.current = null;
    if (wasOpen) onEditingChangeRef.current?.(false);
    onHoldChangeRef.current?.(false);
    setSession(null);
    setSelection(null);
    setHoldReady(false);
  }, []);

  // C5: losing editability moves focus to the stage root when the frame holds it (a box open,
  // or just focus): the frame's blur makes the bridge commit and end the box, and a read-only
  // document has no bridge to forward keys. Focus elsewhere (the chat box) is left alone.
  const prevCanEditRef = useRef(canEdit);
  useLayoutEffect(() => {
    const lost = prevCanEditRef.current && !canEdit;
    prevCanEditRef.current = canEdit;
    if (!lost) return;
    const frameEl = frameRef.current;
    const frameFocused = frameEl !== null && document.activeElement === frameEl;
    const s = sessionRef.current;
    const open = isBoxOpen(s, recordRef.current);
    // A box a menu holds ignores the blur below, so tell it to close (and commit) outright.
    if (open) s.source.postMessage({ type: 'tellr:edit-exit' } satisfies ParentToBridge, '*');
    if (open || frameFocused) {
      stageRef.current?.focus();
    }
  }, [canEdit]);

  // C5 cap: if the open box never ends, close it and show today's document.
  useEffect(() => {
    if (!inGrace) return;
    const timer = setTimeout(closeSession, EDIT_GRACE_MS);
    return () => clearTimeout(timer);
  }, [inGrace, closeSession]);

  // ── saves ──

  const settleSave = (save: SaveTicket, result: TextCommitResult) => {
    const rec = save.record;
    if (rec) {
      removeOne(rec.pendingKeys, save.html);
      // S5: the stored html is the html the stage sent, whatever saved.html says.
      if (result.status === 'saved' && save.seq > rec.storedSeq) {
        rec.storedHtml = save.html;
        rec.storedSeq = save.seq;
      }
      if (result.status === 'rejected') {
        // C6, S13.4: drop the local edit. The slide's next showing rebuilds from the deck's
        // slide.html, which the viewer has refreshed. A box still on this record would build on
        // the refused text, so it closes too.
        const records = recordsRef.current;
        if (records.get(rec.slideId) === rec) records.delete(rec.slideId);
        if (sessionRef.current?.record === rec) closeSession();
        if (rec === recordRef.current) {
          // On screen: rebuild now, and reload the frame even if that html is unchanged.
          recordRef.current = null;
          setRebuilds((n) => n + 1);
        }
      }
    }
    // U6, spec §6.11: a refused save of a slide, from any record, drops that slide's undo history.
    if (result.status === 'rejected') clearHistory(save.slideId);
    chip.settle(save, result.status);
  };

  /**
   * Sends one save; resolves once its result is settled (flushHandSaves waits on it). `step`: an
   * undo step in layout mode (U5), pushed by noteSent when the save comes from its slide's record.
   */
  const submit = (draft: Omit<SaveTicket, 'seq'>, step = false): Promise<void> => {
    if (!onCommitText) return Promise.resolve();
    const save: SaveTicket = { ...draft, seq: ++seqRef.current };
    // C3: registered before the await, so a refresh that lands first keeps the frame.
    save.record?.pendingKeys.push(save.html);
    if (save.record !== null && recordsRef.current.get(save.slideId) === save.record) {
      noteSent(save.slideId, save.html, step);
    }
    chip.begin(save);
    let pending: Promise<TextCommitResult>;
    try {
      pending = onCommitText(save.slideId, save.html);
    } catch {
      pending = Promise.resolve(FAILED);
    }
    return pending.then(
      (result) => settleSave(save, result),
      () => settleSave(save, FAILED),
    );
  };

  /** S13.5: one Retry re-sends every slide's outstanding failure. */
  const retrySave = () => {
    // Nothing can send them: keep the failures (and Retry) rather than drop the edits.
    if (!onCommitText) return;
    for (const failed of chip.takeFailures()) retryFailure(failed);
  };

  const retryFailure = (failed: SaveTicket) => {
    const cached = recordsRef.current.get(failed.slideId) ?? null;
    if (cached !== null && failed.record === cached) {
      // S4: the slide's record still holds the failed edit and every later one on that slide,
      // so re-send all of it; the failed payload alone would revert the later edits. U13: a
      // retried hand save stays a whole-record save, so failing again it is shown again.
      submit({
        slideId: cached.slideId,
        html: stripEditAnnotations(cached.annotatedHtml),
        record: cached,
        unitEdits: new Map(cached.unitEdits),
        whole: failed.whole,
      });
      return;
    }

    // Past here the failed save's record is gone (rebuilt from the deck, or dropped by a refusal),
    // and only its unit edits can be rebased. F6: an edit whose box changed is written nowhere, and
    // a hand save's moves, fills and structural changes lived only in that record, so they cannot
    // be put back either. Either way the viewer tells the user, once.
    const tellUnapplied = (conflicts: readonly string[]) => {
      if (failed.whole === true || conflicts.length > 0) onRetryConflictRef.current?.(failed.slideId);
    };

    // S11: the failed save's record was rebuilt since, so its snapshot may predate later edits of
    // the slide. Rebase the failed unit edits onto the slide's latest html instead.
    if (cached !== null) {
      // The slide's record, on screen or not, holds the deck's html plus every box since. A unit
      // that a later save from it still carries has a newer edit there: leave it to that save.
      const rebased = applyUnitEdits(cached.annotatedHtml, chip.notInFlightFrom(failed, cached));
      tellUnapplied(rebased.conflicts);
      if (!rebased.changed) return; // already there (or nothing could be put back): nothing to send
      cached.annotatedHtml = rebased.html;
      for (const [key, edit] of rebased.applied) cached.unitEdits.set(key, edit);
      // A box on that record whose commit is still on its way builds on the rebased edits too,
      // so its save does not undo them.
      const s = sessionRef.current;
      if (s !== null && s.record === cached) {
        s.baseAnnotatedHtml = applyUnitEdits(s.baseAnnotatedHtml, rebased.applied).html;
      }
      submit({
        slideId: cached.slideId,
        html: stripEditAnnotations(rebased.html),
        record: cached,
        unitEdits: new Map(cached.unitEdits),
      });
      return;
    }
    const deckSlide = slides.find((sl) => sl.slide_id === failed.slideId);
    if (!deckSlide) {
      // The slide is gone: send what failed unchanged, and the viewer reports the removal.
      submit({ slideId: failed.slideId, html: failed.html, record: null, unitEdits: failed.unitEdits });
      return;
    }
    // No record for the slide (a rejected save dropped it): rebase onto the deck's html.
    const rebased = applyUnitEdits(annotateEditableUnits(deckSlide.html).html, failed.unitEdits);
    tellUnapplied(rebased.conflicts);
    if (!rebased.changed) return; // already stored (or nothing could be put back): nothing to send
    submit({
      slideId: failed.slideId,
      html: stripEditAnnotations(rebased.html),
      record: null,
      unitEdits: rebased.applied,
    });
  };

  // ── hand layout: applying and saving ──

  /**
   * G6: a hand save of a record, as a text save from it: the stored slide with every box and hand
   * change on it, through the viewer's chain (so it carries expected_version). A record a rejected
   * save dropped since (C6) sends nothing: the user was told already. It is a whole-record save
   * (U13), and an undo step unless `step` is false (undo and redo, U5).
   */
  const sendHandSave = (rec: LiveRecord, step = true): Promise<void> => {
    if (recordsRef.current.get(rec.slideId) !== rec) return Promise.resolve();
    return submit(
      {
        slideId: rec.slideId,
        html: stripEditAnnotations(rec.annotatedHtml),
        record: rec,
        unitEdits: new Map(rec.unitEdits),
        whole: true,
      },
      step,
    );
  };

  /** Takes a slide's pending coalesced save off the clock (and returns it). */
  const takeHandSave = (slideId: string): PendingHandSave | undefined => {
    const pending = handSavesRef.current.get(slideId);
    if (pending) {
      clearTimeout(pending.timer);
      handSavesRef.current.delete(slideId);
    }
    return pending;
  };

  /**
   * G6: sends every pending coalesced hand save now, before it returns, and resolves once they
   * settle. Called before the record on screen changes, when layout mode turns off, before an Ask
   * Tellr send and on unmount; Task 8 calls it before its structural ops and its undo.
   */
  const flushHandSaves = (): Promise<void> => {
    const due = Array.from(handSavesRef.current.keys()).flatMap((id) => takeHandSave(id)?.record ?? []);
    return Promise.all(due.map((rec) => sendHandSave(rec))).then(() => undefined);
  };

  handRef.current = {
    flush: flushHandSaves,
    due: (slideId) => {
      const pending = takeHandSave(slideId);
      if (pending) void sendHandSave(pending.record);
    },
  };

  /**
   * G5: tells the frame on screen the stored style text and marker of each element (edit-apply),
   * so its live elements equal the stored ones (a list text edit compares them exactly). The slide
   * root, which has no point id, goes as the message's `root` (U12).
   */
  const pushHand = (
    rec: LiveRecord,
    targets: ReadonlyArray<{ pointId: string; target: ElementRef }>,
    root?: ElementRef,
  ) => {
    if ((targets.length === 0 && root === undefined) || rec !== recordRef.current) return;
    const stored = (target: ElementRef) => ({
      style: styleAttrOf(rec.annotatedHtml, target),
      hand: handAttrOf(rec.annotatedHtml, target),
    });
    frameRef.current?.contentWindow?.postMessage(
      {
        type: 'tellr:edit-apply',
        items: targets.map(({ pointId, target }) => ({ pointId, ...stored(target) })),
        ...(root === undefined ? {} : { root: stored(root) }),
      } satisfies ParentToBridge,
      '*',
    );
  };

  /**
   * G4: writes hand changes into a slide's cached record and saves them; false (nothing changed)
   * when there is no record or any target refuses. The stored slide takes every change or none;
   * then the frame copy, and the base of a box open on the record (C20, so its commit keeps them),
   * take each change they can. A change with a pointId is pushed to the frame (G5). The save goes
   * now (taking any pending one with it) or after HAND_SAVE_IDLE_MS of idle (G6).
   */
  const applyHand = (slideId: string, changes: readonly HandChange[], how: 'now' | 'coalesce'): boolean => {
    const rec = recordsRef.current.get(slideId);
    if (!rec) return false;
    let stored = rec.annotatedHtml;
    for (const { target, styles } of changes) {
      const next = setHandStyles(stored, target, styles);
      if (next === null) return false;
      stored = next;
    }
    const eachTaken = (html: string) =>
      changes.reduce((h, { target, styles }) => setHandStyles(h, target, styles) ?? h, html);
    rec.annotatedHtml = stored;
    rec.frameHtml = eachTaken(rec.frameHtml);
    const s = sessionRef.current;
    if (s !== null && s.record === rec) s.baseAnnotatedHtml = eachTaken(s.baseAnnotatedHtml);

    pushHand(
      rec,
      changes.flatMap(({ target, pointId, root }) => (pointId === undefined || root ? [] : [{ pointId, target }])),
      changes.find((c) => c.root)?.target,
    );

    takeHandSave(slideId);
    if (how === 'now') void sendHandSave(rec);
    else {
      handSavesRef.current.set(slideId, {
        record: rec,
        timer: setTimeout(() => handRef.current.due(slideId), HAND_SAVE_IDLE_MS),
      });
    }
    return true;
  };

  // ── hand layout: undo history (U5–U7, U9) ──

  /**
   * U5: a save of a slide went from its cached record, so it moves the slide's base. A `step` (a
   * text commit, hand save or structural op in layout mode) whose html differs from the base is
   * first pushed as an undo step, and clears redo.
   */
  const noteSent = (slideId: string, html: string, step: boolean) => {
    const history = handHistoryRef.current.get(slideId);
    if (!history) {
      handHistoryRef.current.set(slideId, { undo: [], redo: [], base: html });
      return;
    }
    if (step && html !== history.base) {
      history.undo.push({ before: history.base, after: html });
      history.redo = [];
    }
    history.base = html;
  };

  /** U6, U7: forgets a slide's undo and redo steps; its base stays. */
  const clearHistory = (slideId: string) => {
    const history = handHistoryRef.current.get(slideId);
    if (history) {
      history.undo = [];
      history.redo = [];
    }
  };

  /**
   * U9: puts `html` (a stored, stripped slide) on the slide's cached record in place, so saves in
   * flight still settle on it and a refresh with html the stage sent still reuses it, and replaces
   * the frame on screen with a new iframe built from it, so nothing the old document posts counts.
   * The stage root takes focus as the frame goes (a removed frame would drop it to the body), unless
   * a field outside the stage (the chat box) holds it, so the next arrow, Delete or ⌘Z reaches the
   * stage. An earlier op's result selection was for the frame this one replaces, so it is dropped.
   * The record keeps only the unit edits `html` still carries (Retry rebases them onto a rebuilt
   * slide, so an undone text edit, or one in a deleted box, must not come back through it).
   */
  const rebuildSlide = (rec: LiveRecord, html: string) => {
    rec.annotatedHtml = annotateEditableUnits(html).html;
    for (const [key, edit] of Array.from(rec.unitEdits)) {
      const unit = unitAtKey(rec.annotatedHtml, key);
      const merged = unit === null ? null : mergeUnitEdit(rec.annotatedHtml, unit.id, edit.raw);
      if (merged === null || merged.changed) rec.unitEdits.delete(key);
    }
    rec.frameHtml = rec.pointed ? annotatePointables(rec.annotatedHtml).html : rec.annotatedHtml;
    rec.srcDoc = stageDocument(rec.frameHtml, rec, true);
    resultRef.current = null;
    const stageEl = stageRef.current;
    const active = document.activeElement;
    const typingOutside = isTypingTarget(active) && !(stageEl?.contains(active) ?? false);
    if (stageEl && !typingOutside) stageEl.focus({ preventScroll: true });
    retiredFrameRef.current = frameRef.current?.contentWindow ?? null;
    setRebuilds((n) => n + 1);
  };

  /**
   * U7, C22: undo or redo one step on the live slide. A pending nudge is sent first, so it is the
   * step undone. A step applies only to the slide it left: when the slide the stage holds is not
   * that (a Retry rebased an edit onto it since), the slide's history is forgotten instead.
   * Otherwise the slide is rebuilt from the step's other side and saved (no step of its own), and
   * the step moves to the other stack. The set and its arming stay; the rebuilt frame remaps them.
   */
  const stepHistory = (live: LiveRecord, direction: 'undo' | 'redo') => {
    void flushHandSaves();
    const history = handHistoryRef.current.get(live.slideId);
    const from = direction === 'undo' ? history?.undo : history?.redo;
    const entry = from?.at(-1);
    if (!history || !from || !entry) return;
    const [left, restored] = direction === 'undo' ? [entry.after, entry.before] : [entry.before, entry.after];
    if (stripEditAnnotations(live.annotatedHtml) !== left) {
      clearHistory(live.slideId);
      return;
    }
    from.pop();
    (direction === 'undo' ? history.redo : history.undo).push(entry);
    rebuildSlide(live, restored);
    remeasureRef.current = live; // B13: the rebuilt frame's rects are not the old ones
    void sendHandSave(live, false);
  };

  /**
   * U7, U8: what a key means to hand layout on the live slide, in layout mode with no box and no Ask
   * Tellr input open there. Undo and redo are the stage's even with nothing to undo; Delete,
   * Backspace and ⌘D act only on an armed, non-empty set. True when the key was the stage's (its
   * root prevents it, so the viewer does not page too), false when it keeps today's meaning.
   */
  const handKey = (press: KeyPress): boolean => {
    const command = handCommand(press);
    const live = layoutMode ? livePointing() : null;
    if (command === null || !live || isBoxOpen(sessionRef.current, live) || askOpenFor === live.slideId) {
      return false;
    }
    if (command === 'undo' || command === 'redo') {
      stepHistory(live, command);
      return true;
    }
    if (!armedRef.current.get(live.slideId) || (pointedRef.current.get(live.slideId)?.length ?? 0) === 0) {
      return false;
    }
    if (command === 'delete') deleteSelection();
    else duplicateSelection();
    return true;
  };

  // ── pointed set (Ask Tellr) ──

  /** The record on screen when pointing is live there, else null. */
  const livePointing = () => {
    const live = recordRef.current;
    return live !== null && live.pointed && onAskRef.current ? live : null;
  };

  /**
   * Tells the frame on screen which elements of the live slide's set to outline. In layout mode it
   * also says whether that set is armed: the bridge shows resize handles only on an armed set
   * (G20), so a text click's set gets none. Off, the message is exactly as before layout mode.
   */
  const postPointed = (live: LiveRecord) => {
    const ids = (pointedRef.current.get(live.slideId) ?? []).map((i) => i.id);
    const msg: ParentToBridge = layoutMode
      ? { type: 'tellr:edit-pointed', ids, handles: armedRef.current.get(live.slideId) === true }
      : { type: 'tellr:edit-pointed', ids };
    // '*': the sandboxed frame has an opaque origin, as with every other message to it.
    frameRef.current?.contentWindow?.postMessage(msg, '*');
  };

  /**
   * Replaces a slide's set, tells the frame on screen which elements to outline, and renders.
   * `armed` is the slide's arming with the new set (G8; it defaults to the arming it has), set
   * before the frame is told so one message carries both (G20). An empty set is never armed.
   */
  const setPointedItems = (
    live: LiveRecord,
    items: PointItem[],
    armed = armedRef.current.get(live.slideId) === true,
  ) => {
    if (items.length > 0) {
      pointedRef.current.set(live.slideId, items);
      if (armed) armedRef.current.set(live.slideId, true);
      else armedRef.current.delete(live.slideId);
    } else {
      pointedRef.current.delete(live.slideId);
      // G8: an empty set (by any path) disarms its slide.
      armedRef.current.delete(live.slideId);
      setAskOpenFor(null);
    }
    bumpPointed((n) => n + 1);
    postPointed(live);
  };

  /**
   * G8: arms or disarms a slide whose set stays as it is. G20: when that changes the arming of a
   * non-empty set in layout mode, the frame is told again (same ids), so its handles follow.
   */
  const setArmed = (live: LiveRecord, armed: boolean) => {
    const was = armedRef.current.get(live.slideId) === true;
    if (armed) armedRef.current.set(live.slideId, true);
    else armedRef.current.delete(live.slideId);
    if (was !== armed && layoutMode && (pointedRef.current.get(live.slideId)?.length ?? 0) > 0) {
      postPointed(live);
    }
  };

  /** Y3: describes each item again from the frame copy by its id; an item whose id is gone drops. */
  const refreshPointed = (live: LiveRecord) => {
    const items = pointedRef.current.get(live.slideId);
    if (!items) return;
    const fresh = items.flatMap((item) => {
      const d = describePoint(live.frameHtml, item.id);
      return d ? [{ ...item, ...d }] : [];
    });
    if (fresh.length < items.length) setPointedItems(live, fresh);
    else {
      pointedRef.current.set(live.slideId, fresh);
      bumpPointed((n) => n + 1);
    }
  };

  /** Y5: a rebuilt frame has new ids; each item keeps its place by (path, tag). */
  const remapPointed = (live: LiveRecord) => {
    const items = pointedRef.current.get(live.slideId);
    if (!items || items.length === 0) return;
    const fresh = items.flatMap((item) => {
      const id = pointIdAt(live.frameHtml, item.path, item.tag);
      const d = id === null ? null : describePoint(live.frameHtml, id);
      return id !== null && d ? [{ ...item, ...d, id }] : [];
    });
    setPointedItems(live, fresh);
  };

  /** Y6: one accepted edit-point from the frame on screen. */
  const pointAt = (id: string | null, rect: SelectionRect | null, additive: boolean) => {
    const live = livePointing();
    if (!live) return;
    const items = pointedRef.current.get(live.slideId) ?? [];
    if (id === null) {
      onActivityRef.current?.();
      if (!additive && items.length > 0) setPointedItems(live, []);
      if (layoutMode) focusStage(live); // G13, G13a: a background press, additive or not
      return;
    }
    // Only ids the frame copy has: the slide's own scripts can post anything (spec §7). And only
    // an id one element has: Enter and Add bullet copy a bullet's id onto the new bullet, and the
    // first match would be the source bullet (final review I4).
    const d = describeUniquePoint(live.frameHtml, id);
    if (!d || rect === null) return;
    onActivityRef.current?.();
    const item: PointItem = { ...d, id, rect };
    let next = items; // unchanged: an additive point at a new element when the set is full
    if (!additive) next = [item];
    else if (items.some((i) => i.id === id)) next = items.filter((i) => i.id !== id);
    else if (items.length < MAX_POINTED) next = [...items, item];
    if (!layoutMode) {
      if (next !== items) setPointedItems(live, next);
      return;
    }
    const place = unitPlace(live.frameHtml, id);
    const armed = pointArms(live, place, additive, next);
    if (next !== items) setPointedItems(live, next, armed);
    else setArmed(live, armed);
    // G13, G13a: an additive point never opens a box, and nor does a point outside every text unit,
    // so either takes focus to the stage. A plain point on text may open a box on release, and the
    // bridge focuses that box itself.
    if (additive || (place !== null && place.own === null && place.inside === null)) focusStage(live);
  };

  /**
   * G8: whether an accepted point at an element leaves the live slide armed (layout mode), given
   * the set it leaves.
   *   - Additive: armed while the set is not empty.
   *   - Plain: the set is that element, armed unless it is the open box's unit or inside it (a
   *     click placing the caret in open text never arms, spec §6.6), even after an earlier arming.
   */
  const pointArms = (live: LiveRecord, place: UnitPlace | null, additive: boolean, next: PointItem[]) => {
    if (additive) return next.length > 0;
    const s = sessionRef.current;
    return !(isBoxOpen(s, live) && place !== null && (place.own === s.unitId || place.inside === s.unitId));
  };

  /**
   * G13: in layout mode the bridge default-prevents a press outside a box, so the frame does not
   * take focus. A layout press with no box open gives the stage root focus, unless focus is
   * already in the stage (the frame is inside it), so arrows reach the stage, not the chat box.
   */
  const focusStage = (live: LiveRecord) => {
    const stageEl = stageRef.current;
    if (!stageEl || isBoxOpen(sessionRef.current, live) || stageEl.contains(document.activeElement)) return;
    stageEl.focus({ preventScroll: true });
  };

  /** Y8: Escape with no box and no input open. */
  const clearPointed = () => {
    const live = livePointing();
    if (live && (pointedRef.current.get(live.slideId)?.length ?? 0) > 0) setPointedItems(live, []);
  };

  const sendAsk = (message: string) => {
    const live = livePointing();
    const items = live ? pointedRef.current.get(live.slideId) : undefined;
    const text = message.trim();
    if (!live || !items || items.length === 0 || text === '') return;
    // G14: a pending nudge goes onto the viewer's save chain first, so the ask waits for it.
    void flushHandSaves();
    onAskRef.current?.(text, items.map(described));
    setPointedItems(live, []);
  };

  // ── hand layout: messages from the frame ──

  /**
   * G3: a finished move or resize. Every id must name exactly one element of the frame copy and
   * every item's styles must validate, or nothing is saved and the frame is told the stored style
   * of each element it names. Accepted, it is saved now, and its items become the armed set.
   */
  const layoutChanged = (live: LiveRecord, items: LayoutChangeItem[]) => {
    onActivityRef.current?.();
    const known = items.map((item) => ({ item, d: describeUniquePoint(live.frameHtml, item.pointId) }));
    const changes = known.flatMap(({ item, d }): HandChange[] => {
      const styles = d ? validateHandStyles(item.styles) : null;
      if (!d || !styles) return [];
      // G5: the frame shows its own change, but a target inside a text unit must also carry the
      // stored style text exactly (a list text edit compares it), so that one is pushed.
      const insideUnit = (unitPlace(live.frameHtml, item.pointId)?.inside ?? null) !== null;
      return [{ target: targetOf(d), styles, ...(insideUnit ? { pointId: item.pointId } : {}) }];
    });
    if (changes.length !== items.length || !applyHand(live.slideId, changes, 'now')) {
      pushHand(
        live,
        known.flatMap(({ item, d }) => (d ? [{ pointId: item.pointId, target: targetOf(d) }] : [])),
      );
      return;
    }
    // Addendum (Task 5): the press's own plain edit-point may have shrunk the set to one.
    const selection: PointItem[] = [];
    for (const { item, d } of known) {
      if (d && !selection.some((i) => i.id === item.pointId)) selection.push({ ...d, id: item.pointId, rect: item.rect });
    }
    setPointedItems(live, selection, true);
    focusStage(live);
  };

  /**
   * G10: a selection rectangle. Its ids the frame copy holds once, repeats dropped, become the set
   * (or join it, additive). Over MAX_POINTED the set stays as it is and the hint shows. New items
   * have no rect until the frame measures them.
   */
  const marqueed = (live: LiveRecord, ids: string[], additive: boolean) => {
    onActivityRef.current?.();
    const current = pointedRef.current.get(live.slideId) ?? [];
    const kept = additive ? current : [];
    const added: PointItem[] = [];
    for (const id of ids) {
      if (kept.length + added.length > MAX_POINTED) break; // over the cap already: stop describing
      if (kept.some((i) => i.id === id) || added.some((i) => i.id === id)) continue;
      const d = describeUniquePoint(live.frameHtml, id);
      if (d) added.push({ ...d, id, rect: UNMEASURED });
    }
    const next = [...kept, ...added];
    if (next.length > MAX_POINTED) showHint();
    else {
      if (next.length > 0 || current.length > 0) setPointedItems(live, next, next.length > 0);
      if (added.length > 0) {
        measure(added.map((i) => i.id), (answer) => takeRects(live.slideId, answer));
      }
    }
    focusStage(live);
  };

  const showHint = () => {
    if (hintTimerRef.current) clearTimeout(hintTimerRef.current);
    setHintShown(true);
    hintTimerRef.current = setTimeout(() => {
      hintTimerRef.current = null;
      setHintShown(false);
    }, HINT_MS);
  };

  /**
   * G12: asks the frame on screen to measure elements, and hands its answer to `onAnswer`. One
   * request is outstanding at a time: a newer one supersedes it, and the older answer is ignored.
   */
  const measure = (ids: string[], onAnswer: MeasureRequest['onAnswer']) => {
    const win = frameRef.current?.contentWindow;
    if (!win) return;
    const seq = ++measureSeqRef.current;
    measureRef.current = { seq, source: win, onAnswer };
    win.postMessage({ type: 'tellr:edit-measure', seq, ids } satisfies ParentToBridge, '*');
  };

  /** G12: the answer to the outstanding request, from the window it was posted to, counts once. */
  const measured = (source: Window, seq: number, items: Measured[], root: RootMeasured) => {
    const req = measureRef.current;
    if (!req || req.seq !== seq || req.source !== source) return;
    measureRef.current = null;
    onActivityRef.current?.();
    req.onAnswer(items, root);
  };

  /** G10: each measured rect replaces the rect of the set item it names; other ids are ignored. */
  const takeRects = (slideId: string, answer: Measured[]) => {
    const items = pointedRef.current.get(slideId);
    if (!items) return;
    const rects = new Map(answer.map((m) => [m.pointId, m.rect]));
    pointedRef.current.set(
      slideId,
      items.map((i) => ({ ...i, rect: rects.get(i.id) ?? i.rect })),
    );
    bumpPointed((n) => n + 1);
  };

  // ── hand layout: nudging ──

  /**
   * G9: an arrow nudges the live slide's armed set 1 slide px (10 with Shift), when no box and no
   * Ask Tellr input is open; ⌘/Ctrl/Alt change nothing. True when the key was the stage's, even if
   * nothing could move (the slide clamp, a stored translate it cannot read); false when the arrow
   * keeps today's meaning. Only the outermost items move; every item's rect follows.
   */
  const nudge = (key: string, shift: boolean): boolean => {
    const dir = NUDGES[key];
    const live = layoutMode ? livePointing() : null;
    if (!dir || !live || !armedRef.current.get(live.slideId)) return false;
    const items = pointedRef.current.get(live.slideId);
    if (!items || items.length === 0) return false;
    if (isBoxOpen(sessionRef.current, live) || askOpenFor === live.slideId) return false;

    const moved = outermost(items);
    const translates: Array<[number, number]> = [];
    for (const item of moved) {
      const t = parseTranslate(readHandStyles(live.annotatedHtml, targetOf(item)).translate);
      if (t === null) return true; // refused rather than jump: nothing moves, nothing saves
      translates.push(t);
    }
    const size = shift ? 10 : 1;
    const slideBox = { width: SLIDE_WIDTH, height: SLIDE_HEIGHT };
    const [dx, dy] = nudgeStep(items.map((i) => i.rect), translates, dir[0] * size, dir[1] * size, slideBox);
    if (dx === 0 && dy === 0) return true;

    const changes = moved.map((item, k): HandChange => ({
      target: targetOf(item),
      styles: { translate: `${translates[k][0] + dx}px ${translates[k][1] + dy}px` },
      pointId: item.id,
    }));
    if (applyHand(live.slideId, changes, 'coalesce')) {
      // The next clamp, and the Ask Tellr control, follow the move.
      pointedRef.current.set(
        live.slideId,
        items.map((i) => ({ ...i, rect: { ...i.rect, x: i.rect.x + dx, y: i.rect.y + dy } })),
      );
      bumpPointed((n) => n + 1);
    }
    return true;
  };

  // ── hand layout: add, duplicate, delete and stacking (U8–U12) ──

  /** U8: the live record when layout mode is on and it is pointing, else null. */
  const layoutLive = () => (layoutMode ? livePointing() : null);

  /** U8: the live record and its set, when the set is not empty and no box is open on it. */
  const selectionLive = (): { live: LiveRecord; items: PointItem[] } | null => {
    const live = layoutLive();
    const items = live ? pointedRef.current.get(live.slideId) : undefined;
    if (!live || !items || items.length === 0 || isBoxOpen(sessionRef.current, live)) return null;
    return { live, items };
  };

  /** U9: a pending nudge is sent first, then the frame measures `ids`; the op runs on its answer. */
  const startOp = (live: LiveRecord, op: StructuralOp, ids: string[]) => {
    void flushHandSaves();
    measure(ids, (items, root) => handOpsRef.current?.finishOp(live, op, items, root));
  };

  const add = (what: 'text' | 'box') => {
    const live = layoutLive();
    // U10: on a slide with no .slide the new element would be a child of <body>, never selectable.
    if (!live || slideRootRef(live.annotatedHtml).tag === 'body') return;
    // U8: an open box commits and ends first; the bridge answers the measure after that.
    postToBox({ type: 'tellr:edit-exit' });
    startOp(live, { kind: 'add', what }, []);
  };

  const duplicateSelection = () => {
    const sel = selectionLive();
    if (sel) startOp(sel.live, { kind: 'duplicate', items: sel.items }, sel.items.map((i) => i.id));
  };

  const deleteSelection = () => {
    const sel = selectionLive();
    if (sel) startOp(sel.live, { kind: 'delete', items: sel.items }, sel.items.map((i) => i.id));
  };

  /**
   * U9: an op's measured answer. It runs only while its record is still the live one with no box
   * open on it (the answer counts only in layout mode), on the stored slide, never the frame's copy.
   * Done, the set empties, the slide is rebuilt and saved (an undo step), and the rebuilt frame's
   * first edit-ready selects the result (U11). A refused delete tells the user and changes nothing.
   */
  const finishOp = (rec: LiveRecord, op: StructuralOp, measuredItems: Measured[], root: RootMeasured) => {
    if (rec !== recordRef.current || !layoutMode || isBoxOpen(sessionRef.current, rec)) return;
    void flushHandSaves();
    const outcome = runStructuralOp(rec, op, measuredItems, root);
    if (outcome === 'refused-chart-delete') onNoticeRef.current?.(CHART_DELETE_REFUSED);
    if (outcome === null || outcome === 'refused-chart-delete') return;
    if ((pointedRef.current.get(rec.slideId)?.length ?? 0) > 0) setPointedItems(rec, []);
    const replaced = frameRef.current?.contentWindow ?? null;
    rebuildSlide(rec, stripEditAnnotations(outcome.html));
    resultRef.current = {
      record: rec,
      replaced,
      items: outcome.select,
      open: op.kind === 'add' && op.what === 'text',
    };
    void sendHandSave(rec);
  };

  /**
   * U11: the first edit-ready from an op's rebuilt frame, in layout mode, selects the op's result,
   * armed, in one edit-pointed. Add text box then opens the new element's box, its text selected.
   */
  const selectResult = (live: LiveRecord, source: Window) => {
    const pending = resultRef.current;
    if (!pending || !layoutMode || pending.record !== live || source === pending.replaced) return;
    resultRef.current = null;
    const items = pending.items.flatMap(({ target, rect }): PointItem[] => {
      const id = pointIdAt(live.frameHtml, target.path, target.tag);
      const d = id === null ? null : describePoint(live.frameHtml, id);
      return id !== null && d ? [{ ...d, id, rect }] : [];
    });
    if (items.length === 0) return;
    setPointedItems(live, items, true);
    if (pending.open) {
      frameRef.current?.focus({ preventScroll: true });
      source.postMessage({ type: 'tellr:edit-open', pointId: items[0].id } satisfies ParentToBridge, '*');
    }
  };

  /**
   * U12: Bring to front or Send to back. The frame measures the outermost items for their computed
   * position; on its answer (the op checks, every item measured) each takes stackingStyles' z-index,
   * Send to back also isolates the slide root, and it all saves now as one change (an undo step). No
   * rebuild: the set and its arming stay.
   */
  const stackSelection = (to: 'front' | 'back') => {
    const sel = selectionLive();
    if (!sel) return;
    const moved = outermost(sel.items);
    measure(
      moved.map((i) => i.id),
      (items) => handOpsRef.current?.finishStack(sel.live, moved, to, items),
    );
  };

  const finishStack = (rec: LiveRecord, moved: PointItem[], to: 'front' | 'back', measuredItems: Measured[]) => {
    if (rec !== recordRef.current || !layoutMode || isBoxOpen(sessionRef.current, rec)) return;
    const byId = new Map(measuredItems.map((m) => [m.pointId, m]));
    const positions = moved.flatMap((item) => byId.get(item.id)?.position ?? []);
    if (positions.length < moved.length) return;
    const entries = stackingStyles(rec.annotatedHtml, moved.map(targetOf), to, positions);
    const changes = entries.map(
      (entry, k): HandChange => (k < moved.length ? { ...entry, pointId: moved[k].id } : { ...entry, root: true }),
    );
    applyHand(rec.slideId, changes, 'now');
  };

  // ── hand layout: the selection bar's fill and border ──

  /** B5: the live record and its set while the selection bar shows (no box, no Ask input open). */
  const barLive = () => {
    const sel = selectionLive();
    return sel && askOpenFor !== sel.live.slideId ? sel : null;
  };

  /** B7: every item of the set takes `value` as its fill; the burst saves once, 600 ms after the last pick. */
  const fillSelection = (value: string) => {
    const sel = barLive();
    if (!sel) return;
    const changes = sel.items.map(
      (item): HandChange => ({ target: targetOf(item), styles: { 'background-color': value }, pointId: item.id }),
    );
    if (applyHand(sel.live.slideId, changes, 'coalesce')) bumpPointed((n) => n + 1);
  };

  /**
   * B8: `none` removes the border of every item. A colour first measures the set, so an item with
   * no visible border also gets 1 px solid (a colour on a border of width 0 or style none shows nothing).
   */
  const borderSelection = (value: string) => {
    const sel = barLive();
    if (!sel) return;
    if (value === 'none') {
      const changes = sel.items.map(
        (item): HandChange => ({ target: targetOf(item), styles: { 'border-style': 'none' }, pointId: item.id }),
      );
      if (applyHand(sel.live.slideId, changes, 'coalesce')) bumpPointed((n) => n + 1);
      return;
    }
    measure(
      sel.items.map((i) => i.id),
      (items) => handOpsRef.current?.finishBorder(sel.live, value, items),
    );
  };

  const finishBorder = (rec: LiveRecord, hex: string, measuredItems: Measured[]) => {
    const sel = barLive();
    if (!sel || sel.live !== rec) return;
    const byId = new Map(measuredItems.map((m) => [m.pointId, m]));
    if (sel.items.some((item) => !byId.has(item.id))) return;
    const changes = sel.items.map((item): HandChange => {
      const border = byId.get(item.id)!.border;
      const invisible = border.style === 'none' || border.width === 0;
      return {
        target: targetOf(item),
        styles: invisible
          ? { 'border-color': hex, 'border-width': '1px', 'border-style': 'solid' }
          : { 'border-color': hex },
        pointId: item.id,
      };
    });
    if (applyHand(rec.slideId, changes, 'coalesce')) bumpPointed((n) => n + 1);
  };

  handOpsRef.current = {
    add,
    duplicateSelection,
    deleteSelection,
    stackSelection,
    finishOp,
    finishStack,
    finishBorder,
  };

  // ── bridge messages ──

  const openBox = (source: Window, unitId: string, kind: UnitKind) => {
    const live = recordRef.current;
    if (!live) return;
    const s: EditSession = {
      source,
      slideId: live.slideId,
      unitId,
      kind,
      baseAnnotatedHtml: live.annotatedHtml,
      record: live,
      cancelled: false,
      detached: false,
    };
    sessionRef.current = s;
    // G8: a box opening disarms its slide (the click that opened it pointed at text); G20: its
    // set, still pointed for Ask Tellr, loses its handles.
    setArmed(live, false);
    setSession(s);
    setSelection(null);
    setHoldReady(false);
    onEditingChangeRef.current?.(true);
  };

  const commitBox = (s: EditSession, editedHtml: string) => {
    // The bridge posts the box's raw innerHTML; mergeUnitEdit sanitises it (spec §7).
    const merged = mergeUnitEdit(s.baseAnnotatedHtml, s.unitId, editedHtml);
    if (!merged || !merged.changed) return;
    // The merge found the unit, so it has a key; read it, and what the box held, before the merge.
    const unit = unitAt(s.baseAnnotatedHtml, s.unitId);
    s.baseAnnotatedHtml = merged.html;
    // S13.3: the record takes the commit while it is still its slide's cached record, on screen
    // or not, so a late commit from a replaced frame shows when the slide comes back.
    const cachedRecord = recordsRef.current.get(s.slideId) === s.record;
    if (cachedRecord) s.record.annotatedHtml = merged.html;
    // Y3: the frame on screen keeps its point ids and is not reloaded, so its copy takes the
    // box's raw html exactly as the bridge sent it. A late commit from a replaced frame is not
    // this frame's.
    if (s.record.pointed && !s.detached && s.record === recordRef.current) {
      s.record.frameHtml = withUnitContent(s.record.frameHtml, s.unitId, editedHtml);
      refreshPointed(s.record);
    }
    // S11: set before the save goes, and the save carries the record's whole map, since the
    // session's base came from that record. F6: `before` keeps every content the box held on
    // this record, since the server holds one of them until this edit is saved.
    if (unit !== null) {
      const before = s.record.unitEdits.get(unit.key)?.before ?? [];
      s.record.unitEdits.set(unit.key, {
        raw: editedHtml,
        before: before.includes(unit.content) ? before : [...before, unit.content],
      });
    }
    // U18: in layout mode a committed text edit is an undo step too.
    submit(
      {
        slideId: s.slideId,
        html: stripEditAnnotations(merged.html),
        record: cachedRecord ? s.record : null,
        unitEdits: new Map(s.record.unitEdits),
      },
      layoutMode,
    );
  };

  const endBox = (s: EditSession) => {
    closeSession();
    // C4: only Escape hands focus back to the stage, and only if it is still in the frame.
    // After a click into another box or out of the slide, focus is already where the user put it.
    const frameEl = frameRef.current;
    if (s.cancelled && frameEl !== null && document.activeElement === frameEl) {
      stageRef.current?.focus();
    }
  };

  /** The same key map as SlideViewer's window handler. */
  const pageByKey = (key: string) => {
    switch (key) {
      case 'ArrowRight': case 'ArrowDown': case 'PageDown': next(); break;
      case 'ArrowLeft': case 'ArrowUp': case 'PageUp': prev(); break;
      case 'Home': first(); break;
      case 'End': last(); break;
      default: break;
    }
  };

  // Reassigned every render so the listener below always sees the current props.
  const onMessageRef = useRef<(e: MessageEvent) => void>(() => {});
  onMessageRef.current = (e: MessageEvent) => {
    const msg = parseBridgeMessage(e.data);
    if (!msg) return;

    if (
      msg.type === 'tellr:edit-commit' ||
      msg.type === 'tellr:edit-cancel' ||
      msg.type === 'tellr:edit-end'
    ) {
      // Only for the open session, from the window it was opened in, even if paging has since
      // replaced that frame and even while editing is being switched off (C5).
      const s = sessionRef.current;
      if (!s || e.source !== s.source || msg.id !== s.unitId) return;
      onActivityRef.current?.();
      if (msg.type === 'tellr:edit-commit') commitBox(s, msg.html);
      else if (msg.type === 'tellr:edit-cancel') s.cancelled = true;
      else endBox(s);
      return;
    }

    // The rest open or steer a box, so they need an editable stage and come only from the
    // frame on screen. The slide's own scripts share that frame; they can at worst do what the
    // user could (spec §7).
    const frameWin = frameRef.current?.contentWindow ?? null;
    if (!canEdit || frameWin === null || e.source !== frameWin) return;
    // U16: a frame a rebuild replaced counts for nothing, even before its successor is rendered.
    if (frameWin === retiredFrameRef.current) return;
    switch (msg.type) {
      case 'tellr:edit-start':
        onActivityRef.current?.();
        openBox(frameWin, msg.id, msg.kind);
        break;
      case 'tellr:edit-selection': {
        const s = sessionRef.current;
        if (!isBoxOpen(s, recordRef.current) || msg.id !== s.unitId) return;
        onActivityRef.current?.();
        setSelection(msg.rect ? { rect: msg.rect, marks: msg.marks, style: msg.style } : null);
        break;
      }
      case 'tellr:edit-held': {
        // Only the answer to the hold in force: a late answer to a menu already closed must not
        // enable the next menu's fields before its own hold lands.
        const s = sessionRef.current;
        if (isBoxOpen(s, recordRef.current) && msg.id === s.unitId && msg.seq === holdSeqRef.current) {
          setHoldReady(true);
        }
        break;
      }
      case 'tellr:edit-dismiss': {
        // Escape in the frame while a menu holds the box: close the menu, keep the box.
        const s = sessionRef.current;
        if (isBoxOpen(s, recordRef.current) && msg.id === s.unitId) setDismissKey((k) => k + 1);
        break;
      }
      // While a box is open, keys and wheel never page (spec §6.3.5, S3).
      case 'tellr:edit-key':
        onActivityRef.current?.();
        if (!isBoxOpen(sessionRef.current, recordRef.current)) {
          // Y8: Escape with no box open (a box's own Escape cancelled it first).
          if (msg.key === 'Escape') clearPointed();
          // U8: then undo and redo, delete and duplicate; G9: an arrow that nudges an armed set
          // does not page.
          else if (!handKey(msg) && !nudge(msg.key, msg.shiftKey)) pageByKey(msg.key);
        }
        break;
      case 'tellr:edit-wheel':
        onActivityRef.current?.();
        if (!isBoxOpen(sessionRef.current, recordRef.current)) pageByWheel(msg.deltaY);
        break;
      case 'tellr:edit-point':
        pointAt(msg.pointId, msg.rect, msg.additive);
        break;
      case 'tellr:edit-ready': {
        // G1: a (re)loaded frame learns layout mode first, so the remap's outline meets it on.
        if (layoutMode) {
          layoutReadyRef.current = frameWin;
          frameWin.postMessage({ type: 'tellr:edit-layout', enabled: true, scale } satisfies ParentToBridge, '*');
        }
        // Y5: a (re)built frame has new point ids. No activity: the user did nothing.
        const live = livePointing();
        if (live) {
          remapPointed(live);
          // U11: a structural op's rebuilt frame then selects its result.
          selectResult(live, frameWin);
          // B13: after an undo or redo the set sits where the restored slide puts it.
          if (remeasureRef.current === live && layoutMode) {
            remeasureRef.current = null;
            const ids = (pointedRef.current.get(live.slideId) ?? []).map((i) => i.id);
            if (ids.length > 0) measure(ids, (items) => takeRects(live.slideId, items));
          }
        }
        break;
      }
      // G2: layout messages count only in layout mode (and, as above, from the frame on screen).
      case 'tellr:edit-layout-change':
      case 'tellr:edit-marquee':
      case 'tellr:edit-measured': {
        const live = layoutMode ? livePointing() : null;
        if (!live) return;
        if (msg.type === 'tellr:edit-layout-change') layoutChanged(live, msg.items);
        else if (msg.type === 'tellr:edit-marquee') marqueed(live, msg.ids, msg.additive);
        else measured(frameWin, msg.seq, msg.items, msg.root);
        break;
      }
      default:
        break;
    }
  };

  // A layout effect, so the listener is in place before the frame's document can load and post.
  useLayoutEffect(() => {
    const onMessage = (e: MessageEvent) => onMessageRef.current(e);
    window.addEventListener('message', onMessage);
    return () => window.removeEventListener('message', onMessage);
  }, []);

  // ── format bar ──

  const barOpen = canEdit && isBoxOpen(session, record) && selection !== null;

  // Measured after render: the bar's own size decides where it fits.
  useLayoutEffect(() => {
    if (!barOpen || !selection) return;
    const stageEl = stageRef.current;
    const frameEl = frameRef.current;
    const barEl = stageEl?.querySelector<HTMLElement>('[data-testid="format-bar"]');
    if (!stageEl || !frameEl || !barEl) return;
    const pos = placeBar(
      selection.rect,
      scale,
      stageEl.getBoundingClientRect(),
      frameEl.getBoundingClientRect(),
      barEl.getBoundingClientRect(),
    );
    setBarPos((p) => (p && p.top === pos.top && p.left === pos.left ? p : pos));
  }, [barOpen, selection, scale]);

  /** Posts to the frame the open box lives in (if one is open). */
  const postToBox = (msg: ParentToBridge) => {
    const s = sessionRef.current;
    if (!isBoxOpen(s, recordRef.current)) return;
    // '*': the sandboxed frame has an opaque origin, so no named target origin would match.
    s.source.postMessage(msg, '*');
  };
  const sendFormat = (command: FormatCommand) => postToBox({ type: 'tellr:edit-format', command });
  const sendStyle = (property: TextStyleProperty, value: string | null) =>
    postToBox({ type: 'tellr:edit-style', property, value });
  const hold = () => {
    if (!isBoxOpen(sessionRef.current, recordRef.current)) return;
    holdSeqRef.current += 1;
    setHoldReady(false);
    onHoldChangeRef.current?.(true);
    postToBox({ type: 'tellr:edit-hold', seq: holdSeqRef.current });
  };
  const endHold = () => {
    holdSeqRef.current += 1; // any answer still in flight is now stale
    setHoldReady(false);
    onHoldChangeRef.current?.(false);
  };
  const release = () => {
    endHold();
    postToBox({ type: 'tellr:edit-resume' });
  };
  const exitHeld = () => {
    endHold();
    postToBox({ type: 'tellr:edit-exit' });
  };

  // ── Ask Tellr control ──

  const askItems = canEdit && pointing && record ? pointedRef.current.get(record.slideId) : undefined;
  const askShown = askItems !== undefined && askItems.length > 0;
  const askOpen = askShown && askOpenFor === record?.slideId;
  const askRect = askItems?.at(-1)?.rect;

  // Measured after render: the control's own size decides where it fits.
  useLayoutEffect(() => {
    if (!askRect) return;
    const stageEl = stageRef.current;
    const frameEl = frameRef.current;
    const askEl = stageEl?.querySelector<HTMLElement>('[data-testid="ask-tellr"]');
    if (!stageEl || !frameEl || !askEl) return;
    const pos = placeAsk(
      askRect,
      scale,
      stageEl.getBoundingClientRect(),
      frameEl.getBoundingClientRect(),
      askEl.getBoundingClientRect(),
    );
    setAskPos((p) => (p && p.top === pos.top && p.left === pos.left ? p : pos));
  }, [askRect, askOpen, scale]);

  // ── selection bar (B5, B6a) ──

  // B5: layout mode, the live pointing record, a non-empty set, no box and no Ask input open.
  const barItems = layoutMode && record?.pointed && !isBoxOpen(session, record) && !askOpen ? askItems : undefined;
  const barShown = barItems !== undefined && barItems.length > 0;
  // A different set (or slide) is a new bar, so an open picker closes; a nudge or a pick is not.
  const barKey = barShown ? `${record?.slideId}:${barItems.map((i) => i.id).join(' ')}` : '';

  // B6a, B6, measured after render: the Ask control's rect (its own placement ran first), the
  // element it is placed against (the set's last item, in viewport px as placeAsk puts it) and the
  // bar's size decide where it goes. The closed Ask control has a fixed size, so its position, the
  // set (replaced, never mutated, whenever its ids or rects change: Y4, so the anchor too) and the
  // scale are everything that can move it.
  useLayoutEffect(() => {
    const last = barItems?.at(-1)?.rect;
    if (!barShown || !last) return;
    const stageEl = stageRef.current;
    const frameEl = frameRef.current;
    const askEl = stageEl?.querySelector<HTMLElement>('[data-testid="ask-tellr"]');
    const barEl = stageEl?.querySelector<HTMLElement>(SELECTION_BAR_SELECTOR);
    if (!stageEl || !frameEl || !askEl || !barEl) return;
    const frame = frameEl.getBoundingClientRect();
    const anchor = {
      left: frame.left + last.x * scale,
      top: frame.top + last.y * scale,
      width: last.width * scale,
      height: last.height * scale,
    };
    const pos = placeSelectionBar(
      askEl.getBoundingClientRect(),
      stageEl.getBoundingClientRect(),
      barEl.getBoundingClientRect(),
      anchor,
    );
    setSelectionBarPos((p) => (p && p.top === pos.top && p.left === pos.left ? p : pos));
  }, [barShown, barItems, askPos?.top, askPos?.left, scale]);

  // B9, B10: what the bar shows, read from the stored slide. Each read parses it, so they run only
  // when the stored slide or the set changes (a set is replaced, never mutated: Y4).
  const barHtml = barShown && record ? record.annotatedHtml : null;
  const { barFill, barBorder, barCanDuplicate } = useMemo(() => {
    if (barHtml === null || !barItems) return { barFill: null, barBorder: null, barCanDuplicate: true };
    const targets = barItems.map(targetOf);
    return {
      barFill: sharedHandColor(barHtml, targets, 'background-color'),
      barBorder: sharedHandColor(barHtml, targets, 'border-color'),
      barCanDuplicate: !holdsChart(barHtml, targets),
    };
  }, [barHtml, barItems]);

  // The deck's colours as picker swatches: its CSS plus the slide on stage.
  const swatches = useMemo(() => deckSwatches(css, slide?.html ?? ''), [css, slide?.html]);
  const textStyle = selection?.style
    ? { color: normaliseColor(selection.style.color), fontSize: selection.style.fontSize || null }
    : undefined;

  if (!slide) {
    return (
      <div
        data-testid="slide-stage-empty"
        className="flex flex-1 items-center justify-center"
      >
        {/* Matches the SlideViewer empty state, which preserves the wording the
            pre-viewer SlidePanel used. */}
        <div className="text-center text-muted-foreground">
          <p className="text-lg font-medium">No slides yet</p>
          <p className="mt-2 text-sm">Send a message to generate slides</p>
        </div>
      </div>
    );
  }

  return (
    <div
      ref={stageRef}
      data-testid="slide-stage"
      // A focus target: Escape out of a box, or losing editability, hands focus back here so
      // the viewer's window key handler pages again at once.
      tabIndex={-1}
      className="relative flex flex-1 items-center justify-center overflow-hidden bg-muted/30 p-4 outline-none"
      onWheel={handleWheel}
      onKeyDown={(e) => {
        // G11: a key typed in a field inside the stage (Ask Tellr's input, a format menu's) is its own.
        if (isTypingTarget(e.target instanceof Element ? e.target : null)) return;
        if (e.key === 'Escape') {
          // Y8: Escape with focus on the stage itself (after a box or the input closed) clears the set.
          if (e.target === e.currentTarget) clearPointed();
          // Spec §6.6: so does Escape on a selection bar button (an open picker takes Escape first).
          // Focus goes to the stage root before the bar unmounts. Other controls keep Y8's rule.
          else if (e.target instanceof Element && e.target.closest(SELECTION_BAR_SELECTOR) !== null) {
            stageRef.current?.focus({ preventScroll: true });
            clearPointed();
          }
        } else if (handKey(e) || nudge(e.key, e.shiftKey)) {
          // G11: the viewer's window listener skips a prevented key, so a nudge (or undo, delete,
          // duplicate) does not page too.
          e.preventDefault();
        }
      }}
    >
      <Button
        variant="outline"
        size="icon"
        aria-label="Previous slide"
        data-testid="stage-prev"
        onClick={prev}
        disabled={currentIndex === 0}
        className="absolute left-2 z-10"
      >
        <ChevronLeft className="size-4" />
      </Button>

      {/* Measured fit box: fills the stage so the ResizeObserver above can compute
          the scale, and clips anything the slide paints outside its canvas. */}
      <div ref={fitRef} className="relative flex size-full items-center justify-center overflow-hidden">
        <div
          // The scaled slide's painted size. Giving the wrapper the post-scale
          // dimensions keeps the flex centring honest — a transform alone does not
          // affect layout, so without this the box would still claim 1280x720.
          className="relative bg-white shadow-lg"
          style={{ width: SLIDE_WIDTH * scale, height: SLIDE_HEIGHT * scale }}
        >
          {/* Read-only: pointer-events none, so wheel and click land on the stage
              container, not inside the sandboxed iframe. Without this the iframe
              covers the stage and wheel events over the slide are dispatched in the
              iframe's own browsing context — never reaching the onWheel handler
              above, so scroll-to-page (spec §4.1) only worked in a margin no user
              aims at. ThumbnailRibbon does the same for its preview iframes.
              Editable: pointer-events auto, so a click can open a box. The edit
              bridge inside the frame then forwards wheel and non-typing keys
              (tellr:edit-wheel / tellr:edit-key), which page through the same
              logic as the stage's own wheel and the viewer's key map. */}
          <iframe
            ref={frameRef}
            // The slide id plus the rejected-save counter (C6).
            key={`${slide.slide_id}:${rebuilds}`}
            title={`Slide ${currentIndex + 1}`}
            data-testid="slide-stage-frame"
            /* Keyboard focus must not enter the iframe by Tab either. A Tab into the
               read-only frame silently kills keyboard paging (events fire in the
               iframe context and it has no bridge). PresentationMode does the same. */
            tabIndex={-1}
            sandbox="allow-scripts"
            srcDoc={srcDoc}
            className="absolute left-0 top-0 border-0"
            style={{
              // Intrinsic canvas size + transform is what actually scales the
              // CONTENT. Sizing the element instead only crops it.
              width: SLIDE_WIDTH,
              height: SLIDE_HEIGHT,
              transform: `scale(${scale})`,
              transformOrigin: 'top left',
              // S10: clicks do nothing the moment editing is switched off, C5's
              // grace window included.
              pointerEvents: canEdit ? 'auto' : 'none',
            }}
          />
        </div>
      </div>

      {barOpen && session && selection && (
        <FormatBar
          top={barPos?.top ?? 0}
          left={barPos?.left ?? 0}
          marks={selection.marks}
          showAddBullet={session.kind === 'list'}
          onCommand={sendFormat}
          textStyle={textStyle}
          swatches={swatches}
          onStyle={sendStyle}
          onHold={hold}
          onRelease={release}
          onExit={exitHeld}
          holdReady={holdReady}
          dismissKey={dismissKey}
        />
      )}

      {askShown && askItems && (
        <AskTellr
          key={record?.slideId}
          top={askPos?.top ?? 0}
          left={askPos?.left ?? 0}
          open={askOpen}
          chip={chipLabel(currentIndex + 1, askItems)}
          chipTitle={chipTooltip(askItems)}
          placeholder={askPlaceholder(askItems)}
          onOpen={() => setAskOpenFor(record?.slideId ?? null)}
          onClose={() => setAskOpenFor(null)}
          onEscape={() => {
            setAskOpenFor(null);
            stageRef.current?.focus();
          }}
          onSend={sendAsk}
        />
      )}

      {barShown && (
        <SelectionBar
          key={barKey}
          top={selectionBarPos?.top ?? 0}
          left={selectionBarPos?.left ?? 0}
          swatches={swatches}
          fill={barFill}
          border={barBorder}
          canDuplicate={barCanDuplicate}
          onFill={fillSelection}
          onBorder={borderSelection}
          onDuplicate={duplicateSelection}
          onFront={() => stackSelection('front')}
          onBack={() => stackSelection('back')}
          onDelete={deleteSelection}
        />
      )}

      <Button
        variant="outline"
        size="icon"
        aria-label="Next slide"
        data-testid="stage-next"
        onClick={next}
        disabled={currentIndex >= slides.length - 1}
        className="absolute right-2 z-10"
      >
        <ChevronRight className="size-4" />
      </Button>

      <div role="status" className="absolute right-2 top-2 z-10 flex flex-col items-end gap-1">
        {chip.status && (
          <div
            data-testid="stage-edit-status"
            className="flex items-center gap-2 rounded bg-background/90 px-2 py-1 text-xs text-muted-foreground shadow-sm"
          >
            {chip.status === 'saving' && 'Saving…'}
            {chip.status === 'saved' && 'Saved'}
            {chip.status === 'failed' && (
              <>
                <span className="text-destructive">Not saved</span>
                <Button
                  variant="link"
                  size="sm"
                  data-testid="stage-edit-retry"
                  className="h-auto p-0 text-xs"
                  onClick={retrySave}
                >
                  Retry
                </Button>
              </>
            )}
          </div>
        )}
        {hintShown && (
          <div
            data-testid="stage-hint"
            className="rounded bg-background/90 px-2 py-1 text-xs text-muted-foreground shadow-sm"
          >
            Select at most 20 things at once.
          </div>
        )}
      </div>

      <div
        data-testid="stage-position"
        className="absolute bottom-2 rounded bg-background/80 px-2 py-1 text-xs text-muted-foreground"
      >
        {currentIndex + 1} / {slides.length}
      </div>
    </div>
  );
});

SlideStage.displayName = 'SlideStage';
