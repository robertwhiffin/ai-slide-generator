/**
 * Task A11 (deck-quality plan): the Story view of a general story holding a `visual` topic.
 *
 * Contract (PLAN-deck-quality/task-A11-brief.md, with binding corrections 31 and 32):
 *   - Under `topics/N/visual`, every free string (label, value, sub, tag, chip, callout label and text, side label,
 *     title, point and detail, change, axis label, lane label, option label, value and sub, source label and url,
 *     node detail) is an editable textarea while editing.
 *   - The structure fields are hidden, read view and edit view: no `part`, `step`, `emphasis`, `tone`, `columns`,
 *     `gap`, `span`, `flow`, `default`, callout `kind` or option `key` renders, as a label, as a value or as a field.
 *     The Story view exports them as `VISUAL_HIDDEN_KEYS`, one array literal on one line.
 *   - Every part `id`, lane `id` and node `goto` renders as plain text (no editable field).
 *   - The visual topic's own (derived) `points` do not render; a kind topic's `points` still do.
 *   - `Topics` labels a topic with a `visual` `Slide N · visual`.
 *   - An edit of one node value saves through the existing save path, the whole story with only that value changed
 *     (every hidden field passes through untouched, because `setAt` copies the object).
 *   - A kind topic renders exactly as it does with no visual topic in the story.
 *
 * RED at HEAD 4615a9fb (intended reasons): the hidden-field cases (structure fields render as labels, and the string
 * ones as textareas), the derived-points case, the `Slide N · visual` label, and the `VISUAL_HIDDEN_KEYS` export.
 *
 * GUARDS (green at HEAD 4615a9fb, kept so the change cannot break them):
 *   - the part `id` and node `goto` lock cases (correction 31: `isLocked` already locks every `id`, `kind` and `goto`
 *     under `topics`, because it checks the last path element);
 *   - every free string has a textarea (HEAD gives every unlocked string one);
 *   - the one-node-value save (HEAD's `setAt` already copies);
 *   - a kind topic's points still render, and kind topics render as they do with no visual topic.
 *
 * Fixture: four topics (title, a points kind topic, the visual topic, end). The visual topic holds one tree using
 * every part (group > row, stack, grid, sides, states with a `before` node), chips and a callout. Its free strings
 * hold no digit and none of the hidden values' words, its integer fields are the only digits under it, and its
 * derived `points` are words no other string equals, so each hidden field can be checked by its absence.
 *
 * SABOTAGE (for the reviewer):
 *   - drop `last === 'id'` from `isLocked`                       -> the id lock guard RED (correction 31).
 *   - render `step` (take it out of `VISUAL_HIDDEN_KEYS`)          -> the hidden-field cases RED.
 *   - render the visual topic's `points`                           -> the derived-points case RED.
 *   - label the visual topic by its kind                           -> the label case RED.
 *   - rebuild the visual on save, or drop a hidden field           -> the save case RED (whole-story equality).
 *   - hide every `kind` under topics (not only the callout's)      -> the topic-kind case RED (the baseline case
 *     compares two renders of the same code, so it stays green).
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
// `VISUAL_HIDDEN_KEYS` does not exist at red: the import reads undefined and only its own case fails.
import { HtmlitStoryView, VISUAL_HIDDEN_KEYS } from './HtmlitStoryView';

type Json = string | number | boolean | null | Json[] | { [key: string]: Json };
type Story = { [key: string]: Json };

/** The structure fields under a `visual` path (correction 32), written out here so the test does not lean on the export. */
const HIDDEN = ['part', 'step', 'emphasis', 'tone', 'columns', 'gap', 'span', 'flow', 'default', 'kind', 'key'];
const LOCKED = ['id', 'goto'];

const VISUAL_INDEX = 2;
const EDITED_OLD = 'Sow the seeds';
const EDITED_NEW = 'Sow the seeds after the frost';
const DERIVED_POINTS = ['Derived summary alpha', 'Derived summary beta'];
const KIND_POINTS = ['A clear owner for each bed', 'Shared tools'];

