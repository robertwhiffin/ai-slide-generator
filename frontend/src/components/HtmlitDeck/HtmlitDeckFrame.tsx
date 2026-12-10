import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Layers, Maximize2, StickyNote, SunMoon } from 'lucide-react';
import { api, htmlitFileUrl, type HtmlitDeckInfo } from '../../services/api';
import { HTMLIT_FRAME_NAME, HTMLIT_FRAME_SANDBOX, setHtmlitLineSaver } from './presentBridge';
import { createWheelPager } from '../../services/wheelPaging';
import { HtmlitTopicRibbon } from './HtmlitTopicRibbon';
import { HtmlitLinesDrawer, readWhere, type HtmlitWhere } from './HtmlitLinesDrawer';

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
 * on, the drawer shows and saves that build's own line (`<slide id>/<n>`). Edit is left out: Tellr does not take the deck's
 * edit requests. Fit puts the frame full screen from Tellr, because a click in Tellr does not let the frame go full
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
 */
interface HtmlitDeckFrameProps {
  sessionId: string;
  info: HtmlitDeckInfo;
  /** Tellr's Present for this deck, which the deck's own Present (its P key, `htmlit:present`) calls. */
  onPresent?: () => void;
  /** A viewer, a save-point preview, or someone else holds the deck: the drawer shows lines but cannot edit them. */
  readOnly?: boolean;
  /** A line save made the story's version `version`; the caller updates `info.version`. */
  onVersion?: (version: number) => void;
}

type HostCmd = 'theme' | 'notes';

/** One command to the deck. Later features reuse the fields they need: page, goto, text and styles. */
type HostCommand = {
  cmd: string;
  value?: boolean | 1 | -1;
  id?: string;
  text?: string;
  styles?: Record<string, string> | null;
};

interface DeckState {
  dark: boolean;
  notes: boolean;
  builds: boolean;
  present: boolean;
  hasBuilds: boolean;
}

const START: DeckState = { dark: false, notes: false, builds: false, present: false, hasBuilds: false };

function readState(prev: DeckState, data: Record<string, unknown>): DeckState {
  return {
    dark: data.theme === 'dark' ? true : data.theme === 'warm' ? false : prev.dark,
    notes: typeof data.notes === 'boolean' ? data.notes : prev.notes,
    builds: typeof data.builds === 'boolean' ? data.builds : prev.builds,
    present: typeof data.present === 'boolean' ? data.present : prev.present,
    hasBuilds: prev.hasBuilds,
  };
}

const BAR_BUTTON =
  'inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-xs text-muted-foreground hover:bg-muted hover:text-foreground ' +
  'aria-pressed:bg-muted aria-pressed:text-foreground';

interface BarButtonProps {
  label: string;
  icon: React.ReactNode;
  pressed?: boolean;
  title: string;
  onClick: () => void;
}

function BarButton({ label, icon, pressed, title, onClick }: BarButtonProps) {
  return (
    <button
      type="button"
      className={BAR_BUTTON}
      aria-pressed={pressed === undefined ? undefined : pressed}
      title={title}
      onClick={onClick}
    >
      {icon}
      <span>{label}</span>
    </button>
  );
}

const ICON = { className: 'h-3.5 w-3.5', 'aria-hidden': true } as const;

