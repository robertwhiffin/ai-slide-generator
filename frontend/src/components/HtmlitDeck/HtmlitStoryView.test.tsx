/**
 * Task 6: the Story view of an html-it deck (read the deck's story, and edit its words).
 *
 * Contract: task-6-brief.md and task-6-constraints.md ("HtmlitStoryView"), which bind over the brief:
 *   - Loads `api.getHtmlitStory(sessionId)` on mount, and again when `info.version` changes while the view is
 *     not dirty. While dirty, a version change loads nothing and keeps the typed text. A failed load shows
 *     "Could not load the story." and no sections.
 *   - Never shows or writes a person's edits: `deck.lines`, `deck.text`, `deck.layout`, `deck.look`
 *     (`STORY_HIDDEN_DECK_KEYS`).
 *   - Sections in a fixed order, each headed by an `<h3>`: "The deck" (title, audience, decision, next step, mode,
 *     then any other top-level string such as `vertical`), "The story", "Key numbers", "Acts", "Products",
 *     "Discovery", "Resources", "Sources", any other non-string top-level key (here `keep_straight`, as
 *     "Keep straight"), then "On-screen copy" (everything under `deck`).
 *   - Labels from keys: underscores become spaces, the first letter upper case. Lists are `<ol>` with one `<li>`
 *     per item. Strings show as text (never as HTML), nothing is an input in the read view.
 *   - Edit (only when not read-only) turns every string into a textarea labelled by its path in plain words
 *     ("Acts / 1 / Name"); numbers, booleans and nulls are not editable. A one-line hint shows. Save is enabled
 *     only after a change and never while read-only; it sends the WHOLE story with only the changed strings
 *     replaced, and the version the GET returned. Success: "Saved", editing ends, `onSaved` once. Refusal: the
 *     edit stays open with the typed text; a 400's message is split on "\n" into list items under Save; another
 *     error shows its message; a non-ApiError shows "Could not save the story.". Cancel restores the loaded text.
 *   - `readOnly` turning true during an edit keeps the edit and its text, makes the textareas read-only and
 *     disables Save; Cancel still works.
 *
 * Fixture: the vendored html-it demo story (src/vendor/html_it/examples/demo-package/demo_story.json at the repo
 * root), with a `mode` added after `next_step` (the demo has none) and the four person-edit keys added under
 * `deck` holding sentinel words, as a server that failed to strip them would send.
 *
 * SABOTAGE (for the reviewer):
 *   - render `deck.lines` (or any hidden key)                      -> "never shows a person's edits" RED.
 *   - save `deck.lines` back, or only the changed field            -> the save test RED (whole-story equality).
 *   - rebuild the story with a different key order                 -> the save test RED (serialised order).
 *   - send `info.version` instead of the loaded version            -> "Save sends the version the GET returned" RED.
 *   - reload on every version change                               -> "a dirty edit keeps its text" RED.
 *   - never reload                                                 -> "reloads when not dirty" RED.
 *   - Save always enabled                                          -> "Save is disabled before a change" RED.
 *   - show the 400 message as one line                             -> "a 400 lists each reason" RED.
 *   - unmount the edit when readOnly turns true                    -> "readOnly turning true" RED.
 *   - dangerouslySetInnerHTML for a string                         -> "strings show as text" RED.
 *   - an input for numbers or booleans                             -> "every string, and only strings" RED.
 */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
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

import { api, ApiError } from '../../services/api';
import { HtmlitStoryView, STORY_HIDDEN_DECK_KEYS } from './HtmlitStoryView';

type Json = string | number | boolean | null | Json[] | { [key: string]: Json };
type Story = { [key: string]: Json };

const DEMO_PATH = resolve(import.meta.dirname, '../../../../src/vendor/html_it/examples/demo-package/demo_story.json');
const DEMO = JSON.parse(readFileSync(DEMO_PATH, 'utf-8')) as Story;

const HIDDEN = {
  lines: { 'big-picture/1': 'HIDDEN LINE SENTINEL' },
  text: { 'big-picture.title': 'HIDDEN TEXT SENTINEL' },
  layout: { 'big-picture': { width: 'HIDDEN LAYOUT SENTINEL' } },
  look: { accent: 'HIDDEN LOOK SENTINEL' },
};