function visualTree(): Story {
  return {
    hero: {
      part: 'group',
      id: 'season',
      label: 'The whole season',
      columns: 5,
      gap: 'loose',
      tone: 'mint',
      emphasis: false,
      parts: [
        {
          part: 'row',
          id: 'prep',
          step: 11,
          flow: true,
          label: 'Getting ready',
          parts: [
            {
              part: 'node',
              id: 'soil',
              label: 'First',
              value: 'Turn the soil',
              sub: 'Every bed, by hand',
              tags: ['Spades', 'Gloves'],
              tone: 'quiet',
              emphasis: true,
            },
            {
              part: 'node',
              id: 'seed',
              label: 'Then',
              value: EDITED_OLD,
              detail: 'Seeds go in once the frost has passed and the soil is warm.',
            },
            { part: 'node', id: 'rules-link', label: 'See also', value: 'Read the garden rules', goto: 'reasons' },
          ],
        },
        {
          part: 'stack',
          id: 'layers',
          step: 12,
          label: 'From the ground up',
          parts: [
            { part: 'node', id: 'ground', value: 'Good ground' },
            {
              part: 'node',
              id: 'water',
              value: 'Water on hand',
              source: { label: 'Water guide', url: 'https://example.org/water-guide' },
            },
          ],
        },
        {
          part: 'grid',
          id: 'weeks',
          step: 13,
          axis: ['Early weeks', 'Middle weeks', 'Late weeks'],
          lanes: [
            {
              id: 'helpers',
              label: 'Helpers',
              parts: [
                { part: 'node', id: 'train', value: 'Learn the beds', span: 2 },
                { part: 'node', id: 'tend', value: 'Tend the beds', span: 1 },
              ],
            },
          ],
        },
        {
          part: 'sides',
          id: 'compare-beds',
          step: 14,
          left: {
            label: 'Today',
            title: 'Each plot alone',
            points: ['Every plot buys its own hose'],
            detail: 'Each plot keeps its own hose, and most of them sit coiled all week.',
          },
          change: 'Share the work',
          right: { label: 'Next', title: 'Plots work together', points: ['One hose serves the whole bed line'] },
        },
        {
          part: 'states',
          id: 'crew',
          step: 15,
          label: 'Crew size',
          options: [
            { key: 'mk-key-low', label: 'Small crew', value: 'Two people', sub: 'Quiet mornings' },
            { key: 'mk-key-mid', label: 'Medium crew', value: 'Three people', sub: 'Busy evenings' },
          ],
          default: 'mk-key-mid',
          before: [{ part: 'node', id: 'expected', label: 'Expected', value: 'Forty members in the first month' }],
        },
      ],
    },
    chips: ['No fee to join', 'Open most days'],
    callout: { kind: 'ask', label: 'Worth a look', text: 'Should the shed open on rainy days too?' },
  };
}

function visualTopic(): Story {
  return {
    kind: 'points',
    id: 'season-plan',
    eyebrow: 'The season',
    title: 'How the garden season runs',
    points: [...DERIVED_POINTS],
    visual: visualTree(),
    say: 'The season runs from the soil to the shed.',
  };
}

function kindTopics(): Story[] {
  return [
    { kind: 'title', id: 'opening', title: 'A plan for the shared garden', say: 'Welcome, everyone.' },
    {
      kind: 'points',
      id: 'reasons',
      title: 'Why the plan holds together',
      points: [KIND_POINTS[0], { text: KIND_POINTS[1], sub: 'Kept in one shed' }],
      say: 'Two reasons the plan holds.',
    },
  ];
}

/** A general story with the visual topic as slide 3. */
function visualStory(): Story {
  return {
    mode: 'general',
    title: 'A plan for the shared garden',
    topics: [...kindTopics(), visualTopic(), { kind: 'end', id: 'thanks', say: 'Thank you, everyone.' }],
  };
}

/** The same story with no visual topic: the baseline a kind topic renders against. */
function kindOnlyStory(): Story {
  return {
    mode: 'general',
    title: 'A plan for the shared garden',
    topics: [...kindTopics(), { kind: 'end', id: 'thanks', say: 'Thank you, everyone.' }],
  };
}

/** Every string under the visual, sorted by what the Story view does with it: free, locked or hidden. */
function classify(value: Json, key: string | null, out: { free: string[]; locked: string[]; hidden: string[] }) {
  if (typeof value === 'string') {
    if (key !== null && HIDDEN.includes(key)) out.hidden.push(value);
    else if (key !== null && LOCKED.includes(key)) out.locked.push(value);
    else out.free.push(value);
  } else if (Array.isArray(value)) {
    for (const item of value) classify(item, key, out);
  } else if (value && typeof value === 'object') {
    for (const [k, v] of Object.entries(value)) classify(v, k, out);
  }
  return out;
}

