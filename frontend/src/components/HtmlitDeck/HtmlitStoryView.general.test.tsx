/**
 * Task 11 (general html-it, plan 2): the Story view of a GENERAL story (`mode: "general"`, a list of `topics`).
 *
 * Contract (PLAN-general-htmlit-2/task-11-brief.md):
 *   - `topics` renders as a "Slides" list section (an `<h3>` "Slides", added to `LIST_SECTIONS`), not under the
 *     catch-all label "Topics".
 *   - Every topic is labelled by its position (1-based) and its kind, in deck order.
 *   - A topic's `id`, its `kind` and every point item's `goto` show as read-only text: no textarea, input, select or
 *     contenteditable carries those values, and no editable control is labelled for them, even while editing.
 *     (An id rename would drop that slide's saved lines; a `goto` rename could name no slide.)
 *   - A point's `text`, `sub` and `detail` are editable like any string, and an edit of a point in string form or in
 *     object form saves through the existing save path: `api.saveHtmlitStory(sessionId, wholeStory, loadedVersion)`,
 *     the whole story with only that string changed, key order unchanged.
 *
 * Fixture: a general story in the shape of `GENERAL_SCHEMA` (src/services/htmlit_general.py): eight topics of seven
 * kinds (title, points, section, compare, points, figures, close, end). Point items live under the topic's `points`
 * key; the agenda's items are objects with `text`, `sub`, `detail` and `goto`; the second points topic mixes a string
 * item and an object item. Every id, kind and goto value is a word no editable string of the fixture equals.
 *
 * GAP RULINGS (test author):
 *   - The Slides heading is an `<h3>` and the topics sit in the same `<section>` as it (or, failing a section, its
 *     parent element), as every other list section of the view does.
 *   - "Labelled by its position and kind" is pinned as: before each topic's title (its id for the end topic, which
 *     has no title) the Slides text shows the topic's 1-based number and its kind word (case-insensitive) within 30
 *     characters of each other, in either order, e.g. "1 · Title", "Slide 3: points" or "Points, slide 3". The number
 *     must be text, not a CSS list counter.
 *   - Where in `LIST_SECTIONS` "Slides" sits is not pinned, only that it comes after "The deck".
 *   - The textarea labels of point fields are not pinned; point fields are found by their value inside the Slides
 *     section.
 *
 * SABOTAGE (for the reviewer):
 *   - leave `topics` out of `LIST_SECTIONS`                      -> every test here RED (no Slides section).
 *   - no position number in the label (only the kind field)      -> "labelled by position and kind" RED.
 *   - make `goto` (or `id`, or `kind`) editable                  -> the read-only tests RED.
 *   - hide the goto instead of showing it read-only              -> "shows each goto as text" RED.
 *   - make point text/sub/detail read-only too                   -> the editable and save tests RED.
 *   - rebuild the topic on save, or drop/alter id, kind or goto  -> the save tests RED (whole-story equality).
 */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { HtmlitDeckInfo } from '../../services/api';

vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/api')>();
  return {
    ...actual,
    api: {
      getHtmlitStory: vi.fn(),
      saveHtmlitStory: vi.fn(),
    },
  };
});

import { api } from '../../services/api';
import { HtmlitStoryView } from './HtmlitStoryView';

type Json = string | number | boolean | null | Json[] | { [key: string]: Json };
type Story = { [key: string]: Json };

const STRING_POINT = 'A clear owner for each step';
const OBJECT_TEXT = 'The options';
const OBJECT_SUB = 'Side by side';
const OBJECT_DETAIL = 'Both paths shown together, so the room can weigh them at once.';
const MIXED_TEXT = 'Shared measures';
const MIXED_SUB = 'Agreed up front';
const MIXED_DETAIL = 'Each measure has a named owner and a review date.';