/** The story as the GET answers it: the demo, a `mode` after `next_step`, and the person-edit keys under `deck`. */
function servedStory(): Story {
  const out: Story = {};
  for (const [key, value] of Object.entries(structuredClone(DEMO))) {
    out[key] = value;
    if (key === 'next_step') out.mode = 'demo';
  }
  out.deck = { ...(out.deck as Story), ...structuredClone(HIDDEN) };
  return out;
}

/** The story the view shows and saves: the served one without the person-edit keys, key order unchanged. */
function visibleStory(): Story {
  const s = servedStory();
  const deck = s.deck as Story;
  for (const key of Object.keys(HIDDEN)) delete deck[key];
  return s;
}

const VISIBLE = visibleStory();

function label(key: string): string {
  const spaced = key.replace(/_/g, ' ');
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

/** Every string leaf of the story with its textarea's aria-label. */
function stringLeaves(value: Json, path: string[] = []): Array<{ path: string; value: string }> {
  if (typeof value === 'string') return [{ path: path.join(' / '), value }];
  if (Array.isArray(value)) return value.flatMap((item, i) => stringLeaves(item, [...path, String(i + 1)]));
  if (value && typeof value === 'object') {
    return Object.entries(value).flatMap(([k, v]) => stringLeaves(v, [...path, label(k)]));
  }
  return [];
}

const LEAVES = stringLeaves(VISIBLE);

const SESSION = 'sess-1';
const TITLE = VISIBLE.title as string;

function info(version: number): HtmlitDeckInfo {
  return { version, title: TITLE, mode: 'demo' };
}

const getStory = vi.mocked(api.getHtmlitStory);
const saveStory = vi.mocked(api.saveHtmlitStory);

beforeEach(() => {
  getStory.mockReset();
  saveStory.mockReset();
  getStory.mockImplementation(async () => ({ story: servedStory(), version: 7 }));
});
afterEach(() => {
  cleanup();
});

async function mount(props: Partial<{ version: number; readOnly: boolean; onSaved: () => void }> = {}) {
  const onSaved = props.onSaved ?? vi.fn();
  const view = (version: number, readOnly: boolean) => (
    <HtmlitStoryView sessionId={SESSION} info={info(version)} readOnly={readOnly} onSaved={onSaved} />
  );
  const utils = render(view(props.version ?? 7, props.readOnly ?? false));
  await screen.findByRole('heading', { level: 3, name: 'The deck' });
  return {
    ...utils,
    onSaved,
    rerenderWith: async (version: number, readOnly: boolean) => {
      await act(async () => {
        utils.rerender(view(version, readOnly));
      });
      await act(async () => {
        await new Promise((r) => setTimeout(r, 20));
      });
    },
  };
}

function root(): HTMLElement {
  return screen.getByTestId('htmlit-story-view');
}

function headings(): string[] {
  return Array.from(root().querySelectorAll('h3')).map((h) => (h.textContent ?? '').trim());
}

/** The text under each `<h3>`, up to the next one, in document order. */
function sectionTexts(): Record<string, string> {
  const out: Record<string, string> = {};
  let current = '';
  const walker = document.createTreeWalker(root(), NodeFilter.SHOW_TEXT);
  let seen: Element | null = null;
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const h3 = node.parentElement?.closest('h3') ?? null;
    if (h3) {
      if (h3 !== seen) {
        seen = h3;
        current = (h3.textContent ?? '').trim();
        out[current] = '';
      }
      continue;
    }
    if (current) out[current] += ` ${node.textContent ?? ''}`;
  }
  return out;
}

/** Each needle appears in `text`, in order. */
function expectInOrder(text: string, needles: string[], where: string) {
  let at = 0;
  for (const needle of needles) {
    const found = text.indexOf(needle, at);
    expect(found, `${where}: "${needle}" after position ${at}`).toBeGreaterThanOrEqual(0);
    at = found + needle.length;
  }
}