const SORTED = classify(visualTree(), null, { free: [], locked: [], hidden: [] });
const FREE = SORTED.free;
const LOCKED_VALUES = SORTED.locked;
const HIDDEN_STRINGS = SORTED.hidden;

const SESSION = 'sess-visual';

function info(version: number): HtmlitDeckInfo {
  return { version, title: 'A plan for the shared garden', mode: 'general' };
}

const getStory = vi.mocked(api.getHtmlitStory);
const saveStory = vi.mocked(api.saveHtmlitStory);

beforeEach(() => {
  getStory.mockReset();
  saveStory.mockReset();
  getStory.mockImplementation(async () => ({ story: visualStory(), version: 7 }));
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

/** The Slides section: the `<section>` holding the "Slides" `<h3>` (or that heading's parent). */
function slides(): HTMLElement {
  const h3 = Array.from(root().querySelectorAll('h3')).find((h) => (h.textContent ?? '').trim() === 'Slides');
  expect(h3, 'an <h3> "Slides" in the Story view').toBeTruthy();
  return (h3!.closest('section') ?? h3!.parentElement) as HTMLElement;
}

/** One `<li>` per topic: the items of the Slides section's first list, in deck order. */
function topicItems(): HTMLElement[] {
  const list = slides().querySelector('ol');
  expect(list, 'the Slides list').toBeTruthy();
  return Array.from(list!.children).filter((el): el is HTMLElement => el.tagName === 'LI');
}

function visualItem(): HTMLElement {
  const items = topicItems();
  expect(items.length, 'one list item per topic').toBe(4);
  return items[VISUAL_INDEX];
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

function escape(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/** `next_step` -> "Next step", as the view labels a field. */
function fieldLabel(key: string): string {
  const spaced = key.replace(/_/g, ' ');
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

/** The leaf elements in `scope` whose whole text is `text`: a field label, as the view writes one. */
function leavesReading(scope: HTMLElement, text: string): HTMLElement[] {
  return Array.from(scope.querySelectorAll<HTMLElement>('*')).filter(
    (el) => el.children.length === 0 && !el.closest(EDITABLE) && (el.textContent ?? '').trim() === text,
  );
}

/** The one editable control in the visual topic whose value is `value`. */
function visualField(value: string): HTMLTextAreaElement | HTMLInputElement {
  const found = editables(visualItem()).filter((el) => valueOf(el) === value);
  expect(found, `exactly one editable field holding "${value}" in the visual topic`).toHaveLength(1);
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

/** No structure field renders in the visual topic: no label, no field, no value. */
function expectNoHiddenField(where: string) {
  const item = visualItem();
  // As a label. The topic's own `kind` (not under `visual`) keeps its one locked "Kind" label.
  for (const key of HIDDEN) {
    const found = leavesReading(item, fieldLabel(key)).length;
    const allowed = key === 'kind' ? 1 : 0;
    expect(found, `${where}: the visual topic shows ${found} "${fieldLabel(key)}" labels (a hidden field)`).toBeLessThanOrEqual(allowed);
  }
  // As an editable field.
  for (const el of editables(item)) {
    const value = valueOf(el);
    expect(HIDDEN_STRINGS.includes(value), `${where}: an editable field holds the hidden value "${value}"`).toBe(false);
    const label = labelOfControl(el).trim();
    const last = label.split('/').pop()!.trim();
    expect(
      HIDDEN.map(fieldLabel).includes(last),
      `${where}: an editable field is labelled "${label}" (a hidden field)`,
    ).toBe(false);
  }
  // As read-only text: no hidden string value, no boolean, and no number but the slide's own.
  const text = readOnlyText(item);
  for (const value of new Set(HIDDEN_STRINGS)) {
    expect(new RegExp(`(?<![\\w-])${escape(value)}(?![\\w-])`).test(text), `${where}: "${value}" shows as text`).toBe(false);
  }
  expect(/\b(?:true|false)\b/.test(text), `${where}: a boolean (emphasis or flow) shows as text`).toBe(false);
  const rest = text.replace(new RegExp(`Slide\\s*${VISUAL_INDEX + 1}(?!\\d)`), '');
  expect(rest.match(/\d+/g), `${where}: a number (step, columns or span) shows as text`).toBeNull();
}

describe('the fixture', () => {
  it('uses every part, every hidden field and both locked fields, with words free of digits and hidden values', () => {
    const parts = new Set<string>();
    const keys = new Set<string>();
    const walk = (v: Json) => {
      if (Array.isArray(v)) v.forEach(walk);
      else if (v && typeof v === 'object') {
        for (const [k, x] of Object.entries(v)) {
          keys.add(k);
          if (k === 'part' && typeof x === 'string') parts.add(x);
          walk(x);
        }
      }
    };
    walk(visualTree());
    expect([...parts].sort()).toEqual(['grid', 'group', 'node', 'row', 'sides', 'stack', 'states']);
    for (const key of [...HIDDEN, ...LOCKED]) expect(keys.has(key), `the fixture uses "${key}"`).toBe(true);
    const words = [...FREE, ...(visualTopic().title as string).split(' '), visualTopic().eyebrow as string];
    for (const w of words) {
      expect(/\d/.test(w as string), `"${w}" holds a digit`).toBe(false);
      for (const h of HIDDEN_STRINGS) expect(new RegExp(`\\b${escape(h)}\\b`).test(w as string), `"${w}" holds "${h}"`).toBe(false);
      expect(/\b(?:true|false)\b/.test(w as string)).toBe(false);
    }
    expect(new Set(FREE).size, 'every free string is its own').toBe(FREE.length);
  });
});

describe('VISUAL_HIDDEN_KEYS', () => {
  it('is exported and names exactly the structure fields (correction 32)', () => {
    expect(Array.isArray(VISUAL_HIDDEN_KEYS), 'VISUAL_HIDDEN_KEYS is an exported array').toBe(true);
    expect([...(VISUAL_HIDDEN_KEYS as readonly string[])].sort()).toEqual([...HIDDEN].sort());
  });
});

describe('the visual topic in the Slides list', () => {
  it('labels the visual topic "Slide 3 · visual" and the kind topics by their kind', async () => {
    await mount();
    const items = topicItems();
    const head = readOnlyText(items[VISUAL_INDEX]).trim().slice(0, 30);
    expect(head.startsWith(`Slide ${VISUAL_INDEX + 1} · visual`), `the visual topic's label reads "${head}"`).toBe(true);
    // GUARD: a kind topic keeps its kind label.
    expect(readOnlyText(items[0]).trim().startsWith('Slide 1 · title')).toBe(true);
    expect(readOnlyText(items[1]).trim().startsWith('Slide 2 · points')).toBe(true);
    expect(readOnlyText(items[3]).trim().startsWith('Slide 4 · end')).toBe(true);
  });

  it('hides every structure field in the read view', async () => {
    await mount();
    expectNoHiddenField('read view');
  });

  it('hides every structure field while editing', async () => {
    await mount();
    await clickButton('Edit');
    expect(editables(visualItem()).length, 'the edit is open').toBeGreaterThan(0);
    expectNoHiddenField('while editing');
  });

  it("does not show the visual topic's derived points, in the read view or while editing", async () => {
    await mount();
    for (const where of ['read view', 'while editing']) {
      if (where === 'while editing') await clickButton('Edit');
      const item = visualItem();
      const text = readOnlyText(item);
      for (const p of DERIVED_POINTS) {
        expect(text.includes(p), `${where}: the derived point "${p}" shows as text`).toBe(false);
        expect(editables(item).map(valueOf), `${where}: the derived point "${p}" is a field`).not.toContain(p);
      }
    }
  });

  it("GUARD: still shows a kind topic's points, as fields while editing", async () => {
    await mount();
    await clickButton('Edit');
    const reasons = topicItems()[1];
    for (const p of KIND_POINTS) {
      const found = editables(reasons).filter((el) => valueOf(el) === p);
      expect(found, `the kind topic's point "${p}" is one field`).toHaveLength(1);
    }
  });
});

describe('editing a visual topic', () => {
  it('GUARD: gives every free string of the tree its own textarea', async () => {
    await mount();
    await clickButton('Edit');
    for (const value of FREE) {
      const el = visualField(value);
      expect(el instanceof HTMLTextAreaElement, `"${value}" is a textarea`).toBe(true);
      expect(el.readOnly, `"${value}" is not read-only`).toBe(false);
    }
  });

  it('GUARD (correction 31): shows every part id, lane id and node goto as plain text, with no field for them', async () => {
    await mount();
    for (const where of ['read view', 'while editing']) {
      if (where === 'while editing') await clickButton('Edit');
      const item = visualItem();
      const text = readOnlyText(item);
      for (const value of LOCKED_VALUES) {
        expect(new RegExp(`(?<![\\w-])${escape(value)}(?![\\w-])`).test(text), `${where}: "${value}" as plain text`).toBe(true);
      }
      for (const el of editables(item)) {
        expect(LOCKED_VALUES.includes(valueOf(el)), `${where}: an editable field holds "${valueOf(el)}"`).toBe(false);
        const last = labelOfControl(el).split('/').pop()!.trim();
        expect(['Id', 'Goto'].includes(last), `${where}: an editable field labelled "${labelOfControl(el)}"`).toBe(false);
      }
    }
  });

  it('GUARD: saves an edit of one node value through the save path, the whole story with only that value changed', async () => {
    saveStory.mockResolvedValue({ version: 8 });
    const { onSaved } = await mount();
    await clickButton('Edit');
    await change(visualField(EDITED_OLD), EDITED_NEW);
    await clickButton('Save');

    expect(saveStory).toHaveBeenCalledTimes(1);
    const [sid, sent, expected] = saveStory.mock.calls[0];
    const want = visualStory();
    const hero = ((want.topics as Story[])[VISUAL_INDEX].visual as Story).hero as Story;
    const seed = ((hero.parts as Story[])[0].parts as Story[])[1];
    expect(seed.value).toBe(EDITED_OLD);
    seed.value = EDITED_NEW;
    expect(sid).toBe(SESSION);
    expect(sent).toStrictEqual(want);
    expect(JSON.stringify(sent)).toBe(JSON.stringify(want));
    expect(expected).toBe(7);
    // Every hidden field, every lock and the derived points went back as they came.
    const sentTopic = ((sent as Story).topics as Story[])[VISUAL_INDEX];
    expect(sentTopic.points).toStrictEqual(DERIVED_POINTS);
    const original = classify(visualTree(), null, { free: [], locked: [], hidden: [] });
    const back = classify(sentTopic.visual as Json, null, { free: [], locked: [], hidden: [] });
    expect(back.hidden).toStrictEqual(original.hidden);
    expect(back.locked).toStrictEqual(original.locked);
    await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(1));
  });
});

describe('a kind topic beside a visual topic', () => {
  async function kindItemsHtml(story: Story, edit: boolean): Promise<string[]> {
    getStory.mockImplementation(async () => ({ story, version: 7 }));
    await mount();
    if (edit) await clickButton('Edit');
    const html = topicItems().slice(0, 2).map((li) => li.innerHTML);
    cleanup();
    return html;
  }

  it('GUARD: renders exactly as it does in a story with no visual topic, in the read view and while editing', async () => {
    for (const edit of [false, true]) {
      const baseline = await kindItemsHtml(kindOnlyStory(), edit);
      const beside = await kindItemsHtml(visualStory(), edit);
      expect(beside, edit ? 'while editing' : 'read view').toStrictEqual(baseline);
    }
  });

  it("GUARD: every topic's own kind (not under `visual`) still shows as locked plain text", async () => {
    // The baseline comparison above renders both stories with the same code, so it cannot see a change that hides or
    // unlocks a topic's own `kind` everywhere (for example `isVisualPath` matching every `topics/N` path).
    await mount();
    for (const where of ['read view', 'while editing']) {
      if (where === 'while editing') await clickButton('Edit');
      const items = topicItems();
      const kinds = ['title', 'points', 'points', 'end'];
      items.forEach((item, i) => {
        expect(leavesReading(item, 'Kind'), `${where}: slide ${i + 1} shows one "Kind" label`).toHaveLength(1);
        expect(leavesReading(item, kinds[i]).length, `${where}: slide ${i + 1}'s kind "${kinds[i]}" as plain text`).toBeGreaterThan(0);
        expect(editables(item).map(valueOf), `${where}: slide ${i + 1}'s kind is a field`).not.toContain(kinds[i]);
      });
    }
  });
});