/** A general story as the GET answers it. */
function generalStory(): Story {
  return {
    mode: 'general',
    title: "Today's session, from goal to first step",
    topics: [
      {
        kind: 'title',
        id: 'opening',
        eyebrow: 'Team name · session name',
        title: "Today's session, from goal to first step",
        accent: 'from goal to first step',
        subtitle: 'Presenter name, and the date',
        say: 'Welcome, everyone. Thank you for the time today.',
      },
      {
        kind: 'points',
        id: 'agenda',
        eyebrow: "Today's path",
        title: 'Our plan for the time today',
        points: [
          { text: OBJECT_TEXT, sub: OBJECT_SUB, goto: 'options', detail: OBJECT_DETAIL },
          { text: 'What it takes', sub: 'The inputs, kept illustrative', goto: 'inputs' },
          { text: 'First step', sub: 'Owner and date', goto: 'first-step' },
        ],
        say: 'That is the plan for today.',
      },
      {
        kind: 'section',
        id: 'how-it-works',
        title: 'How the work gets done',
        say: 'Now let us look at how it works.',
      },
      {
        kind: 'compare',
        id: 'options',
        title: 'Change the answer, not the layout',
        left: { label: 'Current strength', title: 'Known path', points: ['A familiar way of working.'] },
        change: 'One change',
        right: { label: 'Added capability', title: 'Future path', points: ['A clearer route to the outcome.'] },
        say: 'Side by side, the difference is easy to see.',
      },
      {
        kind: 'points',
        id: 'reasons',
        title: 'Why the plan holds together',
        points: [STRING_POINT, { text: MIXED_TEXT, sub: MIXED_SUB, detail: MIXED_DETAIL }],
        say: 'Two reasons the plan holds.',
      },
      {
        kind: 'figures',
        id: 'inputs',
        title: 'What the first step takes',
        figures: [
          { label: 'People', value: 'Three', note: 'Illustrative, a small working group' },
          { label: 'Weekly time', value: 'Four hours', note: 'Illustrative, per person' },
        ],
        say: 'These figures are illustrative.',
      },
      {
        kind: 'close',
        id: 'first-step',
        title: 'Finish on the decision',
        points: ['The decision', 'The owner', 'A date to begin'],
        say: 'So we agree the decision, the owner, and a date.',
      },
      { kind: 'end', id: 'thanks', say: 'Thank you, everyone.' },
    ],
  };
}

type Topic = { kind: string; id: string; title?: string; points?: Json[] };
const TOPICS = (generalStory().topics as unknown as Topic[]);
const IDS = TOPICS.map((t) => t.id);
const KIND_VALUES = [...new Set(TOPICS.map((t) => t.kind))];
const GOTOS = TOPICS.flatMap((t) =>
  t.kind === 'points'
    ? (t.points ?? []).flatMap((p) => (p && typeof p === 'object' && !Array.isArray(p) && typeof p.goto === 'string' ? [p.goto] : []))
    : [],
);

const SESSION = 'sess-general';

function info(version: number): HtmlitDeckInfo {
  return { version, title: generalStory().title as string, mode: 'general' };
}

const getStory = vi.mocked(api.getHtmlitStory);
const saveStory = vi.mocked(api.saveHtmlitStory);

beforeEach(() => {
  getStory.mockReset();
  saveStory.mockReset();
  getStory.mockImplementation(async () => ({ story: generalStory(), version: 7 }));
});
afterEach(() => {
  cleanup();
});

async function mount(onSaved: () => void = vi.fn()) {
  render(<HtmlitStoryView sessionId={SESSION} info={info(7)} readOnly={false} onSaved={onSaved} />);
  await screen.findByRole('heading', { level: 3, name: 'The deck' });
  return { onSaved };
}

function root(): HTMLElement {
  return screen.getByTestId('htmlit-story-view');
}

function headings(): string[] {
  return Array.from(root().querySelectorAll('h3')).map((h) => (h.textContent ?? '').trim());
}

/** The Slides section: the `<section>` holding the "Slides" `<h3>` (or that heading's parent). */
function slides(): HTMLElement {
  const h3 = Array.from(root().querySelectorAll('h3')).find((h) => (h.textContent ?? '').trim() === 'Slides');
  expect(h3, 'an <h3> "Slides" in the Story view').toBeTruthy();
  const section = (h3!.closest('section') ?? h3!.parentElement) as HTMLElement | null;
  expect(section, 'the Slides section element').toBeTruthy();
  return section!;
}