/** An `<ol>` in the view whose direct `<li>` children match `items` one to one (each li holds every string). */
function expectNumberedList(items: string[][], where: string) {
  for (const item of items) expect(item.every((x) => typeof x === 'string'), `${where}: fixture strings`).toBe(true);
  const match = Array.from(root().querySelectorAll('ol')).find((ol) => {
    const lis = Array.from(ol.children).filter((c) => c.tagName === 'LI');
    return lis.length === items.length && lis.every((li, i) => items[i].every((s) => (li.textContent ?? '').includes(s)));
  });
  expect(match, `${where}: an <ol> with ${items.length} <li>, one per item`).toBeTruthy();
}

function textarea(path: string): HTMLTextAreaElement {
  const el = within(root()).getByLabelText(path, { selector: 'textarea' });
  return el as HTMLTextAreaElement;
}

async function clickButton(name: string) {
  await act(async () => {
    fireEvent.click(within(root()).getByRole('button', { name }));
  });
  await act(async () => {
    await new Promise((r) => setTimeout(r, 0));
  });
}

async function type(path: string, value: string) {
  await act(async () => {
    fireEvent.change(textarea(path), { target: { value } });
  });
}

const s = VISIBLE as Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any

describe('the fixture', () => {
  it('is the demo story, with a label for every string that is unique', () => {
    expect(TITLE).toBe('Readmissions: from a spike to a plan');
    expect(LEAVES.length).toBeGreaterThan(150);
    expect(new Set(LEAVES.map((l) => l.path)).size).toBe(LEAVES.length);
    expect(JSON.stringify(VISIBLE)).not.toContain('HIDDEN');
  });
});

describe('STORY_HIDDEN_DECK_KEYS', () => {
  it('names the person-edit keys under deck, builds_level last (Task 17b)', () => {
    expect([...STORY_HIDDEN_DECK_KEYS]).toEqual(['lines', 'text', 'layout', 'look', 'builds_level']);
  });

  it('never shows or saves deck.builds_level (Task 17b)', async () => {
    getStory.mockImplementation(async () => {
      const story = servedStory();
      (story.deck as Story).builds_level = 'HIDDEN BUILDS SENTINEL';
      return { story, version: 7 };
    });
    saveStory.mockResolvedValue({ version: 8 });
    await mount();
    expect(root().textContent ?? '').not.toContain('HIDDEN BUILDS SENTINEL');
    await clickButton('Edit');
    expect(within(root()).queryByDisplayValue('HIDDEN BUILDS SENTINEL')).toBeNull();
    await type(LEAVES[0].path, 'MK-EDITED');
    await clickButton('Save');
    expect(saveStory).toHaveBeenCalledTimes(1);
    expect(JSON.stringify(saveStory.mock.calls[0])).not.toContain('HIDDEN BUILDS SENTINEL');
  });
});

describe('loading', () => {
  it('reads the story for its session once on mount', async () => {
    await mount();
    expect(getStory).toHaveBeenCalledTimes(1);
    expect(getStory).toHaveBeenCalledWith(SESSION);
  });

  it('carries w-full on its root', async () => {
    await mount();
    expect(root().classList.contains('w-full')).toBe(true);
  });

  it('a failed load says "Could not load the story." and shows no sections', async () => {
    getStory.mockReset();
    getStory.mockRejectedValue(new ApiError(404, 'Could not load the story.'));
    render(<HtmlitStoryView sessionId={SESSION} info={info(7)} readOnly={false} onSaved={vi.fn()} />);
    expect(await within(await screen.findByTestId('htmlit-story-view')).findByText('Could not load the story.')).toBeTruthy();
    expect(root().querySelectorAll('h3')).toHaveLength(0);
    expect(within(root()).queryByRole('button', { name: 'Edit' })).toBeNull();
  });
});

