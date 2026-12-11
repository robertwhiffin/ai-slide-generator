import React, { useCallback, useEffect, useRef, useState } from 'react';
import { api, ApiError, type HtmlitDeckInfo } from '../../services/api';
import { Button } from '@/ui/button';

/** Keys under `deck` that hold a person's own edits. The Story view never shows or writes them. */
export const STORY_HIDDEN_DECK_KEYS = ['lines', 'text', 'layout', 'look'] as const;

type Story = Record<string, unknown>;
type Path = (string | number)[];

const SAVE_FAILED = 'Could not save the story.';
const LOAD_FAILED = 'Could not load the story.';
const HINT = 'Edit the words here. Adding or removing items is not available yet.';

const DECK_KEYS = ['title', 'audience', 'decision', 'next_step', 'mode'];
const STORY_KEYS = ['company', 'protagonist', 'challenge', 'journey', 'resolution', 'impact'];
const LIST_SECTIONS: [string, string][] = [
  ['key_numbers', 'Key numbers'],
  ['acts', 'Acts'],
  ['products', 'Products'],
  ['discovery', 'Discovery'],
  ['resources', 'Resources'],
  ['sources', 'Sources'],
];
const NAMED_KEYS = new Set([
  ...DECK_KEYS,
  'story',
  'deck',
  ...LIST_SECTIONS.map(([key]) => key),
]);

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

/** `next_step` -> "Next step". */
function labelOf(key: string): string {
  const spaced = key.replace(/_/g, ' ');
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

function stripHidden(story: Story): Story {
  const deck = story.deck;
  if (!isObject(deck)) return story;
  const kept: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(deck)) {
    if (!(STORY_HIDDEN_DECK_KEYS as readonly string[]).includes(key)) kept[key] = value;
  }
  return { ...story, deck: kept };
}

function setAt(node: unknown, path: Path, value: string): unknown {
  if (path.length === 0) return value;
  const [head, ...rest] = path;
  if (Array.isArray(node)) {
    return node.map((item, index) => (index === head ? setAt(item, rest, value) : item));
  }
  const obj = node as Record<string, unknown>;
  return { ...obj, [head]: setAt(obj[head], rest, value) };
}

/** Keys of `obj` with the named ones first, in that order, then the rest in their own order. */
function orderedKeys(obj: Record<string, unknown>, first: string[]): string[] {
  const head = first.filter((key) => key in obj);
  return [...head, ...Object.keys(obj).filter((key) => !head.includes(key))];
}

interface Ctx {
  editing: boolean;
  readOnly: boolean;
  onChange: (path: Path, value: string) => void;
}

function pathLabel(path: Path): string {
  return path.map((part) => (typeof part === 'number' ? String(part + 1) : labelOf(part))).join(' / ');
}

function Value({ value, path, ctx }: { value: unknown; path: Path; ctx: Ctx }) {
  if (typeof value === 'string') {
    if (ctx.editing) {
      return (
        <textarea
          aria-label={pathLabel(path)}
          value={value}
          readOnly={ctx.readOnly}
          rows={Math.min(8, Math.max(2, Math.ceil(value.length / 90) + value.split('\n').length - 1))}
          onChange={(event) => ctx.onChange(path, event.target.value)}
          className="w-full rounded-md border border-border bg-background px-2 py-1 text-sm"
        />
      );
    }
    return <span className="whitespace-pre-wrap break-words text-sm">{value}</span>;
  }
  if (Array.isArray(value)) {
    return (
      <ol className="list-decimal space-y-2 pl-6">
        {value.map((item, index) => (
          <li key={index}>
            <Value value={item} path={[...path, index]} ctx={ctx} />
          </li>
        ))}
      </ol>
    );
  }
  if (isObject(value)) {
    return <Entries obj={value} path={path} ctx={ctx} />;
  }
  if (value === null || value === undefined) return <span className="text-sm text-muted-foreground">None</span>;
  return <span className="text-sm">{String(value)}</span>;
}

function Entries({
  obj,
  path,
  ctx,
  order = [],
}: {
  obj: Record<string, unknown>;
  path: Path;
  ctx: Ctx;
  order?: string[];
}) {
  return (
    <div className="space-y-2">
      {orderedKeys(obj, order).map((key) => (
        <div key={key}>
          <div className="text-xs font-medium text-muted-foreground">{labelOf(key)}</div>
          <div className={isObject(obj[key]) ? 'border-l border-border pl-3' : undefined}>
            <Value value={obj[key]} path={[...path, key]} ctx={ctx} />
          </div>
        </div>
      ))}
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-2">
      <h3 className="text-base font-semibold">{title}</h3>
      {children}
    </section>
  );
}

interface HtmlitStoryViewProps {
  sessionId: string;
  info: HtmlitDeckInfo;
  readOnly: boolean;
  onSaved: () => void;
}

