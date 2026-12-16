import { useEffect, useState } from 'react';
import { ChevronDown, ChevronUp } from 'lucide-react';

/** Where the deck is, as its `htmlit:host-where` reports it (Tellr's host_toolbar.py kit patch). */
export interface HtmlitWhere {
  slideId: string;
  title: string;
  build: number | 'settled';
  sayId: string;
  say: string;
  notesId: string;
  notes: string;
  /** html-it's own "Do" line for the build or settled state on screen (`cueFor`), or "" when it has none. */
  cue: string;
}

/** Reads a `htmlit:host-where` message, or null when it is not one. */
export function readWhere(data: Record<string, unknown>): HtmlitWhere | null {
  const text = (v: unknown) => (typeof v === 'string' ? v : null);
  const slideId = text(data.slideId);
  const sayId = text(data.sayId);
  const notesId = text(data.notesId);
  if (!slideId || !sayId || !notesId) return null;
  const build = data.build === 'settled' ? 'settled' : typeof data.build === 'number' ? data.build : 'settled';
  return {
    slideId,
    title: text(data.title) ?? slideId,
    build,
    sayId,
    say: text(data.say) ?? '',
    notesId,
    notes: text(data.notes) ?? '',
    cue: text(data.cue) ?? '',
  };
}

type Tab = 'say' | 'notes';

const TAB_CLASS = 'rounded px-2 py-1 text-xs font-medium hover:bg-muted';
const ACTION = 'rounded border px-2 py-0.5 text-xs hover:bg-muted disabled:opacity-50';

function placeLabel(where: HtmlitWhere): string {
  if (where.sayId.endsWith('/whole')) return `${where.title} · whole slide`;
  if (where.build === 'settled') return `${where.title} · settled`;
  return `${where.title} · build ${where.build + 1}`;
}

interface Props {
  where: HtmlitWhere | null;
  readOnly: boolean;
  /** Saves one line; rejects with a short message. */
  onSave: (id: string, text: string) => Promise<void>;
}

/**
 * The Read aloud and Notes drawer under an html-it deck, like PR #395's Talk track and Notes tabs on a Tellr slide.
 * It shows the line the deck has on screen and the topic's notes. An editor saves one line straight into the story,
 * with no model call; the deck and an open presenter then show it in place.
 */
export function HtmlitLinesDrawer({ where, readOnly, onSave }: Props) {
  const [tab, setTab] = useState<Tab>('say');
  const [open, setOpen] = useState(true);
  const [editing, setEditing] = useState<{ id: string; tab: Tab; draft: string } | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // A read-only viewer never keeps an editor open.
  useEffect(() => {
    if (readOnly) setEditing(null);
  }, [readOnly]);

  const id = where ? (tab === 'say' ? where.sayId : where.notesId) : null;
  const shown = where ? (tab === 'say' ? where.say : where.notes) : '';
  const label = tab === 'say' ? 'Read aloud' : 'Notes';

  const save = async () => {
    if (!editing) return;
    setSaving(true);
    setError(null);
    try {
      await onSave(editing.id, editing.draft);
      setEditing(null);
    } catch (err) {
      setError(err instanceof Error && err.message ? err.message : 'Could not save the line.');
    } finally {
      setSaving(false);
    }
  };

  const tabButton = (value: Tab, text: string) => (
    <button
      type="button"
      role="tab"
      aria-selected={tab === value}
      data-testid={`htmlit-lines-tab-${value}`}
      onClick={() => {
        setTab(value);
        setError(null);
      }}
      className={[TAB_CLASS, tab === value ? 'bg-muted text-foreground' : 'text-muted-foreground'].join(' ')}
    >
      {text}
    </button>
  );

  return (
    <div data-testid="htmlit-lines-drawer" className="flex flex-col border-t border-border bg-card">
      <div className="flex items-center gap-1 px-2 py-1">
        <div role="tablist" aria-label="Presenter script" className="flex items-center gap-1">
          {tabButton('say', 'Read aloud')}
          {tabButton('notes', 'Notes')}
        </div>
        {where && <span className="ml-2 truncate text-[11px] text-muted-foreground">{placeLabel(where)}</span>}
        <button
          type="button"
          aria-label={open ? 'Collapse the script drawer' : 'Expand the script drawer'}
          onClick={() => setOpen((v) => !v)}
          className="ml-auto rounded p-1 text-muted-foreground hover:bg-muted"
        >
          {open ? <ChevronDown className="size-4" aria-hidden /> : <ChevronUp className="size-4" aria-hidden />}
        </button>
      </div>
      {open && (
        // pr-20 keeps the Edit and Save buttons clear of Tellr's floating feedback button (bottom-6 right-6, w-12).
        <div role="tabpanel" aria-label={label} className="max-h-48 min-h-20 overflow-y-auto pb-3 pl-3 pr-20">
          {where && tab === 'notes' && where.cue !== '' && (
            // html-it's own "Do" line, as the presenter shows it. Read-only: it is not a story field.
            <p data-testid="htmlit-lines-cue" className="flex items-baseline gap-2 pt-2 text-xs text-foreground">
              <b className="text-[10px] font-semibold uppercase tracking-wider text-primary">Do</b>
              <span>{where.cue}</span>
            </p>
          )}
          {!where ? (
            <p className="py-3 text-xs text-muted-foreground">Step through the deck to see its lines here.</p>
          ) : editing && editing.tab === tab ? (
            <div className="flex flex-col gap-2 py-2">
              <textarea
                aria-label={label}
                value={editing.draft}
                onChange={(e) => setEditing({ ...editing, draft: e.target.value })}
                rows={4}
                className="w-full resize-y rounded border bg-background p-2 text-xs"
              />
              <div className="flex items-center gap-2">
                <button type="button" className={ACTION} disabled={saving} onClick={() => void save()}>
                  Save
                </button>
                <button
                  type="button"
                  className={ACTION}
                  disabled={saving}
                  onClick={() => {
                    setEditing(null);
                    setError(null);
                  }}
                >
                  Cancel
                </button>
                {saving && <span className="text-[11px] text-muted-foreground">Saving...</span>}
                {error && (
                  <span role="alert" className="text-[11px] text-destructive">
                    {error}
                  </span>
                )}
              </div>
              <p className="text-[11px] text-muted-foreground">
                Saved for this deck. Chat keeps your line when it revises the deck. Clear it to use the generated one.
              </p>
            </div>
          ) : (
            <div className="flex items-start gap-2 py-2">
              {shown.trim() ? (
                <p className="flex-1 whitespace-pre-wrap break-words text-xs text-foreground">{shown}</p>
              ) : (
                <p className="flex-1 text-xs text-muted-foreground">
                  {tab === 'say' ? 'No line to read aloud here.' : 'No notes for this topic.'}
                </p>
              )}
              {!readOnly && id && (
                <button
                  type="button"
                  className={ACTION}
                  aria-label={`Edit ${label.toLowerCase()}`}
                  onClick={() => {
                    setEditing({ id, tab, draft: shown });
                    setError(null);
                  }}
                >
                  Edit
                </button>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
