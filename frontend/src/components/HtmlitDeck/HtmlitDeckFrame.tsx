import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Layers, Link, Maximize2, Pencil, Square, StickyNote, SunMoon, Type } from 'lucide-react';
import { configApi } from '../../api/config';
import { api, ApiError, htmlitFileUrl, type HtmlitDeckInfo } from '../../services/api';
import { HTMLIT_FRAME_NAME, HTMLIT_FRAME_SANDBOX, setHtmlitLineSaver } from './presentBridge';
import { createWheelPager } from '../../services/wheelPaging';
import { HtmlitTopicRibbon } from './HtmlitTopicRibbon';
import { HtmlitLinesDrawer, readWhere, type HtmlitWhere } from './HtmlitLinesDrawer';
import { SelectionBar } from '../SlideViewer/SelectionBar';

/**
 * An html-it deck, shown whole in one frame, under a header bar that runs the deck's toolbar.
 *
 * html-it's own engine runs inside: builds step on Right, T flips the theme, and its own toolbar works. Tellr writes
 * none of that HTML. The page is served from `/api/sessions/{id}/htmlit/deck.html` with a CSP `sandbox`, and this
 * frame adds the same sandbox (no `allow-same-origin`), so the deck runs in an opaque origin and cannot reach Tellr.
 *
 * The deck's toolbar fades out after a few seconds, so the header carries its view controls: Theme, Notes, Fit. Each
 * sends the deck `{type: 'htmlit:host-cmd', cmd}` and the deck presses its own button (Tellr's host_toolbar.py kit
 * patch); the deck reports `htmlit:host-state` back, which sets the pressed states.
 * Builds is the fourth button, shown only when the deck says it has builds (`htmlit:host-builds`, builds_toggle.py), and
 * it starts off. The frame loads with `builds=off`, so every slide shows whole, and a reload (a new version) opens with
 * builds off again: the person's choice (`wantBuilds`) is not kept. Opening Present turns builds on once; while presenting
 * nothing is enforced, because the presenter has its own Builds toggle; closing Present puts back the person's own choice
 * (`wasPresent` is the last reported Present). A click on Builds while presenting acts on the presented deck but does not
 * change what closing restores. Viewers get the button too: it changes only their own view and saves nothing. With builds
 * on, the drawer shows and saves that build's own line (`<slide id>/<n>`). The deck's own Edit button is left out: Tellr does
 * not take the deck's edit requests. Tellr's own Edit button (editors only) comes after Builds and is described below. Fit puts the frame full screen from Tellr, because a click in Tellr does not let the frame go full
 * screen itself.
 *
 * Export and Present are Tellr's, not the bar's: one export and one Present (2026-12-09). Tellr's Export menu
 * (AppLayout) carries PowerPoint, PDF, HTML and Google Slides, and its PDF posts `{cmd: 'pdf'}` to this frame. Tellr's
 * page header carries Present (`onPresent`), and the deck's own Present, its P key, asks for it with `htmlit:present`
 * (present_via_host.py), so every presenter has Tellr's window as its opener.
 *
 * Under the frame, the Read aloud and Notes drawer shows the line the deck has on screen (`htmlit:host-where`) and lets
 * an editor save it straight into the story, with no model call (`api.saveHtmlitLine`). The deck then sets the line in
 * place (`{cmd: 'line'}`), so the frame is not reloaded for a version this frame's own save made, and an open
 * presenter stays linked. The same save serves the presenter's own editor, through the bridge's line saver.
 *
 * An editor can type on a slide (`textEditable`, text_edit.py) and move and resize its boxes (box_layout.py), but only with
 * Edit on. The Edit button (editors only, disabled while a chat turn runs) starts off at every load; with it off neither
 * kit patch acts on a click, key or wheel, so every click reaches html-it's own handlers. Once the deck has sent its
 * first state report, the frame sends one command, `{cmd: 'edit', value}`, which both patches hear, each time the value
 * changes (true only while `editWant` is set and builds are off), so a deck whose Edit is never pressed gets none. The button's pressed state follows the deck's report
 * (`tellrEdit`, edit_state.py), not the click. Edit and Builds turn each other off: Edit pressed with builds on sends builds
 * off first (the edit command follows when the deck reports it); Builds pressed with Edit on sends edit off first. Opening
 * Present, a chat turn starting, or builds turning on from anywhere turns Edit off; closing Present leaves it off. Edit
 * never touches the chat, and its state stays here. The deck posts each typed text as `htmlit:text-edit`, which this frame
 * saves with `api.saveHtmlitText` (no model call, no reload), showing Saving…, Saved, or Not saved with Retry in the bar. A
 * conflict, a lock or a refusal (a 400, with the server's reason) tells the person (`onNotice`) and puts the slide's text
 * back, with no Retry. While someone types (`htmlit:typing`), a new version from elsewhere waits, and the frame reloads
 * once typing and saving end. An edit the deck posts while the person may not edit (`textEditable` false, or `readOnly`) is
 * not saved and is put back. A move, resize or nudge burst that changed one element is posted as `htmlit:layout-edit`,
 * saved with `api.saveHtmlitLayout` in the same way and with the same status; a conflict, a lock or a refusal puts the
 * element back (`{cmd: 'layout', styles: before}`). One that changed 2 to 20 elements is posted as `htmlit:layout-edits`
 * and saved in one request with `api.saveHtmlitLayouts`, all or nothing; a refusal puts every item back. A click that
 * would select a 21st element posts `htmlit:select-limit`, and the bar shows "Select at most 20 things at once." for 3 s.
 *
 * Add text box and Add box (Task 16c) are icon-only buttons (their labels are the accessible names and the tooltips say
 * more), after the select hint and before the selection bar, shown while Edit is on and never for a viewer, disabled
 * while someone types. The bar row stays one line: the title, version and kit truncate first. A click posts `{cmd: 'hand', op: 'add-text' | 'add-box'}` and gives
 * the deck the focus, so an arrow nudges the new element. The Add and a typed commit inside an added element come back
 * as `htmlit:hand-edit` and are saved like a Duplicate.
 *
 * The selection bar (#406's `SelectionBar`, inline in this bar between the select hint and the toolbar group) shows
 * while Edit is on, the deck's last `htmlit:selection` of this frame version had a count above 0, and no one is typing;
 * never for a viewer. Its Fill, Border, Duplicate, Bring to front, Send to back and Delete each post `{cmd: 'hand', op,
 * value?}` to the deck (Fill a colour or `transparent`, Border a colour or `none`), and the last four give the deck the
 * focus back so it keeps the keys. Fill, border and stacking come back as `htmlit:layout-edit(s)`. A Duplicate or a
 * Delete comes back as one `htmlit:hand-edit` (its layout, added and deleted items), saved in one request with
 * `api.saveHtmlitHand`; a refusal puts every item back: the copies (`{cmd: 'added', entry: before}`), then the deletes
 * (`{cmd: 'deleted', entry: before}`), then the layouts.
 *
 * Every person-edit save here (text, box, line, look, builds level) waits for the one before it and then sends the latest version,
 * so two quick edits both save. A text, box or line save also reloads its topic's ribbon thumbnail.
 *
 * The Builds select (editors only, before the Look select) sets how many slides reveal one part at a time: Medium (the
 * default), On or Off. A change saves `deck.builds_level` with `api.saveHtmlitBuildsLevel` through the same queue, then
 * `onBlockChanged`; the topic on screen at the change gets one `goto` on the reloaded frame's first state report. It
 * sends no `builds` command, and waits while a chat turn runs (`lookDisabled`). A refusal shows in the status and
 * `onNotice`, and the select goes back.
 *
 * The Look select, last in the bar, gives the deck the colours, fonts and logo of a design system, or html-it's own look.
 * It offers the active design systems that are not html-it ones; a list that fails to load leaves only html-it's own
 * (and the deck's current look). A change saves with `api.saveHtmlitLook`, then asks the caller to read the whole block
 * again (`onBlockChanged`), so the look and the new version arrive together and the frame reloads. A refused save shows
 * in the bar's status and `onNotice`, and the select goes back. While a chat turn runs (`lookDisabled`) the select
 * waits. A viewer sees the look's name as plain text.
 */