const EDITABLE = 'textarea, input, select, [contenteditable=""], [contenteditable="true"], [contenteditable="plaintext-only"]';

function editables(scope: HTMLElement = root()): HTMLElement[] {
  return Array.from(scope.querySelectorAll<HTMLElement>(EDITABLE));
}

function valueOf(el: HTMLElement): string {
  if (el instanceof HTMLTextAreaElement || el instanceof HTMLInputElement || el instanceof HTMLSelectElement) return el.value;
  return (el.textContent ?? '').trim();
}

function labelOfControl(el: HTMLElement): string {
  const own = el.getAttribute('aria-label');
  if (own) return own;
  const by = el.getAttribute('aria-labelledby');
  if (by) return by.split(/\s+/).map((id) => document.getElementById(id)?.textContent ?? '').join(' ');
  const labels = (el as HTMLInputElement).labels;
  if (labels && labels.length) return Array.from(labels).map((l) => l.textContent ?? '').join(' ');
  return el.getAttribute('title') ?? '';
}

/** The text a person reads in `scope` and cannot edit: every text node outside an editable control, joined. */
function readOnlyText(scope: HTMLElement): string {
  const parts: string[] = [];
  const walker = document.createTreeWalker(scope, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const parent = node.parentElement;
    if (parent && parent.closest(EDITABLE)) continue;
    parts.push(node.textContent ?? '');
  }
  return parts.join(' ').replace(/\s+/g, ' ');
}

function occurrences(text: string, needle: string): number {
  let n = 0;
  for (let at = text.indexOf(needle); at >= 0; at = text.indexOf(needle, at + needle.length)) n += 1;
  return n;
}