describe('the read view', () => {
  it('shows the sections in order, each under its <h3>', async () => {
    await mount();
    expect(headings()).toEqual([
      'The deck',
      'The story',
      'Key numbers',
      'Acts',
      'Products',
      'Discovery',
      'Resources',
      'Sources',
      'Keep straight',
      'On-screen copy',
    ]);
  });

  it("shows the deck's own fields in order in The deck, then the other top-level strings", async () => {
    await mount();
    const deck = sectionTexts()['The deck'];
    expectInOrder(deck, [
      'Title', s.title, 'Audience', s.audience, 'Decision', s.decision,
      'Next step', s.next_step, 'Mode', 'demo', 'Vertical', s.vertical,
    ], 'The deck');
  });

  it('shows the story in order in The story, with the journey numbered', async () => {
    await mount();
    const story = sectionTexts()['The story'];
    expectInOrder(story, [
      'Company', s.story.company, 'Protagonist', s.story.protagonist, 'Challenge', s.story.challenge,
      'Journey', ...s.story.journey, 'Resolution', s.story.resolution, 'Impact', s.story.impact,
    ], 'The story');
    expectNumberedList((s.story.journey as string[]).map((j) => [j]), 'Journey');
  });

  it('shows every list as numbered items, with each item\'s fields', async () => {
    await mount();
    const texts = sectionTexts();
    expectNumberedList(s.key_numbers.map((k: any) => [k.label, k.value]), 'Key numbers'); // eslint-disable-line @typescript-eslint/no-explicit-any
    expectNumberedList(s.acts.map((a: any) => [a.name, a.surface, a.do, a.say, a.question].filter((x) => x !== undefined)), 'Acts'); // eslint-disable-line @typescript-eslint/no-explicit-any
    expectNumberedList(s.products.map((p: any) => [p.name, p.layer, p.shows]), 'Products'); // eslint-disable-line @typescript-eslint/no-explicit-any
    expectNumberedList(s.discovery.map((d: string) => [d]), 'Discovery');
    expectNumberedList(s.resources.map((r: any) => [r.name, r.kind]), 'Resources'); // eslint-disable-line @typescript-eslint/no-explicit-any
    expectNumberedList(s.sources.map((x: string) => [x]), 'Sources');
    expectInOrder(texts['Key numbers'], ['Label', s.key_numbers[0].label, 'Value', s.key_numbers[0].value], 'Key numbers');
    expectInOrder(texts.Acts, ['Name', s.acts[0].name, 'Surface', s.acts[0].surface, 'Minutes', String(s.acts[0].minutes)], 'Acts');
    for (const d of s.discovery) expect(texts.Discovery).toContain(d);
    for (const x of s.sources) expect(texts.Sources).toContain(x);
    expect(texts.Products).toContain(s.products[6].name);
    expect(texts.Resources).toContain(s.resources[4].name);
  });

  it('shows everything under deck in On-screen copy, with labels in plain words', async () => {
    await mount();
    const copy = sectionTexts()['On-screen copy'];
    expectInOrder(copy, [
      'Eyebrow', s.deck.eyebrow, 'Title lead', s.deck.title_lead, 'Title accent', s.deck.title_accent,
      'Byline', s.deck.byline, 'Title say', s.deck.title_say, 'Intro', 'Goals', s.deck.intro.goals[0].t,
      s.deck.intro.goals[0].s, 'Goal say', 'One decision', 'Live demo', 'Four cs', 'Phases', 'Close',
      'Next v', s.deck.close.next_v, 'Whole say', 'Notes', 'Glossary', 'TAVR', s.deck.glossary.TAVR,
      'Big picture', s.deck.big_picture.eyebrow,
    ], 'On-screen copy');
    expectNumberedList(s.deck.intro.goals.map((g: any) => [g.t, g.s]), 'Deck / Intro / Goals'); // eslint-disable-line @typescript-eslint/no-explicit-any
  });

  it('shows a top-level list not named in the sections under its own label', async () => {
    await mount();
    const keep = sectionTexts()['Keep straight'];
    expect(keep).toContain(s.keep_straight[3]);
    expectNumberedList(s.keep_straight.map((k: string) => [k]), 'Keep straight');
  });

  it('strings show as text, never as HTML', async () => {
    await mount();
    // keep_straight holds <b> and <a> markup; shown as text it reads literally and adds no element.
    expect(sectionTexts()['Keep straight']).toContain(s.keep_straight[0]);
    expect(root().querySelector('a[href*="security-profile"]')).toBeNull();
    expect(root().querySelector('b')).toBeNull();
  });

  it('is not editable: no textarea, no input', async () => {
    await mount();
    expect(root().querySelectorAll('textarea, input, [contenteditable="true"]')).toHaveLength(0);
  });

  it("never shows a person's edits (deck lines, text, layout, look)", async () => {
    await mount();
    expect(root().textContent).not.toContain('HIDDEN');
    await clickButton('Edit');
    const values = Array.from(root().querySelectorAll('textarea')).map((t) => t.value);
    expect(values.some((v) => v.includes('HIDDEN'))).toBe(false);
    const labels = Array.from(root().querySelectorAll('textarea')).map((t) => t.getAttribute('aria-label') ?? '');
    for (const key of ['Lines', 'Text', 'Layout', 'Look']) {
      expect(labels.some((l) => l.startsWith(`Deck / ${key}`)), `no textarea under Deck / ${key}`).toBe(false);
    }
  });
});