type BuildsLevel = 'medium' | 'on' | 'off';

interface HtmlitDeckFrameProps {
  sessionId: string;
  info: HtmlitDeckInfo;
  /** Tellr's Present for this deck, which the deck's own Present (its P key, `htmlit:present`) calls. */
  onPresent?: () => void;
  /** A viewer, a save-point preview, or someone else holds the deck: the drawer shows lines but cannot edit them. */
  readOnly?: boolean;
  /** A line save made the story's version `version`; the caller updates `info.version`. */
  onVersion?: (version: number) => void;
  /** The person may type on the slides (an editor, not during a turn). Typing works only with builds off. */
  textEditable?: boolean;
  /** Tells the person something, such as a refused save. With none, the bar's status alone carries it. */
  onNotice?: (message: string, kind: 'error' | 'success') => void;
  /** A Look change was saved; the caller reads the whole block again. */
  onBlockChanged?: () => Promise<void> | void;
  /** A chat turn is running: the Look select waits until it ends. */
  lookDisabled?: boolean;
}

type HostCmd = 'theme' | 'notes';

/** One command to the deck. Later features reuse the fields they need: page, goto, text and styles. */
type HostCommand = {
  cmd: string;
  value?: boolean | 1 | -1 | string;
  id?: string;
  text?: string;
  styles?: Record<string, string> | null;
  op?: string;
  entry?: Record<string, unknown> | null;
  href?: string;
};

/** What the Link field says when an address is refused. */
const LINK_ERROR = 'Use an address that starts with https://, http:// or mailto:.';
const LINK_MAX = 2000;

/** A link address the deck takes (Task 16e): `""` puts back html-it's own; else https: or http: with a host, or mailto:,
 * with no whitespace or control character, at most 2000 characters. The deck and the server check it again. */