function escape(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/** The one editable control in the Slides section whose value is `value`. */
function slidesField(value: string): HTMLTextAreaElement | HTMLInputElement {
  const found = editables(slides()).filter((el) => valueOf(el) === value);
  expect(found, `exactly one editable field holding "${value}" in Slides`).toHaveLength(1);
  const el = found[0];
  expect(el instanceof HTMLTextAreaElement || el instanceof HTMLInputElement, `"${value}" is a text field`).toBe(true);
  return el as HTMLTextAreaElement | HTMLInputElement;
}

async function clickButton(name: string) {
  await act(async () => {
    fireEvent.click(within(root()).getByRole('button', { name }));
  });
  await act(async () => {
    await new Promise((r) => setTimeout(r, 0));
  });
}

async function change(el: HTMLElement, value: string) {
  await act(async () => {
    fireEvent.change(el, { target: { value } });
  });
}

function expectNoEditableFor(where: string) {
  const forbidden = new Set([...IDS, ...KIND_VALUES, ...GOTOS]);
  for (const el of editables()) {
    const value = valueOf(el);
    expect(forbidden.has(value), `${where}: an editable ${el.tagName.toLowerCase()} holds "${value}" (an id, kind or goto)`).toBe(false);
    const label = labelOfControl(el).trim();
    expect(
      /(?:^|\/)\s*(?:id|kind|goto)\s*$/i.test(label),
      `${where}: an editable ${el.tagName.toLowerCase()} is labelled "${label}" (an id, kind or goto field)`,
    ).toBe(false);
  }
}

describe('the fixture', () => {
  it('is a general story of eight topics of all seven kinds, with gotos that name topic ids', () => {
    expect(TOPICS).toHaveLength(8);
    expect([...KIND_VALUES].sort()).toEqual(['close', 'compare', 'end', 'figures', 'points', 'section', 'title']);
    expect(new Set(IDS).size).toBe(IDS.length);
    expect(GOTOS).toEqual(['options', 'inputs', 'first-step']);
    for (const g of GOTOS) expect(IDS).toContain(g);
  });
});

describe('the Slides section of a general story', () => {
  it('shows the topics under an <h3> "Slides", after The deck, and not under a "Topics" heading', async () => {
    await mount();
    const hs = headings();
    expect(hs).toContain('Slides');
    expect(hs).not.toContain('Topics');
    expect(hs.indexOf('The deck')).toBeGreaterThanOrEqual(0);
    expect(hs.indexOf('Slides')).toBeGreaterThan(hs.indexOf('The deck'));
  });

  it('labels every topic by its position and kind, in deck order, before its title', async () => {
    await mount();
    const text = readOnlyText(slides());
    let at = 0;
    TOPICS.forEach((topic, i) => {
      const n = i + 1;
      const kind = escape(topic.kind);
      const num = `(?<![\\d])${n}(?![\\d])`;
      const label = new RegExp(`${num}[^]{0,30}?\\b${kind}\\b|\\b${kind}\\b[^]{0,30}?${num}`, 'i');
      const rest = text.slice(at);
      const m = label.exec(rest);
      expect(m, `topic ${n} (${topic.kind}): a label with its number ${n} and kind after position ${at}`).not.toBeNull();
      const labelEnd = at + m!.index + m![0].length;
      const anchor = topic.title ?? topic.id;
      const anchorAt = text.indexOf(anchor, labelEnd);
      expect(anchorAt, `topic ${n} (${topic.kind}): "${anchor}" after its label`).toBeGreaterThanOrEqual(0);
      at = anchorAt + anchor.length;
    });
  });

  it("shows every topic's id and each goto as read-only text in the read view", async () => {
    await mount();
    const text = readOnlyText(slides());
    for (const id of IDS) expect(text, `id "${id}"`).toContain(id);
    for (const g of new Set(GOTOS)) {
      const want = IDS.filter((x) => x === g).length + GOTOS.filter((x) => x === g).length;
      expect(occurrences(text, g), `"${g}" shown once as an id and once as a goto`).toBeGreaterThanOrEqual(want);
    }
  });
});

describe('editing a general story', () => {
  it("keeps every topic's id, kind and each goto as read-only text, with no editable field for them", async () => {
    await mount();
    await clickButton('Edit');
    // The edit is open: the point words are fields now.
    expect(editables(slides()).length).toBeGreaterThan(0);
    expectNoEditableFor('while editing');
    const text = readOnlyText(slides());
    for (const id of IDS) expect(text, `id "${id}" as read-only text while editing`).toContain(id);
    for (const kind of KIND_VALUES) {
      expect(new RegExp(`\\b${escape(kind)}\\b`, 'i').test(text), `kind "${kind}" as read-only text while editing`).toBe(true);
    }
    for (const g of new Set(GOTOS)) {
      const want = IDS.filter((x) => x === g).length + GOTOS.filter((x) => x === g).length;
      expect(occurrences(text, g), `"${g}" as a read-only id and a read-only goto while editing`).toBeGreaterThanOrEqual(want);
    }
  });

  it("makes a point's text, sub and detail editable, in object form and beside a string item", async () => {
    await mount();
    await clickButton('Edit');
    for (const value of [OBJECT_TEXT, OBJECT_SUB, OBJECT_DETAIL, STRING_POINT, MIXED_TEXT, MIXED_SUB, MIXED_DETAIL]) {
      expect(slidesField(value).readOnly, `"${value}" is not read-only`).toBe(false);
    }
  });

  it('saves an edit of a string point through the save path: the whole story, only that string changed', async () => {
    saveStory.mockResolvedValue({ version: 8 });
    const { onSaved } = await mount();
    await clickButton('Edit');
    await change(slidesField(STRING_POINT), 'Every step has a named owner');
    await clickButton('Save');

    expect(saveStory).toHaveBeenCalledTimes(1);
    const [sid, sent, expected] = saveStory.mock.calls[0];
    const want = generalStory();
    ((want.topics as Story[])[4].points as Json[])[0] = 'Every step has a named owner';
    expect(sid).toBe(SESSION);
    expect(sent).toStrictEqual(want);
    expect(JSON.stringify(sent)).toBe(JSON.stringify(want));
    expect(expected).toBe(7);
    const sentTopics = (sent as Story).topics as unknown as Topic[];
    expect(sentTopics.map((t) => t.id)).toEqual(IDS);
    expect(sentTopics.map((t) => t.kind)).toEqual(TOPICS.map((t) => t.kind));
    await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(1));
  });

  it("saves an edit of an object point's text and detail: the whole story, id, kind and goto untouched", async () => {
    saveStory.mockResolvedValue({ version: 8 });
    const { onSaved } = await mount();
    await clickButton('Edit');
    await change(slidesField(OBJECT_TEXT), 'Both options');
    await change(slidesField(OBJECT_DETAIL), 'The two paths, side by side.');
    await clickButton('Save');

    expect(saveStory).toHaveBeenCalledTimes(1);
    const [sid, sent, expected] = saveStory.mock.calls[0];
    const want = generalStory();
    const item = ((want.topics as Story[])[1].points as Story[])[0];
    item.text = 'Both options';
    item.detail = 'The two paths, side by side.';
    expect(sid).toBe(SESSION);
    expect(sent).toStrictEqual(want);
    expect(JSON.stringify(sent)).toBe(JSON.stringify(want));
    expect(expected).toBe(7);
    const sentAgenda = ((sent as Story).topics as Story[])[1];
    expect(sentAgenda.id).toBe('agenda');
    expect(sentAgenda.kind).toBe('points');
    expect((sentAgenda.points as Story[]).map((p) => p.goto)).toEqual(GOTOS);
    await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(1));
  });
});