describe('Edit', () => {
  it('there is no Edit when the view is read-only', async () => {
    await mount({ readOnly: true });
    expect(within(root()).queryByRole('button', { name: 'Edit' })).toBeNull();
    expect(root().querySelectorAll('textarea')).toHaveLength(0);
  });

  it('turns every string, and only strings, into a textarea named by its path', async () => {
    await mount();
    await clickButton('Edit');
    const areas = root().querySelectorAll('textarea');
    expect(areas).toHaveLength(LEAVES.length);
    expect(root().querySelectorAll('input')).toHaveLength(0);
    for (const leaf of LEAVES) {
      expect(textarea(leaf.path).value, leaf.path).toBe(leaf.value);
    }
    // Spot checks of the path rule, written out by hand.
    expect(textarea('Title').value).toBe(s.title);
    expect(textarea('Story / Company').value).toBe(s.story.company);
    expect(textarea('Story / Journey / 2').value).toBe(s.story.journey[1]);
    expect(textarea('Acts / 1 / Name').value).toBe(s.acts[0].name);
    expect(textarea('Key numbers / 4 / Value').value).toBe(s.key_numbers[3].value);
    expect(textarea('Deck / Title lead').value).toBe(s.deck.title_lead);
    expect(textarea('Deck / Glossary / TAVR').value).toBe(s.deck.glossary.TAVR);
  });

  it('shows the one-line hint, Save and Cancel while editing', async () => {
    await mount();
    expect(within(root()).queryByText('Edit the words here. Adding or removing items is not available yet.')).toBeNull();
    await clickButton('Edit');
    expect(within(root()).getByText('Edit the words here. Adding or removing items is not available yet.')).toBeTruthy();
    expect(within(root()).getByRole('button', { name: 'Save' })).toBeTruthy();
    expect(within(root()).getByRole('button', { name: 'Cancel' })).toBeTruthy();
  });

  it('Save is disabled before a change, enabled after one, and disabled again when the text is put back', async () => {
    await mount();
    await clickButton('Edit');
    const save = () => within(root()).getByRole('button', { name: 'Save' });
    expect(save()).toBeDisabled();
    await type('Title', 'A new title');
    expect(save()).toBeEnabled();
    await type('Title', TITLE);
    expect(save()).toBeDisabled();
    expect(saveStory).not.toHaveBeenCalled();
  });
});