export function HtmlitStoryView({ sessionId, info, readOnly, onSaved }: HtmlitStoryViewProps) {
  const [loaded, setLoaded] = useState<{ story: Story; version: number } | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [edited, setEdited] = useState<Story | null>(null);
  const [editing, setEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [errors, setErrors] = useState<string[]>([]);

  const dirty = loaded != null && edited != null && JSON.stringify(edited) !== JSON.stringify(loaded.story);
  const dirtyRef = useRef(false);
  dirtyRef.current = dirty;
  const loadedVersionRef = useRef<number | null>(null);

  useEffect(() => {
    if (dirtyRef.current) return;
    // The story on screen already belongs to this version (it is the one just saved).
    if (loadedVersionRef.current === info.version) return;
    let cancelled = false;
    // Starting inside a promise means any failure, even a synchronous one, shows the load message.
    Promise.resolve()
      .then(() => api.getHtmlitStory(sessionId))
      .then((result) => {
        if (cancelled) return;
        const story = stripHidden(result.story);
        loadedVersionRef.current = result.version;
        setLoaded({ story, version: result.version });
        setEdited(story);
        setLoadFailed(false);
      })
      .catch(() => {
        if (cancelled) return;
        loadedVersionRef.current = null;
        setLoaded(null);
        setEdited(null);
        setLoadFailed(true);
      });
    return () => {
      cancelled = true;
    };
  }, [sessionId, info.version]);

  const handleChange = useCallback((path: Path, value: string) => {
    setEdited((current) => (current ? (setAt(current, path, value) as Story) : current));
  }, []);

  const startEdit = () => {
    setSaved(false);
    setErrors([]);
    setEditing(true);
  };

  const cancel = () => {
    setEdited(loaded ? loaded.story : null);
    setEditing(false);
    setErrors([]);
  };

  const save = async () => {
    if (!loaded || !edited || !dirty || readOnly || saving) return;
    setSaving(true);
    setErrors([]);
    try {
      const result = await api.saveHtmlitStory(sessionId, edited, loaded.version);
      loadedVersionRef.current = result.version;
      setLoaded({ story: edited, version: result.version });
      setEditing(false);
      setSaved(true);
      onSaved();
    } catch (err) {
      if (err instanceof ApiError) {
        setErrors(err.status === 400 ? err.message.split('\n') : [err.message]);
      } else {
        setErrors([SAVE_FAILED]);
      }
    } finally {
      setSaving(false);
    }
  };

  const ctx: Ctx = { editing, readOnly, onChange: handleChange };
  const story = editing && edited ? edited : loaded?.story;

  const sections: React.ReactNode[] = [];
  if (story) {
    const deckObj: Record<string, unknown> = {};
    for (const key of DECK_KEYS) if (key in story) deckObj[key] = story[key];
    for (const [key, value] of Object.entries(story)) {
      if (!NAMED_KEYS.has(key) && typeof value === 'string') deckObj[key] = value;
    }
    if (Object.keys(deckObj).length > 0) {
      sections.push(
        <Section key="deck-top" title="The deck">
          <Entries obj={deckObj} path={[]} ctx={ctx} />
        </Section>
      );
    }
    if (story.story !== undefined) {
      sections.push(
        <Section key="story" title="The story">
          {isObject(story.story) ? (
            <Entries obj={story.story} path={['story']} ctx={ctx} order={STORY_KEYS} />
          ) : (
            <Value value={story.story} path={['story']} ctx={ctx} />
          )}
        </Section>
      );
    }
    for (const [key, title] of LIST_SECTIONS) {
      if (story[key] === undefined) continue;
      sections.push(
        <Section key={key} title={title}>
          <Value value={story[key]} path={[key]} ctx={ctx} />
        </Section>
      );
    }
    for (const [key, value] of Object.entries(story)) {
      if (NAMED_KEYS.has(key) || typeof value === 'string') continue;
      sections.push(
        <Section key={key} title={labelOf(key)}>
          <Value value={value} path={[key]} ctx={ctx} />
        </Section>
      );
    }
    if (isObject(story.deck) && Object.keys(story.deck).length > 0) {
      sections.push(
        <Section key="deck" title="On-screen copy">
          <Entries obj={story.deck} path={['deck']} ctx={ctx} />
        </Section>
      );
    }
  }

  return (
    <div
      data-testid="htmlit-story-view"
      className="h-full min-h-0 w-full space-y-6 overflow-y-auto p-4"
    >
      {loadFailed && <p className="text-sm text-destructive">{LOAD_FAILED}</p>}
      {story && (
        <div className="space-y-2">
          <div className="flex items-center gap-2">
            {!editing && !readOnly && (
              <Button size="sm" variant="secondary" onClick={startEdit}>
                Edit
              </Button>
            )}
            {editing && (
              <>
                <Button size="sm" onClick={save} disabled={!dirty || readOnly || saving}>
                  Save
                </Button>
                <Button size="sm" variant="ghost" onClick={cancel}>
                  Cancel
                </Button>
              </>
            )}
            {saved && !editing && <span className="text-sm text-muted-foreground">Saved</span>}
          </div>
          {editing && <p className="text-xs text-muted-foreground">{HINT}</p>}
          {errors.length > 0 && (
            <ul role="alert" className="list-disc space-y-1 pl-5 text-sm text-destructive">
              {errors.map((reason, index) => (
                <li key={index}>{reason}</li>
              ))}
            </ul>
          )}
        </div>
      )}
      {sections}
    </div>
  );
}