/**
 * Task 12d (REVIEW-midbuild-T11 I2, the T11 minor): `deck.builds.topics` names topic ids, so the Story view shows each
 * entry as read-only text and never as an editable field, as it does a topic's id. The view renders `deck` under
 * "On-screen copy" (`Entries` at path `['deck']`), and `builds` is not one of `STORY_HIDDEN_DECK_KEYS`.
 *
 * SABOTAGE: remove the `deck` / `builds` / `topics` lock from `isLocked` -> RED (textareas hold "options", "inputs").
 */
describe('the builds topics of a general story', () => {
  const BUILT = ['options', 'inputs'];

  function withBuilds(): Story {
    return { ...generalStory(), deck: { builds: { level: 'medium', topics: [...BUILT] } } };
  }

  /** The "On-screen copy" section: the `<section>` holding that `<h3>` (or the heading's parent). */
  function onScreenCopy(): HTMLElement {
    const h3 = Array.from(root().querySelectorAll('h3')).find((h) => (h.textContent ?? '').trim() === 'On-screen copy');
    expect(h3, 'an <h3> "On-screen copy" for the deck block').toBeTruthy();
    return (h3!.closest('section') ?? h3!.parentElement) as HTMLElement;
  }

  it('shows each deck.builds.topics entry as read-only text, with no editable field, while editing', async () => {
    getStory.mockImplementation(async () => ({ story: withBuilds(), version: 7 }));
    await mount();
    await clickButton('Edit');
    const deck = onScreenCopy();
    // The edit is open: the builds level is still an editable field, so the section is in its edit state.
    expect(editables(deck).map(valueOf)).toContain('medium');
    for (const el of editables()) {
      expect(BUILT.includes(valueOf(el)), `an editable ${el.tagName.toLowerCase()} holds "${valueOf(el)}"`).toBe(false);
      expect(/Builds\s*\/\s*Topics/i.test(labelOfControl(el)), `an editable field labelled "${labelOfControl(el)}"`).toBe(false);
    }
    const text = readOnlyText(deck);
    for (const id of BUILT) expect(text, `"${id}" as read-only text under On-screen copy`).toContain(id);
  });

  it('saves an edit elsewhere with deck.builds.topics unchanged', async () => {
    getStory.mockImplementation(async () => ({ story: withBuilds(), version: 7 }));
    saveStory.mockResolvedValue({ version: 8 });
    await mount();
    await clickButton('Edit');
    await change(slidesField(STRING_POINT), 'Every step has a named owner');
    await clickButton('Save');
    expect(saveStory).toHaveBeenCalledTimes(1);
    const sent = saveStory.mock.calls[0][1] as Story;
    expect((sent.deck as Story).builds).toStrictEqual({ level: 'medium', topics: BUILT });
  });
});