describe('Save', () => {
  it('sends the whole story with only the title changed and the loaded version, then says Saved and calls onSaved', async () => {
    saveStory.mockResolvedValue({ version: 8 });
    const { onSaved } = await mount();
    await clickButton('Edit');
    await type('Title', 'A new title');
    await clickButton('Save');

    expect(saveStory).toHaveBeenCalledTimes(1);
    const [sid, sent, expected] = saveStory.mock.calls[0];
    const want = visibleStory();
    want.title = 'A new title';
    expect(sid).toBe(SESSION);
    expect(sent).toStrictEqual(want);
    // Key order unchanged too: the serialised story is the same text.
    expect(JSON.stringify(sent)).toBe(JSON.stringify(want));
    expect(expected).toBe(7);

    await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(1));
    expect(within(root()).getByText('Saved')).toBeTruthy();
    expect(root().querySelectorAll('textarea')).toHaveLength(0);
    expect(sectionTexts()['The deck']).toContain('A new title');
    expect(sectionTexts()['The deck']).not.toContain(TITLE);
  });

  it('"Saved" goes away on the next Edit, and the next edit starts from the saved text', async () => {
    saveStory.mockResolvedValue({ version: 8 });
    await mount();
    await clickButton('Edit');
    await type('Title', 'A new title');
    await clickButton('Save');
    await waitFor(() => expect(within(root()).getByText('Saved')).toBeTruthy());
    await clickButton('Edit');
    expect(within(root()).queryByText('Saved')).toBeNull();
    expect(textarea('Title').value).toBe('A new title');
    expect(within(root()).getByRole('button', { name: 'Save' })).toBeDisabled();
  });

  it('a second save after a success sends the version the first save returned', async () => {
    saveStory.mockResolvedValueOnce({ version: 8 }).mockResolvedValueOnce({ version: 9 });
    await mount();
    await clickButton('Edit');
    await type('Title', 'A new title');
    await clickButton('Save');
    await waitFor(() => expect(within(root()).getByText('Saved')).toBeTruthy());
    await clickButton('Edit');
    await type('Story / Company', 'Another company');
    await clickButton('Save');
    expect(saveStory).toHaveBeenCalledTimes(2);
    const [, sent, expected] = saveStory.mock.calls[1];
    const want = visibleStory();
    want.title = 'A new title';
    (want.story as Story).company = 'Another company';
    expect(JSON.stringify(sent)).toBe(JSON.stringify(want));
    expect(expected).toBe(8);
  });

  it('a 400 lists each reason under Save as its own item, and keeps the edit and the typed text', async () => {
    saveStory.mockRejectedValue(new ApiError(400, 'reason one\nreason two'));
    const { onSaved } = await mount();
    await clickButton('Edit');
    await type('Title', 'A new title');
    await clickButton('Save');

    const one = await within(root()).findByText('reason one');
    const two = within(root()).getByText('reason two');
    expect(one.closest('li')).not.toBeNull();
    expect(two.closest('li')).not.toBeNull();
    expect(one.closest('li')).not.toBe(two.closest('li'));
    // Not one line holding both (the default normaliser turns the "\n" into a space).
    expect(within(root()).queryByText('reason one reason two')).toBeNull();
    const save = within(root()).getByRole('button', { name: 'Save' });
    expect(save.compareDocumentPosition(one) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(textarea('Title').value).toBe('A new title');
    expect(within(root()).queryByText('Saved')).toBeNull();
    expect(onSaved).not.toHaveBeenCalled();
  });

  it('a 409 shows its message and keeps the typed text', async () => {
    saveStory.mockRejectedValue(new ApiError(409, 'The deck changed. Reload it and try again.'));
    const { onSaved } = await mount();
    await clickButton('Edit');
    await type('Title', 'A new title');
    await clickButton('Save');
    expect(await within(root()).findByText('The deck changed. Reload it and try again.')).toBeTruthy();
    expect(textarea('Title').value).toBe('A new title');
    expect(onSaved).not.toHaveBeenCalled();
  });

  it('an error that is not an ApiError says "Could not save the story."', async () => {
    saveStory.mockRejectedValue(new Error('socket hang up'));
    await mount();
    await clickButton('Edit');
    await type('Title', 'A new title');
    await clickButton('Save');
    expect(await within(root()).findByText('Could not save the story.')).toBeTruthy();
    expect(within(root()).queryByText(/socket hang up/)).toBeNull();
    expect(textarea('Title').value).toBe('A new title');
  });
});

describe('Cancel', () => {
  it('puts the loaded text back and ends the edit', async () => {
    await mount();
    await clickButton('Edit');
    await type('Title', 'A new title');
    await type('Acts / 2 / Say', 'Changed words');
    await clickButton('Cancel');
    expect(root().querySelectorAll('textarea')).toHaveLength(0);
    const deck = sectionTexts()['The deck'];
    expect(deck).toContain(TITLE);
    expect(deck).not.toContain('A new title');
    expect(root().textContent).not.toContain('Changed words');
    await clickButton('Edit');
    expect(textarea('Title').value).toBe(TITLE);
    expect(textarea('Acts / 2 / Say').value).toBe(s.acts[1].say);
    expect(within(root()).getByRole('button', { name: 'Save' })).toBeDisabled();
    expect(saveStory).not.toHaveBeenCalled();
  });

  it('clears a refusal', async () => {
    saveStory.mockRejectedValue(new ApiError(409, 'The deck changed. Reload it and try again.'));
    await mount();
    await clickButton('Edit');
    await type('Title', 'A new title');
    await clickButton('Save');
    await within(root()).findByText('The deck changed. Reload it and try again.');
    await clickButton('Cancel');
    expect(within(root()).queryByText('The deck changed. Reload it and try again.')).toBeNull();
    await clickButton('Edit');
    expect(within(root()).queryByText('The deck changed. Reload it and try again.')).toBeNull();
  });
});