export const HtmlitDeckFrame = React.forwardRef<HTMLIFrameElement, HtmlitDeckFrameProps>(
  ({ sessionId, info, onPresent, readOnly = false, onVersion }, ref) => {
    const frameRef = useRef<HTMLIFrameElement | null>(null);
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
    const onPresentRef = useRef(onPresent);
    onPresentRef.current = onPresent;
    const onVersionRef = useRef(onVersion);
    onVersionRef.current = onVersion;

    // The version the frame shows. A version this frame's own line save made is already in the deck, so the frame
    // keeps its page; any other new version (a chat turn, a collaborator, a restore) reloads it.
    const ownVersions = useRef(new Set<number>());
    const [frameVersion, setFrameVersion] = useState(info.version);
    const latestVersion = useRef(info.version);
    useEffect(() => {
      latestVersion.current = info.version;
      if (!ownVersions.current.has(info.version)) setFrameVersion(info.version);
    }, [info.version]);

    // A new frame: its deck starts over, its own toolbar is hidden again, and where it is comes in again.
    const toolbarHidden = useRef(false);
    // wantBuilds is the person's own Builds choice outside Present; wasPresent is the last reported Present.
    const wantBuilds = useRef(false);
    const wasPresent = useRef(false);
    useEffect(() => {
      setDeck(START);
      setWhere(null);
      toolbarHidden.current = false;
      wantBuilds.current = false;
      wasPresent.current = false;
    }, [frameVersion]);

    // The frame's origin is opaque, so only '*' reaches it; the message carries nothing but the command.
    const send = useCallback((message: HostCommand) => {
      frameRef.current?.contentWindow?.postMessage({ type: 'htmlit:host-cmd', ...message }, '*');
    }, []);

    // The deck reports each wheel over it (htmlit:wheel). One pager per frame mount turns a gesture into one topic.
    const wheelPager = useRef<((deltaY: number) => void) | null>(null);
    if (!wheelPager.current) wheelPager.current = createWheelPager((value) => send({ cmd: 'page', value }));

    useEffect(() => {
      function onMessage(event: MessageEvent) {
        const target = frameRef.current?.contentWindow;
        if (!target || event.source !== target) return;
        const data = event.data as Record<string, unknown> | null;
        if (!data || typeof data !== 'object') return;
        if (data.type === 'htmlit:host-state') {
          setDeck((prev) => readState(prev, data));
          // The deck's first report proves its host listener runs. This header bar replaces its own toolbar.
          if (!toolbarHidden.current) {
            toolbarHidden.current = true;
            target.postMessage({ type: 'htmlit:host-cmd', cmd: 'toolbar', value: false }, '*');
          }
          // Present opening turns builds on once; closing puts back the person's own choice. Nothing else is enforced.
          const present = data.present === true;
          if (typeof data.builds === 'boolean') {
            if (present && !wasPresent.current) {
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
        }
      }
      window.addEventListener('message', onMessage);
      return () => window.removeEventListener('message', onMessage);
    }, []);

    useEffect(() => {
      const sync = () => setFull(!!frameRef.current && document.fullscreenElement === frameRef.current);
      document.addEventListener('fullscreenchange', sync);
      return () => document.removeEventListener('fullscreenchange', sync);
    }, []);

    const cmd = (name: HostCmd) => send({ cmd: name });

    // A click acts on the deck now; outside Present it is also what closing Present puts back.
    const toggleBuilds = () => {
      const value = !deck.builds;
      send({ cmd: 'builds', value });
      if (!wasPresent.current) wantBuilds.current = value;
    };

    // One line into the story, then into the deck in place. Rejects with a short message for the drawer or presenter.
    const saveLine = useCallback(
      async (id: string, text: string) => {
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
      },
      [sessionId],
    );

    // The presenter's own editor saves through this frame, while it is on screen and the person can edit.
    useEffect(() => {
      if (readOnly) return;
      setHtmlitLineSaver(saveLine);
      return () => setHtmlitLineSaver(null);
    }, [readOnly, saveLine]);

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
            topics={info.topics}
            currentId={where?.slideId ?? null}
            onSelect={(id) => send({ cmd: 'goto', id })}
          />
        )}
        <div className="flex h-full min-h-0 min-w-0 flex-1 flex-col" data-testid="htmlit-deck">
        <div className="flex items-center gap-3 border-b px-3 py-1.5 text-xs text-muted-foreground">
          <span className="font-medium text-foreground">{info.title || 'html-it deck'}</span>
          <span>Version {info.version}</span>
          {info.kit_version && <span>html-it {info.kit_version}</span>}
          <div role="toolbar" aria-label="Deck toolbar" className="ml-auto flex items-center gap-0.5">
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
          </div>
          <a
            className="underline"
            href={htmlitFileUrl(sessionId, 'runbook.html')}
            target="_blank"
            rel="noopener"
          >
            Talk track
          </a>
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