function linkAddressOk(value: string): boolean {
  if (value === '') return true;
  if (value.length > LINK_MAX || /[\s\u0000-\u001f\u007f-\u009f\u2028\u2029]/.test(value)) return false;
  return /^https?:\/\/[^\s/?#]+/.test(value) || /^mailto:\S+/.test(value);
}

interface DeckState {
  dark: boolean;
  notes: boolean;
  builds: boolean;
  present: boolean;
  hasBuilds: boolean;
  edit: boolean;
}

const START: DeckState = { dark: false, notes: false, builds: false, present: false, hasBuilds: false, edit: false };

/** One typed text the deck posted (`htmlit:text-edit`); `before` is the text when typing began, to put back. */
interface TextEdit {
  id: string;
  old: string;
  before: string;
  text: string;
}

const TEXT_MAX = 2000;

function readTextEdit(data: Record<string, unknown>): TextEdit | null {
  const { version, id, old, before, text } = data;
  if (version !== 1) return null;
  if (typeof id !== 'string' || typeof old !== 'string' || typeof before !== 'string' || typeof text !== 'string') {
    return null;
  }
  if (text.length > TEXT_MAX) return null;
  return { id, old, before, text };
}

/** One moved or resized box the deck posted (`htmlit:layout-edit`); `before` is its layout at the press, to put back. */
interface LayoutEdit {
  id: string;
  before: Record<string, string> | null;
  styles: Record<string, string> | null;
}

function readStyles(value: unknown): Record<string, string> | null | undefined {
  if (value === null) return null;
  if (!value || typeof value !== 'object' || Array.isArray(value)) return undefined;
  const entries = Object.entries(value as Record<string, unknown>);
  if (!entries.every(([, v]) => typeof v === 'string')) return undefined;
  return Object.fromEntries(entries) as Record<string, string>;
}

function readLayoutEdit(data: Record<string, unknown>): LayoutEdit | null {
  if (data.version !== 1 || typeof data.id !== 'string') return null;
  const before = readStyles(data.before);
  const styles = readStyles(data.styles);
  if (before === undefined || styles === undefined) return null;
  return { id: data.id, before, styles };
}

/** The most elements one hand layout gesture changes (the deck's selection cap). */
const LAYOUTS_MAX = 20;

/** A gesture that changed 2 to 20 elements (`htmlit:layout-edits`), or null for anything else. */
function readLayoutEdits(data: Record<string, unknown>): LayoutEdit[] | null {
  if (data.version !== 1 || !Array.isArray(data.items)) return null;
  const items = data.items as unknown[];
  if (items.length < 2 || items.length > LAYOUTS_MAX) return null;
  const edits: LayoutEdit[] = [];
  for (const item of items) {
    if (!item || typeof item !== 'object' || Array.isArray(item)) return null;
    const edit = readLayoutEdit({ ...(item as Record<string, unknown>), version: 1 });
    if (!edit) return null;
    edits.push(edit);
  }
  return edits;
}

/** One copy or one deleted element of a hand gesture; `before` is its entry before the gesture, to put back. */
interface HandItem {
  id: string;
  before: Record<string, unknown> | null;
  entry: Record<string, unknown> | null;
}

/** One Duplicate or Delete gesture the deck posted (`htmlit:hand-edit`). */
interface HandEdit {
  layout: LayoutEdit[];
  added: HandItem[];
  deleted: HandItem[];
}

function readEntry(value: unknown): Record<string, unknown> | null | undefined {
  if (value === null) return null;
  if (!value || typeof value !== 'object' || Array.isArray(value)) return undefined;
  return value as Record<string, unknown>;
}

function uniqueIds(items: { id: string }[]): boolean {
  return new Set(items.map((item) => item.id)).size === items.length;
}

function readHandItems(value: unknown): HandItem[] | null {
  if (!Array.isArray(value) || value.length > LAYOUTS_MAX) return null;
  const items: HandItem[] = [];
  for (const item of value as unknown[]) {
    if (!item || typeof item !== 'object' || Array.isArray(item)) return null;
    const { id, before, entry } = item as Record<string, unknown>;
    const b = readEntry(before);
    const e = readEntry(entry);
    if (typeof id !== 'string' || b === undefined || e === undefined) return null;
    items.push({ id, before: b, entry: e });
  }
  return uniqueIds(items) ? items : null;
}

/** A Duplicate or Delete gesture: three lists of 0 to 20 items with unique ids, at least one item; else null. */
function readHandEdit(data: Record<string, unknown>): HandEdit | null {
  if (data.version !== 1 || !Array.isArray(data.layout) || (data.layout as unknown[]).length > LAYOUTS_MAX) return null;
  const layout: LayoutEdit[] = [];
  for (const item of data.layout as unknown[]) {
    if (!item || typeof item !== 'object' || Array.isArray(item)) return null;
    const edit = readLayoutEdit({ ...(item as Record<string, unknown>), version: 1 });
    if (!edit) return null;
    layout.push(edit);
  }
  const added = readHandItems(data.added);
  const deleted = readHandItems(data.deleted);
  if (!added || !deleted || !uniqueIds(layout)) return null;
  if (layout.length + added.length + deleted.length === 0) return null;
  return { layout, added, deleted };
}

/** What the selection bar shows, from the deck's `htmlit:selection`. */
interface DeckSelection {
  count: number;
  fill: string | null;
  border: string | null;
  canDuplicate: boolean;
  swatches: string[];
}

const SWATCHES_MAX = 10;
const CANONICAL_HEX = /^#[0-9a-f]{6}([0-9a-f]{2})?$/;

/** A canonical lower-case hex (`#rrggbb`, or `#rrggbbaa` when not opaque), the only colour the bar takes. */
function canonicalHex(value: unknown): value is string {
  if (typeof value !== 'string') return false;
  const m = CANONICAL_HEX.exec(value);
  return !!m && m[1] !== 'ff';
}

function readSelection(data: Record<string, unknown>): DeckSelection | null {
  const { version, count, fill, border, canDuplicate, swatches } = data;
  if (version !== 1 || typeof count !== 'number' || !Number.isInteger(count) || count < 0) return null;
  if (typeof canDuplicate !== 'boolean' || !Array.isArray(swatches)) return null;
  return {
    count,
    fill: canonicalHex(fill) ? fill : null,
    border: canonicalHex(border) ? border : null,
    canDuplicate,
    swatches: (swatches as unknown[]).filter(canonicalHex).slice(0, SWATCHES_MAX),
  };
}

const SELECT_HINT = 'Select at most 20 things at once.';
const SELECT_HINT_MS = 3000;

/** A save that failed, kept so Retry can repeat it. */
type FailedSave =
  | { what: 'text'; edit: TextEdit }
  | { what: 'layout'; edit: LayoutEdit }
  | { what: 'layouts'; edits: LayoutEdit[] }
  | { what: 'hand'; hand: HandEdit };

type TextStatus =
  | { kind: 'saving' }
  | { kind: 'saved' }
  | { kind: 'failed'; save: FailedSave }
  | { kind: 'refused'; message: string };

const SAVED_FOR_MS = 1500;

const EDITING_OFF = 'Editing is off, so this change was not saved.';

/** A refusal the person cannot fix by trying again: a conflict, a lock, or a 400 with the server's reason. */
function refusal(err: unknown): err is ApiError {
  return err instanceof ApiError && (err.status === 409 || err.status === 423 || err.status === 400);
}

function readState(prev: DeckState, data: Record<string, unknown>): DeckState {
  return {
    dark: data.theme === 'dark' ? true : data.theme === 'warm' ? false : prev.dark,
    notes: typeof data.notes === 'boolean' ? data.notes : prev.notes,
    builds: typeof data.builds === 'boolean' ? data.builds : prev.builds,
    present: typeof data.present === 'boolean' ? data.present : prev.present,
    hasBuilds: prev.hasBuilds,
    edit: typeof data.tellrEdit === 'boolean' ? data.tellrEdit : prev.edit,
  };
}

const BAR_BUTTON =
  'inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-xs text-muted-foreground hover:bg-muted hover:text-foreground ' +
  'aria-pressed:bg-muted aria-pressed:text-foreground disabled:pointer-events-none disabled:opacity-50';

interface BarButtonProps {
  label: string;
  icon: React.ReactNode;
  pressed?: boolean;
  title: string;
  disabled?: boolean;
  onClick: () => void;
}

function BarButton({ label, icon, pressed, title, disabled, onClick }: BarButtonProps) {
  return (
    <button
      type="button"
      className={BAR_BUTTON}
      aria-pressed={pressed === undefined ? undefined : pressed}
      title={title}
      disabled={disabled}
      onClick={onClick}
    >
      {icon}
      <span>{label}</span>
    </button>
  );
}

const ICON = { className: 'h-3.5 w-3.5', 'aria-hidden': true } as const;

export const HtmlitDeckFrame = React.forwardRef<HTMLIFrameElement, HtmlitDeckFrameProps>(
  (
    { sessionId, info, onPresent, readOnly = false, onVersion, textEditable = false, onNotice, onBlockChanged, lookDisabled = false },
    ref,
  ) => {
    const frameRef = useRef<HTMLIFrameElement | null>(null);
    // A general deck has no Databricks copy: its empty look is the install's default design system.
    const defaultLookName = info.mode === 'general' ? 'Default look' : 'html-it (Databricks)';
    const setFrame = useCallback(
      (el: HTMLIFrameElement | null) => {
        frameRef.current = el;
        if (typeof ref === 'function') ref(el);
        else if (ref) ref.current = el;
      },
      [ref],
    );
    const [deck, setDeck] = useState<DeckState>(START);
    const [full, setFull] = useState(false);
    const [where, setWhere] = useState<HtmlitWhere | null>(null);
    const whereRef = useRef<HtmlitWhere | null>(null);
    whereRef.current = where;
    // After a builds-level save: the topic that was on screen and the frame version it was on. The next new frame gets
    // one `goto` for it on its first state report.
    const gotoAfterReload = useRef<{ id: string; fromVersion: number } | null>(null);
    const onPresentRef = useRef(onPresent);
    onPresentRef.current = onPresent;
    const onVersionRef = useRef(onVersion);
    onVersionRef.current = onVersion;
    const onNoticeRef = useRef(onNotice);
    onNoticeRef.current = onNotice;
    const onBlockChangedRef = useRef(onBlockChanged);
    onBlockChangedRef.current = onBlockChanged;

    // The version the frame shows. A version this frame's own line save made is already in the deck, so the frame
    // keeps its page; any other new version (a chat turn, a collaborator, a restore) reloads it.
    // While someone types on a slide, or a typed text is saving, a new version waits (held) and the frame reloads
    // once both end, so a reload never throws away what is being typed.
    const ownVersions = useRef(new Set<number>());
    const [frameVersion, setFrameVersion] = useState(info.version);
    const frameVersionRef = useRef(frameVersion);
    frameVersionRef.current = frameVersion;
    const latestVersion = useRef(info.version);
    const typing = useRef(false);
    const saving = useRef(0);
    const held = useRef(false);
    useEffect(() => {
      latestVersion.current = info.version;
      if (ownVersions.current.has(info.version)) return;
      if (typing.current || saving.current > 0) {
        held.current = true;
        return;
      }
      setFrameVersion(info.version);
    }, [info.version]);
    const releaseHeld = useCallback(() => {
      if (!held.current || typing.current || saving.current > 0) return;
      held.current = false;
      if (latestVersion.current !== frameVersionRef.current) setFrameVersion(latestVersion.current);
    }, []);

    // A new frame: its deck starts over, its own toolbar is hidden again, and where it is comes in again.
    const toolbarHidden = useRef(false);
    // wantBuilds is the person's own Builds choice outside Present; wasPresent is the last reported Present.
    const wantBuilds = useRef(false);
    const wasPresent = useRef(false);
    // Typing: the frame version whose first state report has come in, and the text-edit value last sent to it.
    const [stateSeenFor, setStateSeenFor] = useState<number | null>(null);
    const sentEdit = useRef(false);
    // The person's Edit choice (editWant, off at every load) and the last reported builds, for a false-to-true change.
    const [editWant, setEditWant] = useState(false);
    const buildsSeen = useRef(false);
    // The ribbon: the version each topic's thumbnail shows after this frame's own save into it (`<topic id>/...`).
    // A topic with none shows the frame's version.
    const [thumbVersions, setThumbVersions] = useState<Record<string, number>>({});
    // The selection bar: what the deck last said is selected (this frame version only), and whether someone types.
    const [selection, setSelection] = useState<DeckSelection | null>(null);
    const [typingNow, setTypingNow] = useState(false);
    // The link the deck points at (its `htmlit:link`, this frame version only), and the one address field.
    const [linkHref, setLinkHref] = useState<string | null>(null);
    const [linkField, setLinkField] = useState<{ value: string; error: boolean } | null>(null);
    const ownSaved = useCallback((id: string, version: number) => {
      const topic = id.split('/')[0];
      if (topic) setThumbVersions((prev) => ({ ...prev, [topic]: version }));
    }, []);
    useEffect(() => {
      setThumbVersions({});
      setDeck(START);
      setWhere(null);
      toolbarHidden.current = false;
      wantBuilds.current = false;
      wasPresent.current = false;
      setStateSeenFor(null);
      sentEdit.current = false;
      setEditWant(false);
      buildsSeen.current = false;
      typing.current = false;
      held.current = false;
      setSelection(null);
      setTypingNow(false);
      setLinkHref(null);
      setLinkField(null);
    }, [frameVersion]);

    // The frame's origin is opaque, so only '*' reaches it; the message carries nothing but the command.
    const send = useCallback((message: HostCommand) => {
      frameRef.current?.contentWindow?.postMessage({ type: 'htmlit:host-cmd', ...message }, '*');
    }, []);

    // The deck reports each wheel over it (htmlit:wheel). One pager per frame mount turns a gesture into one topic.
    const wheelPager = useRef<((deltaY: number) => void) | null>(null);
    if (!wheelPager.current) wheelPager.current = createWheelPager((value) => send({ cmd: 'page', value }));

    // One typed text into the story. Success keeps the frame (the deck already shows it); a conflict, a lock or a
    // refusal (400, with the server's reason) puts the slide's text back; any other failure offers Retry.
    const [textStatus, setTextStatus] = useState<TextStatus | null>(null);
    const savedTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
    const showTextStatus = useCallback((next: TextStatus | null) => {
      if (savedTimer.current) clearTimeout(savedTimer.current);
      savedTimer.current = null;
      setTextStatus(next);
      if (next?.kind === 'saved') {
        savedTimer.current = setTimeout(() => {
          savedTimer.current = null;
          setTextStatus(null);
        }, SAVED_FOR_MS);
      }
    }, []);
    useEffect(() => () => {
      if (savedTimer.current) clearTimeout(savedTimer.current);
    }, []);
    // Every person-edit save (typed text, a box, a line, the look) runs one at a time, in order: each starts once the
    // one before it has settled, and reads latestVersion then, so a quick second edit saves with the version the first
    // one made instead of meeting the session lock or a stale version. An idle queue starts a save at once.
    const saveQueue = useRef<Promise<void> | null>(null);
    const enqueue = useCallback(<T,>(job: () => Promise<T>): Promise<T> => {
      const before = saveQueue.current;
      const result = before ? before.then(job) : job();
      const tail = result.then(
        () => undefined,
        () => undefined,
      );
      saveQueue.current = tail;
      void tail.then(() => {
        if (saveQueue.current === tail) saveQueue.current = null;
      });
      return result;
    }, []);
    const saveText = useCallback(
      (edit: TextEdit) => {
        showTextStatus({ kind: 'saving' });
        saving.current += 1;
        return enqueue(async () => {
          showTextStatus({ kind: 'saving' });
          try {
            const saved = await api.saveHtmlitText(sessionId, edit.id, edit.old, edit.text, latestVersion.current);
            ownVersions.current.add(saved.version);
            latestVersion.current = saved.version;
            onVersionRef.current?.(saved.version);
            ownSaved(edit.id, saved.version);
            showTextStatus({ kind: 'saved' });
          } catch (err) {
            if (refusal(err)) {
              onNoticeRef.current?.(err.message, 'error');
              send({ cmd: 'text', id: edit.id, text: edit.before });
              showTextStatus({ kind: 'refused', message: err.message });
            } else {
              showTextStatus({ kind: 'failed', save: { what: 'text', edit } });
            }
          } finally {
            saving.current -= 1;
            releaseHeld();
          }
        });
      },
      [sessionId, send, showTextStatus, releaseHeld, enqueue, ownSaved],
    );
    const saveTextRef = useRef(saveText);
    saveTextRef.current = saveText;
    const showTextStatusRef = useRef(showTextStatus);
    showTextStatusRef.current = showTextStatus;

    // One moved or resized box into the story, the same way: success keeps the frame (the deck already shows it); a
    // conflict, a lock or a refusal puts the box back; any other failure offers Retry.
    const saveLayout = useCallback(
      (edit: LayoutEdit) => {
        showTextStatus({ kind: 'saving' });
        saving.current += 1;
        return enqueue(async () => {
          showTextStatus({ kind: 'saving' });
          try {
            const saved = await api.saveHtmlitLayout(sessionId, edit.id, edit.styles, latestVersion.current);
            ownVersions.current.add(saved.version);
            latestVersion.current = saved.version;
            onVersionRef.current?.(saved.version);
            ownSaved(edit.id, saved.version);
            showTextStatus({ kind: 'saved' });
          } catch (err) {
            if (refusal(err)) {
              onNoticeRef.current?.(err.message, 'error');
              send({ cmd: 'layout', id: edit.id, styles: edit.before });
              showTextStatus({ kind: 'refused', message: err.message });
            } else {
              showTextStatus({ kind: 'failed', save: { what: 'layout', edit } });
            }
          } finally {
            saving.current -= 1;
            releaseHeld();
          }
        });
      },
      [sessionId, send, showTextStatus, releaseHeld, enqueue, ownSaved],
    );
    const saveLayoutRef = useRef(saveLayout);
    saveLayoutRef.current = saveLayout;
    // A gesture that changed several elements, saved in one request the same way: a refusal puts every item back.
    const saveLayouts = useCallback(
      (edits: LayoutEdit[]) => {
        showTextStatus({ kind: 'saving' });
        saving.current += 1;
        return enqueue(async () => {
          showTextStatus({ kind: 'saving' });
          try {
            const saved = await api.saveHtmlitLayouts(
              sessionId,
              edits.map((edit) => ({ id: edit.id, styles: edit.styles })),
              latestVersion.current,
            );
            ownVersions.current.add(saved.version);
            latestVersion.current = saved.version;
            onVersionRef.current?.(saved.version);
            for (const edit of edits) ownSaved(edit.id, saved.version);
            showTextStatus({ kind: 'saved' });
          } catch (err) {
            if (refusal(err)) {
              onNoticeRef.current?.(err.message, 'error');
              for (const edit of edits) send({ cmd: 'layout', id: edit.id, styles: edit.before });
              showTextStatus({ kind: 'refused', message: err.message });
            } else {
              showTextStatus({ kind: 'failed', save: { what: 'layouts', edits } });
            }
          } finally {
            saving.current -= 1;
            releaseHeld();
          }
        });
      },
      [sessionId, send, showTextStatus, releaseHeld, enqueue, ownSaved],
    );
    const saveLayoutsRef = useRef(saveLayouts);
    saveLayoutsRef.current = saveLayouts;
    // A Duplicate or Delete put back in the deck: the copies first, then the deletes, then the layouts.
    const putBackHand = useCallback(
      (hand: HandEdit) => {
        for (const item of hand.added) send({ cmd: 'added', id: item.id, entry: item.before });
        for (const item of hand.deleted) send({ cmd: 'deleted', id: item.id, entry: item.before });
        for (const edit of hand.layout) send({ cmd: 'layout', id: edit.id, styles: edit.before });
      },
      [send],
    );
    // A Duplicate or Delete gesture, saved in one request the same way: a refusal puts every item back.
    const saveHand = useCallback(
      (hand: HandEdit) => {
        showTextStatus({ kind: 'saving' });
        saving.current += 1;
        return enqueue(async () => {
          showTextStatus({ kind: 'saving' });
          try {
            const saved = await api.saveHtmlitHand(
              sessionId,
              {
                layout: hand.layout.map((edit) => ({ id: edit.id, styles: edit.styles })),
                added: hand.added.map((item) => ({ id: item.id, entry: item.entry })),
                deleted: hand.deleted.map((item) => ({ id: item.id, entry: item.entry })),
              },
              latestVersion.current,
            );
            ownVersions.current.add(saved.version);
            latestVersion.current = saved.version;
            onVersionRef.current?.(saved.version);
            for (const item of [...hand.added, ...hand.deleted, ...hand.layout]) ownSaved(item.id, saved.version);
            showTextStatus({ kind: 'saved' });
          } catch (err) {
            if (refusal(err)) {
              onNoticeRef.current?.(err.message, 'error');
              putBackHand(hand);
              showTextStatus({ kind: 'refused', message: err.message });
            } else {
              showTextStatus({ kind: 'failed', save: { what: 'hand', hand } });
            }
          } finally {
            saving.current -= 1;
            releaseHeld();
          }
        });
      },
      [sessionId, showTextStatus, releaseHeld, enqueue, ownSaved, putBackHand],
    );
    const saveHandRef = useRef(saveHand);
    saveHandRef.current = saveHand;
    const putBackHandRef = useRef(putBackHand);
    putBackHandRef.current = putBackHand;
    const retry = (save: FailedSave) => {
      if (save.what === 'text') void saveText(save.edit);
      else if (save.what === 'layout') void saveLayout(save.edit);
      else if (save.what === 'layouts') void saveLayouts(save.edits);
      else void saveHand(save.hand);
    };

    // The deck asked for a 21st selected element: the bar says so for a few seconds.
    const [selectHint, setSelectHint] = useState(false);
    const selectHintTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
    const showSelectHint = useCallback(() => {
      if (selectHintTimer.current) clearTimeout(selectHintTimer.current);
      setSelectHint(true);
      selectHintTimer.current = setTimeout(() => {
        selectHintTimer.current = null;
        setSelectHint(false);
      }, SELECT_HINT_MS);
    }, []);
    useEffect(() => () => {
      if (selectHintTimer.current) clearTimeout(selectHintTimer.current);
    }, []);

    // Typing and moving boxes work only with Edit on, and Edit needs builds off: the deck is told after its first report
    // with the one command {cmd:'edit'}, and again only when this changes. A chat turn turns Edit off for good.
    const editOn = textEditable && editWant && !deck.builds;
    useEffect(() => {
      if (!textEditable) setEditWant(false);
    }, [textEditable]);
    // Whether an edit the deck posts is saved: the person may edit (an editor, not during a turn). Builds are left out
    // on purpose: builds turning on ends typing with a commit the deck posts, and that commit was made while editing.
    const mayEdit = useRef(false);
    mayEdit.current = textEditable && !readOnly;
    useEffect(() => {
      if (stateSeenFor !== frameVersion || editOn === sentEdit.current) return;
      sentEdit.current = editOn;
      send({ cmd: 'edit', value: editOn });
    }, [editOn, stateSeenFor, frameVersion, send]);

    useEffect(() => {
      function onMessage(event: MessageEvent) {
        const target = frameRef.current?.contentWindow;
        if (!target || event.source !== target) return;
        const data = event.data as Record<string, unknown> | null;
        if (!data || typeof data !== 'object') return;
        if (data.type === 'htmlit:host-state') {
          setDeck((prev) => readState(prev, data));
          // Edit off ends the selection; the deck posts its own once Edit is on again.
          if (data.tellrEdit === false) {
            setSelection(null);
            setLinkHref(null);
            setLinkField(null);
          }
          // Builds turning on, from the presenter, the deck or Present, turns Edit off. Only a false-to-true change does.
          if (typeof data.builds === 'boolean') {
            if (data.builds && !buildsSeen.current) setEditWant(false);
            buildsSeen.current = data.builds;
          }
          setStateSeenFor(frameVersionRef.current);
          const pendingGoto = gotoAfterReload.current;
          if (pendingGoto && pendingGoto.fromVersion !== frameVersionRef.current) {
            gotoAfterReload.current = null;
            target.postMessage({ type: 'htmlit:host-cmd', cmd: 'goto', id: pendingGoto.id }, '*');
          }
          // The deck's first report proves its host listener runs. This header bar replaces its own toolbar.
          if (!toolbarHidden.current) {
            toolbarHidden.current = true;
            target.postMessage({ type: 'htmlit:host-cmd', cmd: 'toolbar', value: false }, '*');
          }
          // Present opening turns builds on once; closing puts back the person's own choice. Nothing else is enforced.
          const present = data.present === true;
          if (typeof data.builds === 'boolean') {
            if (present && !wasPresent.current) {
              setEditWant(false);
              if (sentEdit.current) {
                sentEdit.current = false;
                target.postMessage({ type: 'htmlit:host-cmd', cmd: 'edit', value: false }, '*');
              }
              if (!data.builds) target.postMessage({ type: 'htmlit:host-cmd', cmd: 'builds', value: true }, '*');
            } else if (!present && wasPresent.current) {
              if (data.builds !== wantBuilds.current) {
                target.postMessage({ type: 'htmlit:host-cmd', cmd: 'builds', value: wantBuilds.current }, '*');
              }
            }
            wasPresent.current = present;
          }
        } else if (data.type === 'htmlit:host-builds') {
          if (data.version === 1 && typeof data.has === 'boolean') {
            const has = data.has;
            setDeck((prev) => ({ ...prev, hasBuilds: has }));
          }
        } else if (data.type === 'htmlit:present') onPresentRef.current?.();
        else if (data.type === 'htmlit:wheel') {
          if (typeof data.deltaY === 'number') wheelPager.current?.(data.deltaY);
        } else if (data.type === 'htmlit:host-where') {
          const next = readWhere(data);
          if (next) setWhere(next);
        } else if (data.type === 'htmlit:typing') {
          if (data.version === 1 && typeof data.on === 'boolean') {
            typing.current = data.on;
            setTypingNow(data.on);
            if (!data.on) releaseHeld();
          }
        } else if (data.type === 'htmlit:text-edit') {
          const edit = readTextEdit(data);
          if (!edit) return;
          if (mayEdit.current) void saveTextRef.current(edit);
          else {
            // Editing is off (a viewer, or a turn started while someone typed): nothing is saved, the slide goes back.
            target.postMessage({ type: 'htmlit:host-cmd', cmd: 'text', id: edit.id, text: edit.before }, '*');
            showTextStatusRef.current({ kind: 'refused', message: EDITING_OFF });
          }
        } else if (data.type === 'htmlit:layout-edit') {
          const edit = readLayoutEdit(data);
          if (!edit) return;
          if (mayEdit.current) void saveLayoutRef.current(edit);
          else {
            target.postMessage({ type: 'htmlit:host-cmd', cmd: 'layout', id: edit.id, styles: edit.before }, '*');
            showTextStatusRef.current({ kind: 'refused', message: EDITING_OFF });
          }
        } else if (data.type === 'htmlit:layout-edits') {
          const edits = readLayoutEdits(data);
          if (!edits) return;
          if (mayEdit.current) void saveLayoutsRef.current(edits);
          else {
            for (const edit of edits) {
              target.postMessage({ type: 'htmlit:host-cmd', cmd: 'layout', id: edit.id, styles: edit.before }, '*');
            }
            showTextStatusRef.current({ kind: 'refused', message: EDITING_OFF });
          }
        } else if (data.type === 'htmlit:hand-edit') {
          const hand = readHandEdit(data);
          if (!hand) return;
          if (mayEdit.current) void saveHandRef.current(hand);
          else {
            putBackHandRef.current(hand);
            showTextStatusRef.current({ kind: 'refused', message: EDITING_OFF });
          }
        } else if (data.type === 'htmlit:selection') {
          const next = readSelection(data);
          if (next) setSelection(next);
        } else if (data.type === 'htmlit:select-limit') {
          if (data.version === 1) showSelectHint();
        } else if (data.type === 'htmlit:link') {
          if (data.version === 1 && (data.href === null || typeof data.href === 'string')) {
            setLinkHref(data.href);
            if (data.href === null) setLinkField(null);
          }
        }
      }
      window.addEventListener('message', onMessage);
      return () => window.removeEventListener('message', onMessage);
    }, [releaseHeld, showSelectHint]);

    useEffect(() => {
      const sync = () => setFull(!!frameRef.current && document.fullscreenElement === frameRef.current);
      document.addEventListener('fullscreenchange', sync);
      return () => document.removeEventListener('fullscreenchange', sync);
    }, []);

    // The Look select: the design systems on offer (loaded once per mount, never for a viewer), the person's choice, and
    // whether a look save is in flight. A list that fails to load is quiet: only html-it's own look is offered.
    const [designSystems, setDesignSystems] = useState<{ id: number; name: string }[]>([]);
    useEffect(() => {
      if (readOnly) return;
      let live = true;
      Promise.resolve()
        .then(() => configApi.listDesignSystems())
        .then((res) => {
          if (!live) return;
          const list = res?.design_systems;
          if (!Array.isArray(list)) return;
          setDesignSystems(
            list
              .filter((d) => d.is_active === true && d.deck_kind !== 'htmlit')
              .map((d) => ({ id: d.id, name: d.name }))
              .sort((a, b) => a.name.localeCompare(b.name) || a.id - b.id),
          );
        })
        .catch(() => {});
      return () => {
        live = false;
      };
    }, [readOnly]);
    const lookId = info.look ? String(info.look.design_system_id) : '';
    const [lookChoice, setLookChoice] = useState(lookId);
    const [lookSaving, setLookSaving] = useState(false);
    const lookSavingRef = useRef(false);
    lookSavingRef.current = lookSaving;
    useEffect(() => {
      if (!lookSavingRef.current) setLookChoice(lookId);
    }, [lookId]);
    const changeLook = (value: string) => {
      const previous = lookChoice;
      setLookChoice(value);
      setLookSaving(true);
      showTextStatus({ kind: 'saving' });
      void enqueue(async () => {
        showTextStatus({ kind: 'saving' });
        try {
          const saved = await api.saveHtmlitLook(sessionId, value === '' ? null : Number(value), latestVersion.current);
          latestVersion.current = saved.version;
          showTextStatus({ kind: 'saved' });
          setLookSaving(false);
          try {
            await onBlockChangedRef.current?.();
          } catch {
            // The caller's re-read failed; the save itself went through.
          }
        } catch (err) {
          const message = err instanceof Error && err.message ? err.message : 'Could not save the look.';
          showTextStatus({ kind: 'refused', message });
          onNoticeRef.current?.(message, 'error');
          setLookChoice(previous);
          setLookSaving(false);
        }
      });
    };

    // The Builds select: the person's level (medium when the block names none), and whether its save is in flight.
    const savedLevel: BuildsLevel =
      info.builds_level === 'on' || info.builds_level === 'off' || info.builds_level === 'medium'
        ? info.builds_level
        : 'medium';
    const [levelChoice, setLevelChoice] = useState<BuildsLevel>(savedLevel);
    const [levelSaving, setLevelSaving] = useState(false);
    const levelSavingRef = useRef(false);
    levelSavingRef.current = levelSaving;
    useEffect(() => {
      if (!levelSavingRef.current) setLevelChoice(savedLevel);
    }, [savedLevel]);
    const changeLevel = (value: BuildsLevel) => {
      const previous = levelChoice;
      const topic = whereRef.current?.slideId ?? null;
      setLevelChoice(value);
      setLevelSaving(true);
      showTextStatus({ kind: 'saving' });
      void enqueue(async () => {
        showTextStatus({ kind: 'saving' });
        try {
          const saved = await api.saveHtmlitBuildsLevel(sessionId, value, latestVersion.current);
          latestVersion.current = saved.version;
          gotoAfterReload.current = topic ? { id: topic, fromVersion: frameVersionRef.current } : null;
          showTextStatus({ kind: 'saved' });
          setLevelSaving(false);
          try {
            await onBlockChangedRef.current?.();
          } catch {
            // The caller's re-read failed; the save itself went through.
          }
        } catch (err) {
          const message = err instanceof Error && err.message ? err.message : 'Could not save the builds level.';
          gotoAfterReload.current = null;
          showTextStatus({ kind: 'refused', message });
          onNoticeRef.current?.(message, 'error');
          setLevelChoice(previous);
          setLevelSaving(false);
        }
      });
    };

    const cmd = (name: HostCmd) => send({ cmd: name });

    // A click acts on the deck now; outside Present it is also what closing Present puts back.
    const toggleBuilds = () => {
      const value = !deck.builds;
      if (value && editWant) {
        setEditWant(false);
        if (sentEdit.current) {
          sentEdit.current = false;
          send({ cmd: 'edit', value: false });
        }
      }
      send({ cmd: 'builds', value });
      if (!wasPresent.current) wantBuilds.current = value;
    };

    // Edit and Builds turn each other off. Turning Edit on while builds are on sends builds off at once (and makes that
    // the person's own Builds choice outside Present); the edit command follows when the deck reports builds off.
    const toggleEdit = () => {
      if (editWant) {
        setEditWant(false);
        return;
      }
      if (deck.builds) {
        send({ cmd: 'builds', value: false });
        if (!wasPresent.current) wantBuilds.current = false;
      }
      setEditWant(true);
    };

    // One line into the story, then into the deck in place. Rejects with a short message for the drawer or presenter.
    const saveLine = useCallback(
      (id: string, text: string) =>
        enqueue(async () => {
          let saved: { id: string; text: string; version: number };
          try {
            saved = await api.saveHtmlitLine(sessionId, id, text, latestVersion.current);
          } catch (err) {
            throw new Error(err instanceof Error && err.message ? err.message : 'Could not save the line.');
          }
          ownVersions.current.add(saved.version);
          latestVersion.current = saved.version;
          frameRef.current?.contentWindow?.postMessage(
            { type: 'htmlit:host-cmd', cmd: 'line', id: saved.id, text: saved.text },
            '*',
          );
          onVersionRef.current?.(saved.version);
          ownSaved(saved.id, saved.version);
        }),
      [sessionId, enqueue, ownSaved],
    );

    // The presenter's own editor saves through this frame, while it is on screen and the person can edit.
    useEffect(() => {
      if (readOnly) return;
      setHtmlitLineSaver(saveLine);
      return () => setHtmlitLineSaver(null);
    }, [readOnly, saveLine]);

    // The selection bar's actions, and the Add text box and Add box buttons: one hand command each. Each hands the keys
    // back to the deck, so an arrow, Delete or Cmd+D goes on acting there (an added element is selected, armed).
    const showBar = !readOnly && deck.edit && !typingNow && selection !== null && selection.count > 0;
    const handCmd = (op: string, value?: string, focusDeck = false) => {
      send(value === undefined ? { cmd: 'hand', op } : { cmd: 'hand', op, value });
      // Focusing the frame element moves the keyboard into the deck's document.
      if (focusDeck) frameRef.current?.focus();
    };

    const saveLink = () => {
      if (!linkField) return;
      const value = linkField.value.trim();
      if (!linkAddressOk(value)) {
        setLinkField({ ...linkField, error: true });
        return;
      }
      send({ cmd: 'link', href: value });
      setLinkField(null);
      frameRef.current?.focus();
    };

    const fit = () => {
      const frame = frameRef.current;
      if (!frame) return;
      if (document.fullscreenElement === frame) void document.exitFullscreen?.().catch(() => {});
      else void frame.requestFullscreen?.().catch(() => {});
    };

    return (
      <div className="flex h-full min-h-0">
        {info.topics && info.topics.length > 0 && (
          <HtmlitTopicRibbon
            sessionId={sessionId}
            version={frameVersion}
            topicVersions={thumbVersions}
            topics={info.topics}
            currentId={where?.slideId ?? null}
            onSelect={(id) => send({ cmd: 'goto', id })}
          />
        )}
        <div className="flex h-full min-h-0 min-w-0 flex-1 flex-col" data-testid="htmlit-deck">
        {/* One line at any width (rule 13a): the title, version and kit truncate first; nothing else wraps. */}
        <div className="flex min-w-0 items-center gap-3 whitespace-nowrap border-b px-3 py-1.5 text-xs text-muted-foreground">
          <span className="min-w-0 truncate font-medium text-foreground">{info.title || 'html-it deck'}</span>
          <span className="min-w-0 truncate">Version {info.version}</span>
          {info.kit_version && <span className="min-w-0 truncate">html-it {info.kit_version}</span>}
          {textStatus && (
            <span
              data-testid="htmlit-text-status"
              role="status"
              className={
                'rounded px-1.5 py-0.5 ' +
                (textStatus.kind === 'failed' || textStatus.kind === 'refused' ? 'text-destructive' : 'bg-muted')
              }
            >
              {textStatus.kind === 'saving'
                ? 'Saving…'
                : textStatus.kind === 'saved'
                  ? 'Saved'
                  : textStatus.kind === 'refused'
                    ? textStatus.message
                    : 'Not saved'}
              {textStatus.kind === 'failed' && (
                <>
                  {' '}
                  <button type="button" className="underline" onClick={() => retry(textStatus.save)}>
                    Retry
                  </button>
                </>
              )}
            </span>
          )}
          {selectHint && (
            <span data-testid="htmlit-select-hint" role="status" className="rounded bg-muted px-1.5 py-0.5">
              {SELECT_HINT}
            </span>
          )}
          {!readOnly && deck.edit && (
            <>
              <button
                type="button"
                data-testid="htmlit-add-text"
                aria-label="Add text box"
                title="Add a text box to this slide"
                className={`${BAR_BUTTON} shrink-0`}
                disabled={typingNow}
                onClick={() => handCmd('add-text', undefined, true)}
              >
                <Type {...ICON} />
              </button>
              <button
                type="button"
                data-testid="htmlit-add-box"
                aria-label="Add box"
                title="Add a box to this slide"
                className={`${BAR_BUTTON} shrink-0`}
                disabled={typingNow}
                onClick={() => handCmd('add-box', undefined, true)}
              >
                <Square {...ICON} />
              </button>
            </>
          )}
          {!readOnly && deck.edit && linkHref !== null && (
            <button
              type="button"
              data-testid="htmlit-link"
              aria-label="Link address"
              title="Change this link's address"
              className={`${BAR_BUTTON} shrink-0`}
              onClick={() => setLinkField({ value: linkHref, error: false })}
            >
              <Link {...ICON} />
            </button>
          )}
          {!readOnly && deck.edit && linkHref !== null && linkField && (
            <span className="flex shrink-0 items-center gap-1">
              <input
                type="text"
                data-testid="htmlit-link-input"
                aria-label="Link address"
                autoFocus
                value={linkField.value}
                className="w-56 rounded border bg-background px-1.5 py-0.5 text-xs"
                onChange={(e) => setLinkField({ value: e.target.value, error: false })}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault();
                    saveLink();
                  } else if (e.key === 'Escape') {
                    e.preventDefault();
                    setLinkField(null);
                  }
                }}
              />
              <button type="button" data-testid="htmlit-link-save" className={`${BAR_BUTTON} shrink-0 px-2 text-xs`} onClick={saveLink}>
                Save
              </button>
              <button
                type="button"
                data-testid="htmlit-link-cancel"
                className={`${BAR_BUTTON} shrink-0 px-2 text-xs`}
                onClick={() => setLinkField(null)}
              >
                Cancel
              </button>
              {linkField.error && (
                <span data-testid="htmlit-link-error" role="alert" className="text-destructive">
                  {LINK_ERROR}
                </span>
              )}
            </span>
          )}
          {showBar && selection && (
            <SelectionBar
              inline
              swatches={selection.swatches}
              fill={selection.fill}
              border={selection.border}
              canDuplicate={selection.canDuplicate}
              onFill={(value) => handCmd('fill', value)}
              onBorder={(value) => handCmd('border', value)}
              onDuplicate={() => handCmd('duplicate', undefined, true)}
              onFront={() => handCmd('front', undefined, true)}
              onBack={() => handCmd('back', undefined, true)}
              onDelete={() => handCmd('delete', undefined, true)}
            />
          )}
          <div role="toolbar" aria-label="Deck toolbar" className="ml-auto flex shrink-0 items-center gap-0.5">
            <BarButton label="Theme" icon={<SunMoon {...ICON} />} pressed={deck.dark}
              title="Switch the deck between light and dark" onClick={() => cmd('theme')} />
            <BarButton label="Notes" icon={<StickyNote {...ICON} />} pressed={deck.notes}
              title="Show the speaker notes under each slide" onClick={() => cmd('notes')} />
            <BarButton label="Fit" icon={<Maximize2 {...ICON} />} pressed={full}
              title="Show the deck full screen" onClick={fit} />
            {deck.hasBuilds && (
              <BarButton label={deck.builds ? 'Builds on' : 'Builds off'} icon={<Layers {...ICON} />} pressed={deck.builds}
                title="Reveal each slide one part at a time, or show every slide whole" onClick={toggleBuilds} />
            )}
            {!readOnly && (
              <BarButton label="Edit" icon={<Pencil {...ICON} />} pressed={deck.edit} disabled={!textEditable}
                title="Type on the slides and move their boxes" onClick={toggleEdit} />
            )}
            {!readOnly && (
              <select
                aria-label="Builds"
                data-testid="htmlit-builds-level"
                title="Choose which slides reveal one part at a time"
                className="rounded border bg-background px-1 py-0.5 text-xs text-foreground"
                value={levelChoice}
                disabled={levelSaving || lookDisabled}
                onChange={(e) => changeLevel(e.target.value as BuildsLevel)}
              >
                <option value="medium" title="The one or two slides that matter">Medium</option>
                <option value="on" title="Every slide">On</option>
                <option value="off" title="No builds">Off</option>
              </select>
            )}
            {readOnly ? (
              <span data-testid="htmlit-look">Look: {info.look?.name ?? defaultLookName}</span>
            ) : (
              <select
                aria-label="Look"
                data-testid="htmlit-look"
                title="Give this deck the colours, fonts and logo of a design system"
                className="rounded border bg-background px-1 py-0.5 text-xs text-foreground"
                value={lookChoice}
                disabled={lookSaving || lookDisabled}
                onChange={(e) => changeLook(e.target.value)}
              >
                <option value="">{defaultLookName}</option>
                {designSystems.map((d) => (
                  <option key={d.id} value={String(d.id)}>
                    {d.name}
                  </option>
                ))}
                {info.look && !designSystems.some((d) => d.id === info.look!.design_system_id) && (
                  <option value={String(info.look.design_system_id)}>{info.look.name}</option>
                )}
              </select>
            )}
          </div>
          {info.mode !== 'general' && (
            <a
              className="shrink-0 underline"
              href={htmlitFileUrl(sessionId, 'runbook.html')}
              target="_blank"
              rel="noopener"
            >
              Talk track
            </a>
          )}
        </div>
        <iframe
          // A new version reloads the frame, except one this frame's own line save made; the server sends
          // Cache-Control: no-store.
          key={frameVersion}
          ref={setFrame}
          name={HTMLIT_FRAME_NAME}
          data-testid="htmlit-deck-frame"
          title={info.title || 'html-it deck'}
          src={`${htmlitFileUrl(sessionId, 'deck.html')}?v=${frameVersion}&builds=off`}
          sandbox={HTMLIT_FRAME_SANDBOX}
          allow="fullscreen; clipboard-write"
          // The deck reports its toolbar's state only once Tellr asks.
          onLoad={() => send({ cmd: 'state' })}
          className="min-h-0 w-full flex-1 border-0 bg-white"
        />
        <HtmlitLinesDrawer where={where} readOnly={readOnly} onSave={saveLine} />
        </div>
      </div>
    );
  },
);
HtmlitDeckFrame.displayName = 'HtmlitDeckFrame';
