/**
 * The html-it topic ribbon (Robert point 1b, Requirement 4, Task 4): one finished-view thumbnail per topic beside the
 * deck, with ThumbnailRibbon's look (Correction 10).
 *
 * Contract (task-4 brief, Interfaces and Design):
 *   - Props `{ sessionId, version, topics: {id, label}[], currentId: string | null, onSelect(id) }`.
 *   - Root `data-testid="htmlit-topic-ribbon"` with ThumbnailRibbon's classes
 *     `flex h-full w-40 shrink-0 flex-col gap-2 overflow-y-auto border-r border-border bg-card p-2`.
 *   - One `<button type="button">` per topic, in the given order, its visible label "Slide N" and its `title` the
 *     topic's headline (label). The current one has `aria-current="true"` and the ring `ring-1 ring-[#3b82f6]`;
 *     the others have neither.
 *   - Each holds one iframe: src `htmlitTopicUrl(sessionId, id)?v=<version>`, sandbox exactly `allow-scripts`,
 *     `scrolling="no"`, tabIndex -1, `loading="lazy"`, 1280x720 scaled by `134 / 1280`, `pointer-events: none`.
 *   - A click calls `onSelect(id)`. No wheel handler: a wheel calls nothing. No drag reorder, no insert gaps.
 *   - When `currentId` changes, the new current thumb gets `scrollIntoView({ block: 'nearest' })`.
 *   - With no topics, nothing renders.
 *   - `htmlitTopicUrl(sessionId, topicId)` is `htmlitFileUrl`'s folder plus `topics/<encoded id>.html`.
 *
 * SABOTAGE (for the reviewer):
 *   - thumbs sorted, or the index used as the id        -> "one thumb per topic, in order" RED.
 *   - title from the id, not the label                 -> the title assertion RED.
 *   - ring or aria-current on every thumb / none       -> "the current thumb" RED.
 *   - onSelect called with the index                   -> "a click" RED.
 *   - an onWheel that pages or selects                 -> "a wheel" RED.
 *   - sandbox with allow-same-origin, or no tabIndex   -> the iframe attributes RED.
 *   - src without encodeURIComponent or without ?v=    -> the src assertions RED.
 *   - scrollIntoView on mount only, or on the old one  -> "changing currentId" RED.
 *   - an empty ribbon shell for no topics              -> "an empty list" RED.
 */
import type { ComponentProps } from 'react';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { htmlitFileUrl, htmlitTopicUrl } from '../../services/api';
import { HtmlitTopicRibbon } from './HtmlitTopicRibbon';

const TOPICS = [
  { id: 'title', label: 'From a readmission spike to a plan' },
  { id: 'big-picture', label: 'One system, one rising rate' },
  { id: 'odd id&x', label: 'A topic whose id needs encoding' },
  { id: 'close', label: 'Start with one use case' },
];

const RIBBON_CLASSES = 'flex h-full w-40 shrink-0 flex-col gap-2 overflow-y-auto border-r border-border bg-card p-2';

/** Every element scrollIntoView was called on, with its arguments. */
let scrolled: { el: Element; args: unknown[] }[] = [];
const original = Element.prototype.scrollIntoView;

beforeEach(() => {
  scrolled = [];
  HTMLElement.prototype.scrollIntoView = function scrollIntoView(this: Element, ...args: unknown[]) {
    scrolled.push({ el: this, args });
  } as typeof Element.prototype.scrollIntoView;
});

afterEach(() => {
  delete (HTMLElement.prototype as { scrollIntoView?: unknown }).scrollIntoView;
  Element.prototype.scrollIntoView = original;
  vi.restoreAllMocks();
  document.body.innerHTML = '';
});

function mount(overrides: Partial<ComponentProps<typeof HtmlitTopicRibbon>> = {}) {
  const onSelect = vi.fn();
  const props = { sessionId: 's 1', version: 7, topics: TOPICS, currentId: 'big-picture', onSelect, ...overrides };
  const view = render(<HtmlitTopicRibbon {...props} />);
  return { ...view, onSelect: props.onSelect as ReturnType<typeof vi.fn>, props };
}

function thumbs(): HTMLButtonElement[] {
  return within(screen.getByTestId('htmlit-topic-ribbon')).getAllByRole('button') as HTMLButtonElement[];
}

describe('htmlitTopicUrl', () => {
  it("is the deck's folder plus topics/<encoded id>.html", () => {
    const folder = htmlitFileUrl('s/1', 'deck.html').replace(/deck\.html$/, '');
    expect(folder).toMatch(/\/api\/sessions\/s%2F1\/htmlit\/$/);
    expect(htmlitTopicUrl('s/1', 'big-picture')).toBe(`${folder}topics/big-picture.html`);
    expect(htmlitTopicUrl('s/1', 'odd id&x')).toBe(`${folder}topics/odd%20id%26x.html`);
  });
});