describe('a new info.version', () => {
  it('reloads the story when the view is not dirty', async () => {
    const view = await mount();
    getStory.mockImplementation(async () => {
      const next = servedStory();
      next.title = 'Title after a turn';
      return { story: next, version: 8 };
    });
    await view.rerenderWith(8, false);
    await waitFor(() => expect(sectionTexts()['The deck']).toContain('Title after a turn'));
    expect(getStory).toHaveBeenCalledTimes(2);
    expect(getStory).toHaveBeenLastCalledWith(SESSION);
  });

  it('a re-render with the same version loads nothing', async () => {
    const view = await mount();
    await view.rerenderWith(7, false);
    expect(getStory).toHaveBeenCalledTimes(1);
  });

  it('a dirty edit keeps its text and loads nothing; Save sends the version the GET returned', async () => {
    saveStory.mockRejectedValue(new ApiError(409, 'The deck changed. Reload it and try again.'));
    const view = await mount();
    await clickButton('Edit');
    await type('Title', 'A new title');
    await view.rerenderWith(8, false);
    expect(getStory).toHaveBeenCalledTimes(1);
    expect(textarea('Title').value).toBe('A new title');
    await clickButton('Save');
    expect(saveStory).toHaveBeenCalledTimes(1);
    expect(saveStory.mock.calls[0][2]).toBe(7);
    expect(await within(root()).findByText('The deck changed. Reload it and try again.')).toBeTruthy();
  });
});

describe('readOnly', () => {
  it('turning true during an edit keeps the typed text, makes it read-only and disables Save; Cancel still works', async () => {
    const view = await mount();
    await clickButton('Edit');
    await type('Title', 'A new title');
    expect(within(root()).getByRole('button', { name: 'Save' })).toBeEnabled();

    await view.rerenderWith(7, true);
    expect(root().querySelectorAll('textarea')).toHaveLength(LEAVES.length);
    expect(textarea('Title').value).toBe('A new title');
    expect(textarea('Title').readOnly).toBe(true);
    expect(textarea('Story / Company').readOnly).toBe(true);
    expect(within(root()).getByRole('button', { name: 'Save' })).toBeDisabled();
    expect(within(root()).getByRole('button', { name: 'Cancel' })).toBeEnabled();

    await view.rerenderWith(7, false);
    expect(textarea('Title').readOnly).toBe(false);
    expect(textarea('Title').value).toBe('A new title');
    expect(within(root()).getByRole('button', { name: 'Save' })).toBeEnabled();

    await view.rerenderWith(7, true);
    await clickButton('Cancel');
    expect(root().querySelectorAll('textarea')).toHaveLength(0);
    expect(sectionTexts()['The deck']).toContain(TITLE);
    expect(within(root()).queryByRole('button', { name: 'Edit' })).toBeNull();
    expect(saveStory).not.toHaveBeenCalled();
  });
});

describe('catching up with the deck (review of Task 6)', () => {
  it('the version a save returned, coming back from the block re-read, loads nothing', async () => {
    saveStory.mockResolvedValue({ version: 8 });
    const view = await mount();
    await clickButton('Edit');
    await type('Title', 'A new title');
    await clickButton('Save');
    await within(root()).findByText('Saved');
    await view.rerenderWith(8, false);
    expect(getStory).toHaveBeenCalledTimes(1);
    expect(sectionTexts()['The deck']).toContain('A new title');
  });

  it('after a dirty edit outlived a new version, Cancel loads that version, and the next Save sends it', async () => {
    saveStory.mockResolvedValue({ version: 9 });
    const view = await mount();
    await clickButton('Edit');
    await type('Title', 'A new title');
    getStory.mockImplementation(async () => {
      const next = servedStory();
      next.title = 'Title after a turn';
      return { story: next, version: 8 };
    });
    await view.rerenderWith(8, false);
    expect(getStory).toHaveBeenCalledTimes(1);
    await clickButton('Cancel');
    await waitFor(() => expect(sectionTexts()['The deck']).toContain('Title after a turn'));
    expect(getStory).toHaveBeenCalledTimes(2);
    await clickButton('Edit');
    await type('Title', 'Another title');
    await clickButton('Save');
    expect(saveStory.mock.calls[0][2]).toBe(8);
  });

  function sessionView(sessionId: string, version: number) {
    return <HtmlitStoryView sessionId={sessionId} info={info(version)} readOnly={false} onSaved={vi.fn()} />;
  }

  function storyOf(sessionId: string): Story {
    const out = servedStory();
    out.title = `Title of ${sessionId}`;
    return out;
  }

  async function settle() {
    await act(async () => {
      await new Promise((r) => setTimeout(r, 20));
    });
  }

  it('another session at the same version loads its own story, and a save goes to it with its story', async () => {
    getStory.mockImplementation(async (id: string) => ({ story: storyOf(id), version: 1 }));
    saveStory.mockResolvedValue({ version: 2 });
    const utils = render(sessionView('sess-a', 1));
    await waitFor(() => expect(sectionTexts()['The deck']).toContain('Title of sess-a'));
    await act(async () => {
      utils.rerender(sessionView('sess-b', 1));
    });
    await settle();
    expect(getStory).toHaveBeenLastCalledWith('sess-b');
    await waitFor(() => expect(sectionTexts()['The deck']).toContain('Title of sess-b'));
    expect(root().textContent).not.toContain('Title of sess-a');
    await clickButton('Edit');
    await type('Story / Company', 'B company');
    await clickButton('Save');
    expect(saveStory).toHaveBeenCalledTimes(1);
    const [sentId, sent] = saveStory.mock.calls[0];
    expect(sentId).toBe('sess-b');
    expect((sent as Story).title).toBe('Title of sess-b');
  });

  it('a save that ends after the view moved to another session changes nothing there and calls no onSaved', async () => {
    getStory.mockImplementation(async (id: string) => ({ story: storyOf(id), version: 1 }));
    let finish: (value: { version: number }) => void = () => {};
    saveStory.mockImplementation(() => new Promise((r) => { finish = r; }));
    const onSavedA = vi.fn();
    const onSavedB = vi.fn();
    const utils = render(
      <HtmlitStoryView sessionId="sess-a" info={info(1)} readOnly={false} onSaved={onSavedA} />
    );
    await waitFor(() => expect(sectionTexts()['The deck']).toContain('Title of sess-a'));
    await clickButton('Edit');
    await type('Title', 'Typed in A');
    await clickButton('Save');
    await act(async () => {
      utils.rerender(<HtmlitStoryView sessionId="sess-b" info={info(1)} readOnly={false} onSaved={onSavedB} />);
    });
    await settle();
    await waitFor(() => expect(sectionTexts()['The deck']).toContain('Title of sess-b'));
    await act(async () => {
      finish({ version: 2 });
    });
    await settle();
    expect(onSavedA).not.toHaveBeenCalled();
    expect(onSavedB).not.toHaveBeenCalled();
    expect(within(root()).queryByText('Saved')).toBeNull();
    expect(root().textContent).not.toContain('Typed in A');
    expect(sectionTexts()['The deck']).toContain('Title of sess-b');
  });

  it('a dirty edit in one session is dropped when the view moves to another session', async () => {
    getStory.mockImplementation(async (id: string) => ({ story: storyOf(id), version: 1 }));
    const utils = render(sessionView('sess-a', 1));
    await waitFor(() => expect(sectionTexts()['The deck']).toContain('Title of sess-a'));
    await clickButton('Edit');
    await type('Title', 'Typed in A');
    await act(async () => {
      utils.rerender(sessionView('sess-b', 5));
    });
    await settle();
    expect(getStory).toHaveBeenLastCalledWith('sess-b');
    await waitFor(() => expect(sectionTexts()['The deck']).toContain('Title of sess-b'));
    expect(root().querySelectorAll('textarea')).toHaveLength(0);
    expect(root().textContent).not.toContain('Typed in A');
    expect(saveStory).not.toHaveBeenCalled();
  });
});