describe('the topic ribbon', () => {
  it("has ThumbnailRibbon's classes", () => {
    mount();
    const ribbon = screen.getByTestId('htmlit-topic-ribbon');
    for (const cls of RIBBON_CLASSES.split(' ')) expect(ribbon).toHaveClass(cls);
  });

  it('has one thumb per topic, in order, labelled Slide 1..N, each titled with its headline', () => {
    mount();
    const buttons = thumbs();
    expect(buttons).toHaveLength(TOPICS.length);
    expect(buttons.map((b) => b.textContent?.trim())).toEqual(['Slide 1', 'Slide 2', 'Slide 3', 'Slide 4']);
    expect(buttons.map((b) => b.getAttribute('title'))).toEqual(TOPICS.map((t) => t.label));
    expect(buttons.map((b) => b.getAttribute('type'))).toEqual(TOPICS.map(() => 'button'));
    // the order is the topics' own: each thumb frames its own topic
    expect(buttons.map((b) => b.querySelector('iframe')?.getAttribute('src'))).toEqual(
      TOPICS.map((t) => `${htmlitTopicUrl('s 1', t.id)}?v=7`),
    );
  });

  it('marks only the current thumb, with aria-current="true" and the ring', () => {
    mount({ currentId: 'big-picture' });
    const buttons = thumbs();
    expect(buttons.map((b) => b.getAttribute('aria-current'))).toEqual([null, 'true', null, null]);
    expect(buttons[1]).toHaveClass('ring-1', 'ring-[#3b82f6]');
    for (const i of [0, 2, 3]) {
      expect(buttons[i]).not.toHaveClass('ring-1');
      expect(buttons[i]).not.toHaveClass('ring-[#3b82f6]');
    }
  });

  it('marks nothing current when currentId is null or names no topic', () => {
    const { rerender, props } = mount({ currentId: null });
    expect(thumbs().map((b) => b.getAttribute('aria-current'))).toEqual([null, null, null, null]);
    rerender(<HtmlitTopicRibbon {...props} currentId="nope" />);
    expect(thumbs().map((b) => b.getAttribute('aria-current'))).toEqual([null, null, null, null]);
    for (const b of thumbs()) expect(b).not.toHaveClass('ring-1');
  });

  it("a click calls onSelect with that thumb's topic id, once", () => {
    const { onSelect } = mount();
    fireEvent.click(thumbs()[2]);
    expect(onSelect).toHaveBeenCalledTimes(1);
    expect(onSelect).toHaveBeenCalledWith('odd id&x');
    fireEvent.click(thumbs()[0]);
    expect(onSelect.mock.calls).toEqual([['odd id&x'], ['title']]);
  });

  it('a wheel on the ribbon or a thumb calls nothing', () => {
    const { onSelect } = mount();
    const ribbon = screen.getByTestId('htmlit-topic-ribbon');
    fireEvent.wheel(ribbon, { deltaY: 120 });
    fireEvent.wheel(thumbs()[1], { deltaY: -120 });
    fireEvent.wheel(thumbs()[3].querySelector('iframe')!, { deltaY: 400 });
    expect(onSelect).not.toHaveBeenCalled();
    expect(thumbs().map((b) => b.getAttribute('aria-current'))).toEqual([null, 'true', null, null]);
  });

  it('frames each topic sandboxed, out of the tab order, lazily, at 1280x720 scaled to the ribbon', () => {
    mount();
    const frames = thumbs().map((b) => {
      const list = b.querySelectorAll('iframe');
      expect(list).toHaveLength(1);
      return list[0] as HTMLIFrameElement;
    });
    for (const [i, frame] of frames.entries()) {
      expect(frame.getAttribute('sandbox')).toBe('allow-scripts');
      expect(frame.tabIndex).toBe(-1);
      expect(frame.getAttribute('scrolling')).toBe('no');
      expect(frame.getAttribute('loading')).toBe('lazy');
      expect(frame.style.width).toBe('1280px');
      expect(frame.style.height).toBe('720px');
      expect(frame.style.transform).toBe(`scale(${134 / 1280})`);
      expect(frame.style.pointerEvents).toBe('none');
      const src = frame.getAttribute('src')!;
      expect(src).toContain(`/topics/${encodeURIComponent(TOPICS[i].id)}.html`);
      expect(new URL(src, 'http://x').searchParams.get('v')).toBe('7');
    }
    expect(frames[2].getAttribute('src')).toContain('/topics/odd%20id%26x.html?v=7');
  });

  it('a new version reloads every thumb at that version', () => {
    const { rerender, props } = mount();
    rerender(<HtmlitTopicRibbon {...props} version={8} />);
    expect(thumbs().map((b) => b.querySelector('iframe')?.getAttribute('src'))).toEqual(
      TOPICS.map((t) => `${htmlitTopicUrl('s 1', t.id)}?v=8`),
    );
  });

  it('changing currentId scrolls the new current thumb into view, nearest', () => {
    const { rerender, props } = mount({ currentId: 'title' });
    scrolled = [];
    rerender(<HtmlitTopicRibbon {...props} currentId="close" />);
    const buttons = thumbs();
    expect(scrolled).toHaveLength(1);
    expect(buttons[3].contains(scrolled[0].el)).toBe(true);
    expect(scrolled[0].args).toEqual([{ block: 'nearest' }]);
    // the same currentId again scrolls nothing
    scrolled = [];
    rerender(<HtmlitTopicRibbon {...props} currentId="close" onSelect={vi.fn()} />);
    expect(scrolled).toEqual([]);
  });

  it('an empty list renders nothing', () => {
    const { container } = mount({ topics: [], currentId: null });
    expect(container).toBeEmptyDOMElement();
    expect(screen.queryByTestId('htmlit-topic-ribbon')).toBeNull();
  });
});
